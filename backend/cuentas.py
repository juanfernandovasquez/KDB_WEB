"""Rutas de la cuenta del alumno, del panel de alumnos y del paso al Moodle."""
import hmac
import io
import logging
import os
import re
import threading
import time
import warnings
from urllib.parse import quote, urlencode, urlsplit

from flask import Blueprint, current_app, g, jsonify, redirect, request
from PIL import Image, ImageOps

import cobranza_rutas
import comprobantes
import consulta_documento
import correo
import cuentas_db as cdb
import ecosistema
import equipo
import moodle_service
import perfil
from cobranza_db import cobranzas
from cobranza_db import consultar
from ecosistema import ingreso_unico
from models import revoke_admin_session
from s3_service import upload_file_object

COOKIE = "ak_sesion"
log = logging.getLogger(__name__)
MAX_FOTO = 8 * 1024 * 1024
_intentos = {}
_candado = threading.Lock()


def _ip():
    # El último valor lo pone Nginx; los anteriores los puede escribir quien llama
    return (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[-1].strip()


def _excede(clave, limite, segundos):
    momento = time.monotonic()
    with _candado:
        if len(_intentos) > 5000:
            _intentos.clear()
        previos = [t for t in _intentos.get(clave, []) if t > momento - segundos]
        if len(previos) >= limite:
            _intentos[clave] = previos
            return True
        _intentos[clave] = previos + [momento]
    return False


def persona_actual():
    return cdb.persona_de_sesion(request.cookies.get(COOKIE))


def _datos():
    datos = request.get_json(silent=True)
    return datos if isinstance(datos, dict) else {}


def _error(exc):
    return jsonify(error=str(exc), campo=exc.campo), 400


def _con_sesion(respuesta, persona_id):
    respuesta.set_cookie(
        COOKIE, cdb.crear_sesion(persona_id), max_age=cdb.SESION_DIAS * 86400, httponly=True, samesite="Lax",
        secure=current_app.config["SESSION_COOKIE_SECURE"], path="/",
    )
    return respuesta


def _enviar_luego(msg):
    app = current_app._get_current_object()

    def tarea():
        try:
            if not correo.enviar(msg):
                app.logger.warning("Correo de cuenta no enviado: MAIL_ENABLED está apagado")
        except Exception as exc:  # pylint: disable=broad-except
            app.logger.error("Correo de cuenta no enviado: %s", exc)

    threading.Thread(target=tarea, daemon=True).start()


def invitar_si_falta(persona_id):
    """Tras una compra: quien aún no tiene contraseña recibe el enlace para crearla (una vez)."""
    persona = cdb.persona_por_id(persona_id)
    if persona and ingreso_unico() and cdb.clave_en_el_moodle(persona):
        return  # ya era alumno: entra con su contraseña de siempre
    if persona and not persona["password_hash"] and not persona["invitado_at"] and persona["estado"] == "activo":
        cdb.marcar(persona_id, invitado_at=cdb.ahora())
        _enviar_luego(correo.correo_invitacion(persona, cdb.crear_token(persona_id, "invitacion")))


def _perfil(p):
    campos = ("email", "nombres", "apellidos", "tipo_doc", "num_doc", "celular", "profesion", "ciudad", "foto_url", "moodle_user_id")
    es_equipo = bool(equipo.de_persona(p["id"]))
    return {**{c: p[c] for c in campos}, "acepta_comunicaciones": bool(p["acepta_comunicaciones"]), "nombre_por_revisar": bool(p["nombre_por_revisar"]),
            "equipo": es_equipo, **({"aula": aula()} if es_equipo else {})}


def aula():
    """Por dónde el equipo entra al Moodle sin otra contraseña."""
    return f"{moodle_service.MOODLE_BASE_URL}/auth/akatdemy/entrar.php" if ingreso_unico() else moodle_service.MOODLE_BASE_URL


# ── Cuenta del alumno ────────────────────────────────────────────────────────

bp = Blueprint("cuentas", __name__)


@bp.before_request
def solo_mismo_origen():
    """Las acciones con cookie solo valen desde nuestras páginas."""
    if request.method in ("GET", "HEAD", "OPTIONS") or not request.path.startswith("/api/cuenta"):
        return None
    origen = request.headers.get("Origin")
    if origen and urlsplit(origen).netloc != request.host:
        return jsonify(error="Origen no permitido"), 403
    if request.path == "/api/cuenta/foto" and origen:
        return None  # una imagen no viaja como JSON; aquí el origen es obligatorio
    if not request.is_json:
        return jsonify(error="Se esperaba JSON"), 415
    return None


@bp.after_request
def sin_cache(respuesta):
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@bp.get("/api/cuenta")
def ver_cuenta():
    persona = persona_actual()
    return jsonify(persona={**_perfil(persona), "facturacion": consulta_documento.ultima_factura(persona["id"])} if persona else None)


@bp.post("/api/cuenta/ruc")
def ver_ruc():
    """La razón social de un RUC, para no escribirla. Con sesión y con tope: el plan de consultas es limitado."""
    persona = persona_actual()
    if not persona:
        return jsonify(error="Ingresa a tu cuenta."), 401
    if _excede(f"ruc:{persona['id']}", 10, 3600) or _excede("ruc:todos", 100, 86400):
        return jsonify({})
    return jsonify(consulta_documento.ruc_para_la_web(str(_datos().get("ruc") or "")))


@bp.post("/api/cuenta/registro")
def registro():
    datos = _datos()
    if _excede(f"registro:{_ip()}", 10, 3600):
        return jsonify(error="Demasiados intentos. Prueba en una hora."), 429
    try:
        email = cdb.validar_email(datos.get("email"))
        if not datos.get("acepta_terminos"):
            raise cdb.DatoInvalido("acepta_terminos", "Acepta los términos para continuar.")
        persona = cdb.persona_por_email(email)
        if not persona:
            # El documento se pide al comprar o en el perfil; aquí no, porque diría si ya existe
            alta = {c: datos.get(c) for c in ("nombres", "apellidos", "celular", "acepta_terminos", "acepta_comunicaciones")}
            persona = cdb.persona_por_id(cdb.crear_persona({**alta, "email": email}, "web"))
    except cdb.DatoInvalido as exc:
        return _error(exc)
    # La respuesta es la misma exista o no la cuenta: no revela quién está registrado
    if persona["estado"] == "activo" and not _excede(f"correo:{email}", 4, 3600):
        if persona["password_hash"]:
            _enviar_luego(correo.correo_clave(persona, cdb.crear_token(persona["id"], "clave")))
        else:
            _enviar_luego(correo.correo_registro(persona, cdb.crear_token(persona["id"], "registro")))
    return jsonify(ok=True), 202


@bp.post("/api/cuenta/clave/solicitar")
def solicitar_clave():
    if _excede(f"clave:{_ip()}", 10, 3600):
        return jsonify(error="Demasiados intentos. Prueba en una hora."), 429
    try:
        email = cdb.validar_email(_datos().get("email"))
    except cdb.DatoInvalido as exc:
        return _error(exc)
    persona = equipo.reconocer(email)
    if persona and persona["estado"] == "activo" and not _excede(f"correo:{email}", 4, 3600):
        _enviar_luego(correo.correo_clave(persona, cdb.crear_token(persona["id"], "clave")))
    elif not persona and not _excede(f"sin-cuenta:{email}", 1, 86400) and not _excede("sin-cuenta", 20, 3600):
        # Con tope: el correo lo escribe cualquiera
        ecosistema.en_segundo_plano(_clave_de_otro_sitio, email)
    return jsonify(ok=True), 202


def _clave_de_otro_sitio(email):
    """Sin perfil en la web: si está en el Moodle se le crea y recibe su enlace; si no, se le dice que no tiene cuenta."""
    persona = None
    try:
        persona = equipo.reconocer(email, en_moodle=True)
    except Exception as exc:  # pylint: disable=broad-except
        log.error("No se pudo buscar en el Moodle a quien pidió su contraseña: %s", exc)
    correo.enviar(correo.correo_clave(persona, cdb.crear_token(persona["id"], "clave")) if persona else correo.correo_sin_cuenta(email))


@bp.post("/api/cuenta/clave/datos")
def datos_de_enlace():
    persona = cdb.persona_de_token(_datos().get("token"))
    if not persona:
        return jsonify(error="El enlace venció o ya se usó."), 404
    return jsonify(nombres=persona["nombres"], email=persona["email"], nueva=not persona["password_hash"])


@bp.post("/api/cuenta/clave")
def guardar_clave():
    if _excede(f"guardar-clave:{_ip()}", 20, 3600):
        return jsonify(error="Demasiados intentos. Prueba en una hora."), 429
    datos = _datos()
    try:
        persona = cdb.usar_token(datos.get("token"), datos.get("clave"))
    except cdb.DatoInvalido as exc:
        return _error(exc)
    if not persona:
        return jsonify(error="El enlace venció o ya se usó."), 404
    equipo.retirar_clave_antigua(persona["id"], cerrar=True)
    if ingreso_unico():
        # Confirmó su correo: desde ahora es el mismo usuario en los dos sitios
        ecosistema.en_segundo_plano(ecosistema.llevar_persona, persona["id"])
    return _con_sesion(jsonify(ok=True), persona["id"])


@bp.post("/api/cuenta/ingresar")
def ingresar():
    datos = _datos()
    email = str(datos.get("email") or "").strip().lower()
    if _excede(f"ingreso:{_ip()}", 20, 600) or _excede(f"ingreso:{email}", 8, 600):
        return jsonify(error="Demasiados intentos. Espera unos minutos."), 429
    try:
        persona = equipo.ingresar(email, datos.get("clave"))
    except Exception as exc:  # pylint: disable=broad-except
        current_app.logger.error("Ingreso sin comprobar: %s", exc)
        return jsonify(error="No pudimos comprobar tu contraseña. Inténtalo en unos minutos."), 503
    if not persona:
        return jsonify(error="El correo o la contraseña no coinciden."), 401
    return _con_sesion(jsonify(ok=True), persona["id"])


@bp.post("/api/cuenta/salir")
def salir():
    return cerrar_todo(jsonify(destino=salida_del_moodle() or "/index.html"))


def salida_del_moodle():
    """La web y el panel terminan aquí su salida: cierra la sesión del Moodle y vuelve."""
    return f"{moodle_service.MOODLE_BASE_URL}/auth/akatdemy/salir.php" if ingreso_unico() else None


def cerrar_todo(respuesta):
    """Es una sola cuenta: salir de un lado cierra la web y el panel en este navegador."""
    cdb.cerrar_sesion(request.cookies.get(COOKIE))
    revoke_admin_session(request.cookies.get("admin_token") or "")
    respuesta.delete_cookie(COOKIE, path="/")
    respuesta.delete_cookie("admin_token", path="/")
    return respuesta


@bp.get("/api/moodle/salida")
def salida_desde_el_moodle():
    """Quien sale del Moodle pasa por aquí. La firma evita que otra página cierre sesiones ajenas con un enlace."""
    momento, firma = request.args.get("t", ""), request.args.get("f", "")
    secreto = (os.environ.get("MOODLE_SSO_SECRET") or "").strip()
    esperada = hmac.new(secreto.encode(), f"salida:{momento}".encode(), "sha256").hexdigest()
    vigente = re.fullmatch(r"[0-9]{10}", momento) and abs(time.time() - int(momento)) <= 300
    if not ingreso_unico() or not vigente or not hmac.compare_digest(esperada.encode(), firma.encode()):
        return redirect("/cuenta.html")
    return cerrar_todo(redirect("/index.html"))


@bp.put("/api/cuenta")
def guardar_perfil():
    persona = persona_actual()
    if not persona:
        return jsonify(error="Ingresa a tu cuenta."), 401
    try:
        cdb.actualizar_persona(persona["id"], _datos())
    except cdb.DatoInvalido as exc:
        return _error(exc)
    nueva = cdb.persona_por_id(persona["id"])
    if (ingreso_unico() or persona["moodle_user_id"]) and any(nueva[c] != persona[c] for c in ("nombres", "apellidos")):
        ecosistema.en_segundo_plano(ecosistema.llevar_persona, persona["id"])
    return jsonify(persona=_perfil(nueva))


@bp.post("/api/cuenta/foto")
def guardar_foto():
    persona = persona_actual()
    if not persona:
        return jsonify(error="Ingresa a tu cuenta."), 401
    if _excede(f"foto:{persona['id']}", 10, 3600):
        return jsonify(error="Demasiados intentos. Prueba en una hora."), 429
    archivo = request.files.get("foto")
    try:
        imagen = _retrato(archivo.read(MAX_FOTO + 1) if archivo else b"")
        url = upload_file_object(imagen, "perfil.jpg", content_type="image/jpeg", prefix_override="publicaciones/perfiles/")["url"]
    except cdb.DatoInvalido as exc:
        return _error(exc)
    except (RuntimeError, ValueError) as exc:
        current_app.logger.error("Foto de la persona %s: %s", persona["id"], exc)
        return jsonify(error="No pudimos guardar la foto. Inténtalo más tarde."), 502
    cdb.marcar(persona["id"], foto_url=url)
    return jsonify(foto_url=url)


def _retrato(crudo):
    """Cuadrada, liviana y sin los datos ocultos de la cámara (como la ubicación)."""
    if not crudo or len(crudo) > MAX_FOTO:
        raise cdb.DatoInvalido("foto", "Elige una foto de hasta 8 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            imagen = Image.open(io.BytesIO(crudo), formats=("JPEG", "PNG", "WEBP"))
            if imagen.width * imagen.height > 40_000_000:
                raise ValueError
            imagen.draft("RGB", (800, 800))  # el servidor tiene poca memoria
            imagen = ImageOps.fit(ImageOps.exif_transpose(imagen).convert("RGB"), (400, 400))
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise cdb.DatoInvalido("foto", "No pudimos leer esa imagen. Usa JPG, PNG o WebP.") from exc
    salida = io.BytesIO()
    imagen.save(salida, "JPEG", quality=86)
    salida.seek(0)
    return salida


@bp.post("/api/cuenta/cambiar-clave")
def cambiar_clave():
    persona = persona_actual()
    if not persona:
        return jsonify(error="Ingresa a tu cuenta."), 401
    if _excede(f"cambiar:{persona['id']}", 8, 600):
        return jsonify(error="Demasiados intentos. Espera unos minutos."), 429
    datos = _datos()
    try:
        cdb.cambiar_clave(persona, datos.get("actual"), datos.get("clave"))
    except cdb.DatoInvalido as exc:
        return _error(exc)
    equipo.retirar_clave_antigua(persona["id"], cerrar=True)
    return _con_sesion(jsonify(ok=True), persona["id"])


@bp.get("/api/cuenta/resumen")
def resumen():
    persona = persona_actual()
    if not persona:
        return jsonify(error="Ingresa a tu cuenta."), 401
    emitidos, titulos = [], {o["id"]: o["titulo"] for o in cdb.pedidos_de(persona["id"])}
    nombres = {"factura": "Factura", "boleta": "Boleta", "nota_credito": "Nota de crédito"}
    for c in comprobantes.de_persona(persona["id"]):
        ruta = f"/api/cuenta/comprobantes/{c['id']}"
        emitidos.append({"titulo": titulos.get(c["order_id"], ""), "nombre": f"{nombres[c['tipo']]} {c['numero']}", "pdf": f"{ruta}.pdf", "xml": f"{ruta}.xml"})
    return jsonify(perfil.completo(persona, emitidos))


@bp.get("/api/cuenta/documentos/<int:documento_id>")
def mi_documento(documento_id):
    persona = persona_actual()
    documento = persona and perfil.leer_documento(documento_id, persona["id"])
    return cobranza_rutas._descarga(*documento) if documento else (jsonify(error="No existe ese documento"), 404)


@bp.get("/api/cuenta/curso/<slug>")
def mi_curso(slug):
    """Para la página del curso y la de pago: ¿ya lo tiene?"""
    persona = persona_actual()
    return jsonify(ecosistema.curso_para(persona, slug) if persona else {"estado": None})


@bp.get("/api/cuenta/comprobantes/<int:cid>.<any(pdf, xml):formato>")
def mi_comprobante(cid, formato):
    persona = persona_actual()
    if not persona or cid not in {c["id"] for c in comprobantes.de_persona(persona["id"])}:
        return jsonify(error="No existe ese comprobante"), 404
    return cobranza_rutas.archivo_comprobante(comprobantes.ver(cid), formato)


# ── Paso al Moodle ───────────────────────────────────────────────────────────

def destino_moodle(valor):
    """Solo rutas internas del Moodle."""
    valor = str(valor or "")
    return valor if re.fullmatch(r"/(?![/\\])[\w\-./?=&%]*", valor) else "/my/courses.php"


@bp.get("/api/cuenta/moodle")
def ir_a_moodle():
    """El Moodle manda aquí a quien no ingresó, con un «state» suyo; vuelve con un código de un solo uso."""
    estado, destino = request.args.get("state", ""), destino_moodle(request.args.get("destino"))
    entrada = f"{moodle_service.MOODLE_BASE_URL}/auth/akatdemy/entrar.php"
    if not re.fullmatch(r"[A-Za-z0-9]{16,64}", estado):
        return redirect(f"{entrada}?{urlencode({'destino': destino})}")
    persona = persona_actual()
    if not persona:
        volver = f"/api/cuenta/moodle?{urlencode({'state': estado, 'destino': destino})}"
        return redirect(f"/ingresar.html?volver={quote(volver, safe='')}")
    if not persona["moodle_user_id"]:
        try:
            ecosistema.llevar_persona(persona["id"])
        except Exception as exc:  # pylint: disable=broad-except
            current_app.logger.error("Paso al Moodle, persona %s: %s", persona["id"], exc)
            return redirect("/cuenta.html?aviso=moodle")
    como_admin = False
    try:
        como_admin = ecosistema.es_admin(persona["moodle_user_id"])
    except Exception as exc:  # pylint: disable=broad-except
        current_app.logger.warning("No se pudo saber si administra el Moodle: %s", exc)
    if como_admin:
        # Administrar el Moodle pide ser súper del panel y haber escrito la contraseña hace poco
        permiso = equipo.de_persona(persona["id"])
        if not permiso or permiso["role"] != "super":
            return redirect("/cuenta.html?aviso=admin")
        if not equipo.sesion_reciente(persona, current_app.config["ADMIN_SESSION_HOURS"]):
            volver = f"/api/cuenta/moodle?{urlencode({'state': estado, 'destino': destino})}"
            return redirect(f"/ingresar.html?confirmar=1&volver={quote(volver, safe='')}")
    codigo = cdb.crear_codigo_moodle(persona["id"], como_admin)
    return redirect(f"{entrada}?{urlencode({'code': codigo, 'state': estado, 'destino': destino})}")


@bp.post("/api/moodle/canje")
def canje_moodle():
    """De servidor a servidor: el Moodle cambia el código por el usuario que ingresa."""
    if not _es_el_moodle():
        return jsonify(error="No autorizado"), 401
    persona = cdb.canjear_codigo_moodle(_datos().get("code"))
    if not persona or not persona["moodle_user_id"]:
        return jsonify(error="Código vencido"), 404
    return jsonify(moodle_user_id=persona["moodle_user_id"], admin=persona["como_admin"], equipo=bool(equipo.de_persona(persona["id"])))


def _es_el_moodle():
    secreto = (os.environ.get("MOODLE_SSO_SECRET") or "").strip()
    return ingreso_unico() and hmac.compare_digest(secreto.encode(), request.headers.get("X-Akatdemy-Secret", "").encode())


@bp.post("/api/moodle/clave")
def clave_para_el_moodle():
    """El Moodle (o su aplicación móvil) pregunta si la contraseña es correcta: solo existe aquí."""
    if not _es_el_moodle():
        return jsonify(error="No autorizado"), 401
    datos = _datos()
    persona = cdb.persona_por_moodle(datos.get("moodle_user_id"))
    if not persona or _excede(f"clave-moodle:{persona['id']}", 8, 600):
        return jsonify(valida=False)
    return jsonify(valida=bool(cdb.autenticar(persona["email"], datos.get("clave"))))


# ── Panel ────────────────────────────────────────────────────────────────────

def registrar(app, require_admin):
    @bp.get("/api/admin/personas")
    @require_admin()
    def admin_personas():
        return jsonify(cdb.listar_personas())

    @bp.post("/api/admin/personas")
    @require_admin()
    def admin_crear_persona():
        datos = _datos()
        try:
            persona_id = cdb.crear_persona(datos, "panel")
        except cdb.DatoInvalido as exc:
            return _error(exc)
        enviado = _invitar(persona_id) if datos.get("invitar") else None
        if ingreso_unico():
            ecosistema.en_segundo_plano(ecosistema.llevar_persona, persona_id)
        return jsonify(id=persona_id, invitacion=enviado), 201

    @bp.get("/api/admin/personas/<int:persona_id>")
    @require_admin()
    def admin_ver_persona(persona_id):
        persona = cdb.persona_por_id(persona_id)
        if not persona:
            return jsonify(error="No existe esa cuenta"), 404
        persona["tiene_clave"] = bool(persona.pop("password_hash"))
        return jsonify(persona=persona, cursos=ecosistema.cursos_de(persona, 60), pedidos=[o for o in cobranzas() if o["persona_id"] == persona_id],
                       documentos=perfil.documentos_de(persona_id), moodle=ingreso_unico(),
                       correos=consultar("SELECT asunto, enviado, created_at FROM correos WHERE persona_id=? ORDER BY id DESC LIMIT 40", (persona_id,)))

    @bp.post("/api/admin/personas/<int:persona_id>/documentos")
    @require_admin()
    def admin_subir_documento(persona_id):
        if not cdb.persona_por_id(persona_id):
            return jsonify(error="No existe esa cuenta"), 404
        archivo = request.files.get("archivo")
        try:
            nuevo = perfil.agregar_documento(persona_id, request.form.get("titulo"), archivo.read(perfil.MAX_DOCUMENTO + 1) if archivo else b"", g.admin["username"])
        except cdb.DatoInvalido as exc:
            return _error(exc)
        return jsonify(id=nuevo), 201

    @bp.get("/api/admin/personas/<int:persona_id>/documentos/<int:documento_id>")
    @require_admin()
    def admin_ver_documento(persona_id, documento_id):
        documento = perfil.leer_documento(documento_id, persona_id)
        return cobranza_rutas._descarga(*documento) if documento else (jsonify(error="No existe ese documento"), 404)

    @bp.delete("/api/admin/personas/<int:persona_id>/documentos/<int:documento_id>")
    @require_admin()
    def admin_quitar_documento(persona_id, documento_id):
        return jsonify(ok=True) if perfil.quitar_documentos(persona_id, documento_id) else (jsonify(error="No existe ese documento"), 404)

    @bp.get("/api/admin/perfil")
    @require_admin()
    def admin_perfil():
        return jsonify(secciones=perfil.secciones(), cursos=cdb.cursos_con_moodle())

    @bp.put("/api/admin/perfil")
    @require_admin()
    def admin_guardar_perfil():
        try:
            perfil.guardar_secciones(_datos().get("secciones"))
        except cdb.DatoInvalido as exc:
            return _error(exc)
        return jsonify(ok=True)

    @bp.put("/api/admin/personas/<int:persona_id>/cursos/<int:curso>")
    @require_admin()
    def admin_ampliar(persona_id, curso):
        persona = cdb.persona_por_id(persona_id)
        if not persona:
            return jsonify(error="No existe esa cuenta"), 404
        try:
            ecosistema.ampliar(persona, curso, _datos().get("hasta"))
        except cdb.DatoInvalido as exc:
            return _error(exc)
        except Exception as exc:  # pylint: disable=broad-except
            current_app.logger.error("Ampliar acceso, persona %s: %s", persona_id, exc)
            return jsonify(error="El Moodle no aceptó el cambio. Inténtalo más tarde."), 502
        return jsonify(ok=True)

    @bp.post("/api/admin/personas/importar")
    @require_admin()
    def admin_importar():
        if not ingreso_unico():
            return jsonify(error="El Moodle todavía no está conectado."), 409
        try:
            return jsonify(ecosistema.importar_alumnos())
        except Exception as exc:  # pylint: disable=broad-except
            current_app.logger.error("Importar alumnos del Moodle: %s", exc)
            return jsonify(error="El Moodle no respondió. Inténtalo en unos minutos."), 502

    @bp.get("/api/admin/inicio")
    @require_admin()
    def admin_inicio():
        return jsonify(ecosistema.pendientes())

    @bp.put("/api/admin/personas/<int:persona_id>")
    @require_admin()
    def admin_guardar_persona(persona_id):
        datos, persona = _datos(), cdb.persona_por_id(persona_id)
        if not persona:
            return jsonify(error="No existe esa cuenta"), 404
        # Cambiar el correo de alguien del equipo equivale a entregar su acceso al panel
        sensible = any(c in datos and str(datos[c] or "").strip().lower() != persona[c] for c in ("email", "estado"))
        if sensible and g.admin["role"] != "super" and equipo.es_del_equipo(persona_id):
            return jsonify(error="Es del equipo: solo un súper puede cambiar su correo o bloquear su cuenta."), 403
        try:
            cdb.actualizar_persona(persona_id, datos, desde_panel=True)
        except cdb.DatoInvalido as exc:
            return _error(exc)
        if sensible:
            equipo.llevar_correo(persona_id, cdb.persona_por_id(persona_id)["email"])
        nueva, aviso = cdb.persona_por_id(persona_id), None
        campos = ("email", "nombres", "apellidos", "estado")
        if nueva["moodle_user_id"] and any(nueva[c] != persona[c] for c in campos):
            try:
                ecosistema.llevar_persona(persona_id)
            except Exception as exc:  # pylint: disable=broad-except
                current_app.logger.error("Moodle no actualizó a la persona %s: %s", persona_id, exc)
                aviso = "Se guardó aquí, pero el Moodle no aceptó el cambio."
        return jsonify(ok=True, aviso=aviso)

    @bp.delete("/api/admin/personas/<int:persona_id>")
    @require_admin()
    def admin_eliminar_persona(persona_id):
        persona = cdb.persona_por_id(persona_id)
        try:
            cdb.eliminar_persona(persona_id)
        except cdb.DatoInvalido as exc:
            return jsonify(error=str(exc)), 409
        perfil.quitar_documentos(persona_id)
        if persona and persona["moodle_user_id"]:
            ecosistema.en_segundo_plano(ecosistema.cerrar_usuario, persona)
        return jsonify(ok=True)

    @bp.post("/api/admin/personas/<int:persona_id>/invitar")
    @require_admin()
    def admin_invitar(persona_id):
        persona = cdb.persona_por_id(persona_id)
        if not persona or persona["estado"] != "activo":
            return jsonify(error="La cuenta no existe o está bloqueada"), 404
        if not _invitar(persona_id):
            return jsonify(error="No se pudo enviar el correo"), 502
        return jsonify(ok=True)

    def _invitar(persona_id):
        """Se espera el resultado: quien invita desde el panel tiene que saber si salió."""
        persona = cdb.persona_por_id(persona_id)
        tipo, armar = ("clave", correo.correo_clave) if persona["password_hash"] else ("invitacion", correo.correo_invitacion)
        try:
            enviado = correo.enviar(armar(persona, cdb.crear_token(persona_id, tipo)))
        except Exception as exc:  # pylint: disable=broad-except
            current_app.logger.error("Invitación a la persona %s: %s", persona_id, exc)
            return False
        if enviado:
            cdb.marcar(persona_id, invitado_at=cdb.ahora())
        return enviado

    app.register_blueprint(bp)
