"""Mi perfil: las secciones que arma el equipo desde el panel y los documentos de cada alumno.

La misma página se ve en katarzyna.pe y dentro del Moodle (auth/akatdemy/perfil.php la muestra).
"""
import re
import uuid

import cobranza_db as cob
import ecosistema
from cuentas_db import DatoInvalido, ahora, texto

# Secciones con datos propios: se renombran, ordenan u ocultan, pero no se borran
FIJAS = {"cursos": "Mis cursos", "datos": "Mis datos", "pagos": "Mis pagos", "comprobantes": "Mis facturas", "documentos": "Mis documentos"}
MAX_DOCUMENTO = 10 * 1024 * 1024
_FIRMAS = ((b"%PDF-", "pdf", "application/pdf"), (b"\xff\xd8\xff", "jpg", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "png", "image/png"))


def crear_tablas():
    with cob.transaccion() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS perfil_secciones (id INTEGER PRIMARY KEY AUTOINCREMENT, clave TEXT UNIQUE, titulo TEXT NOT NULL, html TEXT, "
            "moodle_course_id INTEGER, visible INTEGER NOT NULL DEFAULT 1, orden INTEGER NOT NULL)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS persona_documentos (id INTEGER PRIMARY KEY AUTOINCREMENT, persona_id INTEGER NOT NULL REFERENCES personas(id), "
            "titulo TEXT NOT NULL, archivo TEXT NOT NULL UNIQUE, tipo TEXT NOT NULL, creado_por TEXT, created_at TEXT NOT NULL)")
        for orden, (clave, titulo) in enumerate(FIJAS.items()):
            conn.execute("INSERT OR IGNORE INTO perfil_secciones (clave, titulo, orden) VALUES (?,?,?)", (clave, titulo, orden))


# ── Secciones ────────────────────────────────────────────────────────────────

def secciones():
    return cob.consultar("SELECT * FROM perfil_secciones ORDER BY orden, id")


def secciones_para(cursos, documentos):
    """Las que ve un alumno. Una sección de un curso es solo para quien tiene acceso a él."""
    vigentes = {c["curso"] for c in cursos if c["vigente"]}
    return [
        {"id": s["clave"] or f"s{s['id']}", "titulo": s["titulo"], "html": None if s["clave"] else s["html"]}
        for s in secciones()
        if s["visible"] and (not s["moodle_course_id"] or s["moodle_course_id"] in vigentes) and (s["clave"] != "documentos" or documentos)
    ]


def guardar_secciones(lista):
    from models import clean_rich_html

    if not isinstance(lista, list) or not all(isinstance(s, dict) for s in lista) or len(lista) > 30:
        raise DatoInvalido("", "La lista de secciones no es válida.")
    with cob.transaccion() as conn:
        quedan = []
        for orden, s in enumerate(lista):
            titulo, visible = texto(s.get("titulo"), 60), 1 if s.get("visible") else 0
            if not titulo:
                raise DatoInvalido("titulo", "Cada sección necesita un título.")
            if s.get("clave"):
                conn.execute("UPDATE perfil_secciones SET titulo=?, visible=?, orden=? WHERE clave=?", (titulo, visible, orden, s["clave"]))
                continue
            valores = (titulo, clean_rich_html(str(s.get("html") or "")[:200000]), int(s.get("moodle_course_id") or 0) or None, visible, orden)
            if s.get("id") and conn.execute(
                "UPDATE perfil_secciones SET titulo=?, html=?, moodle_course_id=?, visible=?, orden=? WHERE id=? AND clave IS NULL", (*valores, int(s["id"]))
            ).rowcount:
                quedan.append(int(s["id"]))
            else:
                quedan.append(conn.execute(
                    "INSERT INTO perfil_secciones (titulo, html, moodle_course_id, visible, orden) VALUES (?,?,?,?,?)", valores).lastrowid)
        conn.execute(f"DELETE FROM perfil_secciones WHERE clave IS NULL AND id NOT IN ({','.join('?' * len(quedan))})", quedan)


# ── Documentos: privados, fuera de la carpeta pública ────────────────────────

def _carpeta():
    from db import DB_PATH

    carpeta = DB_PATH.parent / "documentos"
    carpeta.mkdir(mode=0o750, exist_ok=True)
    return carpeta


def documentos_de(persona_id):
    return cob.consultar("SELECT id, titulo, tipo, created_at FROM persona_documentos WHERE persona_id=? ORDER BY id DESC", (persona_id,))


def agregar_documento(persona_id, titulo, crudo, quien):
    if not crudo or len(crudo) > MAX_DOCUMENTO:
        raise DatoInvalido("archivo", "Elige un archivo de hasta 10 MB.")
    # El tipo sale del contenido, no del nombre
    firma = next((f for f in _FIRMAS if crudo.startswith(f[0])), None)
    if not firma:
        raise DatoInvalido("archivo", "Sube un PDF, JPG o PNG.")
    if not texto(titulo):
        raise DatoInvalido("titulo", "Escribe el nombre del documento.")
    nombre = f"{uuid.uuid4().hex}.{firma[1]}"
    (_carpeta() / nombre).write_bytes(crudo)
    with cob.transaccion() as conn:
        return conn.execute(
            "INSERT INTO persona_documentos (persona_id, titulo, archivo, tipo, creado_por, created_at) VALUES (?,?,?,?,?,?)",
            (persona_id, texto(titulo), nombre, firma[2], quien, ahora())).lastrowid


def leer_documento(documento_id, persona_id):
    """(contenido, nombre, tipo), o None si no es de esa persona."""
    filas = cob.consultar("SELECT * FROM persona_documentos WHERE id=? AND persona_id=?", (documento_id, persona_id))
    if not filas or not (_carpeta() / filas[0]["archivo"]).is_file():
        return None
    d = filas[0]
    nombre = re.sub(r"[^\w .-]", "", d["titulo"], flags=re.ASCII).strip() or "documento"
    return (_carpeta() / d["archivo"]).read_bytes(), f"{nombre}.{d['archivo'].rsplit('.', 1)[1]}", d["tipo"]


def quitar_documentos(persona_id, documento_id=None):
    filas = cob.consultar("SELECT id, archivo FROM persona_documentos WHERE persona_id=? AND (? IS NULL OR id=?)", (persona_id, documento_id, documento_id))
    for d in filas:
        with cob.transaccion() as conn:
            conn.execute("DELETE FROM persona_documentos WHERE id=?", (d["id"],))
        (_carpeta() / d["archivo"]).unlink(missing_ok=True)
    return len(filas)


# ── Todo lo que muestra la página ────────────────────────────────────────────

def completo(persona, comprobantes):
    cursos, documentos = ecosistema.cursos_de(persona), documentos_de(persona["id"])
    pedidos = []
    for o in cob.cobranzas():
        if o["persona_id"] != persona["id"]:
            continue
        pedidos.append({
            "id": o["id"], "ref": f"ORD-{o['id']:04d}", "titulo": o["curso"], "fecha": o["created_at"], "total": o["total"], "pagado": o["pagado"], "saldo": o["saldo"],
            "estado": o["estado"], "vence_at": o["vence_at"], "empresa": o["empresa"], "imagen": o["imagen"],
            "con_acceso": bool(o["matriculado"]) or o["matricula_estado"] == "retirado",
            "pagos": [{"fecha": p["fecha"], "monto": p["monto"], "medio": cob.MEDIOS[p["medio"]], "estado": p["estado"]} for p in o["pagos"]],
        })
        if o["comprobante_url"] or o["xml_url"]:
            comprobantes.append({"titulo": o["curso"], "nombre": f"{'Factura' if o['tipo'] == 'factura' else 'Boleta'} {o['comprobante_anterior'] or ''}".strip(),
                                 "pdf": o["comprobante_url"], "xml": o["xml_url"]})
    return {"cursos": cursos, "pedidos": pedidos, "comprobantes": comprobantes,
            "documentos": [{**d, "url": f"/api/cuenta/documentos/{d['id']}"} for d in documentos], "secciones": secciones_para(cursos, documentos)}
