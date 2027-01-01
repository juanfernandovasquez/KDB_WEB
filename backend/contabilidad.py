"""Excel mensual para contabilidad: registro de ventas, cobros y movimientos del banco."""
import calendar
import io
import re
from datetime import date

from cobranza_db import MEDIOS, consultar, emisor
from cuentas_db import DatoInvalido
from comprobantes import modo, numero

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


def libro(mes):
    from openpyxl import Workbook

    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", mes or ""):
        raise DatoInvalido("mes", "Elige un mes.")
    desde, hasta = f"{mes}-01", f"{mes}-{calendar.monthrange(int(mes[:4]), int(mes[5:]))[1]}"
    en_modo, e = modo(), emisor()
    wb = Workbook()
    wb.remove(wb.active)

    ventas = consultar(
        """
        SELECT c.*, r.serie rs, r.correlativo rc, r.fecha_emision rf,
          (SELECT GROUP_CONCAT(descripcion, '; ') FROM comprobante_lineas WHERE comprobante_id=c.id) detalle,
          (SELECT GROUP_CONCAT(DISTINCT pg.fecha) FROM comprobante_lineas l JOIN pagos pg ON pg.order_id=l.order_id AND pg.estado='confirmado' WHERE l.comprobante_id=c.id) cobros,
          (SELECT GROUP_CONCAT(DISTINCT pg.operacion) FROM comprobante_lineas l JOIN pagos pg ON pg.order_id=l.order_id AND pg.estado='confirmado' WHERE l.comprobante_id=c.id) operaciones
        FROM comprobantes c LEFT JOIN comprobantes r ON r.id=c.ref_id
        WHERE c.estado='emitido' AND c.modo=? AND c.fecha_emision BETWEEN ? AND ? ORDER BY c.fecha_emision, c.tipo, c.serie, c.correlativo
        """, (en_modo, desde, hasta))
    filas = []
    for c in ventas:
        signo = -1 if c["tipo"] == "nota_credito" else 1
        filas.append((
            _f(c["fecha_emision"]), _TIPOS[c["tipo"]], numero(c), c["cliente_tipo_doc"], c["cliente_doc"], c["cliente_nombre"], c["detalle"],
            signo * c["base"] / 100, signo * c["igv"] / 100, signo * c["total"] / 100,
            "" if signo < 0 else "Crédito" if c["forma_pago"] == "credito" else "Contado", _f(c["vence_at"]),
            "" if signo < 0 else c["cobros"], "" if signo < 0 else c["operaciones"],
            numero({"serie": c["rs"], "correlativo": c["rc"]}), _f(c["rf"]), c["motivo"] or "",
        ))
    _hoja(wb, "Registro de ventas" if en_modo == "real" else "Ventas SIMULADAS", (
        ("Fecha de emisión", 12), ("Tipo", 15), ("Número", 16), ("Documento", 11), ("N.º documento", 14), ("Cliente", 36), ("Detalle", 50),
        ("Base gravada S/", 13), ("IGV S/", 11), ("Total S/", 12), ("Forma de pago", 12), ("Vence", 12), ("Fecha de cobro", 14),
        ("N.º de operación", 18), ("Modifica a", 16), ("Fecha del modificado", 13), ("Motivo", 26)), filas, (8, 9, 10))

    pagos = consultar(
        """
        SELECT pg.*, o.course_title curso, p.nombres || ' ' || p.apellidos alumno, e.razon_social empresa, m.fecha mf, b.banco, b.numero cuenta
        FROM pagos pg JOIN orders o ON o.id=pg.order_id JOIN personas p ON p.id=o.persona_id LEFT JOIN empresas e ON e.id=o.empresa_id
        LEFT JOIN conciliaciones x ON x.pago_id=pg.id LEFT JOIN movimientos_banco m ON m.id=x.movimiento_id LEFT JOIN cuentas_banco b ON b.id=m.cuenta_id
        WHERE pg.estado='confirmado' AND pg.fecha BETWEEN ? AND ? ORDER BY pg.fecha, pg.id
        """, (desde, hasta))
    _hoja(wb, "Cobros", (
        ("Fecha", 12), ("Pedido", 11), ("Alumno", 32), ("Empresa", 32), ("Curso", 40), ("Medio", 14), ("N.º de operación", 18), ("Monto S/", 12),
        ("En el banco", 14), ("Cuenta", 26)), [
        (_f(p["fecha"]), f"ORD-{p['order_id']:04d}", p["alumno"], p["empresa"] or "", p["curso"], MEDIOS[p["medio"]], p["operacion"] or "",
         p["monto"] / 100, _f(p["mf"]) or "Sin cruzar", f"{p['banco']} {p['cuenta']}" if p["banco"] else "") for p in pagos], (8,))

    from bancos import CATEGORIAS

    movimientos = consultar(
        """
        SELECT m.*, b.banco, b.numero cuenta, b.moneda,
          (SELECT GROUP_CONCAT(printf('ORD-%04d', pg.order_id), ', ') FROM conciliaciones x JOIN pagos pg ON pg.id=x.pago_id WHERE x.movimiento_id=m.id) pedidos
        FROM movimientos_banco m JOIN cuentas_banco b ON b.id=m.cuenta_id WHERE m.fecha BETWEEN ? AND ? ORDER BY b.id, m.fecha, m.id
        """, (desde, hasta))
    _hoja(wb, "Banco", (
        ("Fecha", 12), ("Cuenta", 28), ("Moneda", 9), ("Descripción", 46), ("N.º de operación", 18), ("Monto", 12), ("Corresponde a", 30), ("Nota", 30)), [
        (_f(m["fecha"]), f"{m['banco']} {m['cuenta']}", m["moneda"], m["descripcion"], m["operacion"] or "", m["monto"] / 100,
         m["pedidos"] or CATEGORIAS.get(m["categoria"], "Pendiente"), m["nota"] or "") for m in movimientos])

    salida = io.BytesIO()
    wb.save(salida)
    prefijo = "" if en_modo == "real" else "SIMULADO_"
    return salida.getvalue(), f"{prefijo}Contabilidad_{e['ruc']}_{mes}.xlsx"
