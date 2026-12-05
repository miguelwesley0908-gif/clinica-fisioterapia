"""Autenticação da aplicação local por um projeto Supabase configurável."""

from __future__ import annotations

import json
import hashlib
import os
import secrets
import time
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from . import db


class AuthError(Exception):
    pass


def allowed(email: str) -> bool:
    return bool(email.strip())


def configured() -> bool:
    base, key = settings()
    return bool(base and key)


def settings() -> tuple[str, str]:
    path = db.DB_PATH.parent / "auth-config.json"
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        config = {}
    return (
        os.environ.get("CLINICA_SUPABASE_URL") or config.get("url", ""),
        os.environ.get("CLINICA_SUPABASE_PUBLISHABLE_KEY") or config.get("publishable_key", ""),
    )


def api(method: str, path: str, body: dict | None = None, *, token: str = "", redirect: str = "") -> dict:
    base, key = settings()
    base = base.rstrip("/")
    parsed = urlsplit(base)
    if not key or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise AuthError("Configure a URL HTTPS e a chave pública do novo projeto Supabase.")
    url = base + "/auth/v1/" + path.lstrip("/")
    if redirect:
        url += ("&" if "?" in url else "?") + urlencode({"redirect_to": redirect})
    headers = {"apikey": key, "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode("utf-8") if body is not None else None
    try:
        with urlopen(Request(url, data=data, headers=headers, method=method), timeout=12) as response:
            raw = response.read()
            return json.loads(raw) if raw else {}
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8"))
            code = detail.get("error_code") or detail.get("code") or ""
        except (ValueError, UnicodeDecodeError):
            code = ""
        if exc.code == 429:
            raise AuthError("Muitas tentativas. Aguarde um pouco e tente novamente.") from exc
        if code in ("email_not_confirmed",):
            raise AuthError("Confirme seu e-mail antes de entrar.") from exc
        if code in ("invalid_credentials",):
            raise AuthError("E-mail ou senha incorretos.") from exc
        if code in ("weak_password", "password_too_short"):
            raise AuthError("Escolha uma senha mais forte.") from exc
        raise AuthError("Não foi possível concluir a autenticação. Verifique os dados e tente novamente.") from exc
    except (URLError, TimeoutError) as exc:
        raise AuthError("Não foi possível conectar ao Supabase. Tente novamente.") from exc


def _conn_execute(conn, sql: str, args: tuple = ()):
    return conn.execute(db._pg_sql(sql) if db.POSTGRES_ENABLED else sql, args)


def _transaction(callback):
    conn = db.connect()
    try:
        result = callback(conn)
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _accept_invitation_for_user(user_id: str, email: str, token: str) -> str:
    if not token:
        return ""
    email = email.strip().lower()
    digest = _token_hash(token)
    with db.request_scope(user_id=user_id, email=email, invite_hash=digest):
        invitation = db.one("SELECT * FROM clinic_invitations WHERE token_hash=?", (digest,))
        if not invitation or invitation["email"].strip().lower() != email:
            raise AuthError("Este convite não pertence a esta conta ou não é mais válido.")
        if invitation["accepted_by"] == user_id:
            return invitation["clinic_id"]
        if invitation["accepted_at"] is not None or int(invitation["expires_at"]) <= int(time.time()):
            raise AuthError("Este convite já foi usado ou expirou. Peça um novo convite à clínica.")

        def accept(conn):
            _conn_execute(conn, "INSERT INTO clinic_memberships(id,clinic_id,user_id,email,role,professional_id,created_at) VALUES(?,?,?,?,?,?,?)",
                          (db.new_id(), invitation["clinic_id"], user_id, email, invitation["role"], invitation["professional_id"], datetime.now(timezone.utc).isoformat()))
            _conn_execute(conn, "UPDATE clinic_invitations SET accepted_by=?,accepted_at=? WHERE id=? AND accepted_at IS NULL",
                          (user_id, int(time.time()), invitation["id"]))
            return invitation["clinic_id"]

        try:
            return _transaction(accept)
        except Exception as exc:
            raise AuthError("Não foi possível aceitar o convite. Ele pode ter sido usado ou expirado.") from exc


def provision_signup(user: dict, clinic_name: str, invite_token: str = "") -> str:
    user_id, email = user.get("id", ""), user.get("email", "").strip().lower()
    if not user_id or not email:
        raise AuthError("Não foi possível concluir o cadastro da conta.")
    clinic_name = " ".join(clinic_name.split())[:120]
    with db.request_scope(user_id=user_id, email=email):
        memberships = db.many("SELECT clinic_id,role FROM clinic_memberships WHERE user_id=? ORDER BY created_at", (user_id,))
    if invite_token:
        return _accept_invitation_for_user(user_id, email, invite_token)
    if memberships:
        return memberships[0]["clinic_id"]

    def create_or_claim(conn):
        existing = _conn_execute(conn, "SELECT clinic_id FROM clinic_memberships WHERE user_id=? ORDER BY created_at LIMIT 1", (user_id,)).fetchone()
        if existing:
            return existing["clinic_id"]
        legacy = _conn_execute(conn, "SELECT id FROM clinics WHERE is_legacy=TRUE AND owner_user_id IS NULL ORDER BY created_at LIMIT 1").fetchone()
        if legacy:
            clinic_id = legacy["id"]
            _conn_execute(conn, "UPDATE clinics SET owner_user_id=? WHERE id=? AND owner_user_id IS NULL", (user_id, clinic_id))
            _conn_execute(conn, "INSERT INTO clinic_memberships(id,clinic_id,user_id,email,role,created_at) VALUES(?,?,?,?,?,?)",
                          (db.new_id(), clinic_id, user_id, email, "owner", datetime.now(timezone.utc).isoformat()))
            return clinic_id
        clinic_id = db.new_id()
        name = clinic_name or (email.split("@", 1)[0].replace(".", " ").title() + " Fisioterapia")
        _conn_execute(conn, "INSERT INTO clinics(id,name,owner_user_id,is_legacy,created_at) VALUES(?,?,?,FALSE,?)",
                      (clinic_id, name, user_id, datetime.now(timezone.utc).isoformat()))
        _conn_execute(conn, "INSERT INTO clinic_memberships(id,clinic_id,user_id,email,role,created_at) VALUES(?,?,?,?,?,?)",
                      (db.new_id(), clinic_id, user_id, email, "owner", datetime.now(timezone.utc).isoformat()))
        _conn_execute(conn, "INSERT INTO clinic_subscriptions(id,clinic_id,status,updated_at) VALUES(?,?,?,?)",
                      (db.new_id(), clinic_id, "trial", datetime.now(timezone.utc).isoformat()))
        return clinic_id

    try:
        with db.request_scope(user_id=user_id, email=email):
            return _transaction(create_or_claim)
    except Exception as exc:
        if isinstance(exc, AuthError):
            raise
        raise AuthError("Não foi possível criar o espaço da clínica. Tente entrar novamente.") from exc


def create_invitation(user_id: str, email: str, role: str, professional_id: str = "") -> tuple[str, str]:
    email = email.strip().lower()
    if role not in ("admin", "professional", "reception"):
        raise AuthError("Selecione um papel válido para o convite.")
    if not db.current_clinic_id() or db.current_user_id() != user_id:
        raise AuthError("Sua sessão não está vinculada à clínica ativa.")
    exists = db.one("SELECT id FROM clinic_memberships WHERE clinic_id=? AND lower(email)=lower(?)", (db.current_clinic_id(), email))
    if exists:
        raise AuthError("Esse e-mail já participa desta clínica.")
    token = secrets.token_urlsafe(32)
    invite_id = db.new_id()
    db.execute("INSERT INTO clinic_invitations(id,clinic_id,email,role,professional_id,token_hash,invited_by,expires_at,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
               (invite_id, db.current_clinic_id(), email, role, professional_id or None, _token_hash(token), user_id, int(time.time()) + 7 * 86400, datetime.now(timezone.utc).isoformat()))
    return invite_id, token


def accept_invitation(user_id: str, email: str, token: str) -> str:
    if not token:
        raise AuthError("O link do convite é inválido.")
    return _accept_invitation_for_user(user_id, email, token)


def team_members(clinic_id: str) -> list:
    return db.many("SELECT m.id,m.email,m.role,m.created_at,p.name AS professional_name FROM clinic_memberships m LEFT JOIN professionals p ON p.id=m.professional_id WHERE m.clinic_id=? ORDER BY m.created_at", (clinic_id,))


def memberships_for(user_id: str) -> list:
    with db.request_scope(user_id=user_id):
        return db.many("SELECT m.clinic_id,m.role,c.name FROM clinic_memberships m JOIN clinics c ON c.id=m.clinic_id WHERE m.user_id=? ORDER BY c.name", (user_id,))


def set_active_clinic(session_id: str, user_id: str, clinic_id: str) -> bool:
    membership = db.one("SELECT clinic_id FROM clinic_memberships WHERE user_id=? AND clinic_id=?", (user_id, clinic_id))
    if not membership:
        return False
    db.execute("UPDATE auth_sessions SET active_clinic_id=? WHERE id=? AND user_id=?", (clinic_id, session_id, user_id))
    return True


def save_session(data: dict, invite_token: str = "") -> str:
    user = data.get("user") or api("GET", "user", token=data["access_token"])
    if not user.get("id") or not user.get("email"):
        raise AuthError("Não foi possível validar a conta confirmada.")
    metadata = user.get("user_metadata") or {}
    clinic_id = provision_signup(user, metadata.get("clinic_name", ""), invite_token or metadata.get("invite_token", ""))
    session_id = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO auth_sessions(id,user_id,email,access_token,refresh_token,expires_at,active_clinic_id) VALUES(?,?,?,?,?,?,?)",
        (session_id, user["id"], user["email"], data["access_token"], data["refresh_token"], int(time.time()) + int(data.get("expires_in", 3600)), clinic_id),
    )
    return session_id


def session(cookie_header: str) -> dict | None:
    cookies = SimpleCookie()
    try:
        cookies.load(cookie_header)
        session_id = cookies["clinica_session"].value
    except (KeyError, ValueError):
        return None
    row = db.one("SELECT * FROM auth_sessions WHERE id=?", (session_id,))
    if not row:
        return None
    result = dict(row)
    if result["expires_at"] <= time.time() + 30:
        try:
            refreshed = api("POST", "token?grant_type=refresh_token", {"refresh_token": result["refresh_token"]})
            db.execute("UPDATE auth_sessions SET access_token=?,refresh_token=?,expires_at=? WHERE id=?", (
                refreshed["access_token"], refreshed["refresh_token"], int(time.time()) + int(refreshed.get("expires_in", 3600)), session_id,
            ))
            result.update(access_token=refreshed["access_token"], refresh_token=refreshed["refresh_token"])
        except (AuthError, KeyError):
            db.execute("DELETE FROM auth_sessions WHERE id=?", (session_id,))
            return None
    user_id = result["user_id"]
    with db.request_scope(user_id=user_id):
        memberships = db.many("SELECT m.clinic_id,m.role,c.name FROM clinic_memberships m JOIN clinics c ON c.id=m.clinic_id WHERE m.user_id=? ORDER BY m.created_at", (user_id,))
    if not memberships:
        return None
    active = next((item for item in memberships if item["clinic_id"] == result.get("active_clinic_id")), memberships[0])
    result.update(clinic_id=active["clinic_id"], clinic_name=active["name"], role=active["role"], memberships=memberships)
    if result.get("active_clinic_id") != active["clinic_id"]:
        db.execute("UPDATE auth_sessions SET active_clinic_id=? WHERE id=?", (active["clinic_id"], session_id))
    return result


def clear_session(cookie_header: str) -> None:
    cookies = SimpleCookie()
    try:
        cookies.load(cookie_header)
        db.execute("DELETE FROM auth_sessions WHERE id=?", (cookies["clinica_session"].value,))
    except (KeyError, ValueError):
        pass
