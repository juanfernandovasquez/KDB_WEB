import re

import app as aplicacion
import cuentas_db as cdb
import db
import models
import moodle_service

ALTA = {"nombres": "Luz", "apellidos": "Paz Ríos", "email": "Luz@x.pe", "acepta_terminos": True}
COMPRA = {"course_slug": "niif", "student_name": "Luz Paz", "student_email": "luz@x.pe", "taxpayer_id": "12345678", "taxpayer_name": "Luz Paz"}


def enlace(msg):
    return re.search(r"crear-clave\.html#(\S+)", msg.get_body(("plain",)).get_content()).group(1)


def sql(consulta, *args):
    conn = db.get_conn()
    filas = [dict(f) for f in conn.execute(consulta, args).fetchall()]
    conn.commit()
    conn.close()
    return filas


def test_registro_completo(web, enviados):
    assert web.post("/api/cuenta/registro", json=ALTA).status_code == 202
    token = enlace(enviados[0])
    assert web.post("/api/cuenta/clave/datos", json={"token": token}).json["nueva"] is True
    assert web.post("/api/cuenta/clave", json={"token": token, "clave": "corta"}).json["campo"] == "clave"
    assert web.post("/api/cuenta/clave", json={"token": token, "clave": "una-buena-1"}).status_code == 200
    assert web.get("/api/cuenta").json["persona"]["email"] == "luz@x.pe"
    # El enlace vale una sola vez
    assert web.post("/api/cuenta/clave", json={"token": token, "clave": "otra-buena-1"}).status_code == 404


def test_registro_no_revela_ni_pisa_una_cuenta(web, alumna, enviados):
    otro = aplicacion.app.test_client()
    nuevo = otro.post("/api/cuenta/registro", json=ALTA)
    repetido = otro.post("/api/cuenta/registro", json={**ALTA, "email": "ana@x.pe", "nombres": "Intruso"})
    assert (nuevo.status_code, nuevo.json) == (repetido.status_code, repetido.json)
    assert cdb.persona_por_id(alumna)["nombres"] == "Ana"
    assert enviados[1]["To"] == "ana@x.pe"


def test_ingreso_bloqueo_y_salida(web, alumna):
    otro = aplicacion.app.test_client()
    assert otro.post("/api/cuenta/ingresar", json={"email": "ana@x.pe", "clave": "mala"}).status_code == 401
    assert otro.post("/api/cuenta/ingresar", json={"email": "nadie@x.pe", "clave": "mala"}).status_code == 401
    cdb.actualizar_persona(alumna, {"estado": "bloqueado"}, desde_panel=True)
    assert web.get("/api/cuenta").json["persona"] is None
    assert otro.post("/api/cuenta/ingresar", json={"email": "ana@x.pe", "clave": "clave-segura-1"}).status_code == 401


def test_intentos_limitados(web):
    codigos = [web.post("/api/cuenta/ingresar", json={"email": "a@x.pe", "clave": "x"}).status_code for _ in range(10)]
    assert codigos[-1] == 429


def test_otro_sitio_no_puede_actuar(web, alumna):
    r = web.put("/api/cuenta", json={"nombres": "X"}, headers={"Origin": "https://malo.com"})
    assert r.status_code == 403


def test_perfil_guarda_solo_lo_enviado(web, alumna):
    web.put("/api/cuenta", json={"celular": "+51 999 888 777", "num_doc": "87654321", "tipo_doc": "DNI"})
    web.put("/api/cuenta", json={"ciudad": "Cusco", "notas": "no", "estado": "bloqueado", "email": "z@x.pe"})
    p = cdb.persona_por_id(alumna)
    assert (p["celular"], p["num_doc"], p["ciudad"]) == ("+51999888777", "87654321", "Cusco")
    assert (p["notas"], p["estado"], p["email"]) == (None, "activo", "ana@x.pe")
    assert web.put("/api/cuenta", json={"num_doc": "11111111"}).json["campo"] == "num_doc"


def test_cambiar_clave_cierra_las_otras_sesiones(web, alumna):
    otro = aplicacion.app.test_client()
    otro.post("/api/cuenta/ingresar", json={"email": "ana@x.pe", "clave": "clave-segura-1"})
    assert web.post("/api/cuenta/cambiar-clave", json={"actual": "no", "clave": "nueva-clave-2"}).status_code == 400
    assert web.post("/api/cuenta/cambiar-clave", json={"actual": "clave-segura-1", "clave": "nueva-clave-2"}).status_code == 200
    assert web.get("/api/cuenta").json["persona"]
    assert otro.get("/api/cuenta").json["persona"] is None


def test_compra_sin_cuenta_crea_el_perfil_e_invita_una_vez(web, enviados):
    for _ in range(2):
        assert web.post("/api/checkout", json=COMPRA).status_code == 201
    personas = sql("SELECT * FROM personas")
    assert len(personas) == 1 and personas[0]["origen"] == "compra"
    assert personas[0]["num_doc"] is None  # sin sesión no se escribe el documento
    assert {o["persona_id"] for o in sql("SELECT persona_id FROM orders")} == {personas[0]["id"]}
    assert len(enviados) == 1


def test_compra_con_sesion_usa_la_cuenta(web, alumna, enviados):
    r = web.post("/api/checkout", json={**COMPRA, "taxpayer_name": "Ana García"})
    pedido = sql("SELECT * FROM orders WHERE id=?", r.json["order_id"])[0]
    assert (pedido["persona_id"], pedido["student_email"]) == (alumna, "ana@x.pe")
    assert cdb.persona_por_id(alumna)["num_doc"] == "12345678"
    assert enviados == []


def test_factura_une_la_empresa_por_ruc(web, alumna, enviados):
    datos = {**COMPRA, "comprobante_type": "factura", "taxpayer_id": "20131312955", "taxpayer_name": "SUNAT"}
    for _ in range(2):
        assert web.post("/api/checkout", json=datos).status_code == 201
    assert len(sql("SELECT * FROM empresas")) == 1
    assert web.post("/api/checkout", json={**datos, "taxpayer_id": "20131312956"}).status_code == 400


def test_nadie_marca_un_pedido_pagado_desde_fuera(web, enviados):
    pedido = web.post("/api/checkout", json=COMPRA).json["order_id"]
    assert web.post("/api/payment/webhook", json={"order_id": pedido, "gateway_ref": "x"}).status_code == 404
    assert sql("SELECT status FROM orders")[0]["status"] == "pending"


def test_migracion_de_ordenes_anteriores():
    conn = db.get_conn()
    with conn:
        for correo_, tipo, doc, a_nombre, moodle in (
            ("Rosa@x.pe", "boleta", "11112222", "Rosa Díaz Ríos", 7), ("rosa@x.pe", "boleta", None, None, None),
            ("leo@x.pe", "factura", "20131312955", "SUNAT", 8), ("eva@x.pe", "boleta", "33334444", "Otra Persona", None),
        ):
            conn.execute(
                "INSERT INTO orders (course_id, student_name, student_email, amount, comprobante_type, taxpayer_id, taxpayer_name, "
                "moodle_user_id, created_at, updated_at) VALUES (1, 'Rosa Diaz Rios', ?, 1, ?, ?, ?, ?, '2026-10-01', 'x')",
                (correo_, tipo, doc, a_nombre, moodle),
            )
        conn.execute("DELETE FROM db_migrations WHERE name='personas_desde_ordenes_v1'")
    conn.close()
    cdb.crear_tablas()
    cdb.crear_tablas()
    personas = {p["email"]: p for p in sql("SELECT * FROM personas")}
    assert set(personas) == {"rosa@x.pe", "leo@x.pe", "eva@x.pe"}
    rosa = personas["rosa@x.pe"]
    assert (rosa["nombres"], rosa["apellidos"], rosa["num_doc"], rosa["moodle_user_id"]) == ("Rosa", "Diaz Rios", "11112222", 7)
    assert personas["eva@x.pe"]["num_doc"] is None  # la boleta iba a nombre de otra persona
    assert not sql("SELECT * FROM orders WHERE persona_id IS NULL")
    assert len(models.fetch_student_orders("ROSA@x.pe")) == 2


# ── Paso al Moodle ──

ESTADO = "abcdef0123456789abcdef"


def test_paso_al_moodle(web, alumna):
    cdb.marcar(alumna, moodle_user_id=42)
    r = web.get(f"/api/cuenta/moodle?state={ESTADO}&destino=/course/view.php?id=5")
    codigo = re.search(r"code=([^&]+)", r.location).group(1)
    assert r.location.startswith("https://cursos.katarzyna.pe/auth/akatdemy/entrar.php?")
    ajeno = aplicacion.app.test_client()
    assert ajeno.post("/api/moodle/canje", json={"code": codigo}).status_code == 401
    cabecera = {"X-Akatdemy-Secret": "s" * 40}
    assert ajeno.post("/api/moodle/canje", json={"code": codigo}, headers=cabecera).json == {"moodle_user_id": 42}
    assert ajeno.post("/api/moodle/canje", json={"code": codigo}, headers=cabecera).status_code == 404


def test_paso_al_moodle_sin_sesion_y_destinos(web):
    r = web.get(f"/api/cuenta/moodle?state={ESTADO}&destino=/course/view.php?id=5")
    assert r.location.startswith("/ingresar.html?volver=%2Fapi%2Fcuenta%2Fmoodle")
    for malo in ("https://malo.com", "//malo.com", "/\\malo.com", "javascript:x", ""):
        r = web.get("/api/cuenta/moodle", query_string={"destino": malo})
        assert r.location.endswith("destino=%2Fmy%2Fcourses.php")


def test_moodle_solo_acepta_el_correo_identico(monkeypatch):
    llamadas = []

    def falso(funcion, **datos):
        llamadas.append(funcion)
        return {"users": [{"id": 1, "username": "x", "email": "anaXb@x.pe"}]} if funcion == "core_user_get_users" else [{"id": 9}]

    monkeypatch.setattr(moodle_service, "_call", falso)
    assert moodle_service.get_or_create_moodle_user("ana_b@x.pe", "Ana", "B")[0] == 9


# ── Panel ──

def test_panel_crea_invita_y_edita(panel, enviados, monkeypatch):
    r = panel.post("/api/admin/personas", json={"email": "leo@x.pe", "nombres": "Leo", "apellidos": "Ruiz", "invitar": True})
    assert r.json["invitacion"] is True and len(enviados) == 1
    persona = r.json["id"]
    assert panel.post("/api/admin/personas", json={"email": "LEO@x.pe", "nombres": "L", "apellidos": "R"}).json["campo"] == "email"
    ficha = panel.get(f"/api/admin/personas/{persona}").json["persona"]
    assert "password_hash" not in ficha and ficha["tiene_clave"] is False
    cambios = []
    monkeypatch.setattr(moodle_service, "update_moodle_user", lambda *a: cambios.append(a))
    cdb.marcar(persona, moodle_user_id=3)
    panel.put(f"/api/admin/personas/{persona}", json={"email": "leo2@x.pe"})
    assert cambios == [(3, "leo2@x.pe", "Leo", "Ruiz", False, None)]


def test_panel_no_elimina_a_quien_compro(panel, web, enviados):
    web.post("/api/checkout", json=COMPRA)
    persona = panel.get("/api/admin/personas").json[0]
    assert persona["pedidos"] == 1
    assert panel.delete(f"/api/admin/personas/{persona['id']}").status_code == 409


def test_panel_cerrado_sin_admin(web, alumna):
    assert web.get("/api/admin/personas").status_code == 401
    assert web.post("/api/admin/personas", json={}).status_code == 401


def test_matricula_avisa_con_enlace_a_la_cuenta(web, enviados, monkeypatch):
    pedido = web.post("/api/checkout", json=COMPRA).json["order_id"]
    enviados.clear()
    monkeypatch.setattr(moodle_service, "provision_student", lambda *a: {"moodle_user_id": 77, "username": "u", "password": "p", "was_created": True})
    sql("UPDATE orders SET status='paid' WHERE id=?", pedido)
    aplicacion._provision_moodle_and_notify(pedido)
    persona = sql("SELECT * FROM personas")[0]
    assert persona["moodle_user_id"] == 77
    assert sql("SELECT moodle_enrolled FROM orders")[0]["moodle_enrolled"] == 1
    assert enlace(enviados[0]) and "Contraseña: " not in enviados[0].as_string()


def test_cuenta_sin_compras(web, enviados):
    assert web.post("/api/cuenta/registro", json=ALTA).status_code == 202
    assert web.post("/api/cuenta/clave", json={"token": enlace(enviados[0]), "clave": "una-buena-1"}).status_code == 200
    r = web.put("/api/cuenta", json={"profesion": "Contadora", "ciudad": "Lima"})
    assert r.status_code == 200 and r.json["persona"]["profesion"] == "Contadora"
    r = web.get("/api/cuenta/resumen").json
    assert (r["cursos"], r["pedidos"], r["comprobantes"]) == ([], [], [])
    assert [s["id"] for s in r["secciones"]] == ["cursos", "datos", "pagos", "comprobantes"]
