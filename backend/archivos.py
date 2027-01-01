"""Sustentos de la contabilidad: el PDF, la foto o el XML de un gasto, un comprobante o un estado de cuenta.

Se guardan en backend/data/documentos, fuera de la carpeta pública, y solo los entrega el panel.
"""
import re
import uuid

from cobranza_db import consultar, transaccion
from cuentas_db import DatoInvalido, ahora, texto
from perfil import _FIRMAS, MAX_DOCUMENTO, _carpeta

DE = ("gasto", "pago_gasto", "comprobante", "estado_cuenta")


def crear_tablas():
    with transaccion() as conn:
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS archivos (id INTEGER PRIMARY KEY AUTOINCREMENT, de TEXT NOT NULL CHECK (de IN {DE}), ref_id INTEGER NOT NULL, "
            "nombre TEXT NOT NULL, archivo TEXT NOT NULL UNIQUE, tipo TEXT NOT NULL, creado_por TEXT, created_at TEXT NOT NULL)")
        conn.execute("CREATE INDEX IF NOT EXISTS ix_archivos_de ON archivos(de, ref_id)")


def _firma(crudo):
    """El tipo sale del contenido, no del nombre."""
    if crudo.lstrip(b"\xef\xbb\xbf \r\n\t").startswith((b"<?xml", b"<Invoice", b"<CreditNote")):
        return None, "xml", "application/xml"
    return next((f for f in _FIRMAS if crudo.startswith(f[0])), None)


def guardar(de, ref_id, nombre, crudo, quien):
    if not crudo or len(crudo) > MAX_DOCUMENTO:
        raise DatoInvalido("archivo", "Elige un archivo de hasta 10 MB.")
    firma = _firma(crudo)
    if not firma:
        raise DatoInvalido("archivo", "Sube un PDF, JPG, PNG o XML.")
    en_disco = f"{uuid.uuid4().hex}.{firma[1]}"
    base = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", texto(nombre, 120)) or "archivo"
    (_carpeta() / en_disco).write_bytes(crudo)
    with transaccion() as conn:
        return conn.execute(
            "INSERT INTO archivos (de, ref_id, nombre, archivo, tipo, creado_por, created_at) VALUES (?,?,?,?,?,?,?)",
            (de, ref_id, f"{base}.{firma[1]}", en_disco, firma[2], quien, ahora())).lastrowid


def de(tipo):
    """{ref_id: [archivos]} en una sola consulta."""
    res = {}
    for a in consultar("SELECT id, ref_id, nombre, tipo FROM archivos WHERE de=? ORDER BY id", (tipo,)):
        res.setdefault(a.pop("ref_id"), []).append(a)
    return res


def ruta(fila):
    return _carpeta() / fila["archivo"]


def leer(archivo_id):
    """(contenido, nombre seguro para la cabecera, tipo), o None."""
    filas = consultar("SELECT * FROM archivos WHERE id=?", (archivo_id,))
    if not filas or not ruta(filas[0]).is_file():
        return None
    a = filas[0]
    return ruta(a).read_bytes(), re.sub(r"[^\w .-]", "", a["nombre"], flags=re.ASCII) or "archivo", a["tipo"]


def quitar(archivo_id=None, tipo=None, ref_id=None):
    filas = consultar("SELECT * FROM archivos WHERE id=? OR (de=? AND ref_id=?)", (archivo_id, tipo, ref_id))
    for a in filas:
        with transaccion() as conn:
            conn.execute("DELETE FROM archivos WHERE id=?", (a["id"],))
        ruta(a).unlink(missing_ok=True)
    return len(filas)
