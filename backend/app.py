import os
import re
import mimetypes
import smtplib
import ssl
from functools import wraps
from email.message import EmailMessage

from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request, g
from flask_cors import CORS
import logging
import threading
import time
from werkzeug.middleware.proxy_fix import ProxyFix

from db import ensure_db, init_db
from models import (
    delete_subscription,
    fetch_company,
    fetch_services,
    fetch_services_meta,
    fetch_subscriptions,
    fetch_contact_messages,
    delete_contact_message,
    get_conn,
    get_page_data,
    replace_hero,
    replace_services,
    replace_team,
    save_about,
    save_company,
    set_brochure_url,
    save_contact_message,
    save_services_meta,
    save_story,
    save_team_meta,
    # publicaciones
    fetch_publications,
    fetch_publication,
    save_publication,
    delete_publication,
    fetch_categories,
    save_category,
    delete_category,
    fetch_publication_by_slug,
    fetch_kdbweb_entries,
    fetch_kdbweb_entry_by_slug,
    fetch_page_settings,
    is_page_enabled,
    replace_kdbweb_entries,
    fetch_katweb_boletines,
    replace_katweb_boletines,
    save_page_settings,
    authenticate_admin,
    admins_exist,
    create_admin_session,
    create_admin_user,
    delete_admin_user,
    fetch_admin_by_id,
    fetch_admin_by_username,
    get_admin_by_token,
    list_admins,
    revoke_admin_session,
    update_admin_user,
    update_all_url_references,
    # academia
    fetch_courses,
    fetch_course_by_slug,
    fetch_course_by_id,
    save_course,
    set_course_moodle_id,
    delete_course,
    create_order,
    admin_update_order,
    delete_order,
    fetch_orders,
    fetch_order_by_id,
    fetch_student_orders,
    # payment config
    get_payment_config,
    save_payment_config,
    # course categories
    get_course_categories,
    create_course_category,
    update_course_category,
    delete_course_category,
)
from s3_service import (
    create_media_folder,
    create_presigned_post,
    delete_media_object,
    delete_media_folder,
    get_public_url_for_key,
    list_media_objects,
    move_media_object,
    optimize_media_object,
    rename_media_object,
    upload_file_object,
)

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ALLOWED_PAGES = {
    "home",
    "nosotros",
    "servicios",
    "productos",
    "publicaciones",
    "kdbweb",
    "cookies",
    "terminos",
    "privacidad",
    "academia",
}
PAGE_VISIBILITY_KEYS = {
    "home",
    "nosotros",
    "servicios",
    "publicaciones",
    "kdbweb",
    "contacto",
    "productos",
    "cookies",
    "terminos",
    "privacidad",
    "academia",
}


def _load_env_file():
    env_path = Path(__file__).parent / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if value and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


_load_env_file()

# Leen las variables de entorno al importarse
import correo  # noqa: E402
import cuentas  # noqa: E402
import cuentas_db  # noqa: E402
import cobranza_db  # noqa: E402
import cobranza_rutas  # noqa: E402
import ecosistema  # noqa: E402

APP_ENV = (os.environ.get("APP_ENV") or os.environ.get("FLASK_ENV") or "development").lower()
DEBUG = (os.environ.get("FLASK_DEBUG") or "").lower() in ("1", "true", "yes", "on")
REQUEST_LOG = (os.environ.get("REQUEST_LOG") or ("1" if APP_ENV != "production" else "0")).lower() in ("1", "true", "yes", "on")

log_level_name = (os.environ.get("LOG_LEVEL") or ("DEBUG" if DEBUG else "INFO")).upper()
LOG_LEVEL = getattr(logging, log_level_name, logging.INFO)

app = Flask(__name__, static_folder=None, template_folder=None)
if (os.environ.get("USE_PROXY_FIX") or "").lower() in ("1", "true", "yes", "on"):
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# Logging configuration
logging.basicConfig(level=LOG_LEVEL)
app.logger.setLevel(LOG_LEVEL)

secret_key = (os.environ.get("SECRET_KEY") or "").strip()
if not secret_key:
    if APP_ENV == "production":
        app.logger.warning("SECRET_KEY no esta configurado; define uno en produccion.")
    secret_key = os.urandom(24)
app.config["SECRET_KEY"] = secret_key
app.config["SESSION_COOKIE_SECURE"] = (os.environ.get("SESSION_COOKIE_SECURE") or ("1" if APP_ENV == "production" else "0")).lower() in ("1", "true", "yes", "on")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = os.environ.get("SESSION_COOKIE_SAMESITE", "Lax")
app.config["ADMIN_SESSION_HOURS"] = int(os.environ.get("ADMIN_SESSION_HOURS", "8"))

cors_origins = [o.strip() for o in (os.environ.get("CORS_ORIGINS") or "").split(",") if o.strip()]
cors_enabled = (os.environ.get("CORS_ENABLED") or ("1" if APP_ENV != "production" else "0")).lower() in ("1", "true", "yes", "on")
if cors_enabled:
    if cors_origins:
        CORS(app, resources={r"/*": {"origins": cors_origins}})
    else:
        CORS(app)


def _get_bearer_token():
    auth = request.headers.get("Authorization", "")
    if not auth:
        return ""
    if auth.lower().startswith("bearer "):
        return auth.split(" ", 1)[1].strip()
    return ""


def _get_auth_token():
    token = _get_bearer_token()
    if token:
        return token
    return (request.cookies.get("admin_token") or "").strip()


def _is_admin_request():
    token = _get_auth_token()
    if not token:
        return False
    return bool(get_admin_by_token(token))


def _page_enabled_for_request(page_key):
    if is_page_enabled(page_key):
        return True
    return _is_admin_request()


def require_admin(roles=None):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            token = _get_auth_token()
            admin = get_admin_by_token(token)
            if not admin:
                return jsonify(error="No autorizado"), 401
            if roles and admin.get("role") not in roles:
                return jsonify(error="No autorizado"), 403
            g.admin = admin
            return fn(*args, **kwargs)
        return wrapper
    return decorator


_RATE_BUCKETS = {}
_RATE_LOCK = threading.Lock()


def _rate_limit_check(key, limit, window_sec):
    now = time.monotonic()
    with _RATE_LOCK:
        bucket = _RATE_BUCKETS.get(key)
        if not bucket:
            bucket = []
            _RATE_BUCKETS[key] = bucket
        cutoff = now - window_sec
        # prune old entries
        while bucket and bucket[0] < cutoff:
            bucket.pop(0)
        if len(bucket) >= limit:
            return False
        bucket.append(now)
    return True


def _get_rate_config():
    # format: "limit,window_seconds"
    def parse(value, default):
        raw = (value or "").strip()
        if not raw:
            return default
        try:
            limit_str, window_str = [p.strip() for p in raw.split(",", 1)]
            return int(limit_str), int(window_str)
        except Exception:
            return default

    return {
        "auth": parse(os.environ.get("RATE_LIMIT_AUTH"), (10, 300)),
        "subscribe": parse(os.environ.get("RATE_LIMIT_SUBSCRIBE"), (20, 3600)),
        "contact": parse(os.environ.get("RATE_LIMIT_CONTACT"), (20, 3600)),
    }


RATE_CONFIG = _get_rate_config()


def _env_bool(name, default=False):
    raw = os.environ.get(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def _mail_config():
    base_from = (os.environ.get("MAIL_FROM") or os.environ.get("SMTP_USER") or "").strip()
    academia_from = (os.environ.get("ACADEMIA_MAIL_FROM") or base_from).strip()
    return {
        "enabled": _env_bool("MAIL_ENABLED", False),
        "host": (os.environ.get("SMTP_HOST") or "").strip(),
        "port": int((os.environ.get("SMTP_PORT") or "587").strip()),
        "user": (os.environ.get("SMTP_USER") or "").strip(),
        "password": (os.environ.get("SMTP_PASS") or "").strip(),
        "from": base_from,
        "academia_from": academia_from,
        "to": (os.environ.get("CONTACT_TO") or "akatdemy@katarzyna.pe").strip(),
        "academia_to": (os.environ.get("ACADEMIA_CONTACT_TO") or os.environ.get("CONTACT_TO") or "akatdemy@katarzyna.pe").strip(),
        "use_tls": _env_bool("SMTP_USE_TLS", True),
        "use_ssl": _env_bool("SMTP_USE_SSL", False),
        "required": _env_bool("MAIL_REQUIRED", False),
    }


def _send_contact_email(payload):
    cfg = _mail_config()
    if not cfg["enabled"]:
        return True, "disabled"
    required_fields = ("host", "from", "to")
    missing = [field for field in required_fields if not cfg[field]]
    if missing:
        return False, f"Config de correo incompleta: {', '.join(missing)}"

    name = (payload.get("name") or "").strip()
    email = (payload.get("email") or "").strip().lower()
    phone = (payload.get("phone") or "").strip()
    subject = (payload.get("subject") or "").strip() or "Nuevo mensaje de contacto"
    message = (payload.get("message") or "").strip()

    msg = EmailMessage()
    msg["Subject"] = f"[Web] {subject}"
    msg["From"] = cfg["from"]
    msg["To"] = cfg["to"]
    if email:
        msg["Reply-To"] = email
    msg.set_content(
        "\n".join(
            [
                "Nuevo mensaje desde el formulario web",
                "",
                f"Nombre: {name}",
                f"Email: {email}",
                f"Telefono: {phone or '-'}",
                f"Asunto: {subject}",
                "",
                "Mensaje:",
                message,
            ]
        )
    )

    try:
        if cfg["use_ssl"]:
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=ssl.create_default_context(), timeout=15) as server:
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as server:
                if cfg["use_tls"]:
                    server.starttls(context=ssl.create_default_context())
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
    except Exception as exc:  # pylint: disable=broad-except
        return False, str(exc)
    return True, "sent"


def _is_rate_limited(scope):
    limit, window = RATE_CONFIG.get(scope, (0, 0))
    if not limit or not window:
        return False
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()
    key = f"{scope}:{ip}"
    return not _rate_limit_check(key, limit, window)


@app.route("/health", methods=["GET"])
def health():
    return jsonify(status="ok"), 200


def _admin_payload(admin):
    return {
        "id": admin.get("id"),
        "username": admin.get("username"),
        "role": admin.get("role"),
        "active": admin.get("active"),
    }


@app.route("/auth/bootstrap", methods=["POST"])
def auth_bootstrap():
    ensure_db()
    if _is_rate_limited("auth"):
        return jsonify(error="Demasiados intentos, intenta luego"), 429
    if admins_exist():
        return jsonify(error="Bootstrap ya realizado"), 400
    bootstrap_token = (os.environ.get("ADMIN_BOOTSTRAP_TOKEN") or "").strip()
    if APP_ENV == "production":
        if not bootstrap_token:
            return jsonify(error="Bootstrap deshabilitado en produccion"), 403
        provided = (request.headers.get("X-Bootstrap-Token") or "").strip()
        if not provided:
            payload = request.get_json(silent=True) or {}
            provided = (payload.get("token") or "").strip()
        if not provided or provided != bootstrap_token:
            return jsonify(error="Token invalido"), 403
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").strip()
    password = (payload.get("password") or "").strip()
    if not username or not password:
        return jsonify(error="Usuario y password son obligatorios"), 400
    admin_id = create_admin_user(username, password, role="super", active=True)
    return jsonify(id=admin_id, username=username, role="super"), 201


@app.route("/auth/login", methods=["POST"])
def auth_login():
    ensure_db()
    if _is_rate_limited("auth"):
        return jsonify(error="Demasiados intentos, intenta luego"), 429
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").strip()
    password = (payload.get("password") or "").strip()
    if not username or not password:
        return jsonify(error="Usuario y password son obligatorios"), 400
    admin = authenticate_admin(username, password)
    if not admin:
        return jsonify(error="Credenciales invalidas"), 401
    token, expires_at = create_admin_session(admin["id"], ttl_hours=app.config["ADMIN_SESSION_HOURS"])
    response = jsonify(token=token, expires_at=expires_at, admin=_admin_payload(admin))
    cookie_secure = (os.environ.get("ADMIN_TOKEN_SECURE") or ("1" if APP_ENV == "production" else "0")).lower() in ("1", "true", "yes", "on")
    cookie_samesite = os.environ.get("ADMIN_TOKEN_SAMESITE", "Strict")
    max_age = int(app.config["ADMIN_SESSION_HOURS"]) * 3600
    response.set_cookie(
        "admin_token",
        token,
        max_age=max_age,
        httponly=True,
        secure=cookie_secure,
        samesite=cookie_samesite,
        path="/",
    )
    return response, 200


@app.route("/auth/me", methods=["GET"])
@require_admin()
def auth_me():
    return jsonify(_admin_payload(g.admin)), 200


@app.route("/auth/logout", methods=["POST"])
@require_admin()
def auth_logout():
    token = _get_auth_token()
    revoke_admin_session(token)
    response = jsonify(message="Sesion cerrada")
    response.delete_cookie("admin_token", path="/")
    return response, 200


@app.route("/auth/admins", methods=["GET", "POST"])
@require_admin(roles={"super"})
def auth_admins():
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        username = (payload.get("username") or "").strip()
        password = (payload.get("password") or "").strip()
        role = (payload.get("role") or "editor").strip()
        active = payload.get("active", True)
        if not username or not password:
            return jsonify(error="Usuario y password son obligatorios"), 400
        if fetch_admin_by_username(username):
            return jsonify(error="Usuario ya existe"), 409
        admin_id = create_admin_user(username, password, role=role, active=bool(active))
        return jsonify(id=admin_id), 201
    return jsonify(list_admins()), 200


@app.route("/auth/admins/<int:admin_id>", methods=["PUT", "DELETE"])
@require_admin(roles={"super"})
def auth_admin_modify(admin_id):
    if request.method == "DELETE":
        delete_admin_user(admin_id)
        return jsonify(message="Eliminado"), 200
    payload = request.get_json(silent=True) or {}
    username = payload.get("username")
    role = payload.get("role")
    active = payload.get("active")
    password = payload.get("password")
    if username is not None:
        username = (username or "").strip()
        if not username:
            return jsonify(error="Usuario es obligatorio"), 400
        existing = fetch_admin_by_username(username)
        if existing and int(existing.get("id")) != int(admin_id):
            return jsonify(error="Usuario ya existe"), 409
        if not fetch_admin_by_id(admin_id):
            return jsonify(error="Usuario no encontrado"), 404
    update_admin_user(admin_id, role=role, active=active, password=password, username=username)
    return jsonify(message="Actualizado"), 200


@app.route("/subscribe", methods=["POST"])
def subscribe():
    ensure_db()
    if _is_rate_limited("subscribe"):
        return jsonify(error="Demasiados intentos, intenta luego"), 429
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    accepted_terms = str(data.get("accepted_terms") or "").strip().lower()
    if accepted_terms not in ("1", "true", "yes", "on"):
        return jsonify(error="Debes aceptar los terminos y condiciones"), 400

    if not EMAIL_REGEX.match(email):
        return jsonify(error="Email invalido"), 400

    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO subscriptions (email, created_at) VALUES (?, ?)",
                (email, datetime.utcnow().isoformat()),
            )
    except Exception as exc:  # pylint: disable=broad-except
        if "UNIQUE constraint" in str(exc):
            return jsonify(message="Suscripcion registrada"), 201
        raise
    finally:
        conn.close()

    print(f"[subscribe] new email saved: {email}")
    return jsonify(message="Suscripcion registrada"), 201

@app.route("/config/company", methods=["GET", "POST"])
@require_admin()
def company_config():
    ensure_db()
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        print("[company_config] POST payload:", payload)
        save_company(payload)
        return jsonify(message="Company info updated"), 200
    print("[company_config] GET")
    return jsonify(fetch_company())


@app.route("/api/brochure/upload", methods=["POST"])
@require_admin()
def brochure_upload():
    ensure_db()
    if "file" not in request.files:
        return jsonify(error="No se encontró archivo"), 400
    f = request.files["file"]
    if not f.filename or not f.filename.lower().endswith(".pdf"):
        return jsonify(error="Solo se permiten archivos PDF"), 400
    base_dir = os.path.dirname(os.path.abspath(__file__))
    upload_dir = os.path.join(base_dir, "..", "frontend", "assets")
    os.makedirs(upload_dir, exist_ok=True)
    dest = os.path.join(upload_dir, "brochure.pdf")
    f.save(dest)
    public_url = "/assets/brochure.pdf"
    set_brochure_url(public_url)
    return jsonify(url=public_url), 200


@app.route("/api/brochure/delete", methods=["POST"])
@require_admin()
def brochure_delete():
    ensure_db()
    base_dir = os.path.dirname(os.path.abspath(__file__))
    dest = os.path.join(base_dir, "..", "frontend", "assets", "brochure.pdf")
    try:
        if os.path.exists(dest):
            os.remove(dest)
    except Exception:
        pass
    set_brochure_url("")
    return jsonify(message="Brochure eliminado"), 200


@app.route("/config/page/<page>", methods=["GET", "POST"])
@require_admin()
def page_config(page):
    if page not in ALLOWED_PAGES:
        return jsonify(error="PÃ¡gina no encontrada"), 404
    ensure_db()
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        print(f"[page_config] POST page={page} payload keys={list(payload.keys())}")
        hero = payload.get("hero") or []
        story = payload.get("story") or {}
        team = payload.get("team") or []
        about = payload.get("about") or {}
        team_meta = payload.get("team_meta") or {}
        services = payload.get("services") or []
        services_meta = payload.get("services_meta") or {}
        replace_hero(page, hero)
        save_story(page, story)
        save_about(page, about)
        save_team_meta(page, team_meta)
        replace_team(page, team)
        replace_services(page, services)
        save_services_meta(page, services_meta)
        return jsonify(message="Page content updated"), 200
    print(f"[page_config] GET page={page}")
    data = get_page_data(page)
    print(f"[page_config] data hero={len(data.get('hero', []))} team={len(data.get('team', []))} about={'yes' if data.get('about') else 'no'}")
    return jsonify(data)


@app.route("/config/pages", methods=["GET", "POST"])
@require_admin()
def config_pages():
    ensure_db()
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        pages = payload.get("pages") or {}
        if not isinstance(pages, dict):
            return jsonify(error="Formato invalido"), 400
        filtered = {k: bool(v) for k, v in pages.items() if k in PAGE_VISIBILITY_KEYS}
        save_page_settings(filtered)
        return jsonify(message="Visibilidad actualizada"), 200
    settings = fetch_page_settings()
    data = {key: bool(settings.get(key, True)) for key in PAGE_VISIBILITY_KEYS}
    return jsonify(pages=data)


# API endpoints pensados para frontend separado
@app.route("/api/company", methods=["GET"])
def api_company():
    ensure_db()
    return jsonify(fetch_company())


@app.route("/api/pages", methods=["GET"])
def api_pages():
    ensure_db()
    settings = fetch_page_settings()
    data = {key: bool(settings.get(key, True)) for key in PAGE_VISIBILITY_KEYS}
    return jsonify(pages=data)


@app.route("/api/page/<page>", methods=["GET"])
def api_page(page):
    if page not in ALLOWED_PAGES:
        return jsonify(error="PÃ¡gina no encontrada"), 404
    ensure_db()
    if not _page_enabled_for_request(page):
        return jsonify(error="Pagina no disponible"), 404
    return jsonify(get_page_data(page))


# Publicaciones / categories API
@app.route("/api/publications", methods=["GET"])
def api_publications():
    ensure_db()
    if not _page_enabled_for_request("publicaciones"):
        return jsonify(error="Pagina no disponible"), 404
    active_only = request.args.get("all") is None
    return jsonify(fetch_publications(active_only=active_only))


@app.route("/api/publications/<int:pub_id>", methods=["GET"])
def api_publication(pub_id):
    ensure_db()
    if not _page_enabled_for_request("publicaciones"):
        return jsonify(error="Pagina no disponible"), 404
    data = fetch_publication(pub_id)
    if not data:
        return jsonify(error="No encontrado"), 404
    return jsonify(data)


@app.route("/api/publications/slug/<slug>", methods=["GET"])
def api_publication_by_slug(slug):
    ensure_db()
    if not _page_enabled_for_request("publicaciones"):
        return jsonify(error="Pagina no disponible"), 404
    data = fetch_publication_by_slug(slug)
    if not data:
        return jsonify(error="No encontrado"), 404
    return jsonify(data)


@app.route("/api/kdbweb", methods=["GET"])
def api_kdbweb_list():
    ensure_db()
    if not _page_enabled_for_request("kdbweb"):
        return jsonify(error="Pagina no disponible"), 404
    entries = fetch_kdbweb_entries()
    return jsonify(
        [
            {
                "position": entry.get("position"),
                "slug": entry.get("slug"),
                "parent_slug": entry.get("parent_slug"),
                "title": entry.get("title"),
                "card_title": entry.get("card_title"),
                "summary": entry.get("summary"),
                "hero_image_url": entry.get("hero_image_url"),
            }
            for entry in entries
        ]
    )


@app.route("/api/kdbweb/search", methods=["GET"])
def api_kdbweb_search():
    """
    Búsqueda profunda en todas las entradas de KATWeb.
    Busca en: title, card_title, summary, hero_title, hero_subtitle y dentro
    de meta_json (entradas de tratados, categorías de legislación, etc.).
    Parámetro: ?q=texto
    """
    import unicodedata
    import json as _json

    ensure_db()

    q = (request.args.get("q") or "").strip()
    if not q or len(q) < 2:
        return jsonify([])

    def norm(s):
        """Minúsculas + quita tildes."""
        if not s:
            return ""
        nfkd = unicodedata.normalize("NFD", str(s).lower())
        return "".join(c for c in nfkd if not unicodedata.combining(c))

    def extract_strings(obj):
        """Extrae recursivamente todos los strings de un objeto JSON."""
        if isinstance(obj, str):
            yield obj
        elif isinstance(obj, dict):
            for v in obj.values():
                yield from extract_strings(v)
        elif isinstance(obj, list):
            for v in obj:
                yield from extract_strings(v)

    qn = norm(q)
    all_entries = fetch_kdbweb_entries()

    # Mapa slug → título para breadcrumbs
    by_slug = {e["slug"]: e for e in all_entries}

    results = []
    seen = set()

    for entry in all_entries:
        slug = entry.get("slug", "")
        parent_slug = entry.get("parent_slug")
        entry_title = entry.get("card_title") or entry.get("title") or ""
        parent_entry = by_slug.get(parent_slug) if parent_slug else None
        parent_title = (parent_entry.get("card_title") or parent_entry.get("title") or "") if parent_entry else ""
        href = f"kdbweb-{slug}.html"

        # ── 1. Búsqueda en campos básicos de la entrada ──────────────────
        basic = [
            entry.get("title", ""),
            entry.get("card_title", ""),
            entry.get("summary", ""),
            entry.get("hero_title", ""),
            entry.get("hero_subtitle", ""),
        ]
        if any(qn in norm(f) for f in basic if f) and slug not in seen:
            seen.add(slug)
            results.append({
                "href": href,
                "label": entry_title,
                "context": parent_title or None,
                "summary": entry.get("summary") or "",
                "is_content": False,
            })

        # ── 2. Búsqueda profunda en meta_json ────────────────────────────
        meta_raw = entry.get("meta_json")
        if not meta_raw:
            continue
        try:
            meta = _json.loads(meta_raw)
        except Exception:
            continue

        # Tratados: array de convenios con title/date/button_label
        if isinstance(meta.get("entries"), list):
            for item in meta["entries"]:
                if not isinstance(item, dict):
                    continue
                item_title = item.get("title", "")
                item_date  = item.get("date", "")
                item_btn   = item.get("button_label", "")
                searchable = [item_title, item_date, item_btn]
                for sub in (item.get("sub_entries") or []):
                    if isinstance(sub, dict):
                        searchable += [sub.get("title", ""), sub.get("button_label", "")]
                if any(qn in norm(t) for t in searchable if t):
                    key = f"{slug}::entry::{item_title}"
                    if key not in seen:
                        seen.add(key)
                        results.append({
                            "href": href,
                            "label": item_title or entry_title,
                            "context": entry_title,
                            "summary": item_date or item_btn or "",
                            "is_content": True,
                        })

        # Legislación: tabs con categorías y normas
        if isinstance(meta.get("tabs"), dict):
            for tab_key, tab_val in meta["tabs"].items():
                if not isinstance(tab_val, dict):
                    continue
                for cat in (tab_val.get("categories") or []):
                    if not isinstance(cat, dict):
                        continue
                    cat_title = cat.get("title", "")
                    cat_desc  = cat.get("description", "")
                    items_text = []
                    for norm_item in (cat.get("items") or []):
                        if isinstance(norm_item, dict):
                            items_text += [norm_item.get("label", ""), norm_item.get("url", "")]
                        elif isinstance(norm_item, str):
                            items_text.append(norm_item)
                    searchable = [cat_title, cat_desc] + items_text
                    if any(qn in norm(t) for t in searchable if t):
                        tab_label = {"tributaria": "Tributaria", "aduanera": "Aduanera"}.get(tab_key, tab_key.capitalize())
                        key = f"{slug}::tab::{tab_key}::{cat_title}"
                        if key not in seen:
                            seen.add(key)
                            results.append({
                                "href": href,
                                "label": cat_title or entry_title,
                                "context": f"{entry_title} — {tab_label}",
                                "summary": cat_desc or "",
                                "is_content": True,
                            })

        # Doctrina: categorías con title/description
        if isinstance(meta.get("categories"), list):
            for cat in meta["categories"]:
                if not isinstance(cat, dict):
                    continue
                cat_title = cat.get("title", "")
                cat_desc  = cat.get("description", "")
                if any(qn in norm(t) for t in [cat_title, cat_desc] if t):
                    key = f"{slug}::cat::{cat_title}"
                    if key not in seen:
                        seen.add(key)
                        results.append({
                            "href": href,
                            "label": cat_title or entry_title,
                            "context": entry_title,
                            "summary": cat_desc or "",
                            "is_content": True,
                        })

        # Tribunal Fiscal: herramientas (tools)
        if isinstance(meta.get("tools"), list):
            for tool in meta["tools"]:
                if not isinstance(tool, dict):
                    continue
                tool_title = tool.get("card_title", "")
                tool_desc  = tool.get("card_desc", "")
                if any(qn in norm(t) for t in [tool_title, tool_desc] if t):
                    key = f"{slug}::tool::{tool_title}"
                    if key not in seen:
                        seen.add(key)
                        results.append({
                            "href": href,
                            "label": tool_title or entry_title,
                            "context": entry_title,
                            "summary": tool_desc or "",
                            "is_content": True,
                        })

        # Fallback genérico: cualquier string dentro del meta_json que coincida
        # Solo aplica si la entrada no fue capturada por nada de lo anterior
        if slug not in seen:
            if any(qn in norm(t) for t in extract_strings(meta)):
                seen.add(slug)
                results.append({
                    "href": href,
                    "label": entry_title,
                    "context": parent_title or None,
                    "summary": entry.get("summary") or "",
                    "is_content": False,
                })

    return jsonify(results[:20])


@app.route("/api/kdbweb/<slug>", methods=["GET"])
def api_kdbweb_detail(slug):
    ensure_db()
    if not _page_enabled_for_request("kdbweb"):
        return jsonify(error="Pagina no disponible"), 404
    entry = fetch_kdbweb_entry_by_slug(slug)
    if not entry:
        return jsonify(error="No encontrado"), 404
    return jsonify(entry)


@app.route("/api/kdbweb", methods=["POST"])
@require_admin()
def api_kdbweb_save():
    ensure_db()
    payload = request.get_json(silent=True) or {}
    entries = payload.get("entries") or []
    if not isinstance(entries, list):
        return jsonify(error="Formato invalido"), 400
    replace_kdbweb_entries(entries)
    return jsonify(message="KDBWEB actualizado"), 200


# ─── KATWeb Boletines (Tribunal Fiscal) ──────────────────────────────────────

@app.route("/api/katweb/boletines", methods=["GET"])
def api_katweb_boletines_get():
    ensure_db()
    boletines = fetch_katweb_boletines()
    return jsonify(boletines)


@app.route("/api/katweb/boletines", methods=["POST"])
@require_admin()
def api_katweb_boletines_save():
    ensure_db()
    payload = request.get_json(silent=True) or {}
    boletines = payload.get("boletines") or []
    if not isinstance(boletines, list):
        return jsonify(error="Formato invalido"), 400
    replace_katweb_boletines(boletines)
    saved = fetch_katweb_boletines()
    return jsonify(message="Boletines actualizados", boletines=saved), 200


@app.route("/api/publications", methods=["POST"])
@require_admin()
def api_create_publication():
    ensure_db()
    payload = request.get_json(silent=True) or {}
    print(f"[api_create_publication] payload={payload}")
    try:
        pub_id = save_publication(payload)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(id=pub_id), 200


@app.route("/api/publications/<int:pub_id>", methods=["PUT", "DELETE"])
@require_admin()
def api_modify_publication(pub_id):
    ensure_db()
    if request.method == "DELETE":
        delete_publication(pub_id)
        return jsonify(message="Deleted"), 200
    payload = request.get_json(silent=True) or {}
    print(f"[api_modify_publication] pub_id={pub_id} payload={payload}")
    payload["id"] = pub_id
    try:
        save_publication(payload)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(message="Updated"), 200


@app.route("/api/categories", methods=["GET", "POST"])
def api_categories():
    ensure_db()
    if request.method == "GET" and not _page_enabled_for_request("publicaciones"):
        return jsonify(error="Pagina no disponible"), 404
    if request.method == "POST":
        if not get_admin_by_token(_get_auth_token()):
            return jsonify(error="No autorizado"), 401
        payload = request.get_json(silent=True) or {}
        save_category(payload)
        return jsonify(message="Saved"), 200
    return jsonify(fetch_categories())


@app.route("/api/media", methods=["GET"])
@require_admin()
def api_media_list():
    limit = request.args.get("limit") or "200"
    prefix = request.args.get("prefix")
    token = request.args.get("token")
    delimiter = request.args.get("delimiter")
    try:
        limit = int(limit)
    except ValueError:
        limit = 200
    limit = max(1, min(limit, 500))
    try:
        items, next_token, resolved_prefix, folders = list_media_objects(
            limit=limit,
            prefix_override=prefix,
            continuation=token,
            delimiter="/" if delimiter else None,
        )
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        app.logger.exception("Error listing media from S3")
        return jsonify(error="No se pudo listar el repositorio de imagenes"), 500
    return jsonify(items=items, folders=folders, next_token=next_token, prefix=resolved_prefix), 200


@app.route("/api/media/upload", methods=["POST"])
@require_admin()
def api_media_upload():
    """Server-side media upload — bypasses S3 CORS restrictions."""
    import mimetypes as _mimetypes
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify(error="No se recibió ningún archivo"), 400
    content_type = file.content_type or _mimetypes.guess_type(file.filename)[0] or ""
    if content_type and not content_type.lower().startswith("image/"):
        return jsonify(error="Solo se aceptan imágenes"), 400
    prefix = (request.form.get("prefix") or "").strip() or None
    try:
        result = upload_file_object(file.stream, file.filename, content_type=content_type or None, prefix_override=prefix)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        app.logger.exception("Error uploading media server-side")
        return jsonify(error="No se pudo subir el archivo"), 500
    return jsonify(result), 200


@app.route("/api/media/presign", methods=["POST"])
@require_admin()
def api_media_presign():
    payload = request.get_json(silent=True) or {}
    filename = (payload.get("filename") or "").strip()
    content_type = (payload.get("content_type") or "").strip()
    size = payload.get("size")
    prefix = payload.get("prefix") or None
    if not filename:
        return jsonify(error="filename es obligatorio"), 400
    if content_type and not content_type.lower().startswith("image/"):
        return jsonify(error="Solo se aceptan imagenes"), 400
    if not content_type:
        guessed = mimetypes.guess_type(filename)[0] or ""
        if guessed and not guessed.lower().startswith("image/"):
            return jsonify(error="Solo se aceptan imagenes"), 400
    try:
        max_bytes_env = int(os.environ.get("S3_UPLOAD_MAX_BYTES", "10485760"))
    except ValueError:
        max_bytes_env = 10485760
    if size is not None:
        try:
            size = int(size)
        except ValueError:
            size = None
        if size is not None and size > max_bytes_env:
            return jsonify(error="Imagen supera el maximo permitido"), 400
    try:
        data = create_presigned_post(
            filename=filename,
            content_type=content_type or None,
            max_bytes=max_bytes_env,
            prefix_override=prefix,
        )
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        app.logger.exception("Error generating presigned upload")
        return jsonify(error="No se pudo preparar la subida"), 500
    return jsonify(data), 200


@app.route("/api/media/delete", methods=["POST"])
@require_admin()
def api_media_delete():
    payload = request.get_json(silent=True) or {}
    key = (payload.get("key") or "").strip()
    if not key:
        return jsonify(error="key es obligatorio"), 400
    try:
        delete_media_object(key)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        app.logger.exception("Error deleting media from S3")
        return jsonify(error="No se pudo eliminar la imagen"), 500
    return jsonify(message="Eliminado"), 200


@app.route("/api/media/rename", methods=["POST"])
@require_admin()
def api_media_rename():
    payload = request.get_json(silent=True) or {}
    key = (payload.get("key") or "").strip()
    new_name = (payload.get("new_name") or "").strip()
    if not key or not new_name:
        return jsonify(error="key y new_name son obligatorios"), 400
    try:
        new_key, url = rename_media_object(key, new_name)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        app.logger.exception("Error renaming media from S3")
        return jsonify(error="No se pudo renombrar la imagen"), 500
    return jsonify(key=new_key, url=url), 200


@app.route("/api/media/move", methods=["POST"])
@require_admin()
def api_media_move():
    payload = request.get_json(silent=True) or {}
    key = (payload.get("key") or "").strip()
    target_prefix = (payload.get("target_prefix") or "").strip()
    if not key:
        return jsonify(error="key es obligatorio"), 400
    try:
        old_url = get_public_url_for_key(key)
        new_key, url = move_media_object(key, target_prefix)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        app.logger.exception("Error moving media in S3")
        return jsonify(error="No se pudo mover la imagen"), 500
    try:
        update_all_url_references(old_url, url)
    except Exception:
        app.logger.exception("Error updating URL references after move")
    return jsonify(key=new_key, url=url), 200


@app.route("/api/media/optimize", methods=["POST"])
@require_admin()
def api_media_optimize():
    payload = request.get_json(silent=True) or {}
    key = (payload.get("key") or "").strip()
    if not key:
        return jsonify(error="key es obligatorio"), 400
    try:
        result = optimize_media_object(key)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        app.logger.exception("Error optimizing media")
        return jsonify(error="No se pudo optimizar la imagen"), 500
    return jsonify(result), 200


@app.route("/api/media/optimize-all", methods=["POST"])
@require_admin()
def api_media_optimize_all():
    payload = request.get_json(silent=True) or {}
    prefix = (payload.get("prefix") or "").strip()
    try:
        all_keys = []
        token = None
        while True:
            items, next_token, _, _ = list_media_objects(
                limit=500,
                prefix_override=prefix or None,
                continuation=token,
                delimiter=None,
            )
            all_keys.extend(item["key"] for item in items)
            token = next_token
            if not token:
                break
    except Exception:
        app.logger.exception("Error listing media for optimize-all")
        return jsonify(error="No se pudo listar las imágenes"), 500

    import gc
    stats = {"optimized": 0, "skipped": 0, "errors": 0, "saved_bytes": 0, "total": len(all_keys)}
    for key in all_keys:
        try:
            r = optimize_media_object(key)
            if r.get("skipped"):
                stats["skipped"] += 1
            else:
                stats["optimized"] += 1
                stats["saved_bytes"] += r.get("saved", 0)
        except Exception as exc:
            app.logger.warning("optimize-all failed for %s: %s", key, exc)
            stats["errors"] += 1
        finally:
            gc.collect()
    return jsonify(stats), 200


@app.route("/api/media/folder", methods=["POST"])
@require_admin()
def api_media_folder():
    payload = request.get_json(silent=True) or {}
    folder_name = (payload.get("folder_name") or "").strip()
    prefix = payload.get("prefix")
    if not folder_name:
        return jsonify(error="folder_name es obligatorio"), 400
    try:
        key = create_media_folder(folder_name, prefix_override=prefix)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        app.logger.exception("Error creating media folder in S3")
        return jsonify(error="No se pudo crear la carpeta"), 500
    return jsonify(prefix=key), 200


@app.route("/api/media/folder/delete", methods=["POST"])
@require_admin()
def api_media_folder_delete():
    payload = request.get_json(silent=True) or {}
    prefix = (payload.get("prefix") or "").strip()
    if not prefix:
        return jsonify(error="prefix es obligatorio"), 400
    try:
        delete_media_folder(prefix)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        app.logger.exception("Error deleting media folder in S3")
        return jsonify(error="No se pudo eliminar la carpeta"), 500
    return jsonify(message="Eliminada"), 200


@app.route("/api/categories/<int:cat_id>", methods=["DELETE"])
@require_admin()
def api_delete_category(cat_id):
    ensure_db()
    delete_category(cat_id)
    return jsonify(message="Deleted"), 200




@app.route("/subscriptions", methods=["GET"])
@require_admin()
def list_subscriptions():
    ensure_db()
    subs = fetch_subscriptions()
    return jsonify(subs)


@app.route("/subscriptions/<int:sub_id>", methods=["DELETE"])
@require_admin()
def remove_subscription(sub_id):
    ensure_db()
    delete_subscription(sub_id)
    return jsonify(message="Deleted"), 200


@app.route("/api/subscriptions", methods=["GET"])
@require_admin()
def api_subscriptions():
    ensure_db()
    return jsonify(fetch_subscriptions())


@app.route("/api/contact", methods=["GET", "POST"])
def api_contact():
    ensure_db()
    if not _page_enabled_for_request("contacto"):
        return jsonify(error="Pagina no disponible"), 404
    if request.method == "GET":
        admin = get_admin_by_token(_get_auth_token())
        if not admin:
            return jsonify(error="No autorizado"), 401
        limit = request.args.get("limit") or 200
        try:
            limit = int(limit)
        except ValueError:
            limit = 200
        limit = max(1, min(limit, 500))
        return jsonify(fetch_contact_messages(limit=limit))

    if _is_rate_limited("contact"):
        return jsonify(error="Demasiados intentos, intenta luego"), 429
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    email = (payload.get("email") or "").strip().lower()
    message = (payload.get("message") or "").strip()
    if not name or not email or not message:
        return jsonify(error="Nombre, email y mensaje son obligatorios"), 400
    if not EMAIL_REGEX.match(email):
        return jsonify(error="Email invÃ¡lido"), 400
    if len(message) > 4000:
        return jsonify(error="El mensaje es demasiado largo"), 400
    save_contact_message(payload, request.remote_addr, request.headers.get("User-Agent"))
    sent, detail = _send_contact_email(payload)
    if not sent:
        app.logger.exception("No se pudo enviar correo de contacto: %s", detail)
        if _mail_config()["required"]:
            return jsonify(error="Mensaje recibido, pero no se pudo notificar por correo"), 502
    return jsonify(message="Mensaje recibido"), 201


@app.route("/api/contact/<int:message_id>", methods=["DELETE"])
@require_admin()
def api_contact_delete(message_id):
    ensure_db()
    if not _page_enabled_for_request("contacto"):
        return jsonify(error="Pagina no disponible"), 404
    delete_contact_message(message_id)
    return jsonify(message="Eliminado"), 200

@app.route("/swagger.json", methods=["GET"])
def swagger_json():
    base = request.host_url.rstrip("/")
    spec = {
        "openapi": "3.0.1",
        "info": {"title": "KDB API", "version": "1.0.0", "description": "API del backend (contenidos, suscripciones, configuraciÃ³n)."},
        "servers": [{"url": base}],
        "paths": {
            "/health": {
                "get": {
                    "summary": "Healthcheck",
                    "description": "Verifica que el servicio estÃ© en lÃ­nea.",
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/api/categories": {
                "get": {"summary": "Listar categorÃ­as", "description": "Devuelve todas las categorÃ­as.", "responses": {"200": {"description": "OK"}}},
                "post": {
                    "summary": "Crear/actualizar categorÃ­a",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}}},
                    "responses": {"200": {"description": "Guardada"}},
                },
            },
            "/api/categories/{cat_id}": {
                "delete": {
                    "summary": "Eliminar categorÃ­a",
                    "parameters": [{"in": "path", "name": "cat_id", "required": True, "schema": {"type": "integer"}}],
                    "responses": {"200": {"description": "Eliminado"}},
                }
            },
            "/api/media": {
                "get": {
                    "summary": "Listar imagenes del repositorio",
                    "description": "Devuelve objetos desde el bucket S3 configurado.",
                    "parameters": [
                        {"in": "query", "name": "prefix", "schema": {"type": "string"}, "description": "Prefijo opcional"},
                        {"in": "query", "name": "limit", "schema": {"type": "integer"}, "description": "Cantidad maxima (1-500)"},
                        {"in": "query", "name": "token", "schema": {"type": "string"}, "description": "Paginacion (ContinuationToken)"},
                    ],
                    "responses": {"200": {"description": "OK"}, "400": {"description": "Configuracion incompleta"}},
                }
            },
            "/api/media/presign": {
            "/api/media/delete": {
                "post": {
                    "summary": "Eliminar imagen",
                    "description": "Elimina una imagen del bucket S3.",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "key": {"type": "string"}
                                    },
                                    "required": ["key"]
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "Eliminado"}, "400": {"description": "Datos invalidos"}}
                }
            },
            "/api/media/rename": {
            "/api/media/folder": {
                "post": {
                    "summary": "Crear carpeta",
                    "description": "Crea un prefijo (carpeta) en el bucket S3.",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "folder_name": {"type": "string"},
                                        "prefix": {"type": "string"}
                                    },
                                    "required": ["folder_name"]
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "Creada"}, "400": {"description": "Datos invalidos"}}
                }
            },

                "post": {
                    "summary": "Renombrar imagen",
                    "description": "Renombra una imagen dentro del bucket S3.",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "key": {"type": "string"},
                                        "new_name": {"type": "string"}
                                    },
                                    "required": ["key", "new_name"]
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "Renombrado"}, "400": {"description": "Datos invalidos"}}
                }
            },

                "post": {
                    "summary": "Generar URL de subida",
                    "description": "Genera un presigned POST para subir imagenes a S3.",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "filename": {"type": "string"},
                                        "content_type": {"type": "string"},
                                        "size": {"type": "integer"},
                                        "prefix": {"type": "string"}
                                    },
                                    "required": ["filename"]
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "OK"}, "400": {"description": "Datos invalidos"}}
                }
            },
            "/api/publications": {
                "get": {
                    "summary": "Listar publicaciones",
                    "description": "Retorna publicaciones; por defecto solo activas. Usar all=1 para incluir inactivas.",
                    "parameters": [{"in": "query", "name": "all", "schema": {"type": "string"}, "description": "Si se envÃ­a, incluye inactivas"}],
                    "responses": {"200": {"description": "OK"}},
                },
                "post": {
                    "summary": "Crear publicaciÃ³n",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}},
                    "responses": {"200": {"description": "Creada"}},
                },
            },
            "/api/publications/{pub_id}": {
                "get": {
                    "summary": "Obtener publicaciÃ³n",
                    "parameters": [{"in": "path", "name": "pub_id", "required": True, "schema": {"type": "integer"}}],
                    "responses": {"200": {"description": "OK"}, "404": {"description": "No encontrada"}},
                },
                "put": {
                    "summary": "Actualizar publicaciÃ³n",
                    "parameters": [{"in": "path", "name": "pub_id", "required": True, "schema": {"type": "integer"}}],
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}},
                    "responses": {"200": {"description": "Actualizada"}},
                },
                "delete": {
                    "summary": "Eliminar publicaciÃ³n",
                    "parameters": [{"in": "path", "name": "pub_id", "required": True, "schema": {"type": "integer"}}],
                    "responses": {"200": {"description": "Eliminada"}},
                },
            },
            "/subscribe": {
                "post": {
                    "summary": "Registrar suscripciÃ³n",
                    "description": "Registra un correo en la lista de suscriptores. Devuelve 409 si el correo ya existe o 400 si es invÃ¡lido.",
                    "requestBody": {
                        "required": True,
                        "content": {"application/json": {"schema": {"type": "object", "properties": {"email": {"type": "string"}}, "required": ["email"]}}},
                    },
                    "responses": {"201": {"description": "Registrado"}, "400": {"description": "Email invÃ¡lido"}, "409": {"description": "Duplicado"}},
                }
            },
            "/subscriptions": {
                "get": {
                    "summary": "Listar suscriptores",
                    "description": "Devuelve la lista (mÃ¡x 500) de suscriptores ordenados por fecha desc.",
                    "responses": {"200": {"description": "Lista"}},
                }
            },
            "/subscriptions/{sub_id}": {
                "delete": {
                    "summary": "Eliminar suscriptor",
                    "description": "Elimina un suscriptor por id.",
                    "parameters": [{"in": "path", "name": "sub_id", "required": True, "schema": {"type": "integer"}}],
                    "responses": {"200": {"description": "Eliminado"}},
                }
            },
            "/api/contact": {
                "get": {
                    "summary": "Listar mensajes de contacto",
                    "description": "Devuelve mensajes de contacto. Usa limit para acotar resultados.",
                    "parameters": [{"in": "query", "name": "limit", "schema": {"type": "integer"}}],
                    "responses": {"200": {"description": "OK"}},
                },
                "post": {
                    "summary": "Enviar mensaje de contacto",
                    "description": "Registra un mensaje enviado desde la pagina de contacto.",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "name": {"type": "string"},
                                        "email": {"type": "string"},
                                        "phone": {"type": "string"},
                                        "subject": {"type": "string"},
                                        "message": {"type": "string"},
                                    },
                                    "required": ["name", "email", "message"],
                                }
                            }
                        },
                    },
                    "responses": {"201": {"description": "Registrado"}, "400": {"description": "Datos invalidos"}},
                },
            },
            "/api/contact/{message_id}": {
                "delete": {
                    "summary": "Eliminar mensaje de contacto",
                    "parameters": [{"in": "path", "name": "message_id", "required": True, "schema": {"type": "integer"}}],
                    "responses": {"200": {"description": "Eliminado"}},
                }
            },
            "/api/company": {
                "get": {
                    "summary": "Datos de la empresa",
                    "description": "Devuelve la informaciÃ³n pÃºblica de la empresa (nombre, tagline, contacto, redes).",
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/api/page/{page}": {
                "get": {
                    "summary": "Contenido pÃºblico por pÃ¡gina",
                    "description": "Devuelve contenido estructurado (hero, story, team, about, services) para la pÃ¡gina indicada.",
                    "parameters": [{"in": "path", "name": "page", "required": True, "schema": {"type": "string"}}],
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/config/company": {
                "get": {
                    "summary": "Obtener datos de empresa (panel)",
                    "description": "Devuelve datos para ediciÃ³n en el panel admin.",
                    "responses": {"200": {"description": "OK"}},
                },
                "post": {
                    "summary": "Actualizar datos de empresa (panel)",
                    "description": "Actualiza la info de empresa editable desde el panel admin.",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}},
                    "responses": {"200": {"description": "Actualizado"}},
                },
            },
            "/config/page/{page}": {
                "get": {
                    "summary": "Obtener contenido editable (panel)",
                    "description": "Devuelve contenido editable para el panel (hero/story/team/about/services).",
                    "parameters": [{"in": "path", "name": "page", "required": True, "schema": {"type": "string"}}],
                    "responses": {"200": {"description": "OK"}},
                },
                "post": {
                    "summary": "Actualizar contenido editable (panel)",
                    "description": "Reemplaza el contenido editable de la pÃ¡gina (hero/story/team/about/services).",
                    "parameters": [{"in": "path", "name": "page", "required": True, "schema": {"type": "string"}}],
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}},
                    "responses": {"200": {"description": "Actualizado"}},
                },
            },
        },
    }
    return jsonify(spec)


# ─── Academia: Course Categories ─────────────────────────────────────────────

@app.route("/api/courses/categories", methods=["GET"])
def api_course_categories():
    ensure_db()
    return jsonify(get_course_categories())


@app.route("/api/courses/categories", methods=["POST"])
@require_admin()
def api_create_course_category():
    ensure_db()
    import re as _re
    data = request.get_json(silent=True) or {}
    label = (data.get("label") or "").strip()
    if not label:
        return jsonify(error="label es requerido"), 400
    slug = (data.get("slug") or "").strip().lower()
    if not slug:
        base_slug = _re.sub(r'[^a-z0-9]+', '-', label.lower()).strip('-') or "categoria"
        existing_slugs = {c["slug"] for c in get_course_categories()}
        slug, counter = base_slug, 0
        while slug in existing_slugs:
            counter += 1
            slug = f"{base_slug}-{counter}"
    position = int(data.get("position") or 0)
    try:
        cat = create_course_category(slug, label, position)
        try:
            from moodle_service import create_moodle_category
            moodle_cat_id = create_moodle_category(label, idnumber=slug)
            cat = update_course_category(cat["id"], slug, label, position, moodle_category_id=moodle_cat_id)
        except Exception as m_exc:
            app.logger.warning("Moodle create_category failed: %s", m_exc)
        return jsonify(cat), 201
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.route("/api/courses/categories/<int:cat_id>", methods=["PUT"])
@require_admin()
def api_update_course_category(cat_id):
    ensure_db()
    data = request.get_json(silent=True) or {}
    slug = (data.get("slug") or "").strip().lower()
    label = (data.get("label") or "").strip()
    if not slug or not label:
        return jsonify(error="slug y label son requeridos"), 400
    position = int(data.get("position") or 0)
    description = (data.get("description") or "").strip()
    idnumber = data.get("idnumber")
    if idnumber is not None:
        idnumber = idnumber.strip()
    existing_cats = get_course_categories()
    existing = next((c for c in existing_cats if c["id"] == cat_id), None)
    moodle_cat_id = existing.get("moodle_category_id") if existing else None
    cat = update_course_category(cat_id, slug, label, position, moodle_category_id=moodle_cat_id)
    if not cat:
        return jsonify(error="Categoría no encontrada"), 404
    if moodle_cat_id:
        try:
            from moodle_service import update_moodle_category
            update_moodle_category(moodle_cat_id, label, description=description, idnumber=idnumber)
        except Exception as m_exc:
            app.logger.warning("Moodle update_category failed: %s", m_exc)
    return jsonify(cat)


@app.route("/api/courses/categories/<int:cat_id>", methods=["DELETE"])
@require_admin()
def api_delete_course_category(cat_id):
    ensure_db()
    existing_cats = get_course_categories()
    existing = next((c for c in existing_cats if c["id"] == cat_id), None)
    if existing and existing.get("moodle_category_id"):
        try:
            from moodle_service import delete_moodle_category
            delete_moodle_category(existing["moodle_category_id"])
        except Exception as m_exc:
            app.logger.warning("Moodle delete_category failed: %s", m_exc)
    delete_course_category(cat_id)
    return jsonify(ok=True)


# ─── Academia: Courses (público) ─────────────────────────────────────────────

@app.route("/api/courses", methods=["GET"])
def api_courses():
    ensure_db()
    category = request.args.get("category") or None
    courses = fetch_courses(published_only=True, category=category)
    return jsonify(courses)


@app.route("/api/courses/<slug>", methods=["GET"])
def api_course_by_slug(slug):
    ensure_db()
    course = fetch_course_by_slug(slug, published_only=True)
    if not course:
        return jsonify(error="Curso no encontrado"), 404
    return jsonify(course)


# ─── Payment config ──────────────────────────────────────────────────────────

@app.route("/api/payment-config", methods=["GET"])
def api_payment_config():
    ensure_db()
    return jsonify(get_payment_config())


@app.route("/config/payment", methods=["POST"])
@require_admin()
def api_save_payment_config():
    ensure_db()
    data = request.get_json(silent=True) or {}
    save_payment_config(data)
    return jsonify(message="Configuración de pagos guardada"), 200


# ─── Academia: Moodle sync helper ────────────────────────────────────────────

def _push_course_to_moodle(course_data):
    """Empuja título, descripción y categoría a Moodle. La visibilidad en Moodle es independiente."""
    moodle_course_id = course_data.get("moodle_course_id")
    if not moodle_course_id:
        return
    try:
        from moodle_service import update_moodle_course_metadata
        moodle_cat_id = None
        cat_id = course_data.get("category_id")
        category_slug = course_data.get("category")
        if cat_id or category_slug:
            cats = get_course_categories()
            cat = (
                next((c for c in cats if c["id"] == cat_id), None)
                if cat_id
                else next((c for c in cats if c["slug"] == category_slug), None)
            )
            if cat:
                moodle_cat_id = cat.get("moodle_category_id")
        update_moodle_course_metadata(
            moodle_course_id,
            title=course_data.get("title", ""),
            description=course_data.get("description", ""),
            moodle_category_id=moodle_cat_id,
        )
    except Exception as exc:
        app.logger.warning("Moodle course push failed (course_id=%s): %s", moodle_course_id, exc)


# ─── Academia: Courses (admin CRUD) ──────────────────────────────────────────

@app.route("/api/admin/courses", methods=["GET"])
@require_admin()
def api_admin_courses():
    ensure_db()
    courses = fetch_courses(published_only=False)
    return jsonify(courses)


def _unique_course_slug(base_slug):
    """Genera un slug que no exista ya en la tabla de cursos."""
    import re as _re2
    existing = {c["slug"] for c in fetch_courses(published_only=False)}
    slug = base_slug
    if slug not in existing:
        return slug
    # Strip trailing -N and retry with counter
    base = _re2.sub(r"-\d+$", "", slug)
    i = 2
    while True:
        candidate = f"{base}-{i}"
        if candidate not in existing:
            return candidate
        i += 1


def _slugify(text):
    import re as _re2, unicodedata
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = text.lower().strip()
    text = _re2.sub(r"[^\w\s-]", "", text)
    text = _re2.sub(r"[\s_]+", "-", text)
    text = _re2.sub(r"-+", "-", text).strip("-")
    return text or "curso"


@app.route("/api/admin/courses", methods=["POST"])
@require_admin()
def api_admin_create_course():
    ensure_db()
    data = request.get_json(silent=True) or {}
    if not data.get("title"):
        return jsonify(error="title es requerido"), 400
    # Auto-generate and deduplicate slug
    base = _slugify(data.get("slug") or data["title"])
    data["slug"] = _unique_course_slug(base)
    try:
        cid = save_course(data)
        # Create in Moodle if not already linked
        if not data.get("moodle_course_id"):
            try:
                from moodle_service import create_moodle_course
                moodle_cat_id = None
                cat_id = data.get("category_id")
                if cat_id:
                    cats = get_course_categories()
                    cat = next((c for c in cats if c["id"] == cat_id), None)
                    if cat:
                        moodle_cat_id = cat.get("moodle_category_id")
                new_moodle_id = create_moodle_course(
                    title=data["title"],
                    description=data.get("description", ""),
                    shortname=data["slug"],
                    moodle_category_id=moodle_cat_id,
                    visible=data.get("is_published", False),
                )
                set_course_moodle_id(cid, new_moodle_id)
                data["moodle_course_id"] = new_moodle_id
            except Exception as exc:
                app.logger.warning("Moodle create course failed: %s", exc)
        else:
            _push_course_to_moodle(data)
        course = fetch_course_by_id(cid)
        return jsonify(course), 201
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.route("/api/admin/courses/<int:course_id>", methods=["GET"])
@require_admin()
def api_admin_get_course(course_id):
    ensure_db()
    course = fetch_course_by_id(course_id)
    if not course:
        return jsonify(error="Curso no encontrado"), 404
    return jsonify(course)


@app.route("/api/admin/courses/<int:course_id>", methods=["PUT"])
@require_admin()
def api_admin_update_course(course_id):
    ensure_db()
    incoming = request.get_json(silent=True) or {}
    existing = fetch_course_by_id(course_id)
    if not existing:
        return jsonify(error="Curso no encontrado"), 404
    # Merge: existing values are the base, incoming fields override
    merged = {**existing, **incoming}
    # moodle_course_id es inmutable una vez asignado — se ignora si viene en el payload
    merged["moodle_course_id"] = existing.get("moodle_course_id")
    # Remove modules from merged dict (save_course handles them from incoming only)
    merged.pop("modules", None)
    if "modules" in incoming:
        merged["modules"] = incoming["modules"]
    try:
        save_course(merged, course_id=course_id)
        _push_course_to_moodle(merged)
        return jsonify(message="Curso actualizado"), 200
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.route("/api/admin/courses/<int:course_id>/moodle", methods=["POST"])
@require_admin()
def api_admin_course_create_in_moodle(course_id):
    """Crea en Moodle un curso KDB que aún no tiene moodle_course_id."""
    ensure_db()
    course = fetch_course_by_id(course_id)
    if not course:
        return jsonify(error="Curso no encontrado"), 404
    if course.get("moodle_course_id"):
        return jsonify(error="El curso ya está vinculado a Moodle", moodle_course_id=course["moodle_course_id"]), 409
    try:
        from moodle_service import create_moodle_course
        moodle_cat_id = None
        cat_id = course.get("category_id")
        if cat_id:
            cats = get_course_categories()
            cat = next((c for c in cats if c["id"] == cat_id), None)
            if cat:
                moodle_cat_id = cat.get("moodle_category_id")
        new_moodle_id = create_moodle_course(
            title=course["title"],
            description=course.get("description", ""),
            shortname=course["slug"],
            moodle_category_id=moodle_cat_id,
            visible=course.get("is_published", False),
        )
        set_course_moodle_id(course_id, new_moodle_id)
        return jsonify(moodle_course_id=new_moodle_id, message="Curso creado en Moodle"), 201
    except Exception as exc:
        return jsonify(error=str(exc)), 500


@app.route("/api/admin/courses/<int:course_id>/moodle", methods=["GET"])
@require_admin()
def api_admin_course_moodle_data(course_id):
    """Retorna los campos actuales del curso en Moodle para precargar el formulario."""
    ensure_db()
    course = fetch_course_by_id(course_id)
    if not course or not course.get("moodle_course_id"):
        return jsonify(error="Curso sin Moodle ID"), 404
    try:
        from moodle_service import get_moodle_course_by_id
        mdata = get_moodle_course_by_id(course["moodle_course_id"])
        if not mdata:
            return jsonify(error="Curso no encontrado en Moodle"), 404
        cats = get_course_categories()
        cat = next((c for c in cats if c.get("moodle_category_id") == mdata.get("moodle_category_id")), None)
        mdata["kdb_category_slug"] = cat["slug"] if cat else None
        return jsonify(mdata)
    except Exception as exc:
        return jsonify(error=str(exc)), 500


@app.route("/api/admin/courses/<int:course_id>", methods=["DELETE"])
@require_admin()
def api_admin_delete_course(course_id):
    ensure_db()
    existing = fetch_course_by_id(course_id)
    if not existing:
        return jsonify(error="Curso no encontrado"), 404
    delete_course(course_id)
    return jsonify(message="Curso eliminado"), 200


# ─── Academia: Moodle category list & import ─────────────────────────────────

@app.route("/api/admin/moodle/categories", methods=["GET"])
@require_admin()
def api_admin_moodle_categories():
    """Lista categorías de Moodle cruzadas con las de KDB."""
    ensure_db()
    try:
        from moodle_service import get_moodle_categories
        moodle_cats = get_moodle_categories()
    except Exception as exc:
        return jsonify(error=str(exc)), 500
    kdb_cats = get_course_categories()
    result = []
    for mc in moodle_cats:
        kdb_cat = next((c for c in kdb_cats if c.get("moodle_category_id") == mc["id"]), None)
        result.append({
            "moodle_category_id": mc["id"],
            "name": mc.get("name", ""),
            "idnumber": mc.get("idnumber") or "",
            "description": mc.get("description", ""),
            "parent": mc.get("parent", 0),
            "coursecount": mc.get("coursecount", 0),
            "visible": bool(mc.get("visible", 1)),
            "sortorder": mc.get("sortorder", 0),
            "linked": kdb_cat is not None,
            "kdb_id": kdb_cat["id"] if kdb_cat else None,
            "kdb_slug": kdb_cat["slug"] if kdb_cat else None,
        })
    result.sort(key=lambda x: x["sortorder"])
    return jsonify(result)


@app.route("/api/admin/moodle/categories/sync", methods=["POST"])
@require_admin()
def api_admin_moodle_categories_sync():
    """Auto-importa todas las categorías de Moodle que aún no tienen espejo local en KDB."""
    ensure_db()
    import re as _re
    try:
        from moodle_service import get_moodle_categories
        moodle_cats = get_moodle_categories()
    except Exception as exc:
        return jsonify(error=str(exc)), 500
    kdb_cats = get_course_categories()
    linked_ids = {c["moodle_category_id"] for c in kdb_cats if c.get("moodle_category_id")}
    existing_slugs = {c["slug"] for c in kdb_cats}
    imported = 0
    for mc in moodle_cats:
        mid = mc["id"]
        if mid in linked_ids:
            continue
        name = mc.get("name", "").strip()
        base_slug = _re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or "categoria"
        slug, counter = base_slug, 0
        while slug in existing_slugs:
            counter += 1
            slug = f"{base_slug}-{counter}"
        try:
            create_course_category(slug, name, len(kdb_cats), moodle_category_id=mid)
            existing_slugs.add(slug)
            imported += 1
        except Exception as exc:
            app.logger.warning("Auto-sync category '%s' failed: %s", name, exc)
    return jsonify(imported=imported)


# ─── Academia: Moodle course list & import ───────────────────────────────────

@app.route("/api/admin/moodle/courses", methods=["GET"])
@require_admin()
def api_admin_moodle_list_courses():
    ensure_db()
    try:
        from moodle_service import get_moodle_courses
        moodle_courses = get_moodle_courses()
    except Exception as exc:
        app.logger.error("moodle list courses error: %s", exc)
        return jsonify(error=str(exc)), 500

    existing_by_mid = {
        c["moodle_course_id"]: c
        for c in fetch_courses(published_only=False)
        if c.get("moodle_course_id")
    }
    for c in moodle_courses:
        kdb = existing_by_mid.get(c["moodle_course_id"])
        c["imported"] = kdb is not None
        c["kdb_id"] = kdb["id"] if kdb else None
        c["kdb_slug"] = kdb["slug"] if kdb else None
    return jsonify(moodle_courses)


@app.route("/api/admin/moodle/courses/import", methods=["POST"])
@require_admin()
def api_admin_moodle_import_course():
    ensure_db()
    data = request.get_json(silent=True) or {}
    moodle_course_id = data.get("moodle_course_id")
    if not moodle_course_id:
        return jsonify(error="moodle_course_id requerido"), 400

    try:
        from moodle_service import get_moodle_courses
        all_courses = get_moodle_courses()
        mc = next((c for c in all_courses if c["moodle_course_id"] == moodle_course_id), None)
        if not mc:
            return jsonify(error="Curso no encontrado en Moodle"), 404
    except Exception as exc:
        return jsonify(error=str(exc)), 500

    import re as _re
    existing = next(
        (c for c in fetch_courses(published_only=False) if c.get("moodle_course_id") == moodle_course_id),
        None,
    )

    if existing:
        save_course({
            **existing,
            "title": mc["title"],
            "description": mc["description"] or existing.get("description", ""),
            "image_url": mc.get("image_url") or existing.get("image_url"),
            "moodle_course_id": moodle_course_id,
        }, course_id=existing["id"])
        return jsonify(message="Curso actualizado desde Moodle", course_id=existing["id"], action="updated"), 200

    base = mc.get("shortname") or mc.get("title", "")
    slug = _re.sub(r'[^a-z0-9]+', '-', base.lower()).strip('-') or "curso"
    test_slug, counter = slug, 0
    while fetch_course_by_slug(test_slug, published_only=False):
        counter += 1
        test_slug = f"{slug}-{counter}"

    course_id = save_course({
        "title": mc["title"],
        "slug": test_slug,
        "description": mc.get("description", ""),
        "moodle_course_id": moodle_course_id,
        "image_url": mc.get("image_url"),
        "price": 0,
        "is_published": 0,
    })
    return jsonify(message="Curso importado desde Moodle", course_id=course_id, action="created"), 201


# ─── Academia: Moodle course auto-sync ───────────────────────────────────────

@app.route("/api/admin/moodle/courses/sync", methods=["POST"])
@require_admin()
def api_admin_moodle_sync_courses():
    """
    Sincroniza KDB con Moodle por ID:
    - Actualiza título/descripción/imagen/categoría de cursos ya vinculados
    - Crea stubs para cursos de Moodle sin entrada en KDB
    - Limpia moodle_course_id de KDB cuando el ID ya no existe en Moodle
    """
    ensure_db()
    try:
        from moodle_service import get_moodle_courses
        moodle_courses = get_moodle_courses()
    except Exception as exc:
        app.logger.error("moodle sync courses error: %s", exc)
        return jsonify(error=str(exc)), 500

    import re as _re

    moodle_by_id = {c["moodle_course_id"]: c for c in moodle_courses}
    kdb_courses = fetch_courses(published_only=False)
    kdb_by_moodle_id = {
        c["moodle_course_id"]: c
        for c in kdb_courses
        if c.get("moodle_course_id")
    }
    existing_slugs = {c["slug"] for c in kdb_courses}

    # Resolve KDB categories by moodle_category_id
    kdb_cats = get_course_categories()
    cat_by_moodle_id = {
        c["moodle_category_id"]: c["slug"]
        for c in kdb_cats
        if c.get("moodle_category_id")
    }

    # 1. Clear stale links: KDB courses whose moodle_course_id no longer exists in Moodle
    cleared = 0
    for kdb_course in kdb_courses:
        mid = kdb_course.get("moodle_course_id")
        if mid and mid not in moodle_by_id:
            save_course({**kdb_course, "moodle_course_id": None}, course_id=kdb_course["id"])
            cleared += 1
            app.logger.info("Sync: cleared stale moodle_course_id=%s from KDB course '%s'", mid, kdb_course["slug"])

    # 2. Upsert: update existing or create stub for each Moodle course
    updated = 0
    imported = 0
    for mc in moodle_courses:
        mid = mc["moodle_course_id"]
        kdb = kdb_by_moodle_id.get(mid)
        category_slug = cat_by_moodle_id.get(mc.get("moodle_category_id")) if mc.get("moodle_category_id") else None

        if kdb:
            patch = {**kdb, "title": mc["title"], "moodle_visible": mc.get("visible", True)}
            if mc.get("description"):
                patch["description"] = mc["description"]
            if mc.get("image_url"):
                patch["image_url"] = mc["image_url"]
            if category_slug:
                patch["category"] = category_slug
            save_course(patch, course_id=kdb["id"])
            updated += 1
        else:
            base = mc.get("shortname") or mc.get("title", "")
            slug = _re.sub(r'[^a-z0-9]+', '-', base.lower()).strip('-') or "curso"
            test_slug, counter = slug, 0
            while test_slug in existing_slugs:
                counter += 1
                test_slug = f"{slug}-{counter}"
            try:
                save_course({
                    "title": mc["title"],
                    "slug": test_slug,
                    "description": mc.get("description", ""),
                    "moodle_course_id": mid,
                    "moodle_visible": mc.get("visible", True),
                    "image_url": mc.get("image_url"),
                    "category": category_slug,
                    "price": 0,
                    "is_published": 0,
                })
                existing_slugs.add(test_slug)
                imported += 1
            except Exception as exc:
                app.logger.warning("Auto-sync course '%s' failed: %s", mc.get("title"), exc)

    return jsonify(imported=imported, updated=updated, cleared=cleared)


# ─── Academia: Moodle course visibility toggle ────────────────────────────────

@app.route("/api/admin/courses/<int:course_id>/moodle_visibility", methods=["POST"])
@require_admin()
def api_admin_toggle_moodle_visibility(course_id):
    ensure_db()
    from moodle_service import set_course_visibility
    course = fetch_course_by_id(course_id)
    if not course:
        return jsonify(error="Curso no encontrado"), 404
    moodle_id = course.get("moodle_course_id")
    if not moodle_id:
        return jsonify(error="Este curso no tiene moodle_course_id configurado"), 400
    data = request.get_json(silent=True) or {}
    visible = bool(data.get("visible", True))
    try:
        set_course_visibility(moodle_id, visible)
        return jsonify(message=f"Curso {'visible' if visible else 'oculto'} en Moodle"), 200
    except Exception as exc:
        app.logger.error("moodle visibility error: %s", exc)
        return jsonify(error=str(exc)), 500


# ─── Academia: Students ───────────────────────────────────────────────────────

@app.route("/api/admin/students/<path:email>/orders", methods=["GET"])
@require_admin()
def api_admin_student_orders(email):
    ensure_db()
    return jsonify(fetch_student_orders(email))


@app.route("/api/admin/students/<path:email>/enroll", methods=["POST"])
@require_admin()
def api_admin_student_enroll(email):
    """Crea una orden pendiente para un alumno en un curso (sin auto-provisionar Moodle)."""
    ensure_db()
    data = request.get_json(silent=True) or {}
    course_id = data.get("course_id")
    if not course_id:
        return jsonify(error="course_id requerido"), 400

    course = fetch_course_by_id(int(course_id))
    if not course:
        return jsonify(error="Curso no encontrado"), 404

    existing = fetch_student_orders(email)
    student_name = data.get("student_name") or (existing[0].get("student_name", "") if existing else "")

    order_id = create_order({
        "course_id": int(course_id),
        "course_title": course.get("title", ""),
        "student_name": student_name,
        "student_email": email,
        "amount": data.get("amount", 0),
        "comprobante_type": data.get("comprobante_type", "boleta"),
        "taxpayer_id": data.get("taxpayer_id"),
        "taxpayer_name": data.get("taxpayer_name"),
        "payment_method": data.get("payment_method", "transferencia"),
        "notes": data.get("notes") or "Orden creada manualmente desde panel admin",
    })
    return jsonify(order_id=order_id), 201


# ─── Academia: Voucher upload presign (público) ───────────────────────────────

@app.route("/api/checkout/voucher-presign", methods=["POST"])
def api_voucher_presign():
    """Genera presigned POST para que el alumno suba su comprobante de pago a S3."""
    if _is_rate_limited("contact"):
        return jsonify(error="Demasiadas solicitudes"), 429
    data = request.get_json(silent=True) or {}
    filename = (data.get("filename") or "voucher.jpg").strip()
    content_type = data.get("content_type") or "image/jpeg"
    if content_type not in ("image/jpeg", "image/png", "image/webp", "image/heic", "application/pdf"):
        return jsonify(error="Tipo de archivo no permitido"), 400
    try:
        result = create_presigned_post(
            filename,
            content_type=content_type,
            max_bytes=5 * 1024 * 1024,  # 5 MB
            prefix_override="vouchers/",
        )
        return jsonify(result)
    except Exception as exc:
        app.logger.exception("Error generating voucher presign")
        return jsonify(error=str(exc)), 500


@app.route("/api/admin/orders/<int:order_id>/voucher-presign", methods=["POST"])
@require_admin()
def api_admin_voucher_presign(order_id):
    """Genera presigned POST para que el admin suba un comprobante de pago a S3."""
    ensure_db()
    order = fetch_order_by_id(order_id)
    if not order:
        return jsonify(error="Orden no encontrada"), 404
    data = request.get_json(silent=True) or {}
    filename = (data.get("filename") or "voucher.jpg").strip()
    content_type = data.get("content_type") or "image/jpeg"
    if content_type not in ("image/jpeg", "image/png", "image/webp", "image/heic", "application/pdf"):
        return jsonify(error="Tipo de archivo no permitido"), 400
    try:
        result = create_presigned_post(
            filename,
            content_type=content_type,
            max_bytes=10 * 1024 * 1024,
            prefix_override="vouchers/",
        )
        return jsonify(result)
    except Exception as exc:
        app.logger.exception("Error generating admin voucher presign")
        return jsonify(error=str(exc)), 500


_ALLOWED_VOUCHER_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "application/pdf"}


@app.route("/api/checkout/voucher-upload", methods=["POST"])
def api_checkout_voucher_upload():
    """Alumno sube constancia de pago directamente al servidor (sin presign/CORS)."""
    if _is_rate_limited("contact"):
        return jsonify(error="Demasiadas solicitudes"), 429
    f = request.files.get("file")
    if not f:
        return jsonify(error="No se recibió archivo"), 400
    ct = f.content_type or ""
    if ct not in _ALLOWED_VOUCHER_TYPES:
        return jsonify(error="Tipo de archivo no permitido"), 400
    f.stream.seek(0, 2)
    size = f.stream.tell()
    f.stream.seek(0)
    if size > 5 * 1024 * 1024:
        return jsonify(error="Archivo demasiado grande (máx 5 MB)"), 400
    try:
        result = upload_file_object(f.stream, f.filename or "voucher", content_type=ct, prefix_override="vouchers/")
        return jsonify(public_url=result["url"])
    except Exception as exc:
        app.logger.exception("Error uploading checkout voucher")
        return jsonify(error=str(exc)), 500


@app.route("/api/admin/orders/<int:order_id>/voucher-upload", methods=["POST"])
@require_admin()
def api_admin_voucher_upload(order_id):
    """Admin sube constancia de pago directamente al servidor (sin presign/CORS)."""
    ensure_db()
    order = fetch_order_by_id(order_id)
    if not order:
        return jsonify(error="Orden no encontrada"), 404
    f = request.files.get("file")
    if not f:
        return jsonify(error="No se recibió archivo"), 400
    ct = f.content_type or ""
    if ct not in _ALLOWED_VOUCHER_TYPES:
        return jsonify(error="Tipo de archivo no permitido"), 400
    f.stream.seek(0, 2)
    size = f.stream.tell()
    f.stream.seek(0)
    if size > 10 * 1024 * 1024:
        return jsonify(error="Archivo demasiado grande (máx 10 MB)"), 400
    try:
        result = upload_file_object(f.stream, f.filename or "voucher", content_type=ct, prefix_override="vouchers/")
        admin_update_order(order_id, {"voucher_url": result["url"]})
        return jsonify(voucher_url=result["url"])
    except Exception as exc:
        app.logger.exception("Error uploading admin voucher")
        return jsonify(error=str(exc)), 500


@app.route("/api/admin/orders/<int:order_id>/comprobante-upload", methods=["POST"])
@require_admin()
def api_admin_comprobante_upload(order_id):
    """Admin sube la factura o boleta emitida (PDF/imagen) directamente al servidor."""
    ensure_db()
    order = fetch_order_by_id(order_id)
    if not order:
        return jsonify(error="Orden no encontrada"), 404
    f = request.files.get("file")
    if not f:
        return jsonify(error="No se recibió archivo"), 400
    ct = f.content_type or ""
    if ct not in _ALLOWED_VOUCHER_TYPES:
        return jsonify(error="Tipo de archivo no permitido"), 400
    f.stream.seek(0, 2)
    size = f.stream.tell()
    f.stream.seek(0)
    if size > 10 * 1024 * 1024:
        return jsonify(error="Archivo demasiado grande (máx 10 MB)"), 400
    try:
        result = upload_file_object(f.stream, f.filename or "comprobante", content_type=ct, prefix_override="comprobantes/")
        admin_update_order(order_id, {"comprobante_url": result["url"]})
        return jsonify(comprobante_url=result["url"])
    except Exception as exc:
        app.logger.exception("Error uploading comprobante")
        return jsonify(error=str(exc)), 500


# ─── Academia: Checkout (simulación) ─────────────────────────────────────────

def _send_moodle_credentials(student_email, student_name, course_title,
                              moodle_username, moodle_password, moodle_url, order_ref):
    """Envía las credenciales de Moodle al alumno cuando se le crea cuenta nueva."""
    cfg = _mail_config()
    if not cfg["enabled"]:
        return
    msg = EmailMessage()
    msg["Subject"] = f"Tus credenciales de acceso — {course_title}"
    msg["From"] = cfg["academia_from"]
    msg["To"] = student_email
    msg.set_content("\n".join([
        f"Hola {student_name},",
        "",
        "¡Tu inscripción ha sido confirmada! Ya puedes acceder a tu curso.",
        "",
        f"  Curso: {course_title}",
        "",
        "DATOS DE ACCESO A LA PLATAFORMA:",
        f"  URL:         {moodle_url}",
        f"  Usuario:     {moodle_username}",
        f"  Contraseña:  {moodle_password}",
        "",
        "Te recomendamos cambiar tu contraseña en el primer ingreso.",
        "Puedes recuperar tu acceso en cualquier momento usando",
        "la opción \"¿Olvidó su contraseña?\" con tu dirección de correo.",
        "",
        "Cualquier consulta: akatdemy@katarzyna.pe",
        "",
        "Gracias,",
        "Equipo de Akatdemy",
        "https://katarzyna.pe",
    ]))
    try:
        if cfg["use_ssl"]:
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=ssl.create_default_context(), timeout=15) as server:
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as server:
                if cfg["use_tls"]:
                    server.starttls(context=ssl.create_default_context())
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
    except Exception as exc:
        app.logger.error("moodle credentials email error: %s", exc)


def _matricular(order_id):
    """Da acceso al curso en segundo plano. Un pedido sin pagar o ya matriculado no hace nada."""
    ecosistema.en_segundo_plano(_provision_moodle_and_notify, order_id)


def _provision_moodle_and_notify(order_id):
    """
    Crea cuenta Moodle + matricula + envía credenciales.
    Se llama en background thread cuando el admin confirma el pago.
    """
    if not ecosistema.tomar_matricula(order_id):
        return
    matriculado = False
    try:
        from moodle_service import enroll_user_in_course, provision_student
        order = fetch_order_by_id(order_id)
        if not order:
            return
        moodle_course_id = order.get("moodle_course_id")
        if not moodle_course_id:
            ecosistema.cerrar_matricula(order_id, "El curso no está vinculado al Moodle.")
            return

        persona = cuentas_db.persona_por_id(order["persona_id"])
        email = persona["email"]
        if persona["moodle_user_id"]:
            enroll_user_in_course(persona["moodle_user_id"], moodle_course_id)
            result = {"moodle_user_id": persona["moodle_user_id"], "username": email, "password": None, "was_created": False}
        else:
            result = provision_student(email, persona["nombres"], persona["apellidos"], moodle_course_id)
            cuentas_db.marcar(persona["id"], moodle_user_id=result["moodle_user_id"])

        updates = {
            "moodle_enrolled": 1,
            "moodle_enrolled_at": __import__("datetime").datetime.utcnow().isoformat(),
            "moodle_user_email": email,
            "moodle_user_id": result["moodle_user_id"],
        }
        admin_update_order(order_id, updates)
        ecosistema.cerrar_matricula(order_id)
        matriculado = True
        ecosistema.refrescar([result["moodle_user_id"]], 0)
        app.logger.info("provision_moodle: orden %s matriculada user_id=%s", order_id, result["moodle_user_id"])

        if cuentas.ingreso_unico():
            # Se entra desde Mi cuenta: no hace falta una clave aparte para el Moodle
            correo.enviar(correo.correo_matricula(
                persona, order.get("course_title", ""),
                None if persona["password_hash"] or cuentas_db.clave_en_el_moodle(persona) else cuentas_db.crear_token(persona["id"], "invitacion"),
            ))
            return

        moodle_url = f"https://cursos.katarzyna.pe/course/view.php?id={moodle_course_id}"
        if result["was_created"] and result["password"]:
            _send_moodle_credentials(
                student_email=email,
                student_name=order.get("student_name", ""),
                course_title=order.get("course_title", ""),
                moodle_username=result["username"],
                moodle_password=result["password"],
                moodle_url=moodle_url,
                order_ref=f"ORD-{order_id:04d}",
            )
        else:
            _send_moodle_enrollment_notification(
                student_email=email,
                student_name=order.get("student_name", ""),
                course_title=order.get("course_title", ""),
                moodle_url=moodle_url,
                order_ref=f"ORD-{order_id:04d}",
                moodle_username=result.get("username", ""),
            )
    except Exception as exc:
        app.logger.error("provision_moodle error order %s: %s", order_id, exc)
        if not matriculado:
            ecosistema.cerrar_matricula(order_id, str(exc))


def _send_moodle_enrollment_notification(student_email, student_name, course_title,
                                         moodle_url, order_ref, moodle_username=""):
    """Notifica al alumno que ha sido matriculado en un nuevo curso (cuenta ya existía)."""
    cfg = _mail_config()
    if not cfg["enabled"]:
        return
    msg = EmailMessage()
    msg["Subject"] = f"Ya tienes acceso a tu nuevo curso — {course_title}"
    msg["From"] = cfg["academia_from"]
    msg["To"] = student_email
    username_line = (
        [f"  Usuario:  {moodle_username}", ""]
        if moodle_username else []
    )
    msg.set_content("\n".join([
        f"Hola {student_name},",
        "",
        "¡Tu pago ha sido confirmado y ya hemos matriculado tu cuenta",
        f"en el curso \"{course_title}\"!",
        "",
        f"  Curso:    {course_title}",
        *username_line,
        "Accede directamente aquí:",
        f"  {moodle_url}",
        "",
        "Ingresa con tus credenciales habituales. Si no recuerdas tu",
        "contraseña, recupérala en:",
        "  https://cursos.katarzyna.pe/login/forgot_password.php",
        "",
        "Cualquier consulta: akatdemy@katarzyna.pe",
        "",
        "Gracias,",
        "Equipo de Akatdemy",
        "https://katarzyna.pe",
    ]))
    try:
        if cfg["use_ssl"]:
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=ssl.create_default_context(), timeout=15) as server:
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as server:
                if cfg["use_tls"]:
                    server.starttls(context=ssl.create_default_context())
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
    except Exception as exc:
        app.logger.error("enrollment notification email error: %s", exc)


def _send_checkout_emails(order_id, student_name, student_email, course_title, amount,
                          comprobante_type="boleta", taxpayer_id="", taxpayer_name="",
                          moodle_course_id=None):
    cfg = _mail_config()
    if not cfg["enabled"]:
        return

    order_ref = f"ORD-{order_id:04d}"
    comp_label = "Factura" if comprobante_type == "factura" else "Boleta de Venta"
    taxpayer_label = "Razón social" if comprobante_type == "factura" else "Nombre y apellido"
    moodle_url = (
        f"https://cursos.katarzyna.pe/course/view.php?id={moodle_course_id}"
        if moodle_course_id else "https://cursos.katarzyna.pe"
    )

    # Email to admin
    admin_msg = EmailMessage()
    admin_msg["Subject"] = f"[Academia] Nueva inscripción #{order_ref} — {course_title}"
    admin_msg["From"] = cfg["academia_from"]
    admin_msg["To"] = cfg["academia_to"]
    admin_msg.set_content("\n".join([
        f"Nueva inscripción registrada — {order_ref}",
        "=" * 50,
        f"Curso:          {course_title}",
        f"Alumno:         {student_name}",
        f"Email:          {student_email}",
        f"Monto:          S/ {amount:.2f}",
        f"Comprobante:    {comp_label}",
        f"DNI/RUC:        {taxpayer_id or '—'}",
        f"{taxpayer_label}:   {taxpayer_name or '—'}",
        "",
        "ACCIONES REQUERIDAS:",
        "1. Confirmar el pago en el panel admin: https://katarzyna.pe/admin/?section=academia",
        "2. Crear cuenta Moodle y matricular al alumno.",
        f"   Panel Moodle: {moodle_url}",
        "3. Emitir el comprobante de pago y registrar el número en el panel.",
        "4. Enviar las credenciales de acceso al alumno.",
    ]))

    # Confirmation email to student
    student_msg = EmailMessage()
    student_msg["Subject"] = f"Inscripción recibida — {course_title} [{order_ref}]"
    student_msg["From"] = cfg["academia_from"]
    student_msg["To"] = student_email
    student_msg.set_content("\n".join([
        f"Hola {student_name},",
        "",
        f"Hemos recibido tu solicitud de inscripción al curso:",
        f"  \"{course_title}\"",
        f"  Monto: S/ {amount:.2f}",
        f"  N° de orden: {order_ref}",
        f"  Comprobante solicitado: {comp_label}",
        f"  DNI/RUC:               {taxpayer_id or '—'}",
        f"  {taxpayer_label}:          {taxpayer_name or '—'}",
        "",
        "¿Qué sigue?",
        "  1. Nuestro equipo verificará tu pago en las próximas horas hábiles.",
        "  2. Se emitirá tu comprobante de pago y te lo enviaremos.",
        "  3. Te avisaremos por correo cuando tu curso esté listo. Lo verás en:",
        "     https://katarzyna.pe/cuenta.html",
        "",
        "Si tienes alguna consulta, escríbenos a akatdemy@katarzyna.pe",
        "",
        "Gracias,",
        "Equipo de Akatdemy",
        "https://katarzyna.pe",
    ]))

    try:
        if cfg["use_ssl"]:
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=ssl.create_default_context(), timeout=15) as server:
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(admin_msg)
                server.send_message(student_msg)
        else:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as server:
                if cfg["use_tls"]:
                    server.starttls(context=ssl.create_default_context())
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(admin_msg)
                server.send_message(student_msg)
    except Exception as exc:
        app.logger.error("checkout email error: %s", exc)


@app.route("/api/checkout", methods=["POST"])
def api_checkout():
    ensure_db()
    if _is_rate_limited("contact"):
        return jsonify(error="Demasiadas solicitudes"), 429
    data = request.get_json(silent=True) or {}

    persona = cuentas.persona_actual()
    if persona:
        # Con sesión, el alumno es el dueño de la cuenta: no se toma lo que venga escrito
        student_name = f"{persona['nombres']} {persona['apellidos']}".strip()
        student_email = persona["email"]
    else:
        nombres, apellidos = cuentas_db.texto(data.get("nombres"), 80), cuentas_db.texto(data.get("apellidos"), 80)
        student_name = f"{nombres} {apellidos}".strip() or cuentas_db.texto(data.get("student_name"))
        student_email = (data.get("student_email") or "").strip().lower()
    course_slug = (data.get("course_slug") or "").strip()
    comprobante_type = (data.get("comprobante_type") or "boleta").strip().lower()
    taxpayer_id = (data.get("taxpayer_id") or "").strip()
    taxpayer_name = (data.get("taxpayer_name") or "").strip()
    payment_method = (data.get("payment_method") or "transferencia").strip().lower()
    payment_method_detail = (data.get("payment_method_detail") or "").strip()
    operation_number = (data.get("operation_number") or "").strip()
    voucher_url = (data.get("voucher_url") or "").strip()

    if not student_name or not student_email or not course_slug:
        return jsonify(error="Datos incompletos"), 400
    if not EMAIL_REGEX.match(student_email):
        return jsonify(error="Email inválido"), 400
    if comprobante_type not in ("boleta", "factura"):
        comprobante_type = "boleta"
    if comprobante_type == "factura" and not cuentas_db.ruc_valido(taxpayer_id):
        return jsonify(error="El RUC no es válido. Revisa los 11 dígitos."), 400
    if comprobante_type == "boleta" and not re.fullmatch(r"\d{8}", taxpayer_id):
        return jsonify(error="El DNI tiene 8 dígitos."), 400
    if voucher_url and not voucher_url.startswith("https://"):
        return jsonify(error="La constancia no es válida"), 400
    if payment_method not in ("yape", "plin", "transferencia", "tarjeta"):
        payment_method = "transferencia"

    course = fetch_course_by_slug(course_slug, published_only=True)
    if not course:
        return jsonify(error="Curso no encontrado"), 404

    order_id = create_order({
        "persona_id": persona["id"] if persona else None,
        "nombres": None if persona else nombres,
        "apellidos": None if persona else apellidos,
        "course_id": course["id"],
        "course_title": course["title"],
        "student_name": student_name,
        "student_email": student_email,
        "amount": course["price"],
        "payment_method": payment_method,
        "payment_method_detail": payment_method_detail or None,
        "operation_number": operation_number or None,
        "voucher_url": voucher_url or None,
        "comprobante_type": comprobante_type,
        "taxpayer_id": taxpayer_id,
        "taxpayer_name": taxpayer_name,
    })

    threading.Thread(
        target=_send_checkout_emails,
        args=(order_id, student_name, student_email, course["title"], course["price"]),
        kwargs={
            "comprobante_type": comprobante_type,
            "taxpayer_id": taxpayer_id,
            "taxpayer_name": taxpayer_name,
            "moodle_course_id": course.get("moodle_course_id"),
        },
        daemon=True,
    ).start()

    cobranza_db.pago_de_la_web(order_id, course["price"], payment_method, operation_number, voucher_url or None)
    if not persona:
        cuentas.invitar_si_falta(fetch_order_by_id(order_id)["persona_id"])

    order_ref = f"ORD-{order_id:04d}"
    return jsonify(
        order_id=order_id,
        order_ref=order_ref,
        message="Orden registrada",
        course_title=course["title"],
        amount=course["price"],
        moodle_course_id=course.get("moodle_course_id"),
    ), 201


# ─── Academia: Orders (admin) ─────────────────────────────────────────────────

@app.route("/api/admin/orders", methods=["GET"])
@require_admin()
def api_admin_orders():
    ensure_db()
    status = request.args.get("status") or None
    orders = fetch_orders(status=status)
    return jsonify(orders)


@app.route("/api/admin/orders", methods=["POST"])
@require_admin()
def api_admin_create_order():
    """Crea una orden manualmente desde el panel admin (sin pago previo ni Moodle)."""
    ensure_db()
    data = request.get_json(silent=True) or {}
    course_id = data.get("course_id")
    student_email = (data.get("student_email") or "").strip()
    student_name = (data.get("student_name") or "").strip()
    if not course_id or not student_email or not student_name:
        return jsonify(error="course_id, student_email y student_name son requeridos"), 400
    try:
        student_email = cuentas_db.validar_email(student_email)
    except cuentas_db.DatoInvalido as exc:
        return jsonify(error=str(exc)), 400

    course = fetch_course_by_id(int(course_id))
    if not course:
        return jsonify(error="Curso no encontrado"), 404

    order_id = create_order({
        "course_id": int(course_id),
        "course_title": course.get("title", ""),
        "student_name": student_name,
        "student_email": student_email,
        "amount": data.get("amount", 0),
        "comprobante_type": data.get("comprobante_type", "boleta"),
        "taxpayer_id": data.get("taxpayer_id") or None,
        "taxpayer_name": data.get("taxpayer_name") or None,
        "payment_method": data.get("payment_method", "transferencia"),
        "notes": data.get("notes") or "Orden creada manualmente desde panel admin",
    })
    order = fetch_order_by_id(order_id)
    return jsonify(order), 201


@app.route("/api/admin/orders/<int:order_id>", methods=["PUT"])
@require_admin()
def api_admin_update_order(order_id):
    ensure_db()
    data = request.get_json(silent=True) or {}
    from datetime import datetime as _dt

    # El estado sale de los pagos: confirmar aquí registra el pago; lo demás se hace en Cobranzas
    if data.pop("status", None) == "paid":
        cobranza_db.marcar_pagado(order_id, g.admin["username"])
        _matricular(order_id)

    if data.get("comprobante_number") and not data.get("comprobante_issued_at"):
        data["comprobante_issued_at"] = _dt.utcnow().isoformat()
    if data.get("moodle_enrolled") and not data.get("moodle_enrolled_at"):
        data["moodle_enrolled_at"] = _dt.utcnow().isoformat()

    admin_update_order(order_id, data)
    return jsonify(message="Orden actualizada"), 200


@app.route("/api/admin/orders/<int:order_id>/provision", methods=["POST"])
@require_admin()
def api_admin_provision_order(order_id):
    """Crea cuenta Moodle, matricula y envía credenciales manualmente."""
    ensure_db()
    order = fetch_order_by_id(order_id)
    if not order:
        return jsonify(error="Orden no encontrada"), 404
    if order.get("status") != "paid":
        return jsonify(error="La orden debe estar en estado 'paid' antes de enviar credenciales"), 400
    _matricular(order_id)
    return jsonify(message="Procesando matrícula y envío de credenciales..."), 200


@app.route("/api/admin/orders/<int:order_id>/unenroll", methods=["POST"])
@require_admin()
def api_admin_unenroll_order(order_id):
    """Desmatricula al alumno del curso en Moodle y marca la orden como no inscrita."""
    ensure_db()
    order = fetch_order_by_id(order_id)
    if not order:
        return jsonify(error="Orden no encontrada"), 404
    if not order.get("moodle_enrolled"):
        return jsonify(error="El alumno no está inscrito en Moodle"), 400

    moodle_course_id = order.get("moodle_course_id")
    if not moodle_course_id:
        return jsonify(error="La orden no tiene moodle_course_id"), 400

    # Get moodle_user_id: stored in order or look up by email
    moodle_user_id = order.get("moodle_user_id")
    if not moodle_user_id:
        moodle_email = order.get("moodle_user_email") or order.get("student_email")
        if not moodle_email:
            return jsonify(error="No hay email Moodle asociado a esta orden"), 400
        try:
            from moodle_service import find_moodle_user
            usuario = find_moodle_user(moodle_email)
            if not usuario:
                return jsonify(error=f"No se encontró usuario Moodle con email {moodle_email}"), 404
            moodle_user_id = usuario["id"]
        except Exception as exc:
            app.logger.error("unenroll: lookup error order %s: %s", order_id, exc)
            return jsonify(error=f"Error al buscar usuario en Moodle: {exc}"), 500

    try:
        from moodle_service import unenroll_user_from_course
        unenroll_user_from_course(moodle_user_id, moodle_course_id)
    except Exception as exc:
        app.logger.error("unenroll: error order %s: %s", order_id, exc)
        return jsonify(error=f"Error al desmatricular en Moodle: {exc}"), 500

    ecosistema.retirar(order_id)
    ecosistema.en_segundo_plano(ecosistema.refrescar, [moodle_user_id], 0)
    return jsonify(message="Alumno desmatriculado correctamente"), 200


@app.route("/api/admin/orders/<int:order_id>/request_voucher", methods=["POST"])
@require_admin()
def api_admin_request_voucher(order_id):
    """Envía un correo al alumno solicitando que envíe su comprobante/voucher de pago."""
    ensure_db()
    order = fetch_order_by_id(order_id)
    if not order:
        return jsonify(error="Orden no encontrada"), 404
    # Allow re-sending even if voucher exists (admin may need a better copy)

    cfg = _mail_config()
    if not cfg["enabled"]:
        return jsonify(error="El envío de correos no está habilitado en este servidor"), 400

    student_email = order.get("student_email", "")
    student_name = order.get("student_name", "")
    course_title = order.get("course_title", "") or order.get("course_slug", "")
    order_ref = f"ORD-{order_id:04d}"

    msg = EmailMessage()
    msg["Subject"] = f"Necesitamos tu comprobante de pago — {order_ref}"
    msg["From"] = cfg["academia_from"]
    msg["To"] = student_email
    msg.set_content("\n".join([
        f"Hola {student_name},",
        "",
        f"Gracias por inscribirte al curso \"{course_title}\" (Orden: {order_ref}).",
        "",
        "Para confirmar tu inscripción, necesitamos que nos envíes el comprobante",
        "de tu transferencia interbancaria.",
        "",
        "Por favor responde este correo adjuntando:",
        "  • Captura o foto del comprobante de pago",
        "",
        "Una vez verificado, recibirás tus credenciales de acceso al curso.",
        "",
        "Si tienes alguna consulta, escríbenos a akatdemy@katarzyna.pe",
        "",
        "Gracias,",
        "Equipo de Akatdemy",
        "https://katarzyna.pe",
    ]))
    try:
        if cfg["use_ssl"]:
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=ssl.create_default_context(), timeout=15) as server:
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as server:
                if cfg["use_tls"]:
                    server.starttls(context=ssl.create_default_context())
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
        app.logger.info("request_voucher: correo enviado a %s para orden %s", student_email, order_id)
        return jsonify(message=f"Correo enviado a {student_email}"), 200
    except Exception as exc:
        app.logger.error("request_voucher: error sending email order %s: %s", order_id, exc)
        return jsonify(error=f"Error al enviar correo: {exc}"), 500


@app.route("/api/admin/orders/<int:order_id>", methods=["DELETE"])
@require_admin()
def api_admin_delete_order(order_id):
    ensure_db()
    order = fetch_order_by_id(order_id)
    if not order:
        return jsonify(error="Orden no encontrada"), 404
    try:
        cobranza_db.quitar_cobranza_de(order_id)
    except cuentas_db.DatoInvalido as exc:
        return jsonify(error=str(exc)), 409

    moodle_warning = None
    # Si otro pedido suyo da acceso al mismo curso, la matrícula se queda
    if order.get("moodle_enrolled") and not ecosistema.otro_pedido_del_curso(order_id):
        moodle_course_id = order.get("moodle_course_id")
        moodle_user_id = order.get("moodle_user_id")
        if not moodle_user_id:
            moodle_email = order.get("moodle_user_email") or order.get("student_email")
            try:
                from moodle_service import find_moodle_user
                moodle_user_id = (find_moodle_user(moodle_email) or {}).get("id")
            except Exception as exc:
                app.logger.error("delete_order: moodle lookup error %s: %s", order_id, exc)

        if moodle_user_id and moodle_course_id:
            try:
                from moodle_service import unenroll_user_from_course
                unenroll_user_from_course(moodle_user_id, moodle_course_id)
                app.logger.info("delete_order: unenrolled user %s from course %s", moodle_user_id, moodle_course_id)
            except Exception as exc:
                app.logger.error("delete_order: unenroll error %s: %s", order_id, exc)
                moodle_warning = f"Orden eliminada pero no se pudo desmatricular de Moodle: {exc}"
        else:
            moodle_warning = "Orden eliminada. No se pudo desmatricular de Moodle (faltan datos)."

    delete_order(order_id)
    if moodle_warning:
        return jsonify(message="Orden eliminada", warning=moodle_warning), 200
    return jsonify(message="Orden eliminada"), 200


_ALLOWED_XML_TYPES = {"application/xml", "text/xml"}


@app.route("/api/admin/orders/<int:order_id>/xml-upload", methods=["POST"])
@require_admin()
def api_admin_xml_upload(order_id):
    """Admin sube el XML SUNAT del comprobante electrónico."""
    ensure_db()
    order = fetch_order_by_id(order_id)
    if not order:
        return jsonify(error="Orden no encontrada"), 404
    f = request.files.get("file")
    if not f:
        return jsonify(error="No se recibió archivo"), 400
    ct = f.content_type or ""
    filename = (f.filename or "comprobante.xml").lower()
    if ct not in _ALLOWED_XML_TYPES and not filename.endswith(".xml"):
        return jsonify(error="Solo se permiten archivos XML"), 400
    f.stream.seek(0, 2)
    size = f.stream.tell()
    f.stream.seek(0)
    if size > 5 * 1024 * 1024:
        return jsonify(error="Archivo demasiado grande (máx 5 MB)"), 400
    try:
        result = upload_file_object(
            f.stream, f.filename or "comprobante.xml",
            content_type="application/xml",
            prefix_override="comprobantes-xml/",
        )
        admin_update_order(order_id, {"xml_url": result["url"]})
        return jsonify(xml_url=result["url"])
    except Exception as exc:
        app.logger.exception("Error uploading XML comprobante order %s", order_id)
        return jsonify(error=str(exc)), 500


def _parse_sunat_xml(xml_bytes):
    """Extrae campos clave de un XML de comprobante electrónico SUNAT (UBL 2.1)."""
    import xml.etree.ElementTree as ET

    ns = {
        "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
        "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    }

    def ft(root, path):
        el = root.find(path, ns)
        return el.text.strip() if el is not None and el.text else ""

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return {}

    tipo_code = ft(root, ".//cbc:InvoiceTypeCode")
    tipo = "boleta" if tipo_code == "03" else "factura"

    emisor_nombre = ft(root, ".//cac:AccountingSupplierParty/cac:Party/cac:PartyName/cbc:Name")
    if not emisor_nombre:
        emisor_nombre = ft(root, ".//cac:AccountingSupplierParty/cac:Party/cac:PartyLegalEntity/cbc:RegistrationName")
    emisor_ruc = ft(root, ".//cac:AccountingSupplierParty/cac:Party/cac:PartyTaxScheme/cbc:CompanyID")
    emisor_dir = ft(root, ".//cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:StreetName")

    cliente_nombre = ft(root, ".//cac:AccountingCustomerParty/cac:Party/cac:PartyName/cbc:Name")
    if not cliente_nombre:
        cliente_nombre = ft(root, ".//cac:AccountingCustomerParty/cac:Party/cac:PartyLegalEntity/cbc:RegistrationName")
    cliente_id = ft(root, ".//cac:AccountingCustomerParty/cac:Party/cac:PartyTaxScheme/cbc:CompanyID")
    if not cliente_id:
        cliente_id = ft(root, ".//cac:AccountingCustomerParty/cac:Party/cac:PartyIdentification/cbc:ID")

    total = ft(root, ".//cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount")
    if not total:
        total = ft(root, ".//cac:LegalMonetaryTotal/cbc:PayableAmount")
    igv = ft(root, ".//cac:TaxTotal/cbc:TaxAmount")

    return {
        "tipo": tipo,
        "numero": ft(root, "cbc:ID"),
        "fecha": ft(root, "cbc:IssueDate"),
        "emisor_nombre": emisor_nombre,
        "emisor_ruc": emisor_ruc,
        "emisor_direccion": emisor_dir,
        "cliente_nombre": cliente_nombre,
        "cliente_id": cliente_id,
        "total": total,
        "igv": igv,
    }


def _generate_sunat_pdf(fields, order_ref="", course_title=""):
    """Genera una representación impresa simple (PDF) desde los campos del XML SUNAT."""
    from fpdf import FPDF

    tipo_label = "BOLETA DE VENTA ELECTRÓNICA" if fields.get("tipo") == "boleta" else "FACTURA ELECTRÓNICA"

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_margins(20, 15, 20)

    # Cabecera
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 9, "REPRESENTACIÓN IMPRESA DE COMPROBANTE ELECTRÓNICO", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, tipo_label, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    # Emisor
    if fields.get("emisor_nombre"):
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, fields["emisor_nombre"], new_x="LMARGIN", new_y="NEXT")
    if fields.get("emisor_ruc"):
        pdf.set_font("Helvetica", size=10)
        pdf.cell(0, 6, f"RUC: {fields['emisor_ruc']}", new_x="LMARGIN", new_y="NEXT")
    if fields.get("emisor_direccion"):
        pdf.set_font("Helvetica", size=9)
        pdf.cell(0, 5, fields["emisor_direccion"], new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    # Número y fecha
    pdf.set_fill_color(235, 240, 250)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 10, f"N°: {fields.get('numero', '—')}", align="C", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=10)
    pdf.cell(0, 7, f"Fecha de emisión: {fields.get('fecha', '—')}", align="C", new_x="LMARGIN", new_y="NEXT")
    if order_ref:
        pdf.cell(0, 6, f"Referencia KDB: {order_ref}", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    # Receptor
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 7, "DATOS DEL ADQUIRENTE / USUARIO:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=10)
    if fields.get("cliente_nombre"):
        pdf.cell(50, 6, "Nombre / Razón Social:")
        pdf.cell(0, 6, fields["cliente_nombre"], new_x="LMARGIN", new_y="NEXT")
    if fields.get("cliente_id"):
        pdf.cell(50, 6, "DNI / RUC:")
        pdf.cell(0, 6, fields["cliente_id"], new_x="LMARGIN", new_y="NEXT")
    if course_title:
        pdf.cell(50, 6, "Curso:")
        pdf.cell(0, 6, course_title, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    # Totales
    pdf.set_fill_color(235, 240, 250)
    pdf.set_font("Helvetica", "B", 11)
    if fields.get("igv"):
        pdf.cell(0, 7, f"IGV (18%): S/ {fields['igv']}", align="R", new_x="LMARGIN", new_y="NEXT")
    total_str = fields.get("total", "0.00")
    pdf.cell(0, 10, f"IMPORTE TOTAL: S/ {total_str}", align="R", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)

    # Pie
    pdf.set_font("Helvetica", "I", 8)
    pdf.cell(0, 5, "Representación impresa de un comprobante de pago electrónico.", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, "Verifique su autenticidad en: https://ww1.sunat.gob.pe/ol-ti-itcpe/ComprobantePago/validaCpe", align="C", new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())


@app.route("/api/admin/orders/<int:order_id>/send-xml-pdf", methods=["POST"])
@require_admin()
def api_admin_send_xml_pdf(order_id):
    """Descarga el XML SUNAT desde S3, genera un PDF simple y envía ambos al alumno."""
    ensure_db()
    order = fetch_order_by_id(order_id)
    if not order:
        return jsonify(error="Orden no encontrada"), 404
    xml_url = order.get("xml_url")
    if not xml_url:
        return jsonify(error="Esta orden no tiene un XML de comprobante cargado"), 400

    cfg = _mail_config()
    if not cfg["enabled"]:
        return jsonify(error="El envío de correos no está habilitado en este servidor"), 400

    # Fetch XML content
    import requests as _req
    try:
        r = _req.get(xml_url, timeout=15)
        r.raise_for_status()
        xml_bytes = r.content
    except Exception as exc:
        return jsonify(error=f"No se pudo descargar el XML: {exc}"), 500

    fields = _parse_sunat_xml(xml_bytes)
    order_ref = f"ORD-{order_id:04d}"
    course_title = order.get("course_title") or order.get("course_slug") or ""

    try:
        pdf_bytes = _generate_sunat_pdf(fields, order_ref=order_ref, course_title=course_title)
    except Exception as exc:
        app.logger.error("send-xml-pdf: PDF generation failed order %s: %s", order_id, exc)
        return jsonify(error=f"Error al generar el PDF: {exc}"), 500

    numero = fields.get("numero") or order_ref
    xml_filename = f"comprobante-{numero.replace('/', '-')}.xml"
    pdf_filename = f"comprobante-{numero.replace('/', '-')}.pdf"

    student_email = order.get("student_email", "")
    student_name = order.get("student_name", "")

    msg = EmailMessage()
    msg["Subject"] = f"Tu comprobante de pago — {order_ref}"
    msg["From"] = cfg["academia_from"]
    msg["To"] = student_email
    msg.set_content("\n".join([
        f"Hola {student_name},",
        "",
        f"Adjuntamos tu comprobante de pago para la orden {order_ref}.",
        f"Curso: {course_title}",
        "",
        "Se incluyen dos archivos:",
        f"  • {xml_filename}  — comprobante electrónico (XML SUNAT)",
        f"  • {pdf_filename}  — representación impresa (PDF)",
        "",
        "Para verificar la autenticidad de tu comprobante visita:",
        "https://ww1.sunat.gob.pe/ol-ti-itcpe/ComprobantePago/validaCpe",
        "",
        "Consultas: akatdemy@katarzyna.pe",
        "",
        "Equipo Katarzyna Academia",
        "https://katarzyna.pe",
    ]))
    msg.add_attachment(xml_bytes, maintype="application", subtype="xml", filename=xml_filename)
    msg.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename=pdf_filename)

    try:
        if cfg["use_ssl"]:
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=ssl.create_default_context(), timeout=15) as server:
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as server:
                if cfg["use_tls"]:
                    server.starttls(context=ssl.create_default_context())
                if cfg["user"] and cfg["password"]:
                    server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
        app.logger.info("send-xml-pdf: enviado a %s orden %s", student_email, order_id)
        return jsonify(message=f"Comprobante enviado a {student_email}"), 200
    except Exception as exc:
        app.logger.error("send-xml-pdf: email error order %s: %s", order_id, exc)
        return jsonify(error=f"Error al enviar correo: {exc}"), 500


cuentas.registrar(app, require_admin)
cobranza_rutas.registrar(app, require_admin, lambda order_id: _matricular(order_id))


@app.before_request
def before():
    ensure_db()
    if not REQUEST_LOG:
        return
    # Log basic request info so frontend requests are visible in the server terminal
    try:
        payload = request.get_json(silent=True)
    except Exception:
        payload = None
    if request.path.startswith(("/api/cuenta", "/api/moodle", "/auth/")):
        payload = "<oculto>"
    args = dict(request.args)
    print(f"[request] {request.method} {request.path} from {request.remote_addr} args={args} json={payload}")


@app.errorhandler(404)
def not_found(error):
    return jsonify(error="Pagina no encontrada"), 404


if __name__ == "__main__":
    init_db()
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    app.run(host=host, port=port, debug=DEBUG)






