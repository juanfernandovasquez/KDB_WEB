"""Pruebas con una base temporal: nunca tocan la real, el correo ni el Moodle."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.update(
    DB_PATH=str(Path(tempfile.mkdtemp()) / "prueba.db"), APP_ENV="development", MAIL_ENABLED="0",
    SUNAT_MODO="", APISPERU_TOKEN="", MOODLE_TOKEN="", MOODLE_SSO_SECRET="s" * 40, REQUEST_LOG="0", USE_PROXY_FIX="0", SESSION_COOKIE_SECURE="0",
    RATE_LIMIT_CONTACT="1000,60",
)
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest  # noqa: E402

import app as aplicacion  # noqa: E402
import correo  # noqa: E402
import cuentas  # noqa: E402
import cuentas_db as cdb  # noqa: E402
import db  # noqa: E402
import ecosistema  # noqa: E402
import models  # noqa: E402
import moodle_service  # noqa: E402


@pytest.fixture(autouse=True)
def limpio(monkeypatch):
    db.ensure_db()
    conn = db.get_conn()
    with conn:
        for tabla in ("envios", "campanas", "correo_bajas", "interesados", "respuestas", "contact_messages", "subscriptions", "bitacora", "entregas_contables", "correos", "archivos", "estados_cuenta", "conciliaciones_gasto", "gastos", "pagos_gasto", "proveedores", "persona_documentos", "moodle_matriculas", "moodle_lecturas", "conciliaciones", "movimientos_banco", "cuentas_banco", "comprobante_lineas", "comprobantes", "pagos", "persona_tokens", "persona_sesiones", "orders", "personas", "empresas", "courses", "admin_users", "admin_sessions"):
            conn.execute(f"DELETE FROM {tabla}")
        conn.execute(
            "INSERT INTO courses (id, slug, title, price, is_published, moodle_course_id, created_at, updated_at) "
            "VALUES (1, 'niif', 'NIIF', 290, 1, 5, 'x', 'x')"
        )
    conn.close()
    cuentas._intentos.clear()
    monkeypatch.setattr(moodle_service, "_call", lambda *a, **k: pytest.fail("Llamó al Moodle"))
    # Sin plugin que responda: la web sigue con sus propios datos
    monkeypatch.setattr(ecosistema, "leer", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("sin Moodle")))
    conn = db.get_conn()
    with conn:
        conn.execute("DELETE FROM perfil_secciones WHERE clave IS NULL")
        conn.execute("UPDATE perfil_secciones SET visible=1")
        conn.execute("UPDATE avisos SET activo=0")
    conn.close()
    monkeypatch.setattr(ecosistema, "es_admin", lambda uid: False)
    monkeypatch.setattr(ecosistema, "_plugin", lambda *a: {"usuario": None})
    monkeypatch.setattr(ecosistema, "en_segundo_plano", lambda *a: None)


@pytest.fixture
def enviados(monkeypatch):
    """Correos que habrían salido, sin hilos."""
    lista = []
    monkeypatch.setattr(cuentas, "_enviar_luego", lista.append)
    monkeypatch.setattr(correo, "enviar", lambda m: lista.append(m) or True)
    monkeypatch.setattr(aplicacion, "_send_checkout_emails", lambda *a, **k: None)
    return lista


@pytest.fixture
def web():
    return aplicacion.app.test_client()


@pytest.fixture
def panel():
    admin = models.create_admin_user("ana", "clave-larga", role="super")
    token, _ = models.create_admin_session(admin)
    cliente = aplicacion.app.test_client()
    cliente.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    return cliente


@pytest.fixture
def alumna(web):
    """Persona con contraseña y sesión abierta en `web`."""
    persona_id = cdb.crear_persona({"email": "ana@x.pe", "nombres": "Ana", "apellidos": "García"}, "panel")
    cdb.usar_token(cdb.crear_token(persona_id, "invitacion"), "clave-segura-1")
    assert web.post("/api/cuenta/ingresar", json={"email": "Ana@x.pe", "clave": "clave-segura-1"}).status_code == 200
    return persona_id
