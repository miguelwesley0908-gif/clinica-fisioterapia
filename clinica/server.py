"""Servidor HTTP local e operações do MVP."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import traceback
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import date, datetime, time, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import perf_counter
from urllib.parse import parse_qs, urlencode, urlsplit

from . import auth, db, views

ROOT = Path(__file__).resolve().parent.parent
STATUSES = {"scheduled", "confirmed", "completed", "cancelled"}


class ValidationError(Exception):
    pass


def clean(form: dict[str, list[str]], key: str, default: str = "") -> str:
    return form.get(key, [default])[0].strip()


def require_text(form: dict[str, list[str]], key: str, label: str, minimum: int, maximum: int) -> str:
    value = clean(form, key)
    if not minimum <= len(value) <= maximum:
        raise ValidationError(f"{label}: informe entre {minimum} e {maximum} caracteres.")
    return value


def parse_date(raw: str, label: str) -> str:
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError as exc:
        raise ValidationError(f"Informe uma data válida para {label.lower()}.") from exc


def parse_email(raw: str, label: str = "E-mail") -> str:
    value = raw.strip()
    if value and (len(value) > 160 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value)):
        raise ValidationError(f"{label}: informe um endereço válido.")
    return value


def parse_int(raw: str, label: str, low: int, high: int) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValidationError(f"{label}: informe um número inteiro.") from exc
    if not low <= value <= high:
        raise ValidationError(f"{label}: informe um valor entre {low} e {high}.")
    return value


def parse_cents(raw: str) -> int:
    try:
        amount = Decimal(raw.replace(",", "."))
    except InvalidOperation as exc:
        raise ValidationError("Informe um valor válido para o serviço.") from exc
    if not amount.is_finite():
        raise ValidationError("Informe um valor válido para o serviço.")
    value = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if not 0 <= value <= 100_000_000:
        raise ValidationError("O valor do serviço precisa ficar entre R$ 0,00 e R$ 1.000.000,00.")
    return value


def check_unique(table: str, name: str, ignored_id: str = "") -> None:
    found = db.one(f"SELECT id FROM {table} WHERE name=? COLLATE NOCASE AND id!=?", (name, ignored_id))
    if found:
        noun = "serviço" if table == "services" else "profissional"
        raise ValidationError(f"Já existe um {noun} com esse nome.")


def check_availability(pro_id: str, starts: datetime, duration: int) -> None:
    person = db.one("SELECT * FROM professionals WHERE id=?", (pro_id,))
    if not person:
        raise ValidationError("Selecione um profissional cadastrado.")
    schedule = json.loads(person["availability_json"])
    slot = schedule.get(str((starts.weekday() + 1) % 7))  # weekday(): segunda=0; configuração legada: domingo=0
    if not slot or not slot["works"]:
        day_names = {0:"segunda-feira",1:"terça-feira",2:"quarta-feira",3:"quinta-feira",4:"sexta-feira",5:"sábado",6:"domingo"}
        raise ValidationError(f"{person['name']} não atende {day_names[starts.weekday()]}.")
    begin = time.fromisoformat(slot["start"])
    finish = time.fromisoformat(slot["end"])
    session_end = (starts + timedelta(minutes=duration)).time()
    if starts.time() < begin or session_end > finish or (starts + timedelta(minutes=duration)).date() != starts.date():
        raise ValidationError(f"O horário precisa ficar dentro da disponibilidade de {begin:%H:%M} a {finish:%H:%M}.")


def conflict(pro_id: str, starts: datetime, duration: int, ignored_id: str = "") -> bool:
    ends = starts + timedelta(minutes=duration)
    rows = db.many("SELECT id,starts_at,duration_minutes FROM appointments WHERE professional_id=? AND status!='cancelled' AND id!=?", (pro_id, ignored_id))
    for row in rows:
        other_start = datetime.fromisoformat(row["starts_at"])
        other_end = other_start + timedelta(minutes=row["duration_minutes"])
        if other_start < ends and starts < other_end:
            return True
    return False


class ClinicHandler(BaseHTTPRequestHandler):
    server_version = "ClinicaMVP/1.0"

    def log_message(self, fmt: str, *args) -> None:
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def _measured_request(self, method: str, handler) -> None:
        started = perf_counter()
        route = urlsplit(self.path).path.rstrip("/") or "/"
        if route.startswith("/pacientes/"):
            route = "/pacientes/:id"
        metrics = {"queries": 0, "pool_wait_ms": 0.0, "query_ms": 0.0}
        try:
            with db.request_scope() as metrics:
                handler()
        finally:
            total_ms = (perf_counter() - started) * 1000
            pool_wait_ms = metrics["pool_wait_ms"]
            query_ms = metrics["query_ms"]
            other_ms = max(0.0, total_ms - pool_wait_ms - query_ms)
            print(
                f"[performance] method={method} route={route} total_ms={total_ms:.1f} "
                f"db_queries={metrics['queries']} pool_wait_ms={pool_wait_ms:.1f} "
                f"db_query_ms={query_ms:.1f} other_ms={other_ms:.1f}"
            )

    def _html(self, body: str, code: int = 200) -> None:
        encoded = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(encoded)

    def _redirect(self, path: str, *, ok: str = "", error: str = "", cookie: str = "") -> None:
        parsed = urlsplit(path)
        safe_path = parsed.path if parsed.path.startswith("/") and not parsed.path.startswith("//") else "/"
        query = parse_qs(parsed.query)
        if ok:
            query["ok"] = [ok]
        if error:
            query["erro"] = [error]
        suffix = urlencode([(key, value) for key, values in query.items() for value in values])
        self.send_response(303)
        self.send_header("Location", safe_path + ("?" + suffix if suffix else ""))
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _back_path(self, fallback: str = "/") -> str:
        referrer = urlsplit(self.headers.get("Referer", ""))
        if referrer.path.startswith("/") and not referrer.path.startswith("//"):
            return referrer.path + ("?" + referrer.query if referrer.query else "")
        return fallback

    def _origin(self) -> str:
        return os.environ.get("CLINICA_PUBLIC_URL", f"http://127.0.0.1:{os.environ.get('CLINICA_PORT', '8010')}").rstrip("/")

    def _session_cookie(self, value: str, *, clear: bool = False) -> str:
        secure = "; Secure" if self._origin().startswith("https://") else ""
        age = "Max-Age=0" if clear else "Max-Age=604800"
        return f"clinica_session={value}; Path=/; HttpOnly; SameSite=Lax; {age}{secure}"

    def do_GET(self) -> None:
        self._measured_request("GET", self._handle_get)

    def _handle_get(self) -> None:
        parsed = urlsplit(self.path)
        path, params = parsed.path.rstrip("/") or "/", parse_qs(parsed.query)
        try:
            if path == "/health":
                try:
                    db.one("SELECT 1 AS n")
                except Exception:
                    traceback.print_exc()
                    self.send_error(503, "Serviço indisponível")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(b"ok")
                return
            if path in ("/static/app.css", "/static/app.js", "/static/favicon.svg"):
                asset = ROOT / "static" / Path(path).name
                data = asset.read_bytes()
                self.send_response(200)
                content_type = {".css":"text/css; charset=utf-8", ".js":"text/javascript; charset=utf-8", ".svg":"image/svg+xml"}[asset.suffix]
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                cache_policy = "public, max-age=31536000, immutable" if asset.suffix in (".css", ".js") else "public, max-age=86400"
                self.send_header("Cache-Control", cache_policy)
                self.end_headers()
                self.wfile.write(data)
                return
            if path in ("/login", "/cadastro", "/recuperar-senha", "/nova-senha", "/confirmar-email"):
                kind = {"/login":"login", "/cadastro":"cadastro", "/recuperar-senha":"recuperar", "/nova-senha":"nova-senha", "/confirmar-email":"confirmar"}[path]
                self._html(views.auth_page(kind, params))
                return
            if path == "/convite":
                session = auth.session(self.headers.get("Cookie", ""))
                token = params.get("token", [""])[0]
                self._html(views.invitation_accept_page(token, bool(session)))
                return
            session = auth.session(self.headers.get("Cookie", ""))
            if not session:
                self._redirect("/login")
                return
            self.current_session = session
            with db.request_scope(session["user_id"], session["clinic_id"], session["role"], session["email"]):
                if session["role"] == "reception" and (path in ("/anamnese", "/planos", "/evolucoes") or path.startswith("/pacientes/")):
                    self._html(views.layout("Acesso restrito", "Seu papel na clínica não permite abrir essa área clínica.", "", f'<p>{views.button("Voltar ao painel","/",kind="primary")}</p>'), 403)
                    return
                if path == "/":
                    body = views.render_dashboard(params)
                elif path == "/clinicas":
                    body = views.render_clinics(params, session)
                elif path == "/pacientes":
                    body = views.render_patients(params)
                elif path.startswith("/pacientes/"):
                    body = views.render_patient_profile(path.split("/", 2)[2], params)
                elif path == "/anamnese":
                    body = views.render_anamnesis(params)
                elif path == "/planos":
                    body = views.render_plans(params)
                elif path == "/evolucoes":
                    body = views.render_evolutions(params)
                elif path == "/servicos":
                    body = views.render_services(params)
                elif path == "/equipe":
                    body = views.render_team(params)
                else:
                    self._html(views.layout("Página não encontrada", "Este caminho não pertence ao MVP da clínica.", "", f'<p>{views.button("Voltar ao painel","/")}</p>'), 404)
                    return
                self._html(body)
        except Exception:
            traceback.print_exc()
            self._html(self._error_page("Não foi possível abrir esta tela", "Ocorreu um erro inesperado. Tente novamente."), 500)

    def do_POST(self) -> None:
        self._measured_request("POST", self._handle_post)

    def _handle_post(self) -> None:
        try:
            origin = self.headers.get("Origin", "")
            if origin and origin != self._origin():
                raise ValidationError("Origem da solicitação inválida.")
            length = int(self.headers.get("Content-Length", "0"))
            if length > 2_000_000:
                raise ValidationError("O formulário enviado é muito grande.")
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            form = parse_qs(raw, keep_blank_values=True)
            action = urlsplit(self.path).path
            public_actions = ("/actions/auth/entrar", "/actions/auth/cadastrar", "/actions/auth/recuperar", "/actions/auth/confirmar", "/actions/auth/redefinir")
            session = None if action in public_actions else auth.session(self.headers.get("Cookie", ""))
            if action not in public_actions and not session:
                self._redirect("/login")
                return
            self.current_session = session
            if session:
                with db.request_scope(session["user_id"], session["clinic_id"], session["role"], session["email"]):
                    self._dispatch(action, form)
            else:
                self._dispatch(action, form)
        except auth.AuthError as exc:
            self._redirect(self._back_path("/login"), error=str(exc))
        except ValidationError as exc:
            self._html(self._error_page("Revise as informações", str(exc), self._back_path()), 400)
        except sqlite3.IntegrityError as exc:
            message = "Este registro está ligado a outros dados e não pode ser removido."
            if "UNIQUE constraint failed" in str(exc):
                message = "Já existe um cadastro com esses dados únicos."
            self._html(self._error_page("Não foi possível salvar", message, self._back_path()), 400)
        except (sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            self._html(self._error_page("Não foi possível concluir a ação", str(exc), self._back_path()), 500)
        except Exception:
            traceback.print_exc()
            self._html(self._error_page("Não foi possível concluir a ação", "Ocorreu um erro inesperado. Tente novamente.", self._back_path()), 500)

    def _error_page(self, title: str, message: str, back: str = "/") -> str:
        content = f'<section class="panel error-panel"><span class="error-mark">!</span><h2>{views.esc(title)}</h2><p>{views.esc(message)}</p>{views.button("Voltar e revisar", back, kind="primary")}</section>'
        return views.layout(title, "A ação não foi concluída.", "/", content)

    def _dispatch(self, action: str, f: dict[str, list[str]]) -> None:
        if action == "/actions/auth/cadastrar":
            email = parse_email(clean(f, "email")).lower()
            password = clean(f, "password")
            clinic_name = clean(f, "clinic_name")
            invite_token = clean(f, "invite_token")
            if not email or len(password) < 8 or password != clean(f, "confirm_password") or (not invite_token and not 2 <= len(clinic_name) <= 120):
                raise ValidationError("Informe os dados da clínica ou use um convite, um e-mail válido e duas senhas iguais com pelo menos 8 caracteres.")
            metadata = {"clinic_name": clinic_name, "invite_token": invite_token}
            response = auth.api("POST", "signup", {"email": email, "password": password, "data": metadata}, redirect=self._origin() + "/confirmar-email")
            user = response.get("user")
            if not user:
                raise auth.AuthError("O Supabase não retornou a conta criada. Tente novamente.")
            auth.provision_signup(user, clinic_name, invite_token)
            if response.get("access_token"):
                session_id = auth.save_session(response, invite_token)
                self._redirect("/", cookie=self._session_cookie(session_id))
                return
            self._redirect("/login", ok="Cadastro iniciado. Confirme o e-mail enviado para entrar automaticamente.")
            return
        if action == "/actions/auth/entrar":
            email = parse_email(clean(f, "email")).lower()
            password = clean(f, "password")
            if not email or not password:
                raise ValidationError("Informe e-mail e senha.")
            data = auth.api("POST", "token?grant_type=password", {"email": email, "password": password})
            session_id = auth.save_session(data, clean(f, "invite_token"))
            self._redirect("/", cookie=self._session_cookie(session_id))
            return
        if action == "/actions/auth/confirmar":
            access_token = clean(f, "access_token")
            refresh_token = clean(f, "refresh_token")
            if not access_token or not refresh_token:
                raise ValidationError("O link de confirmação é inválido ou expirou.")
            session_id = auth.save_session({"access_token": access_token, "refresh_token": refresh_token})
            self._redirect("/", cookie=self._session_cookie(session_id))
            return
        if action == "/actions/auth/recuperar":
            email = parse_email(clean(f, "email")).lower()
            if not email:
                raise ValidationError("Informe seu e-mail.")
            auth.api("POST", "recover", {"email": email}, redirect=self._origin() + "/nova-senha")
            self._redirect("/login", ok="Se houver uma conta para este e-mail, você receberá um link para criar uma nova senha.")
            return
        if action == "/actions/auth/redefinir":
            password = clean(f, "password")
            if len(password) < 8 or password != clean(f, "confirm_password"):
                raise ValidationError("As senhas devem ser iguais e ter pelo menos 8 caracteres.")
            token = clean(f, "access_token")
            if not token:
                raise ValidationError("Abra o link de recuperação enviado por e-mail.")
            auth.api("PUT", "user", {"password": password}, token=token)
            auth.clear_session(self.headers.get("Cookie", ""))
            self._redirect("/login", ok="Senha atualizada. Entre com a nova senha.", cookie=self._session_cookie("", clear=True))
            return
        if action == "/actions/auth/sair":
            auth.clear_session(self.headers.get("Cookie", ""))
            self._redirect("/login", cookie=self._session_cookie("", clear=True))
            return
        if action == "/actions/convite/aceitar":
            session = self.current_session
            token = clean(f, "token")
            if not session or not token:
                raise auth.AuthError("Entre na sua conta para aceitar este convite.")
            clinic_id = auth.accept_invitation(session["user_id"], session["email"], token)
            if not auth.set_active_clinic(session["id"], session["user_id"], clinic_id):
                raise auth.AuthError("Não foi possível selecionar a clínica convidada.")
            self._redirect("/", ok="Convite aceito. Você entrou na nova clínica.")
            return
        if action == "/actions/clinica/selecionar":
            session = self.current_session
            clinic_id = clean(f, "clinic_id")
            if not auth.set_active_clinic(session["id"], session["user_id"], clinic_id):
                raise auth.AuthError("Sua conta não participa dessa clínica.")
            self._redirect("/", ok="Clínica ativa alterada.")
            return
        if action == "/actions/clinica/convidar":
            session = self.current_session
            if not session or session["role"] not in ("owner", "admin"):
                raise auth.AuthError("Somente o proprietário ou administrador pode convidar pessoas.")
            email = parse_email(clean(f, "email"), "E-mail do convite").lower()
            role = clean(f, "role")
            professional_id = clean(f, "professional_id")
            if not email:
                raise ValidationError("Informe o e-mail da pessoa convidada.")
            if professional_id and not db.one("SELECT id FROM professionals WHERE id=?", (professional_id,)):
                raise ValidationError("Selecione um profissional cadastrado nesta clínica.")
            _, token = auth.create_invitation(session["user_id"], email, role, professional_id)
            link = self._origin() + "/convite?token=" + token
            body = views.render_team({"invite_link": [link], "ok": ["Convite criado."]})
            self._html(body)
            return
        session = self.current_session
        if session and session["role"] == "reception" and action.startswith(("/actions/anamnese/", "/actions/plano/", "/actions/evolucao/")):
            raise auth.AuthError("Seu papel na clínica não permite alterar prontuários clínicos.")
        if action.startswith(("/actions/profissional/", "/actions/servico/")) and session and session["role"] not in ("owner", "admin"):
            raise auth.AuthError("Somente o proprietário ou administrador pode alterar equipe e serviços.")
        if action == "/actions/paciente/salvar":
            pid = clean(f, "id")
            name = require_text(f, "name", "Nome", 3, 120)
            phone = clean(f, "phone")
            email = parse_email(clean(f, "email"))
            birth = clean(f, "birth_date")
            birth = parse_date(birth, "Data de nascimento") if birth else None
            notes = clean(f, "notes")
            if len(phone) > 30 or len(notes) > 1000:
                raise ValidationError("Telefone ou observações excedem o tamanho permitido.")
            if pid:
                db.execute("UPDATE patients SET name=?,phone=?,email=?,birth_date=?,notes=? WHERE id=?", (name, phone, email, birth, notes, pid))
                destination = f"/pacientes/{pid}"
            else:
                pid = db.new_id()
                db.execute("INSERT INTO patients(id,name,phone,email,birth_date,notes,registered_at) VALUES(?,?,?,?,?,?,?)", (pid,name,phone,email,birth,notes,datetime.now().isoformat(timespec="seconds")))
                destination = f"/pacientes/{pid}"
            self._redirect(destination, ok="Paciente salvo."); return

        if action == "/actions/paciente/excluir":
            db.execute("DELETE FROM patients WHERE id=?", (clean(f,"id"),))
            self._redirect("/pacientes", ok="Paciente e dados vinculados excluídos."); return

        if action == "/actions/agendamento/salvar":
            aid = clean(f,"id")
            patient = db.one("SELECT id FROM patients WHERE id=?", (clean(f,"patient_id"),))
            if not patient: raise ValidationError("Selecione um paciente cadastrado.")
            service = db.one("SELECT * FROM services WHERE id=?", (clean(f,"service_id"),))
            if not service: raise ValidationError("Selecione um serviço cadastrado.")
            professional = db.one("SELECT * FROM professionals WHERE id=?", (clean(f,"professional_id"),))
            if not professional: raise ValidationError("Selecione um profissional cadastrado.")
            old = db.one("SELECT * FROM appointments WHERE id=?", (aid,)) if aid else None
            if not service["is_active"] and (not old or old["service_id"] != service["id"]):
                raise ValidationError("Selecione um serviço ativo.")
            if not professional["is_active"] and (not old or old["professional_id"] != professional["id"]):
                raise ValidationError("Selecione um profissional ativo.")
            if service["price_cents"] is None and (not old or old["service_id"] != service["id"]):
                raise ValidationError("Defina o valor deste serviço antes de usá-lo em um novo agendamento.")
            day = parse_date(clean(f,"date"), "Data")
            try:
                starts = datetime.combine(date.fromisoformat(day), time.fromisoformat(clean(f,"time")))
            except ValueError as exc:
                raise ValidationError("Informe um horário de início válido.") from exc
            duration = parse_int(clean(f,"duration_minutes"),"Duração",15,240)
            state = clean(f,"status","scheduled")
            if state not in STATUSES: raise ValidationError("Selecione um status válido.")
            notes = clean(f,"notes")
            if len(notes) > 1000: raise ValidationError("As observações podem ter até 1.000 caracteres.")
            if state != "cancelled":
                check_availability(professional["id"], starts, duration)
                if conflict(professional["id"], starts, duration, aid):
                    raise ValidationError("Este horário conflita com outra sessão.")
            if old and old["service_id"] == service["id"]:
                procedure, price = old["procedure_snapshot"], old["price_cents_snapshot"]
            else:
                procedure, price = service["name"], service["price_cents"]
            values = (clean(f,"patient_id"), professional["id"], service["id"], procedure, price, starts.isoformat(timespec="minutes"), duration, state, notes)
            if old:
                db.execute("UPDATE appointments SET patient_id=?,professional_id=?,service_id=?,procedure_snapshot=?,price_cents_snapshot=?,starts_at=?,duration_minutes=?,status=?,notes=? WHERE id=?", (*values,aid))
            else:
                db.execute("INSERT INTO appointments(id,patient_id,professional_id,service_id,procedure_snapshot,price_cents_snapshot,starts_at,duration_minutes,status,notes) VALUES(?,?,?,?,?,?,?,?,?,?)", (db.new_id(),*values))
            back_date = clean(f,"return_date",day) or day
            self._redirect("/?data="+back_date, ok="Agendamento salvo."); return

        if action == "/actions/agendamento/cancelar":
            changed = db.execute("UPDATE appointments SET status='cancelled' WHERE id=? AND status!='cancelled'", (clean(f,"id"),))
            self._redirect("/?data="+(clean(f,"return_date") or date.today().isoformat()), ok="Agendamento cancelado." if changed else "O agendamento já estava cancelado."); return

        if action == "/actions/anamnese/salvar":
            rid = clean(f,"id"); pid = clean(f,"patient_id")
            if not db.one("SELECT id FROM patients WHERE id=?", (pid,)): raise ValidationError("Selecione um paciente cadastrado.")
            evaluation = parse_date(clean(f,"evaluation_date"),"Data da avaliação")
            complaint = require_text(f,"main_complaint","Queixa principal",3,2000)
            onset, history, restrictions, goals = (clean(f,k) for k in ("symptom_onset","health_history","restrictions","goals"))
            if len(onset)>300 or len(history)>3000 or len(restrictions)>2000 or len(goals)>2000: raise ValidationError("Um dos campos excede o limite permitido.")
            existing = db.one("SELECT id FROM anamneses WHERE patient_id=? AND id!=?",(pid,rid))
            if existing: raise ValidationError("Este paciente já tem uma anamnese. Edite o registro existente.")
            if rid:
                db.execute("UPDATE anamneses SET patient_id=?,evaluation_date=?,main_complaint=?,symptom_onset=?,health_history=?,restrictions=?,goals=? WHERE id=?",(pid,evaluation,complaint,onset,history,restrictions,goals,rid))
            else:
                db.execute("INSERT INTO anamneses VALUES(?,?,?,?,?,?,?,?)",(db.new_id(),pid,evaluation,complaint,onset,history,restrictions,goals))
            self._redirect(f"/pacientes/{pid}",ok="Anamnese salva."); return

        if action == "/actions/anamnese/excluir":
            db.execute("DELETE FROM anamneses WHERE id=?",(clean(f,"id"),)); self._redirect("/anamnese",ok="Anamnese excluída."); return

        if action == "/actions/plano/salvar":
            rid=clean(f,"id"); pid=clean(f,"patient_id")
            if not db.one("SELECT 1 FROM anamneses WHERE patient_id=?",(pid,)): raise ValidationError("Registre a anamnese antes de criar um plano.")
            start=parse_date(clean(f,"start_date"),"Início do plano")
            goals=require_text(f,"goals","Objetivos",3,3000); procedures=require_text(f,"procedures","Procedimentos",3,2000); frequency=require_text(f,"frequency","Frequência",2,120)
            planned=parse_int(clean(f,"planned_sessions"),"Quantidade",1,100)
            review=clean(f,"review_date"); review=parse_date(review,"Data de revisão") if review else None
            notes=clean(f,"notes")
            if len(notes)>2000: raise ValidationError("As observações podem ter até 2.000 caracteres.")
            if db.one("SELECT 1 FROM treatment_plans WHERE patient_id=? AND id!=?",(pid,rid)): raise ValidationError("Este paciente já tem um plano. Edite o plano existente.")
            vals=(pid,start,goals,procedures,frequency,planned,review,notes)
            if rid: db.execute("UPDATE treatment_plans SET patient_id=?,start_date=?,goals=?,procedures=?,frequency=?,planned_sessions=?,review_date=?,notes=? WHERE id=?",(*vals,rid))
            else: db.execute("INSERT INTO treatment_plans VALUES(?,?,?,?,?,?,?,?,?)",(db.new_id(),*vals))
            self._redirect(f"/pacientes/{pid}",ok="Plano de atendimento salvo."); return

        if action == "/actions/plano/excluir":
            db.execute("DELETE FROM treatment_plans WHERE id=?",(clean(f,"id"),)); self._redirect("/planos",ok="Plano e evoluções vinculadas excluídos."); return

        if action == "/actions/evolucao/salvar":
            rid=clean(f,"id"); plan=db.one("SELECT * FROM treatment_plans WHERE id=?",(clean(f,"plan_id"),))
            if not plan: raise ValidationError("Selecione um plano de atendimento.")
            session_date=parse_date(clean(f,"session_date"),"Data da sessão")
            number=parse_int(clean(f,"session_number"),"Número da sessão",1,1000)
            procedures=require_text(f,"procedures_performed","Procedimentos realizados",3,3000)
            response,notes=clean(f,"patient_response"),clean(f,"notes")
            if len(response)>3000 or len(notes)>2000: raise ValidationError("A resposta ou as observações excedem o limite permitido.")
            values=(plan["id"],plan["patient_id"],session_date,number,procedures,response,notes)
            if rid: db.execute("UPDATE evolutions SET plan_id=?,patient_id=?,session_date=?,session_number=?,procedures_performed=?,patient_response=?,notes=? WHERE id=?",(*values,rid))
            else: db.execute("INSERT INTO evolutions VALUES(?,?,?,?,?,?,?,?)",(db.new_id(),*values))
            self._redirect(f"/pacientes/{plan['patient_id']}",ok="Evolução salva."); return

        if action == "/actions/evolucao/excluir":
            db.execute("DELETE FROM evolutions WHERE id=?",(clean(f,"id"),)); self._redirect("/evolucoes",ok="Evolução excluída."); return

        if action == "/actions/servico/salvar":
            sid=clean(f,"id"); name=require_text(f,"name","Nome do serviço",3,120); check_unique("services",name,sid)
            description=clean(f,"description")
            if len(description)>1000: raise ValidationError("A descrição pode ter até 1.000 caracteres.")
            duration=parse_int(clean(f,"duration_minutes"),"Duração",15,240); price=parse_cents(clean(f,"price"))
            if sid: db.execute("UPDATE services SET name=?,description=?,duration_minutes=?,price_cents=? WHERE id=?",(name,description,duration,price,sid))
            else: db.execute("INSERT INTO services(id,name,description,duration_minutes,price_cents) VALUES(?,?,?,?,?)",(db.new_id(),name,description,duration,price))
            self._redirect("/servicos",ok="Serviço salvo."); return

        if action == "/actions/servico/alternar":
            db.execute("UPDATE services SET is_active=1-is_active WHERE id=?",(clean(f,"id"),)); self._redirect("/servicos",ok="Disponibilidade do serviço atualizada."); return

        if action == "/actions/profissional/salvar":
            pid=clean(f,"id"); name=require_text(f,"name","Nome do profissional",3,120); check_unique("professionals",name,pid)
            phone=clean(f,"phone"); email=parse_email(clean(f,"email"),"E-mail do profissional")
            if len(phone)>30: raise ValidationError("O telefone pode ter até 30 caracteres.")
            schedule={}
            for day in range(7):
                works=clean(f,f"day_{day}_works")=="1"
                start=clean(f,f"day_{day}_start","08:00"); end=clean(f,f"day_{day}_end","18:00")
                try: start_time,end_time=time.fromisoformat(start),time.fromisoformat(end)
                except ValueError as exc: raise ValidationError("Informe horários válidos para a disponibilidade semanal.") from exc
                if works and start_time>=end_time: raise ValidationError("A hora final precisa ser posterior à hora inicial.")
                schedule[str(day)]={"works":works,"start":start,"end":end}
            encoded=__import__("json").dumps(schedule,ensure_ascii=False)
            if pid: db.execute("UPDATE professionals SET name=?,phone=?,email=?,availability_json=? WHERE id=?",(name,phone,email,encoded,pid))
            else: db.execute("INSERT INTO professionals(id,name,phone,email,availability_json) VALUES(?,?,?,?,?)",(db.new_id(),name,phone,email,encoded))
            self._redirect("/equipe",ok="Profissional salvo."); return

        if action == "/actions/profissional/alternar":
            db.execute("UPDATE professionals SET is_active=1-is_active WHERE id=?",(clean(f,"id"),)); self._redirect("/equipe",ok="Disponibilidade do profissional atualizada."); return

        self._redirect("/", error="A ação solicitada não foi encontrada.")


def run() -> None:
    db.init_db()
    host = "127.0.0.1"
    port = int(os.environ.get("CLINICA_PORT", "8010"))
    server = ThreadingHTTPServer((host, port), ClinicHandler)
    print(f"\nClínica MVP disponível em http://{host}:{port}")
    print(f"Banco SQLite: {db.DB_PATH}")
    print("Pressione Ctrl+C para encerrar.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
    finally:
        server.server_close()
