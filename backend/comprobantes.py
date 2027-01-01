"""Boletas, facturas y notas de crédito: borrador, emisión y representación impresa.

Dos lugares donde se emite, y conviven (`origen`):
- plataforma: por APISPERU, series B001 y F001. El número lo pone la plataforma.
- sol: una persona lo emite en el portal de SUNAT con la Clave SOL y aquí se trae su XML (o su número).
  La Clave SOL nunca pasa por este sistema.

Dos modos de la plataforma, según el servidor:
- simulado (por defecto): recorre todo el flujo y arma el XML sin salir de aquí. Numeración aparte,
  marca «SIN VALOR TRIBUTARIO» y nunca se envía al alumno.
- real: solo con SUNAT_MODO=real y APISPERU_TOKEN del mismo RUC. Emite a SUNAT.

Nada se emite solo: siempre hay un borrador que alguien revisa.
"""
import io
import json
import os
import re
import sqlite3
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

import requests

import archivos
import ubl
from cobranza_db import _VIGENTES, anotar, centimos, consultar, emisor, fecha_valida, hoy, transaccion
from cuentas_db import DatoInvalido, _sin_tildes, ahora, ruc_valido, texto, validar_email

API = "https://facturacion.apisperu.com/api/v1"
TIPO_SUNAT = {"factura": "01", "boleta": "03", "nota_credito": "07"}
NOMBRES = {"factura": "Factura electrónica", "boleta": "Boleta de venta electrónica", "nota_credito": "Nota de crédito electrónica"}
SERIES = {"factura": "F001", "boleta": "B001"}
SERIES_NC = {"factura": "FC01", "boleta": "BC01"}
# Catálogo 09 de SUNAT, los que aplican a cursos. True = anula el total
MOTIVOS_NC = {
    "01": ("Anulación de la operación", True), "02": ("Anulación por error en el RUC", True),
    "06": ("Devolución total", True), "04": ("Descuento global", False), "09": ("Disminución en el valor", False),
}
_DOC_SUNAT = {"DNI": "1", "CE": "4", "RUC": "6", "PASAPORTE": "7"}
LIMITE = 70000  # S/ 700: boleta con DNI obligatorio y posible detracción en facturas


def modo():
    real = os.environ.get("SUNAT_MODO", "").strip().lower() == "real" and os.environ.get("APISPERU_TOKEN", "").strip()
    return "real" if real else "simulado"


def desglosar(total, tasa):
    """(base, IGV) de un precio final en céntimos."""
    base = int((Decimal(total) * 100 / (100 + tasa)).quantize(Decimal(1), ROUND_HALF_UP))
    return base, total - base


def soles(centavos):
    return f"{centavos / 100:,.2f}"


def numero(c):
    return f"{c['serie']}-{c['correlativo']:08d}" if c.get("correlativo") else ""


# ── Consulta ─────────────────────────────────────────────────────────────────

def ver(comprobante_id):
    filas = consultar("SELECT * FROM comprobantes WHERE id=?", (comprobante_id,))
    if not filas:
        raise DatoInvalido("", "El comprobante no existe.")
    c = filas[0]
    c["lineas"] = consultar("SELECT * FROM comprobante_lineas WHERE comprobante_id=? ORDER BY id", (comprobante_id,))
    c["ref"] = consultar("SELECT * FROM comprobantes WHERE id=?", (c["ref_id"],))[0] if c["ref_id"] else None
    c["numero"] = numero(c)
    return c


def listar():
    filas = consultar(
        """
        SELECT c.id, c.modo, c.origen, c.tipo, c.serie, c.correlativo, c.estado, c.fecha_emision, c.xml IS NOT NULL AS tiene_xml, c.cliente_tipo_doc, c.cliente_doc, c.cliente_nombre,
               c.cliente_email, c.total, c.base, c.igv, c.forma_pago, c.vence_at, c.motivo, c.respuesta, c.enviado_at, c.created_at, c.ref_id,
               r.serie AS ref_serie, r.correlativo AS ref_correlativo,
               (SELECT GROUP_CONCAT(descripcion, '; ') FROM comprobante_lineas WHERE comprobante_id=c.id) AS detalle,
               (SELECT COALESCE(SUM(total),0) FROM comprobantes n WHERE n.ref_id=c.id AND n.estado='emitido') AS acreditado
        FROM comprobantes c LEFT JOIN comprobantes r ON r.id=c.ref_id
        ORDER BY c.estado='borrador' DESC, c.fecha_emision DESC, c.id DESC
        """
    )
    adjuntos, cobros = archivos.de("comprobante"), _cobros()
    for c in filas:
        c["numero"] = numero(c)
        c["ref_numero"] = numero({"serie": c.pop("ref_serie"), "correlativo": c.pop("ref_correlativo")})
        c["archivos"] = adjuntos.get(c["id"], [])
        vigente = c["estado"] == "emitido" and c["tipo"] != "nota_credito" and c["acreditado"] < c["total"]
        c["cobro"] = _estado_cobro(c, cobros.get(c["id"])) if vigente else ""
    return filas


# Dónde está el dinero de cada comprobante. La meta es que «sin_deposito» quede en cero
COBROS = {"en_banco": "En el banco", "efectivo": "En efectivo", "por_cobrar": "Por cobrar", "sin_fecha": "Falta la fecha del pago",
          "sin_deposito": "No aparece en el banco", "sin_estado": "Falta cargar ese mes del banco"}


def _cobros():
    meses = {f["m"] for f in consultar("SELECT DISTINCT substr(fecha,1,7) m FROM movimientos_banco")}
    res = {}
    for p in consultar(
        "SELECT DISTINCT l.comprobante_id, pg.id, pg.monto, pg.fecha, pg.medio, x.movimiento_id FROM comprobante_lineas l "
        "JOIN pagos pg ON pg.order_id=l.order_id AND pg.estado='confirmado' LEFT JOIN conciliaciones x ON x.pago_id=pg.id"
    ):
        res.setdefault(p["comprobante_id"], []).append({**p, "con_estado": (p["fecha"] or "")[:7] in meses})
    return res


def _estado_cobro(c, pagos):
    if sum(p["monto"] for p in pagos or []) < c["total"] - c["acreditado"]:
        return "por_cobrar"
    falta = [p for p in pagos if not p["movimiento_id"] and p["medio"] != "efectivo"]
    if not falta:
        return "en_banco" if any(p["movimiento_id"] for p in pagos) else "efectivo"
    if any(not p["fecha"] for p in falta):
        return "sin_fecha"
    return "sin_deposito" if all(p["con_estado"] for p in falta) else "sin_estado"


# ── Borradores ───────────────────────────────────────────────────────────────

def _cliente(tipo, datos):
    doc, nombre = str(datos.get("cliente_doc") or "").strip().upper(), texto(datos.get("cliente_nombre"), 200)
    if not nombre:
        raise DatoInvalido("cliente_nombre", "Escribe el nombre o la razón social.")
    if tipo == "factura":
        if not ruc_valido(doc):
            raise DatoInvalido("cliente_doc", "El RUC no es válido.")
        return "RUC", doc, nombre
    tipo_doc = str(datos.get("cliente_tipo_doc") or "DNI").upper()
    if tipo_doc not in ("DNI", "CE", "PASAPORTE"):
        raise DatoInvalido("cliente_tipo_doc", "Elige el documento.")
    if (tipo_doc == "DNI" and not (doc.isdigit() and len(doc) == 8)) or not 6 <= len(doc) <= 15:
        raise DatoInvalido("cliente_doc", "Revisa el número de documento.")
    return tipo_doc, doc, nombre


def crear_borrador(datos, quien, editar=None):
    """Uno o varios pedidos en un solo comprobante (una empresa puede pagar a varios alumnos), o una venta sin pedido.

    Con `editar` cambia ese borrador en lugar de crear otro. `detalles` ({pedido: texto}) cambia lo que dice cada línea.
    """
    tipo = datos.get("tipo")
    if tipo not in SERIES:
        raise DatoInvalido("tipo", "Elige boleta o factura.")
    ids = list(dict.fromkeys(int(i) for i in datos.get("pedidos") or []))
    concepto, monto = texto(datos.get("concepto"), 250), None
    if not ids:
        if not concepto:
            raise DatoInvalido("concepto", "Escribe qué se vende, o elige un pedido.")
        monto = centimos(datos.get("monto"))
        if monto <= 0:
            raise DatoInvalido("monto", "Escribe un monto mayor que cero.")
    tipo_doc, doc, nombre = _cliente(tipo, datos)
    email = validar_email(datos["cliente_email"]) if datos.get("cliente_email") else None
    credito = tipo == "factura" and datos.get("forma_pago") == "credito"
    vence = fecha_valida(datos.get("vence_at"), "vence_at") if credito else None
    if credito and vence <= hoy():
        raise DatoInvalido("vence_at", "El vencimiento va después de hoy.")
    tasa = emisor()["tasa_igv"]
    marcas = ",".join("?" * len(ids))
    detalles = datos.get("detalles") if isinstance(datos.get("detalles"), dict) else {}
    with transaccion() as conn:
        if editar:
            previo = conn.execute("SELECT estado, tipo, correlativo FROM comprobantes WHERE id=?", (editar,)).fetchone()
            if not previo or previo["estado"] != "borrador" or previo["correlativo"] or previo["tipo"] == "nota_credito":
                raise DatoInvalido("", "Solo se edita un borrador. Lo emitido se corrige con una nota de crédito.")
        pedidos = conn.execute(
            f"SELECT o.*, p.nombres || ' ' || p.apellidos AS alumno FROM orders o JOIN personas p ON p.id=o.persona_id WHERE o.id IN ({marcas}) ORDER BY o.id", ids
        ).fetchall()
        if len(pedidos) != len(ids) or any(o["amount"] <= 0 for o in pedidos):
            raise DatoInvalido("", "Uno de los pedidos no existe o no tiene costo.")
        ocupado = conn.execute(f"SELECT order_id FROM ({_VIGENTES}) WHERE order_id IN ({marcas}) AND id IS NOT ?", (*ids, editar)).fetchone()
        if ocupado:
            raise DatoInvalido("", f"El pedido ORD-{ocupado['order_id']:04d} ya tiene un comprobante o un borrador.")
        for o in pedidos:
            if o["comprobante_number"]:  # hecho por fuera: emitir otro duplicaría la venta
                raise DatoInvalido("", f"El pedido ORD-{o['id']:04d} ya tiene el comprobante {o['comprobante_number']}.")
        empresa_id = None
        if tipo == "factura":
            conn.execute(
                "INSERT OR IGNORE INTO empresas (ruc, razon_social, direccion, email_facturacion, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (doc, nombre, texto(datos.get("cliente_direccion"), 200) or None, email, ahora(), ahora()),
            )
            # Lo que se escribió aquí completa su ficha, sin cambiar lo que ya tenía
            conn.execute(
                "UPDATE empresas SET razon_social=CASE WHEN razon_social LIKE 'RUC %' THEN ? ELSE razon_social END, direccion=COALESCE(direccion, ?), "
                "email_facturacion=COALESCE(email_facturacion, ?), updated_at=? WHERE ruc=?", (nombre, texto(datos.get("cliente_direccion"), 200) or None, email, ahora(), doc))
            empresa_id = conn.execute("SELECT id FROM empresas WHERE ruc=?", (doc,)).fetchone()["id"]
            conn.execute(f"UPDATE orders SET empresa_id=? WHERE id IN ({marcas})", (empresa_id, *ids))
        lineas = [] if ids else [(None, concepto, monto, *desglosar(monto, tasa))]
        for o in pedidos:
            total = centimos(o["amount"])
            detalle = f"Curso: {o['course_title']}" + (f" - {o['alumno'].strip()}" if tipo == "factura" else "")
            detalle = texto(detalles.get(str(o["id"])), 250) or detalle
            lineas.append((o["id"], detalle[:250], total, *desglosar(total, tasa)))
        personas = {o["persona_id"] for o in pedidos}
        if tipo == "boleta" and len(personas) == 1 and _sin_tildes(pedidos[0]["alumno"]) == _sin_tildes(nombre):
            conn.execute("UPDATE OR IGNORE personas SET tipo_doc=?, num_doc=? WHERE id=? AND num_doc IS NULL", (tipo_doc, doc, pedidos[0]["persona_id"]))
        return _guardar(conn, {
            "tipo": tipo, "cliente_tipo_doc": tipo_doc, "cliente_doc": doc, "cliente_nombre": nombre,
            "cliente_direccion": texto(datos.get("cliente_direccion"), 200) or None, "cliente_email": email,
            "empresa_id": empresa_id, "persona_id": personas.pop() if len(personas) == 1 else None, "tasa_igv": tasa,
            "forma_pago": "credito" if credito else "contado", "vence_at": vence,
            "orden_compra": texto(datos.get("orden_compra"), 20) or None if tipo == "factura" else None, "creado_por": quien,
        }, lineas, editar)


def _guardar(conn, campos, lineas, editar=None):
    campos.update(total=sum(x[2] for x in lineas), base=sum(x[3] for x in lineas), igv=sum(x[4] for x in lineas), updated_at=ahora())
    if editar:
        conn.execute(f"UPDATE comprobantes SET {', '.join(f'{k}=?' for k in campos)} WHERE id=?", (*campos.values(), editar))
        conn.execute("DELETE FROM comprobante_lineas WHERE comprobante_id=?", (editar,))
        nuevo = editar
    else:
        campos["created_at"] = ahora()
        nuevo = conn.execute(
            f"INSERT INTO comprobantes ({', '.join(campos)}) VALUES ({', '.join('?' * len(campos))})", tuple(campos.values())
        ).lastrowid
    conn.executemany(
        "INSERT INTO comprobante_lineas (comprobante_id, order_id, descripcion, total, base, igv) VALUES (?,?,?,?,?,?)", [(nuevo, *x) for x in lineas]
    )
    return nuevo


def crear_nota(comprobante_id, datos, quien):
    """Lo emitido no se edita: se corrige con una nota con la misma tasa del original."""
    codigo = str(datos.get("motivo_codigo") or "")
    if codigo not in MOTIVOS_NC:
        raise DatoInvalido("motivo_codigo", "Elige el motivo.")
    nombre, total_completo = MOTIVOS_NC[codigo]
    with transaccion() as conn:
        o = conn.execute("SELECT * FROM comprobantes WHERE id=?", (comprobante_id,)).fetchone()
        if not o or o["tipo"] == "nota_credito" or o["estado"] != "emitido":
            raise DatoInvalido("", "Solo se corrige una boleta o factura emitida.")
        if o["modo"] != modo() and o["origen"] != "sol":
            raise DatoInvalido("", "Ese comprobante se emitió en otro modo.")
        usado = conn.execute("SELECT COALESCE(SUM(total),0) t FROM comprobantes WHERE ref_id=?", (comprobante_id,)).fetchone()["t"]
        if total_completo and usado:
            raise DatoInvalido("motivo_codigo", "Ya tiene otra nota de crédito. Usa una disminución por lo que queda.")
        monto = o["total"] if total_completo else centimos(datos.get("monto"))
        if not 0 < monto <= o["total"] - usado:
            raise DatoInvalido("monto", f"Puede ser hasta S/ {soles(o['total'] - usado)}.")
        copia = ("cliente_tipo_doc", "cliente_doc", "cliente_nombre", "cliente_direccion", "cliente_email", "empresa_id", "persona_id", "tasa_igv")
        if total_completo:
            lineas = [tuple(x) for x in conn.execute(
                "SELECT order_id, descripcion, total, base, igv FROM comprobante_lineas WHERE comprobante_id=? ORDER BY id", (comprobante_id,))]
        else:
            lineas = [(None, nombre, monto, *desglosar(monto, o["tasa_igv"]))]
        return _guardar(conn, {
            **{k: o[k] for k in copia}, "tipo": "nota_credito", "ref_id": comprobante_id, "motivo_codigo": codigo,
            "motivo": texto(datos.get("motivo"), 200) or nombre, "creado_por": quien,
        }, lineas)


def descartar(comprobante_id, quien=None):
    """Un borrador, o una prueba con sus notas: así el pedido queda libre para su comprobante válido."""
    c = ver(comprobante_id)
    prueba = c["modo"] == "simulado" and c["origen"] != "sol"
    # Con número real ya tomado no se borra: dejaría un hueco en la serie
    if not prueba and (c["estado"] != "borrador" or c["correlativo"]):
        raise DatoInvalido("", "Solo se descarta un borrador sin número o una prueba.")
    with transaccion() as conn:
        ids = [f["id"] for f in conn.execute("SELECT id FROM comprobantes WHERE ref_id=?", (comprobante_id,))] + [comprobante_id]
        marcas = ",".join("?" * len(ids))
        if conn.execute(f"SELECT 1 FROM comprobantes WHERE id IN ({marcas}) AND modo='real'", ids).fetchone():
            raise DatoInvalido("", "Tiene una nota de crédito válida: no se puede descartar.")
        conn.execute(f"DELETE FROM comprobante_lineas WHERE comprobante_id IN ({marcas})", ids)
        conn.execute(f"DELETE FROM comprobantes WHERE id IN ({marcas})", ids)
        if c["numero"]:
            anotar(conn, quien, "Comprobante de prueba descartado", c["numero"])
    for i in ids:
        archivos.quitar(tipo="comprobante", ref_id=i)


# ── Portal de SUNAT (Clave SOL) ──────────────────────────────────────────────

_DE_PLATAFORMA = {*SERIES.values(), *SERIES_NC.values()}


def _lineas_sol(conn, pedidos, x):
    """Una línea por pedido si sus montos dan el total; sin pedidos, el detalle del documento."""
    if not pedidos:
        return [(None, x["detalle"] or "Venta", x["total"], x["total"] - x["igv"], x["igv"])]
    filas = conn.execute(f"SELECT id, amount, course_title FROM orders WHERE id IN ({','.join('?' * len(pedidos))}) ORDER BY id", pedidos).fetchall()
    suma = sum(centimos(o["amount"]) for o in filas)
    if len(filas) != len(pedidos) or suma != x["total"]:
        raise DatoInvalido("pedidos", f"El comprobante es por S/ {soles(x['total'])} y los pedidos suman S/ {soles(suma)}.")
    ocupado = conn.execute(f"SELECT order_id FROM ({_VIGENTES}) WHERE order_id IN ({','.join('?' * len(pedidos))})", pedidos).fetchone()
    if ocupado:
        raise DatoInvalido("pedidos", f"El pedido ORD-{ocupado['order_id']:04d} ya tiene un comprobante o un borrador.")
    lineas, queda = [], x["igv"]
    for n, o in enumerate(filas):
        total = centimos(o["amount"])
        igv = queda if n == len(filas) - 1 else round(x["igv"] * total / x["total"])
        queda -= igv
        lineas.append((o["id"], f"Curso: {o['course_title']}"[:250], total, total - igv, igv))
    return lineas


def _leer_sol(crudo):
    x = ubl.leer(crudo)
    if x["emisor"]["doc"] != emisor()["ruc"]:
        raise DatoInvalido("archivo", f"Ese XML lo emitió {x['emisor']['nombre'] or x['emisor']['doc']}, no nosotros. Si es una compra, regístrala en Gastos.")
    if x["moneda"] != "PEN":
        raise DatoInvalido("archivo", "Por ahora solo se registran comprobantes en soles.")
    _serie_sol(x["serie"])
    return x


def _serie_sol(serie):
    if serie in _DE_PLATAFORMA:
        raise DatoInvalido("numero", f"{serie} es una serie de la plataforma. Las del portal de SUNAT empiezan con E.")


def _campos_sol(x, crudo):
    texto_xml = crudo.decode("utf-8", "replace") if crudo else None
    return {"modo": "real", "origen": "sol", "estado": "emitido", "serie": x["serie"], "correlativo": x["correlativo"], "fecha_emision": fecha_valida(x["fecha"]),
            "xml": texto_xml, "hash": x.get("hash"), "respuesta": None, "updated_at": ahora()}


def importar_xml(crudo, pedidos, quien):
    """Un comprobante ya emitido en el portal de SUNAT."""
    x, pedidos = _leer_sol(crudo), list(dict.fromkeys(int(i) for i in pedidos or []))
    try:
        with transaccion() as conn:
            ref = None
            if x["tipo"] == "nota_credito":
                partes = re.fullmatch(r"([A-Z0-9]{4})-0*(\d{1,8})", x["modifica"] or "")
                ref = partes and conn.execute("SELECT * FROM comprobantes WHERE modo='real' AND estado='emitido' AND tipo<>'nota_credito' AND serie=? AND correlativo=?",
                                              (partes[1], int(partes[2]))).fetchone()
                if not ref:
                    raise DatoInvalido("archivo", f"Primero registra el comprobante que corrige: {x['modifica'] or 'no lo indica'}.")
                pedidos = []
            cliente = x["cliente"]
            empresa_id = None
            if cliente["tipo_doc"] == "RUC" and ruc_valido(cliente["doc"]):
                conn.execute("INSERT OR IGNORE INTO empresas (ruc, razon_social, created_at, updated_at) VALUES (?,?,?,?)", (cliente["doc"], cliente["nombre"], ahora(), ahora()))
                empresa_id = conn.execute("SELECT id FROM empresas WHERE ruc=?", (cliente["doc"],)).fetchone()["id"]
            lineas = _lineas_sol(conn, pedidos, x)
            personas = {f["persona_id"] for f in conn.execute(f"SELECT persona_id FROM orders WHERE id IN ({','.join('?' * len(pedidos))})", pedidos)}
            nuevo = _guardar(conn, {
                **_campos_sol(x, crudo), "tipo": x["tipo"], "cliente_tipo_doc": cliente["tipo_doc"], "cliente_doc": cliente["doc"] or "-",
                "cliente_nombre": cliente["nombre"] or "Sin nombre", "empresa_id": empresa_id, "persona_id": personas.pop() if len(personas) == 1 else ref and ref["persona_id"],
                "tasa_igv": emisor()["tasa_igv"] if x["igv"] else 0, "forma_pago": "credito" if x["credito"] else "contado", "vence_at": x["vence_at"] if x["credito"] else None,
                "ref_id": ref and ref["id"], "motivo_codigo": x["motivo_codigo"] if ref else None, "motivo": x["motivo"] if ref else None, "creado_por": quien,
            }, lineas)
            if empresa_id and pedidos:
                conn.execute(f"UPDATE orders SET empresa_id=? WHERE id IN ({','.join('?' * len(pedidos))})", (empresa_id, *pedidos))
            anotar(conn, quien, "Comprobante de SUNAT registrado", f"{x['numero']}: S/ {soles(x['total'])}")
    except sqlite3.IntegrityError as exc:
        raise DatoInvalido("archivo", f"{x['numero']} ya está registrado.") from exc
    archivos.guardar("comprobante", nuevo, x["numero"], crudo, quien)
    return nuevo


def completar_sol(comprobante_id, datos, crudo, quien):
    """El borrador se emitió en el portal de SUNAT: toma su número del XML o, sin él, el que escribe la persona."""
    c = ver(comprobante_id)
    if c["estado"] != "borrador" or c["correlativo"]:
        raise DatoInvalido("", "Ese comprobante ya no es un borrador.")
    if crudo:
        x = _leer_sol(crudo)
        for clave, nombre, suyo in (("tipo", "tipo", c["tipo"]), ("total", "total", c["total"]), ("doc", "documento del cliente", c["cliente_doc"])):
            if (x["cliente"]["doc"] if clave == "doc" else x[clave]) != suyo:
                raise DatoInvalido("archivo", f"El XML no es de este borrador: no coincide el {nombre}.")
    else:
        partes = re.fullmatch(r"([A-Z0-9]{4})-0*(\d{1,8})", str(datos.get("numero") or "").strip().upper())
        if not partes or not int(partes[2]):
            raise DatoInvalido("numero", "Sube el XML o escribe el número, como E001-25.")
        _serie_sol(partes[1])
        x = {"serie": partes[1], "correlativo": int(partes[2]), "numero": f"{partes[1]}-{int(partes[2])}", "fecha": datos.get("fecha"), "igv": c["igv"]}
        if fecha_valida(x["fecha"]) > hoy():
            raise DatoInvalido("fecha", "La fecha todavía no llega.")
    campos = {**_campos_sol(x, crudo), "igv": x["igv"], "base": c["total"] - x["igv"]}
    try:
        with transaccion() as conn:
            if x["igv"] != c["igv"]:
                queda = x["igv"]
                for n, linea in enumerate(c["lineas"]):
                    igv = queda if n == len(c["lineas"]) - 1 else round(x["igv"] * linea["total"] / c["total"])
                    queda -= igv
                    conn.execute("UPDATE comprobante_lineas SET igv=?, base=? WHERE id=?", (igv, linea["total"] - igv, linea["id"]))
                campos["tasa_igv"] = emisor()["tasa_igv"] if x["igv"] else 0
            if not conn.execute(f"UPDATE comprobantes SET {', '.join(f'{k}=?' for k in campos)} WHERE id=? AND estado='borrador' AND correlativo IS NULL",
                                (*campos.values(), comprobante_id)).rowcount:
                raise DatoInvalido("", "Ese comprobante ya no es un borrador.")
            anotar(conn, quien, "Emitido en SUNAT con Clave SOL", f"{x['numero']}: S/ {soles(c['total'])}")
    except sqlite3.IntegrityError as exc:
        raise DatoInvalido("numero", f"{x['numero']} ya está registrado.") from exc
    if crudo:
        archivos.guardar("comprobante", comprobante_id, x["numero"], crudo, quien)
    return ver(comprobante_id)


def quitar_registro(comprobante_id, quien):
    """Solo borra la copia de aquí de algo emitido en SUNAT. Lo de la plataforma se corrige con nota de crédito."""
    c = ver(comprobante_id)
    if c["origen"] != "sol":
        raise DatoInvalido("", "Lo emitido por la plataforma se corrige con una nota de crédito.")
    with transaccion() as conn:
        if conn.execute("SELECT 1 FROM comprobantes WHERE ref_id=?", (comprobante_id,)).fetchone():
            raise DatoInvalido("", "Tiene una nota de crédito. Quita primero la nota.")
        conn.execute("DELETE FROM comprobante_lineas WHERE comprobante_id=?", (comprobante_id,))
        conn.execute("DELETE FROM comprobantes WHERE id=?", (comprobante_id,))
        anotar(conn, quien, "Registro de comprobante quitado", f"{c['numero']}: S/ {soles(c['total'])}")
    archivos.quitar(tipo="comprobante", ref_id=comprobante_id)


def xml_de(c):
    """El XML tal como lo firmó SUNAT: uno recodificado perdería la firma."""
    original = next((a for a in archivos.de("comprobante").get(c["id"], []) if a["tipo"] == "application/xml"), None) if c["origen"] == "sol" else None
    leido = original and archivos.leer(original["id"])
    return leido[0] if leido else (c["xml"] or "").encode()


# ── Revisión previa y emisión ────────────────────────────────────────────────

def revisar(c, en_modo=None):
    """(errores, avisos) antes de emitir."""
    e, errores, avisos = emisor(), [], []
    if (en_modo or modo()) == "real" and not e["direccion"]:
        errores.append("Falta la dirección fiscal en los datos del emisor.")
    if c["base"] + c["igv"] != c["total"] or sum(x["total"] for x in c["lineas"]) != c["total"]:
        errores.append("Las líneas no suman el total.")
    if c["tipo"] == "factura" and c["total"] > LIMITE:
        avisos.append("Supera S/ 700 y lleva IGV: puede estar sujeta a detracción, que esta factura no informa. Consúltalo con el contador.")
    if c["forma_pago"] == "credito" and (c["vence_at"] or "") <= hoy():
        errores.append("El vencimiento ya pasó. Descarta el borrador y créalo con otra fecha.")
    return errores, avisos


def emitir(comprobante_id, quien=None):
    c, en_modo = ver(comprobante_id), modo()
    if c["estado"] not in ("borrador", "rechazado"):
        raise DatoInvalido("", "Ese comprobante ya se envió." if c["estado"] != "por_verificar" else "No sabemos si SUNAT lo recibió. Usa «Verificar».")
    errores, _ = revisar(c, en_modo)
    if c["ref"] and c["ref"]["modo"] != en_modo:
        errores.append("Corrige un comprobante que ya tiene SUNAT: emite esta nota con Clave SOL.")
    if errores:
        raise DatoInvalido("", " ".join(errores))
    with transaccion() as conn:
        actual = conn.execute("SELECT estado, correlativo, modo FROM comprobantes WHERE id=?", (comprobante_id,)).fetchone()
        if actual["estado"] not in ("borrador", "rechazado") or (actual["correlativo"] and actual["modo"] != en_modo):
            raise DatoInvalido("", "Ese comprobante ya se está enviando.")
        if not actual["correlativo"]:
            serie = SERIES_NC[c["ref"]["tipo"]] if c["tipo"] == "nota_credito" else SERIES[c["tipo"]]
            siguiente = conn.execute(
                "SELECT COALESCE(MAX(correlativo),0)+1 n FROM comprobantes WHERE modo=? AND tipo=? AND serie=?", (en_modo, c["tipo"], serie)
            ).fetchone()["n"]
            conn.execute("UPDATE comprobantes SET modo=?, serie=?, correlativo=? WHERE id=?", (en_modo, serie, siguiente, comprobante_id))
        # El número queda tomado antes de enviar: si se corta, no se repite
        conn.execute("UPDATE comprobantes SET estado='enviando', fecha_emision=?, updated_at=? WHERE id=?", (hoy(), ahora(), comprobante_id))
    c = ver(comprobante_id)
    try:
        r = _enviar_real(c) if en_modo == "real" else _enviar_simulado(c)
    except Exception as exc:  # pylint: disable=broad-except
        r = {"estado": "por_verificar", "respuesta": f"No hubo respuesta clara: {type(exc).__name__}"}
    _guardar_resultado(comprobante_id, r)
    with transaccion() as conn:
        anotar(conn, quien, "Emisión por la plataforma", f"{c['numero']} ({en_modo}): {r['estado']}")
    return ver(comprobante_id)


def _guardar_resultado(comprobante_id, r):
    with transaccion() as conn:
        conn.execute(
            "UPDATE comprobantes SET estado=?, respuesta=?, xml=COALESCE(?, xml), hash=COALESCE(?, hash), updated_at=? WHERE id=?",
            (r["estado"], texto(r.get("respuesta"), 500), r.get("xml") or None, r.get("hash") or None, ahora(), comprobante_id),
        )


def verificar(comprobante_id):
    """Pregunta a SUNAT por un envío sin respuesta. Ante la duda, sigue por verificar."""
    c = ver(comprobante_id)
    if c["estado"] not in ("por_verificar", "enviando"):
        raise DatoInvalido("", "Ese comprobante no está pendiente de verificar.")
    if c["modo"] != "real":
        _guardar_resultado(comprobante_id, _enviar_simulado(c))
        return ver(comprobante_id)
    if modo() != "real":
        raise DatoInvalido("", "La emisión real está apagada en el servidor.")
    r = requests.get(
        f"{API}/invoice/status", headers=_cabeceras(), timeout=25,
        params={"tipo": TIPO_SUNAT[c["tipo"]], "serie": c["serie"], "numero": c["correlativo"], "ruc": emisor()["ruc"]},
    )
    if r.status_code != 200:
        raise DatoInvalido("", f"SUNAT no respondió la consulta ({r.status_code}). Prueba más tarde.")
    datos = r.json()
    codigo = str((datos.get("cdrResponse") or {}).get("code") or ("0" if (datos.get("cdrResponse") or {}).get("code") == 0 else ""))
    if codigo.isdigit():
        _guardar_resultado(comprobante_id, {"estado": "emitido" if _aceptado(codigo) else "rechazado", "respuesta": datos["cdrResponse"].get("description")})
    elif str(datos.get("code") or (datos.get("error") or {}).get("code") or "") == "0127":
        # Respuesta explícita: SUNAT no lo tiene. Se puede reenviar con el mismo número
        _guardar_resultado(comprobante_id, {"estado": "rechazado", "respuesta": "SUNAT no lo tiene. Puedes volver a emitirlo."})
    else:
        raise DatoInvalido("", "SUNAT no dio una respuesta clara. Prueba más tarde.")
    return ver(comprobante_id)


def _aceptado(codigo):
    return int(codigo) == 0 or int(codigo) >= 4000  # ≥ 4000: aceptado con observaciones


def _cabeceras():
    return {"Authorization": f"Bearer {os.environ.get('APISPERU_TOKEN', '').strip()}"}


def carga(c):
    """Documento en el formato de APISPERU."""
    e = emisor()
    v = lambda n: n / 100  # noqa: E731
    datos = {
        "ublVersion": "2.1", "tipoDoc": TIPO_SUNAT[c["tipo"]], "serie": c["serie"], "correlativo": str(c["correlativo"]),
        "fechaEmision": f"{c['fecha_emision']}T00:00:00-05:00", "tipoMoneda": "PEN",
        "client": {"tipoDoc": _DOC_SUNAT[c["cliente_tipo_doc"]], "numDoc": c["cliente_doc"], "rznSocial": c["cliente_nombre"].upper()},
        "company": {"ruc": e["ruc"], "razonSocial": e["razon_social"], "nombreComercial": e["nombre_comercial"], "address": {
            k: e[k] for k in ("direccion", "distrito", "provincia", "departamento")} | {"ubigueo": e["ubigeo"]}},
        "mtoOperGravadas": v(c["base"]), "mtoIGV": v(c["igv"]), "totalImpuestos": v(c["igv"]), "mtoImpVenta": v(c["total"]),
        "details": [{
            "codProducto": f"CURSO-{x['order_id']}" if x["order_id"] else "AJUSTE" if c["tipo"] == "nota_credito" else "SERVICIO", "unidad": "ZZ", "descripcion": x["descripcion"], "cantidad": 1,
            "mtoValorUnitario": v(x["base"]), "mtoValorVenta": v(x["base"]), "mtoBaseIgv": v(x["base"]), "porcentajeIgv": c["tasa_igv"],
            "igv": v(x["igv"]), "tipAfeIgv": 10, "totalImpuestos": v(x["igv"]), "mtoPrecioUnitario": v(x["total"]),
        } for x in c["lineas"]],
        "legends": [{"code": "1000", "value": en_letras(c["total"])}],
    }
    if c["cliente_direccion"]:
        datos["client"]["address"] = {"direccion": c["cliente_direccion"]}
    if c["tipo"] == "nota_credito":
        datos.update(tipDocAfectado=TIPO_SUNAT[c["ref"]["tipo"]], numDocfectado=f"{c['ref']['serie']}-{c['ref']['correlativo']}",
                     codMotivo=c["motivo_codigo"], desMotivo=c["motivo"])
        return datos
    credito = c["forma_pago"] == "credito"
    datos.update(tipoOperacion="0101", valorVenta=v(c["base"]), subTotal=v(c["total"]),
                 formaPago={"moneda": "PEN", "tipo": "Credito", "monto": v(c["total"])} if credito else {"moneda": "PEN", "tipo": "Contado"})
    if credito:
        datos["cuotas"] = [{"moneda": "PEN", "monto": v(c["total"]), "fechaPago": f"{c['vence_at']}T00:00:00-05:00"}]
    if c["orden_compra"]:
        datos["compra"] = c["orden_compra"]
    return datos


def _enviar_real(c):
    ruta = "note" if c["tipo"] == "nota_credito" else "invoice"
    r = requests.post(f"{API}/{ruta}/send", json=carga(c), headers=_cabeceras(), timeout=25)
    if r.status_code in (400, 401, 403, 404, 422):  # APISPERU no llegó a enviarlo
        return {"estado": "rechazado", "respuesta": f"APISPERU {r.status_code}: {r.text[:300]}"}
    r.raise_for_status()
    datos = r.json()
    sunat = datos.get("sunatResponse") or {}
    cdr, error = sunat.get("cdrResponse") or {}, sunat.get("error") or {}
    codigo = str(cdr.get("code") if cdr.get("code") is not None else "").strip()
    base = {"xml": datos.get("xml"), "hash": datos.get("hash")}
    if codigo.isdigit():
        return {**base, "estado": "emitido" if _aceptado(codigo) else "rechazado", "respuesta": cdr.get("description")}
    mensaje = f"{error.get('code', '')} {error.get('message', '')}".strip()
    # 1033: ese número ya está en SUNAT. Hay que preguntar, no reenviar
    rechazo = str(error.get("code") or "").isdigit() and 1000 <= int(error["code"]) < 4000 and int(error["code"]) != 1033
    return {**base, "estado": "rechazado" if rechazo else "por_verificar", "respuesta": mensaje or "SUNAT no dio una respuesta clara."}


def _enviar_simulado(c):
    return {"estado": "emitido", "respuesta": "Simulación: no se envió a SUNAT.", "xml": xml_simulado(c), "hash": "SIMULADO"}


# ── XML de la simulación (UBL 2.1, sin firma) ────────────────────────────────

_CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
_CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"


def xml_simulado(c):
    nota, e = c["tipo"] == "nota_credito", emisor()
    raiz_ns = f"urn:oasis:names:specification:ubl:schema:xsd:{'CreditNote' if nota else 'Invoice'}-2"
    for prefijo, uri in (("", raiz_ns), ("cac", _CAC), ("cbc", _CBC)):
        ET.register_namespace(prefijo, uri)
    raiz = ET.Element(f"{{{raiz_ns}}}{'CreditNote' if nota else 'Invoice'}")
    raiz.append(ET.Comment(" SIMULACION: documento sin firma ni valor tributario "))

    def b(padre, nombre, valor, **atributos):
        ET.SubElement(padre, f"{{{_CBC}}}{nombre}", atributos).text = str(valor)

    def a(padre, *ruta):
        for nombre in ruta:
            padre = ET.SubElement(padre, f"{{{_CAC}}}{nombre}")
        return padre

    def dinero(padre, nombre, monto):
        b(padre, nombre, f"{monto / 100:.2f}", currencyID="PEN")

    def impuesto(padre, base, igv, con_tasa=False):
        t = a(padre, "TaxTotal")
        dinero(t, "TaxAmount", igv)
        s = a(t, "TaxSubtotal")
        dinero(s, "TaxableAmount", base)
        dinero(s, "TaxAmount", igv)
        cat = a(s, "TaxCategory")
        if con_tasa:
            b(cat, "Percent", c["tasa_igv"])
            b(cat, "TaxExemptionReasonCode", 10)
        esquema = a(cat, "TaxScheme")
        for k, v in (("ID", "1000"), ("Name", "IGV"), ("TaxTypeCode", "VAT")):
            b(esquema, k, v)

    b(raiz, "UBLVersionID", "2.1")
    b(raiz, "CustomizationID", "2.0")
    b(raiz, "ID", c["numero"])
    b(raiz, "IssueDate", c["fecha_emision"])
    if not nota:
        b(raiz, "InvoiceTypeCode", TIPO_SUNAT[c["tipo"]], listID="0101")
    b(raiz, "Note", en_letras(c["total"]), languageLocaleID="1000")
    b(raiz, "DocumentCurrencyCode", "PEN")
    if nota:
        d = a(raiz, "DiscrepancyResponse")
        b(d, "ReferenceID", numero(c["ref"]))
        b(d, "ResponseCode", c["motivo_codigo"])
        b(d, "Description", c["motivo"])
        f = a(raiz, "BillingReference", "InvoiceDocumentReference")
        b(f, "ID", numero(c["ref"]))
        b(f, "DocumentTypeCode", TIPO_SUNAT[c["ref"]["tipo"]])
    elif c["orden_compra"]:
        b(a(raiz, "OrderReference"), "ID", c["orden_compra"])
    for etiqueta, tipo_doc, doc, nombre, direccion in (
        ("AccountingSupplierParty", "6", e["ruc"], e["razon_social"], e["direccion"]),
        ("AccountingCustomerParty", _DOC_SUNAT[c["cliente_tipo_doc"]], c["cliente_doc"], c["cliente_nombre"], c["cliente_direccion"]),
    ):
        parte = a(raiz, etiqueta, "Party")
        b(a(parte, "PartyIdentification"), "ID", doc, schemeID=tipo_doc)
        legal = a(parte, "PartyLegalEntity")
        b(legal, "RegistrationName", nombre)
        if direccion:
            b(a(legal, "RegistrationAddress", "AddressLine"), "Line", direccion)
    if not nota:
        p = a(raiz, "PaymentTerms")
        b(p, "ID", "FormaPago")
        b(p, "PaymentMeansID", "Credito" if c["forma_pago"] == "credito" else "Contado")
        if c["forma_pago"] == "credito":
            dinero(p, "Amount", c["total"])
            q = a(raiz, "PaymentTerms")
            b(q, "ID", "FormaPago")
            b(q, "PaymentMeansID", "Cuota001")
            dinero(q, "Amount", c["total"])
            b(q, "PaymentDueDate", c["vence_at"])
    impuesto(raiz, c["base"], c["igv"])
    t = a(raiz, "LegalMonetaryTotal")
    dinero(t, "LineExtensionAmount", c["base"])
    dinero(t, "TaxInclusiveAmount", c["total"])
    dinero(t, "PayableAmount", c["total"])
    for n, x in enumerate(c["lineas"], 1):
        linea = a(raiz, "CreditNoteLine" if nota else "InvoiceLine")
        b(linea, "ID", n)
        b(linea, "CreditedQuantity" if nota else "InvoicedQuantity", 1, unitCode="ZZ")
        dinero(linea, "LineExtensionAmount", x["base"])
        precio = a(linea, "PricingReference", "AlternativeConditionPrice")
        dinero(precio, "PriceAmount", x["total"])
        b(precio, "PriceTypeCode", "01")
        impuesto(linea, x["base"], x["igv"], con_tasa=True)
        b(a(linea, "Item"), "Description", x["descripcion"])
        dinero(a(linea, "Price"), "PriceAmount", x["base"])
    return ET.tostring(raiz, encoding="utf-8", xml_declaration=True).decode()


# ── Monto en letras ──────────────────────────────────────────────────────────

_U = ("", "UN", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE", "DIEZ", "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE",
      "DIECISEIS", "DIECISIETE", "DIECIOCHO", "DIECINUEVE", "VEINTE", "VEINTIUN", "VEINTIDOS", "VEINTITRES", "VEINTICUATRO", "VEINTICINCO",
      "VEINTISEIS", "VEINTISIETE", "VEINTIOCHO", "VEINTINUEVE")
_D = ("", "", "", "TREINTA", "CUARENTA", "CINCUENTA", "SESENTA", "SETENTA", "OCHENTA", "NOVENTA")
_C = ("", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS", "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS")


def _letras(n):
    if n >= 1000000:
        m, r = divmod(n, 1000000)
        return f"{'UN MILLON' if m == 1 else _letras(m) + ' MILLONES'} {_letras(r)}".strip()
    if n >= 1000:
        m, r = divmod(n, 1000)
        return f"{'' if m == 1 else _letras(m) + ' '}MIL {_letras(r)}".strip()
    if n == 100:
        return "CIEN"
    if n > 100:
        return f"{_C[n // 100]} {_letras(n % 100)}".strip()
    if n < 30:
        return _U[n]
    return _D[n // 10] + (f" Y {_U[n % 10]}" if n % 10 else "")


def en_letras(total):
    entero, cent = divmod(total, 100)
    letras = _letras(entero) or "CERO"
    letras += "O" if letras.endswith("UN") else ""
    return f"SON {letras} CON {cent:02d}/100 SOLES"


# ── Representación impresa ───────────────────────────────────────────────────

_AZUL, _ORO, _GRIS, _TINTA, _FONDO = (5, 24, 109), (176, 125, 47), (86, 96, 121), (43, 43, 43), (245, 247, 250)
_LOGO = Path(__file__).parent.parent / "frontend" / "assets" / "akatdemy-logo-blanco.png"
_CAMBIOS = str.maketrans({"—": "-", "–": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "…": "...", "•": "-"})


def _s(valor):
    return str(valor or "").translate(_CAMBIOS).encode("latin-1", "replace").decode("latin-1")


def _fecha(iso):
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%d/%m/%Y") if iso else "-"


def pdf(c):
    from fpdf import FPDF

    e, doc = emisor(), FPDF(format="A4")
    prueba = c["modo"] != "real" or c["estado"] != "emitido"
    doc.set_auto_page_break(True, 24)
    doc.set_margins(16, 16, 16)
    doc.c_margin = 0  # el texto se alinea con el logo y la tabla
    doc.add_page()
    ancho = doc.epw

    def t(x, y, w, valor, tam=9, negrita=False, color=_TINTA, alin="L", alto=5):
        doc.set_xy(x, y)
        doc.set_font("Helvetica", "B" if negrita else "", tam)
        doc.set_text_color(*color)
        doc.multi_cell(w, alto, _s(valor), align=alin, new_x="LMARGIN", new_y="NEXT")
        return doc.get_y()

    # Banda del emisor
    doc.set_fill_color(*_AZUL)
    doc.rect(0, 0, doc.w, 46, "F")
    doc.set_fill_color(*_ORO)
    doc.rect(0, 46, doc.w, 1.4, "F")
    if _LOGO.exists():
        doc.image(str(_LOGO), 16, 13, w=48)
    y = t(16, 24, 100, e["razon_social"], 10, True, (255, 255, 255))
    direccion = ", ".join(x for x in (e["direccion"], (e["distrito"] or "").title(), (e["provincia"] or "").title()) if x)
    t(16, y, 100, direccion, 8, color=(213, 219, 240), alto=4)
    t(122, 12, 72, f"RUC {e['ruc']}", 11, True, (255, 255, 255), "R")
    t(112, 19, 82, NOMBRES[c["tipo"]], 11, color=(255, 255, 255), alin="R")
    t(112, 27, 82, c["numero"] or "BORRADOR", 16, True, (255, 255, 255), "R", 8)

    # Cliente y condiciones
    izquierda = [("Cliente", c["cliente_nombre"]), (c["cliente_tipo_doc"].title() if c["cliente_tipo_doc"] == "PASAPORTE" else c["cliente_tipo_doc"], c["cliente_doc"])]
    if c["cliente_direccion"]:
        izquierda.append(("Dirección", c["cliente_direccion"]))
    derecha = [("Fecha de emisión", _fecha(c["fecha_emision"] or hoy())), ("Moneda", "Soles")]
    if c["tipo"] == "nota_credito":
        derecha += [("Modifica", numero(c["ref"])), ("Motivo", c["motivo"])]
    else:
        derecha.append(("Forma de pago", f"Crédito, vence el {_fecha(c['vence_at'])}" if c["forma_pago"] == "credito" else "Contado"))
        if c["orden_compra"]:
            derecha.append(("Orden de compra", c["orden_compra"]))
    fondo = 56
    for x, w, filas in ((16, 104, izquierda), (128, 66, derecha)):
        y = 56
        for etiqueta, valor in filas:
            y = t(x, y, w, etiqueta, 8, color=_GRIS, alto=4)
            y = t(x, y, w, valor, 10, True) + 1.5
        fondo = max(fondo, y)

    # Detalle
    doc.set_xy(16, fondo + 5)
    columnas = (ancho - 78, 26, 26, 26)
    doc.set_draw_color(217, 223, 235)
    doc.set_fill_color(255, 255, 255)
    doc.set_text_color(*_TINTA)
    doc.set_font("Helvetica", "", 9)
    from fpdf.fonts import FontFace

    with doc.table(col_widths=columnas, text_align=("LEFT", "RIGHT", "RIGHT", "RIGHT"), line_height=5.5, padding=2, borders_layout="HORIZONTAL_LINES",
                   headings_style=FontFace(emphasis="BOLD", color=_AZUL, fill_color=_FONDO)) as tabla:
        tabla.row(("Descripción", "Valor", f"IGV {c['tasa_igv']} %", "Importe"))
        for x in c["lineas"]:
            tabla.row((_s(x["descripcion"]), soles(x["base"]), soles(x["igv"]), soles(x["total"])))

    if doc.get_y() > doc.h - 90:
        doc.add_page()
    y = doc.get_y() + 6
    inicio = y
    for etiqueta, monto in (("Operación gravada" if c["igv"] else "Valor de venta", c["base"]), (f"IGV {c['tasa_igv']} %", c["igv"])):
        t(118, y, 40, etiqueta, color=_GRIS)
        y = t(158, y, 36, f"S/ {soles(monto)}", alin="R")
    doc.set_fill_color(*_AZUL)
    doc.rect(114, y + 2, 80, 12, "F")
    t(118, y + 5.5, 30, "Total", 11, True, (255, 255, 255))
    t(146, y + 5.5, 44, f"S/ {soles(c['total'])}", 13, True, (255, 255, 255), "R")
    t(16, y + 17, ancho, en_letras(c["total"]), 8, color=_GRIS)

    if c["numero"]:
        import qrcode

        datos = (e["ruc"], TIPO_SUNAT[c["tipo"]], c["serie"], c["correlativo"], f"{c['igv'] / 100:.2f}", f"{c['total'] / 100:.2f}",
                 c["fecha_emision"], _DOC_SUNAT[c["cliente_tipo_doc"]], c["cliente_doc"], c["hash"] or "")
        imagen = io.BytesIO()
        qrcode.make("|".join(map(str, datos)) if not prueba else "SIMULACION SIN VALOR TRIBUTARIO", border=0).save(imagen)
        doc.image(imagen, 16, inicio, w=26)
    pie = "Representación impresa del comprobante electrónico. Consúltalo en sunat.gob.pe con su número y monto."
    if prueba:
        pie = "Documento de prueba. No se envió a SUNAT y no sirve como comprobante de pago."
        doc.set_text_color(179, 38, 30)
        doc.set_font("Helvetica", "B", 34)
        with doc.local_context(fill_opacity=0.18), doc.rotation(35, doc.w / 2, doc.h / 2):
            doc.text(doc.w / 2 - 82, doc.h / 2 + 20, "SIN VALOR TRIBUTARIO")
    if c["hash"] and not prueba:
        pie += f" Resumen: {c['hash']}"
    y = t(16, y + 28, ancho, pie, 8, color=_GRIS, alto=4)
    t(16, y + 1, ancho, "katarzyna.pe    akatdemy@katarzyna.pe", 8, True, _AZUL)
    return bytes(doc.output())


# ── Envío al cliente ─────────────────────────────────────────────────────────

def enviar(comprobante_id, email):
    import correo

    c = ver(comprobante_id)
    if c["modo"] != "real" or c["estado"] != "emitido" or not c["xml"]:
        raise DatoInvalido("", "Solo se envía un comprobante emitido a SUNAT.")
    para = validar_email(email or c["cliente_email"])
    corto = {"factura": "factura", "boleta": "boleta", "nota_credito": "nota de crédito"}[c["tipo"]]
    msg = correo.armar(
        para, f"Tu {corto} {c['numero']} — Akatdemy", f"Tu {corto} {c['numero']}",
        [f"Adjuntamos la {corto} de {c['cliente_nombre']} por S/ {soles(c['total'])}, en PDF y XML.", "; ".join(x["descripcion"] for x in c["lineas"])],
    )
    msg.add_attachment(pdf(c), maintype="application", subtype="pdf", filename=f"{c['numero']}.pdf")
    msg.add_attachment(xml_de(c), maintype="application", subtype="xml", filename=f"{c['numero']}.xml")
    if not correo.enviar(msg):
        raise DatoInvalido("", "El envío de correos está apagado en el servidor.")
    with transaccion() as conn:
        conn.execute("UPDATE comprobantes SET enviado_at=?, cliente_email=? WHERE id=?", (ahora(), para, comprobante_id))
    return para


def de_persona(persona_id):
    """Comprobantes reales de los pedidos de una persona, para Mi cuenta."""
    filas = consultar(
        "SELECT DISTINCT c.id, c.tipo, c.serie, c.correlativo, l.order_id FROM comprobantes c JOIN comprobante_lineas l ON l.comprobante_id=c.id "
        "JOIN orders o ON o.id=l.order_id WHERE o.persona_id=? AND c.modo='real' AND c.estado='emitido' AND c.xml IS NOT NULL "
        # Una factura con varios alumnos es de la empresa: no se muestra a cada uno
        "AND c.persona_id=? ORDER BY c.id", (persona_id, persona_id))
    return [{**f, "numero": numero(f)} for f in filas]


def respuesta_json(c):
    return json.loads(json.dumps({k: v for k, v in c.items() if k != "xml"}))
