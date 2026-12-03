"""Autenticação da aplicação local por um projeto Supabase configurável."""

from __future__ import annotations

import json
import os
import secrets
import time
from http.cookies import SimpleCookie
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from . import db


class AuthError(Exception):
    pass


def allowed(email: str) -> bool:
    configured_emails = {item.strip().lower() for item in os.environ.get("CLINICA_ALLOWED_EMAILS", "").split(",") if item.strip()}
    if not configured_emails:
        return not os.environ.get("VERCEL")  # Produção exige uma lista explícita.
    return email.strip().lower() in configured_emails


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


def save_session(data: dict) -> str:
    user = data.get("user") or api("GET", "user", token=data["access_token"])
    if not user.get("id") or not user.get("email"):
        raise AuthError("Não foi possível validar a conta confirmada.")
    if not allowed(user["email"]):
        raise AuthError("Esta conta não tem acesso à clínica.")
    session_id = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO auth_sessions(id,user_id,email,access_token,refresh_token,expires_at) VALUES(?,?,?,?,?,?)",
        (session_id, user["id"], user["email"], data["access_token"], data["refresh_token"], int(time.time()) + int(data.get("expires_in", 3600))),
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
    if not allowed(result["email"]):
        db.execute("DELETE FROM auth_sessions WHERE id=?", (session_id,))
        return None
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
    return result


def clear_session(cookie_header: str) -> None:
    cookies = SimpleCookie()
    try:
        cookies.load(cookie_header)
        db.execute("DELETE FROM auth_sessions WHERE id=?", (cookies["clinica_session"].value,))
    except (KeyError, ValueError):
        pass
