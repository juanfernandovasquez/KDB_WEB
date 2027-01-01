import io
import time

import pytest
from PIL import Image

import app as aplicacion
import cobranza_db as cob
import cuentas
import cuentas_db as cdb
import ecosistema
import models
import moodle_service
from test_cobranza import pedido
from test_cuentas import sql

leer_real, plugin_real, admin_real = ecosistema.leer, ecosistema._plugin, ecosistema.es_admin
DIA = 86400


@pytest.fixture
def moodle(monkeypatch, enviados):
    """Moodle simulado: usuarios y matrículas en memoria, y tareas al momento."""
    class Falso:
        llamadas, cursos, usuarios, claves, caido = [], {}, [], 0, False

    falso = Falso()
    falso.llamadas, falso.cursos, falso.admins = [], {}, []

    def llamar(funcion, **p):
        falso.llamadas.append((funcion, p))
        if falso.caido:
            raise RuntimeError("caído")
        if funcion == "core_user_get_users":
            if p["criteria[0][value]"] == "%":
                return {"users": falso.usuarios}
            return {"users": [{"id": 90, "email": "anaXx.pe", "username": "otra"}]}
        if funcion == "core_user_create_users":
            return [{"id": 77}]
        if funcion == "enrol_manual_enrol_users":
            falso.cursos[p["enrolments[0][userid]"]] = [matricula(p["enrolments[0][courseid]"], p["enrolments[0][timestart]"], p["enrolments[0][timeend]"])]
        if funcion == "enrol_manual_unenrol_users":
            falso.cursos.pop(p["enrolments[0][userid]"], None)
        return None

    class Respuesta:
        status_code = 200

        def __init__(self, ids):
            self.ids = ids

        def json(self):
            return {"usuarios": [{"id": i, "admin": i in falso.admins, "cursos": falso.cursos.get(i, [])} for i in self.ids]}

    def post(url, json, headers, **k):
        assert url.startswith("https://") and "/auth/akatdemy/" in url and headers["X-Akatdemy-Secret"] == "s" * 40
        if falso.caido:
            raise ecosistema.requests.ConnectionError()
        if url.endswith("clave.php"):
            falso.claves += 1
            u = {"id": 77, "nombres": "Ana", "apellidos": "."} if json == {"email": "vieja@x.pe", "clave": "DeSiempre1!"} else None
            r = Respuesta([])
            r.json = lambda: {"usuario": u}
            return r
        return Respuesta(json["usuarios"])

    monkeypatch.setattr(moodle_service, "_call", llamar)
    monkeypatch.setattr(ecosistema.requests, "post", post)
    monkeypatch.setattr(ecosistema, "leer", leer_real)
    monkeypatch.setattr(ecosistema, "_plugin", plugin_real)
    monkeypatch.setattr(ecosistema, "es_admin", admin_real)
    monkeypatch.setattr(ecosistema, "en_segundo_plano", lambda f, *a: f(*a))
    return falso


def matricula(curso=5, inicio=None, fin=None, **extra):
    ahora = int(time.time())
    return {"curso": curso, "titulo": "NIIF", "inicio": inicio or ahora - 10 * DIA, "fin": ahora + 30 * DIA if fin is None else fin,
            "activa": True, "ultimo_acceso": None, "avance": None, **extra}


def pagar(panel, oid, monto=290):
    return panel.post(f"/api/admin/cobranzas/{oid}/pagos", json={"monto": monto, "fecha": cob.hoy(), "medio": "yape"})


def test_pagar_da_acceso_una_sola_vez(panel, web, alumna, moodle, enviados):
    oid = pedido("ana@x.pe")
    pagar(panel, oid, 100)
    assert not moodle.llamadas  # incompleto: todavía no
    pagar(panel, oid, 190)
    panel.post(f"/api/admin/orders/{oid}/provision")
    panel.put(f"/api/admin/orders/{oid}", json={"status": "paid"})
    assert [f for f, _ in moodle.llamadas].count("enrol_manual_enrol_users") == 1
    assert len(enviados) == 1
    # El correo parecido de otra persona no se confunde
    assert cdb.persona_por_id(alumna)["moodle_user_id"] == 77
    curso = web.get("/api/cuenta/resumen").json["cursos"][0]
    assert (curso["curso"], curso["vigente"], curso["ultimo_acceso"]) == (5, True, None)
    assert web.get("/api/cuenta/curso/niif").json["estado"] == "activo"


def test_si_falla_la_matricula_queda_pendiente_y_se_reintenta(panel, moodle):
    oid = pedido()
    moodle.caido = True
    pagar(panel, oid)
    inicio = panel.get("/api/admin/inicio").json
    assert inicio["listas"]["sin_matricula"][0]["order_id"] == oid and inicio["listas"]["sin_matricula"][0]["detalle"]
    moodle.caido = False
    panel.post(f"/api/admin/orders/{oid}/provision")
    listas = panel.get("/api/admin/inicio").json["listas"]
    assert listas["sin_matricula"] == [] and listas["fuera_del_moodle"] == []
    assert listas["sin_comprobante"][0]["order_id"] == oid


def test_el_moodle_manda_en_fechas_y_visitas(panel, web, alumna, moodle):
    cdb.marcar(alumna, moodle_user_id=77)
    visita = int(time.time()) - 60
    moodle.cursos[77] = [matricula(fin=int(time.time()) + 3 * DIA, ultimo_acceso=visita, avance=40), matricula(9, fin=int(time.time()) - DIA)]
    cursos = {c["curso"]: c for c in web.get("/api/cuenta/resumen").json["cursos"]}
    assert (cursos[5]["avance"], cursos[5]["ultimo_acceso"], cursos[9]["vigente"]) == (40, visita, False)
    assert [x["persona_id"] for x in panel.get("/api/admin/inicio").json["listas"]["por_vencer"]] == [alumna]
    # Si se cae, vale la última copia
    moodle.caido = True
    sql("UPDATE moodle_lecturas SET leido_at=0")
    assert len(web.get("/api/cuenta/resumen").json["cursos"]) == 2
    assert panel.get("/api/admin/inicio").json["moodle"] == "sin_respuesta"


def test_perfil_y_bloqueo_llegan_al_moodle(panel, web, alumna, moodle):
    cdb.marcar(alumna, moodle_user_id=77)
    web.put("/api/cuenta", json={"ciudad": "Lima"})
    assert not moodle.llamadas
    web.put("/api/cuenta", json={"nombres": "Ana María"})
    panel.put(f"/api/admin/personas/{alumna}", json={"estado": "bloqueado"})
    nombre, bloqueo = [p for f, p in moodle.llamadas if f == "core_user_update_users"]
    assert (nombre["users[0][firstname]"], nombre["users[0][suspended]"], bloqueo["users[0][suspended]"]) == ("Ana María", 0, 1)


def test_ampliar_acceso(panel, alumna, moodle):
    cdb.marcar(alumna, moodle_user_id=77)
    moodle.cursos[77] = [matricula()]
    inicio = moodle.cursos[77][0]["inicio"]
    ruta = f"/api/admin/personas/{alumna}/cursos/5"
    assert panel.put(ruta, json={"hasta": "2020-01-01"}).status_code == 400
    assert panel.put(f"/api/admin/personas/{alumna}/cursos/8", json={"hasta": "2099-01-01"}).status_code == 400
    assert panel.put(ruta, json={"hasta": "2099-01-01"}).status_code == 200
    curso = panel.get(f"/api/admin/personas/{alumna}").json["cursos"][0]
    assert curso["inicio"] == inicio
    assert time.strftime("%Y-%m-%d %H:%M", time.gmtime(curso["fin"] - 5 * 3600)) == "2099-01-01 23:59"


def test_retirar_no_vuelve_a_matricular_ni_quita_lo_de_otro_pedido(panel, alumna, moodle):
    a, b = pedido("ana@x.pe"), pedido("ana@x.pe")
    pagar(panel, a)
    pagar(panel, b)
    sql("DELETE FROM pagos WHERE order_id=?", b)
    assert panel.delete(f"/api/admin/orders/{b}").status_code == 200
    assert moodle.cursos  # el otro pedido sigue dando acceso
    assert panel.post(f"/api/admin/orders/{a}/unenroll").status_code == 200
    assert not moodle.cursos
    assert panel.get("/api/admin/inicio").json["listas"]["sin_matricula"] == []


def test_curso_en_camino_y_sin_sesion(web, alumna):
    assert aplicacion.app.test_client().get("/api/cuenta/curso/niif").json == {"estado": None}
    assert web.get("/api/cuenta/curso/niif").json["estado"] is None
    pedido("ana@x.pe")
    assert web.get("/api/cuenta/curso/niif").json["estado"] == "en_camino"


def test_foto(web, alumna, monkeypatch):
    subidas = []
    monkeypatch.setattr(cuentas, "upload_file_object", lambda f, *a, **k: subidas.append(f.read()) or {"url": "https://s3/p.jpg"})
    original = io.BytesIO()
    exif = Image.Exif()
    exif[0x010F] = "MarcaCamara"
    Image.new("RGB", (900, 600), "navy").save(original, "JPEG", exif=exif)

    def subir(crudo, **k):
        return web.post("/api/cuenta/foto", data={"foto": (io.BytesIO(crudo), "x.jpg")}, **k)

    propio = {"headers": {"Origin": "http://localhost"}}
    assert subir(original.getvalue()).status_code == 415  # sin origen no pasa
    assert subir(original.getvalue(), headers={"Origin": "https://malo.com"}).status_code == 403
    assert subir(b"<svg onload=alert(1)>", **propio).json["campo"] == "foto"
    assert subir(original.getvalue(), **propio).status_code == 200
    assert Image.open(io.BytesIO(subidas[0])).size == (400, 400) and b"MarcaCamara" not in subidas[0]
    assert web.get("/api/cuenta").json["persona"]["foto_url"] == "https://s3/p.jpg"


def test_inicio_pide_permiso(web):
    assert web.get("/api/admin/inicio").status_code == 401
    assert web.put("/api/admin/personas/1/cursos/5", json={}).status_code == 401


def entrar(clave="DeSiempre1!", email="Vieja@x.pe"):
    return aplicacion.app.test_client().post("/api/cuenta/ingresar", json={"email": email, "clave": clave})


def test_quien_ya_era_alumno_entra_con_su_clave_de_siempre(moodle):
    pedido("vieja@x.pe")
    assert entrar("otra").status_code == 401
    assert entrar().status_code == 200
    persona = cdb.persona_por_email("vieja@x.pe")
    assert persona["moodle_user_id"] == 77 and persona["password_hash"] and "DeSiempre" not in persona["password_hash"]
    # Desde ahora la contraseña vive en la web: no se vuelve a preguntar
    antes, moodle.caido = moodle.claves, True
    assert entrar().status_code == 200 and entrar("otra").status_code == 401
    assert moodle.claves == antes


def test_alumno_del_moodle_sin_compras_en_la_web(moodle):
    assert entrar().status_code == 200
    persona = cdb.persona_por_email("vieja@x.pe")
    assert (persona["origen"], persona["nombre_por_revisar"]) == ("moodle", 1)
    assert entrar(email="nadie@x.pe").status_code == 401 and not cdb.persona_por_email("nadie@x.pe")


def test_clave_del_moodle_no_abre_lo_que_no_debe(moodle, alumna, monkeypatch):
    pedido("vieja@x.pe")
    pid = cdb.persona_por_email("vieja@x.pe")["id"]
    cdb.marcar(pid, moodle_user_id=5)  # unida a otro usuario
    assert entrar().status_code == 401
    cdb.marcar(pid, moodle_user_id=77)
    cdb.actualizar_persona(pid, {"estado": "bloqueado"}, desde_panel=True)
    assert entrar().status_code == 401
    cdb.actualizar_persona(pid, {"estado": "activo"}, desde_panel=True)
    moodle.caido = True
    assert entrar().status_code == 503


def test_traer_alumnos_del_moodle(panel, moodle, alumna, enviados):
    moodle.usuarios = [{"id": i, "email": e, "username": e, "firstname": "N", "lastname": "A"} for i, e in ((77, "ana@x.pe"), (78, "nueva@x.pe"), (79, "sincurso@x.pe"))]
    moodle.cursos = {77: [matricula()], 78: [matricula()]}
    assert panel.post("/api/admin/personas/importar").json == {"nuevos": 1, "unidos": 1, "omitidos": 0}
    assert panel.post("/api/admin/personas/importar").json == {"nuevos": 0, "unidos": 0, "omitidos": 0}
    assert cdb.persona_por_id(alumna)["moodle_user_id"] == 77 and cdb.persona_por_id(alumna)["nombres"] == "Ana"
    assert not cdb.persona_por_email("sincurso@x.pe") and not enviados


def test_registro_crea_el_mismo_usuario_en_el_moodle(web, moodle, enviados):
    web.post("/api/cuenta/registro", json={"email": "eva@x.pe", "nombres": "Eva", "apellidos": "Ríos", "acepta_terminos": True})
    assert not moodle.llamadas  # nada hasta confirmar el correo
    persona = cdb.persona_por_email("eva@x.pe")
    assert web.post("/api/cuenta/clave", json={"token": cdb.crear_token(persona["id"], "registro"), "clave": "una-buena-1"}).status_code == 200
    alta = next(p for f, p in moodle.llamadas if f == "core_user_create_users")
    assert alta["users[0][auth]"] == "akatdemy"
    assert cdb.persona_por_email("eva@x.pe")["moodle_user_id"] == 77 and not cdb.persona_por_email("eva@x.pe")["moodle_pendiente"]
    # Su contraseña sirve en el formulario del Moodle, que la pregunta aquí
    def clave(c, secreto="s" * 40):
        return aplicacion.app.test_client().post("/api/moodle/clave", json={"moodle_user_id": 77, "clave": c}, headers={"X-Akatdemy-Secret": secreto})
    assert clave("una-buena-1").json == {"valida": True} and clave("otra").json == {"valida": False}
    assert clave("una-buena-1", "x").status_code == 401


def test_si_el_moodle_falla_se_reintenta(moodle, alumna):
    moodle.caido = True
    with pytest.raises(Exception):
        ecosistema.llevar_persona(alumna)
    assert cdb.persona_por_id(alumna)["moodle_pendiente"] == 1
    moodle.caido = False
    ecosistema.reintentar()
    assert cdb.persona_por_id(alumna)["moodle_pendiente"] == 0 and cdb.persona_por_id(alumna)["moodle_user_id"] == 77


def test_no_toca_al_administrador_del_moodle(moodle, alumna):
    moodle.admins = [9]
    cdb.marcar(alumna, moodle_user_id=9)
    ecosistema.llevar_persona(alumna)
    assert not [f for f, _ in moodle.llamadas if f == "core_user_update_users"]


def test_secciones_del_perfil(panel, web, moodle, alumna):
    cdb.marcar(alumna, moodle_user_id=77)
    lista = panel.get("/api/admin/perfil").json["secciones"]
    lista[0]["titulo"], lista[2]["visible"] = "Aula", False
    lista.insert(0, {"titulo": "Avisos", "visible": True, "html": '<p>Hola</p><script>x()</script><a href="javascript:x()">y</a>'})
    lista.append({"titulo": "Material", "visible": True, "html": "<p>m</p>", "moodle_course_id": 5})
    assert panel.put("/api/admin/perfil", json={"secciones": lista}).status_code == 200
    ve = web.get("/api/cuenta/resumen").json["secciones"]
    assert [s["titulo"] for s in ve] == ["Avisos", "Aula", "Mis datos", "Mis facturas"]
    assert "<script" not in ve[0]["html"] and "javascript:" not in ve[0]["html"]
    moodle.cursos = {77: [matricula()]}
    ecosistema.leer([77])
    assert web.get("/api/cuenta/resumen").json["secciones"][-1]["titulo"] == "Material"
    sin_propias = [s for s in panel.get("/api/admin/perfil").json["secciones"] if s["clave"]]
    panel.put("/api/admin/perfil", json={"secciones": sin_propias})
    assert len(panel.get("/api/admin/perfil").json["secciones"]) == 5
    assert web.put("/api/admin/perfil", json={"secciones": []}).status_code == 401


def test_documentos_privados(panel, web, alumna):
    ruta = f"/api/admin/personas/{alumna}/documentos"
    def subir(crudo):
        return panel.post(ruta, data={"titulo": "Certificado NIIF", "archivo": (io.BytesIO(crudo), "x.pdf")})
    assert subir(b"<html>").status_code == 400
    d = subir(b"%PDF-1.4 hola").json["id"]
    r = web.get("/api/cuenta/resumen").json
    assert r["documentos"][0]["titulo"] == "Certificado NIIF" and r["secciones"][-1]["id"] == "documentos"
    assert web.get(f"/api/cuenta/documentos/{d}").data == b"%PDF-1.4 hola"
    assert aplicacion.app.test_client().get(f"/api/cuenta/documentos/{d}").status_code == 404
    otra = cdb.crear_persona({"email": "otra@x.pe", "nombres": "O", "apellidos": "P"}, "panel")
    assert panel.get(f"/api/admin/personas/{otra}/documentos/{d}").status_code == 404
    assert panel.delete(f"{ruta}/{d}").status_code == 200 and web.get(f"/api/cuenta/documentos/{d}").status_code == 404
