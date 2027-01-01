"""Público, campañas, avisos, bajas y respuestas. Nada sale de aquí: los envíos se capturan."""
import smtplib
import time

import pytest

import cobranza_db as cob
import comunicaciones as com
import correo
import cuentas_db as cdb
import models

DIA = 86400
CAMPANA = {"asunto": "Nuevo curso para ti", "titulo": "{{nombre}}, abrimos inscripciones", "cuerpo": "Hola.\n\n- Uno\n- Dos", "boton": "Ver el curso", "enlace": "/curso.html?slug=niif"}


def sql(q, args=()):
    with cob.transaccion() as conn:
        return [dict(f) for f in conn.execute(q, args).fetchall()]


@pytest.fixture
def salidas(monkeypatch):
    lista = []

    def enviar(msg):
        if "noexiste" in msg["To"]:
            raise smtplib.SMTPRecipientsRefused({msg["To"]: (550, b"no existe")})
        if "caido" in msg["To"]:
            raise OSError("sin servidor")
        lista.append(msg)
        correo._anotar(msg)
        return True

    monkeypatch.setattr(correo, "enviar", enviar)
    monkeypatch.setattr(correo, "activo", lambda: True)
    return lista


def persona(email, nombres="Ana", apellidos="Paz", acepta=True, uid=None):
    pid = cdb.crear_persona({"email": email, "nombres": nombres, "apellidos": apellidos, "acepta_comunicaciones": acepta}, "panel")
    if uid:
        cdb.marcar(pid, moodle_user_id=uid)
    return pid


def matricula(uid, inicio=-10, fin=80, acceso=None):
    t = int(time.time())
    sql("INSERT INTO moodle_matriculas (moodle_user_id, moodle_course_id, titulo, inicio, fin, activa, ultimo_acceso) VALUES (?,5,'NIIF',?,?,1,?)", (uid, t + inicio * DIA, t + fin * DIA, acceso))
    sql("INSERT OR IGNORE INTO moodle_lecturas VALUES (?,?,0)", (uid, t))


def pedido(pid, email, dias=5, **mas):
    oid = models.create_order({"persona_id": pid, "course_id": 1, "course_title": "NIIF", "student_name": "Ana Paz", "student_email": email, "amount": 290, **mas})
    sql("UPDATE orders SET created_at=datetime('now', ?) WHERE id=?", (f"-{dias} days", oid))
    sql("UPDATE orders SET created_at=replace(created_at,' ','T') WHERE id=?", (oid,))
    return oid


def enviar_toda(panel, cid):
    total = panel.get(f"/api/admin/campanas/{cid}/revisar").json["total"]
    r = panel.post(f"/api/admin/campanas/{cid}/enviar", json={"total": total})
    assert r.status_code == 202, r.json
    com.enviar_campana(cid)


# ── Público ──

def test_publico_une_por_correo(panel):
    a = persona("ana@x.pe", uid=7)
    matricula(7)
    pedido(persona("leo@x.pe", "Leo"), "leo@x.pe")
    persona("eva@x.pe", "Eva")
    sql("INSERT INTO subscriptions (email, created_at) VALUES ('ANA@x.pe','2026-01-01')")
    sql("INSERT INTO contact_messages (name,email,message,created_at) VALUES ('Ana P','ana@x.pe','Hola','2026-01-02')")
    sql("INSERT INTO empresas (ruc,razon_social,email_facturacion,created_at,updated_at) VALUES ('20100070970','ACME SAC','pagos@acme.pe','x','x')")
    r = panel.post("/api/admin/publico", json={"lineas": "ana@x.pe\nRosa Díaz, rosa@x.pe, 999 888 777\nsin correo\nrosa@x.pe", "origen": "Charla"}).json
    assert (r["nuevos"], r["repetidos"], r["malas"]) == (1, 2, ["sin correo"])
    g = {f["email"]: f for f in panel.get("/api/admin/publico").json["gente"]}
    assert len(g) == 5 and g["ana@x.pe"]["persona_id"] == a
    assert set(g["ana@x.pe"]["de"]) == {"alumnos", "suscriptores", "contactos"} and g["ana@x.pe"]["cursos"][0]["vigente"]
    assert g["leo@x.pe"]["de"] == ["incompletos"] and g["eva@x.pe"]["de"] == ["cuentas"]
    assert (g["rosa@x.pe"]["nombre"], g["rosa@x.pe"]["celular"], g["rosa@x.pe"]["autoriza"]) == ("Rosa Díaz", "999 888 777", False)
    assert panel.post("/api/admin/publico/quitar", json={"email": "ana@x.pe"}).status_code == 200  # solo la quita del boletín
    assert panel.post("/api/admin/publico/quitar", json={"email": "ana@x.pe"}).status_code == 400
    assert cdb.persona_por_id(a)


# ── Campañas ──

def test_campana_completa(panel, salidas, web):
    persona("ana@x.pe", "ana", uid=7)
    matricula(7)
    persona("leo@x.pe", "Leo")
    persona("noexiste@x.pe", "No")
    persona("sinpermiso@x.pe", "Sin", acepta=False)
    sql("INSERT INTO empresas (ruc,razon_social,email_facturacion,created_at,updated_at) VALUES ('20100070970','ACME SAC','pagos@acme.pe','x','x')")
    base = {**CAMPANA, "audiencia": {"grupos": ["alumnos", "cuentas", "empresas"]}}
    cid = panel.post("/api/admin/campanas", json=base).json["id"]
    r = panel.get(f"/api/admin/campanas/{cid}/revisar").json
    assert r["total"] == 3 and r["fuera"]["sin_autorizar"] == 2 and "abrimos inscripciones" in r["html"]
    # Quien ya lleva el curso no recibe su promoción
    panel.put(f"/api/admin/campanas/{cid}", json={**base, "curso_id": 1, "audiencia": {**base["audiencia"], "sin_autorizar": True}})
    r = panel.get(f"/api/admin/campanas/{cid}/revisar").json
    assert r["total"] == 4 and r["fuera"]["ya_lo_tienen"] == 1
    assert panel.post(f"/api/admin/campanas/{cid}/enviar", json={"total": 3}).status_code == 400  # no es lo que aprobó
    assert not salidas
    enviar_toda(panel, cid)
    assert {m["To"] for m in salidas} == {"leo@x.pe", "sinpermiso@x.pe", "pagos@acme.pe"}
    a_empresa = next(m for m in salidas if m["To"] == "pagos@acme.pe")
    assert "ACME" not in correo.html_de(a_empresa) and ">Abrimos inscripciones</h1>" in correo.html_de(a_empresa)
    assert panel.post(f"/api/admin/campanas/{cid}/enviar", json={"total": 4}).status_code == 400
    c = panel.get("/api/admin/campanas").json["campanas"][0]
    assert c["estado"] == "enviada" and c["conteo"] == {"enviado": 3, "error": 1}
    assert sql("SELECT motivo FROM correo_bajas WHERE email='noexiste@x.pe'") == [{"motivo": "rebote"}]
    assert panel.delete(f"/api/admin/campanas/{cid}").status_code == 400
    # El enlace de baja funciona sin sesión, y nadie puede fabricar otro
    leo = next(m for m in salidas if m["To"] == "leo@x.pe")
    codigo = leo["List-Unsubscribe"].split("t=")[1].rstrip(">")
    assert "leo" not in codigo and web.post(f"/api/baja?t={codigo[:-1]}x").status_code == 400
    assert web.post(f"/api/baja?t={codigo}", data={"List-Unsubscribe": "One-Click"}).status_code == 200
    assert not next(f for f in com.publico() if f["email"] == "leo@x.pe")["autoriza"]
    van, fuera = com.destinatarios({"grupos": ["cuentas"], "sin_autorizar": True})
    assert "leo@x.pe" not in {f["email"] for f in van} and fuera["bajas"] == 2
    assert web.post("/api/baja", json={"t": codigo, "volver": True}).status_code == 200
    assert "leo@x.pe" in {f["email"] for f in com.destinatarios({"grupos": ["cuentas"]})[0]}


def test_la_casilla_del_perfil_y_las_bajas_dicen_lo_mismo():
    pid = persona("ana@x.pe")
    cdb.actualizar_persona(pid, {"acepta_comunicaciones": False})
    assert sql("SELECT email FROM correo_bajas") == [{"email": "ana@x.pe"}]
    cdb.actualizar_persona(pid, {"acepta_comunicaciones": True})
    assert not sql("SELECT email FROM correo_bajas")


def test_campana_interrumpida_no_repite(panel, salidas):
    for i in range(4):
        persona(f"p{i}@x.pe")
    cid = panel.post("/api/admin/campanas", json={**CAMPANA, "audiencia": {"grupos": ["cuentas"]}}).json["id"]
    assert panel.post(f"/api/admin/campanas/{cid}/enviar", json={"total": 4}).status_code == 202
    primero = com._siguiente(cid)  # el servidor se reinicia justo aquí
    assert panel.post(f"/api/admin/campanas/{cid}/enviar", json={}).status_code == 400  # todavía parece viva
    sql("UPDATE campanas SET latido=1")
    assert panel.get("/api/admin/campanas").json["campanas"][0]["estado"] == "interrumpida"
    assert panel.post(f"/api/admin/campanas/{cid}/enviar", json={}).status_code == 202
    com.enviar_campana(cid)
    com.enviar_campana(cid)
    assert sorted(m["To"] for m in salidas) == sorted({f"p{i}@x.pe" for i in range(4)} - {primero["email"]})


def test_campana_respeta_limite_y_fallas(panel, salidas, monkeypatch):
    for i in range(3):
        persona(f"p{i}@x.pe")
    cid = panel.post("/api/admin/campanas", json={**CAMPANA, "audiencia": {"grupos": ["cuentas"]}}).json["id"]
    monkeypatch.setattr(com, "LIMITE_DIARIO", com.RESERVA + 2)
    enviar_toda(panel, cid)
    c = panel.get("/api/admin/campanas").json["campanas"][0]
    assert len(salidas) == 2 and c["estado"] == "pausada" and "límite" in c["detalle"]
    monkeypatch.setattr(com, "LIMITE_DIARIO", 300)
    assert panel.post(f"/api/admin/campanas/{cid}/enviar", json={}).status_code == 202
    com.enviar_campana(cid)
    assert len(salidas) == 3
    for i in range(5):
        persona(f"caido{i}@x.pe")
    otra = panel.post("/api/admin/campanas", json={**CAMPANA, "audiencia": {"grupos": ["cuentas"]}}).json["id"]
    sql("DELETE FROM personas WHERE email LIKE 'p%'")
    enviar_toda(panel, otra)
    c = panel.get("/api/admin/campanas").json["campanas"][0]
    assert c["estado"] == "pausada" and c["conteo"] == {"error": 3, "pendiente": 2}


@pytest.mark.parametrize("cambio, campo", [
    ({"cuerpo": "[COMPLETAR: fecha]"}, "cuerpo"), ({"asunto": "Hola {{apellido}}"}, "asunto"), ({"titulo": "Hola {{nombre"}, "titulo"),
    ({"enlace": "javascript:alert(1)"}, "enlace"), ({"enlace": ""}, "enlace"), ({"cuerpo": " "}, "cuerpo")])
def test_campana_incompleta_no_sale(panel, salidas, cambio, campo):
    persona("ana@x.pe")
    cid = panel.post("/api/admin/campanas", json={**CAMPANA, **cambio, "audiencia": {"grupos": ["cuentas"]}}).json["id"]
    r = panel.post(f"/api/admin/campanas/{cid}/enviar", json={"total": 1})
    assert r.status_code == 400 and r.json["campo"] == campo and not salidas


def test_el_mensaje_escapa_lo_escrito():
    html = correo.html_de(com.mensaje({**CAMPANA, "titulo": "{{nombre}} <script>", "cuerpo": "<img src=x onerror=1>"}, "a@x.pe", {"nombre": "<b>Ana"}))
    assert "<script>" not in html and "<img src=x" not in html and "<b>Ana" not in html


# ── Avisos ──

def encender(panel, clave, **mas):
    a = next(x for x in panel.get("/api/admin/avisos").json["avisos"] if x["clave"] == clave)
    r = panel.put(f"/api/admin/avisos/{clave}", json={**a, "activo": True, **mas})
    assert r.status_code == 200, r.json


def test_apagados_no_escriben_a_nadie(panel, salidas):
    persona("ana@x.pe", uid=7)
    matricula(7)
    assert com.preparar_avisos() == {"enviados": 0, "por_aprobar": 0} and not salidas
    assert next(a for a in panel.get("/api/admin/avisos").json["avisos"] if a["clave"] == "no_entro")["cumplen"] == 1


def test_avisos_de_curso_salen_una_vez(panel, salidas):
    persona("noentro@x.pe", uid=1); matricula(1)
    persona("entro@x.pe", uid=2); matricula(2, acceso=5)
    persona("antiguo@x.pe", uid=3); matricula(3, inicio=-60)
    persona("termina@x.pe", uid=4); matricula(4, inicio=-60, fin=3, acceso=5)
    persona("termino@x.pe", uid=5, acepta=True); matricula(5, inicio=-90, fin=-2, acceso=5)
    persona("terminobaja@x.pe", uid=6); matricula(6, inicio=-90, fin=-2, acceso=5)
    sql("UPDATE personas SET acepta_comunicaciones=0 WHERE email='terminobaja@x.pe'")
    for clave in ("no_entro", "acceso_termina", "termino"):
        encender(panel, clave)
    assert com.preparar_avisos()["enviados"] == 3
    com.preparar_avisos()
    assert sorted(m["To"] for m in salidas) == ["noentro@x.pe", "termina@x.pe", "termino@x.pe"]
    assert "{{" not in "".join(correo.html_de(m) + m["Subject"] for m in salidas)
    assert "baja.html#" in correo.html_de(next(m for m in salidas if m["To"] == "termino@x.pe"))  # invita a comprar: se puede dejar
    assert "baja.html" not in correo.html_de(next(m for m in salidas if m["To"] == "termina@x.pe"))


def test_curso_empieza_usa_la_fecha_del_curso(panel, salidas):
    persona("ana@x.pe", uid=1)
    matricula(1)
    encender(panel, "curso_empieza")
    assert com.preparar_avisos()["enviados"] == 0
    sql("UPDATE courses SET inicia_el=date('now','-5 hours','+2 days')")
    assert com.preparar_avisos()["enviados"] == 1 and "empieza el" in salidas[0]["Subject"]


def test_ningun_cobro_sale_solo(panel, salidas):
    pid = persona("ana@x.pe")
    debe = pedido(pid, "ana@x.pe")
    avisado = pedido(persona("leo@x.pe"), "leo@x.pe")
    cob.pago_de_la_web(avisado, 290, "transferencia", "123", None)  # dice que pagó: no se le cobra
    pagado = pedido(persona("eva@x.pe"), "eva@x.pe")
    encender(panel, "pago_pendiente")
    assert com.preparar_avisos() == {"enviados": 0, "por_aprobar": 2} and not salidas
    cola = panel.get("/api/admin/avisos").json["cola"]
    assert {c["email"] for c in cola} == {"ana@x.pe", "eva@x.pe"} and "S/ 290.00" in cola[0]["html"]
    cob.registrar_pago(pagado, {"monto": "290", "fecha": cob.hoy(), "medio": "transferencia"}, "x")  # pagó mientras esperaba
    for c in cola:
        com.enviar_aviso(c["id"], "jefe@x.pe")
        com.enviar_aviso(c["id"], "jefe@x.pe")
    assert [m["To"] for m in salidas] == ["ana@x.pe"]
    assert com.preparar_avisos()["por_aprobar"] == 0  # no se repite antes de 7 días
    sql("UPDATE envios SET created_at='2026-01-01', enviado_at='2026-01-01' WHERE email='ana@x.pe'")
    assert com.preparar_avisos()["por_aprobar"] == 1
    fila = panel.get("/api/admin/avisos").json["cola"][0]
    assert panel.post("/api/admin/avisos/cola", json={"ids": [fila["id"]], "aprobar": False}).json == {"descartados": 1}
    assert com.enviar_aviso(fila["id"], "x") == "ya_atendido" and len(salidas) == 1 and debe


def test_editar_aviso(panel, salidas):
    a = panel.get("/api/admin/avisos").json["avisos"][0]
    assert panel.put("/api/admin/avisos/pago_pendiente", json={**a, "cuerpo": "Vence {{fecha}}"}).json["campo"] == "cuerpo"
    assert panel.post("/api/admin/avisos/pago_pendiente/previa", json={**a, "titulo": "Mi texto"}).json["html"].count("Mi texto") == 1
    assert panel.put("/api/admin/avisos/pago_pendiente", json={**a, "titulo": "Mi texto"}).status_code == 200
    com.crear_tablas()
    assert panel.get("/api/admin/avisos").json["avisos"][0]["titulo"] == "Mi texto"  # actualizar el sistema no lo pisa


# ── Contacto, compras e historial ──

def test_responder_un_mensaje(panel, web, salidas, monkeypatch):
    for k, v in {"MAIL_ENABLED": "1", "SMTP_HOST": "x", "MAIL_FROM": "akatdemy@katarzyna.pe"}.items():
        monkeypatch.setenv(k, v)
    pid = persona("ana@x.pe")
    assert web.post("/api/contact", json={"name": "Ana\r\nBcc: x@x.pe", "email": "ana@x.pe", "subject": "Curso", "message": "¿Cuándo <b>empieza</b>?"}).status_code == 201
    assert salidas[0]["Reply-To"] == "ana@x.pe" and "Bcc" not in salidas[0].keys()
    m = panel.get("/api/admin/mensajes").json[0]
    assert m["status"] == "new" and m["persona_id"] == pid
    assert panel.post(f"/api/admin/mensajes/{m['id']}/responder", json={"texto": " "}).status_code == 400
    assert panel.post(f"/api/admin/mensajes/{m['id']}/responder", json={"texto": "El lunes.\n\nSaludos"}).status_code == 201
    assert salidas[-1]["To"] == "ana@x.pe" and "El lunes." in correo.html_de(salidas[-1])
    m = panel.get("/api/admin/mensajes").json[0]
    assert m["status"] == "atendido" and m["respuestas"][0]["texto"].startswith("El lunes")
    historial = panel.get(f"/api/admin/personas/{pid}").json["correos"]
    assert historial[0]["asunto"] == "Respuesta a tu consulta: Curso"


def test_correos_de_compra(monkeypatch):
    monkeypatch.setattr(models, "medios_de_pago", lambda *a: ([{"clave": "transferencia", "cuentas": [{"bank_name": "BBVA", "account": "001-1", "cci": "002", "currency": "PEN", "holder": "KATARZYNA SAC"}]},
                                                              {"clave": "yape", "nombre": "Yape", "numero": "987654321", "qr_url": "https://x.pe/qr.png"}], {}))
    pid = persona("ana@x.pe")
    o = models.fetch_order_by_id(pedido(pid, "ana@x.pe", taxpayer_id="12345678", taxpayer_name="Ana Paz", comprobante_type="boleta"))
    sin, con = correo.html_de(correo.correo_pedido(o, False)), correo.html_de(correo.correo_pedido(o, True))
    assert all(x in sin for x in ("BBVA", "001-1", "987654321", "https://x.pe/qr.png", "S/ 290.00"))
    assert "001-1" not in con and "comprobar tu pago" in con
    assert "cid:" not in sin and "base64" not in sin
    assert "001-1" in correo.correo_pedir_constancia(o, 29000).get_body(("plain",)).get_content()


def test_el_alumno_envia_su_constancia(web, alumna, panel, monkeypatch):
    import io

    import app as aplicacion

    monkeypatch.setattr(aplicacion, "upload_file_object", lambda *a, **k: {"url": "https://s3/x.jpg"})
    monkeypatch.setattr(aplicacion, "_avisar_constancia", lambda oid: None)
    mio, ajeno = pedido(alumna, "ana@x.pe"), pedido(persona("leo@x.pe"), "leo@x.pe")
    enviar = lambda oid, tipo="image/jpeg": web.post(f"/api/cuenta/pedidos/{oid}/constancia", data={"file": (io.BytesIO(b"x"), "a.jpg", tipo), "operacion": "00123"})  # noqa: E731
    assert enviar(ajeno).status_code == 404 and enviar(mio, "text/html").status_code == 400
    assert enviar(mio).status_code == 201 and enviar(mio).status_code == 400
    p = next(o for o in cob.cobranzas() if o["id"] == mio)
    assert p["estado"] == "por_verificar" and p["pagos"][0]["operacion"]


def test_boleta_con_carne_de_extranjeria(web, alumna):
    compra = {"course_slug": "niif", "comprobante_type": "boleta", "taxpayer_name": "Ana García", "payment_method": "transferencia"}
    assert web.post("/api/checkout", json={**compra, "taxpayer_id": "123"}).status_code == 400
    r = web.post("/api/checkout", json={**compra, "taxpayer_id": "00123456X", "taxpayer_doc_type": "CE"})
    assert r.status_code == 201, r.json
    p = cdb.persona_por_id(alumna)
    assert (p["tipo_doc"], p["num_doc"]) == ("CE", "00123456X")


def test_la_web_dice_lo_que_dura_el_acceso(web):
    assert web.get("/api/courses/niif").json["dias_acceso"] == 90
