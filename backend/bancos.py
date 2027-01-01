"""Bancos: movimientos, estado de cuenta de cada mes y su cruce con lo que se cobra y lo que se gasta.

- El cruce propone, nunca decide: une por N.º de operación y monto exactos y lo confirma una persona.
- Un abono se une a pagos de pedidos; un cargo, a un pago de gastos. Lo demás se clasifica (comisión, ITF…).
- El mes cuadra cuando saldo inicial + movimientos = saldo final del estado de cuenta.
"""
import calendar
import csv
import hashlib
import io
import re
import unicodedata
import zipfile
from datetime import date, datetime

import archivos
import gastos
from cobranza_db import CATEGORIAS, _sincronizar, anotar, centimos, consultar, normal_operacion, transaccion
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
    # Muchos bancos listan primero lo último. Se guarda del más antiguo al más nuevo: así el saldo corre en orden
    saldos = [(m["saldo"], m["monto"]) for m in movimientos]
    if None not in [x[0] for x in saldos] and len(saldos) > 1:
        al_reves = all(a[0] - a[1] == b[0] for a, b in zip(saldos, saldos[1:])) and not all(a[0] + b[1] == b[0] for a, b in zip(saldos, saldos[1:]))
    else:
        al_reves = movimientos[0]["fecha"] > movimientos[-1]["fecha"]
    return movimientos[::-1] if al_reves else movimientos


def mes_valido(mes):
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", mes or ""):
        raise DatoInvalido("mes", "Elige un mes.")
    return f"{mes}-01", f"{mes}-{calendar.monthrange(int(mes[:4]), int(mes[5:]))[1]}"


def _regla(reglas, m):
    """Solo cargos: un abono siempre lo mira una persona."""
    plano = f" {_plano(m['descripcion'])} "
    return next((r["categoria"] for r in reglas if m["monto"] < 0 and f" {r['contiene']}" in plano), None)


def guardar_reglas(lista):
    """Reemplaza las reglas y las aplica a los cargos que siguen pendientes."""
    if not isinstance(lista, list) or not all(isinstance(r, dict) for r in lista) or len(lista) > 60:
        raise DatoInvalido("", "La lista no es válida.")
    reglas = {}
    for r in lista:
        contiene = _plano(r.get("contiene"))
        if len(contiene) < 3:
            raise DatoInvalido("", "Cada regla necesita al menos 3 letras.")
        if r.get("categoria") not in CATEGORIAS:
            raise DatoInvalido("", "Elige el tipo de cada regla.")
        reglas[contiene] = r["categoria"]
    with transaccion() as conn:
        conn.execute("DELETE FROM reglas_banco")
        conn.executemany("INSERT INTO reglas_banco (contiene, categoria) VALUES (?,?)", reglas.items())
        filas = conn.execute("SELECT * FROM reglas_banco ORDER BY id").fetchall()
        n = 0
        for m in conn.execute(f"SELECT * FROM movimientos_banco WHERE monto < 0 AND {_PENDIENTE}").fetchall():
            categoria = _regla(filas, m)
            if categoria:
                n += conn.execute("UPDATE movimientos_banco SET categoria=?, nota='Por regla' WHERE id=?", (categoria, m["id"])).rowcount
    return n


_PENDIENTE = "categoria IS NULL AND id NOT IN (SELECT movimiento_id FROM conciliaciones) AND id NOT IN (SELECT movimiento_id FROM conciliaciones_gasto)"


def cargar(cuenta_id, crudo, quien=None):
    movimientos, repetidos, nuevos = leer(crudo), {}, 0
    with transaccion() as conn:
        if not conn.execute("SELECT 1 FROM cuentas_banco WHERE id=?", (cuenta_id,)).fetchone():
            raise DatoInvalido("cuenta", "Elige la cuenta.")
        reglas = conn.execute("SELECT * FROM reglas_banco ORDER BY id").fetchall()
        for m in movimientos:
            categoria = _regla(reglas, m)
            # Dos movimientos idénticos el mismo día son dos: el orden dentro del archivo los distingue
            base = f"{cuenta_id}|{m['fecha']}|{normal_operacion(m['operacion'])}|{m['monto']}|{_plano(m['descripcion'])}"
            repetidos[base] = repetidos.get(base, 0) + 1
            huella = hashlib.sha256(f"{base}|{repetidos[base]}".encode()).hexdigest()
            nuevos += conn.execute(
                "INSERT OR IGNORE INTO movimientos_banco (cuenta_id, fecha, descripcion, operacion, monto, saldo, huella, categoria, nota, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (cuenta_id, m["fecha"], m["descripcion"], m["operacion"], m["monto"], m["saldo"], huella, categoria, "Por regla" if categoria else None, ahora()),
            ).rowcount
        if nuevos:
            anotar(conn, quien, "Movimientos del banco cargados", f"{nuevos} de {len(movimientos)}")
    return {"leidos": len(movimientos), "nuevos": nuevos, "mes": movimientos[-1]["fecha"][:7]}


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


def meses(cuenta_id):
    """Cada mes de la cuenta: lo que dice el estado de cuenta, lo que suman sus movimientos y si cuadra."""
    res = {}
    for m in consultar(f"SELECT substr(fecha,1,7) mes, monto, saldo, CASE WHEN {_PENDIENTE} THEN 1 ELSE 0 END pendiente "
                       "FROM movimientos_banco WHERE cuenta_id=? ORDER BY fecha, id", (cuenta_id,)):
        r = res.setdefault(m["mes"], {"mes": m["mes"], "n": 0, "abonos": 0, "cargos": 0, "pendientes": 0, "primero": m})
        r["n"] += 1
        r["pendientes"] += m["pendiente"]
        r["abonos" if m["monto"] > 0 else "cargos"] += abs(m["monto"])
        r["ultimo"] = m
    oficiales = {e["mes"]: e for e in consultar("SELECT * FROM estados_cuenta WHERE cuenta_id=?", (cuenta_id,))}
    for mes in oficiales:
        res.setdefault(mes, {"mes": mes, "n": 0, "abonos": 0, "cargos": 0, "pendientes": 0})
    adjuntos, previo = archivos.de("estado_cuenta"), None
    for mes in sorted(res):
        r, e = res[mes], oficiales.get(mes)
        primero, ultimo = r.pop("primero", None), r.pop("ultimo", None)
        r["archivos"] = adjuntos.get(e["id"], []) if e else []
        r["oficial"] = bool(e)
        seguido = previo if previo and _mes_siguiente(previo["mes"]) == mes else None
        r["inicial"] = e["saldo_inicial"] if e else seguido["final"] if seguido and seguido["final"] is not None else (
            primero["saldo"] - primero["monto"] if primero and primero["saldo"] is not None else None)
        suma = None if r["inicial"] is None else r["inicial"] + r["abonos"] - r["cargos"]
        contra = e["saldo_final"] if e else ultimo["saldo"] if ultimo else None
        r["final"] = contra if contra is not None else suma
        r["diferencia"] = None if suma is None or contra is None else contra - suma
        r["salto"] = r["inicial"] - seguido["final"] if e and seguido and seguido["final"] is not None else 0
        r["estado"] = "no_cuadra" if r["diferencia"] or r["salto"] else "cuadra" if e else "por_confirmar"
        previo = r
    return [res[m] for m in sorted(res, reverse=True)]


def _mes_siguiente(mes):
    anio, n = int(mes[:4]), int(mes[5:])
    return f"{anio + n // 12}-{n % 12 + 1:02d}"


def guardar_estado(cuenta_id, mes, datos, quien):
    mes_valido(mes)
    inicial, final = centimos(datos.get("saldo_inicial")), centimos(datos.get("saldo_final"))
    with transaccion() as conn:
        if not conn.execute("SELECT 1 FROM cuentas_banco WHERE id=?", (cuenta_id,)).fetchone():
            raise DatoInvalido("", "La cuenta no existe.")
        conn.execute(
            "INSERT INTO estados_cuenta (cuenta_id, mes, saldo_inicial, saldo_final, creado_por, updated_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(cuenta_id, mes) DO UPDATE SET saldo_inicial=excluded.saldo_inicial, saldo_final=excluded.saldo_final, updated_at=excluded.updated_at",
            (cuenta_id, mes, inicial, final, quien, ahora()))
        anotar(conn, quien, "Estado de cuenta registrado", f"{mes}: de {inicial / 100:.2f} a {final / 100:.2f}")
        return conn.execute("SELECT id FROM estados_cuenta WHERE cuenta_id=? AND mes=?", (cuenta_id, mes)).fetchone()["id"]


def quitar_mes(cuenta_id, mes, quien):
    """Para un archivo cargado en la cuenta equivocada. Con algo cruzado no se borra."""
    desde, hasta = mes_valido(mes)
    with transaccion() as conn:
        ids = "SELECT id FROM movimientos_banco WHERE cuenta_id=? AND fecha BETWEEN ? AND ?"
        args = (cuenta_id, desde, hasta)
        if any(conn.execute(f"SELECT 1 FROM {t} WHERE movimiento_id IN ({ids})", args).fetchone() for t in ("conciliaciones", "conciliaciones_gasto")):
            raise DatoInvalido("", "Ese mes tiene movimientos cruzados. Deshaz primero esos cruces.")
        n = conn.execute(f"DELETE FROM movimientos_banco WHERE id IN ({ids})", args).rowcount
        anotar(conn, quien, "Movimientos del banco quitados", f"{mes}: {n}")
    return n


def _unica(movimiento, candidatos, veces):
    """La misma llave en dos pagos o en dos movimientos la resuelve una persona."""
    return candidatos[0] if len(candidatos) == 1 and veces.get(movimiento) == 1 else None


def tablero(cuenta_id=None, mes=None):
    cuentas = consultar("SELECT * FROM cuentas_banco WHERE activa=1 ORDER BY id")
    for c in cuentas:
        c["meses"] = meses(c["id"])
    cuenta = next((c for c in cuentas if c["id"] == cuenta_id), cuentas[0] if cuentas else None)
    base = {"cuentas": cuentas, "categorias": CATEGORIAS, "reglas": consultar("SELECT contiene, categoria FROM reglas_banco ORDER BY id"),
            "cuenta": cuenta and cuenta["id"], "mes": None, "movimientos": [], "pagos_libres": [], "pagos_gasto": [], "por_pagar": [], "fuera": {"cobros": [], "gastos": []}}
    if not cuenta or not (mes or cuenta["meses"]):
        return base
    mes = mes or cuenta["meses"][0]["mes"]
    desde, hasta = mes_valido(mes)
    movimientos = consultar(
        "SELECT m.*, c.banco, c.moneda FROM movimientos_banco m JOIN cuentas_banco c ON c.id=m.cuenta_id "
        "WHERE m.cuenta_id=? AND m.fecha BETWEEN ? AND ? ORDER BY m.fecha DESC, m.id DESC", (cuenta["id"], desde, hasta))
    unidos = {}
    for u in consultar(
        """
        SELECT x.movimiento_id, pg.id, pg.monto, pg.order_id, o.course_title AS curso, p.nombres || ' ' || p.apellidos AS alumno
        FROM conciliaciones x JOIN pagos pg ON pg.id=x.pago_id JOIN orders o ON o.id=pg.order_id JOIN personas p ON p.id=o.persona_id
        """
    ):
        unidos.setdefault(u["movimiento_id"], []).append(u)
    pagados = gastos.pagos()
    de_gasto = {p["movimiento_id"]: p for p in pagados if p["movimiento_id"]}
    libres, salidas = _pagos_libres(), [p for p in pagados if not p["movimiento_id"] and p["medio"] != "efectivo"]
    llaves, veces = {}, {}
    for p in [{**p, "moneda": "PEN", "signo": 1} for p in libres] + [{**p, "signo": -1} for p in salidas]:
        if normal_operacion(p["operacion"]):
            llaves.setdefault((p["moneda"], normal_operacion(p["operacion"]), p["signo"] * p["monto"]), []).append(p)
    llave = lambda m: (m["moneda"], normal_operacion(m["operacion"]), m["monto"])  # noqa: E731
    for m in consultar(f"SELECT m.operacion, m.monto, c.moneda FROM movimientos_banco m JOIN cuentas_banco c ON c.id=m.cuenta_id WHERE m.id IN (SELECT id FROM movimientos_banco WHERE {_PENDIENTE})"):
        veces[llave(m)] = veces.get(llave(m), 0) + 1
    for m in movimientos:
        m["pagos"], m["pago_gasto"] = unidos.get(m["id"], []), de_gasto.get(m["id"])
        m["estado"] = "conciliado" if m["pagos"] or m["pago_gasto"] else "clasificado" if m["categoria"] else "pendiente"
        m["propuesta"] = _unica(llave(m), llaves.get(llave(m), []), veces) if m["estado"] == "pendiente" else None
    en_mes = lambda p: p["estado"] == "confirmado" and desde <= (p["fecha"] or "") <= hasta  # noqa: E731
    return {**base, "mes": mes, "movimientos": movimientos, "pagos_libres": libres, "pagos_gasto": salidas,
            "por_pagar": [g for g in gastos.listar() if not g["pago_id"]],
            # La otra mitad del cuadre: lo registrado que el banco no muestra
            "fuera": {"cobros": [p for p in libres if en_mes(p)] if cuenta["moneda"] == "PEN" else [],
                      "gastos": [p for p in salidas if p["cuenta_id"] == cuenta["id"] and desde <= p["fecha"] <= hasta]}}


def conciliar_gasto(movimiento_id, datos, quien):
    """Une un cargo con un pago ya registrado, o paga con él los gastos elegidos."""
    with transaccion() as conn:
        mov = conn.execute(
            f"SELECT m.*, c.moneda FROM movimientos_banco m JOIN cuentas_banco c ON c.id=m.cuenta_id WHERE m.id=? AND m.id IN (SELECT id FROM movimientos_banco WHERE {_PENDIENTE})",
            (movimiento_id,)).fetchone()
        if not mov or mov["monto"] >= 0:
            raise DatoInvalido("", "Ese cargo ya está resuelto o no es una salida de dinero.")
        pago_id = datos.get("pago")
        if pago_id:
            pago = conn.execute("SELECT * FROM pagos_gasto WHERE id=? AND id NOT IN (SELECT pago_id FROM conciliaciones_gasto)", (pago_id,)).fetchone()
            if not pago:
                raise DatoInvalido("", "Ese pago ya no está disponible. Actualiza la lista.")
            if pago["moneda"] != mov["moneda"] or pago["monto"] != -mov["monto"]:
                raise DatoInvalido("", f"El pago es de {pago['monto'] / 100:.2f} y el cargo de {-mov['monto'] / 100:.2f}.")
            conn.execute("UPDATE pagos_gasto SET fecha=?, operacion=COALESCE(?, operacion), cuenta_id=? WHERE id=?",
                         (mov["fecha"], mov["operacion"], mov["cuenta_id"], pago_id))
        else:
            pago_id = gastos.crear_pago(conn, datos.get("gastos"), fecha=mov["fecha"], medio="transferencia", operacion=mov["operacion"],
                                        cuenta_id=mov["cuenta_id"], moneda=mov["moneda"], monto=-mov["monto"], nota=None, quien=quien)
        conn.execute("INSERT INTO conciliaciones_gasto (pago_id, movimiento_id, hecho_por, created_at) VALUES (?,?,?,?)", (pago_id, movimiento_id, quien, ahora()))
        return pago_id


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
        conn.execute("DELETE FROM conciliaciones_gasto WHERE movimiento_id=?", (movimiento_id,))
        conn.execute("UPDATE movimientos_banco SET categoria=NULL, nota=NULL WHERE id=?", (movimiento_id,))


def clasificar(movimiento_id, categoria, nota):
    if categoria not in CATEGORIAS:
        raise DatoInvalido("categoria", "Elige una categoría.")
    with transaccion() as conn:
        if any(conn.execute(f"SELECT 1 FROM {t} WHERE movimiento_id=?", (movimiento_id,)).fetchone() for t in ("conciliaciones", "conciliaciones_gasto")):
            raise DatoInvalido("", "Ese movimiento ya está unido a un pago.")
        conn.execute("UPDATE movimientos_banco SET categoria=?, nota=? WHERE id=?", (categoria, texto(nota, 300) or None, movimiento_id))
