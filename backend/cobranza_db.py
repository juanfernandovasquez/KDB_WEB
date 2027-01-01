"""Cobranzas: pagos de cada pedido, comprobantes, cuentas y movimientos del banco.

- El dinero de estas tablas va en céntimos enteros. `orders.amount` sigue en soles.
- El estado del pedido sale de sus pagos confirmados: no se escribe a mano.
- Nada se une por nombre ni por parecido: pedido, pago, comprobante y movimiento se ligan por su id.
"""
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from cuentas_db import DatoInvalido, ahora, ruc_valido, texto, validar_documento, vincular_pedido

MEDIOS = {"transferencia": "Transferencia", "deposito": "Depósito", "yape": "Yape", "plin": "Plin", "tarjeta": "Tarjeta", "efectivo": "Efectivo"}
CATEGORIAS = {"comision": "Comisión del banco", "itf": "ITF", "propia": "Entre cuentas propias", "otro_ingreso": "Otro ingreso", "devolucion": "Devolución", "interes": "Intereses"}
_LIMA = timezone(timedelta(hours=-5))


def hoy():
    return datetime.now(_LIMA).date().isoformat()


def centimos(valor):
    try:
        monto = Decimal(str(valor).replace(",", "").strip())
        if not monto.is_finite():
            raise InvalidOperation
    except InvalidOperation as exc:
        raise DatoInvalido("monto", "Escribe un monto válido.") from exc
    return int((monto * 100).quantize(Decimal(1), ROUND_HALF_UP))


def fecha_valida(valor, campo="fecha"):
    try:
        return date.fromisoformat(str(valor or "")).isoformat()
    except ValueError as exc:
        raise DatoInvalido(campo, "Elige una fecha válida.") from exc


def normal_operacion(valor):
    """«00410601» y «410601» son la misma operación."""
    return re.sub(r"[^0-9A-Z]", "", str(valor or "").upper()).lstrip("0")


@contextmanager
def transaccion():
    """Toma el candado de escritura desde el inicio: lo que se lee dentro no cambia hasta guardar."""
    from db import get_conn

    conn = get_conn()
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def consultar(sql, args=()):
    from db import get_conn

    conn = get_conn()
    try:
        return [dict(f) for f in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


# ── Esquema ──────────────────────────────────────────────────────────────────

def crear_tablas():
    with transaccion() as conn:
        for sentencia in _ESQUEMA:
            conn.execute(sentencia)
        # origen: dónde se emitió, en la plataforma o en el portal de SUNAT con Clave SOL
        for columna in ("orders ADD COLUMN vence_at TEXT", "comprobantes ADD COLUMN origen TEXT NOT NULL DEFAULT 'plataforma'"):
            try:
                conn.execute(f"ALTER TABLE {columna}")
            except sqlite3.OperationalError:
                pass  # ya existe
        if conn.execute("INSERT OR IGNORE INTO db_migrations (name, applied_at) VALUES ('reglas_banco_v1', ?)", (ahora(),)).rowcount:
            conn.executemany("INSERT OR IGNORE INTO reglas_banco (contiene, categoria) VALUES (?,?)",
                             [("itf", "itf"), ("comision", "comision"), ("mantenimiento", "comision"), ("portes", "comision")])
        # Datos publicados en la propia web (política de privacidad y medios de pago)
        conn.execute(
            "INSERT OR IGNORE INTO emisor (id, ruc, razon_social, nombre_comercial, direccion, distrito, provincia, departamento, ubigeo) "
            "VALUES (1, '20613579436', 'KATARZYNA S.A.C.', 'Akatdemy by Katarzyna', '', 'MIRAFLORES', 'LIMA', 'LIMA', '150122')"
        )
        if conn.execute(
            "INSERT OR IGNORE INTO db_migrations (name, applied_at) VALUES ('cobranza_inicial_v1', ?)", (ahora(),)
        ).rowcount:
            _migrar(conn)
        cuentas_publicadas(conn)


def cuentas_publicadas(conn):
    """Las cuentas de Medios de pago son las mismas de Bancos. Agrega las que falten; nunca quita ni cambia."""
    fila = conn.execute("SELECT bank_accounts FROM payment_config WHERE id=1").fetchone()
    tengo = {re.sub(r"\D", "", f["numero"]) for f in conn.execute("SELECT numero FROM cuentas_banco")}
    for c in json.loads((fila and fila["bank_accounts"]) or "[]"):
        digitos = re.sub(r"\D", "", str(c.get("account") or ""))
        if len(digitos) >= 8 and digitos not in tengo:
            tengo.add(digitos)
            conn.execute(
                "INSERT INTO cuentas_banco (banco, numero, cci, moneda, titular, created_at) VALUES (?,?,?,?,?,?)",
                (c.get("bank_name") or "Banco", c["account"], c.get("cci"), "USD" if c.get("currency") == "USD" else "PEN", c.get("holder"), ahora()))


def anotar(conn, quien, accion, detalle=""):
    """Quién hizo qué con el dinero. Solo se agrega: no se edita ni se borra."""
    conn.execute("INSERT INTO bitacora (quien, accion, detalle, created_at) VALUES (?,?,?,?)", (quien, accion, texto(detalle, 300), ahora()))


_ESQUEMA = (
    """CREATE TABLE IF NOT EXISTS emisor (
      id INTEGER PRIMARY KEY CHECK (id = 1), ruc TEXT NOT NULL, razon_social TEXT NOT NULL, nombre_comercial TEXT,
      direccion TEXT, distrito TEXT, provincia TEXT, departamento TEXT, ubigeo TEXT, tasa_igv INTEGER NOT NULL DEFAULT 18)""",
    """CREATE TABLE IF NOT EXISTS cuentas_banco (
      id INTEGER PRIMARY KEY AUTOINCREMENT, banco TEXT NOT NULL, numero TEXT NOT NULL UNIQUE, cci TEXT,
      moneda TEXT NOT NULL DEFAULT 'PEN', titular TEXT, activa INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL)""",
    # fecha vacía = pago anterior a esta tabla: no se inventa cuándo entró
    """CREATE TABLE IF NOT EXISTS pagos (
      id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES orders(id), fecha TEXT,
      monto INTEGER NOT NULL CHECK (monto > 0), medio TEXT NOT NULL, operacion TEXT, constancia_url TEXT,
      estado TEXT NOT NULL CHECK (estado IN ('por_verificar','confirmado','rechazado')), nota TEXT,
      origen TEXT NOT NULL, registrado_por TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS ix_pagos_order ON pagos(order_id)",
    # modo: lo simulado lleva su propia numeración y nunca se mezcla con lo que tiene SUNAT
    """CREATE TABLE IF NOT EXISTS comprobantes (
      id INTEGER PRIMARY KEY AUTOINCREMENT, modo TEXT CHECK (modo IN ('simulado','real')),
      tipo TEXT NOT NULL CHECK (tipo IN ('boleta','factura','nota_credito')), serie TEXT, correlativo INTEGER,
      estado TEXT NOT NULL DEFAULT 'borrador' CHECK (estado IN ('borrador','enviando','emitido','rechazado','por_verificar')),
      fecha_emision TEXT, cliente_tipo_doc TEXT NOT NULL, cliente_doc TEXT NOT NULL, cliente_nombre TEXT NOT NULL,
      cliente_direccion TEXT, cliente_email TEXT, empresa_id INTEGER REFERENCES empresas(id), persona_id INTEGER REFERENCES personas(id),
      total INTEGER NOT NULL, base INTEGER NOT NULL, igv INTEGER NOT NULL, tasa_igv INTEGER NOT NULL,
      forma_pago TEXT NOT NULL DEFAULT 'contado', vence_at TEXT, orden_compra TEXT,
      ref_id INTEGER REFERENCES comprobantes(id), motivo_codigo TEXT, motivo TEXT,
      hash TEXT, xml TEXT, respuesta TEXT, enviado_at TEXT, creado_por TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_comprobante_numero ON comprobantes(modo, tipo, serie, correlativo) WHERE correlativo IS NOT NULL",
    """CREATE TABLE IF NOT EXISTS comprobante_lineas (
      id INTEGER PRIMARY KEY AUTOINCREMENT, comprobante_id INTEGER NOT NULL REFERENCES comprobantes(id),
      order_id INTEGER REFERENCES orders(id), descripcion TEXT NOT NULL, total INTEGER NOT NULL, base INTEGER NOT NULL, igv INTEGER NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS ix_lineas_order ON comprobante_lineas(order_id)",
    "CREATE INDEX IF NOT EXISTS ix_lineas_comprobante ON comprobante_lineas(comprobante_id)",
    """CREATE TABLE IF NOT EXISTS movimientos_banco (
      id INTEGER PRIMARY KEY AUTOINCREMENT, cuenta_id INTEGER NOT NULL REFERENCES cuentas_banco(id), fecha TEXT NOT NULL,
      descripcion TEXT NOT NULL, operacion TEXT, monto INTEGER NOT NULL, saldo INTEGER, huella TEXT NOT NULL UNIQUE,
      categoria TEXT, nota TEXT, created_at TEXT NOT NULL)""",
    # Un pago entra una sola vez al banco; un depósito puede juntar varios pagos
    """CREATE TABLE IF NOT EXISTS conciliaciones (
      pago_id INTEGER PRIMARY KEY REFERENCES pagos(id), movimiento_id INTEGER NOT NULL REFERENCES movimientos_banco(id),
      hecho_por TEXT, created_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS ix_movimientos_fecha ON movimientos_banco(cuenta_id, fecha)",
    "CREATE INDEX IF NOT EXISTS ix_conciliaciones_mov ON conciliaciones(movimiento_id)",
    # Lo que dice el estado de cuenta oficial del mes; los movimientos dicen el resto
    """CREATE TABLE IF NOT EXISTS estados_cuenta (
      id INTEGER PRIMARY KEY AUTOINCREMENT, cuenta_id INTEGER NOT NULL REFERENCES cuentas_banco(id), mes TEXT NOT NULL,
      saldo_inicial INTEGER NOT NULL, saldo_final INTEGER NOT NULL, creado_por TEXT, updated_at TEXT NOT NULL, UNIQUE (cuenta_id, mes))""",
    "CREATE TABLE IF NOT EXISTS reglas_banco (id INTEGER PRIMARY KEY AUTOINCREMENT, contiene TEXT NOT NULL UNIQUE, categoria TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS bitacora (id INTEGER PRIMARY KEY AUTOINCREMENT, quien TEXT, accion TEXT NOT NULL, detalle TEXT, created_at TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS entregas_contables (
      id INTEGER PRIMARY KEY AUTOINCREMENT, mes TEXT NOT NULL, nota TEXT, quien TEXT, created_at TEXT NOT NULL)""",
)


def _migrar(conn):
    for o in conn.execute("SELECT * FROM orders WHERE amount > 0").fetchall():
        if o["status"] == "paid" or o["voucher_url"]:
            _insertar_pago(
                conn, o["id"], None, centimos(o["amount"]), o["payment_method"], o["operation_number"], o["voucher_url"],
                "confirmado" if o["status"] == "paid" else "por_verificar", "migracion", None,
            )


# ── Pagos ────────────────────────────────────────────────────────────────────

def _insertar_pago(conn, order_id, fecha, monto, medio, operacion, constancia, estado, origen, quien, nota=None):
    return conn.execute(
        "INSERT INTO pagos (order_id, fecha, monto, medio, operacion, constancia_url, estado, nota, origen, registrado_por, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (order_id, fecha, monto, medio if medio in MEDIOS else "transferencia", texto(operacion, 40) or None, constancia, estado,
         texto(nota, 300) or None, origen, quien, ahora(), ahora()),
    ).lastrowid


def _confirmado(conn, order_id):
    return conn.execute("SELECT COALESCE(SUM(monto),0) t FROM pagos WHERE order_id=? AND estado='confirmado'", (order_id,)).fetchone()["t"]


def _pedido(conn, order_id):
    fila = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if not fila:
        raise DatoInvalido("", "El pedido no existe.")
    return fila


def _sincronizar(conn, order_id):
    """El estado sale de los pagos. Devuelve True si con este cambio el pedido quedó pagado."""
    pedido = _pedido(conn, order_id)
    if pedido["amount"] <= 0:
        return False  # matrícula sin costo: no depende de pagos
    pagado = _confirmado(conn, order_id) >= centimos(pedido["amount"])
    conn.execute("UPDATE orders SET status=?, updated_at=? WHERE id=?", ("paid" if pagado else "pending", ahora(), order_id))
    return pagado and pedido["status"] != "paid"


def pago_de_la_web(order_id, monto, medio, operacion, constancia):
    """El alumno dice que pagó: alguien lo comprueba en el banco."""
    if centimos(monto) > 0:
        with transaccion() as conn:
            _insertar_pago(conn, order_id, hoy(), centimos(monto), medio, operacion, constancia, "por_verificar", "web", None)


def registrar_pago(order_id, datos, quien):
    monto, fecha = centimos(datos.get("monto")), fecha_valida(datos.get("fecha"))
    if monto <= 0:
        raise DatoInvalido("monto", "El monto debe ser mayor que cero.")
    if fecha > hoy():
        raise DatoInvalido("fecha", "La fecha todavía no llega.")
    if datos.get("medio") not in MEDIOS:
        raise DatoInvalido("medio", "Elige un medio de pago.")
    with transaccion() as conn:
        saldo = centimos(_pedido(conn, order_id)["amount"]) - _confirmado(conn, order_id)
        if monto > saldo:
            raise DatoInvalido("monto", f"El pedido solo debe S/ {saldo / 100:.2f}.")
        pago = _insertar_pago(conn, order_id, fecha, monto, datos["medio"], datos.get("operacion"), None, "confirmado", "panel", quien, datos.get("nota"))
        anotar(conn, quien, "Pago registrado", f"ORD-{order_id:04d}: S/ {monto / 100:.2f}")
        return pago, _sincronizar(conn, order_id)


def _pago(conn, pago_id):
    fila = conn.execute("SELECT * FROM pagos WHERE id=?", (pago_id,)).fetchone()
    if not fila:
        raise DatoInvalido("", "El pago no existe.")
    return fila


def resolver_pago(pago_id, estado, datos, quien):
    """Confirma, rechaza o corrige un pago. Devuelve (pedido, si quedó pagado con esto)."""
    if estado is not None and estado not in ("confirmado", "rechazado", "por_verificar"):
        raise DatoInvalido("", "Estado no válido.")
    with transaccion() as conn:
        pago = _pago(conn, pago_id)
        estado = estado or pago["estado"]
        monto = centimos(datos["monto"]) if "monto" in datos else pago["monto"]
        medio = datos.get("medio") or pago["medio"]
        if monto <= 0:
            raise DatoInvalido("monto", "El monto debe ser mayor que cero.")
        if medio not in MEDIOS:
            raise DatoInvalido("medio", "Elige un medio de pago.")
        fecha = fecha_valida(datos["fecha"]) if datos.get("fecha") else pago["fecha"]
        if fecha and fecha > hoy():
            raise DatoInvalido("fecha", "La fecha todavía no llega.")
        if (estado != "confirmado" or monto != pago["monto"]) and _en_banco(conn, pago_id):
            raise DatoInvalido("monto" if estado == "confirmado" else "", "Está unido a un movimiento del banco. Sepáralo primero en Bancos.")
        operacion = texto(datos["operacion"], 40) or None if "operacion" in datos else pago["operacion"]
        if estado == "confirmado" and (pago["estado"] != "confirmado" or monto != pago["monto"]):
            propio = pago["monto"] if pago["estado"] == "confirmado" else 0
            saldo = centimos(_pedido(conn, pago["order_id"])["amount"]) - _confirmado(conn, pago["order_id"]) + propio
            if monto > saldo:
                raise DatoInvalido("monto" if "monto" in datos else "", f"El pedido solo debe S/ {saldo / 100:.2f}. Revisa si el pago está repetido.")
        nota = texto(datos["nota"], 300) or None if "nota" in datos else pago["nota"]
        conn.execute(
            "UPDATE pagos SET estado=?, fecha=?, monto=?, medio=?, operacion=?, nota=?, registrado_por=?, updated_at=? WHERE id=?",
            (estado, fecha, monto, medio, operacion, nota, quien, ahora(), pago_id),
        )
        ref = f"ORD-{pago['order_id']:04d}: S/ {monto / 100:.2f}"
        if estado != pago["estado"]:
            anotar(conn, quien, f"Pago {estado.replace('_', ' ')}", ref)
        elif (fecha, monto, medio, operacion, nota) != tuple(pago[c] for c in ("fecha", "monto", "medio", "operacion", "nota")):
            antes = f"S/ {pago['monto'] / 100:.2f}, {pago['fecha'] or 'sin fecha'}, {pago['operacion'] or 'sin operación'}"
            anotar(conn, quien, "Pago corregido", f"{ref}, {fecha or 'sin fecha'}, {operacion or 'sin operación'} (antes {antes})")
        return pago["order_id"], _sincronizar(conn, pago["order_id"])


def _en_banco(conn, pago_id):
    return conn.execute("SELECT 1 FROM conciliaciones WHERE pago_id=?", (pago_id,)).fetchone()


def eliminar_pago(pago_id, quien):
    """Solo lo que alguien registró por error en el panel. Lo que envió el alumno se rechaza, no se borra."""
    with transaccion() as conn:
        pago = _pago(conn, pago_id)
        if _en_banco(conn, pago_id):
            raise DatoInvalido("", "Está unido a un movimiento del banco. Sepáralo primero en Bancos.")
        if pago["origen"] == "web":
            raise DatoInvalido("", "Lo envió el alumno: recházalo en lugar de borrarlo.")
        conn.execute("DELETE FROM pagos WHERE id=?", (pago_id,))
        anotar(conn, quien, "Pago eliminado", f"ORD-{pago['order_id']:04d}: S/ {pago['monto'] / 100:.2f}, {pago['fecha'] or 'sin fecha'}")
        _sincronizar(conn, pago["order_id"])


def poner_constancia(pago_id, url, quien):
    with transaccion() as conn:
        pago = _pago(conn, pago_id)
        conn.execute("UPDATE pagos SET constancia_url=?, updated_at=? WHERE id=?", (url, ahora(), pago_id))
        anotar(conn, quien, "Constancia adjuntada", f"ORD-{pago['order_id']:04d}")


def editar_venta(order_id, datos, quien):
    """Curso, monto, a quién se le emite, vencimiento y notas. Devuelve si con esto el pedido quedó pagado.

    Con comprobante, el curso, el monto y el cliente ya no cambian aquí: dirían algo distinto de lo emitido.
    """
    with transaccion() as conn:
        o = dict(_pedido(conn, order_id))
        fijo = o["comprobante_number"] or conn.execute(f"SELECT 1 FROM ({_VIGENTES}) WHERE order_id=?", (order_id,)).fetchone()
        cambios, hecho = {}, []
        if "monto" in datos:
            monto = centimos(datos["monto"])
            if monto != centimos(o["amount"]):
                if fijo:
                    raise DatoInvalido("monto", "Ya tiene un comprobante por ese monto. Descártalo o corrígelo primero.")
                pagado = _confirmado(conn, order_id)
                if monto < 0 or monto < pagado:
                    raise DatoInvalido("monto", f"Ya pagó S/ {pagado / 100:.2f}. Corrige primero el pago." if pagado else "El monto no puede ser negativo.")
                cambios["amount"] = monto / 100
                hecho.append(f"monto de {o['amount']:.2f} a {monto / 100:.2f}")
        if datos.get("course_id") and int(datos["course_id"]) != o["course_id"]:
            curso = conn.execute("SELECT id, title FROM courses WHERE id=?", (int(datos["course_id"]),)).fetchone()
            if not curso:
                raise DatoInvalido("course_id", "Ese curso no existe.")
            if fijo or o["moodle_enrolled"]:
                raise DatoInvalido("course_id", "Ya tiene un comprobante por ese curso." if fijo else "Ya tiene acceso a ese curso. Retíralo antes de cambiarlo.")
            cambios.update(course_id=curso["id"], course_title=curso["title"])
            hecho.append(f"curso de {o['course_title']} a {curso['title']}")
        if "vence_at" in datos:
            cambios["vence_at"] = fecha_valida(datos["vence_at"], "vence_at") if datos["vence_at"] else None
        if "notas" in datos:
            cambios["notes"] = texto(datos["notas"], 1000) or None
        if "tipo" in datos and not fijo:
            cliente = cliente_de(datos)
            if any(o[k] != v for k, v in cliente.items()):
                hecho.append("datos del comprobante")
            cambios.update(cliente)
        if cambios:
            conn.execute(f"UPDATE orders SET {', '.join(f'{k}=?' for k in cambios)}, updated_at=? WHERE id=?", (*cambios.values(), ahora(), order_id))
        if "tipo" in datos and not fijo:
            vincular_pedido(conn, order_id, {**o, **cambios}, persona_id=o["persona_id"])
            if cambios["taxpayer_name"] and cambios["comprobante_type"] == "factura":
                conn.execute("UPDATE empresas SET razon_social=?, updated_at=? WHERE ruc=? AND razon_social LIKE 'RUC %'", (cambios["taxpayer_name"], ahora(), cambios["taxpayer_id"]))
        if hecho:
            anotar(conn, quien, "Venta editada", f"ORD-{order_id:04d}: {', '.join(hecho)}")
        return _sincronizar(conn, order_id)


def cliente_de(datos):
    """A quién va el comprobante. Puede quedar vacío: se completa antes de emitir."""
    tipo, doc = datos["tipo"], str(datos.get("taxpayer_id") or "").strip()
    if tipo not in ("boleta", "factura"):
        raise DatoInvalido("tipo", "Elige boleta o factura.")
    tipo_doc = None
    if tipo == "factura":
        if doc and not ruc_valido(doc):
            raise DatoInvalido("taxpayer_id", "El RUC no es válido.")
    else:
        try:
            tipo_doc, doc = validar_documento(datos.get("taxpayer_doc_type"), doc)
        except DatoInvalido as exc:
            raise DatoInvalido("taxpayer_id", str(exc)) from exc
    return {"comprobante_type": tipo, "taxpayer_id": doc or None, "taxpayer_doc_type": tipo_doc, "taxpayer_name": texto(datos.get("taxpayer_name"), 200) or None}


def sin_fecha():
    """Pagos anteriores a este sistema: no entran a ningún mes hasta que alguien diga cuándo fueron."""
    return consultar(
        "SELECT pg.id, pg.order_id, pg.monto, substr(o.created_at, 1, 10) pedido_at, o.course_title curso, p.nombres || ' ' || p.apellidos alumno "
        "FROM pagos pg JOIN orders o ON o.id=pg.order_id JOIN personas p ON p.id=o.persona_id WHERE pg.fecha IS NULL AND pg.estado='confirmado' ORDER BY o.created_at")


def poner_fechas(fechas, quien):
    if not isinstance(fechas, dict) or not fechas:
        raise DatoInvalido("", "Escribe al menos una fecha.")
    with transaccion() as conn:
        for pago_id, fecha in fechas.items():
            fecha = fecha_valida(fecha)
            if fecha > hoy():
                raise DatoInvalido("", "Una fecha todavía no llega.")
            conn.execute("UPDATE pagos SET fecha=?, updated_at=? WHERE id=? AND fecha IS NULL", (fecha, ahora(), int(pago_id)))
        anotar(conn, quien, "Fechas de pago completadas", f"{len(fechas)} pagos")


def marcar_pagado(order_id, quien):
    """«Confirmar pago» de Órdenes: confirma lo que envió el alumno o registra lo que falta."""
    with transaccion() as conn:
        pedido = _pedido(conn, order_id)
        falta = centimos(pedido["amount"]) - _confirmado(conn, order_id)
        for p in conn.execute("SELECT * FROM pagos WHERE order_id=? AND estado='por_verificar' ORDER BY id", (order_id,)).fetchall():
            if p["monto"] <= falta:
                conn.execute("UPDATE pagos SET estado='confirmado', registrado_por=?, updated_at=? WHERE id=?", (quien, ahora(), p["id"]))
                falta -= p["monto"]
        if falta > 0:
            _insertar_pago(conn, order_id, hoy(), falta, pedido["payment_method"], pedido["operation_number"], pedido["voucher_url"], "confirmado", "panel", quien)
        if pedido["amount"] <= 0:
            conn.execute("UPDATE orders SET status='paid', updated_at=? WHERE id=?", (ahora(), order_id))
        _sincronizar(conn, order_id)


def quitar_cobranza_de(order_id):
    """Antes de eliminar un pedido. Lo emitido o conciliado no se borra."""
    with transaccion() as conn:
        if conn.execute(
            "SELECT 1 FROM comprobante_lineas l JOIN comprobantes c ON c.id=l.comprobante_id WHERE l.order_id=?", (order_id,)
        ).fetchone():
            raise DatoInvalido("", "El pedido tiene un comprobante. No se puede eliminar.")
        if conn.execute("SELECT 1 FROM conciliaciones WHERE pago_id IN (SELECT id FROM pagos WHERE order_id=?)", (order_id,)).fetchone():
            raise DatoInvalido("", "El pago del pedido está unido al banco. No se puede eliminar.")
        conn.execute("DELETE FROM pagos WHERE order_id=?", (order_id,))


def fijar_vencimiento(order_id, vence):
    vence = fecha_valida(vence, "vence_at") if vence else None
    with transaccion() as conn:
        _pedido(conn, order_id)
        conn.execute("UPDATE orders SET vence_at=?, updated_at=? WHERE id=?", (vence, ahora(), order_id))


def cobranzas(todas=False):
    """Pedidos con costo, lo pagado, lo que deben y su comprobante vigente. Con `todas`, también las matrículas sin costo."""
    pedidos = consultar(
        f"""
        SELECT o.id, o.course_title AS curso, o.amount, o.created_at, o.vence_at, o.comprobante_type AS tipo, o.taxpayer_id, o.taxpayer_name,
               o.comprobante_number AS comprobante_anterior, o.moodle_enrolled AS matriculado, o.matricula_estado, o.matricula_error, o.status, o.course_id, o.notes AS notas, o.comprobante_url, o.xml_url, cu.image_url AS imagen, o.persona_id, o.empresa_id,
               o.payment_method AS medio, o.operation_number AS operacion, o.taxpayer_doc_type, p.tipo_doc, p.num_doc,
               p.nombres || ' ' || p.apellidos AS alumno, p.email, e.razon_social AS empresa, e.ruc, e.direccion AS empresa_direccion, e.email_facturacion AS empresa_email
        FROM orders o JOIN personas p ON p.id=o.persona_id LEFT JOIN empresas e ON e.id=o.empresa_id
        LEFT JOIN courses cu ON cu.id=o.course_id {'' if todas else 'WHERE o.amount > 0'} ORDER BY o.created_at DESC
        """
    )
    pagos, comprobantes = {}, {}
    for p in consultar("SELECT pg.*, c.movimiento_id FROM pagos pg LEFT JOIN conciliaciones c ON c.pago_id=pg.id ORDER BY pg.id"):
        pagos.setdefault(p["order_id"], []).append(p)
    for c in consultar(_VIGENTES):
        comprobantes[c["order_id"]] = c
    for o in pedidos:
        o["total"] = centimos(o.pop("amount"))
        o["pagos"] = pagos.get(o["id"], [])
        o["pagado"] = sum(p["monto"] for p in o["pagos"] if p["estado"] == "confirmado")
        o["saldo"] = max(o["total"] - o["pagado"], 0)
        o["comprobante"] = comprobantes.get(o["id"])
        if not o["total"]:
            o["estado"] = "sin_costo"
        elif not o["saldo"]:
            o["estado"] = "pagado"
        elif any(p["estado"] == "por_verificar" for p in o["pagos"]):
            o["estado"] = "por_verificar"
        elif o["vence_at"] and o["vence_at"] < hoy():
            o["estado"] = "vencido"
        else:
            o["estado"] = "parcial" if o["pagado"] else "debe"
    return pedidos


# Un comprobante deja de estar vigente cuando sus notas de crédito emitidas cubren todo su total
_VIGENTES = """
    SELECT l.order_id, c.id, c.tipo, c.serie, c.correlativo, c.estado, c.modo, c.origen
    FROM comprobante_lineas l JOIN comprobantes c ON c.id=l.comprobante_id
    WHERE c.tipo <> 'nota_credito' AND l.order_id IS NOT NULL AND c.total > (
      SELECT COALESCE(SUM(n.total),0) FROM comprobantes n WHERE n.ref_id=c.id AND n.estado='emitido')
"""


# ── Emisor y cuentas ─────────────────────────────────────────────────────────

def emisor():
    return consultar("SELECT * FROM emisor WHERE id=1")[0]


def guardar_emisor(datos):
    ruc = re.sub(r"\D", "", str(datos.get("ruc") or ""))
    if not ruc_valido(ruc):
        raise DatoInvalido("ruc", "El RUC no es válido.")
    if not texto(datos.get("razon_social")):
        raise DatoInvalido("razon_social", "Escribe la razón social.")
    if not re.fullmatch(r"\d{6}", str(datos.get("ubigeo") or "")):
        raise DatoInvalido("ubigeo", "El ubigeo tiene 6 dígitos.")
    campos = ("razon_social", "nombre_comercial", "direccion", "distrito", "provincia", "departamento", "ubigeo")
    with transaccion() as conn:
        conn.execute(
            f"UPDATE emisor SET ruc=?, {', '.join(f'{c}=?' for c in campos)} WHERE id=1",
            (ruc, *(texto(datos.get(c), 200) for c in campos)),
        )


def guardar_cuenta(datos):
    numero, banco = texto(datos.get("numero"), 40), texto(datos.get("banco"), 60)
    if not banco:
        raise DatoInvalido("banco", "Escribe el banco.")
    if len(re.sub(r"\D", "", numero)) < 8:
        raise DatoInvalido("numero", "Revisa el número de cuenta.")
    try:
        with transaccion() as conn:
            return conn.execute(
                "INSERT INTO cuentas_banco (banco, numero, cci, moneda, titular, created_at) VALUES (?,?,?,?,?,?)",
                (banco, numero, texto(datos.get("cci"), 40) or None, "USD" if datos.get("moneda") == "USD" else "PEN", texto(datos.get("titular")) or None, ahora()),
            ).lastrowid
    except sqlite3.IntegrityError as exc:
        raise DatoInvalido("numero", "Esa cuenta ya está registrada.") from exc
