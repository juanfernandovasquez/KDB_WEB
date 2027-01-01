"""Personas, empresas y acceso de los alumnos (tablas y consultas).

Todo se une por llaves: un pedido apunta a su persona (orders.persona_id) y, si lleva
factura, a la empresa que paga (orders.empresa_id). El correo y el RUC identifican, el
nombre nunca.
"""
import hashlib
import re
import secrets
import sqlite3
import unicodedata
from datetime import datetime, timedelta

from werkzeug.security import check_password_hash, generate_password_hash

EMAIL_RE = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;]+$")
TIPOS_DOC = ("DNI", "CE", "PASAPORTE")
ESTADOS = ("activo", "bloqueado")
SESION_DIAS = 30
CLAVE_MIN = 8
# Horas de validez de cada enlace que se manda por correo
VIGENCIA_TOKEN = {"registro": 48, "clave": 2, "invitacion": 24 * 14}

# Se comprueba una clave falsa cuando el correo no existe: así ambos casos tardan lo mismo
_HASH_FALSO = generate_password_hash(secrets.token_hex(16))


class DatoInvalido(ValueError):
    """Error que se muestra a la persona, junto al campo que lo causó."""

    def __init__(self, campo, mensaje):
        super().__init__(mensaje)
        self.campo = campo


def _conn():
    from db import get_conn

    return get_conn()


def ahora():
    return datetime.utcnow().isoformat()


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


# ── Esquema ──────────────────────────────────────────────────────────────────

def crear_tablas():
    conn = _conn()
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS empresas (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              ruc TEXT NOT NULL UNIQUE,
              razon_social TEXT NOT NULL,
              direccion TEXT,
              email_facturacion TEXT,
              telefono TEXT,
              notas TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS personas (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              email TEXT NOT NULL UNIQUE COLLATE NOCASE,
              nombres TEXT NOT NULL,
              apellidos TEXT NOT NULL DEFAULT '',
              tipo_doc TEXT,
              num_doc TEXT,
              celular TEXT,
              profesion TEXT,
              ciudad TEXT,
              empresa_id INTEGER REFERENCES empresas(id),
              password_hash TEXT,
              email_verificado_at TEXT,
              estado TEXT NOT NULL DEFAULT 'activo',
              origen TEXT NOT NULL DEFAULT 'web',
              nombre_por_revisar INTEGER NOT NULL DEFAULT 0,
              acepta_terminos_at TEXT,
              acepta_comunicaciones INTEGER NOT NULL DEFAULT 0,
              acepta_comunicaciones_at TEXT,
              moodle_user_id INTEGER,
              notas TEXT,
              invitado_at TEXT,
              ultimo_ingreso_at TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_personas_doc ON personas(tipo_doc, num_doc) "
            "WHERE num_doc IS NOT NULL"
        )
        # Solo se guarda la huella: quien lea la base no puede usar las sesiones ni los enlaces
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS persona_sesiones (
              token_hash TEXT PRIMARY KEY,
              persona_id INTEGER NOT NULL REFERENCES personas(id) ON DELETE CASCADE,
              created_at TEXT NOT NULL,
              expires_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS persona_tokens (
              token_hash TEXT PRIMARY KEY,
              persona_id INTEGER NOT NULL REFERENCES personas(id) ON DELETE CASCADE,
              tipo TEXT NOT NULL,
              created_at TEXT NOT NULL,
              expires_at TEXT NOT NULL,
              used_at TEXT
            )
            """
        )
        for col in ("persona_id INTEGER REFERENCES personas(id)", "empresa_id INTEGER REFERENCES empresas(id)", "taxpayer_doc_type TEXT"):
            try:
                conn.execute(f"ALTER TABLE orders ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass  # ya existe
        conn.execute("CREATE INDEX IF NOT EXISTS ix_orders_persona ON orders(persona_id)")
        for col in ("foto_url TEXT", "moodle_pendiente INTEGER NOT NULL DEFAULT 0"):
            try:
                conn.execute(f"ALTER TABLE personas ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass  # ya existe

    with conn:
        # La marca va primero: toma el candado de escritura, así dos procesos no migran a la vez
        cur = conn.execute(
            "INSERT OR IGNORE INTO db_migrations (name, applied_at) VALUES ('personas_desde_ordenes_v1', ?)",
            (ahora(),),
        )
        if cur.rowcount:
            _migrar_ordenes(conn)
    conn.close()


def _migrar_ordenes(conn):
    """Crea el perfil de quienes ya compraron. No envía correos."""
    filas = conn.execute("SELECT * FROM orders WHERE persona_id IS NULL ORDER BY id").fetchall()
    for o in filas:
        vincular_pedido(conn, o["id"], dict(o), origen="migracion")
        if o["moodle_user_id"]:
            conn.execute(
                "UPDATE personas SET moodle_user_id=? WHERE moodle_user_id IS NULL AND id="
                "(SELECT persona_id FROM orders WHERE id=?)",
                (o["moodle_user_id"], o["id"]),
            )


# ── Validación ───────────────────────────────────────────────────────────────

def texto(valor, maximo=120):
    limpio = re.sub(r"[\x00-\x1f\x7f<>]", " ", str(valor or ""))
    return re.sub(r"\s+", " ", limpio).strip()[:maximo]


def validar_email(valor):
    email = str(valor or "").strip().lower()
    if len(email) > 190 or not EMAIL_RE.match(email):
        raise DatoInvalido("email", "Escribe un correo válido.")
    return email


def validar_documento(tipo, numero):
    numero = re.sub(r"[\s.-]", "", str(numero or "")).upper()
    if not numero:
        return None, None
    tipo = (tipo or "DNI").upper()
    if tipo not in TIPOS_DOC:
        raise DatoInvalido("tipo_doc", "Elige un tipo de documento.")
    if tipo == "DNI" and not re.fullmatch(r"\d{8}", numero):
        raise DatoInvalido("num_doc", "El DNI tiene 8 dígitos.")
    if tipo != "DNI" and not re.fullmatch(r"[A-Z0-9]{6,15}", numero):
        raise DatoInvalido("num_doc", "Revisa el número de documento.")
    return tipo, numero


def validar_celular(valor):
    celular = re.sub(r"[\s().-]", "", str(valor or ""))
    if celular and not re.fullmatch(r"\+?\d{7,15}", celular):
        raise DatoInvalido("celular", "Revisa el número de celular.")
    return celular or None


def ruc_valido(ruc):
    """Comprueba el dígito verificador del RUC."""
    ruc = str(ruc or "")
    if not re.fullmatch(r"(10|15|16|17|20)\d{9}", ruc):
        return False
    suma = sum(int(d) * p for d, p in zip(ruc, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)))
    return (11 - suma % 11) % 10 == int(ruc[10])


def validar_clave(clave, email=""):
    clave = str(clave or "")
    if len(clave) < CLAVE_MIN:
        raise DatoInvalido("clave", f"Usa al menos {CLAVE_MIN} caracteres.")
    if len(clave) > 200:
        raise DatoInvalido("clave", "La contraseña es demasiado larga.")
    if clave.isdigit() or len(set(clave)) < 4 or clave.lower() == email.lower():
        raise DatoInvalido("clave", "Es muy fácil de adivinar. Combina letras y números.")
    return clave


def _sin_tildes(valor):
    plano = unicodedata.normalize("NFKD", texto(valor)).encode("ascii", "ignore").decode()
    return plano.lower()


def partir_nombre(completo):
    """Reparte un nombre escrito en un solo campo. Es una suposición: queda por revisar."""
    partes = texto(completo).split(" ")
    corte = 1 if len(partes) <= 3 else 2
    return " ".join(partes[:corte]), " ".join(partes[corte:])


# ── Personas ─────────────────────────────────────────────────────────────────

def persona_por_id(persona_id):
    conn = _conn()
    fila = conn.execute("SELECT * FROM personas WHERE id=?", (persona_id,)).fetchone()
    conn.close()
    return dict(fila) if fila else None


def persona_por_moodle(moodle_user_id):
    conn = _conn()
    fila = conn.execute("SELECT id FROM personas WHERE moodle_user_id=?", (moodle_user_id,)).fetchone() if moodle_user_id else None
    conn.close()
    return persona_por_id(fila["id"]) if fila else None


def cursos_con_moodle():
    conn = _conn()
    filas = conn.execute("SELECT moodle_course_id, title FROM courses WHERE moodle_course_id IS NOT NULL ORDER BY title").fetchall()
    conn.close()
    return [dict(f) for f in filas]


def persona_por_email(email):
    conn = _conn()
    fila = conn.execute("SELECT * FROM personas WHERE email=?", (str(email or "").strip().lower(),)).fetchone()
    conn.close()
    return dict(fila) if fila else None


def crear_persona(datos, origen):
    """Alta desde la web o el panel. Lanza DatoInvalido si algo no va."""
    email = validar_email(datos.get("email"))
    nombres, apellidos = texto(datos.get("nombres"), 80), texto(datos.get("apellidos"), 80)
    if not nombres:
        raise DatoInvalido("nombres", "Escribe los nombres.")
    if not apellidos:
        raise DatoInvalido("apellidos", "Escribe los apellidos.")
    tipo, numero = validar_documento(datos.get("tipo_doc"), datos.get("num_doc"))
    celular = validar_celular(datos.get("celular"))
    momento = ahora()
    acepta = 1 if datos.get("acepta_comunicaciones") else 0
    conn = _conn()
    try:
        with conn:
            cur = conn.execute(
                """
                INSERT INTO personas (email, nombres, apellidos, tipo_doc, num_doc, celular, profesion, ciudad,
                  origen, notas, acepta_terminos_at, acepta_comunicaciones, acepta_comunicaciones_at,
                  created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    email, nombres, apellidos, tipo, numero, celular,
                    texto(datos.get("profesion")) or None, texto(datos.get("ciudad")) or None,
                    origen, str(datos.get("notas") or "").strip()[:2000] or None,
                    momento if datos.get("acepta_terminos") else None,
                    acepta, momento if acepta else None, momento, momento,
                ),
            )
            return cur.lastrowid
    except sqlite3.IntegrityError as exc:
        raise _duplicado(exc) from exc
    finally:
        conn.close()


def _duplicado(exc):
    if "num_doc" in str(exc):
        return DatoInvalido("num_doc", "Ese documento ya está en otra cuenta.")
    return DatoInvalido("email", "Ese correo ya está registrado.")


_EDITABLES_PERSONA = ("nombres", "apellidos", "celular", "profesion", "ciudad")


def actualizar_persona(persona_id, datos, desde_panel=False):
    """Guarda solo lo que llega: campo ausente = no se toca; vacío = se borra."""
    actual = persona_por_id(persona_id)
    if not actual:
        raise DatoInvalido("", "La cuenta no existe.")
    cambios = {}
    for campo in _EDITABLES_PERSONA:
        if campo in datos:
            cambios[campo] = texto(datos[campo]) or None
    for campo, nombre in (("nombres", "los nombres"), ("apellidos", "los apellidos")):
        if campo in cambios and not cambios[campo]:
            raise DatoInvalido(campo, f"Escribe {nombre}.")
    if "nombres" in cambios or "apellidos" in cambios:
        cambios["nombre_por_revisar"] = 0
    if "celular" in datos:
        cambios["celular"] = validar_celular(datos["celular"])
    if "num_doc" in datos:
        tipo, numero = validar_documento(datos.get("tipo_doc") or actual["tipo_doc"], datos["num_doc"])
        if not desde_panel and actual["num_doc"] and (tipo, numero) != (actual["tipo_doc"], actual["num_doc"]):
            raise DatoInvalido("num_doc", "Para cambiar tu documento escríbenos.")
        cambios["tipo_doc"], cambios["num_doc"] = tipo, numero
    if "acepta_comunicaciones" in datos:
        acepta = 1 if datos["acepta_comunicaciones"] else 0
        if acepta != actual["acepta_comunicaciones"]:
            cambios["acepta_comunicaciones"] = acepta
            cambios["acepta_comunicaciones_at"] = ahora()
    if desde_panel:
        if "notas" in datos:
            cambios["notas"] = str(datos["notas"] or "").strip()[:2000] or None
        if "email" in datos:
            cambios["email"] = validar_email(datos["email"])
        if "estado" in datos:
            if datos["estado"] not in ESTADOS:
                raise DatoInvalido("estado", "Estado no válido.")
            cambios["estado"] = datos["estado"]
    if not cambios:
        return
    cambia_email = "email" in cambios and cambios["email"] != actual["email"]
    if cambia_email:
        # El correo nuevo todavía no lo confirmó nadie
        cambios["email_verificado_at"] = None
        cambios["password_hash"] = None
    cambios["updated_at"] = ahora()
    conn = _conn()
    try:
        with conn:
            conn.execute(
                f"UPDATE personas SET {', '.join(f'{c}=?' for c in cambios)} WHERE id=?",
                (*cambios.values(), persona_id),
            )
            if cambia_email:
                conn.execute("UPDATE orders SET student_email=? WHERE persona_id=?", (cambios["email"], persona_id))
            if cambia_email or cambios.get("estado") == "bloqueado":
                conn.execute("DELETE FROM persona_sesiones WHERE persona_id=?", (persona_id,))
                conn.execute("DELETE FROM persona_tokens WHERE persona_id=?", (persona_id,))
    except sqlite3.IntegrityError as exc:
        raise _duplicado(exc) from exc
    finally:
        conn.close()


def eliminar_persona(persona_id):
    """Solo si nunca compró: lo demás es historia contable."""
    conn = _conn()
    try:
        with conn:
            if conn.execute("SELECT 1 FROM orders WHERE persona_id=? LIMIT 1", (persona_id,)).fetchone():
                raise DatoInvalido("", "Tiene pedidos registrados. Puedes bloquear la cuenta, pero no eliminarla.")
            if conn.execute("SELECT 1 FROM admin_users WHERE persona_id=?", (persona_id,)).fetchone():
                raise DatoInvalido("", "Es del equipo. Quítale primero el acceso al panel, en Usuarios.")
            conn.execute("DELETE FROM persona_sesiones WHERE persona_id=?", (persona_id,))
            conn.execute("DELETE FROM persona_tokens WHERE persona_id=?", (persona_id,))
            conn.execute("DELETE FROM personas WHERE id=?", (persona_id,))
    finally:
        conn.close()


def marcar(persona_id, **campos):
    permitidos = {"moodle_user_id", "invitado_at", "ultimo_ingreso_at", "foto_url", "nombre_por_revisar", "moodle_pendiente"}
    campos = {k: v for k, v in campos.items() if k in permitidos}
    conn = _conn()
    with conn:
        conn.execute(
            f"UPDATE personas SET {', '.join(f'{c}=?' for c in campos)} WHERE id=?",
            (*campos.values(), persona_id),
        )
    conn.close()


def listar_personas():
    conn = _conn()
    filas = conn.execute(
        """
        SELECT p.id, p.email, p.nombres, p.apellidos, p.tipo_doc, p.num_doc, p.celular, p.estado, p.origen,
               p.nombre_por_revisar, p.moodle_user_id, p.invitado_at, p.ultimo_ingreso_at, p.created_at,
               p.password_hash IS NOT NULL AS tiene_clave,
               p.password_hash IS NULL AND p.moodle_user_id IS NOT NULL AND p.origen IN ('migracion','moodle') AS clave_moodle,
               (SELECT role FROM admin_users a WHERE a.persona_id=p.id AND a.active=1) AS equipo,
               COUNT(o.id) AS pedidos,
               COALESCE(SUM(o.status='paid'), 0) AS pagados,
               COALESCE(SUM(CASE WHEN o.status='paid' THEN o.amount END), 0) AS total_pagado,
               COALESCE(SUM(o.moodle_enrolled=1), 0) AS matriculas,
               MAX(o.created_at) AS ultimo_pedido_at
        FROM personas p LEFT JOIN orders o ON o.persona_id = p.id
        GROUP BY p.id
        ORDER BY COALESCE(MAX(o.created_at), p.created_at) DESC
        """
    ).fetchall()
    conn.close()
    return [dict(f) for f in filas]


def pedidos_de(persona_id):
    conn = _conn()
    filas = conn.execute(
        """
        SELECT o.*, c.slug AS course_slug, c.image_url AS course_image, c.moodle_course_id,
               COALESCE(o.course_title, c.title) AS titulo, e.razon_social AS empresa
        FROM orders o
        LEFT JOIN courses c ON c.id = o.course_id
        LEFT JOIN empresas e ON e.id = o.empresa_id
        WHERE o.persona_id=? ORDER BY o.created_at DESC
        """,
        (persona_id,),
    ).fetchall()
    conn.close()
    return [dict(f) for f in filas]


# ── Pedidos: a quién pertenecen y quién paga ─────────────────────────────────

def vincular_pedido(conn, order_id, pedido, persona_id=None, origen="compra"):
    """Une el pedido con su persona (la crea si no está) y con la empresa de la factura."""
    # Una compra sin sesión la puede escribir cualquiera: no cambia los datos de la cuenta
    datos_confiables = bool(persona_id) or origen == "migracion"
    if not persona_id:
        email = str(pedido.get("student_email") or "").strip().lower()
        fila = conn.execute("SELECT id FROM personas WHERE email=?", (email,)).fetchone()
        if fila:
            persona_id = fila["id"]
        else:
            nombres, apellidos = pedido.get("nombres"), pedido.get("apellidos")
            por_revisar = not (nombres and apellidos)
            if por_revisar:
                nombres, apellidos = partir_nombre(pedido.get("student_name"))
            creado = pedido.get("created_at") or ahora()
            persona_id = conn.execute(
                "INSERT INTO personas (email, nombres, apellidos, celular, origen, nombre_por_revisar, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (email, nombres or email.split("@")[0], apellidos, pedido.get("celular"), origen, int(por_revisar), creado, ahora()),
            ).lastrowid

    tipo_doc = pedido.get("taxpayer_doc_type") or "DNI"
    documento = re.sub(r"[^A-Z0-9]" if tipo_doc != "DNI" else r"\D", "", str(pedido.get("taxpayer_id") or "").upper())
    empresa_id = None
    if pedido.get("comprobante_type") == "factura" and ruc_valido(documento):
        conn.execute(
            "INSERT OR IGNORE INTO empresas (ruc, razon_social, created_at, updated_at) VALUES (?,?,?,?)",
            (documento, texto(pedido.get("taxpayer_name"), 200) or f"RUC {documento}", ahora(), ahora()),
        )
        empresa_id = conn.execute("SELECT id FROM empresas WHERE ruc=?", (documento,)).fetchone()["id"]
    elif (
        datos_confiables
        and pedido.get("comprobante_type") == "boleta"
        and (len(documento) == 8 if tipo_doc == "DNI" else len(documento) >= 6)
        # La boleta puede ir a nombre de otro: solo es su DNI si lleva su mismo nombre
        and _sin_tildes(pedido.get("taxpayer_name")) == _sin_tildes(pedido.get("student_name"))
    ):
        conn.execute(
            "UPDATE OR IGNORE personas SET tipo_doc=?, num_doc=? WHERE id=? AND num_doc IS NULL",
            (tipo_doc, documento, persona_id),
        )
    if datos_confiables and pedido.get("celular"):
        conn.execute("UPDATE personas SET celular=? WHERE id=? AND celular IS NULL", (pedido["celular"], persona_id))
    conn.execute("UPDATE orders SET persona_id=?, empresa_id=?, taxpayer_doc_type=? WHERE id=?", (persona_id, empresa_id, None if empresa_id else pedido.get("taxpayer_doc_type"), order_id))
    return persona_id


# ── Enlaces por correo, claves y sesiones ────────────────────────────────────

def crear_token(persona_id, tipo):
    token = secrets.token_urlsafe(32)
    vence = (datetime.utcnow() + timedelta(hours=VIGENCIA_TOKEN[tipo])).isoformat()
    conn = _conn()
    with conn:
        conn.execute("DELETE FROM persona_tokens WHERE expires_at < ? OR used_at IS NOT NULL", (ahora(),))
        conn.execute(
            "INSERT INTO persona_tokens (token_hash, persona_id, tipo, created_at, expires_at) VALUES (?,?,?,?,?)",
            (_hash(token), persona_id, tipo, ahora(), vence),
        )
    conn.close()
    return token


def persona_de_token(token):
    conn = _conn()
    fila = conn.execute(
        "SELECT p.* FROM persona_tokens t JOIN personas p ON p.id=t.persona_id "
        "WHERE t.token_hash=? AND t.used_at IS NULL AND t.expires_at > ? AND p.estado='activo'",
        (_hash(str(token or "")), ahora()),
    ).fetchone()
    conn.close()
    return dict(fila) if fila else None


def usar_token(token, clave):
    """Guarda la clave y confirma el correo: quien abrió el enlace es su dueño."""
    persona = persona_de_token(token)
    if not persona:
        return None
    validar_clave(clave, persona["email"])
    nueva = generate_password_hash(clave)
    momento = ahora()
    conn = _conn()
    with conn:
        usado = conn.execute(
            "UPDATE persona_tokens SET used_at=? WHERE token_hash=? AND used_at IS NULL", (momento, _hash(token))
        ).rowcount
        if usado:
            conn.execute(
                "UPDATE personas SET password_hash=?, email_verificado_at=COALESCE(email_verificado_at, ?), "
                "acepta_terminos_at=COALESCE(acepta_terminos_at, ?), updated_at=? WHERE id=?",
                (nueva, momento, momento, momento, persona["id"]),
            )
            conn.execute("DELETE FROM persona_tokens WHERE persona_id=?", (persona["id"],))
            conn.execute("DELETE FROM persona_sesiones WHERE persona_id=?", (persona["id"],))
    conn.close()
    return persona if usado else None


def autenticar(email, clave):
    persona = persona_por_email(email)
    guardada = (persona or {}).get("password_hash")
    correcta = check_password_hash(guardada or _HASH_FALSO, str(clave or ""))
    if not guardada or not correcta or persona["estado"] != "activo":
        return None
    return persona


def clave_en_el_moodle(persona):
    """Ya era alumno antes de tener cuenta aquí: su contraseña de siempre todavía está solo en el Moodle."""
    return bool(persona["moodle_user_id"] and not persona["password_hash"] and persona["origen"] in ("migracion", "moodle"))


def adoptar_clave(persona_id, clave):
    """El Moodle confirmó que esta es su contraseña de siempre: desde ahora vive aquí (solo su huella)."""
    conn = _conn()
    with conn:
        conn.execute(
            "UPDATE personas SET password_hash=?, email_verificado_at=COALESCE(email_verificado_at, ?), updated_at=? "
            "WHERE id=? AND password_hash IS NULL", (generate_password_hash(clave), ahora(), ahora(), persona_id))
    conn.close()


def cambiar_clave(persona, actual, nueva):
    if not check_password_hash(persona["password_hash"] or _HASH_FALSO, str(actual or "")):
        raise DatoInvalido("actual", "La contraseña actual no es correcta.")
    validar_clave(nueva, persona["email"])
    conn = _conn()
    with conn:
        conn.execute(
            "UPDATE personas SET password_hash=?, updated_at=? WHERE id=?",
            (generate_password_hash(nueva), ahora(), persona["id"]),
        )
        conn.execute("DELETE FROM persona_sesiones WHERE persona_id=?", (persona["id"],))
    conn.close()


def crear_sesion(persona_id):
    token = secrets.token_urlsafe(32)
    vence = (datetime.utcnow() + timedelta(days=SESION_DIAS)).isoformat()
    conn = _conn()
    with conn:
        conn.execute("DELETE FROM persona_sesiones WHERE expires_at < ?", (ahora(),))
        conn.execute(
            "INSERT INTO persona_sesiones (token_hash, persona_id, created_at, expires_at) VALUES (?,?,?,?)",
            (_hash(token), persona_id, ahora(), vence),
        )
        conn.execute("UPDATE personas SET ultimo_ingreso_at=? WHERE id=?", (ahora(), persona_id))
    conn.close()
    return token


def persona_de_sesion(token):
    if not token:
        return None
    conn = _conn()
    fila = conn.execute(
        "SELECT p.*, s.created_at AS sesion_at FROM persona_sesiones s JOIN personas p ON p.id=s.persona_id "
        "WHERE s.token_hash=? AND s.expires_at > ? AND p.estado='activo'",
        (_hash(token), ahora()),
    ).fetchone()
    conn.close()
    return dict(fila) if fila else None


def cerrar_sesion(token):
    conn = _conn()
    with conn:
        conn.execute("DELETE FROM persona_sesiones WHERE token_hash=?", (_hash(token or ""),))
    conn.close()


# ── Paso al Moodle: código de un solo uso ────────────────────────────────────

def crear_codigo_moodle(persona_id, como_admin=False):
    # La marca va dentro del código y su huella la cubre: no se puede agregar después
    token = ("adm-" if como_admin else "") + secrets.token_urlsafe(32)
    vence = (datetime.utcnow() + timedelta(seconds=60)).isoformat()
    conn = _conn()
    with conn:
        conn.execute(
            "INSERT INTO persona_tokens (token_hash, persona_id, tipo, created_at, expires_at) VALUES (?,?,?,?,?)",
            (_hash("moodle:" + token), persona_id, "moodle", ahora(), vence),
        )
    conn.close()
    return token


def canjear_codigo_moodle(codigo):
    huella = _hash("moodle:" + str(codigo or ""))
    conn = _conn()
    with conn:
        fila = conn.execute(
            "SELECT p.id, p.email, p.moodle_user_id FROM persona_tokens t JOIN personas p ON p.id=t.persona_id "
            "WHERE t.token_hash=? AND t.tipo='moodle' AND t.expires_at > ? AND p.estado='activo'",
            (huella, ahora()),
        ).fetchone()
        borrado = conn.execute("DELETE FROM persona_tokens WHERE token_hash=?", (huella,)).rowcount
    conn.close()
    return {**dict(fila), "como_admin": str(codigo).startswith("adm-")} if fila and borrado else None
