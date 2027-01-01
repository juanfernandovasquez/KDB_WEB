"""Gastos: lo que la empresa compra, a quién le paga y con qué operación del banco.

- Un gasto guarda solo el id del proveedor. Su nombre y sus cuentas se leen de él, nunca se copian.
- `monto` siempre va en céntimos de sol. En dólares, `monto_original` y `tipo_cambio` dicen de dónde sale.
- Un pago es una operación del banco. Puede cubrir varios gastos de un mismo beneficiario.
- Con un pago registrado el monto ya no cambia: primero se deshace el pago.
"""
import re
import sqlite3
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import archivos
from cobranza_db import MEDIOS, anotar, centimos, consultar, fecha_valida, hoy, normal_operacion, transaccion
from cuentas_db import DatoInvalido, ahora, ruc_valido, texto, validar_email

TIPOS = {"factura": "Factura", "rh": "Recibo por honorarios", "boleta": "Boleta", "servicio": "Recibo de servicios", "exterior": "Factura del exterior", "sin_comprobante": "Sin comprobante"}
CON_IGV = ("factura", "servicio")  # los demás no dan crédito fiscal
_CATEGORIAS = ("Docentes", "Plataforma y tecnología", "Publicidad", "Honorarios profesionales", "Servicios", "Impuestos", "Otros")
_TABLAS = (
    "CREATE TABLE IF NOT EXISTS categorias_gasto (id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT NOT NULL UNIQUE, activa INTEGER NOT NULL DEFAULT 1)",
    """CREATE TABLE IF NOT EXISTS proveedores (
      id INTEGER PRIMARY KEY AUTOINCREMENT, doc TEXT UNIQUE, nombre TEXT NOT NULL, email TEXT, banco TEXT, cuenta TEXT, cci TEXT, notas TEXT,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS pagos_gasto (
      id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT NOT NULL, monto INTEGER NOT NULL CHECK (monto > 0), moneda TEXT NOT NULL DEFAULT 'PEN',
      medio TEXT NOT NULL, operacion TEXT, cuenta_id INTEGER REFERENCES cuentas_banco(id), nota TEXT, creado_por TEXT, created_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS gastos (
      id INTEGER PRIMARY KEY AUTOINCREMENT, concepto TEXT NOT NULL, categoria_id INTEGER REFERENCES categorias_gasto(id),
      proveedor_id INTEGER REFERENCES proveedores(id), reembolsar_a_id INTEGER REFERENCES proveedores(id),
      curso_id INTEGER REFERENCES courses(id) ON DELETE SET NULL, tipo_doc TEXT NOT NULL, numero_doc TEXT, fecha TEXT NOT NULL, vence_at TEXT,
      moneda TEXT NOT NULL DEFAULT 'PEN' CHECK (moneda IN ('PEN','USD')), monto_original INTEGER NOT NULL, tipo_cambio TEXT,
      monto INTEGER NOT NULL CHECK (monto > 0), igv INTEGER NOT NULL DEFAULT 0, retencion INTEGER NOT NULL DEFAULT 0, notas TEXT,
      pago_id INTEGER REFERENCES pagos_gasto(id), creado_por TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS ix_gastos_fecha ON gastos(fecha)",
    "CREATE INDEX IF NOT EXISTS ix_gastos_pago ON gastos(pago_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_gasto_documento ON gastos(proveedor_id, tipo_doc, numero_doc) WHERE proveedor_id IS NOT NULL AND numero_doc IS NOT NULL",
    # Una operación sale una sola vez del banco
    """CREATE TABLE IF NOT EXISTS conciliaciones_gasto (
      pago_id INTEGER PRIMARY KEY REFERENCES pagos_gasto(id), movimiento_id INTEGER NOT NULL UNIQUE REFERENCES movimientos_banco(id),
      hecho_por TEXT, created_at TEXT NOT NULL)""",
)


def crear_tablas():
    with transaccion() as conn:
        for sentencia in _TABLAS:
            conn.execute(sentencia)
        if conn.execute("INSERT OR IGNORE INTO db_migrations (name, applied_at) VALUES ('categorias_gasto_v1', ?)", (ahora(),)).rowcount:
            conn.executemany("INSERT OR IGNORE INTO categorias_gasto (nombre) VALUES (?)", [(c,) for c in _CATEGORIAS])


# ── Lista ────────────────────────────────────────────────────────────────────

def _observaciones(g):
    """Lo que el contador va a pedir. No impide guardar."""
    obs = []
    if g["tipo_doc"] == "sin_comprobante":
        obs.append("Sin comprobante")
    else:
        if g["tipo_doc"] in ("factura", "rh") and not g["proveedor_doc"]:
            obs.append("Falta el RUC del proveedor")
        if not g["numero_doc"]:
            obs.append("Falta el número")
        if not g["archivos"]:
            obs.append("Falta el archivo")
    if g["tipo_doc"] == "rh" and g["monto"] > 150000 and not g["retencion"]:
        obs.append("Supera S/ 1,500: revisa la retención del 8 %")
    return obs


def listar():
    filas = consultar(
        """
        SELECT g.*, k.nombre categoria, p.nombre proveedor, p.doc proveedor_doc, r.nombre reembolsar_a, c.title curso,
          pg.fecha pagado_at, pg.operacion, pg.medio, pg.monto pago_monto, pg.moneda pago_moneda, pg.cuenta_id, x.movimiento_id, m.fecha banco_at
        FROM gastos g LEFT JOIN categorias_gasto k ON k.id=g.categoria_id LEFT JOIN proveedores p ON p.id=g.proveedor_id
        LEFT JOIN proveedores r ON r.id=g.reembolsar_a_id LEFT JOIN courses c ON c.id=g.curso_id LEFT JOIN pagos_gasto pg ON pg.id=g.pago_id
        LEFT JOIN conciliaciones_gasto x ON x.pago_id=pg.id LEFT JOIN movimientos_banco m ON m.id=x.movimiento_id
        ORDER BY g.pago_id IS NULL DESC, COALESCE(pg.fecha, g.fecha) DESC, g.id DESC
        """)
    adjuntos, dia = archivos.de("gasto"), hoy()
    for g in filas:
        g["archivos"] = adjuntos.get(g["id"], [])
        g["a_pagar"] = g["monto"] - g["retencion"]
        g["observaciones"] = _observaciones(g)
        g["estado"] = "pagado" if g["pago_id"] else "vencido" if g["vence_at"] and g["vence_at"] < dia else "por_pagar"
    return filas


def proveedores():
    return consultar(
        "SELECT p.*, (SELECT COUNT(*) FROM gastos WHERE proveedor_id=p.id OR reembolsar_a_id=p.id) gastos, "
        "(SELECT COALESCE(SUM(monto),0) FROM gastos WHERE proveedor_id=p.id) total FROM proveedores p ORDER BY p.nombre COLLATE NOCASE")


def catalogos():
    return {"categorias": consultar("SELECT * FROM categorias_gasto ORDER BY activa DESC, nombre COLLATE NOCASE"), "tipos": TIPOS, "con_igv": CON_IGV,
            "medios": MEDIOS, "cursos": consultar("SELECT id, title AS titulo FROM courses ORDER BY title"),
            "cuentas": consultar("SELECT id, banco, numero, moneda FROM cuentas_banco WHERE activa=1 ORDER BY id")}


# ── Proveedores y categorías ─────────────────────────────────────────────────

def _documento(valor):
    doc = re.sub(r"[\s.-]", "", str(valor or "")).upper()
    if doc and not (ruc_valido(doc) if len(doc) == 11 and doc.isdigit() else re.fullmatch(r"[A-Z0-9]{6,20}", doc)):
        raise DatoInvalido("proveedor_doc", "El RUC no es válido." if len(doc) == 11 else "Revisa el documento.")
    return doc or None


def _proveedor(conn, doc, nombre, campo):
    """Busca por documento o, sin él, por el nombre exacto. Si no está, lo registra."""
    doc, nombre = _documento(doc), texto(nombre, 200)
    if not doc and not nombre:
        return None
    fila = conn.execute("SELECT id FROM proveedores WHERE doc=?", (doc,)).fetchone() if doc else conn.execute(
        "SELECT id FROM proveedores WHERE nombre=? COLLATE NOCASE ORDER BY doc IS NULL DESC LIMIT 1", (nombre,)).fetchone()
    if fila:
        return fila["id"]
    if not nombre:
        raise DatoInvalido(campo, "Escribe el nombre.")
    return conn.execute("INSERT INTO proveedores (doc, nombre, created_at, updated_at) VALUES (?,?,?,?)", (doc, nombre, ahora(), ahora())).lastrowid


def guardar_proveedor(proveedor_id, datos):
    doc, nombre = _documento(datos.get("doc")), texto(datos.get("nombre"), 200)
    if not nombre:
        raise DatoInvalido("nombre", "Escribe el nombre o la razón social.")
    cci = re.sub(r"\D", "", str(datos.get("cci") or ""))
    if cci and len(cci) != 20:
        raise DatoInvalido("cci", "El CCI tiene 20 dígitos.")
    valores = (doc, nombre, validar_email(datos["email"]) if datos.get("email") else None, texto(datos.get("banco"), 60) or None,
               texto(datos.get("cuenta"), 40) or None, cci or None, texto(datos.get("notas"), 500) or None, ahora())
    try:
        with transaccion() as conn:
            if not conn.execute("UPDATE proveedores SET doc=?, nombre=?, email=?, banco=?, cuenta=?, cci=?, notas=?, updated_at=? WHERE id=?",
                                (*valores, proveedor_id)).rowcount:
                raise DatoInvalido("", "El proveedor no existe.")
    except sqlite3.IntegrityError as exc:
        raise DatoInvalido("doc", "Otro proveedor ya tiene ese documento.") from exc


def guardar_categorias(lista):
    """Las que ya se usaron se ocultan en lugar de borrarse."""
    if not isinstance(lista, list) or not all(isinstance(c, dict) for c in lista):
        raise DatoInvalido("", "La lista no es válida.")
    try:
        with transaccion() as conn:
            for c in lista:
                nombre = texto(c.get("nombre"), 60)
                if not nombre:
                    raise DatoInvalido("", "Cada categoría necesita un nombre.")
                if c.get("id"):
                    conn.execute("UPDATE categorias_gasto SET nombre=?, activa=? WHERE id=?", (nombre, 1 if c.get("activa") else 0, int(c["id"])))
                else:
                    conn.execute("INSERT INTO categorias_gasto (nombre) VALUES (?)", (nombre,))
    except sqlite3.IntegrityError as exc:
        raise DatoInvalido("", "Hay dos categorías con el mismo nombre.") from exc


# ── Registrar ────────────────────────────────────────────────────────────────

def _positivo(valor, campo, nombre):
    monto = centimos(valor or 0)
    if monto < 0:
        raise DatoInvalido(campo, f"{nombre}: no puede ser negativo.")
    return monto


def guardar(gasto_id, datos, quien):
    concepto, tipo = texto(datos.get("concepto"), 300), datos.get("tipo_doc")
    if not concepto:
        raise DatoInvalido("concepto", "Escribe en qué se gastó.")
    if tipo not in TIPOS:
        raise DatoInvalido("tipo_doc", "Elige el tipo de comprobante.")
    fecha = fecha_valida(datos.get("fecha"))
    vence = fecha_valida(datos["vence_at"], "vence_at") if datos.get("vence_at") else None
    original = _positivo(datos.get("monto"), "monto", "Monto")
    if not original:
        raise DatoInvalido("monto", "El monto debe ser mayor que cero.")
    moneda, cambio, monto = "USD" if datos.get("moneda") == "USD" else "PEN", None, original
    if moneda == "USD":
        try:
            cambio = Decimal(str(datos.get("tipo_cambio") or "").replace(",", "."))
        except ArithmeticError as exc:
            raise DatoInvalido("tipo_cambio", "Escribe el tipo de cambio.") from exc
        if not cambio.is_finite() or not 1 < cambio < 20:
            raise DatoInvalido("tipo_cambio", "Revisa el tipo de cambio.")
        monto = int((original * cambio).quantize(Decimal(1), ROUND_HALF_UP))
    igv = _positivo(datos.get("igv"), "igv", "IGV") if tipo in CON_IGV else 0
    retencion = _positivo(datos.get("retencion"), "retencion", "Retención") if tipo == "rh" else 0
    if igv * 100 > monto * 20:
        raise DatoInvalido("igv", "El IGV no puede ser tanto para ese monto. Va en soles.")
    if retencion >= monto:
        raise DatoInvalido("retencion", "La retención no puede llegar al monto.")
    numero = re.sub(r"\s+", "", texto(datos.get("numero_doc"), 40)).upper() or None if tipo != "sin_comprobante" else None
    try:
        with transaccion() as conn:
            categoria = conn.execute("SELECT id FROM categorias_gasto WHERE id=?", (datos.get("categoria_id") or 0,)).fetchone()
            if not categoria:
                raise DatoInvalido("categoria_id", "Elige una categoría.")
            curso = conn.execute("SELECT id FROM courses WHERE id=?", (datos.get("curso_id") or 0,)).fetchone()
            campos = {
                "concepto": concepto, "categoria_id": categoria["id"], "curso_id": curso and curso["id"], "tipo_doc": tipo, "numero_doc": numero,
                "proveedor_id": _proveedor(conn, datos.get("proveedor_doc"), datos.get("proveedor"), "proveedor"),
                "reembolsar_a_id": _proveedor(conn, None, datos.get("reembolsar_a"), "reembolsar_a"), "fecha": fecha, "vence_at": vence,
                "moneda": moneda, "monto_original": original, "tipo_cambio": str(cambio) if cambio else None, "monto": monto, "igv": igv,
                "retencion": retencion, "notas": texto(datos.get("notas"), 1000) or None, "updated_at": ahora(),
            }
            if not gasto_id:
                campos.update(creado_por=quien, created_at=ahora())
                gasto_id = conn.execute(f"INSERT INTO gastos ({', '.join(campos)}) VALUES ({', '.join('?' * len(campos))})", tuple(campos.values())).lastrowid
                anotar(conn, quien, "Gasto registrado", f"{_ref(gasto_id)}: {concepto}")
                return gasto_id
            antes = conn.execute("SELECT * FROM gastos WHERE id=?", (gasto_id,)).fetchone()
            if not antes:
                raise DatoInvalido("", "El gasto no existe.")
            if antes["pago_id"]:
                for campo in ("monto", "retencion", "moneda", "monto_original"):
                    if antes[campo] != campos[campo]:
                        raise DatoInvalido("monto", "Ya está pagado. Para cambiar el monto, primero deshaz el pago.")
                if antes["reembolsar_a_id"] != campos["reembolsar_a_id"]:
                    raise DatoInvalido("reembolsar_a", "Ya está pagado. Para cambiar a quién se reembolsa, primero deshaz el pago.")
            conn.execute(f"UPDATE gastos SET {', '.join(f'{c}=?' for c in campos)} WHERE id=?", (*campos.values(), gasto_id))
            anotar(conn, quien, "Gasto editado", f"{_ref(gasto_id)}: {concepto}")
            return gasto_id
    except sqlite3.IntegrityError as exc:
        raise DatoInvalido("numero_doc", "Ese comprobante del proveedor ya está registrado en otro gasto.") from exc


def _ref(gasto_id):
    return f"G-{gasto_id:04d}"


def _gasto(conn, gasto_id):
    fila = conn.execute("SELECT * FROM gastos WHERE id=?", (gasto_id,)).fetchone()
    if not fila:
        raise DatoInvalido("", "El gasto no existe.")
    return fila


def eliminar(gasto_id, quien):
    with transaccion() as conn:
        g = _gasto(conn, gasto_id)
        if g["pago_id"]:
            raise DatoInvalido("", "Ya está pagado. Primero deshaz el pago.")
        conn.execute("DELETE FROM gastos WHERE id=?", (gasto_id,))
        anotar(conn, quien, "Gasto eliminado", f"{_ref(gasto_id)}: {g['concepto']}, S/ {g['monto'] / 100:.2f}")
    archivos.quitar(tipo="gasto", ref_id=gasto_id)


def adjuntar(gasto_id, nombre, crudo, quien):
    if not consultar("SELECT 1 FROM gastos WHERE id=?", (gasto_id,)):
        raise DatoInvalido("", "El gasto no existe.")
    nuevo = archivos.guardar("gasto", gasto_id, nombre, crudo, quien)
    with transaccion() as conn:
        conn.execute("UPDATE gastos SET updated_at=? WHERE id=?", (ahora(), gasto_id))
    return nuevo


# ── Pagar ────────────────────────────────────────────────────────────────────

def suma_en(gastos, moneda):
    """Lo que suman en la moneda de la cuenta de donde sale el dinero."""
    if moneda == "USD":
        if any(g["moneda"] != "USD" for g in gastos):
            raise DatoInvalido("cuenta_id", "Ese gasto es en soles: págalo desde una cuenta en soles.")
        return sum(g["monto_original"] for g in gastos)
    return sum(g["monto"] - g["retencion"] for g in gastos)


def crear_pago(conn, ids, *, fecha, medio, operacion, cuenta_id, moneda, monto, nota, quien):
    """Una operación del banco para uno o varios gastos del mismo beneficiario. Sin `monto`, lo que suman."""
    ids = list(dict.fromkeys(int(i) for i in ids or []))
    filas = conn.execute(f"SELECT * FROM gastos WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
    if not ids or len(filas) != len(ids):
        raise DatoInvalido("", "Elige los gastos que se pagan.")
    if any(g["pago_id"] for g in filas):
        raise DatoInvalido("", "Uno de esos gastos ya está pagado. Actualiza la lista.")
    beneficiarios = {g["reembolsar_a_id"] or g["proveedor_id"] for g in filas}
    if len(beneficiarios) > 1 or (len(filas) > 1 and beneficiarios == {None}):
        raise DatoInvalido("", "Una transferencia va a una sola persona o empresa. Registra un pago por cada una.")
    suma = suma_en(filas, moneda)
    monto = monto or suma
    if abs(monto - suma) > max(suma // 10, 2000):
        raise DatoInvalido("monto", f"Los gastos suman {suma / 100:.2f}. La diferencia es demasiado grande para ser una comisión.")
    llave = normal_operacion(operacion)
    if llave and any(normal_operacion(p["operacion"]) == llave for p in conn.execute(
            "SELECT operacion FROM pagos_gasto WHERE cuenta_id IS ? AND fecha=?", (cuenta_id, fecha))):
        raise DatoInvalido("operacion", "Esa operación ya está registrada en otro pago de ese día.")
    pago = conn.execute(
        "INSERT INTO pagos_gasto (fecha, monto, moneda, medio, operacion, cuenta_id, nota, creado_por, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (fecha, monto, moneda, medio, texto(operacion, 40) or None, cuenta_id, texto(nota, 300) or None, quien, ahora())).lastrowid
    conn.executemany("UPDATE gastos SET pago_id=?, updated_at=? WHERE id=?", [(pago, ahora(), i) for i in ids])
    anotar(conn, quien, "Gasto pagado", f"{', '.join(map(_ref, ids))}: {'US$' if moneda == 'USD' else 'S/'} {monto / 100:.2f}")
    return pago


def pagar(datos, quien):
    fecha, medio = fecha_valida(datos.get("fecha")), datos.get("medio")
    if fecha > hoy():
        raise DatoInvalido("fecha", "La fecha todavía no llega.")
    if medio not in MEDIOS:
        raise DatoInvalido("medio", "Elige cómo se pagó.")
    with transaccion() as conn:
        cuenta = conn.execute("SELECT * FROM cuentas_banco WHERE id=?", (datos.get("cuenta_id") or 0,)).fetchone() if medio != "efectivo" else None
        if medio != "efectivo" and not cuenta:
            raise DatoInvalido("cuenta_id", "Elige la cuenta de donde salió.")
        return crear_pago(conn, datos.get("gastos"), fecha=fecha, medio=medio, operacion=datos.get("operacion"), cuenta_id=cuenta and cuenta["id"],
                          moneda=cuenta["moneda"] if cuenta else "PEN", monto=centimos(datos["monto"]) if datos.get("monto") else None,
                          nota=datos.get("nota"), quien=quien)


def deshacer_pago(pago_id, quien):
    with transaccion() as conn:
        pago = conn.execute("SELECT * FROM pagos_gasto WHERE id=?", (pago_id,)).fetchone()
        if not pago:
            raise DatoInvalido("", "El pago no existe.")
        if conn.execute("SELECT 1 FROM conciliaciones_gasto WHERE pago_id=?", (pago_id,)).fetchone():
            raise DatoInvalido("", "Está unido a un movimiento del banco. Sepáralo primero en Bancos.")
        conn.execute("UPDATE gastos SET pago_id=NULL, updated_at=? WHERE pago_id=?", (ahora(), pago_id))
        conn.execute("DELETE FROM pagos_gasto WHERE id=?", (pago_id,))
        anotar(conn, quien, "Pago de gasto deshecho", f"Del {pago['fecha']}, {pago['monto'] / 100:.2f}")


def pagos(libres=False):
    """Pagos con sus gastos. `libres`: los que aún no se cruzan con el banco."""
    filas = consultar(
        "SELECT pg.*, x.movimiento_id FROM pagos_gasto pg LEFT JOIN conciliaciones_gasto x ON x.pago_id=pg.id "
        + ("WHERE x.movimiento_id IS NULL AND pg.medio <> 'efectivo' " if libres else "") + "ORDER BY pg.fecha DESC, pg.id DESC")
    por_pago = {}
    for g in consultar(
        "SELECT g.id, g.pago_id, g.concepto, g.numero_doc, g.monto, COALESCE(r.nombre, p.nombre) beneficiario FROM gastos g "
        "LEFT JOIN proveedores p ON p.id=g.proveedor_id LEFT JOIN proveedores r ON r.id=g.reembolsar_a_id WHERE g.pago_id IS NOT NULL ORDER BY g.id"
    ):
        por_pago.setdefault(g["pago_id"], []).append(g)
    for p in filas:
        p["gastos"] = por_pago.get(p["id"], [])
        p["beneficiario"] = next((g["beneficiario"] for g in p["gastos"] if g["beneficiario"]), "")
        p["concepto"] = "; ".join(g["concepto"] for g in p["gastos"])
    return filas


def por_atender():
    """Para Pendientes: lo que vence esta semana y lo que no tiene sustento."""
    limite = (date.fromisoformat(hoy()) + timedelta(days=7)).isoformat()
    filas = listar()
    corto = lambda g: {"gasto_id": g["id"], "alumno": g["proveedor"] or g["concepto"], "curso": g["concepto"], "monto": g["a_pagar"], "vence_at": g["vence_at"]}  # noqa: E731
    return {
        "gastos_por_pagar": [corto(g) for g in sorted(filas, key=lambda g: g["vence_at"] or "") if not g["pago_id"] and (g["vence_at"] or "9999") <= limite],
        "gastos_sin_sustento": [{**corto(g), "detalle": ", ".join(g["observaciones"])} for g in filas if g["observaciones"] and g["tipo_doc"] != "sin_comprobante"],
    }
