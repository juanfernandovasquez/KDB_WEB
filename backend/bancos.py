"""Movimientos del banco: carga desde Excel o CSV y cruce con los pagos.

El cruce propone, nunca decide: une por N.º de operación y monto exactos y lo confirma una persona.
"""
import csv
import hashlib
import io
import re
import unicodedata
import zipfile
from datetime import date, datetime

from cobranza_db import CATEGORIAS, _sincronizar, centimos, consultar, normal_operacion, transaccion
from cuentas_db import DatoInvalido, ahora, texto

# Encabezados con los que cada banco nombra lo mismo, sin tildes ni signos
COLUMNAS = {
    "fecha": ("fecha operacion", "f operacion", "fecha de operacion", "fecha", "fecha mov", "fecha movimiento"),
    "descripcion": ("descripcion", "concepto", "descripcion operacion", "detalle", "movimiento", "glosa"),
    "operacion": ("numero operacion", "n operacion", "no operacion", "nro operacion", "num operacion", "operacion", "num mvto", "n mov", "n doc", "nro doc", "numero de operacion", "referencia"),
    "monto": ("importe", "monto", "importe s", "monto s"),
    "cargo": ("cargo", "cargos", "debe", "retiros"),
    "abono": ("abono", "abonos", "haber", "depositos"),
    "saldo": ("saldo", "saldo contable", "saldo disponible"),
}
MAX_FILAS = 5000


def _plano(valor):
    s = unicodedata.normalize("NFKD", str(valor or "")).replace("º", "").replace("°", "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _filas(crudo):
    if crudo.startswith(b"PK"):
        from openpyxl import load_workbook

        try:
            hoja = load_workbook(io.BytesIO(crudo), data_only=True).worksheets[0]
            return [list(f) for f in hoja.iter_rows(values_only=True, max_row=MAX_FILAS + 50)]
        except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
            raise DatoInvalido("archivo", "No se pudo abrir el Excel. Descárgalo otra vez del banco.") from exc
    if crudo.startswith(b"\xd0\xcf\x11\xe0"):
        raise DatoInvalido("archivo", "Es un Excel antiguo (.xls). Ábrelo y guárdalo como .xlsx.")
    if crudo.startswith(b"%PDF") or b"\x00" in crudo[:2000]:
        raise DatoInvalido("archivo", "Sube los movimientos en Excel (.xlsx) o CSV.")
    try:
        contenido = crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        contenido = crudo.decode("cp1252", "replace")
    cabecera = contenido[:3000]
    separador = max(";,\t", key=cabecera.count)
    return list(csv.reader(io.StringIO(contenido), delimiter=separador))


def _fecha(valor):
    if isinstance(valor, datetime):
        return valor.date().isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    t = str(valor or "").strip()
    for formato in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y", "%d.%m.%Y"):
        try:
            return datetime.strptime(t[:10], formato).date().isoformat()
        except ValueError:
            continue
    return None


def _importe(valor):
    if valor in (None, "") or not re.search(r"\d", str(valor)):
        return 0
    if isinstance(valor, (int, float)):
        return centimos(valor)
    t = re.sub(r"[^\d.,\-()]", "", str(valor))
    negativo = "-" in t or t.startswith("(")
    t = re.sub(r"[\-()]", "", t)
    # El último signo es el decimal solo si le siguen dos cifras: 1.234,56 y 1,234.56
    decimal = re.search(r"[.,](\d{1,2})$", t)
    entero = re.sub(r"[.,]", "", t[: decimal.start()] if decimal else t)
    monto = centimos(f"{entero or 0}.{decimal.group(1) if decimal else 0}")
    return -monto if negativo else monto


def leer(crudo):
    filas = _filas(crudo)
    for n, fila in enumerate(filas[:40]):
        nombres = [_plano(c) for c in fila]
        # El orden de los sinónimos manda: «fecha operación» antes que «fecha»
        col = {k: next((nombres.index(s) for s in sinonimos if s in nombres), None) for k, sinonimos in COLUMNAS.items()}
        if col["fecha"] is not None and col["descripcion"] is not None and (col["monto"] is not None or col["abono"] is not None):
            break
    else:
        raise DatoInvalido("archivo", "No encontré las columnas de fecha, descripción e importe.")
    movimientos = []
    for numero, fila in enumerate(filas[n + 1:], n + 2):
        celda = lambda k: fila[col[k]] if col[k] is not None and col[k] < len(fila) else None  # noqa: B023,E731
        if not any(str(c or "").strip() for c in fila):
            continue
        fecha = _fecha(celda("fecha"))
        if not fecha:
            if str(celda("fecha") or "").strip()[:1].isdigit():
                raise DatoInvalido("archivo", f"Fila {numero}: no entiendo la fecha «{texto(celda('fecha'), 30)}».")
            continue  # totales y notas al pie
        monto = _importe(celda("monto")) if col["monto"] is not None else abs(_importe(celda("abono"))) - abs(_importe(celda("cargo")))
        if not monto:
            continue
        operacion = texto(celda("operacion"), 40)
        if isinstance(celda("operacion"), float):
            operacion = str(int(celda("operacion")))
        movimientos.append({
            "fecha": fecha, "descripcion": texto(celda("descripcion"), 200) or "Sin descripción",
            "operacion": operacion if normal_operacion(operacion) else None, "monto": monto,
            "saldo": _importe(celda("saldo")) if str(celda("saldo") or "").strip() else None,
        })
    if not movimientos:
        raise DatoInvalido("archivo", "El archivo no trae movimientos.")
    if len(movimientos) > MAX_FILAS:
        raise DatoInvalido("archivo", f"Son más de {MAX_FILAS} movimientos. Sube un período más corto.")
    return movimientos


def cargar(cuenta_id, crudo):
    movimientos, repetidos, nuevos = leer(crudo), {}, 0
    with transaccion() as conn:
        if not conn.execute("SELECT 1 FROM cuentas_banco WHERE id=?", (cuenta_id,)).fetchone():
            raise DatoInvalido("cuenta", "Elige la cuenta.")
        for m in movimientos:
            # Dos movimientos idénticos el mismo día son dos: el orden dentro del archivo los distingue
            base = f"{cuenta_id}|{m['fecha']}|{normal_operacion(m['operacion'])}|{m['monto']}|{_plano(m['descripcion'])}"
            repetidos[base] = repetidos.get(base, 0) + 1
            huella = hashlib.sha256(f"{base}|{repetidos[base]}".encode()).hexdigest()
            nuevos += conn.execute(
                "INSERT OR IGNORE INTO movimientos_banco (cuenta_id, fecha, descripcion, operacion, monto, saldo, huella, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (cuenta_id, m["fecha"], m["descripcion"], m["operacion"], m["monto"], m["saldo"], huella, ahora()),
            ).rowcount
    return {"leidos": len(movimientos), "nuevos": nuevos}


def _pagos_libres():
    return consultar(
        """
        SELECT pg.id, pg.order_id, pg.fecha, pg.monto, pg.medio, pg.operacion, pg.estado, o.course_title AS curso,
               p.nombres || ' ' || p.apellidos AS alumno, e.razon_social AS empresa
        FROM pagos pg JOIN orders o ON o.id=pg.order_id JOIN personas p ON p.id=o.persona_id LEFT JOIN empresas e ON e.id=o.empresa_id
        WHERE pg.estado <> 'rechazado' AND pg.medio <> 'efectivo' AND NOT EXISTS (SELECT 1 FROM conciliaciones c WHERE c.pago_id=pg.id)
        ORDER BY pg.id DESC
        """
    )


def tablero():
    movimientos = consultar(
        "SELECT m.*, c.banco, c.moneda FROM movimientos_banco m JOIN cuentas_banco c ON c.id=m.cuenta_id ORDER BY m.fecha DESC, m.id DESC"
    )
    unidos = {}
    for u in consultar(
        """
        SELECT x.movimiento_id, pg.id, pg.monto, pg.order_id, o.course_title AS curso, p.nombres || ' ' || p.apellidos AS alumno
        FROM conciliaciones x JOIN pagos pg ON pg.id=x.pago_id JOIN orders o ON o.id=pg.order_id JOIN personas p ON p.id=o.persona_id
        """
    ):
        unidos.setdefault(u["movimiento_id"], []).append(u)
    libres, por_llave = _pagos_libres(), {}
    for p in libres:
        if normal_operacion(p["operacion"]):
            por_llave.setdefault((normal_operacion(p["operacion"]), p["monto"]), []).append(p)
    veces = {}
    for m in movimientos:
        m["pagos"] = unidos.get(m["id"], [])
        m["estado"] = "conciliado" if m["pagos"] else "clasificado" if m["categoria"] else "pendiente"
        m["llave"] = (normal_operacion(m["operacion"]), m["monto"])
        if m["estado"] == "pendiente":
            veces[m["llave"]] = veces.get(m["llave"], 0) + 1
    for m in movimientos:
        llave = m.pop("llave")
        candidatos = por_llave.get(llave, []) if m["estado"] == "pendiente" and m["moneda"] == "PEN" else []
        # Si la misma llave sirve para dos pagos o dos movimientos, lo decide la persona
        m["propuesta"] = candidatos[0] if len(candidatos) == 1 and veces[llave] == 1 else None
    return {"cuentas": consultar("SELECT * FROM cuentas_banco WHERE activa=1 ORDER BY id"), "movimientos": movimientos,
            "pagos_libres": libres, "categorias": CATEGORIAS}


def conciliar(movimiento_id, pago_ids, quien):
    ids = {int(i) for i in pago_ids or []}
    if not ids:
        raise DatoInvalido("", "Elige al menos un pago.")
    with transaccion() as conn:
        mov = conn.execute(
            "SELECT m.*, c.moneda FROM movimientos_banco m JOIN cuentas_banco c ON c.id=m.cuenta_id WHERE m.id=?", (movimiento_id,)
        ).fetchone()
        if not mov or mov["monto"] <= 0 or mov["moneda"] != "PEN":
            raise DatoInvalido("", "Solo se une un abono en soles.")
        if mov["categoria"] or conn.execute("SELECT 1 FROM conciliaciones WHERE movimiento_id=?", (movimiento_id,)).fetchone():
            raise DatoInvalido("", "Ese movimiento ya está resuelto.")
        pagos = conn.execute(
            f"SELECT * FROM pagos WHERE id IN ({','.join('?' * len(ids))}) AND estado <> 'rechazado' "
            "AND id NOT IN (SELECT pago_id FROM conciliaciones)", tuple(ids),
        ).fetchall()
        if len(pagos) != len(ids):
            raise DatoInvalido("", "Uno de los pagos ya no está disponible. Actualiza la lista.")
        suma = sum(p["monto"] for p in pagos)
        if suma != mov["monto"]:
            raise DatoInvalido("", f"Los pagos suman S/ {suma / 100:.2f} y el abono es de S/ {mov['monto'] / 100:.2f}.")
        for p in pagos:
            conn.execute("INSERT INTO conciliaciones (pago_id, movimiento_id, hecho_por, created_at) VALUES (?,?,?,?)", (p["id"], movimiento_id, quien, ahora()))
            # Está en el banco: queda confirmado con la fecha y la operación reales
            conn.execute(
                "UPDATE pagos SET estado='confirmado', fecha=?, operacion=COALESCE(?, operacion), updated_at=? WHERE id=?",
                (mov["fecha"], mov["operacion"], ahora(), p["id"]),
            )
            pedido = conn.execute(
                "SELECT o.amount, (SELECT SUM(monto) FROM pagos WHERE order_id=o.id AND estado='confirmado') pagado FROM orders o WHERE o.id=?", (p["order_id"],)
            ).fetchone()
            if pedido["pagado"] > centimos(pedido["amount"]):
                raise DatoInvalido("", "Con ese pago el pedido quedaría pagado de más. Revisa si está repetido.")
            _sincronizar(conn, p["order_id"])
        return {p["order_id"] for p in pagos}


def separar(movimiento_id):
    """Deshace el cruce o la clasificación. El pago sigue confirmado."""
    with transaccion() as conn:
        conn.execute("DELETE FROM conciliaciones WHERE movimiento_id=?", (movimiento_id,))
        conn.execute("UPDATE movimientos_banco SET categoria=NULL, nota=NULL WHERE id=?", (movimiento_id,))


def clasificar(movimiento_id, categoria, nota):
    if categoria not in CATEGORIAS:
        raise DatoInvalido("categoria", "Elige una categoría.")
    with transaccion() as conn:
        if conn.execute("SELECT 1 FROM conciliaciones WHERE movimiento_id=?", (movimiento_id,)).fetchone():
            raise DatoInvalido("", "Ese movimiento ya está unido a un pago.")
        conn.execute("UPDATE movimientos_banco SET categoria=?, nota=? WHERE id=?", (categoria, texto(nota, 300) or None, movimiento_id))
