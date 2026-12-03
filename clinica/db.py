"""Persistência SQLite do MVP."""

from __future__ import annotations

import os
import re
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("CLINICA_DB", ROOT / "data" / "clinica.sqlite3"))
DATABASE_URL = os.environ.get("CLINICA_DATABASE_URL", "")
DATABASE_PASSWORD = os.environ.get("CLINICA_DB_PASSWORD", "")
POSTGRES_ENABLED = bool(DATABASE_URL or DATABASE_PASSWORD)


def _pg_sql(sql: str) -> str:
    sql = re.sub(r"\b([a-z_][\w.]*)\s*=\s*\?\s+COLLATE NOCASE", r"lower(\1)=lower(?)", sql, flags=re.I)
    sql = re.sub(r"\b([a-z_][\w.]*)\s+COLLATE NOCASE", r"lower(\1)", sql, flags=re.I)
    sql = re.sub(r"\bdate\(([a-z_][\w.]*)\)", r"left(\1, 10)", sql, flags=re.I)
    sql = re.sub(r"\bLIKE\b", "ILIKE", sql, flags=re.I)
    return sql.replace("?", "%s")


def connect():
    if POSTGRES_ENABLED:
        from psycopg import connect as pg_connect
        from psycopg.rows import dict_row
        config = DATABASE_URL or {
            "host": os.environ["CLINICA_DB_HOST"],
            "port": 6543,
            "dbname": "postgres",
            "user": os.environ["CLINICA_DB_USER"],
            "password": DATABASE_PASSWORD,
            "sslmode": "require",
        }
        if isinstance(config, str):
            conn = pg_connect(config, row_factory=dict_row, connect_timeout=8, prepare_threshold=None)
        else:
            conn = pg_connect(**config, row_factory=dict_row, connect_timeout=8, prepare_threshold=None)
        conn.execute("SET LOCAL search_path TO clinic")
        return conn
    if os.environ.get("VERCEL"):
        raise RuntimeError("Configure o banco Postgres persistente antes de publicar.")
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def one(sql: str, args: tuple = ()) -> sqlite3.Row | None:
    with closing(connect()) as conn:
        return conn.execute(_pg_sql(sql) if POSTGRES_ENABLED else sql, args).fetchone()


def many(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    with closing(connect()) as conn:
        return list(conn.execute(_pg_sql(sql) if POSTGRES_ENABLED else sql, args).fetchall())


def execute(sql: str, args: tuple = ()) -> int:
    with closing(connect()) as conn:
        cur = conn.execute(_pg_sql(sql) if POSTGRES_ENABLED else sql, args)
        conn.commit()
        return cur.rowcount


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
