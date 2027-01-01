"""Un buscador para todo el panel: alumnos, empresas, pedidos, comprobantes, gastos, proveedores y movimientos del banco."""
import re
import unicodedata

from cobranza_db import consultar, normal_operacion

POR_TIPO = 5
_FUENTES = (
    ("alumno", "SELECT id, nombres || ' ' || apellidos titulo, email detalle, COALESCE(num_doc,'') || ' ' || COALESCE(celular,'') extra FROM personas ORDER BY id DESC"),
    ("pedido", "SELECT o.id, printf('ORD-%04d', o.id) || ', ' || p.nombres || ' ' || p.apellidos titulo, o.course_title detalle, COALESCE(e.razon_social,'') || ' ' || COALESCE(e.ruc,'') || ' ' || "
               "COALESCE((SELECT GROUP_CONCAT(operacion, ' ') FROM pagos WHERE order_id=o.id),'') extra FROM orders o JOIN personas p ON p.id=o.persona_id LEFT JOIN empresas e ON e.id=o.empresa_id ORDER BY o.id DESC"),
    ("comprobante", "SELECT id, CASE WHEN correlativo IS NULL THEN 'Borrador' ELSE serie || '-' || correlativo END || ', ' || cliente_nombre titulo, 'S/ ' || printf('%.2f', total/100.0) detalle, "
                    "cliente_doc || ' ' || COALESCE(serie || '-' || printf('%08d', correlativo),'') extra FROM comprobantes ORDER BY id DESC"),
    ("gasto", "SELECT g.id, g.concepto titulo, COALESCE(p.nombre,'') || ' S/ ' || printf('%.2f', g.monto/100.0) detalle, COALESCE(g.numero_doc,'') || ' ' || COALESCE(p.doc,'') || ' ' || printf('G-%04d', g.id) || ' ' || "
              "COALESCE(pg.operacion,'') extra FROM gastos g LEFT JOIN proveedores p ON p.id=g.proveedor_id LEFT JOIN pagos_gasto pg ON pg.id=g.pago_id ORDER BY g.id DESC"),
    ("banco", "SELECT id, descripcion titulo, fecha || ', ' || printf('%.2f', monto/100.0) detalle, COALESCE(operacion,'') extra, cuenta_id, substr(fecha,1,7) mes FROM movimientos_banco ORDER BY fecha DESC"),
)


def _plano(valor):
    return unicodedata.normalize("NFKD", str(valor or "")).encode("ascii", "ignore").decode().lower()


def buscar(q):
    palabras = re.findall(r"[a-z0-9@._-]+", _plano(q))
    if not palabras or len("".join(palabras)) < 2:
        return []
    numero, res = normal_operacion(q), []
    for tipo, sql in _FUENTES:
        hallados = []
        for f in consultar(sql):
            todo = _plano(f"{f['titulo']} {f['detalle']} {f['extra']}")
            if all(p in todo for p in palabras) or (len(numero) >= 4 and numero.isdigit() and any(normal_operacion(x) == numero for x in f["extra"].split())):
                hallados.append({"tipo": tipo, **{k: v for k, v in f.items() if k != "extra"}})
                if len(hallados) == POR_TIPO:
                    break
        res += hallados
    return res
