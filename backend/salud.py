"""Salud del sistema: la página, los datos y las comunicaciones, en una sola pantalla.

Solo mira. No envía correos, no emite comprobantes y no corrige registros: dice qué pasa y dónde se arregla.
Una revisión que falla no tumba a las demás, y ninguna muestra claves.
"""
import base64
import json
import logging
import os
import shutil
import sqlite3
import ssl
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

import archivos
import cobranza_db as cob
import comprobantes as comp
import correo
import cuentas_db as cdb
import ecosistema
import gastos
import moodle_service

log = logging.getLogger(__name__)
RESPALDOS = Path(os.environ.get("BACKUP_DIR") or "/var/backups/kdbweb")
_FRESCO, _ESPERA, MAX_FILAS = 300, 20, 30
_guardado, _candado = {}, threading.Lock()
_ARRANQUE = time.time()


def _t(titulo, estado, resumen, medidas=(), nota="", ir=None):
    """estado: ok | aviso | error | sin_datos"""
    return {"titulo": titulo, "estado": estado, "resumen": resumen, "medidas": [list(m) for m in medidas], "nota": nota, "ir": ir}


def _hace(segundos):
    m = int(segundos // 60)
    return "hace un momento" if m < 2 else f"hace {m} min" if m < 120 else f"hace {m // 60} horas" if m < 2880 else f"hace {m // 1440} días"


def _mb(n):
    return f"{n / 1048576:,.1f} MB" if n < 1073741824 else f"{n / 1073741824:,.1f} GB"


# ── Página ───────────────────────────────────────────────────────────────────

_PAGINAS = (("", "Portada"), ("academia.html", "Cursos"), ("ingresar.html", "Ingresar"), ("registro.html", "Crear cuenta"), ("cuenta.html", "Mi perfil"), ("admin/", "Panel"))


def _sitio():
    lentas, malas, total = [], [], 0
    for ruta, nombre in _PAGINAS:
        t0 = time.perf_counter()
        try:
            r = requests.get(f"{correo.SITIO}/{ruta}", timeout=6)
            bien = r.status_code == 200 and len(r.content) > 500
        except requests.RequestException:
            bien = False
        segundos = time.perf_counter() - t0
        total += segundos
        if not bien:
            malas.append(nombre)
        elif segundos > 3:
            lentas.append(nombre)
    estado = "error" if malas else "aviso" if lentas else "ok"
    nota = f"No abren: {', '.join(malas)}." if malas else f"Tardan: {', '.join(lentas)}." if lentas else ""
    return _t("Página web", estado, "Con fallas" if malas else "En línea", [("Páginas revisadas", len(_PAGINAS)), ("Respuesta media", f"{total / len(_PAGINAS) * 1000:.0f} ms")], nota)


def _vence(host):
    with socket.create_connection((host, 443), timeout=6) as s, ssl.create_default_context().wrap_socket(s, server_hostname=host) as c:
        return ssl.cert_time_to_seconds(c.getpeercert()["notAfter"])


def _certificados():
    medidas, peor = [], 999
    for url in (correo.SITIO, moodle_service.MOODLE_BASE_URL):
        host = urlsplit(url).hostname
        dias = int((_vence(host) - time.time()) // 86400)
        peor = min(peor, dias)
        medidas.append((host, f"{dias} días"))
    return _t("Conexión segura", "error" if peor < 7 else "aviso" if peor < 20 else "ok", "Certificados vigentes" if peor >= 20 else "Un certificado está por vencer", medidas,
              "" if peor >= 20 else "Se renuevan solos 30 días antes: si no pasó, hay que revisar el servidor.")


def _servidor():
    from db import DB_PATH

    d = shutil.disk_usage(DB_PATH.parent)
    pct = round(100 * d.used / d.total)
    medidas, estado = [("Disco", f"{pct} % de {_mb(d.total)}")], "error" if pct >= 95 else "aviso" if pct >= 85 else "ok"
    try:
        m = {x.split(":")[0]: int(x.split()[1]) * 1024 for x in Path("/proc/meminfo").read_text().splitlines()}
        medidas.append(("Memoria libre", f"{_mb(m['MemAvailable'])} de {_mb(m['MemTotal'])}"))
        estado = "aviso" if m["MemAvailable"] < 40 * 1048576 and estado == "ok" else estado
    except (OSError, KeyError, ValueError, IndexError):
        pass
    medidas.append(("Último reinicio", _hace(time.time() - _ARRANQUE)))
    return _t("Servidor", estado, "En marcha" if estado == "ok" else "Le queda poco espacio", medidas)


def _moodle():
    if not ecosistema.ingreso_unico():
        return _t("Moodle", "error", "Sin conectar", nota="Falta el secreto que une la web con el Moodle.")
    uno = cob.consultar("SELECT moodle_user_id u FROM personas WHERE moodle_user_id IS NOT NULL LIMIT 1")
    t0 = time.perf_counter()
    bien = ecosistema.refrescar([f["u"] for f in uno], 0, 8)
    ms = (time.perf_counter() - t0) * 1000
    pendientes = cob.consultar("SELECT COUNT(*) n FROM personas WHERE moodle_pendiente=1")[0]["n"]
    fallas = cob.consultar("SELECT COUNT(*) n FROM orders WHERE COALESCE(matricula_error,'')<>''")[0]["n"]
    nota = "" if bien and not pendientes and not fallas else "El Moodle no respondió: se muestran los últimos datos leídos." if not bien else "Hay datos por llevar al Moodle: se reintenta solo."
    return _t("Moodle", "error" if not bien else "aviso" if pendientes or fallas else "ok", "Conectado" if bien else "No responde",
              [("Respuesta", f"{ms:.0f} ms"), ("Perfiles por llevar", pendientes), ("Matrículas con error", fallas)], nota, "inicio" if fallas else None)


def _imagenes():
    import boto3
    from s3_service import _get_bucket_config

    bucket, region, prefijo, _ = _get_bucket_config()
    boto3.client("s3", region_name=region or None).list_objects_v2(Bucket=bucket, Prefix=prefijo, MaxKeys=1)
    return _t("Imágenes y constancias", "ok", "Disponible", [("Almacén", "Amazon S3")])


# ── Datos ────────────────────────────────────────────────────────────────────

def _base():
    from db import DB_PATH, get_conn

    conn = get_conn()
    try:
        sana = conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    finally:
        conn.close()
    n = cob.consultar("SELECT (SELECT COUNT(*) FROM personas) p, (SELECT COUNT(*) FROM orders) o, (SELECT COUNT(*) FROM gastos) g")[0]
    return _t("Base de datos", "ok" if sana else "error", "Sin daños" if sana else "La base tiene daños",
              [("Tamaño", _mb(DB_PATH.stat().st_size)), ("Alumnos", n["p"]), ("Pedidos", n["o"]), ("Gastos", n["g"])], "" if sana else "No sigas registrando: hay que recuperar la última copia.")


def _respaldo():
    copias = sorted(RESPALDOS.glob("subscriptions-*.db"), key=lambda p: p.stat().st_mtime)
    documentos = sorted(RESPALDOS.glob("documentos-*.tar.gz"), key=lambda p: p.stat().st_mtime)
    if not copias:
        return _t("Copias de seguridad", "error", "No hay copias", nota="La copia diaria no está funcionando.")
    horas = (time.time() - copias[-1].stat().st_mtime) / 3600
    filas = sqlite3.connect(f"file:{copias[-1]}?mode=ro", uri=True)
    try:
        pedidos = filas.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    finally:
        filas.close()
    medidas = [("Última de los datos", _hace(horas * 3600)), ("Pedidos en la copia", pedidos), ("Guardadas", len(copias)),
               ("Última de documentos", _hace(time.time() - documentos[-1].stat().st_mtime) if documentos else "Ninguna")]
    estado = "error" if horas > 50 else "aviso" if horas > 27 or not documentos else "ok"
    return _t("Copias de seguridad", estado, "Al día" if estado == "ok" else "Atrasadas", medidas,
              "Se guardan en el mismo servidor. Conviene bajar una a otro lugar cada cierto tiempo.")


def _revisiones():
    """Registros a los que les falta un dato que los une con otra parte del sistema."""
    nombre = "p.nombres || ' ' || p.apellidos"
    res = []

    def revisar(titulo, porque, ir, filas):
        res.append({"titulo": titulo, "porque": porque, "ir": ir, "total": len(filas), "filas": filas[:MAX_FILAS]})

    q = cob.consultar
    revisar("Pagos sin fecha", "No entran a ningún mes de contabilidad.", "contabilidad",
            [{"texto": f["alumno"], "detalle": f"{f['curso']}, S/ {f['monto'] / 100:.2f}", "pedido": f["order_id"]} for f in cob.sin_fecha()])
    revisar("Transferencias sin N.º de operación", "Sin él, el banco no puede proponer su cruce.", "cobranzas", q(
        f"SELECT {nombre} texto, 'S/ ' || printf('%.2f', pg.monto/100.0) detalle, pg.order_id pedido FROM pagos pg JOIN orders o ON o.id=pg.order_id JOIN personas p ON p.id=o.persona_id "
        "WHERE pg.estado='confirmado' AND pg.medio IN ('transferencia','deposito') AND COALESCE(pg.operacion,'')='' AND pg.id NOT IN (SELECT pago_id FROM conciliaciones) ORDER BY pg.id DESC"))
    revisar("Pedidos pagados cuyos pagos no suman el total", "El estado y el dinero registrado no coinciden.", "cobranzas", q(
        f"SELECT {nombre} texto, o.course_title detalle, o.id pedido FROM orders o JOIN personas p ON p.id=o.persona_id WHERE o.status='paid' AND o.amount>0 "
        "AND ABS((SELECT COALESCE(SUM(monto),0) FROM pagos WHERE order_id=o.id AND estado='confirmado') - ROUND(o.amount*100)) > 0"))
    revisar("Pedidos sin perfil de alumno", "No aparecen en Alumnos ni en su cuenta.", "cobranzas", q(
        "SELECT student_name texto, course_title detalle FROM orders WHERE persona_id IS NULL OR persona_id NOT IN (SELECT id FROM personas)"))
    revisar("Facturas pedidas con un RUC que no es válido", "SUNAT las rechazaría.", "cobranzas", [
        {"texto": f["student_name"], "detalle": f"RUC {f['taxpayer_id'] or 'vacío'}", "pedido": f["id"]} for f in q(
            "SELECT id, student_name, taxpayer_id FROM orders WHERE comprobante_type='factura' AND amount>0") if not cdb.ruc_valido(f["taxpayer_id"])])
    revisar("Alumnos sin usuario del Moodle", "No pueden abrir un curso. Se crea solo cuando confirman su correo.", "alumnos", q(
        f"SELECT {nombre} texto, p.email detalle, p.id persona FROM personas p WHERE p.moodle_user_id IS NULL AND p.estado='activo'"))
    revisar("Nombres por confirmar", "Se separaron en nombres y apellidos al traerlos. El comprobante sale con ese nombre.", "alumnos", q(
        f"SELECT {nombre} texto, p.email detalle, p.id persona FROM personas p WHERE p.nombre_por_revisar=1"))
    revisar("Gastos con sustento incompleto", "El contador va a pedir el número, el RUC o el archivo.", "gastos", [
        {"texto": g["concepto"], "detalle": ", ".join(g["observaciones"]), "gasto": g["id"]} for g in gastos.listar() if g["observaciones"]])
    revisar("Gastos pagados sin N.º de operación", "Sin él, el banco no puede proponer su cruce.", "gastos", [
        {"texto": g["concepto"], "detalle": g["proveedor"] or "", "gasto": g["id"]} for g in gastos.listar()
        if g["pago_id"] and g["medio"] != "efectivo" and not g["operacion"] and not g["movimiento_id"]])
    revisar("Cruces del banco que ya no suman", "Alguien cambió un monto después de cruzarlo.", "bancos", q(
        "SELECT m.descripcion texto, m.fecha detalle FROM movimientos_banco m JOIN (SELECT movimiento_id, SUM(pg.monto) t FROM conciliaciones x JOIN pagos pg ON pg.id=x.pago_id GROUP BY movimiento_id) s "
        "ON s.movimiento_id=m.id WHERE s.t<>m.monto UNION ALL SELECT m.descripcion, m.fecha FROM movimientos_banco m JOIN conciliaciones_gasto x ON x.movimiento_id=m.id "
        "JOIN pagos_gasto pg ON pg.id=x.pago_id WHERE pg.monto<>-m.monto"))
    revisar("Documentos que faltan en el servidor", "Están registrados, pero el archivo no está.", "gastos", [
        {"texto": a["nombre"], "detalle": ""} for a in q("SELECT nombre, archivo FROM archivos UNION ALL SELECT titulo, archivo FROM persona_documentos") if not archivos.ruta(a).is_file()])
    return [r for r in res if r["total"]], len(res)


# ── Comunicaciones ───────────────────────────────────────────────────────────

def _correo():
    if not correo.activo():
        return _t("Correo de salida", "error", "Apagado", nota="Nadie recibe confirmaciones, accesos ni comprobantes.")
    with correo.conectar() as s:
        s.noop()  # entra con la cuenta y sale: no envía nada
    return _t("Correo de salida", "ok", "Conectado", [("Servidor", os.environ.get("SMTP_HOST", "")), ("Sale como", os.environ.get("ACADEMIA_MAIL_FROM") or os.environ.get("MAIL_FROM") or "")],
              "Comprueba que la cuenta puede entrar. Que llegue a la bandeja de cada persona depende de su correo.")


def _envios():
    desde = (datetime.utcnow() - timedelta(days=30)).isoformat()
    n = cob.consultar("SELECT COUNT(*) t, COALESCE(SUM(enviado),0) bien, MAX(created_at) ultimo, MIN(created_at) primero FROM correos WHERE created_at > ?", (desde,))[0]
    malos = n["t"] - n["bien"]
    if not n["t"]:
        return _t("Envíos de 30 días", "sin_datos", "Todavía no hay envíos", nota="El registro empezó con esta versión: los correos anteriores no quedaron anotados.")
    return _t("Envíos de 30 días", "aviso" if malos else "ok", "Con fallas" if malos else "Sin fallas", [("Aceptados por el servidor", n["bien"]), ("Con error", malos), ("Último", n["ultimo"][:10])])


def _mensajes():
    n = cob.consultar("SELECT (SELECT COUNT(*) FROM contact_messages WHERE created_at > ?) c, (SELECT COUNT(*) FROM subscriptions) s, "
                      "(SELECT COUNT(*) FROM personas WHERE email_verificado_at IS NULL AND estado='activo') v", ((datetime.utcnow() - timedelta(days=30)).isoformat(),))[0]
    return _t("Mensajes y suscriptores", "ok", "Recibiendo", [("Mensajes de contacto en 30 días", n["c"]), ("Suscriptores", n["s"]), ("Alumnos sin confirmar su correo", n["v"])], ir="contacto")


def _vence_token(token):
    """El vencimiento va escrito en el propio token: se lee aquí, sin consultar a nadie."""
    try:
        cuerpo = token.split(".")[1]
        exp = json.loads(base64.urlsafe_b64decode(cuerpo + "=" * (-len(cuerpo) % 4))).get("exp")
        return int(exp) if exp else None
    except (IndexError, ValueError, TypeError, AttributeError):
        return None


def _sunat():
    atascados = cob.consultar("SELECT COUNT(*) n FROM comprobantes WHERE modo='real' AND estado IN ('enviando','por_verificar','rechazado')")[0]["n"]
    mes = cob.hoy()[:7]
    n = {f["origen"]: f["n"] for f in cob.consultar("SELECT origen, COUNT(*) n FROM comprobantes WHERE modo='real' AND estado='emitido' AND fecha_emision LIKE ? GROUP BY origen", (f"{mes}%",))}
    medidas = [("Por la plataforma este mes", n.get("plataforma", 0)), ("Con Clave SOL este mes", n.get("sol", 0)), ("Sin respuesta de SUNAT", atascados)]
    if comp.modo() != "real":
        return _t("Comprobantes a SUNAT", "aviso", "La plataforma emite de prueba", medidas, "Mientras tanto emite en el portal de SUNAT con tu Clave SOL y trae el XML a Comprobantes.", "comprobantes")
    dias = None
    if _vence_token(os.environ.get("APISPERU_TOKEN", "")):
        dias = int((_vence_token(os.environ["APISPERU_TOKEN"]) - time.time()) // 86400)
        medidas.append(("La clave de APISPERU vence en", f"{dias} días"))
    return _t("Comprobantes a SUNAT", "error" if dias is not None and dias < 0 else "aviso" if atascados or (dias is not None and dias < 30) else "ok", "Emitiendo", medidas, ir="comprobantes")


# ── Todo junto ───────────────────────────────────────────────────────────────

_GRUPOS = (("Página", (("Página web", _sitio), ("Conexión segura", _certificados), ("Servidor", _servidor), ("Moodle", _moodle), ("Imágenes y constancias", _imagenes))),
           ("Datos", (("Base de datos", _base), ("Copias de seguridad", _respaldo))),
           ("Comunicaciones", (("Correo de salida", _correo), ("Envíos de 30 días", _envios), ("Comprobantes a SUNAT", _sunat), ("Mensajes y suscriptores", _mensajes))))


def _seguro(titulo, fn):
    try:
        return fn()
    except Exception as exc:  # pylint: disable=broad-except
        log.warning("Salud, %s: %s", titulo, exc)
        return _t(titulo, "error", "No responde", nota=f"No se pudo revisar ({type(exc).__name__}).")


def revisar(otra_vez=False):
    with _candado:
        if not otra_vez and _guardado and time.time() - _guardado["momento"] < _FRESCO:
            return _guardado
    fondo = ThreadPoolExecutor(max_workers=6)
    tareas = [(grupo, titulo, fondo.submit(_seguro, titulo, fn)) for grupo, lista in _GRUPOS for titulo, fn in lista]
    fin, grupos = time.time() + _ESPERA, {}
    for grupo, titulo, tarea in tareas:
        try:
            tarjeta = tarea.result(max(0.1, fin - time.time()))
        except Exception:  # pylint: disable=broad-except
            tarjeta = _t(titulo, "error", "No responde", nota="Tardó demasiado.")
        grupos.setdefault(grupo, []).append(tarjeta)
    fondo.shutdown(wait=False)
    res = {"momento": time.time(), "hora": datetime.now(timezone(timedelta(hours=-5))).strftime("%H:%M"), "grupos": [{"nombre": g, "tarjetas": t} for g, t in grupos.items()]}
    with _candado:
        _guardado.clear()
        _guardado.update(res)
    return res


def completo(otra_vez=False):
    """Los servicios se recuerdan 5 minutos; los registros y los correos se leen siempre al momento."""
    revisiones, total = _revisiones()
    return {**revisar(otra_vez), "revisiones": revisiones, "revisadas": total,
            "correos": cob.consultar("SELECT para, asunto, enviado, error, created_at FROM correos ORDER BY id DESC LIMIT 60"),
            "bitacora": cob.consultar("SELECT quien, accion, detalle, created_at FROM bitacora ORDER BY id DESC LIMIT 60")}
