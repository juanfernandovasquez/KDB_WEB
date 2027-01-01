import io
from xml.etree import ElementTree as ET

import pytest
from openpyxl import Workbook, load_workbook

import app as aplicacion
import bancos
import cobranza_db as cob
import comprobantes as comp
import cuentas_db as cdb
import models
from test_cuentas import COMPRA, sql

RUC = "20613579436"


@pytest.fixture(autouse=True)
def sin_red(monkeypatch):
    for metodo in ("get", "post"):
        monkeypatch.setattr(comp.requests, metodo, lambda *a, **k: pytest.fail("Salió a la red"))


def pedido(email="luz@x.pe", monto=290):
    return models.create_order({**COMPRA, "course_id": 1, "course_title": "NIIF", "student_email": email, "amount": monto,
                                "payment_method": "transferencia", "status": "pending"})


def estado(oid):
    return sql("SELECT status FROM orders WHERE id=?", oid)[0]["status"]


def borrador(panel, ids, **extra):
    datos = {"tipo": "boleta", "pedidos": ids, "cliente_doc": "12345678", "cliente_nombre": "Luz Paz", "cliente_email": "luz@x.pe", **extra}
    return panel.post("/api/admin/comprobantes", json=datos)


def emitido(panel, ids, **extra):
    cid = borrador(panel, ids, **extra).json["id"]
    r = panel.post(f"/api/admin/comprobantes/{cid}/emitir")
    assert r.status_code == 200, r.json
    return r.json


def test_sin_permiso(web):
    for ruta in ("cobranzas", "comprobantes", "bancos", "contabilidad/2026-12.xlsx", "comprobantes/1/pdf"):
        assert web.get(f"/api/admin/{ruta}").status_code == 401


def test_pagos_parciales_mueven_el_estado(panel):
    oid = pedido()
    ruta = f"/api/admin/cobranzas/{oid}/pagos"
    pago = {"monto": "100.50", "fecha": cob.hoy(), "medio": "yape"}
    assert panel.post(ruta, json=pago).status_code == 201
    fila = panel.get("/api/admin/cobranzas").json["pedidos"][0]
    assert (fila["estado"], fila["saldo"], estado(oid)) == ("parcial", 18950, "pending")
    assert panel.post(ruta, json={**pago, "monto": 200}).status_code == 400
    segundo = panel.post(ruta, json={**pago, "monto": 189.5}).json["id"]
    assert estado(oid) == "paid"
    panel.put(f"/api/admin/pagos/{segundo}", json={"estado": "rechazado"})
    assert estado(oid) == "pending"


def test_confirmar_desde_ordenes_no_duplica(panel):
    oid = pedido()
    cob.pago_de_la_web(oid, 290, "transferencia", "00123", "https://x/v.jpg")
    assert panel.get("/api/admin/cobranzas").json["pedidos"][0]["estado"] == "por_verificar"
    for _ in range(2):
        assert panel.put(f"/api/admin/orders/{oid}", json={"status": "paid"}).status_code == 200
    assert estado(oid) == "paid"
    assert [p["estado"] for p in sql("SELECT estado FROM pagos WHERE order_id=?", oid)] == ["confirmado"]


@pytest.mark.parametrize("total", [1, 29000, 23600, 29500, 99999, 100001])
def test_igv_siempre_suma(total):
    base, igv = comp.desglosar(total, 18)
    assert base + igv == total and abs(igv - base * 0.18) <= 1


def test_letras():
    assert comp.en_letras(29000) == "SON DOSCIENTOS NOVENTA CON 00/100 SOLES"
    assert comp.en_letras(100150) == "SON MIL UNO CON 50/100 SOLES"
    assert comp.en_letras(2110099) == "SON VEINTIUN MIL CIEN CON 99/100 SOLES"


def test_boleta_simulada(panel, web, alumna, enviados):
    oid = pedido("ana@x.pe")
    c = emitido(panel, [oid])
    assert (c["numero"], c["modo"], c["base"], c["igv"]) == ("B001-00000001", "simulado", 24576, 4424)
    raiz = ET.fromstring(panel.get(f"/api/admin/comprobantes/{c['id']}/xml").data)
    assert raiz.find(".//{*}LegalMonetaryTotal/{*}PayableAmount").text == "290.00"
    assert panel.get(f"/api/admin/comprobantes/{c['id']}/pdf").data.startswith(b"%PDF")
    # Lo simulado nunca llega al alumno ni sale por correo
    assert panel.post(f"/api/admin/comprobantes/{c['id']}/enviar", json={}).status_code == 400
    assert web.get("/api/cuenta/resumen").json["comprobantes"] == []
    assert web.get(f"/api/cuenta/comprobantes/{c['id']}.pdf").status_code == 404
    # Un pedido, un comprobante; y lo emitido no se reemite
    assert borrador(panel, [oid]).status_code == 400
    assert panel.post(f"/api/admin/comprobantes/{c['id']}/emitir").status_code == 400
    assert panel.delete(f"/api/admin/orders/{oid}").status_code == 409


def test_numeracion_sin_huecos(panel):
    a, b = pedido(), pedido()
    descartado = borrador(panel, [a]).json["id"]
    assert panel.delete(f"/api/admin/comprobantes/{descartado}").status_code == 200
    assert [emitido(panel, [x])["correlativo"] for x in (a, b)] == [1, 2]


def test_factura_de_varios_a_credito(panel):
    ids = [pedido("a@x.pe"), pedido("b@x.pe")]
    datos = {"tipo": "factura", "cliente_doc": RUC, "cliente_nombre": "Empresa SAC", "forma_pago": "credito", "orden_compra": "OC-1"}
    assert borrador(panel, ids, **{**datos, "cliente_doc": "20613579437"}).json["campo"] == "cliente_doc"
    assert borrador(panel, ids, **datos).json["campo"] == "vence_at"
    c = emitido(panel, ids, **datos, vence_at="2099-01-31")
    assert (c["numero"], c["total"], len(c["lineas"])) == ("F001-00000001", 58000, 2)
    carga = comp.carga(comp.ver(c["id"]))
    assert carga["formaPago"]["tipo"] == "Credito" and carga["cuotas"][0]["monto"] == 580 and carga["compra"] == "OC-1"
    assert len({o["empresa_id"] for o in sql("SELECT empresa_id FROM orders")}) == 1


def test_nota_de_credito(panel):
    oid = pedido()
    c = emitido(panel, [oid])
    ruta = f"/api/admin/comprobantes/{c['id']}/nota"
    assert panel.post(ruta, json={"motivo_codigo": "09", "monto": 291}).json["campo"] == "monto"
    nid = panel.post(ruta, json={"motivo_codigo": "01"}).json["id"]
    assert panel.post(ruta, json={"motivo_codigo": "01"}).status_code == 400
    nota = panel.post(f"/api/admin/comprobantes/{nid}/emitir").json
    assert (nota["serie"], nota["total"]) == ("BC01", 29000)
    assert comp.pdf(comp.ver(nid)).startswith(b"%PDF")
    # Anulada del todo, el pedido puede volver a facturarse
    assert borrador(panel, [oid]).status_code == 201


class Respuesta:
    text = ""

    def __init__(self, datos, codigo=200):
        self.datos, self.status_code = datos, codigo

    def json(self):
        return self.datos

    def raise_for_status(self):
        pass


@pytest.fixture
def real(monkeypatch):
    monkeypatch.setenv("SUNAT_MODO", "real")
    monkeypatch.setenv("APISPERU_TOKEN", "t")


def test_real_exige_direccion_y_token(panel, real, monkeypatch):
    cid = borrador(panel, [pedido()]).json["id"]
    assert "dirección" in panel.post(f"/api/admin/comprobantes/{cid}/emitir").json["error"]
    monkeypatch.delenv("APISPERU_TOKEN")
    assert comp.modo() == "simulado"


def test_corte_de_red_no_duplica(panel, web, alumna, real, monkeypatch, enviados):
    monkeypatch.setattr(comp, "emisor", lambda: {**cob.emisor(), "direccion": "Calle 1"})
    cid = borrador(panel, [pedido("ana@x.pe")]).json["id"]

    def corte(*a, **k):
        raise comp.requests.Timeout()

    monkeypatch.setattr(comp.requests, "post", corte)
    r = panel.post(f"/api/admin/comprobantes/{cid}/emitir").json
    assert (r["estado"], r["correlativo"]) == ("por_verificar", 1)
    assert panel.post(f"/api/admin/comprobantes/{cid}/emitir").status_code == 400
    monkeypatch.setattr(comp.requests, "get", lambda *a, **k: Respuesta({"error": {"code": "0127"}}))
    assert panel.post(f"/api/admin/comprobantes/{cid}/verificar").json["estado"] == "rechazado"
    monkeypatch.setattr(comp.requests, "post", lambda *a, **k: Respuesta(
        {"xml": "<x/>", "hash": "h", "sunatResponse": {"success": True, "cdrResponse": {"code": "0", "description": "Aceptada"}}}))
    r = panel.post(f"/api/admin/comprobantes/{cid}/emitir").json
    assert (r["estado"], r["correlativo"]) == ("emitido", 1)
    # Lo real sí llega al alumno, y solo a él
    assert web.get(f"/api/cuenta/comprobantes/{cid}.xml").data == b"<x/>"
    assert aplicacion.app.test_client().get(f"/api/cuenta/comprobantes/{cid}.pdf").status_code == 404
    assert panel.post(f"/api/admin/comprobantes/{cid}/enviar", json={}).json["enviado_a"] == "luz@x.pe"
    assert len(list(enviados[-1].iter_attachments())) == 2


@pytest.mark.parametrize("sunat, esperado", [
    ({"cdrResponse": {"code": "2017"}}, "rechazado"), ({"cdrResponse": {"code": 4001}}, "emitido"),
    ({"error": {"code": "1033", "message": "registrado"}}, "por_verificar"), ({}, "por_verificar")])
def test_respuestas_de_sunat(panel, real, monkeypatch, sunat, esperado):
    monkeypatch.setattr(comp, "emisor", lambda: {**cob.emisor(), "direccion": "Calle 1"})
    monkeypatch.setattr(comp.requests, "post", lambda *a, **k: Respuesta({"sunatResponse": sunat}))
    assert emitido(panel, [pedido()])["estado"] == esperado


CSV = """Cuenta;0011-0486
F. Operación;F. Valor;Concepto;Nº Operación;Importe
05/12/2026;05/12/2026;TRANSFERENCIA LUZ;00410601;290,00
06/12/2026;06/12/2026;ITF;;-0,05
06/12/2026;06/12/2026;ITF;;-0,05
Total;;;;289,90
"""


@pytest.fixture
def cuenta():
    return cob.guardar_cuenta({"banco": "BBVA", "numero": "0011-0486-0201576044"})


def subir(panel, cuenta, crudo, nombre="mov.csv"):
    return panel.post(f"/api/admin/bancos/cuentas/{cuenta}/movimientos", data={"archivo": (io.BytesIO(crudo), nombre)})


def test_banco_propone_y_la_persona_confirma(panel, cuenta):
    oid = pedido()
    cob.pago_de_la_web(oid, 290, "transferencia", "410601", None)
    assert subir(panel, cuenta, CSV.encode("cp1252")).json == {"leidos": 3, "nuevos": 3, "mes": "2026-12"}
    assert subir(panel, cuenta, CSV.encode()).json["nuevos"] == 0
    movs = panel.get("/api/admin/bancos").json["movimientos"]
    abono = next(m for m in movs if m["monto"] > 0)
    assert abono["propuesta"]["order_id"] == oid and estado(oid) == "pending"
    ruta = f"/api/admin/bancos/movimientos/{abono['id']}"
    assert panel.post(f"{ruta}/conciliar", json={"pagos": [abono["propuesta"]["id"]]}).status_code == 200
    assert estado(oid) == "paid"
    assert sql("SELECT fecha FROM pagos")[0]["fecha"] == "2026-12-05"
    assert panel.post(f"{ruta}/clasificar", json={"categoria": "otro_ingreso"}).status_code == 400
    assert panel.put(f"/api/admin/pagos/{abono['propuesta']['id']}", json={"estado": "rechazado"}).status_code == 400
    itf = next(m for m in movs if m["monto"] < 0)
    assert itf["categoria"] == "itf"  # por regla
    assert panel.post(f"/api/admin/bancos/movimientos/{itf['id']}/clasificar", json={"categoria": "itf"}).status_code == 200


def test_banco_no_propone_si_hay_dudas(panel, cuenta):
    for _ in range(2):
        cob.pago_de_la_web(pedido(), 290, "transferencia", "410601", None)
    subir(panel, cuenta, CSV.encode())
    tablero = panel.get("/api/admin/bancos").json
    abono = next(m for m in tablero["movimientos"] if m["monto"] > 0)
    assert abono["propuesta"] is None
    r = panel.post(f"/api/admin/bancos/movimientos/{abono['id']}/conciliar", json={"pagos": [p["id"] for p in tablero["pagos_libres"]]})
    assert "suman" in r.json["error"]


def test_excel_del_banco_con_cargo_y_abono():
    wb = Workbook()
    for fila in (["BBVA"], ["Fecha", "Descripción", "Cargo", "Abono", "Saldo"], ["01/12/2026", "Abono", None, 1234.56, 2000], ["02/12/2026", "Pago", 50.1, None, 1949.9]):
        wb.active.append(fila)
    salida = io.BytesIO()
    wb.save(salida)
    assert [m["monto"] for m in bancos.leer(salida.getvalue())] == [123456, -5010]
    assert [bancos._importe(x) for x in ("1.234,56", "1,234.56", "-0.05", "(12.00)", "1,234")] == [123456, 123456, -5, -1200, 123400]
    for malo in (b"%PDF-1.4", b"hola", b"\xd0\xcf\x11\xe0xx"):
        with pytest.raises(cdb.DatoInvalido):
            bancos.leer(malo)


def test_migracion_de_ordenes_anteriores():
    pagada, enviada = pedido(), pedido()
    sql("UPDATE orders SET status='paid' WHERE id=?", pagada)
    sql("UPDATE orders SET voucher_url='https://x/v.jpg' WHERE id=?", enviada)
    sql("DELETE FROM db_migrations WHERE name='cobranza_inicial_v1'")
    for _ in range(2):
        cob.crear_tablas()
    assert {(p["order_id"], p["estado"], p["fecha"]) for p in sql("SELECT * FROM pagos")} == {
        (pagada, "confirmado", None), (enviada, "por_verificar", None)}
    assert len(sql("SELECT * FROM pagos")) == 2


def test_no_factura_dos_veces_lo_hecho_por_fuera(panel):
    oid = pedido()
    sql("UPDATE orders SET comprobante_number='EB01-7' WHERE id=?", oid)
    assert "EB01-7" in borrador(panel, [oid]).json["error"]


def test_venta_sin_pedido_y_borrar_prueba(panel):
    venta = {"tipo": "boleta", "cliente_doc": "12345678", "cliente_nombre": "Luz Paz", "concepto": "Asesoría", "monto": "118"}
    assert panel.post("/api/admin/comprobantes", json={**venta, "concepto": ""}).json["campo"] == "concepto"
    assert panel.post("/api/admin/comprobantes", json={**venta, "monto": "0"}).json["campo"] == "monto"
    cid = panel.post("/api/admin/comprobantes", json=venta).json["id"]
    c = panel.post(f"/api/admin/comprobantes/{cid}/emitir").json
    assert (c["estado"], c["modo"], c["total"], c["base"]) == ("emitido", "simulado", 11800, 10000)
    assert panel.delete(f"/api/admin/comprobantes/{cid}").status_code == 200
    assert panel.get("/api/admin/comprobantes").json["comprobantes"] == []


def test_la_prueba_no_bloquea_el_comprobante_valido(panel):
    oid = pedido()
    c = emitido(panel, [oid])
    panel.post(f"/api/admin/comprobantes/{c['id']}/nota", json={"motivo_codigo": "01"})
    assert panel.delete(f"/api/admin/comprobantes/{c['id']}").status_code == 200
    assert sql("SELECT COUNT(*) n FROM comprobantes")[0]["n"] == sql("SELECT COUNT(*) n FROM comprobante_lineas")[0]["n"] == 0
    nuevo = borrador(panel, [oid]).json["id"]
    # Lo emitido de verdad nunca se borra
    sql("UPDATE comprobantes SET modo='real', estado='emitido', serie='B001', correlativo=1 WHERE id=?", nuevo)
    assert panel.delete(f"/api/admin/comprobantes/{nuevo}").status_code == 400


def _medios(**cambios):
    models.save_payment_config({"bank_accounts": [{"bank_name": "BBVA", "account": "0011-0486"}], "yape_enabled": False, "plin_enabled": False, **cambios})


def test_la_pagina_de_pago_sigue_al_panel(web, panel):
    _medios(yape_enabled=True, yape_number="987 654 321", plin_enabled=True, plin_number="999999999", card_enabled=True, card_link="http://x")
    claves = lambda: [m["clave"] for m in web.get("/api/payment-config").json["medios"]]  # noqa: E731
    try:
        assert claves() == ["transferencia", "yape"]
        publico = web.get("/api/payment-config")
        assert "999999999" not in publico.text and "plin" not in publico.text
        del_panel = panel.get("/api/payment-config").json
        assert set(del_panel["faltan"]) == {"plin", "tarjeta"}
        assert del_panel["medios"] == publico.json["medios"]  # quien tiene el panel abierto también ve la página de pago
        compra = {**COMPRA, "celular": "999 111 222"}
        assert web.post("/api/checkout", json={**compra, "payment_method": "plin"}).status_code == 400
        oid = web.post("/api/checkout", json={**compra, "payment_method": "yape", "operation_number": "778"}).json["order_id"]
        fila = panel.get("/api/admin/cobranzas").json["pedidos"][0]
        assert (fila["id"], fila["medio"], fila["operacion"]) == (oid, "yape", "778")
        assert sql("SELECT celular FROM personas")[0]["celular"] == "999111222"
        _medios()
        assert claves() == ["transferencia"]
    finally:
        sql("DELETE FROM payment_config")


def test_autocompletar(panel, web, alumna, monkeypatch):
    import consulta_documento as cd
    preguntar = lambda **d: panel.post("/api/admin/autocompletar", json=d).json  # noqa: E731
    assert web.post("/api/admin/autocompletar", json={}).status_code == 401
    assert preguntar(documento="44443333") == {} == preguntar(email="nadie@x.pe")
    # Lo escrito en una factura o boleta se recuerda para la siguiente
    oid = pedido("ana@x.pe")
    borrador(panel, [oid], tipo="factura", cliente_doc=RUC, cliente_nombre="Estudio SAC", cliente_direccion="Av. Uno 1", cliente_email="pagos@x.pe")
    assert preguntar(documento=RUC) == {"nombre": "Estudio SAC", "direccion": "Av. Uno 1", "email": "pagos@x.pe", "aviso": "", "de": "Empresas"}
    borrador(panel, [pedido("ana@x.pe")], cliente_doc="44443333", cliente_nombre="ANA GARCIA")
    assert preguntar(documento="44443333")["nombre"] == "Ana García"
    sql("UPDATE orders SET comprobante_type='factura' WHERE id=?", oid)
    assert preguntar(email="ana@x.pe")["ruc"] == RUC
    assert web.get("/api/cuenta").json["persona"]["facturacion"]["razon_social"] == "Estudio SAC"
    # Sin servicio la web no dice nada, ni siquiera que la empresa ya es cliente
    assert web.post("/api/cuenta/ruc", json={"ruc": RUC}).json == {}
    monkeypatch.setenv("APISPERU_DNIRUC_TOKEN", "t")
    respuesta = type("R", (), {"status_code": 200, "json": lambda self: {"ruc": "20131312955", "razonSocial": "Sunat", "direccion": "-", "estado": "ACTIVO", "condicion": "NO HABIDO"}})()
    monkeypatch.setattr(cd.requests, "get", lambda *a, **k: respuesta)
    assert web.post("/api/cuenta/ruc", json={"ruc": "20131312955"}).json == {"razon_social": "SUNAT", "aviso": "SUNAT indica que está NO HABIDO."}
    assert web.post("/api/cuenta/ruc", json={"ruc": "12345678"}).json == {}


# ── Corregir ventas, pagos y borradores ──────────────────────────────────────

def _venta(panel, oid):
    return next(p for p in panel.get("/api/admin/cobranzas").json["pedidos"] if p["id"] == oid)


def test_corregir_un_pago(panel, monkeypatch):
    accesos = []
    monkeypatch.setattr(aplicacion, "_matricular", accesos.append)
    oid = pedido()
    pid = panel.post(f"/api/admin/cobranzas/{oid}/pagos", json={"monto": 29, "fecha": cob.hoy(), "medio": "yape"}).json["id"]
    ruta = f"/api/admin/pagos/{pid}"
    assert panel.put(ruta, json={"monto": 291}).json["campo"] == "monto" and accesos == []
    assert panel.put(ruta, json={"monto": "290", "medio": "transferencia", "operacion": "778", "fecha": "2026-12-01"}).status_code == 200
    p = _venta(panel, oid)
    assert (p["estado"], p["pagos"][0]["monto"], p["pagos"][0]["operacion"], p["pagos"][0]["fecha"]) == ("pagado", 29000, "778", "2026-12-01")
    assert accesos == [oid]
    # Corregir un dato de un pedido ya pagado no vuelve a dar acceso
    assert panel.put(ruta, json={"operacion": "779", "nota": ""}).status_code == 200 and accesos == [oid]
    assert panel.put(ruta, json={"fecha": "2099-01-01"}).json["campo"] == "fecha"
    assert panel.put(ruta, json={"medio": "trueque"}).status_code == 400
    assert panel.delete(ruta).status_code == 200 and _venta(panel, oid)["estado"] == "debe"
    acciones = [b["accion"] for b in sql("SELECT accion FROM bitacora ORDER BY id")]
    assert acciones == ["Pago registrado", "Pago corregido", "Pago corregido", "Pago eliminado"]


def test_lo_que_envio_el_alumno_no_se_borra(panel):
    oid = pedido()
    cob.pago_de_la_web(oid, 290, "yape", "1", None)
    assert panel.delete(f"/api/admin/pagos/{_venta(panel, oid)['pagos'][0]['id']}").status_code == 400


def test_editar_una_venta(panel, monkeypatch):
    accesos = []
    monkeypatch.setattr(aplicacion, "_matricular", accesos.append)
    oid = pedido()
    ruta = f"/api/admin/cobranzas/{oid}"
    cob.registrar_pago(oid, {"monto": 200, "fecha": cob.hoy(), "medio": "yape"}, "ana")
    assert panel.put(ruta, json={"monto": 150}).json["campo"] == "monto"
    assert panel.put(ruta, json={"monto": 200, "notas": "Becada", "vence_at": ""}).status_code == 200
    v = _venta(panel, oid)
    assert (v["estado"], v["total"], v["notas"], accesos) == ("pagado", 20000, "Becada", [oid])
    assert panel.put(ruta, json={"tipo": "factura", "taxpayer_id": "20613579437"}).json["campo"] == "taxpayer_id"
    assert panel.put(ruta, json={"tipo": "factura", "taxpayer_id": RUC, "taxpayer_name": "Empresa SAC"}).status_code == 200
    v = _venta(panel, oid)
    assert (v["tipo"], v["ruc"], v["empresa"]) == ("factura", RUC, "Empresa SAC")
    assert panel.put(ruta, json={"tipo": "boleta", "taxpayer_doc_type": "CE", "taxpayer_id": "001234567", "taxpayer_name": "Luz"}).status_code == 200
    v = _venta(panel, oid)
    assert (v["tipo"], v["empresa_id"], v["taxpayer_doc_type"]) == ("boleta", None, "CE")
    # Con comprobante, lo que dice el papel no cambia por otro lado; las notas sí
    borrador(panel, [oid])
    assert panel.put(ruta, json={"monto": 250}).json["campo"] == "monto"
    assert panel.put(ruta, json={"monto": 200, "notas": "Otra", "tipo": "factura", "taxpayer_id": RUC}).status_code == 200
    v = _venta(panel, oid)
    assert (v["notas"], v["tipo"]) == ("Otra", "boleta")


def test_matricula_sin_costo_se_puede_cobrar(panel):
    oid = pedido(monto=0)
    sql("UPDATE orders SET status='paid', moodle_enrolled=1 WHERE id=?", oid)
    assert _venta(panel, oid)["estado"] == "sin_costo" and cob.cobranzas() == []
    assert panel.put(f"/api/admin/cobranzas/{oid}", json={"monto": 100}).status_code == 200
    assert (_venta(panel, oid)["estado"], estado(oid)) == ("debe", "pending")
    assert panel.put(f"/api/admin/cobranzas/{oid}", json={"course_id": 99}).json["campo"] == "course_id"


def test_editar_un_borrador(panel):
    oid = pedido()
    cid = borrador(panel, [oid]).json["id"]
    ruta = f"/api/admin/comprobantes/{cid}"
    nuevo = {"tipo": "factura", "pedidos": [oid], "cliente_doc": RUC, "cliente_nombre": "Empresa SAC", "detalles": {str(oid): "Asesoría contable"}}
    assert panel.put(ruta, json={**nuevo, "cliente_doc": "1"}).json["campo"] == "cliente_doc"
    assert panel.put(ruta, json=nuevo).json["id"] == cid
    c = panel.get(ruta).json
    assert (c["tipo"], c["cliente_doc"], c["total"], [x["descripcion"] for x in c["lineas"]]) == ("factura", RUC, 29000, ["Asesoría contable"])
    assert panel.post(f"{ruta}/emitir").json["numero"] == "F001-00000001"
    assert panel.put(ruta, json=nuevo).status_code == 400


def test_nueva_venta_valida_sus_datos(panel):
    sql("INSERT INTO courses (id, slug, title, price, created_at, updated_at) VALUES (77,'x','Curso X',100,'','')")
    base = {"course_id": 77, "student_email": "nora@x.pe", "student_name": "Nora Ruiz Paz", "nombres": "Nora", "apellidos": "Ruiz Paz", "amount": "1,180.50"}
    assert panel.post("/api/admin/orders", json={**base, "comprobante_type": "factura", "taxpayer_id": "123"}).json["campo"] == "taxpayer_id"
    assert panel.post("/api/admin/orders", json={**base, "amount": -1}).status_code == 400
    oid = panel.post("/api/admin/orders", json={**base, "taxpayer_id": "12345678", "taxpayer_name": "Nora Ruiz Paz"}).json["id"]
    v = _venta(panel, oid)
    assert (v["total"], v["alumno"], v["taxpayer_id"], v["notas"]) == (118050, "Nora Ruiz Paz", "12345678", None)
