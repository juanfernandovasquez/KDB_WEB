"""Una persona, una cuenta: el mismo correo y la misma contraseña en la web, el Moodle y el panel.

`admin_users` es solo el permiso de entrar al panel (rol y si está activo) de una cuenta de `personas`, unido por
`persona_id`. La contraseña vive en `personas`. La que un usuario del panel tenía antes le sirve hasta que usa la de
su cuenta; desde ahí queda una sola. Un usuario del panel que no es un correo (el del primer arranque) sigue aparte.
"""
import logging
from datetime import datetime, timedelta

from werkzeug.security import check_password_hash

import cobranza_db as cob
import cuentas_db as cdb
import ecosistema
import moodle_service
from cuentas_db import DatoInvalido, ahora, texto, validar_email

log = logging.getLogger(__name__)
ROLES = {"super", "editor"}
SIN_CLAVE = "!"  # no corresponde a ninguna contraseña


def crear_tablas():
    with cob.transaccion() as conn:
        if "persona_id" not in {f["name"] for f in conn.execute("PRAGMA table_info(admin_users)")}:
            conn.execute("ALTER TABLE admin_users ADD COLUMN persona_id INTEGER REFERENCES personas(id)")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_admin_persona ON admin_users(persona_id) WHERE persona_id IS NOT NULL")
        _unir(conn)


def _unir(conn):
    conn.execute("UPDATE OR IGNORE admin_users SET persona_id=(SELECT id FROM personas p WHERE p.email=lower(trim(admin_users.username))) WHERE persona_id IS NULL")


def de_persona(persona_id):
    """Su permiso del panel, si está activo. None si no es del equipo."""
    filas = cob.consultar("SELECT * FROM admin_users WHERE persona_id=? AND active=1", (persona_id,))
    return filas[0] if filas else None


def es_del_equipo(persona_id):
    return bool(cob.consultar("SELECT 1 FROM admin_users WHERE persona_id=?", (persona_id,)))


def _permiso_antiguo(email):
    """Usuario del panel con ese correo que todavía conserva su contraseña de antes."""
    filas = cob.consultar("SELECT * FROM admin_users WHERE lower(trim(username))=? AND active=1", (email,))
    return filas[0] if filas and filas[0]["password_hash"] != SIN_CLAVE else None


def reconocer(email, en_moodle=False):
    """La persona de ese correo, exista donde exista: la web, el panel o el Moodle. Si no tenía perfil, se crea."""
    email = str(email or "").strip().lower()
    persona = cdb.persona_por_email(email)
    if persona:
        return persona
    nombres, apellidos, uid = None, "", None
    if en_moodle and ecosistema.ingreso_unico():
        u = moodle_service.find_moodle_user(email)
        if u and not u.get("suspended"):
            nombres, apellidos, uid = u.get("firstname") or "", u.get("lastname") or "", u["id"]
    if nombres is None:
        if not cob.consultar("SELECT 1 FROM admin_users WHERE lower(trim(username))=? AND active=1", (email,)):
            return None
        nombres = email.split("@")[0]
    persona_id = ecosistema.crear_desde_otro_sitio(email, nombres, apellidos, "moodle" if uid else "panel")
    if uid and not cdb.persona_por_moodle(uid):
        cdb.marcar(persona_id, moodle_user_id=uid)
    with cob.transaccion() as conn:
        _unir(conn)
    return cdb.persona_por_id(persona_id)


def ingresar(email, clave):
    """La única puerta: comprueba la contraseña de la cuenta. Quien aún usa la de antes (del panel o del Moodle) la conserva."""
    email, clave = str(email or "").strip().lower(), str(clave or "")
    persona, antiguo = cdb.autenticar(email, clave), _permiso_antiguo(email)
    if antiguo and not antiguo["persona_id"]:
        with cob.transaccion() as conn:
            _unir(conn)
    if persona:
        if es_del_equipo(persona["id"]):
            retirar_clave_antigua(persona["id"])
        return persona
    if antiguo and check_password_hash(antiguo["password_hash"], clave):
        persona = reconocer(email)
        if not persona or persona["estado"] != "activo":
            return None
        if not persona["password_hash"]:
            cdb.adoptar_clave(persona["id"], clave)
            retirar_clave_antigua(persona["id"])
            if ecosistema.ingreso_unico():
                ecosistema.en_segundo_plano(ecosistema.llevar_persona, persona["id"])
        return cdb.persona_por_id(persona["id"])
    if ecosistema.ingreso_unico() and email and clave:
        persona = ecosistema.ingresar_con_clave_del_moodle(email, clave)
        if persona:
            with cob.transaccion() as conn:
                _unir(conn)
    return persona


def retirar_clave_antigua(persona_id, cerrar=False):
    """Queda una sola contraseña. Al cambiarla (`cerrar`) también se cierran sus sesiones del panel."""
    with cob.transaccion() as conn:
        _unir(conn)
        conn.execute("UPDATE admin_users SET password_hash=? WHERE persona_id=?", (SIN_CLAVE, persona_id))
        if cerrar:
            conn.execute("DELETE FROM admin_sessions WHERE admin_id IN (SELECT id FROM admin_users WHERE persona_id=?)", (persona_id,))


def sesion_reciente(persona, horas):
    """Quien escribió su contraseña hace poco pasa al panel sin repetirla. Una sesión de días no alcanza."""
    return persona.get("sesion_at", "") > (datetime.utcnow() - timedelta(hours=horas)).isoformat()


# ── Usuarios del panel ───────────────────────────────────────────────────────

def listar():
    return cob.consultar(
        "SELECT a.id, a.username, a.role, a.active, a.created_at, a.persona_id, p.nombres, p.apellidos, p.password_hash IS NOT NULL OR a.password_hash<>'!' AS tiene_clave, "
        "(SELECT MAX(created_at) FROM admin_sessions s WHERE s.admin_id=a.id) AS ultimo_ingreso_at FROM admin_users a LEFT JOIN personas p ON p.id=a.persona_id ORDER BY a.id")


def dar_acceso(datos, quien):
    """(permiso, persona). Si ese correo ya tiene cuenta es la misma; si no, se crea con su nombre."""
    email = validar_email(datos.get("email") or datos.get("username"))
    rol = datos.get("role") or "editor"
    if rol not in ROLES:
        raise DatoInvalido("role", "Elige el rol.")
    try:
        persona = reconocer(email, en_moodle=True)
    except (RuntimeError, OSError, ValueError) as exc:  # el Moodle no responde: se une después, por su correo
        log.warning("No se pudo buscar en el Moodle: %s", exc)
        persona = None
    if not persona:
        if not texto(datos.get("nombres")) or not texto(datos.get("apellidos")):
            raise DatoInvalido("nombres", "Ese correo todavía no tiene cuenta. Escribe sus nombres y apellidos para crearla.")
        persona = cdb.persona_por_id(cdb.crear_persona({"email": email, "nombres": datos["nombres"], "apellidos": datos["apellidos"]}, "panel"))
    if persona["estado"] != "activo":
        raise DatoInvalido("email", "Esa cuenta está bloqueada. Desbloquéala en Alumnos.")
    with cob.transaccion() as conn:
        _unir(conn)
        if conn.execute("SELECT 1 FROM admin_users WHERE persona_id=? OR lower(username)=?", (persona["id"], email)).fetchone():
            raise DatoInvalido("email", "Esa persona ya está en la lista.")
        conn.execute("INSERT INTO admin_users (username, password_hash, role, active, persona_id, created_at, updated_at) VALUES (?,?,?,1,?,?,?)",
                     (email, SIN_CLAVE, rol, persona["id"], ahora(), ahora()))
        cob.anotar(conn, quien, "Acceso al panel dado", f"{email}, {rol}")
    return de_persona(persona["id"]), persona


def cambiar(admin_id, quien, role=None, active=None, borrar=False):
    with cob.transaccion() as conn:
        fila = conn.execute("SELECT * FROM admin_users WHERE id=?", (admin_id,)).fetchone()
        if not fila:
            raise DatoInvalido("", "Ese usuario no existe.")
        rol, activo = role or fila["role"], fila["active"] if active is None else int(bool(active))
        if rol not in ROLES:
            raise DatoInvalido("role", "Elige el rol.")
        # Siempre queda alguien que pueda dar accesos
        if (borrar or rol != "super" or not activo) and not conn.execute(
                "SELECT 1 FROM admin_users WHERE role='super' AND active=1 AND id<>?", (admin_id,)).fetchone():
            raise DatoInvalido("", "Tiene que quedar al menos un súper activo.")
        if borrar or not activo:
            conn.execute("DELETE FROM admin_sessions WHERE admin_id=?", (admin_id,))
        if borrar:
            conn.execute("DELETE FROM admin_users WHERE id=?", (admin_id,))
        else:
            conn.execute("UPDATE admin_users SET role=?, active=?, updated_at=? WHERE id=?", (rol, activo, ahora(), admin_id))
        cob.anotar(conn, quien, "Acceso al panel quitado" if borrar else "Acceso al panel cambiado", f"{fila['username']}, {rol}, {'activo' if activo else 'desactivado'}")


def llevar_correo(persona_id, email):
    """El correo de la cuenta cambió: su permiso del panel lo sigue."""
    with cob.transaccion() as conn:
        conn.execute("UPDATE admin_users SET username=?, updated_at=? WHERE persona_id=?", (email, ahora(), persona_id))
