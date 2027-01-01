"""Gastos, estados de cuenta, comprobantes de SUNAT (Clave SOL), contabilidad y salud."""
import io
import zipfile
from xml.etree import ElementTree as ET

import pytest
from openpyxl import load_workbook

import archivos
import bancos
import cobranza_db as cob
import comprobantes as comp
import contabilidad
import correo
import cuentas_db as cdb
import gastos
import models
import salud
import ubl
from test_cobranza import borrador, cuenta, emitido, estado, pedido, sin_red, subir  # noqa: F401
from test_cuentas import sql

NUESTRO, PROVEEDOR = "20613579436", "20100070970"
PDF = b"%PDF-1.4 prueba"


def xml(numero, emisor, cliente, total, igv, tipo="01", modifica=None, tipo_doc="6"):
    """Un XML como los que entrega SUNAT, con sus mismos nombres de etiqueta."""
    raiz = "CreditNote" if modifica else "Invoice"
    return f"""<?xml version="1.0" encoding="ISO-8859-1"?>
<{raiz} xmlns="urn:oasis:names:specification:ubl:schema:xsd:{raiz}-2" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
 xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"><cbc:ID>{numero}</cbc:ID><cbc:IssueDate>2026-12-05</cbc:IssueDate>
{'' if modifica else f'<cbc:InvoiceTypeCode>{tipo}</cbc:InvoiceTypeCode>'}<cbc:DocumentCurrencyCode>PEN</cbc:DocumentCurrencyCode>
{f'<cac:DiscrepancyResponse><cbc:ResponseCode>01</cbc:ResponseCode><cbc:Description>Anulación</cbc:Description></cac:DiscrepancyResponse><cac:BillingReference><cac:InvoiceDocumentReference><cbc:ID>{modifica}</cbc:ID></cac:InvoiceDocumentReference></cac:BillingReference>' if modifica else ''}
<cac:AccountingSupplierParty><cac:Party><cac:PartyIdentification><cbc:ID schemeID="6">{emisor}</cbc:ID></cac:PartyIdentification><cac:PartyLegalEntity><cbc:RegistrationName>Diseño SAC</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingSupplierParty>
<cac:AccountingCustomerParty><cac:Party><cac:PartyIdentification><cbc:ID schemeID="{tipo_doc}">{cliente}</cbc:ID></cac:PartyIdentification><cac:PartyLegalEntity><cbc:RegistrationName>Cliente</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingCustomerParty>
<cac:TaxTotal><cbc:TaxAmount>{igv}</cbc:TaxAmount><cac:TaxSubtotal><cbc:TaxAmount>{igv}</cbc:TaxAmount><cac:TaxCategory><cac:TaxScheme><cbc:ID>1000</cbc:ID></cac:TaxScheme></cac:TaxCategory></cac:TaxSubtotal></cac:TaxTotal>
<cac:LegalMonetaryTotal><cbc:PayableAmount>{total}</cbc:PayableAmount></cac:LegalMonetaryTotal>
<cac:{raiz}Line><cac:Item><cbc:Description>Servicio</cbc:Description></cac:Item></cac:{raiz}Line></{raiz}>""".encode("iso-8859-1")


def archivo(crudo, **datos):
    return {"data": {"archivo": (io.BytesIO(crudo), "x.xml"), **datos}}


def gasto(panel, **extra):
    categoria = sql("SELECT id FROM categorias_gasto ORDER BY id")[0]["id"]
    datos = {"concepto": "Servidor", "categoria_id": categoria, "tipo_doc": "factura", "numero_doc": "F001-9", "proveedor_doc": PROVEEDOR, "proveedor": "Hosting SAC",
             "fecha": "2026-12-03", "monto": "118", "igv": "18", **extra}
    return panel.post("/api/admin/gastos", json=datos)


def lista(panel):
    return panel.get("/api/admin/gastos").json["gastos"]


def test_sin_permiso(web):
    for ruta in ("gastos", "contabilidad", "contabilidad/2026-12.zip", "salud", "buscar?q=ana", "archivos/1"):
        assert web.get(f"/api/admin/{ruta}").status_code == 401, ruta
    assert web.post("/api/admin/gastos", json={}).status_code == 401


# ── Gastos ───────────────────────────────────────────────────────────────────

def test_gasto_de_punta_a_punta(panel, cuenta):
    gid = gasto(panel).json["id"]
    g = lista(panel)[0]
    assert (g["monto"], g["igv"], g["estado"], g["proveedor"]) == (11800, 1800, "por_pagar", "Hosting SAC")
    assert g["observaciones"] == ["Falta el archivo"]
    assert panel.post(f"/api/admin/gastos/{gid}/archivos", **archivo(PDF)).status_code == 201
    assert panel.post(f"/api/admin/gastos/{gid}/archivos", **archivo(b"MZ\x90")).status_code == 400
    g = lista(panel)[0]
    assert not g["observaciones"] and panel.get(f"/api/admin/archivos/{g['archivos'][0]['id']}").data == PDF
    # El mismo comprobante dos veces no entra
    assert gasto(panel).json["campo"] == "numero_doc"
    pago = {"gastos": [gid], "fecha": "2026-12-04", "medio": "transferencia", "cuenta_id": cuenta, "operacion": "777"}
    assert panel.post("/api/admin/gastos/pagar", json={**pago, "monto": "500"}).json["campo"] == "monto"
    pid = panel.post("/api/admin/gastos/pagar", json=pago).json["id"]
    assert lista(panel)[0]["estado"] == "pagado"
    assert panel.post("/api/admin/gastos/pagar", json=pago).status_code == 400
    # Con el pago hecho, el monto no se toca ni se borra
    assert panel.put(f"/api/admin/gastos/{gid}", json={"concepto": "x", "categoria_id": g["categoria_id"], "tipo_doc": "factura", "fecha": "2026-12-03", "monto": 1}).json["campo"] == "monto"
    assert panel.delete(f"/api/admin/gastos/{gid}").status_code == 400
    assert panel.delete(f"/api/admin/gastos/pagos/{pid}").status_code == 200
    ruta = archivos.ruta(sql("SELECT * FROM archivos")[0])
    assert ruta.exists() and panel.delete(f"/api/admin/gastos/{gid}").status_code == 200
    assert not ruta.exists() and lista(panel) == []
    assert {b["accion"] for b in sql("SELECT accion FROM bitacora")} >= {"Gasto registrado", "Gasto pagado", "Gasto eliminado"}


def test_un_pago_va_a_un_solo_beneficiario(panel, cuenta):
    a, b = gasto(panel).json["id"], gasto(panel, numero_doc="F001-10", proveedor_doc="20131312955", proveedor="Otro").json["id"]
    pago = {"gastos": [a, b], "fecha": "2026-12-04", "medio": "transferencia", "cuenta_id": cuenta}
    assert "una sola persona" in panel.post("/api/admin/gastos/pagar", json=pago).json["error"]
    # Un reembolso a quien pagó ambos sí es una sola transferencia
    ids = [gasto(panel, numero_doc=f"B-{n}", reembolsar_a="Rosa Díaz").json["id"] for n in (1, 2)]
    assert panel.post("/api/admin/gastos/pagar", json={**pago, "gastos": ids}).status_code == 201
    assert len(sql("SELECT * FROM proveedores WHERE nombre='Rosa Díaz'")) == 1


@pytest.mark.parametrize("extra, campo", [
    ({"concepto": ""}, "concepto"), ({"monto": "0"}, "monto"), ({"monto": "-5"}, "monto"), ({"proveedor_doc": "20100070971"}, "proveedor_doc"), ({"igv": "60"}, "igv"),
    ({"moneda": "USD"}, "tipo_cambio"), ({"moneda": "USD", "tipo_cambio": "375"}, "tipo_cambio"), ({"categoria_id": 0}, "categoria_id"), ({"fecha": "ayer"}, "fecha")])
def test_gasto_valida(panel, extra, campo):
    r = gasto(panel, **extra)
    assert (r.status_code, r.json["campo"]) == (400, campo)
    assert lista(panel) == [] and not sql("SELECT * FROM proveedores")


def test_dolares_y_honorarios(panel):
    gasto(panel, moneda="USD", monto="20", tipo_cambio="3.755", tipo_doc="exterior", igv="5")
    gasto(panel, tipo_doc="rh", numero_doc="E001-1", monto="2000", retencion="160")
    rh, usd = sorted(lista(panel), key=lambda g: -g["monto"])
    assert (usd["monto"], usd["monto_original"], usd["igv"]) == (7510, 2000, 0)
    assert (rh["a_pagar"], rh["igv"]) == (184000, 0)


def test_leer_xml_de_proveedor(panel):
    r = panel.post("/api/admin/gastos/leer-xml", **archivo(xml("F001-00000123", PROVEEDOR, NUESTRO, "118.00", "18.00"))).json
    assert (r["numero"], r["total"], r["igv"], r["emisor"]["nombre"], r["aviso"]) == ("F001-123", 11800, 1800, "Diseño SAC", None)
    assert panel.post("/api/admin/gastos/leer-xml", **archivo(xml("F001-1", PROVEEDOR, "20131312955", "118.00", "18.00"))).json["aviso"]
    for malo in (xml("E001-1", NUESTRO, PROVEEDOR, "118", "18"), b"<?xml version='1.0'?><!DOCTYPE a [<!ENTITY b 'c'>]><a/>", b"<?xml", PDF, b"<a/>"):
        assert panel.post("/api/admin/gastos/leer-xml", **archivo(malo)).status_code == 400


# ── Bancos ───────────────────────────────────────────────────────────────────

# Lo último primero, como lo bajan varios bancos
MES = """Fecha;Descripcion;Operacion;Importe;Saldo
31/12/2026;PAGO HOSTING;777;-118,00;1.171,95
06/12/2026;ITF;;-0,05;1.289,95
05/12/2026;TRANSFERENCIA;410601;290,00;1.290,00
"""


def test_mes_del_banco_cuadra(panel, cuenta):
    assert subir(panel, cuenta, MES.encode()).json["nuevos"] == 3
    ruta = f"/api/admin/bancos/cuentas/{cuenta}/2026-12"
    m = panel.get("/api/admin/bancos").json["cuentas"][0]["meses"][0]
    assert (m["inicial"], m["final"], m["diferencia"], m["estado"], m["pendientes"]) == (100000, 117195, 0, "por_confirmar", 2)
    eid = panel.put(ruta, json={"saldo_inicial": "1000", "saldo_final": "1,171.95"}).json["id"]
    assert panel.post(f"/api/admin/bancos/estados/{eid}/archivos", **archivo(PDF)).status_code == 201
    m = panel.get("/api/admin/bancos").json["cuentas"][0]["meses"][0]
    assert m["estado"] == "cuadra" and len(m["archivos"]) == 1
    panel.put(ruta, json={"saldo_inicial": "1000", "saldo_final": "1200"})
    m = panel.get("/api/admin/bancos").json["cuentas"][0]["meses"][0]
    assert (m["estado"], m["diferencia"]) == ("no_cuadra", 2805)
    assert panel.delete(ruta).json["quitados"] == 3


def test_el_saldo_sigue_de_un_mes_a_otro(panel, cuenta):
    sin_saldo = "Fecha;Descripcion;Operacion;Importe\n{};ABONO;{};100,00\n"
    for fecha, op in (("15/12/2026", 1), ("15/01/2027", 2)):
        subir(panel, cuenta, sin_saldo.format(fecha, op).encode())
    panel.put(f"/api/admin/bancos/cuentas/{cuenta}/2026-12", json={"saldo_inicial": 50, "saldo_final": 150})
    enero, diciembre = bancos.meses(cuenta)
    assert (diciembre["estado"], enero["inicial"], enero["final"]) == ("cuadra", 15000, 25000)
    panel.put(f"/api/admin/bancos/cuentas/{cuenta}/2027-01", json={"saldo_inicial": 160, "saldo_final": 260})
    assert bancos.meses(cuenta)[0]["estado"] == "no_cuadra"  # no empieza donde terminó diciembre


def test_cargo_propuesto_y_deshacer(panel, cuenta):
    gid = gasto(panel).json["id"]
    panel.post("/api/admin/gastos/pagar", json={"gastos": [gid], "fecha": "2026-12-30", "medio": "transferencia", "cuenta_id": cuenta, "operacion": "0777"})
    fuera = lambda: panel.get("/api/admin/bancos?mes=2026-12").json["fuera"]["gastos"]  # noqa: E731
    subir(panel, cuenta, MES.encode())
    assert len(fuera()) == 1
    cargo = next(m for m in panel.get("/api/admin/bancos").json["movimientos"] if m["operacion"] == "777")
    ruta = f"/api/admin/bancos/movimientos/{cargo['id']}"
    assert panel.post(f"{ruta}/gasto", json={"pago": cargo["propuesta"]["id"]}).status_code == 200
    g = lista(panel)[0]
    assert (g["pagado_at"], g["banco_at"]) == ("2026-12-31", "2026-12-31") and not fuera()
    assert panel.post(f"{ruta}/gasto", json={"pago": cargo["propuesta"]["id"]}).status_code == 400
    assert panel.post(f"{ruta}/clasificar", json={"categoria": "itf"}).status_code == 400
    assert panel.delete(f"/api/admin/gastos/pagos/{g['pago_id']}").status_code == 400
    assert panel.delete(f"/api/admin/bancos/cuentas/{cuenta}/2026-12").status_code == 400
    panel.post(f"{ruta}/separar")
    assert lista(panel)[0]["banco_at"] is None and lista(panel)[0]["estado"] == "pagado"


def test_pagar_un_gasto_desde_el_banco(panel, cuenta):
    a, b = gasto(panel).json["id"], gasto(panel, numero_doc="F001-10", monto="500").json["id"]
    subir(panel, cuenta, MES.encode())
    movs = panel.get("/api/admin/bancos").json["movimientos"]
    cargo, abono = next(m for m in movs if m["operacion"] == "777"), next(m for m in movs if m["monto"] > 0)
    assert panel.post(f"/api/admin/bancos/movimientos/{cargo['id']}/gasto", json={"gastos": [b]}).status_code == 400
    assert panel.post(f"/api/admin/bancos/movimientos/{abono['id']}/gasto", json={"gastos": [a]}).status_code == 400
    assert not sql("SELECT * FROM pagos_gasto")
    assert panel.post(f"/api/admin/bancos/movimientos/{cargo['id']}/gasto", json={"gastos": [a]}).status_code == 200
    assert next(g for g in lista(panel) if g["id"] == a)["operacion"] == "777"


def test_reglas_solo_tocan_cargos_pendientes(panel, cuenta):
    subir(panel, cuenta, MES.encode())
    antes = bancos.tablero()["reglas"]
    try:
        assert panel.put("/api/admin/bancos/reglas", json={"reglas": [{"contiene": "Hosting", "categoria": "comision"}, {"contiene": "transferencia", "categoria": "comision"}]}).json["aplicadas"] == 1
        assert sql("SELECT categoria FROM movimientos_banco WHERE monto>0")[0]["categoria"] is None
        assert panel.put("/api/admin/bancos/reglas", json={"reglas": [{"contiene": "a", "categoria": "itf"}]}).status_code == 400
    finally:
        bancos.guardar_reglas(antes)


def test_cuentas_publicadas_llegan_a_bancos(panel):
    cuenta_web = {"bank_name": "BCP", "account": "191-1234567-0-11", "currency": "PEN"}
    for _ in range(2):
        models.save_payment_config({"bank_accounts": [cuenta_web, {**cuenta_web, "account": "19112345670 11"}]})
    assert [c["numero"] for c in sql("SELECT numero FROM cuentas_banco")] == ["191-1234567-0-11"]
    models.save_payment_config({"bank_accounts": []})
    assert len(sql("SELECT * FROM cuentas_banco")) == 1


# ── Portal de SUNAT (Clave SOL) ──────────────────────────────────────────────

def importar(panel, crudo, pedidos=()):
    return panel.post("/api/admin/comprobantes/importar", **archivo(crudo, pedidos=[str(p) for p in pedidos]))


def test_borrador_emitido_con_clave_sol(panel, web, alumna, enviados):
    oid = pedido("ana@x.pe")
    cid = borrador(panel, [oid]).json["id"]
    ruta = f"/api/admin/comprobantes/{cid}/sol"
    for malo in (xml("EB01-7", NUESTRO, "12345678", "200.00", "30.51", "03", tipo_doc="1"), xml("EB01-7", PROVEEDOR, "12345678", "290.00", "44.24", "03", tipo_doc="1"),
                 xml("B001-7", NUESTRO, "12345678", "290.00", "44.24", "03", tipo_doc="1")):
        assert panel.post(ruta, **archivo(malo)).status_code == 400
    original = xml("EB01-7", NUESTRO, "12345678", "290.00", "44.24", "03", tipo_doc="1")
    r = panel.post(ruta, **archivo(original)).json
    assert (r["numero"], r["modo"], r["origen"], r["estado"], r["fecha_emision"]) == ("EB01-00000007", "real", "sol", "emitido", "2026-12-05")
    # El XML se entrega byte a byte, con su firma; el PDF lleva nuestro diseño
    assert panel.get(f"/api/admin/comprobantes/{cid}/xml").data == original
    assert web.get(f"/api/cuenta/comprobantes/{cid}.xml").data == original
    assert web.get(f"/api/cuenta/comprobantes/{cid}.pdf").data.startswith(b"%PDF")
    assert panel.post(f"/api/admin/comprobantes/{cid}/enviar", json={}).status_code == 200
    # La numeración de la plataforma sigue aparte
    assert emitido(panel, [pedido()])["correlativo"] == 1
    assert panel.post(ruta, **archivo(original)).status_code == 400


def test_sol_solo_con_el_numero(panel):
    cid = borrador(panel, [pedido()]).json["id"]
    ruta = f"/api/admin/comprobantes/{cid}/sol"
    assert panel.post(ruta, data={"numero": "B001-3", "fecha": "2026-12-05"}).json["campo"] == "numero"
    assert panel.post(ruta, data={"numero": "EB01-3", "fecha": "2099-12-05"}).json["campo"] == "fecha"
    assert panel.post(ruta, data={"numero": "EB01-3", "fecha": "2026-12-05"}).json["numero"] == "EB01-00000003"
    assert panel.get(f"/api/admin/comprobantes/{cid}/pdf").status_code == 400
    assert panel.delete(f"/api/admin/comprobantes/{cid}/registro").status_code == 200
    assert not sql("SELECT * FROM comprobante_lineas")


def test_importar_factura_y_su_nota(panel):
    a, b = pedido("a@x.pe"), pedido("b@x.pe")
    factura = xml("E001-25", NUESTRO, PROVEEDOR, "580.00", "88.47")
    assert importar(panel, xml("E001-26", NUESTRO, PROVEEDOR, "580.00", "88.47", modifica="E001-25")).status_code == 400
    assert importar(panel, factura, [a]).json["campo"] == "pedidos"
    cid = importar(panel, factura, [a, b]).json["id"]
    lineas = comp.ver(cid)["lineas"]
    assert sum(x["igv"] for x in lineas) == 8847 and {x["order_id"] for x in lineas} == {a, b}
    assert importar(panel, factura).status_code == 400
    assert {o["empresa_id"] for o in sql("SELECT empresa_id FROM orders")} == {sql("SELECT id FROM empresas")[0]["id"]}
    assert importar(panel, xml("E001-26", NUESTRO, PROVEEDOR, "580.00", "88.47", modifica="E001-00000025")).status_code == 201
    assert next(c for c in comp.listar() if c["id"] == cid)["acreditado"] == 58000
    assert panel.delete(f"/api/admin/comprobantes/{cid}/registro").status_code == 400
    assert borrador(panel, [a]).status_code == 201


def test_nota_de_uno_de_sunat_no_sale_de_prueba(panel):
    cid = importar(panel, xml("E001-25", NUESTRO, PROVEEDOR, "290.00", "44.24"), [pedido()]).json["id"]
    nid = panel.post(f"/api/admin/comprobantes/{cid}/nota", json={"motivo_codigo": "01"}).json["id"]
    assert "Clave SOL" in panel.post(f"/api/admin/comprobantes/{nid}/emitir").json["error"]


def test_donde_esta_el_dinero(panel, cuenta):
    oid = pedido()
    cid = importar(panel, xml("E001-25", NUESTRO, PROVEEDOR, "290.00", "44.24"), [oid]).json["id"]
    cobro = lambda: next(c for c in comp.listar() if c["id"] == cid)["cobro"]  # noqa: E731
    assert cobro() == "por_cobrar"
    cob.registrar_pago(oid, {"monto": 290, "fecha": "2026-12-05", "medio": "transferencia", "operacion": "410601"}, "ana")
    assert cobro() == "sin_estado"
    subir(panel, cuenta, MES.encode())
    assert cobro() == "sin_deposito"
    abono = next(m for m in panel.get("/api/admin/bancos").json["movimientos"] if m["monto"] > 0)
    panel.post(f"/api/admin/bancos/movimientos/{abono['id']}/conciliar", json={"pagos": [abono["propuesta"]["id"]]})
    assert cobro() == "en_banco"


# ── Contabilidad ─────────────────────────────────────────────────────────────

@pytest.fixture
def diciembre(panel, cuenta):
    """Un mes con una venta, una compra y el banco."""
    oid = pedido()
    importar(panel, xml("E001-25", NUESTRO, PROVEEDOR, "290.00", "44.24"), [oid])
    cob.registrar_pago(oid, {"monto": 290, "fecha": "2026-12-05", "medio": "transferencia", "operacion": "410601"}, "ana")
    gid = gasto(panel, concepto="=1+1").json["id"]
    panel.post(f"/api/admin/gastos/{gid}/archivos", **archivo(PDF))
    subir(panel, cuenta, MES.encode())
    for m in panel.get("/api/admin/bancos").json["movimientos"]:
        if m["monto"] == 29000:
            panel.post(f"/api/admin/bancos/movimientos/{m['id']}/conciliar", json={"pagos": [m["propuesta"]["id"]]})
        elif m["monto"] == -11800:
            panel.post(f"/api/admin/bancos/movimientos/{m['id']}/gasto", json={"gastos": [gid]})
    eid = panel.put(f"/api/admin/bancos/cuentas/{cuenta}/2026-12", json={"saldo_inicial": 1000, "saldo_final": 1171.95}).json["id"]
    panel.post(f"/api/admin/bancos/estados/{eid}/archivos", **archivo(PDF))
    return gid


def test_mes_completo_y_entregado(panel, diciembre):
    emitido(panel, [pedido("z@x.pe")])  # lo de prueba no cuenta
    s = panel.get("/api/admin/contabilidad?mes=2026-12").json
    assert s["totales"] == {"ventas": 29000, "ventas_igv": 4424, "compras": 11800, "compras_igv": 1800, "cobrado": 29000, "pagado": 11805, "igv": 2624, "resultado": 17195}
    assert s["faltan"] == 0, [c for c in s["control"] if c["n"]]
    assert panel.post("/api/admin/contabilidad/2026-12/entrega", json={"nota": "por correo"}).status_code == 201
    assert panel.get("/api/admin/contabilidad?mes=2026-12").json["nuevos"] == 0
    gasto(panel, numero_doc="F001-99")
    s = panel.get("/api/admin/contabilidad?mes=2026-12").json
    assert (s["nuevos"], s["faltan"], len(s["entregas"])) == (1, 1, 1)
    assert panel.get("/api/admin/contabilidad?mes=2026-13").status_code == 400


def test_excel_y_paquete(panel, diciembre):
    wb = load_workbook(io.BytesIO(panel.get("/api/admin/contabilidad/2026-12.xlsx").data))
    assert wb.sheetnames == ["Resumen", "Registro de ventas", "Registro de compras", "Cobros", "Pagos de gastos", "BBVA 6044 PEN"]
    assert wb["Registro de ventas"]["K2"].value == 290 and wb["Registro de compras"]["L2"].value == 118
    assert wb["Registro de compras"]["G2"].data_type == "s"  # el texto de fuera nunca es una fórmula
    banco = {ws_f[1].value: ws_f[3].value for ws_f in wb["BBVA 6044 PEN"].iter_rows(min_row=5)}
    assert banco["Saldo inicial"] == 1000 and banco["Saldo final del estado de cuenta"] == 1171.95 and banco["Saldo calculado"] == "=D7+E5-D5"
    r = panel.get("/api/admin/contabilidad/2026-12.zip")
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        nombres = z.namelist()
        assert z.testzip() is None and len(nombres) == 5
        assert {n.split("/")[0] for n in nombres if "/" in n} == {"Ventas", "Compras", "Bancos"}
        ET.fromstring(z.read("Ventas/E001-00000025.xml"))


def test_mes_vacio(panel, cuenta):
    assert load_workbook(io.BytesIO(panel.get("/api/admin/contabilidad/2026-03.xlsx").data)).sheetnames[0] == "Resumen"
    assert panel.get("/api/admin/contabilidad/2026-03.zip").status_code == 200


def test_pagos_antiguos_sin_fecha(panel):
    oid = pedido()
    cob.registrar_pago(oid, {"monto": 290, "fecha": "2026-12-05", "medio": "yape"}, "ana")
    sql("UPDATE pagos SET fecha=NULL")
    p = panel.get("/api/admin/contabilidad").json["sin_fecha"][0]
    assert panel.put("/api/admin/pagos/fechas", json={"fechas": {p["id"]: "2099-01-01"}}).status_code == 400
    assert panel.put("/api/admin/pagos/fechas", json={"fechas": {p["id"]: "2026-11-02"}}).status_code == 200
    panel.put("/api/admin/pagos/fechas", json={"fechas": {p["id"]: "2026-11-09"}})  # una fecha puesta no se pisa
    assert sql("SELECT fecha FROM pagos")[0]["fecha"] == "2026-11-02" and estado(oid) == "paid"


# ── Salud, correos y buscador ────────────────────────────────────────────────

def test_salud_no_se_cae_ni_envia(panel, monkeypatch):
    monkeypatch.setattr(salud.requests, "get", lambda *a, **k: (_ for _ in ()).throw(salud.requests.ConnectionError()))
    monkeypatch.setattr(salud, "_vence", lambda host: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(salud, "_imagenes", lambda: pytest.fail("red"))
    monkeypatch.setattr(salud, "_GRUPOS", tuple((g, tuple(t for t in ts if t[0] != "Imágenes y constancias")) for g, ts in salud._GRUPOS))
    salud._guardado.clear()
    oid = pedido()
    sql("UPDATE orders SET comprobante_type='factura', taxpayer_id='20100070971' WHERE id=?", oid)
    r = panel.get("/api/admin/salud?otra_vez=1").json
    tarjetas = {t["titulo"]: t for g in r["grupos"] for t in g["tarjetas"]}
    assert [g["nombre"] for g in r["grupos"]] == ["Página", "Datos", "Comunicaciones"]
    assert tarjetas["Base de datos"]["estado"] == "ok" and tarjetas["Página web"]["estado"] == "error" and tarjetas["Correo de salida"]["resumen"] == "Apagado"
    assert next(x for x in r["revisiones"] if "RUC" in x["titulo"])["filas"][0]["pedido"] == oid
    salud._guardado.clear()


def test_cada_correo_queda_anotado(monkeypatch):
    class Servidor:
        falla = False

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def send_message(self, msg):
            if self.falla:
                raise OSError("buzón lleno")

    monkeypatch.setenv("MAIL_ENABLED", "1")
    monkeypatch.setattr(correo, "conectar", Servidor)
    msg = correo.armar("luz@x.pe", "Hola", "t", ["p"], "Entrar", "https://x/#secreto")
    assert correo.enviar(msg)
    Servidor.falla = True
    with pytest.raises(OSError):
        correo.enviar(msg)
    filas = sql("SELECT * FROM correos ORDER BY id")
    assert [f["enviado"] for f in filas] == [1, 0] and "buzón" in filas[1]["error"] and "secreto" not in str([dict(f) for f in filas])


def test_buscador(panel, cuenta):
    oid = pedido("luz@x.pe")
    gasto(panel, concepto="Diseño del logo")
    subir(panel, cuenta, MES.encode())
    tipos = lambda q: {r["tipo"] for r in panel.get(f"/api/admin/buscar?q={q}").json["resultados"]}  # noqa: E731
    assert tipos(f"ORD-{oid:04d}") == {"pedido"} and tipos("diseno logo") == {"gasto"} and tipos("0410601") == {"banco"} and "alumno" in tipos("luz@x.pe")
    assert tipos("a") == set() and tipos("%25") == set()


def test_pendientes_incluye_gastos(panel):
    gasto(panel, vence_at="2026-12-01")
    r = panel.get("/api/admin/inicio").json
    assert len(r["listas"]["gastos_por_pagar"]) == 1 and len(r["listas"]["gastos_sin_sustento"]) == 1
    assert r["dinero"]["por_pagar"] == 11800
    assert gastos.por_atender()["gastos_por_pagar"][0]["monto"] == 11800


def test_migracion_repetible():
    import db

    antes = {t["name"]: len(sql(f"SELECT 1 FROM {t['name']}")) for t in sql("SELECT name FROM sqlite_master WHERE type='table'")}
    db._db_initialized = False
    db.ensure_db()
    assert antes == {t: len(sql(f"SELECT 1 FROM {t}")) for t in antes}
    assert cdb.ruc_valido(NUESTRO) and contabilidad and ubl
