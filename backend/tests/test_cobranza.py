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
    # Un pedido, un comprobante; y lo emitido no se borra ni se reemite
    assert borrador(panel, [oid]).status_code == 400
    assert panel.delete(f"/api/admin/comprobantes/{c['id']}").status_code == 400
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
    assert subir(panel, cuenta, CSV.encode("cp1252")).json == {"leidos": 3, "nuevos": 3}
    assert subir(panel, cuenta, CSV.encode()).json["nuevos"] == 0
    movs = panel.get("/api/admin/bancos").json["movimientos"]
    abono = next(m for m in movs if m["monto"] > 0)
    assert abono["propuesta"]["order_id"] == oid and estado(oid) == "pending"
    ruta = f"/api/admin/bancos/movimientos/{abono['id']}"
    assert panel.post(f"{ruta}/conciliar", json={"pagos": [abono["propuesta"]["id"]]}).status_code == 200
    assert estado(oid) == "paid"
    assert sql("SELECT fecha FROM pagos")[0]["fecha"] == "2026-12-05"
    assert panel.post(f"{ruta}/clasificar", json={"categoria": "gasto"}).status_code == 400
    assert panel.put(f"/api/admin/pagos/{abono['propuesta']['id']}", json={"estado": "rechazado"}).status_code == 400
    itf = next(m for m in movs if m["monto"] < 0)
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


def test_excel_contable(panel, cuenta):
    oid = pedido()
    c = emitido(panel, [oid], cliente_nombre="=1+1")
    nid = panel.post(f"/api/admin/comprobantes/{c['id']}/nota", json={"motivo_codigo": "09", "monto": 50}).json["id"]
    panel.post(f"/api/admin/comprobantes/{nid}/emitir")
    cob.registrar_pago(oid, {"monto": 290, "fecha": cob.hoy(), "medio": "yape"}, "ana")
    r = panel.get(f"/api/admin/contabilidad/{cob.hoy()[:7]}.xlsx")
    wb = load_workbook(io.BytesIO(r.data))
    assert wb.sheetnames == ["Ventas SIMULADAS", "Cobros", "Banco"]
    ws = wb.worksheets[0]
    assert sorted(ws.cell(f, 10).value for f in (2, 3)) == [-50, 290]
    assert ws["F2"].data_type == "s"
    assert wb["Cobros"]["H2"].value == 290
    assert panel.get("/api/admin/contabilidad/2026-13.xlsx").status_code == 400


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
