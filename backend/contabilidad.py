"""Contabilidad del mes: qué falta, cuánto hubo, y el paquete para el contador (Excel y sustentos).

Ventas y compras van por la fecha del documento; cobros y pagos, por la fecha en que se movió el dinero.
Lo emitido de prueba nunca cuenta: no existe para SUNAT.
"""
import io
import re
import tempfile
import zipfile
from datetime import date

import archivos
import bancos
import cobranza_db as cob
import comprobantes as comp
import gastos
from bancos import CATEGORIAS, mes_valido
from cobranza_db import MEDIOS, anotar, consultar, emisor, transaccion
from comprobantes import numero
from cuentas_db import ahora, texto

_TIPOS = {"factura": "Factura", "boleta": "Boleta", "nota_credito": "Nota de crédito"}


def _hoja(wb, titulo, columnas, filas, sumas=()):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    ws = wb.create_sheet(titulo)
    ws.append([c for c, _ in columnas])
    for n, (_, ancho) in enumerate(columnas, 1):
        celda = ws.cell(1, n)
        celda.font, celda.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", start_color="05186D")
        celda.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(n)].width = ancho
    for fila in filas:
        ws.append(list(fila))
        for celda in ws[ws.max_row]:
            if isinstance(celda.value, date):
                celda.number_format = "dd/mm/yyyy"
            elif isinstance(celda.value, float):
                celda.number_format = "#,##0.00"
            elif isinstance(celda.value, str) and celda.value[:1] in "=+-@":
                celda.data_type = "s"  # texto de fuera: nunca una fórmula
    ultima = ws.max_row
    if filas and sumas:
        ws.cell(ultima + 1, 1, "Total").font = Font(bold=True)
        for n in sumas:
            letra = get_column_letter(n)
            celda = ws.cell(ultima + 1, n, f"=SUM({letra}2:{letra}{ultima})")
            celda.font, celda.number_format = Font(bold=True), "#,##0.00"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(columnas))}{ultima}"
    ws.page_setup.orientation, ws.page_setup.fitToHeight = "landscape", 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def _f(iso):
    return date.fromisoformat(iso) if iso else None


def _ventas(desde, hasta):
    return consultar(
        """
        SELECT c.*, r.serie rs, r.correlativo rc, r.fecha_emision rf,
          (SELECT GROUP_CONCAT(descripcion, '; ') FROM comprobante_lineas WHERE comprobante_id=c.id) detalle,
          (SELECT GROUP_CONCAT(DISTINCT pg.fecha) FROM comprobante_lineas l JOIN pagos pg ON pg.order_id=l.order_id AND pg.estado='confirmado' WHERE l.comprobante_id=c.id) cobros,
          (SELECT GROUP_CONCAT(DISTINCT pg.operacion) FROM comprobante_lineas l JOIN pagos pg ON pg.order_id=l.order_id AND pg.estado='confirmado' WHERE l.comprobante_id=c.id) operaciones
        FROM comprobantes c LEFT JOIN comprobantes r ON r.id=c.ref_id
        WHERE c.estado='emitido' AND c.modo='real' AND c.fecha_emision BETWEEN ? AND ? ORDER BY c.fecha_emision, c.tipo, c.serie, c.correlativo
        """, (desde, hasta))


def _cobros(desde, hasta):
    return consultar(
        """
        SELECT pg.*, o.course_title curso, p.nombres || ' ' || p.apellidos alumno, e.razon_social empresa, m.fecha mf, b.banco, b.numero cuenta
        FROM pagos pg JOIN orders o ON o.id=pg.order_id JOIN personas p ON p.id=o.persona_id LEFT JOIN empresas e ON e.id=o.empresa_id
        LEFT JOIN conciliaciones x ON x.pago_id=pg.id LEFT JOIN movimientos_banco m ON m.id=x.movimiento_id LEFT JOIN cuentas_banco b ON b.id=m.cuenta_id
        WHERE pg.estado='confirmado' AND pg.fecha BETWEEN ? AND ? ORDER BY pg.fecha, pg.id
        """, (desde, hasta))


def _sin_comprobante(desde, hasta):
    return consultar(
        f"SELECT DISTINCT o.id FROM pagos pg JOIN orders o ON o.id=pg.order_id WHERE pg.estado='confirmado' AND pg.fecha BETWEEN ? AND ? "
        f"AND COALESCE(o.comprobante_number,'')='' AND o.id NOT IN (SELECT order_id FROM ({cob._VIGENTES}) WHERE estado='emitido' AND modo='real')", (desde, hasta))


# ── Seguimiento ──────────────────────────────────────────────────────────────

def seguimiento(mes):
    """Las cifras del mes y la lista de lo que falta para entregarlo."""
    desde, hasta = mes_valido(mes)
    ventas, cobros = _ventas(desde, hasta), _cobros(desde, hasta)
    signo = lambda c: -1 if c["tipo"] == "nota_credito" else 1  # noqa: E731
    todos = gastos.listar()
    compras = [g for g in todos if desde <= g["fecha"] <= hasta]
    pagados = [g for g in todos if g["pago_id"] and desde <= g["pagado_at"] <= hasta]
    banco = consultar(
        "SELECT categoria, SUM(monto) t FROM movimientos_banco m JOIN cuentas_banco c ON c.id=m.cuenta_id "
        "WHERE c.moneda='PEN' AND categoria IS NOT NULL AND categoria <> 'propia' AND fecha BETWEEN ? AND ? GROUP BY categoria", (desde, hasta))
    cargos_banco = sum(-b["t"] for b in banco if b["t"] < 0)
    otros = sum(b["t"] for b in banco if b["t"] > 0)
    totales = {
        "ventas": sum(signo(c) * c["total"] for c in ventas), "ventas_igv": sum(signo(c) * c["igv"] for c in ventas),
        "compras": sum(g["monto"] for g in compras), "compras_igv": sum(g["igv"] for g in compras),
        "cobrado": sum(p["monto"] for p in cobros) + otros, "pagado": sum(g["a_pagar"] for g in pagados) + cargos_banco,
    }
    totales["igv"] = totales["ventas_igv"] - totales["compras_igv"]
    totales["resultado"] = totales["cobrado"] - totales["pagado"]

    control = []

    def falta(titulo, n, ir, ayuda):
        control.append({"titulo": titulo, "n": n, "ir": ir, "ayuda": ayuda})

    falta("Cobros sin comprobante", len(_sin_comprobante(desde, hasta)), "comprobantes", "Emítelos desde «Por emitir» o trae su XML del portal de SUNAT.")
    dudosos = consultar("SELECT COUNT(*) n FROM comprobantes WHERE modo='real' AND estado IN ('enviando','por_verificar','rechazado') AND fecha_emision BETWEEN ? AND ?", (desde, hasta))
    falta("Comprobantes sin respuesta de SUNAT", dudosos[0]["n"], "comprobantes", "Usa «Verificar» en Comprobantes.")
    falta("Gastos con sustento incompleto", sum(1 for g in compras if g["observaciones"]), "gastos", "Falta el número, el RUC o el archivo.")
    for cuenta in bancos.tablero()["cuentas"]:
        m = next((x for x in cuenta["meses"] if x["mes"] == mes), None)
        nombre = f"{cuenta['banco']} {cuenta['numero'][-4:]}"
        if not m or not m["n"] and not m["oficial"]:
            falta(f"{nombre}: faltan los movimientos", 1, "bancos", "Sube el archivo que descargas del banco.")
            continue
        falta(f"{nombre}: movimientos sin identificar", m["pendientes"], "bancos", "Únelos con su pago o gasto, o indica qué son.")
        falta(f"{nombre}: {'el saldo no cuadra' if m['estado'] == 'no_cuadra' else 'estado de cuenta'}", 0 if m["estado"] == "cuadra" and m["archivos"] else 1, "bancos",
              "Registra los saldos y adjunta el estado de cuenta en PDF.")
    sueltos = sum(1 for p in cobros if not p["mf"] and p["medio"] != "efectivo") + len({g["pago_id"] for g in pagados if not g["movimiento_id"] and g["medio"] != "efectivo"})
    falta("Cobros y pagos que no están en el banco", sueltos, "bancos", "Registrados aquí, sin su movimiento.")

    entregas = consultar("SELECT * FROM entregas_contables WHERE mes=? ORDER BY id DESC", (mes,))
    nuevos = 0
    if entregas:
        corte = entregas[0]["created_at"]
        nuevos = (sum(1 for c in ventas if c["updated_at"] > corte) + sum(1 for g in compras if g["updated_at"] > corte) + sum(1 for p in cobros if p["updated_at"] > corte))
    return {"mes": mes, "totales": totales, "control": control, "faltan": sum(1 for c in control if c["n"]), "entregas": entregas, "nuevos": nuevos,
            "documentos": {"ventas": len(ventas), "compras": len(compras)}}


def anio(valor):
    """Un renglón por mes con algo registrado, para ver de un vistazo cuáles faltan entregar."""
    meses = [f"{int(valor):04d}-{n:02d}" for n in range(1, 13)]
    filas = [seguimiento(m) for m in meses if m <= cob.hoy()[:7]]
    return [{k: f[k] for k in ("mes", "totales", "faltan", "nuevos")} | {"entregado_at": f["entregas"][0]["created_at"] if f["entregas"] else None}
            for f in filas if any(f["totales"].values()) or f["entregas"] or f["mes"] == cob.hoy()[:7]][::-1]


def por_curso():
    """Lo que dejó cada curso desde el inicio: cobrado menos los gastos que se le asignaron."""
    return consultar(
        """
        SELECT c.id, c.title curso,
          (SELECT COUNT(*) FROM orders WHERE course_id=c.id AND status='paid') alumnos,
          (SELECT COALESCE(SUM(pg.monto),0) FROM pagos pg JOIN orders o ON o.id=pg.order_id WHERE o.course_id=c.id AND pg.estado='confirmado') cobrado,
          (SELECT COALESCE(SUM(monto),0) FROM gastos WHERE curso_id=c.id) gastado
        FROM courses c ORDER BY cobrado DESC, c.title""")


def entregar(mes, nota, quien):
    mes_valido(mes)
    with transaccion() as conn:
        conn.execute("INSERT INTO entregas_contables (mes, nota, quien, created_at) VALUES (?,?,?,?)", (mes, texto(nota, 300) or None, quien, ahora()))
        anotar(conn, quien, "Mes entregado al contador", mes)


# ── Descargas ────────────────────────────────────────────────────────────────

def _resumen(wb, mes, e, s):
    from openpyxl.styles import Font

    ws = wb.create_sheet("Resumen")
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 46, 16, 56
    t = s["totales"]
    filas = [(f"{e['razon_social']}, RUC {e['ruc']}", None, None), (f"Contabilidad de {mes[5:]}/{mes[:4]}, en soles", None, None), (None, None, None),
             ("Ventas con comprobante", t["ventas"], None), ("IGV de ventas", t["ventas_igv"], None), ("Compras y gastos", t["compras"], None),
             ("IGV de compras", t["compras_igv"], "Solo facturas y recibos de servicios"), ("Diferencia de IGV", t["igv"], "Referencial: el contador decide qué crédito aplica"),
             ("Cobrado", t["cobrado"], "Por la fecha en que entró el dinero"), ("Pagado", t["pagado"], "Incluye comisiones e ITF"), ("Cobrado menos pagado", t["resultado"], None),
             (None, None, None), ("Pendiente de completar", "Cantidad", None)]
    for etiqueta, valor, nota in filas:
        ws.append([etiqueta, valor / 100 if isinstance(valor, int) else valor, nota])
        if isinstance(valor, int):
            ws.cell(ws.max_row, 2).number_format = "#,##0.00"
    for c in s["control"]:
        if c["n"]:
            ws.append([c["titulo"], c["n"], c["ayuda"]])
    if not s["faltan"]:
        ws.append(["Nada: el mes está completo", None, None])
    for fila in (1, 2, 13):
        ws.cell(fila, 1).font = Font(bold=True)
    ws.page_setup.fitToHeight, ws.sheet_properties.pageSetUpPr.fitToPage = 0, True


def libro(mes):
    from openpyxl import Workbook

    desde, hasta = mes_valido(mes)
    e, wb = emisor(), Workbook()
    wb.remove(wb.active)
    _resumen(wb, mes, e, seguimiento(mes))

    filas = []
    for c in _ventas(desde, hasta):
        signo = -1 if c["tipo"] == "nota_credito" else 1
        filas.append((
            _f(c["fecha_emision"]), _TIPOS[c["tipo"]], numero(c), "Plataforma" if c["origen"] == "plataforma" else "Portal SUNAT", c["cliente_tipo_doc"], c["cliente_doc"],
            c["cliente_nombre"], c["detalle"], signo * c["base"] / 100, signo * c["igv"] / 100, signo * c["total"] / 100,
            "" if signo < 0 else "Crédito" if c["forma_pago"] == "credito" else "Contado", _f(c["vence_at"]),
            "" if signo < 0 else c["cobros"], "" if signo < 0 else c["operaciones"],
            numero({"serie": c["rs"], "correlativo": c["rc"]}), _f(c["rf"]), c["motivo"] or "",
        ))
    _hoja(wb, "Registro de ventas", (
        ("Fecha de emisión", 12), ("Tipo", 15), ("Número", 16), ("Emitido en", 13), ("Documento", 11), ("N.º documento", 14), ("Cliente", 36), ("Detalle", 50),
        ("Valor de venta S/", 13), ("IGV S/", 11), ("Total S/", 12), ("Forma de pago", 12), ("Vence", 12), ("Fecha de cobro", 14),
        ("N.º de operación", 18), ("Modifica a", 16), ("Fecha del modificado", 13), ("Motivo", 26)), filas, (9, 10, 11))

    todos = gastos.listar()
    _hoja(wb, "Registro de compras", (
        ("Fecha del documento", 12), ("Gasto", 10), ("Tipo", 22), ("Número", 18), ("N.º documento", 14), ("Proveedor", 36), ("Concepto", 46), ("Categoría", 24), ("Curso", 32),
        ("Valor de compra S/", 13), ("IGV S/", 11), ("Total S/", 12), ("Retención S/", 12), ("Moneda", 9), ("Monto original", 13), ("Tipo de cambio", 10),
        ("Fecha de pago", 12), ("N.º de operación", 18), ("En el banco", 12), ("Archivos", 30), ("Por completar", 40)), [
        (_f(g["fecha"]), gastos._ref(g["id"]), gastos.TIPOS[g["tipo_doc"]], g["numero_doc"] or "", g["proveedor_doc"] or "", g["proveedor"] or "", g["concepto"],
         g["categoria"] or "", g["curso"] or "", (g["monto"] - g["igv"]) / 100, g["igv"] / 100, g["monto"] / 100, g["retencion"] / 100, g["moneda"], g["monto_original"] / 100,
         float(g["tipo_cambio"]) if g["tipo_cambio"] else "", _f(g["pagado_at"]) or "Por pagar", g["operacion"] or "", _f(g["banco_at"]) or "",
         ", ".join(a["nombre"] for a in g["archivos"]), ", ".join(g["observaciones"]))
        for g in sorted(todos, key=lambda g: (g["fecha"], g["id"])) if desde <= g["fecha"] <= hasta], (10, 11, 12, 13))

    _hoja(wb, "Cobros", (
        ("Fecha", 12), ("Pedido", 11), ("Alumno", 32), ("Empresa", 32), ("Curso", 40), ("Medio", 14), ("N.º de operación", 18), ("Monto S/", 12),
        ("En el banco", 14), ("Cuenta", 26)), [
        (_f(p["fecha"]), f"ORD-{p['order_id']:04d}", p["alumno"], p["empresa"] or "", p["curso"], MEDIOS[p["medio"]], p["operacion"] or "",
         p["monto"] / 100, _f(p["mf"]) or "Sin cruzar", f"{p['banco']} {p['cuenta']}" if p["banco"] else "") for p in _cobros(desde, hasta)], (8,))

    cuentas = {c["id"]: c for c in bancos.tablero()["cuentas"]}
    _hoja(wb, "Pagos de gastos", (
        ("Fecha", 12), ("Beneficiario", 36), ("Concepto", 50), ("Gastos", 20), ("Medio", 14), ("N.º de operación", 18), ("Moneda", 9), ("Monto", 12), ("Cuenta", 28), ("En el banco", 12)), [
        (_f(p["fecha"]), p["beneficiario"], p["concepto"], ", ".join(gastos._ref(g["id"]) for g in p["gastos"]), MEDIOS[p["medio"]], p["operacion"] or "", p["moneda"], p["monto"] / 100,
         f"{cuentas[p['cuenta_id']]['banco']} {cuentas[p['cuenta_id']]['numero']}" if p["cuenta_id"] in cuentas else "", "Sí" if p["movimiento_id"] else "Sin cruzar")
        for p in reversed(gastos.pagos()) if desde <= p["fecha"] <= hasta])

    for cuenta in cuentas.values():
        m = next((x for x in cuenta["meses"] if x["mes"] == mes), None)
        if m:
            _hoja_banco(wb, cuenta, m)
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue(), f"Contabilidad_{e['ruc']}_{mes}.xlsx"


def _hoja_banco(wb, cuenta, m):
    from openpyxl.styles import Font

    movimientos = bancos.tablero(cuenta["id"], m["mes"])["movimientos"][::-1]

    def corresponde(x):
        if x["pagos"]:
            return "Cobro", ", ".join(f"ORD-{p['order_id']:04d} {p['alumno']}" for p in x["pagos"])
        if x["pago_gasto"]:
            p = x["pago_gasto"]
            return "Gasto", f"{p['beneficiario']}: " + "; ".join(f"{gastos._ref(g['id'])} {g['numero_doc'] or g['concepto']}" for g in p["gastos"])
        return (CATEGORIAS[x["categoria"]], x["nota"] or "") if x["categoria"] in CATEGORIAS else ("Pendiente", "")

    nombre = re.sub(r"[\\/*?:\[\]]", "", f"{cuenta['banco'][:16]} {cuenta['numero'][-4:]} {cuenta['moneda']}")
    _hoja(wb, nombre, (("Fecha", 12), ("Descripción", 50), ("N.º de operación", 18), ("Cargo", 13), ("Abono", 13), ("Saldo según el banco", 14), ("Tipo", 20), ("Corresponde a", 60)), [
        (_f(x["fecha"]), x["descripcion"], x["operacion"] or "", -x["monto"] / 100 if x["monto"] < 0 else None, x["monto"] / 100 if x["monto"] > 0 else None,
         x["saldo"] / 100 if x["saldo"] is not None else None, *corresponde(x)) for x in movimientos], (4, 5))
    ws = wb[nombre]
    fin = ws.max_row
    total = fin if movimientos else None
    valor = lambda v: v / 100 if v is not None else "Sin registrar"  # noqa: E731
    ws.append([])
    ws.append(["", "Saldo inicial", "", valor(m["inicial"])])
    ws.append(["", "Saldo calculado", "", f"=D{fin + 2}+E{total}-D{total}" if total and m["inicial"] is not None else valor(None if m["inicial"] is None else m["inicial"])])
    ws.append(["", "Saldo final del estado de cuenta" if m["oficial"] else "Último saldo del archivo", "", valor(m["final"])])
    if m["inicial"] is not None and m["final"] is not None:
        ws.append(["", "Diferencia (debe ser cero)", "", f"=D{fin + 4}-D{fin + 3}"])
    for fila in range(fin + 2, ws.max_row + 1):
        ws.cell(fila, 2).font = Font(bold=True)
        ws.cell(fila, 4).number_format = "#,##0.00"


def paquete(mes):
    """(archivo temporal abierto, nombre). Todo lo que el contador necesita del mes, en carpetas."""
    desde, hasta = mes_valido(mes)
    excel, nombre = libro(mes)
    salida, usados = tempfile.TemporaryFile(), set()

    def limpio(valor):
        return re.sub(r"[^\w .-]", "", str(valor or ""), flags=re.ASCII).strip()[:60]

    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as z:
        def poner(carpeta, base, extension, contenido):
            ruta, n = f"{carpeta}/{base}.{extension}", 1
            while ruta in usados:
                n += 1
                ruta = f"{carpeta}/{base} ({n}).{extension}"
            usados.add(ruta)
            z.writestr(ruta, contenido)

        def adjuntos(carpeta, base, lista, omitir=()):
            for a in lista:
                leido = archivos.leer(a["id"]) if a["tipo"] not in omitir else None
                if leido:
                    poner(carpeta, base, leido[1].rsplit(".", 1)[1], leido[0])

        z.writestr(nombre, excel)
        de_venta, de_estado = archivos.de("comprobante"), archivos.de("estado_cuenta")
        for c in _ventas(desde, hasta):
            completo = comp.ver(c["id"])
            if completo["xml"]:
                poner("Ventas", numero(c), "xml", comp.xml_de(completo))
                poner("Ventas", numero(c), "pdf", comp.pdf(completo))
            adjuntos("Ventas", f"{numero(c)} SUNAT", de_venta.get(c["id"], []), ("application/xml",))
        for g in gastos.listar():
            if desde <= g["fecha"] <= hasta:
                adjuntos("Compras", " ".join(filter(None, (g["fecha"], gastos._ref(g["id"]), limpio(g["numero_doc"]), limpio(g["proveedor"] or g["concepto"])))), g["archivos"])
        for e in consultar("SELECT e.id, c.banco, c.numero FROM estados_cuenta e JOIN cuentas_banco c ON c.id=e.cuenta_id WHERE e.mes=?", (mes,)):
            adjuntos("Bancos", f"{limpio(e['banco'])} {e['numero'][-4:]} {mes}", de_estado.get(e["id"], []))
    salida.seek(0)
    return salida, nombre.replace(".xlsx", ".zip")
