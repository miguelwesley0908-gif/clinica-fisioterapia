"""Renderização HTML do MVP, sem dependências externas."""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from html import escape
from urllib.parse import urlencode

from . import db

DAY_NAMES = {0: "segunda-feira", 1: "terça-feira", 2: "quarta-feira", 3: "quinta-feira", 4: "sexta-feira", 5: "sábado", 6: "domingo"}
DAY_SHORT = {0: "Seg", 1: "Ter", 2: "Qua", 3: "Qui", 4: "Sex", 5: "Sáb", 6: "Dom"}
MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
STATUS = {"scheduled": ("Agendado", "scheduled"), "confirmed": ("Confirmado", "confirmed"), "completed": ("Concluído", "completed"), "cancelled": ("Cancelado", "cancelled")}


def esc(value: object) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def money(cents: int | None) -> str:
    if cents is None:
        return "A definir"
    value = cents / 100
    whole, fractional = f"{value:,.2f}".split(".")
    return f"R$ {whole.replace(',', '.')},{fractional}"


def date_pt(raw: str | date | None, short: bool = False) -> str:
    if not raw:
        return "Não informado"
    try:
        value = raw if isinstance(raw, date) else date.fromisoformat(str(raw)[:10])
        return f"{value.day:02d}/{value.month:02d}/{value.year}" if short else f"{value.day} de {MONTHS[value.month - 1]} de {value.year}"
    except (ValueError, TypeError):
        return esc(raw)


def date_long(value: date) -> str:
    weekday = DAY_NAMES[value.weekday()]
    weekday = weekday[0].upper() + weekday[1:]
    return f"{weekday}, {value.day} de {MONTHS[value.month - 1]}"


def dt_pt(raw: str) -> str:
    try:
        return datetime.fromisoformat(raw).strftime("%d/%m/%Y às %H:%M")
    except (ValueError, TypeError):
        return esc(raw)


def initials(name: str) -> str:
    return "".join(word[0].upper() for word in name.split()[:2]) or "?"


def status_pill(value: str) -> str:
    label, css = STATUS.get(value, (value, "scheduled"))
    return f'<span class="status {css}">{esc(label)}</span>'


def button(label: str, href: str | None = None, *, kind: str = "secondary", submit: bool = False, extra: str = "") -> str:
    cls = f"button {kind}"
    if href is not None:
        return f'<a class="{cls}" href="{esc(href)}" {extra}>{label}</a>'
    typ = "submit" if submit else "button"
    return f'<button class="{cls}" type="{typ}" {extra}>{label}</button>'


def inp(label: str, name: str, value: object = "", *, kind: str = "text", required: bool = False, hint: str = "", attrs: str = "") -> str:
    req = " required" if required else ""
    hint_html = f'<small>{esc(hint)}</small>' if hint else ""
    return f'<label class="field">{esc(label)}<input type="{kind}" name="{esc(name)}" value="{esc(value)}"{req} {attrs}>{hint_html}</label>'


def area(label: str, name: str, value: object = "", *, rows: int = 3, required: bool = False, hint: str = "", attrs: str = "") -> str:
    req = " required" if required else ""
    hint_html = f'<small>{esc(hint)}</small>' if hint else ""
    return f'<label class="field field-wide">{esc(label)}<textarea name="{esc(name)}" rows="{rows}"{req} {attrs}>{esc(value)}</textarea>{hint_html}</label>'


def select_field(label: str, name: str, options: list[tuple[str, str]], selected: str = "", *, required: bool = False) -> str:
    req = " required" if required else ""
    opts = [] if options and options[0][0] == "" else ['<option value="">Selecione</option>']
    for value, caption in options:
        picked = " selected" if value == str(selected) else ""
        opts.append(f'<option value="{esc(value)}"{picked}>{esc(caption)}</option>')
    return f'<label class="field">{esc(label)}<select name="{esc(name)}"{req}>{"".join(opts)}</select></label>'


def form_actions(cancel: str, save: str = "Salvar alterações") -> str:
    return f'<div class="form-actions">{button("Cancelar", cancel)}{button(esc(save), kind="primary", submit=True)}</div>'


def notice(params: dict[str, list[str]] | None) -> str:
    if not params:
        return ""
    error = params.get("erro", [""])[0]
    success = params.get("ok", [""])[0]
    if error:
        return f'<div class="notice error" role="alert">{esc(error)}</div>'
    if success:
        return f'<div class="notice success" role="status">{esc(success)}</div>'
    return ""


def auth_page(kind: str, params: dict[str, list[str]] | None = None) -> str:
    pages = {
        "login": ("Entrar na clínica", "Acesse seu espaço de trabalho.", "/actions/auth/entrar", "Entrar"),
        "cadastro": ("Criar conta", "Confirme seu e-mail para entrar automaticamente.", "/actions/auth/cadastrar", "Criar conta"),
        "recuperar": ("Recuperar senha", "Enviaremos um link para definir uma nova senha.", "/actions/auth/recuperar", "Enviar link"),
        "nova-senha": ("Nova senha", "Defina e confirme sua nova senha.", "/actions/auth/redefinir", "Salvar nova senha"),
        "confirmar": ("Confirmando e-mail", "Estamos concluindo seu cadastro.", "", ""),
    }
    title, subtitle, action, submit = pages[kind]
    email = inp("E-mail", "email", kind="email", required=True, attrs='autocomplete="email" maxlength="160"')
    password = inp("Senha", "password", kind="password", required=True, attrs='autocomplete="current-password" minlength="8"')
    confirm = inp("Confirmar senha", "confirm_password", kind="password", required=True, attrs='autocomplete="new-password" minlength="8"')
    if kind == "login":
        token = params.get("convite", [""])[0] if params else ""
        hidden = f'<input type="hidden" name="invite_token" value="{esc(token)}">' if token else ""
        fields = email + password + hidden
        query = "?convite=" + esc(token) if token else ""
        links = f'<a href="/recuperar-senha">Esqueceu a senha?</a><a href="/cadastro{query}">Fazer cadastro</a>'
    elif kind == "cadastro":
        token = params.get("convite", [""])[0] if params else ""
        hidden = f'<input type="hidden" name="invite_token" value="{esc(token)}">' if token else ""
        clinic = "" if token else inp("Nome da clínica", "clinic_name", required=True, attrs='minlength="2" maxlength="120" autocomplete="organization"')
        fields = clinic + email + password.replace('current-password', 'new-password') + confirm + hidden
        links = f'<a href="/login{"?convite=" + esc(token) if token else ""}">Já tenho uma conta</a>'
    elif kind == "recuperar":
        fields = email
        links = '<a href="/login">Voltar ao login</a>'
    elif kind == "nova-senha":
        fields = password.replace('current-password', 'new-password') + confirm + '<input type="hidden" name="access_token" id="recovery-token">'
        links = '<a href="/login">Voltar ao login</a>'
    else:
        fields, links = "", '<a href="/login">Voltar ao login</a>'
    form = f'<form method="post" action="{action}" class="auth-form">{fields}<button class="button primary" type="submit">{submit}</button></form>' if action else '<p id="auth-callback-message" class="auth-pending" role="status">Verificando o link de confirmação…</p>'
    if kind == "nova-senha":
        form = '<p id="recovery-message" class="notice error" hidden>Abra o link enviado por e-mail para criar uma nova senha.</p>' + form
    return f'''<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#20343b"><link rel="icon" type="image/svg+xml" href="/static/favicon.svg"><title>{esc(title)} | Clínica</title>
<link rel="stylesheet" href="/static/app.css?v=20261204-1"><script src="/static/app.js?v=20261204-1" defer></script></head>
<body class="auth-body" data-auth-page="{kind}"><main class="auth-shell"><div class="auth-intro"><div class="auth-brand"><span class="auth-brand-mark">✳</span><span>Clínica<small>FISIOTERAPIA</small></span></div><p>Um espaço organizado para acompanhar cada atendimento com cuidado.</p></div>
<section class="auth-card"><span class="auth-eyebrow">Acesso à clínica</span><h1>{esc(title)}</h1><p class="auth-subtitle">{esc(subtitle)}</p>{notice(params)}{form}<nav class="auth-links" aria-label="Acesso à conta">{links}</nav></section></main></body></html>'''


def invitation_accept_page(token: str, signed_in: bool) -> str:
    safe_token = esc(token)
    if not token:
        body = '<p class="notice error">O link do convite está incompleto.</p><nav class="auth-links"><a href="/login">Entrar</a></nav>'
    elif signed_in:
        body = f'''<p class="auth-subtitle">Ao aceitar, sua conta passará a acessar os dados da clínica que enviou este convite. Você poderá alternar entre as clínicas da sua conta.</p><form method="post" action="/actions/convite/aceitar" class="auth-form"><input type="hidden" name="token" value="{safe_token}"><button class="button primary" type="submit">Aceitar convite</button></form>'''
    else:
        body = f'''<p class="auth-subtitle">Você recebeu um convite para participar de uma clínica. Crie sua conta com o e-mail que recebeu o convite ou entre na conta existente.</p><nav class="auth-links"><a href="/cadastro?convite={safe_token}">Criar conta e aceitar</a><a href="/login?convite={safe_token}">Entrar e aceitar</a></nav>'''
    return f'''<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Convite | Clínica</title><link rel="stylesheet" href="/static/app.css?v=20261204-1"></head><body class="auth-body"><main class="auth-shell"><div class="auth-intro"><div class="auth-brand"><span class="auth-brand-mark">✳</span><span>Clínica<small>FISIOTERAPIA</small></span></div><p>Um espaço organizado para acompanhar cada atendimento com cuidado.</p></div><section class="auth-card"><span class="auth-eyebrow">Acesso à clínica</span><h1>Convite para participar</h1>{body}</section></main></body></html>'''


def layout(title: str, subtitle: str, path: str, content: str, params: dict[str, list[str]] | None = None, *, today_count: int | None = None) -> str:
    today = date.today()
    if today_count is None:
        tomorrow = (today + timedelta(days=1)).isoformat()
        today_count = db.one(
            "SELECT COUNT(*) AS n FROM appointments WHERE starts_at>=? AND starts_at<? AND status!='cancelled'",
            (today.isoformat(), tomorrow),
        )["n"]
    clinic = db.one("SELECT name FROM clinics WHERE id=?", (db.current_clinic_id(),)) if db.current_clinic_id() else None
    nav = [
        ("/", "▦", "Visão geral"), ("/pacientes", "♡", "Pacientes"),
        ("/anamnese", "✳", "Anamnese"), ("/planos", "▤", "Planos de atendimento"),
        ("/evolucoes", "↗", "Evoluções"), ("/servicos", "⌂", "Serviços"),
        ("/equipe", "♧", "Profissionais"),
    ]
    links = []
    for href, icon, label in nav:
        active = " active" if path == href or (href == "/pacientes" and path.startswith("/pacientes/")) else ""
        count = f'<span class="nav-count">{today_count}</span>' if href == "/" and today_count else ""
        links.append(f'<a class="nav-link{active}" href="{href}"><span class="nav-icon" aria-hidden="true">{icon}</span><span>{label}</span>{count}</a>')
    return f'''<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#20343b"><link rel="icon" type="image/svg+xml" href="/static/favicon.svg"><title>{esc(title)} | Clínica</title>
<link rel="stylesheet" href="/static/app.css?v=20261204-1"><script src="/static/app.js?v=20261204-1" defer></script></head><body>
<div class="shell"><aside class="sidebar"><a href="/" class="brand"><span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 40 40"><path d="M20 33S7 25 7 16a7 7 0 0 1 13-3 7 7 0 0 1 13 3c0 9-13 17-13 17Z"/><path d="M12 20h5l2-4 3 9 2-5h5"/></svg></span><span class="brand-copy"><strong>Clínica</strong><small>FISIOTERAPIA</small></span></a>
<div class="nav-caption">Espaço de trabalho</div><nav aria-label="Navegação principal">{''.join(links)}</nav>
<div class="sidebar-bottom"><form method="post" action="/actions/auth/sair"><button class="logout-button" type="submit">Sair da conta</button></form></div></aside>
<main class="main"><header class="mobile-head"><a href="/" class="mobile-brand"><span class="mobile-brand-mark" aria-hidden="true">C</span><span>Clínica<small>Fisioterapia</small></span></a><details class="mobile-menu"><summary><span>Menu</span><span class="menu-glyph" aria-hidden="true">☰</span></summary><nav aria-label="Navegação móvel">{''.join(links)}</nav></details></header>
<div class="page-wrap"><div class="page-head"><div><p class="breadcrumb"><a href="/clinicas">{esc(clinic['name'] if clinic else 'Clínica')}</a> <span>/</span> {esc(title)}</p><h1>{esc(title)}</h1><p class="subtitle">{esc(subtitle)}</p></div></div>{notice(params)}{content}
<footer class="footer-note">{'Registros armazenados no banco da clínica.' if db.POSTGRES_ENABLED else 'Seus registros ficam em um arquivo SQLite neste computador.'}</footer></div></main></div></body></html>'''


def appointments_for(start: date, end: date, service: str = "", professional: str = "", status: str = ""):
    sql = """SELECT a.*,p.name AS patient_name,pr.name AS professional_name,s.name AS service_name
             FROM appointments a JOIN patients p ON p.id=a.patient_id
             JOIN professionals pr ON pr.id=a.professional_id JOIN services s ON s.id=a.service_id
             WHERE a.starts_at>=? AND a.starts_at<?"""
    args: list[object] = [start.isoformat(), end.isoformat()]
    if service:
        sql += " AND a.service_id=?"; args.append(service)
    if professional:
        sql += " AND a.professional_id=?"; args.append(professional)
    if status:
        sql += " AND a.status=?"; args.append(status)
    sql += " ORDER BY a.starts_at"
    return db.many(sql, tuple(args))


def appointment_item(item, *, show_date: bool = False) -> str:
    stamp = datetime.fromisoformat(item["starts_at"])
    date_label = f'<span class="appointment-date">{DAY_SHORT[stamp.weekday()]} · {stamp.day:02d}/{stamp.month:02d}</span>' if show_date else ""
    return f'''<article class="appointment-item">
      <div class="time-col"><strong>{stamp:%H:%M}</strong><span>{stamp:%H:%M}–{(stamp + timedelta(minutes=item['duration_minutes'])):%H:%M}</span></div>
      <div class="timeline"><i class="timeline-dot {esc(item['status'])}"></i></div>
      <div class="appointment-copy"><div class="appointment-heading">{date_label}<a href="/pacientes/{esc(item['patient_id'])}">{esc(item['patient_name'])}</a>{status_pill(item['status'])}</div>
      <p>{esc(item['procedure_snapshot'])} <span>com {esc(item['professional_name'])}</span></p></div>
      <div class="item-actions"><a href="/?editar={esc(item['id'])}&data={stamp.date().isoformat()}" aria-label="Editar agendamento de {esc(item['patient_name'])}" title="Editar">Editar</a>
      {'' if item['status']=='cancelled' else f'<form method="post" action="/actions/agendamento/cancelar" onsubmit="return confirm(\'Cancelar este agendamento?\')"><input type="hidden" name="id" value="{esc(item["id"])}"><input type="hidden" name="return_date" value="{stamp.date().isoformat()}"><button type="submit" class="link-danger">Cancelar</button></form>'}</div>
    </article>'''


def appointment_form(params: dict[str, list[str]], base_date: date) -> str:
    edit_id = params.get("editar", [""])[0]
    record = db.one("SELECT * FROM appointments WHERE id=?", (edit_id,)) if edit_id else None
    if edit_id and not record:
        return '<div class="notice error">Esse agendamento não foi encontrado.</div>'
    creating = not bool(record)
    dt = datetime.fromisoformat(record["starts_at"]) if record else datetime.combine(base_date, time(9, 0))
    patients = db.many("SELECT id,name FROM patients ORDER BY name COLLATE NOCASE")
    professionals = db.many("SELECT id,name,is_active FROM professionals WHERE is_active=1 OR id=? ORDER BY name COLLATE NOCASE", ((record["professional_id"] if record else ""),))
    services = db.many("SELECT id,name,price_cents,is_active,duration_minutes FROM services WHERE is_active=1 OR id=? ORDER BY name COLLATE NOCASE", ((record["service_id"] if record else ""),))
    patient_options = [(p["id"], p["name"]) for p in patients]
    professional_options = [(p["id"], p["name"] + (" (inativo)" if not p["is_active"] else "")) for p in professionals]
    service_options = [(s["id"], f"{s['name']} · {money(s['price_cents'])}" + (" (inativo)" if not s["is_active"] else "")) for s in services]
    selected_patient = record["patient_id"] if record else params.get("paciente", [""])[0]
    selected_prof = record["professional_id"] if record else (professionals[0]["id"] if professionals else "")
    selected_service = record["service_id"] if record else ""
    service_select = ['<label class="field">Serviço<select name="service_id" id="appointment-service" required><option value="">Selecione</option>']
    for service in services:
        picked = " selected" if service["id"] == selected_service else ""
        service_select.append(f'<option value="{esc(service["id"])}" data-duration="{service["duration_minutes"]}"{picked}>{esc(service["name"])} · {esc(money(service["price_cents"]))}</option>')
    service_select.append('</select></label>')
    status_options = [(key, value[0]) for key, value in STATUS.items()]
    form = f'''<section class="form-card modal-card"><div class="section-head"><div><span class="section-kicker">AGENDA DA CLÍNICA</span><h2>{'Novo agendamento' if creating else 'Editar agendamento'}</h2></div><a class="close-link" href="/?data={base_date.isoformat()}" aria-label="Fechar">×</a></div>
    <p class="helper">O serviço e o valor praticado no dia ficam registrados no histórico.</p>
    <form method="post" action="/actions/agendamento/salvar" class="form-grid"><input type="hidden" name="id" value="{esc(record['id'] if record else '')}"><input type="hidden" name="return_date" value="{base_date.isoformat()}">
    {select_field('Paciente','patient_id',patient_options,selected_patient,required=True)}{select_field('Profissional','professional_id',professional_options,selected_prof,required=True)}{''.join(service_select)}
    {inp('Data','date',dt.date().isoformat(),kind='date',required=True)}{inp('Horário de início','time',dt.strftime('%H:%M'),kind='time',required=True)}{inp('Duração (minutos)','duration_minutes',record['duration_minutes'] if record else 50,kind='number',required=True,attrs='id="appointment-duration" min="15" max="240" step="5"')}
    {select_field('Status','status',status_options,record['status'] if record else 'scheduled',required=True)}{area('Observações','notes',record['notes'] if record else '',rows=2)}
    {form_actions(f'/?data={base_date.isoformat()}','Salvar agendamento')}</form></section>'''
    return form


def render_dashboard(params: dict[str, list[str]]) -> str:
    try:
        selected = date.fromisoformat(params.get("data", [date.today().isoformat()])[0])
    except ValueError:
        selected = date.today()
    mode = params.get("modo", ["dia"])[0]
    mode = mode if mode in ("dia", "semana") else "dia"
    start = selected if mode == "dia" else selected - timedelta(days=selected.weekday())
    end = start + timedelta(days=1 if mode == "dia" else 7)
    service_id = params.get("servico", [""])[0]
    professional_id = params.get("profissional", [""])[0]
    status = params.get("status", [""])[0]
    appts = appointments_for(start, end, service_id, professional_id, status)
    today = date.today()
    month_start = today.replace(day=1)
    next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    tomorrow = today + timedelta(days=1)
    stats = db.one("""SELECT
      (SELECT COUNT(*) FROM patients) patients_count,
      (SELECT COUNT(*) FROM appointments WHERE starts_at>=? AND starts_at<? AND status!='cancelled') today_count,
      month_stats.month_count,
      month_stats.month_revenue
      FROM (
        SELECT COUNT(*) month_count,COALESCE(SUM(price_cents_snapshot),0) month_revenue
        FROM appointments
        WHERE status='completed' AND starts_at>=? AND starts_at<?
      ) month_stats""", (
        today.isoformat(), tomorrow.isoformat(),
        month_start.isoformat(), next_month.isoformat(),
    ))
    patients_count = stats["patients_count"]
    today_count = stats["today_count"]
    month_data = {"n": stats["month_count"], "revenue": stats["month_revenue"]}
    next_one = db.one("""SELECT a.*,p.name patient_name,pr.name professional_name,s.name service_name
      FROM appointments a JOIN patients p ON p.id=a.patient_id JOIN professionals pr ON pr.id=a.professional_id JOIN services s ON s.id=a.service_id
      WHERE a.status IN ('scheduled','confirmed') AND a.starts_at>=? ORDER BY a.starts_at LIMIT 1""", (datetime.now().isoformat(timespec="minutes"),))
    next_text = datetime.fromisoformat(next_one["starts_at"]).strftime("%H:%M") if next_one else "—"
    appointment_count = len([a for a in appts if a["status"] != "cancelled"])
    prev_date = (start - timedelta(days=1 if mode == "dia" else 7)).isoformat()
    next_date = (start + timedelta(days=1 if mode == "dia" else 7)).isoformat()
    service_opts = [(s["id"], s["name"]) for s in db.many("SELECT id,name FROM services ORDER BY name COLLATE NOCASE")]
    pro_opts = [(p["id"], p["name"]) for p in db.many("SELECT id,name FROM professionals ORDER BY name COLLATE NOCASE")]
    status_opts = [("scheduled", "Agendado"), ("confirmed", "Confirmado"), ("completed", "Concluído"), ("cancelled", "Cancelado")]
    top = f'''<section class="dashboard-toolbar"><div><span class="welcome-date">{esc(date_long(today))}</span><span class="toolbar-note">· Horários e atendimentos</span></div>
      {button('＋ Novo agendamento','/?novo=1&data='+today.isoformat(),kind='primary')}</section>
    <section class="metric-grid" aria-label="Resumo da clínica"><article class="metric"><span>Pacientes cadastrados</span><strong>{patients_count}</strong><small>na base da clínica</small></article>
      <article class="metric"><span>Atendimentos hoje</span><strong>{today_count}</strong><small>cancelamentos não entram na contagem</small></article>
      <article class="metric"><span>Concluídos no mês</span><strong>{month_data['n']}</strong><small>{money(month_data['revenue'])} em valores registrados</small></article>
      <article class="metric metric-next"><span>Próximo atendimento</span><strong>{next_text}</strong><small>{esc(next_one['patient_name']) if next_one else 'Nenhum atendimento próximo'}</small></article></section>'''
    last_day = end - timedelta(days=1)
    if mode == "dia":
        date_title = date_long(start)
    elif start.year != last_day.year:
        date_title = f"{start.day:02d} de {MONTHS[start.month-1]} de {start.year}–{last_day.day:02d} de {MONTHS[last_day.month-1]} de {last_day.year}"
    elif start.month != last_day.month:
        date_title = f"{start.day:02d} de {MONTHS[start.month-1]}–{last_day.day:02d} de {MONTHS[last_day.month-1]}"
    else:
        date_title = f"{start.day:02d}–{last_day.day:02d} de {MONTHS[last_day.month-1]}"
    mode_switch = f'<div class="segmented"><a class="{"selected" if mode=="dia" else ""}" href="/?modo=dia&data={start.isoformat()}">Dia</a><a class="{"selected" if mode=="semana" else ""}" href="/?modo=semana&data={start.isoformat()}">Semana</a></div>'
    filters = f'''<form class="filter-bar" method="get"><input type="hidden" name="modo" value="{esc(mode)}"><input type="hidden" name="data" value="{start.isoformat()}">
    {select_field('Serviço','servico',[('', 'Todos os serviços')]+service_opts,service_id)}{select_field('Profissional','profissional',[('', 'Toda a equipe')]+pro_opts,professional_id)}{select_field('Status','status',[('', 'Todos os status')]+status_opts,status)}<button class="filter-button" type="submit">Aplicar filtros</button></form>'''
    if mode == "dia":
        agenda_body = ''.join(appointment_item(a) for a in appts) or '<div class="empty-agenda"><span class="empty-symbol">◷</span><div><strong>Nenhum atendimento neste dia</strong><p>Abra um horário e organize o próximo cuidado.</p></div></div>'
    else:
        week_cols = []
        for offset in range(7):
            day = start + timedelta(days=offset)
            day_items = [a for a in appts if date.fromisoformat(a["starts_at"][:10]) == day]
            links = ''.join(f'<a class="week-appointment {esc(a["status"])}" href="/?editar={esc(a["id"])}&data={day.isoformat()}"><strong>{datetime.fromisoformat(a["starts_at"]):%H:%M}</strong><span>{esc(a["patient_name"])}</span><small>{esc(a["procedure_snapshot"])}</small></a>' for a in day_items)
            week_cols.append(f'<div class="week-day"><a class="week-day-head" href="/?modo=dia&data={day.isoformat()}"><span>{DAY_SHORT[day.weekday()]}</span><strong>{day.day:02d}</strong></a>{links or "<span class=\"week-empty\">Livre</span>"}<a class="week-add" href="/?novo=1&data={day.isoformat()}">+ Horário</a></div>')
        agenda_body = f'<div class="week-grid">{"".join(week_cols)}</div>'
    agenda = f'''<section class="panel agenda-panel" id="agenda"><div class="section-head agenda-head"><div><span class="section-kicker">ROTINA DE ATENDIMENTOS</span><h2>Agenda</h2><p>{appointment_count} sessões neste período</p></div>{mode_switch}</div>
    <div class="agenda-controls"><div class="date-navigator"><a href="/?modo={mode}&data={prev_date}" aria-label="Período anterior">‹</a><strong>{esc(date_title)}</strong><a href="/?modo={mode}&data={next_date}" aria-label="Próximo período">›</a><a class="today-link" href="/?modo={mode}&data={today.isoformat()}">Hoje</a></div></div>{filters}
    {agenda_body}</section>'''
    recent = db.many("SELECT * FROM patients ORDER BY registered_at DESC LIMIT 5")
    recent_rows = ''.join(f'<a class="recent-row" href="/pacientes/{esc(p["id"])}"><span class="avatar">{initials(p["name"])}</span><span><strong>{esc(p["name"])}</strong><small>{esc(p["phone"] or "Contato não informado")}</small></span><i>›</i></a>' for p in recent)
    proc = db.many("SELECT procedure_snapshot,COUNT(*) n FROM appointments WHERE status='completed' AND starts_at>=? AND starts_at<? GROUP BY procedure_snapshot ORDER BY n DESC LIMIT 5", (month_start.isoformat(), next_month.isoformat()))
    max_proc = max([p["n"] for p in proc] or [1])
    bars = ''.join(f'<div class="service-bar"><span>{esc(p["procedure_snapshot"])}</span><div><i style="width:{int(100*p["n"]/max_proc)}%"></i></div><strong>{p["n"]}</strong></div>' for p in proc) or '<p class="quiet-empty">As sessões concluídas aparecerão aqui.</p>'
    side = f'''<aside class="panel side-panel"><div class="section-head"><div><span class="section-kicker">NOVOS VÍNCULOS</span><h2>Pacientes recentes</h2><p>Cadastros adicionados por último</p></div>{button('Ver lista','/pacientes')}</div><div class="recent-list">{recent_rows or '<p class="quiet-empty">Cadastre o primeiro paciente para começar.</p>'}</div>
    <div class="side-divider"></div><div class="section-head compact"><div><span class="section-kicker">MÊS ATUAL</span><h2>Sessões concluídas</h2></div></div><div class="service-bars">{bars}</div></aside>'''
    form = appointment_form(params, selected) if params.get("novo") or params.get("editar") else ""
    modal = f'<div class="modal-shade">{form}</div>' if form else ""
    content = top + f'<div class="dashboard-grid">{agenda}{side}</div>{modal}'
    return layout("Visão geral", "Agenda e acompanhamento dos atendimentos.", "/", content, params, today_count=today_count)


def render_patients(params: dict[str, list[str]]) -> str:
    term = params.get("q", [""])[0].strip()
    all_patients = db.many("SELECT * FROM patients WHERE name LIKE ? OR phone LIKE ? OR email LIKE ? ORDER BY name COLLATE NOCASE", (f"%{term}%", f"%{term}%", f"%{term}%"))
    total = db.one("SELECT COUNT(*) n FROM patients")["n"]
    rows = ''.join(f'''<tr><td><a class="person-cell" href="/pacientes/{esc(p['id'])}"><span class="avatar">{initials(p['name'])}</span><span><strong>{esc(p['name'])}</strong><small>{esc(p['email'] or 'E-mail não informado')}</small></span></a></td>
      <td>{esc(p['phone'] or '—')}</td><td>{date_pt(p['registered_at'][:10],short=True)}</td><td class="row-actions"><a href="/pacientes/{esc(p['id'])}?editar=1">Editar</a><form method="post" action="/actions/paciente/excluir" onsubmit="return confirm('Excluir este paciente e todos os dados ligados ao cadastro?')"><input type="hidden" name="id" value="{esc(p['id'])}"><button class="link-danger" type="submit">Excluir</button></form></td></tr>''' for p in all_patients)
    form = ""
    if params.get("novo"):
        form = f'''<section class="form-card inline-form"><div class="section-head"><div><span class="section-kicker">NOVO CADASTRO</span><h2>Adicionar paciente</h2></div></div><form method="post" action="/actions/paciente/salvar" class="form-grid">
        {inp('Nome completo','name','',required=True,attrs='minlength="3" maxlength="120"')}{inp('Telefone','phone','',kind='tel',attrs='maxlength="30"')}{inp('E-mail','email','',kind='email',attrs='maxlength="160"')}{inp('Data de nascimento','birth_date','',kind='date')}{area('Observações','notes','',rows=2,attrs='maxlength="1000"')}{form_actions('/pacientes','Salvar paciente')}</form></section>'''
    formentry = '<tr><td colspan="4" class="table-empty">Nenhum paciente encontrado.</td></tr>' if not rows else rows
    content = f'''<div class="page-actions">{button('＋ Novo paciente','/pacientes?novo=1',kind='primary')}</div>{form}
    <section class="panel list-panel"><div class="section-head list-heading"><div><span class="section-kicker">BASE DE CUIDADO</span><h2>{total} pacientes cadastrados</h2></div>
      <form class="search-form" method="get"><input type="search" name="q" placeholder="Buscar por nome, telefone ou e-mail" value="{esc(term)}"><button type="submit">Buscar</button></form></div>
      <div class="table-scroll"><table><thead><tr><th>Paciente</th><th>Telefone</th><th>Cadastro</th><th>Ações</th></tr></thead><tbody>{formentry}</tbody></table></div></section>'''
    return layout("Pacientes", "Cadastre e acompanhe os dados de contato de cada pessoa.", "/pacientes", content, params)


def render_patient_profile(patient_id: str, params: dict[str, list[str]]) -> str:
    p = db.one("SELECT * FROM patients WHERE id=?", (patient_id,))
    if not p:
        return layout("Paciente não encontrado", "O cadastro solicitado não está disponível.", "/pacientes", f'<p>{button("Voltar aos pacientes","/pacientes")}</p>', params)
    anam = db.one("SELECT * FROM anamneses WHERE patient_id=?", (patient_id,))
    plan = db.one("SELECT * FROM treatment_plans WHERE patient_id=?", (patient_id,))
    evos = db.many("SELECT * FROM evolutions WHERE patient_id=? ORDER BY session_date DESC,session_number DESC", (patient_id,))
    appts = db.many("SELECT a.*,pr.name professional_name FROM appointments a JOIN professionals pr ON pr.id=a.professional_id WHERE a.patient_id=? ORDER BY starts_at DESC LIMIT 12", (patient_id,))
    editing = bool(params.get("editar"))
    edit_form = f'''<section class="form-card inline-form"><div class="section-head"><div><span class="section-kicker">DADOS DE CONTATO</span><h2>Editar cadastro</h2></div></div><form method="post" action="/actions/paciente/salvar" class="form-grid"><input type="hidden" name="id" value="{esc(patient_id)}">
    {inp('Nome completo','name',p['name'],required=True,attrs='minlength="3" maxlength="120"')}{inp('Telefone','phone',p['phone'],kind='tel',attrs='maxlength="30"')}{inp('E-mail','email',p['email'],kind='email',attrs='maxlength="160"')}{inp('Data de nascimento','birth_date',p['birth_date'] or '',kind='date')}{area('Observações','notes',p['notes'],rows=2,attrs='maxlength="1000"')}{form_actions(f'/pacientes/{patient_id}','Salvar paciente')}</form></section>''' if editing else ""
    anam_detail = f'''<dl class="detail-list"><div><dt>Avaliação inicial</dt><dd>{date_pt(anam['evaluation_date'],short=True)}</dd></div><div><dt>Queixa principal</dt><dd>{esc(anam['main_complaint'])}</dd></div><div><dt>Início dos sintomas</dt><dd>{esc(anam['symptom_onset'] or 'Não informado')}</dd></div><div><dt>Histórico de saúde</dt><dd>{esc(anam['health_history'] or 'Não informado')}</dd></div><div><dt>Restrições</dt><dd>{esc(anam['restrictions'] or 'Não informado')}</dd></div><div><dt>Objetivos</dt><dd>{esc(anam['goals'] or 'Não informado')}</dd></div></dl>''' if anam else '<p class="quiet-empty">A anamnese ainda não foi registrada.</p>'
    anam_link = '/anamnese?editar='+esc(anam['id']) if anam else '/anamnese?novo=1&paciente='+esc(patient_id)
    plan_detail = f'''<dl class="detail-list"><div><dt>Início do plano</dt><dd>{date_pt(plan['start_date'],short=True)}</dd></div><div><dt>Objetivos</dt><dd>{esc(plan['goals'])}</dd></div><div><dt>Procedimentos</dt><dd>{esc(plan['procedures'])}</dd></div><div><dt>Frequência</dt><dd>{esc(plan['frequency'])}</dd></div><div><dt>Sessões planejadas</dt><dd>{plan['planned_sessions']}</dd></div><div><dt>Revisão</dt><dd>{date_pt(plan['review_date'],short=True) if plan['review_date'] else 'Não definida'}</dd></div></dl>''' if plan else ('<p class="quiet-empty">Nenhum plano registrado para este paciente.</p>' if anam else '<p class="quiet-empty">Registre a anamnese antes de criar um plano.</p>')
    plan_link = '/planos?editar='+esc(plan['id']) if plan else ('/planos?novo=1&paciente='+esc(patient_id) if anam else '')
    evo_html = ''.join(f'<article class="record-row"><div class="record-date"><strong>Sessão {e["session_number"]}</strong><span>{date_pt(e["session_date"],short=True)}</span></div><div><strong>{esc(e["procedures_performed"])}</strong><p>{esc(e["patient_response"] or "Sem resposta registrada")}</p></div></article>' for e in evos) or '<p class="quiet-empty">Nenhuma evolução registrada até agora.</p>'
    appt_html = ''.join(f'<article class="record-row"><div class="record-date"><strong>{datetime.fromisoformat(a["starts_at"]):%H:%M}</strong><span>{date_pt(a["starts_at"][:10],short=True)}</span></div><div><strong>{esc(a["procedure_snapshot"])}</strong><p>com {esc(a["professional_name"])} · {status_pill(a["status"])}</p></div></article>' for a in appts) or '<p class="quiet-empty">Nenhum agendamento no histórico.</p>'
    plan_action = button('Editar' if plan else 'Criar plano',plan_link,kind='primary' if not plan else 'secondary') if plan_link else '<span class="button secondary disabled-control" aria-disabled="true">Anamnese necessária</span>'
    evo_action = button('Nova evolução','/evolucoes?novo=1&paciente='+patient_id,kind='primary') if plan else '<span class="button secondary disabled-control" aria-disabled="true">Plano necessário</span>'
    profile_details = f'<dl class="detail-list"><div><dt>Telefone</dt><dd>{esc(p["phone"] or "Não informado")}</dd></div><div><dt>E-mail</dt><dd>{esc(p["email"] or "Não informado")}</dd></div><div><dt>Data de nascimento</dt><dd>{date_pt(p["birth_date"],short=True) if p["birth_date"] else "Não informada"}</dd></div><div><dt>Observações</dt><dd>{esc(p["notes"] or "Nenhuma observação")}</dd></div><div><dt>Cadastro</dt><dd>{date_pt(p["registered_at"][:10],short=True)}</dd></div></dl>'
    content = f'''<div class="profile-top"><a class="back-link" href="/pacientes">‹ Todos os pacientes</a><section class="patient-hero"><span class="avatar avatar-large">{initials(p['name'])}</span><div class="patient-hero-copy"><span class="section-kicker">PRONTUÁRIO DO PACIENTE</span><h2>{esc(p['name'])}</h2><p>{esc(p['phone'] or 'Telefone não informado')} <span>·</span> {esc(p['email'] or 'E-mail não informado')}</p></div><div class="patient-hero-actions">{button('Editar cadastro',f'/pacientes/{patient_id}?editar=1')}{button('＋ Agendar sessão',f'/?novo=1&paciente={patient_id}#agenda',kind='primary')}</div></section></div>
    {edit_form}<div class="profile-grid"><section class="panel profile-section"><div class="section-head"><div><span class="section-kicker">DADOS CADASTRAIS</span><h2>Contato e observações</h2></div>{button('Editar cadastro',f'/pacientes/{patient_id}?editar=1')}</div>{profile_details}</section>
    <section class="panel profile-section"><div class="section-head"><div><span class="section-kicker">AVALIAÇÃO INICIAL</span><h2>Anamnese</h2></div>{button('Editar' if anam else 'Registrar',anam_link)}</div>{anam_detail}</section>
    <section class="panel profile-section"><div class="section-head"><div><span class="section-kicker">ACOMPANHAMENTO</span><h2>Plano de atendimento</h2></div>{plan_action}</div>{plan_detail}</section>
    <section class="panel profile-section"><div class="section-head"><div><span class="section-kicker">REGISTRO CLÍNICO</span><h2>Evoluções</h2></div>{evo_action}</div><div class="record-list">{evo_html}</div></section>
    <section class="panel profile-section"><div class="section-head"><div><span class="section-kicker">HISTÓRICO</span><h2>Agendamentos</h2></div></div><div class="record-list">{appt_html}</div></section></div>'''
    return layout(p['name'], "Ficha consolidada de atendimento e evolução clínica.", "/pacientes", content, params)


def render_anamnesis(params: dict[str, list[str]]) -> str:
    edit_id = params.get("editar", [""])[0]
    record = db.one("SELECT * FROM anamneses WHERE id=?", (edit_id,)) if edit_id else None
    creating = bool(params.get("novo")) and not record
    people = db.many("SELECT id,name FROM patients ORDER BY name COLLATE NOCASE")
    patients = [(p["id"], p["name"]) for p in people]
    form = ""
    if creating or record:
        preselected = record["patient_id"] if record else params.get("paciente", [""])[0]
        form = f'''<section class="form-card inline-form"><div class="section-head"><div><span class="section-kicker">AVALIAÇÃO INICIAL</span><h2>{'Nova anamnese' if creating else 'Editar anamnese'}</h2></div></div>
        <p class="helper">Cada paciente tem uma anamnese inicial. Preencha somente informações necessárias ao atendimento.</p><form method="post" action="/actions/anamnese/salvar" class="form-grid">
        <input type="hidden" name="id" value="{esc(record['id'] if record else '')}">{select_field('Paciente','patient_id',patients,preselected,required=True)}{inp('Data da avaliação','evaluation_date',record['evaluation_date'] if record else date.today().isoformat(),kind='date',required=True)}
        {area('Queixa principal','main_complaint',record['main_complaint'] if record else '',rows=3,required=True,attrs='maxlength="2000"')}{inp('Início dos sintomas','symptom_onset',record['symptom_onset'] if record else '',attrs='maxlength="300"')}{area('Histórico de saúde','health_history',record['health_history'] if record else '',rows=3,attrs='maxlength="3000"')}{area('Restrições e limitações','restrictions',record['restrictions'] if record else '',rows=2,attrs='maxlength="2000"')}{area('Objetivos do paciente','goals',record['goals'] if record else '',rows=2,attrs='maxlength="2000"')}{form_actions('/anamnese','Salvar anamnese')}</form></section>'''
    rows = db.many("SELECT a.*,p.name patient_name FROM anamneses a JOIN patients p ON p.id=a.patient_id ORDER BY a.evaluation_date DESC")
    if rows:
        rendered = ''.join(f'''<tr><td><a class="person-cell" href="/pacientes/{esc(a['patient_id'])}"><span class="avatar">{initials(a['patient_name'])}</span><strong>{esc(a['patient_name'])}</strong></a></td><td>{date_pt(a['evaluation_date'],short=True)}</td><td class="clip-cell">{esc(a['main_complaint'])}</td><td class="row-actions"><a href="?editar={esc(a['id'])}">Editar</a><form method="post" action="/actions/anamnese/excluir" onsubmit="return confirm('Excluir esta anamnese?')"><input type="hidden" name="id" value="{esc(a['id'])}"><button class="link-danger" type="submit">Excluir</button></form></td></tr>''' for a in rows)
    else:
        rendered = '<tr><td colspan="4" class="table-empty">Nenhuma anamnese registrada.</td></tr>'
    content = f'''<div class="page-actions">{button('＋ Nova anamnese','/anamnese?novo=1',kind='primary')}</div>{form}<section class="panel list-panel"><div class="section-head"><div><span class="section-kicker">AVALIAÇÕES INICIAIS</span><h2>{len(rows)} anamneses registradas</h2></div></div><div class="table-scroll"><table><thead><tr><th>Paciente</th><th>Avaliação</th><th>Queixa principal</th><th>Ações</th></tr></thead><tbody>{rendered}</tbody></table></div></section>'''
    return layout("Anamnese", "Registre a queixa, o histórico e os objetivos da avaliação inicial.", "/anamnese", content, params)


def render_plans(params: dict[str, list[str]]) -> str:
    edit_id = params.get("editar", [""])[0]
    record = db.one("SELECT * FROM treatment_plans WHERE id=?", (edit_id,)) if edit_id else None
    creating = bool(params.get("novo")) and not record
    eligible = db.many("SELECT p.id,p.name FROM patients p JOIN anamneses a ON a.patient_id=p.id ORDER BY p.name COLLATE NOCASE")
    patient_options = [(p["id"], p["name"]) for p in eligible]
    form = ""
    if creating or record:
        selected_patient = record["patient_id"] if record else params.get("paciente", [""])[0]
        form = f'''<section class="form-card inline-form"><div class="section-head"><div><span class="section-kicker">PLANEJAMENTO TERAPÊUTICO</span><h2>{'Novo plano' if creating else 'Editar plano'}</h2></div></div>
        <p class="helper">O plano fica vinculado à avaliação inicial e reúne os objetivos e a frequência prevista.</p><form method="post" action="/actions/plano/salvar" class="form-grid"><input type="hidden" name="id" value="{esc(record['id'] if record else '')}">
        {select_field('Paciente com anamnese','patient_id',patient_options,selected_patient,required=True)}{inp('Início do plano','start_date',record['start_date'] if record else date.today().isoformat(),kind='date',required=True)}
        {area('Objetivos do atendimento','goals',record['goals'] if record else '',rows=3,required=True,attrs='maxlength="3000"')}{area('Procedimentos planejados','procedures',record['procedures'] if record else '',rows=3,required=True,attrs='maxlength="2000"')}{inp('Frequência das sessões','frequency',record['frequency'] if record else '2 vezes por semana',required=True,attrs='minlength="2" maxlength="120"')}{inp('Quantidade planejada','planned_sessions',record['planned_sessions'] if record else 10,kind='number',required=True,attrs='min="1" max="100"')}{inp('Data de revisão','review_date',record['review_date'] if record else '',kind='date')}{area('Observações','notes',record['notes'] if record else '',rows=2,attrs='maxlength="2000"')}{form_actions('/planos','Salvar plano')}</form></section>'''
    rows = db.many("""SELECT t.*,p.name patient_name,(SELECT COUNT(*) FROM evolutions e WHERE e.plan_id=t.id) completed
      FROM treatment_plans t JOIN patients p ON p.id=t.patient_id ORDER BY t.start_date DESC""")
    if rows:
        rendered = ''.join(f'''<tr><td><a class="person-cell" href="/pacientes/{esc(t['patient_id'])}"><span class="avatar">{initials(t['patient_name'])}</span><strong>{esc(t['patient_name'])}</strong></a></td><td>{date_pt(t['start_date'],short=True)}</td><td>{esc(t['frequency'])}</td><td>{t['completed']} de {t['planned_sessions']} sessões</td><td class="row-actions"><a href="?editar={esc(t['id'])}">Editar</a><form method="post" action="/actions/plano/excluir" onsubmit="return confirm('Excluir o plano e as evoluções vinculadas?')"><input type="hidden" name="id" value="{esc(t['id'])}"><button class="link-danger" type="submit">Excluir</button></form></td></tr>''' for t in rows)
    else:
        rendered = '<tr><td colspan="5" class="table-empty">Nenhum plano criado. Registre uma anamnese para habilitar o primeiro.</td></tr>'
    new_action = button('＋ Novo plano','/planos?novo=1',kind='primary') if eligible else '<span class="button secondary disabled-control" aria-disabled="true">Registre uma anamnese primeiro</span>'
    content = f'''<div class="page-actions">{new_action}</div>{form}<section class="panel list-panel"><div class="section-head"><div><span class="section-kicker">PLANOS ATIVOS E HISTÓRICOS</span><h2>{len(rows)} planos de atendimento</h2></div></div><div class="table-scroll"><table><thead><tr><th>Paciente</th><th>Início</th><th>Frequência</th><th>Progresso</th><th>Ações</th></tr></thead><tbody>{rendered}</tbody></table></div></section>'''
    return layout("Planos de atendimento", "Organize metas, procedimentos e frequência das sessões.", "/planos", content, params)


def render_evolutions(params: dict[str, list[str]]) -> str:
    edit_id = params.get("editar", [""])[0]
    record = db.one("SELECT * FROM evolutions WHERE id=?", (edit_id,)) if edit_id else None
    creating = bool(params.get("novo")) and not record
    plans = db.many("SELECT t.id,t.patient_id,p.name patient_name,t.planned_sessions FROM treatment_plans t JOIN patients p ON p.id=t.patient_id ORDER BY p.name COLLATE NOCASE")
    plan_options = [(p["id"], f"{p['patient_name']} · {p['planned_sessions']} sessões") for p in plans]
    form = ""
    if creating or record:
        patient_id = record["patient_id"] if record else params.get("paciente", [""])[0]
        patient_plans = [p for p in plans if p["patient_id"] == patient_id]
        selected_plan = record["plan_id"] if record else (patient_plans[0]["id"] if patient_plans else "")
        next_session = (db.one("SELECT COALESCE(MAX(session_number),0)+1 n FROM evolutions WHERE plan_id=?", (selected_plan,))["n"] if selected_plan else 1)
        form = f'''<section class="form-card inline-form"><div class="section-head"><div><span class="section-kicker">REGISTRO DE SESSÃO</span><h2>{'Nova evolução' if creating else 'Editar evolução'}</h2></div></div>
        <p class="helper">Registre com clareza o que foi feito e como o paciente respondeu.</p><form method="post" action="/actions/evolucao/salvar" class="form-grid"><input type="hidden" name="id" value="{esc(record['id'] if record else '')}">
        {select_field('Plano de atendimento','plan_id',plan_options,selected_plan,required=True)}{inp('Data da sessão','session_date',record['session_date'] if record else date.today().isoformat(),kind='date',required=True)}{inp('Número da sessão','session_number',record['session_number'] if record else next_session,kind='number',required=True,attrs='min="1" max="1000"')}
        {area('Procedimentos realizados','procedures_performed',record['procedures_performed'] if record else '',rows=3,required=True,attrs='minlength="3" maxlength="3000"')}{area('Resposta do paciente','patient_response',record['patient_response'] if record else '',rows=3,attrs='maxlength="3000"')}{area('Observações','notes',record['notes'] if record else '',rows=2,attrs='maxlength="2000"')}{form_actions('/evolucoes','Salvar evolução')}</form></section>'''
    rows = db.many("""SELECT e.*,p.name patient_name FROM evolutions e JOIN patients p ON p.id=e.patient_id
      ORDER BY e.session_date DESC,e.session_number DESC""")
    rendered = ''.join(f'''<tr><td><a class="person-cell" href="/pacientes/{esc(e['patient_id'])}"><span class="avatar">{initials(e['patient_name'])}</span><strong>{esc(e['patient_name'])}</strong></a></td><td>{e['session_number']}</td><td>{date_pt(e['session_date'],short=True)}</td><td class="clip-cell">{esc(e['procedures_performed'])}</td><td class="row-actions"><a href="?editar={esc(e['id'])}">Editar</a><form method="post" action="/actions/evolucao/excluir" onsubmit="return confirm('Excluir esta evolução?')"><input type="hidden" name="id" value="{esc(e['id'])}"><button class="link-danger" type="submit">Excluir</button></form></td></tr>''' for e in rows) or '<tr><td colspan="5" class="table-empty">Nenhuma evolução registrada.</td></tr>'
    new_action = button('＋ Nova evolução','/evolucoes?novo=1',kind='primary') if plans else '<span class="button secondary disabled-control" aria-disabled="true">Crie um plano primeiro</span>'
    content = f'''<div class="page-actions">{new_action}</div>{form}<section class="panel list-panel"><div class="section-head"><div><span class="section-kicker">HISTÓRICO CLÍNICO</span><h2>{len(rows)} sessões registradas</h2></div></div><div class="table-scroll"><table><thead><tr><th>Paciente</th><th>Sessão</th><th>Data</th><th>Procedimentos</th><th>Ações</th></tr></thead><tbody>{rendered}</tbody></table></div></section>'''
    return layout("Evoluções", "Acompanhe os procedimentos e a resposta ao tratamento.", "/evolucoes", content, params)


def render_services(params: dict[str, list[str]]) -> str:
    admin = db.current_role() in ("owner", "admin")
    edit_id = params.get("editar", [""])[0]
    record = db.one("SELECT * FROM services WHERE id=?", (edit_id,)) if edit_id and admin else None
    creating = bool(params.get("novo")) and not record and admin
    form = ""
    if creating or record:
        price = "" if record and record["price_cents"] is None else (f"{record['price_cents']/100:.2f}" if record else "")
        form = f'''<section class="form-card inline-form"><div class="section-head"><div><span class="section-kicker">CATÁLOGO DE ATENDIMENTOS</span><h2>{'Novo serviço' if creating else 'Editar serviço'}</h2></div></div>
        <form method="post" action="/actions/servico/salvar" class="form-grid"><input type="hidden" name="id" value="{esc(record['id'] if record else '')}">{inp('Nome do serviço','name',record['name'] if record else '',required=True,attrs='minlength="3" maxlength="120"')}{inp('Duração (minutos)','duration_minutes',record['duration_minutes'] if record else 50,kind='number',required=True,attrs='min="15" max="240"')}{inp('Valor (R$)','price',price,kind='number',required=True,attrs='min="0" max="1000000" step="0.01"')}{area('Descrição','description',record['description'] if record else '',rows=2,attrs='maxlength="1000"')}{form_actions('/servicos','Salvar serviço')}</form></section>'''
    services = db.many("SELECT * FROM services ORDER BY is_active DESC,name COLLATE NOCASE")
    card_parts = []
    for service in services:
        active_class = "" if service["is_active"] else "inactive"
        status = '<span class="status active">Ativo</span>' if service["is_active"] else '<span class="status cancelled">Inativo</span>'
        action_class = "link-danger" if service["is_active"] else "text-link"
        action_label = "Desativar" if service["is_active"] else "Ativar"
        service_actions = f'''<div class="service-actions"><a href="?editar={esc(service['id'])}">Editar</a><form method="post" action="/actions/servico/alternar"><input type="hidden" name="id" value="{esc(service['id'])}"><button type="submit" class="{action_class}">{action_label}</button></form></div>''' if admin else ""
        card_parts.append(f'''<article class="service-card {active_class}"><div class="service-card-top"><span class="service-glyph">⌂</span>{status}</div>
      <h3>{esc(service['name'])}</h3><p>{esc(service['description'] or 'Sem descrição')}</p><div class="service-data"><span>{service['duration_minutes']} min</span><strong>{money(service['price_cents'])}</strong></div>
      {service_actions}</article>''')
    cards = ''.join(card_parts)
    actions = f'<div class="page-actions">{button("＋ Novo serviço","/servicos?novo=1",kind="primary")}</div>' if admin else ""
    content = f'''{actions}{form}<section class="service-grid">{cards or '<div class="empty-state">Nenhum serviço cadastrado.</div>'}</section>'''
    return layout("Serviços", "Configure os procedimentos, a duração e os valores cobrados.", "/servicos", content, params)


def render_team(params: dict[str, list[str]]) -> str:
    admin = db.current_role() in ("owner", "admin")
    edit_id = params.get("editar", [""])[0]
    record = db.one("SELECT * FROM professionals WHERE id=?", (edit_id,)) if edit_id and admin else None
    creating = bool(params.get("novo")) and not record and admin
    availability = json.loads(record["availability_json"]) if record else {}
    form = ""
    if creating or record:
        day_rows = []
        # O banco usa 0=domingo; o formulário começa na segunda-feira.
        for day_idx, name in [(1,"Segunda"),(2,"Terça"),(3,"Quarta"),(4,"Quinta"),(5,"Sexta"),(6,"Sábado"),(0,"Domingo")]:
            slot = availability.get(str(day_idx), {"works": day_idx in range(1,6), "start":"08:00", "end":"18:00"})
            checked = " checked" if slot["works"] else ""
            day_rows.append(f'<div class="availability-row"><label><input type="checkbox" name="day_{day_idx}_works" value="1"{checked}>{name}</label><input aria-label="Início {name}" type="time" name="day_{day_idx}_start" value="{esc(slot["start"])}"><span>às</span><input aria-label="Fim {name}" type="time" name="day_{day_idx}_end" value="{esc(slot["end"])}"></div>')
        form = f'''<section class="form-card inline-form"><div class="section-head"><div><span class="section-kicker">EQUIPE DA CLÍNICA</span><h2>{'Novo profissional' if creating else 'Editar profissional'}</h2></div></div>
        <form method="post" action="/actions/profissional/salvar" class="form-grid"><input type="hidden" name="id" value="{esc(record['id'] if record else '')}">{inp('Nome','name',record['name'] if record else '',required=True,attrs='minlength="3" maxlength="120"')}{inp('Telefone','phone',record['phone'] if record else '',kind='tel',attrs='maxlength="30"')}{inp('E-mail','email',record['email'] if record else '',kind='email',attrs='maxlength="160"')}
        <div class="field field-wide"><span>Disponibilidade semanal</span><div class="availability-list">{''.join(day_rows)}</div></div>{form_actions('/equipe','Salvar profissional')}</form></section>'''
    people = db.many("SELECT * FROM professionals ORDER BY is_active DESC,name COLLATE NOCASE")
    cards = []
    for person in people:
        slots = json.loads(person["availability_json"])
        days = ''.join(f'<span class="{"working" if slots[str(i)]["works"] else "off"}"><b>{DAY_SHORT[(i-1)%7]}</b> {esc(slots[str(i)]["start"])}–{esc(slots[str(i)]["end"]) if slots[str(i)]["works"] else "folga"}</span>' for i in [1,2,3,4,5,6,0])
        actions = f'''<div class="service-actions"><a href="?editar={esc(person['id'])}">Editar horários</a><form method="post" action="/actions/profissional/alternar"><input type="hidden" name="id" value="{esc(person['id'])}"><button type="submit" class="{'link-danger' if person['is_active'] else 'text-link'}">{'Desativar' if person['is_active'] else 'Ativar'}</button></form></div>''' if admin else ""
        cards.append(f'''<article class="service-card team-card {'inactive' if not person['is_active'] else ''}"><div class="service-card-top"><span class="avatar avatar-large">{initials(person['name'])}</span>{'<span class="status active">Ativo</span>' if person['is_active'] else '<span class="status cancelled">Inativo</span>'}</div><h3>{esc(person['name'])}</h3><p>{esc(person['phone'] or person['email'] or 'Contato não informado')}</p><div class="availability-chips">{days}</div>{actions}</article>''')
    clinic_id = db.current_clinic_id()
    members = db.many("SELECT m.email,m.role,m.created_at,p.name AS professional_name FROM clinic_memberships m LEFT JOIN professionals p ON p.id=m.professional_id WHERE m.clinic_id=? ORDER BY m.created_at", (clinic_id,))
    role_names = {"owner":"Proprietário", "admin":"Administrador", "professional":"Profissional", "reception":"Recepção"}
    member_rows = ''.join(f'<tr><td><strong>{esc(m["email"])}</strong></td><td>{role_names.get(m["role"],esc(m["role"]))}</td><td>{esc(m["professional_name"] or "—")}</td></tr>' for m in members)
    member_rows = member_rows or '<tr><td colspan="3" class="table-empty">Nenhuma conta vinculada.</td></tr>'
    invite_link = params.get("invite_link", [""])[0]
    invitation = f'''<section class="form-card inline-form"><div class="section-head"><div><span class="section-kicker">CONVITE PRONTO</span><h2>Copie e envie este link</h2></div></div><p class="helper">O convite vale por 7 dias e só pode ser usado pelo e-mail informado.</p>{inp('Link de acesso','invite_link',invite_link,kind='url',attrs='readonly aria-label="Link de convite"')}</section>''' if invite_link else ""
    invite_form = ""
    if admin:
        professionals = [("", "Sem vínculo de agenda")]
        professionals.extend((p["id"], p["name"]) for p in db.many("SELECT id,name FROM professionals ORDER BY name COLLATE NOCASE"))
        invite_form = f'''<section class="form-card inline-form"><div class="section-head"><div><span class="section-kicker">ACESSO À CLÍNICA</span><h2>Convidar pessoa</h2></div></div><p class="helper">O profissional da agenda pode existir sem login. Use o convite quando a pessoa também precisar acessar o sistema.</p>
        <form method="post" action="/actions/clinica/convidar" class="form-grid">{inp('E-mail da pessoa','email',kind='email',required=True,attrs='maxlength="160" autocomplete="email"')}{select_field('Papel na clínica','role',[("admin","Administrador"),("professional","Profissional"),("reception","Recepção")],"professional",required=True)}{select_field('Vincular ao profissional da agenda (opcional)','professional_id',professionals)}{form_actions('/equipe','Criar convite')}</form></section>'''
    actions = f'<div class="page-actions">{button("＋ Novo profissional","/equipe?novo=1",kind="primary")}</div>' if admin else ""
    content = f'''{actions}{form}{invitation}{invite_form}<section class="panel list-panel"><div class="section-head"><div><span class="section-kicker">CONTAS DA CLÍNICA</span><h2>{len(members)} pessoas com acesso</h2></div></div><div class="table-scroll"><table><thead><tr><th>E-mail</th><th>Papel</th><th>Profissional da agenda</th></tr></thead><tbody>{member_rows}</tbody></table></div></section><section class="service-grid">{''.join(cards) or '<div class="empty-state">Cadastre o primeiro profissional da clínica.</div>'}</section>'''
    return layout("Profissionais", "Mantenha os contatos e horários de atendimento da equipe.", "/equipe", content, params)


def render_clinics(params: dict[str, list[str]], session: dict) -> str:
    choices = db.many("SELECT m.clinic_id,m.role,c.name FROM clinic_memberships m JOIN clinics c ON c.id=m.clinic_id WHERE m.user_id=? ORDER BY c.name", (session["user_id"],))
    cards = []
    for item in choices:
        active = item["clinic_id"] == session["clinic_id"]
        action = '<span class="status active">Em uso</span>' if active else f'''<form method="post" action="/actions/clinica/selecionar"><input type="hidden" name="clinic_id" value="{esc(item['clinic_id'])}"><button class="button secondary" type="submit">Abrir clínica</button></form>'''
        cards.append(f'''<article class="service-card"><div class="service-card-top"><span class="service-glyph">✳</span>{action}</div><h3>{esc(item['name'])}</h3><p>Papel: {esc({'owner':'Proprietário','admin':'Administrador','professional':'Profissional','reception':'Recepção'}.get(item['role'],item['role']))}</p></article>''')
    content = f'''<section class="service-grid">{''.join(cards) or '<div class="empty-state">Esta conta ainda não participa de uma clínica.</div>'}</section>'''
    return layout("Minhas clínicas", "Alterne entre as clínicas às quais sua conta tem acesso.", "/clinicas", content, params)

