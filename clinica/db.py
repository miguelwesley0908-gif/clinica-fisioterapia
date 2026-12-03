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

_PG_TABLES = "app_meta|patients|services|professionals|anamneses|treatment_plans|evolutions|appointments|auth_sessions"
_POOL = None
_POOL_LOCK = Lock()
_REQUEST_STATE: ContextVar[dict | None] = ContextVar("clinic_db_request_state", default=None)


def _pg_sql(sql: str) -> str:
    sql = re.sub(r"\b([a-z_][\w.]*)\s*=\s*\?\s+COLLATE NOCASE", r"lower(\1)=lower(?)", sql, flags=re.I)
    sql = re.sub(r"\b([a-z_][\w.]*)\s+COLLATE NOCASE", r"lower(\1)", sql, flags=re.I)
    sql = re.sub(r"\bdate\(([a-z_][\w.]*)\)", r"left(\1, 10)", sql, flags=re.I)
    sql = re.sub(r"\bLIKE\b", "ILIKE", sql, flags=re.I)
    sql = re.sub(rf"\b(FROM|JOIN|UPDATE|INTO|REFERENCES)\s+({_PG_TABLES})\b", r"\1 clinic.\2", sql, flags=re.I)
    return sql.replace("?", "%s")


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
        return conn
    if os.environ.get("VERCEL"):
        raise RuntimeError("Configure o banco Postgres persistente antes de publicar.")
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


@contextmanager
def request_scope():
    metrics = {"queries": 0, "pool_wait_ms": 0.0, "query_ms": 0.0}
    state = {"stack": ExitStack(), "connection": None, "metrics": metrics}
    token = _REQUEST_STATE.set(state)
    try:
        with state["stack"]:
            yield metrics
    finally:
        _REQUEST_STATE.reset(token)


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
    state = _REQUEST_STATE.get()
    if state is not None:
        state["metrics"]["queries"] += 1
    query_started = None
    conn = None
    try:
        with _connection() as conn:
            query_started = perf_counter()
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
            CREATE TABLE IF NOT EXISTS patients (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                birth_date TEXT,
                notes TEXT NOT NULL DEFAULT '',
                registered_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS services (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                description TEXT NOT NULL DEFAULT '',
                duration_minutes INTEGER NOT NULL CHECK(duration_minutes BETWEEN 15 AND 240),
                price_cents INTEGER CHECK(price_cents IS NULL OR price_cents >= 0),
                is_active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS professionals (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                phone TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                availability_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS anamneses (
                id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL UNIQUE REFERENCES patients(id) ON DELETE CASCADE,
                evaluation_date TEXT NOT NULL,
                main_complaint TEXT NOT NULL,
                symptom_onset TEXT NOT NULL DEFAULT '',
                health_history TEXT NOT NULL DEFAULT '',
                restrictions TEXT NOT NULL DEFAULT '',
                goals TEXT NOT NULL DEFAULT ''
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
                notes TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS evolutions (
                id TEXT PRIMARY KEY,
                plan_id TEXT NOT NULL REFERENCES treatment_plans(id) ON DELETE CASCADE,
                patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
                session_date TEXT NOT NULL,
                session_number INTEGER NOT NULL CHECK(session_number BETWEEN 1 AND 1000),
                procedures_performed TEXT NOT NULL,
                patient_response TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT ''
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
                notes TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_appointments_start ON appointments(starts_at);
            CREATE INDEX IF NOT EXISTS idx_appointments_professional ON appointments(professional_id, starts_at);
            CREATE TABLE IF NOT EXISTS auth_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                email TEXT NOT NULL,
                access_token TEXT NOT NULL,
                refresh_token TEXT NOT NULL,
                expires_at INTEGER NOT NULL
            );
            PRAGMA user_version = 1;
            """
        )
        conn.commit()
