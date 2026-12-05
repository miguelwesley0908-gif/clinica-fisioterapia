"""Persistência SQLite do MVP."""

from __future__ import annotations

import os
import re
import sqlite3
import uuid
from contextlib import ExitStack, closing, contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import Lock
from time import perf_counter

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("CLINICA_DB", ROOT / "data" / "clinica.sqlite3"))
DATABASE_URL = os.environ.get("CLINICA_DATABASE_URL", "")
DATABASE_PASSWORD = os.environ.get("CLINICA_DB_PASSWORD", "")
POSTGRES_ENABLED = bool(DATABASE_URL or DATABASE_PASSWORD)

_request_user = ContextVar("clinic_request_user", default="")
_request_clinic = ContextVar("clinic_request_clinic", default="")
_request_role = ContextVar("clinic_request_role", default="")
_request_email = ContextVar("clinic_request_email", default="")
_request_invite_hash = ContextVar("clinic_request_invite_hash", default="")
TENANT_TABLES = {
    "patients", "services", "professionals", "anamneses",
    "treatment_plans", "evolutions", "appointments",
}
_PG_TABLES = "app_meta|clinics|clinic_memberships|clinic_invitations|clinic_subscriptions|patients|services|professionals|anamneses|treatment_plans|evolutions|appointments|auth_sessions"
_POOL = None
_POOL_LOCK = Lock()
_REQUEST_STATE: ContextVar[dict | None] = ContextVar("clinic_db_request_state", default=None)


@contextmanager
def request_scope(user_id: str = "", clinic_id: str = "", role: str = "", email: str = "", invite_hash: str = ""):
    user_token = _request_user.set(user_id or "")
    clinic_token = _request_clinic.set(clinic_id or "")
    role_token = _request_role.set(role or "")
    email_token = _request_email.set(email.strip().lower())
    invite_token = _request_invite_hash.set(invite_hash or "")
    state = _REQUEST_STATE.get()
    owns_state = state is None
    state_token = None
    if owns_state:
        metrics = {"queries": 0, "pool_wait_ms": 0.0, "query_ms": 0.0}
        state = {"stack": ExitStack(), "connection": None, "metrics": metrics}
        state_token = _REQUEST_STATE.set(state)
    try:
        if owns_state:
            with state["stack"]:
                yield state["metrics"]
        else:
            yield state["metrics"]
    finally:
        if owns_state:
            _REQUEST_STATE.reset(state_token)
        _request_clinic.reset(clinic_token)
        _request_role.reset(role_token)
        _request_email.reset(email_token)
        _request_invite_hash.reset(invite_token)
        _request_user.reset(user_token)


def current_user_id() -> str:
    return _request_user.get()


def current_clinic_id() -> str:
    return _request_clinic.get()


def current_role() -> str:
    return _request_role.get()


def _pg_sql(sql: str) -> str:
    sql = re.sub(r"\b([a-z_][\w.]*)\s*=\s*\?\s+COLLATE NOCASE", r"lower(\1)=lower(?)", sql, flags=re.I)
    sql = re.sub(r"\b([a-z_][\w.]*)\s+COLLATE NOCASE", r"lower(\1)", sql, flags=re.I)
    sql = re.sub(r"\bdate\(([a-z_][\w.]*)\)", r"left(\1, 10)", sql, flags=re.I)
    sql = re.sub(r"\bLIKE\b", "ILIKE", sql, flags=re.I)
    sql = re.sub(rf"\b(FROM|JOIN|UPDATE|INTO|REFERENCES)\s+({_PG_TABLES})\b", r"\1 clinic.\2", sql, flags=re.I)
    return sql.replace("?", "%s")


def _keyword_positions(sql: str) -> list[tuple[str, int, int, int]]:
    """Return SQL keyword spans with parenthesis depth, ignoring quoted text."""
    result: list[tuple[str, int, int, int]] = []
    depth = 0
    quote = ""
    i = 0
    while i < len(sql):
        char = sql[i]
        if quote:
            if char == quote:
                if quote == "'" and i + 1 < len(sql) and sql[i + 1] == "'":
                    i += 2
                    continue
                quote = ""
            elif char == "\\" and quote == "'":
                i += 2
                continue
            i += 1
            continue
        if char in ("'", '"'):
            quote = char
            i += 1
            continue
        if char == "(":
            depth += 1
            i += 1
            continue
        if char == ")":
            depth = max(0, depth - 1)
            i += 1
            continue
        if char.isalpha() or char == "_":
            end = i + 1
            while end < len(sql) and (sql[end].isalnum() or sql[end] == "_"):
                end += 1
            result.append((sql[i:end].lower(), i, end, depth))
            i = end
            continue
        i += 1
    return result


def _query_end(sql: str, start: int, level: int) -> int:
    depth = level
    quote = ""
    i = start
    while i < len(sql):
        char = sql[i]
        if quote:
            if char == quote:
                if quote == "'" and i + 1 < len(sql) and sql[i + 1] == "'":
                    i += 2
                    continue
                quote = ""
            elif char == "\\" and quote == "'":
                i += 2
                continue
            i += 1
            continue
        if char in ("'", '"'):
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            if depth == level:
                return i
            depth -= 1
        elif char == ";" and depth == level:
            return i
        i += 1
    return len(sql.rstrip())


def _scoped_select(sql: str, args: tuple, clinic_id: str) -> tuple[str, tuple]:
    keywords = _keyword_positions(sql)
    edits: list[tuple[int, int, str]] = []
    stops = {"group", "order", "having", "limit", "offset", "union", "intersect", "except"}
    for index, (word, _, _, depth) in enumerate(keywords):
        if word != "select":
            continue
        from_item = next((item for item in keywords[index + 1:] if item[3] == depth and item[0] == "from"), None)
        if not from_item:
            continue
        _, _, from_end, _ = from_item
        select_end = keywords[index][2]
        match = re.match(r"\s*(?:clinic\.)?([a-z_][\w]*)(?:\s+(?:as\s+)?([a-z_][\w]*))?", sql[from_end:], re.I)
        if not match:
            continue
        table = match.group(1).lower()
        if table not in TENANT_TABLES:
            continue
        stop_words = {"where", "join", "left", "right", "inner", "full", "cross", "natural", "on", *stops}
        alias = match.group(2) if match.group(2) and match.group(2).lower() not in stop_words else table
        tail = keywords[keywords.index(from_item) + 1:]
        end = _query_end(sql, select_end, depth)
        terminator = next((item for item in tail if item[3] == depth and item[0] in stops and item[1] < end), None)
        where = next((item for item in tail if item[3] == depth and item[0] == "where"), None)
        position = terminator[1] if terminator else end
        condition = f" AND {alias}.clinic_id=? " if where else f" WHERE {alias}.clinic_id=? "
        edits.append((position, position, condition))
    if not edits:
        return sql, args
    original = sql
    values = list(args)
    for start, end, addition in sorted(edits, reverse=True):
        index = original[:start].count("?") + sum(1 for pos, _, _ in edits if pos < start)
        values[index:index] = [clinic_id]
        sql = sql[:start] + addition + sql[end:]
    return sql, tuple(values)


def _scoped_write(sql: str, args: tuple, clinic_id: str) -> tuple[str, tuple]:
    insert = re.match(r"(\s*INSERT\s+INTO\s+)(?:clinic\.)?([a-z_][\w]*)(\s*)\(([^)]*)\)(\s*VALUES\s*)\(([^)]*)\)", sql, re.I | re.S)
    if insert and insert.group(2).lower() in TENANT_TABLES and "clinic_id" not in {c.strip().lower() for c in insert.group(4).split(",")}:
        sql = sql[:insert.start(4)] + insert.group(4) + ", clinic_id" + sql[insert.end(4):]
        value_end = insert.end(6) + len(", clinic_id")
        sql = sql[:value_end] + ", ?" + sql[value_end:]
        return sql, (*args, clinic_id)
    insert_all = re.match(r"(\s*INSERT\s+INTO\s+)(?:clinic\.)?([a-z_][\w]*)(\s+VALUES\s*)\(([^)]*)\)", sql, re.I | re.S)
    if insert_all and insert_all.group(2).lower() in TENANT_TABLES:
        end = insert_all.end(4)
        sql = sql[:end] + ", ?" + sql[end:]
        return sql, (*args, clinic_id)
    if re.match(r"\s*UPDATE\s+(?:clinic\.)?([a-z_][\w]*)\b", sql, re.I):
        table = re.match(r"\s*UPDATE\s+(?:clinic\.)?([a-z_][\w]*)\b", sql, re.I).group(1).lower()
        if table in TENANT_TABLES:
            keywords = _keyword_positions(sql)
            where = next((item for item in keywords if item[0] == "where" and item[3] == 0), None)
            pos = len(sql.rstrip().rstrip(";"))
            sql = sql[:pos] + (" AND clinic_id=?" if where else " WHERE clinic_id=?") + sql[pos:]
            return sql, (*args, clinic_id)
    delete = re.match(r"\s*DELETE\s+FROM\s+(?:clinic\.)?([a-z_][\w]*)\b", sql, re.I)
    if delete and delete.group(1).lower() in TENANT_TABLES:
        keywords = _keyword_positions(sql)
        where = next((item for item in keywords if item[0] == "where" and item[3] == 0), None)
        pos = len(sql.rstrip().rstrip(";"))
        sql = sql[:pos] + (" AND clinic_id=?" if where else " WHERE clinic_id=?") + sql[pos:]
        return sql, (*args, clinic_id)
    return sql, args


def _prepare(sql: str, args: tuple) -> tuple[str, tuple]:
    clinic_id = current_clinic_id()
    if not clinic_id:
        return sql, args
    if POSTGRES_ENABLED:
        return _scoped_write(sql, args, clinic_id)
    if re.match(r"\s*SELECT\b", sql, re.I):
        return _scoped_select(sql, args, clinic_id)
    return _scoped_write(sql, args, clinic_id)


def _postgres_config():
    return DATABASE_URL or {
        "host": os.environ["CLINICA_DB_HOST"],
        "port": 6543,
        "dbname": "postgres",
        "user": os.environ["CLINICA_DB_USER"],
        "password": DATABASE_PASSWORD,
        "sslmode": "require",
    }


def _postgres_pool():
    global _POOL
    if _POOL is None:
        with _POOL_LOCK:
            if _POOL is None:
                from psycopg.rows import dict_row
                from psycopg_pool import ConnectionPool

                config = _postgres_config()
                kwargs = {
                    "row_factory": dict_row,
                    "connect_timeout": 8,
                    "prepare_threshold": None,
                }
                conninfo = config if isinstance(config, str) else ""
                if not isinstance(config, str):
                    kwargs.update(config)
                pool = ConnectionPool(
                    conninfo=conninfo,
                    kwargs=kwargs,
                    min_size=1,
                    max_size=1,
                    timeout=8,
                    open=False,
                    name="clinic-postgres",
                )
                pool.open(wait=False)
                _POOL = pool
    return _POOL


def connect():
    if POSTGRES_ENABLED:
        from psycopg import connect as pg_connect
        from psycopg.rows import dict_row

        config = _postgres_config()
        kwargs = {"row_factory": dict_row, "connect_timeout": 8, "prepare_threshold": None}
        if isinstance(config, str):
            conn = pg_connect(config, **kwargs)
        else:
            conn = pg_connect(**config, **kwargs)
        conn.execute("SET LOCAL search_path TO clinic")
        conn.execute("SELECT set_config('app.user_id', %s::text, true), set_config('app.clinic_id', %s::text, true), set_config('app.email', %s::text, true), set_config('app.invite_hash', %s::text, true)",
                     (_request_user.get(), _request_clinic.get(), _request_email.get(), _request_invite_hash.get()))
        return conn
    if os.environ.get("VERCEL"):
        raise RuntimeError("Configure o banco Postgres persistente antes de publicar.")
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


@contextmanager
def _connection():
    if not POSTGRES_ENABLED:
        with closing(connect()) as conn:
            yield conn
        return

    state = _REQUEST_STATE.get()
    if state is not None:
        if state["connection"] is None:
            started = perf_counter()
            state["connection"] = state["stack"].enter_context(_postgres_pool().connection())
            state["metrics"]["pool_wait_ms"] += (perf_counter() - started) * 1000
        yield state["connection"]
        return

    with _postgres_pool().connection() as conn:
        yield conn


def _query(sql: str, args: tuple, fetch, *, commit: bool = False):
    sql, args = _prepare(sql, args)
    state = _REQUEST_STATE.get()
    if state is not None:
        state["metrics"]["queries"] += 1
    query_started = None
    conn = None
    try:
        with _connection() as conn:
            query_started = perf_counter()
            if POSTGRES_ENABLED:
                conn.execute("SET LOCAL search_path TO clinic")
                conn.execute("SELECT set_config('app.user_id', %s::text, true), set_config('app.clinic_id', %s::text, true), set_config('app.email', %s::text, true), set_config('app.invite_hash', %s::text, true)",
                             (_request_user.get(), _request_clinic.get(), _request_email.get(), _request_invite_hash.get()))
            statement = _pg_sql(sql) if POSTGRES_ENABLED else sql
            cursor = conn.execute(statement, args)
            result = fetch(cursor)
            if commit:
                conn.commit()
            return result
    except Exception:
        if POSTGRES_ENABLED and conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        raise
    finally:
        if state is not None and query_started is not None:
            state["metrics"]["query_ms"] += (perf_counter() - query_started) * 1000


def one(sql: str, args: tuple = ()) -> sqlite3.Row | None:
    return _query(sql, args, lambda cursor: cursor.fetchone())


def many(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    return _query(sql, args, lambda cursor: list(cursor.fetchall()))


def execute(sql: str, args: tuple = ()) -> int:
    return _query(sql, args, lambda cursor: cursor.rowcount, commit=True)

def new_id() -> str:
    return str(uuid.uuid4())


def init_db() -> None:
    if POSTGRES_ENABLED:
        return  # O esquema Postgres é criado por migração versionada.
    if os.environ.get("VERCEL"):
        raise RuntimeError("Configure o banco Postgres antes de publicar.")
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS app_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clinics (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                owner_user_id TEXT,
                is_legacy INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clinic_memberships (
                id TEXT PRIMARY KEY,
                clinic_id TEXT NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
                user_id TEXT NOT NULL,
                email TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('owner','admin','professional','reception')),
                professional_id TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(clinic_id,user_id)
            );
            CREATE INDEX IF NOT EXISTS memberships_user_idx ON clinic_memberships(user_id);
            CREATE TABLE IF NOT EXISTS clinic_invitations (
                id TEXT PRIMARY KEY,
                clinic_id TEXT NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
                email TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin','professional','reception')),
                professional_id TEXT,
                token_hash TEXT NOT NULL UNIQUE,
                invited_by TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                accepted_by TEXT,
                accepted_at INTEGER,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clinic_subscriptions (
                id TEXT PRIMARY KEY,
                clinic_id TEXT NOT NULL UNIQUE REFERENCES clinics(id) ON DELETE CASCADE,
                status TEXT NOT NULL DEFAULT 'trial' CHECK(status IN ('trial','active','past_due','canceled','paused')),
                plan_code TEXT,
                trial_ends_at TEXT,
                current_period_ends_at TEXT,
                provider TEXT,
                provider_customer_id TEXT,
                provider_subscription_id TEXT,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS patients (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                birth_date TEXT,
                notes TEXT NOT NULL DEFAULT '',
                registered_at TEXT NOT NULL,
                clinic_id TEXT NOT NULL REFERENCES clinics(id)
            );
            CREATE TABLE IF NOT EXISTS services (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL COLLATE NOCASE,
                description TEXT NOT NULL DEFAULT '',
                duration_minutes INTEGER NOT NULL CHECK(duration_minutes BETWEEN 15 AND 240),
                price_cents INTEGER CHECK(price_cents IS NULL OR price_cents >= 0),
                is_active INTEGER NOT NULL DEFAULT 1,
                clinic_id TEXT NOT NULL REFERENCES clinics(id)
            );
            CREATE TABLE IF NOT EXISTS professionals (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL COLLATE NOCASE,
                phone TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                availability_json TEXT NOT NULL,
                clinic_id TEXT NOT NULL REFERENCES clinics(id)
            );
            CREATE TABLE IF NOT EXISTS anamneses (
                id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL UNIQUE REFERENCES patients(id) ON DELETE CASCADE,
                evaluation_date TEXT NOT NULL,
                main_complaint TEXT NOT NULL,
                symptom_onset TEXT NOT NULL DEFAULT '',
                health_history TEXT NOT NULL DEFAULT '',
                restrictions TEXT NOT NULL DEFAULT '',
                goals TEXT NOT NULL DEFAULT '',
                clinic_id TEXT NOT NULL REFERENCES clinics(id)
            );
            CREATE TABLE IF NOT EXISTS treatment_plans (
                id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL UNIQUE REFERENCES patients(id) ON DELETE CASCADE,
                start_date TEXT NOT NULL,
                goals TEXT NOT NULL,
                procedures TEXT NOT NULL,
                frequency TEXT NOT NULL,
                planned_sessions INTEGER NOT NULL CHECK(planned_sessions BETWEEN 1 AND 100),
                review_date TEXT,
                notes TEXT NOT NULL DEFAULT '',
                clinic_id TEXT NOT NULL REFERENCES clinics(id)
            );
            CREATE TABLE IF NOT EXISTS evolutions (
                id TEXT PRIMARY KEY,
                plan_id TEXT NOT NULL REFERENCES treatment_plans(id) ON DELETE CASCADE,
                patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
                session_date TEXT NOT NULL,
                session_number INTEGER NOT NULL CHECK(session_number BETWEEN 1 AND 1000),
                procedures_performed TEXT NOT NULL,
                patient_response TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                clinic_id TEXT NOT NULL REFERENCES clinics(id)
            );
            CREATE INDEX IF NOT EXISTS idx_evolutions_plan ON evolutions(plan_id, session_number);
            CREATE TABLE IF NOT EXISTS appointments (
                id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
                professional_id TEXT NOT NULL REFERENCES professionals(id),
                service_id TEXT NOT NULL REFERENCES services(id),
                procedure_snapshot TEXT NOT NULL,
                price_cents_snapshot INTEGER,
                starts_at TEXT NOT NULL,
                duration_minutes INTEGER NOT NULL CHECK(duration_minutes BETWEEN 15 AND 240),
                status TEXT NOT NULL CHECK(status IN ('scheduled','confirmed','completed','cancelled')),
                notes TEXT NOT NULL DEFAULT '',
                clinic_id TEXT NOT NULL REFERENCES clinics(id)
            );
            CREATE INDEX IF NOT EXISTS idx_appointments_start ON appointments(starts_at);
            CREATE INDEX IF NOT EXISTS idx_appointments_professional ON appointments(professional_id, starts_at);
            CREATE TABLE IF NOT EXISTS auth_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                email TEXT NOT NULL,
                access_token TEXT NOT NULL,
                refresh_token TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                active_clinic_id TEXT
            );
            PRAGMA user_version = 1;
            """
        )
        for table in TENANT_TABLES:
            columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            if "clinic_id" not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN clinic_id TEXT REFERENCES clinics(id)")
        session_columns = {row["name"] for row in conn.execute("PRAGMA table_info(auth_sessions)")}
        if "active_clinic_id" not in session_columns:
            conn.execute("ALTER TABLE auth_sessions ADD COLUMN active_clinic_id TEXT")
        legacy = conn.execute("SELECT id FROM clinics WHERE is_legacy=1 AND owner_user_id IS NULL LIMIT 1").fetchone()
        if not legacy:
            has_legacy_data = any(conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in TENANT_TABLES)
            if has_legacy_data:
                legacy_id = str(uuid.uuid4())
                conn.execute("INSERT INTO clinics(id,name,is_legacy,created_at) VALUES(?,?,1,datetime('now'))", (legacy_id,"Clínica migrada"))
                legacy = {"id": legacy_id}
        if legacy:
            for table in TENANT_TABLES:
                conn.execute(f"UPDATE {table} SET clinic_id=? WHERE clinic_id IS NULL", (legacy["id"],))
            conn.execute("UPDATE auth_sessions SET active_clinic_id=? WHERE active_clinic_id IS NULL", (legacy["id"],))
            old_users = conn.execute(
                "SELECT user_id,max(email) AS email,max(expires_at) AS last_seen FROM auth_sessions WHERE user_id!='' GROUP BY user_id ORDER BY max(expires_at) DESC"
            ).fetchall()
            owner = conn.execute("SELECT owner_user_id FROM clinics WHERE id=?", (legacy["id"],)).fetchone()["owner_user_id"]
            if not owner and old_users:
                owner = old_users[0]["user_id"]
                conn.execute("UPDATE clinics SET owner_user_id=? WHERE id=? AND owner_user_id IS NULL", (owner, legacy["id"]))
            for old_user in old_users:
                role = "owner" if old_user["user_id"] == owner else "admin"
                conn.execute(
                    "INSERT OR IGNORE INTO clinic_memberships(id,clinic_id,user_id,email,role,created_at) VALUES(?,?,?,?,?,datetime('now'))",
                    (str(uuid.uuid4()), legacy["id"], old_user["user_id"], old_user["email"], role),
                )
        conn.execute("INSERT OR IGNORE INTO clinic_subscriptions(id,clinic_id,status,updated_at) SELECT lower(hex(randomblob(16))),id,'trial',datetime('now') FROM clinics")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS services_clinic_name_idx ON services(clinic_id,lower(name))")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS professionals_clinic_name_idx ON professionals(clinic_id,lower(name))")
        conn.commit()
