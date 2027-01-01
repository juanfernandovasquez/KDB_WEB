"""Rutas del panel para cobranzas, comprobantes, gastos, bancos, contabilidad y salud."""
import io
from types import SimpleNamespace

from flask import Blueprint, Response, g, jsonify, request, send_file

import archivos
import bancos
import busqueda
import cobranza_db as cob
import comprobantes as comp
import comunicaciones
import consulta_documento
import contabilidad
import gastos
import salud
import ubl
from cuentas_db import DatoInvalido
from s3_service import upload_file_object

bp = Blueprint("cobranza", __name__, url_prefix="/api/admin")
MAX_ARCHIVO = 5 * 1024 * 1024
MAX_SUSTENTO = 10 * 1024 * 1024
_SIN_ARCHIVO = SimpleNamespace(content_type=None)


@bp.errorhandler(DatoInvalido)
def dato_invalido(exc):
    return jsonify(error=str(exc), campo=exc.campo), 400


@bp.after_request
def sin_cache(respuesta):
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


def _datos():
    datos = request.get_json(silent=True)
    return datos if isinstance(datos, dict) else {}


def _descarga(contenido, nombre, tipo, en_linea=False):
    return Response(contenido, mimetype=tipo, headers={
        "Content-Disposition": f'{"inline" if en_linea else "attachment"}; filename="{nombre}"', "X-Content-Type-Options": "nosniff"})


def _subido(campo="archivo", obligatorio=True):
    """(nombre, contenido) del archivo que llega con el formulario."""
    f = request.files.get(campo)
    crudo = f.read(MAX_SUSTENTO + 1) if f else b""
    if not crudo and obligatorio:
        raise DatoInvalido("archivo", "Elige un archivo.")
    if len(crudo) > MAX_SUSTENTO:
        raise DatoInvalido("archivo", "El archivo supera 10 MB.")
    return (f.filename or "archivo" if f else ""), crudo


def archivo_comprobante(c, formato, en_linea=False):
    nombre = c["numero"] or f"borrador-{c['id']}"
    if formato == "xml":
        if not c["xml"]:
            raise DatoInvalido("", "Ese comprobante aún no tiene XML.")
        return _descarga(comp.xml_de(c), f"{nombre}.xml", "application/xml")
    if c["origen"] == "sol" and not c["xml"]:
        raise DatoInvalido("", "Ese comprobante se registró solo con su número. Su PDF está en el portal de SUNAT.")
    return _descarga(comp.pdf(c), f"{nombre}.pdf", "application/pdf", en_linea)


def registrar(app, require_admin, matricular):
    """`matricular(order_id)` da acceso al curso si el pedido quedó pagado."""

    def ruta(regla, metodo="GET"):
        return lambda fn: bp.route(regla, methods=[metodo])(require_admin()(fn))

    def quien():
        return g.admin["username"]

    @ruta("/cobranzas")
    def cobranzas():
        return jsonify(pedidos=cob.cobranzas(todas=True), medios=cob.MEDIOS, modo=comp.modo(), hoy=cob.hoy(),
                       cursos=cob.consultar("SELECT id, title AS titulo, price AS precio FROM courses ORDER BY title"))

    @ruta("/cobranzas/<int:order_id>", "PUT")
    def editar_venta(order_id):
        if cob.editar_venta(order_id, _datos(), quien()):
            matricular(order_id)
        return jsonify(ok=True)

    @ruta("/cobranzas/<int:order_id>/pagos", "POST")
    def nuevo_pago(order_id):
        pago_id, completo = cob.registrar_pago(order_id, _datos(), quien())
        if completo:
            matricular(order_id)
        return jsonify(id=pago_id), 201

    @ruta("/cobranzas/<int:order_id>/vencimiento", "PUT")
    def vencimiento(order_id):
        cob.fijar_vencimiento(order_id, _datos().get("vence_at"))
        return jsonify(ok=True)

    @ruta("/pagos/<int:pago_id>", "PUT")
    def resolver(pago_id):
        datos = _datos()
        order_id, completo = cob.resolver_pago(pago_id, datos.get("estado"), datos, quien())
        if completo:  # corregir una fecha no devuelve el acceso a quien se le retiró
            matricular(order_id)
        return jsonify(ok=True)

    @ruta("/pagos/<int:pago_id>", "DELETE")
    def eliminar_pago(pago_id):
        cob.eliminar_pago(pago_id, quien())
        return jsonify(ok=True)

    @ruta("/pagos/<int:pago_id>/constancia", "POST")
    def constancia(pago_id):
        tipo = (request.files.get("archivo") or _SIN_ARCHIVO).content_type
        nombre, crudo = _subido()
        if tipo not in ("image/jpeg", "image/png", "image/webp", "image/heic", "application/pdf"):
            raise DatoInvalido("archivo", "Elige una foto o un PDF.")
        url = upload_file_object(io.BytesIO(crudo), nombre, content_type=tipo, prefix_override="vouchers/")["url"]
        cob.poner_constancia(pago_id, url, quien())
        return jsonify(url=url)

    @ruta("/comprobantes")
    def lista():
        return jsonify(comprobantes=comp.listar(), cobros=comp.COBROS, modo=comp.modo(), emisor=cob.emisor(),
                       motivos=[{"codigo": k, "nombre": n, "total": t} for k, (n, t) in comp.MOTIVOS_NC.items()])

    @ruta("/comprobantes", "POST")
    def nuevo():
        return jsonify(id=comp.crear_borrador(_datos(), quien())), 201

    @ruta("/comprobantes/<int:cid>")
    def ver(cid):
        return jsonify(comp.respuesta_json(comp.ver(cid)))

    @ruta("/comprobantes/<int:cid>", "PUT")
    def editar(cid):
        return jsonify(id=comp.crear_borrador(_datos(), quien(), editar=cid))

    # Por POST: un documento o un correo no van en la dirección
    @ruta("/autocompletar", "POST")
    def autocompletar():
        d = _datos()
        return jsonify(consulta_documento.por_email(d["email"]) if d.get("email") else consulta_documento.por_documento(d.get("documento")))

    @ruta("/comprobantes/<int:cid>/revision")
    def revision(cid):
        errores, avisos = comp.revisar(comp.ver(cid))
        return jsonify(errores=errores, avisos=avisos, modo=comp.modo())

    @ruta("/comprobantes/<int:cid>/emitir", "POST")
    def emitir(cid):
        return jsonify(comp.respuesta_json(comp.emitir(cid, quien())))

    @ruta("/comprobantes/<int:cid>/verificar", "POST")
    def verificar(cid):
        return jsonify(comp.respuesta_json(comp.verificar(cid)))

    @ruta("/comprobantes/<int:cid>/nota", "POST")
    def nota(cid):
        return jsonify(id=comp.crear_nota(cid, _datos(), quien())), 201

    @ruta("/comprobantes/<int:cid>/enviar", "POST")
    def enviar(cid):
        return jsonify(enviado_a=comp.enviar(cid, _datos().get("email")))

    @ruta("/comprobantes/<int:cid>", "DELETE")
    def descartar(cid):
        comp.descartar(cid, quien())
        return jsonify(ok=True)

    # Emitidos en el portal de SUNAT con Clave SOL
    @ruta("/comprobantes/importar", "POST")
    def importar():
        return jsonify(id=comp.importar_xml(_subido()[1], request.form.getlist("pedidos"), quien())), 201

    @ruta("/comprobantes/<int:cid>/sol", "POST")
    def completar_sol(cid):
        return jsonify(comp.respuesta_json(comp.completar_sol(cid, request.form, _subido(obligatorio=False)[1], quien())))

    @ruta("/comprobantes/<int:cid>/registro", "DELETE")
    def quitar_registro(cid):
        comp.quitar_registro(cid, quien())
        return jsonify(ok=True)

    @ruta("/comprobantes/<int:cid>/archivos", "POST")
    def adjuntar_comprobante(cid):
        comp.ver(cid)
        return jsonify(id=archivos.guardar("comprobante", cid, *_subido(), quien())), 201

    @ruta("/comprobantes/<int:cid>/<any(pdf, xml):formato>")
    def archivo(cid, formato):
        return archivo_comprobante(comp.ver(cid), formato, en_linea=True)

    @ruta("/emisor", "PUT")
    def emisor():
        cob.guardar_emisor(_datos())
        return jsonify(ok=True)

    @ruta("/archivos/<int:aid>")
    def ver_archivo(aid):
        leido = archivos.leer(aid)
        return _descarga(*leido) if leido else (jsonify(error="No existe ese archivo."), 404)

    @ruta("/archivos/<int:aid>", "DELETE")
    def quitar_archivo(aid):
        return jsonify(ok=True) if archivos.quitar(aid) else (jsonify(error="No existe ese archivo."), 404)

    # ── Gastos ──
    @ruta("/gastos")
    def ver_gastos():
        return jsonify(gastos=gastos.listar(), proveedores=gastos.proveedores(), hoy=cob.hoy(), **gastos.catalogos())

    @ruta("/gastos", "POST")
    def nuevo_gasto():
        return jsonify(id=gastos.guardar(None, _datos(), quien())), 201

    @ruta("/gastos/<int:gid>", "PUT")
    def editar_gasto(gid):
        return jsonify(id=gastos.guardar(gid, _datos(), quien()))

    @ruta("/gastos/<int:gid>", "DELETE")
    def eliminar_gasto(gid):
        gastos.eliminar(gid, quien())
        return jsonify(ok=True)

    @ruta("/gastos/<int:gid>/archivos", "POST")
    def adjuntar_gasto(gid):
        return jsonify(id=gastos.adjuntar(gid, *_subido(), quien())), 201

    @ruta("/gastos/leer-xml", "POST")
    def leer_xml():
        x = ubl.leer(_subido()[1])
        if x["tipo"] == "nota_credito":
            raise DatoInvalido("archivo", "Es una nota de crédito. Corrige el monto del gasto y adjúntala ahí.")
        ruc = cob.emisor()["ruc"]
        if x["emisor"]["doc"] == ruc:
            raise DatoInvalido("archivo", "Ese comprobante lo emitimos nosotros: es una venta. Tráelo en Comprobantes.")
        aviso = None if x["cliente"]["doc"] == ruc else f"Está a nombre de {x['cliente']['nombre'] or 'otra persona'}, no de la empresa: no da crédito fiscal."
        return jsonify({**x, "aviso": aviso})

    @ruta("/gastos/pagar", "POST")
    def pagar_gastos():
        return jsonify(id=gastos.pagar(_datos(), quien())), 201

    @ruta("/gastos/pagos/<int:pid>", "DELETE")
    def deshacer_pago(pid):
        gastos.deshacer_pago(pid, quien())
        return jsonify(ok=True)

    @ruta("/proveedores/<int:pid>", "PUT")
    def proveedor(pid):
        gastos.guardar_proveedor(pid, _datos())
        return jsonify(ok=True)

    @ruta("/gastos/categorias", "PUT")
    def categorias():
        gastos.guardar_categorias(_datos().get("categorias"))
        return jsonify(ok=True)

    # ── Bancos ──
    @ruta("/bancos")
    def ver_bancos():
        mes = request.args.get("mes") or None
        if mes:
            bancos.mes_valido(mes)
        return jsonify(bancos.tablero(request.args.get("cuenta", type=int), mes))

    @ruta("/bancos/reglas", "PUT")
    def reglas():
        return jsonify(aplicadas=bancos.guardar_reglas(_datos().get("reglas")))

    @ruta("/bancos/cuentas/<int:cuenta_id>/<mes>", "PUT")
    def estado_cuenta(cuenta_id, mes):
        return jsonify(id=bancos.guardar_estado(cuenta_id, mes, _datos(), quien()))

    @ruta("/bancos/cuentas/<int:cuenta_id>/<mes>", "DELETE")
    def quitar_mes(cuenta_id, mes):
        return jsonify(quitados=bancos.quitar_mes(cuenta_id, mes, quien()))

    @ruta("/bancos/estados/<int:eid>/archivos", "POST")
    def adjuntar_estado(eid):
        if not cob.consultar("SELECT 1 FROM estados_cuenta WHERE id=?", (eid,)):
            raise DatoInvalido("", "Primero registra los saldos del mes.")
        return jsonify(id=archivos.guardar("estado_cuenta", eid, *_subido(), quien())), 201

    @ruta("/bancos/movimientos/<int:mid>/gasto", "POST")
    def conciliar_gasto(mid):
        return jsonify(id=bancos.conciliar_gasto(mid, _datos(), quien()))

    @ruta("/bancos/cuentas", "POST")
    def nueva_cuenta():
        return jsonify(id=cob.guardar_cuenta(_datos())), 201

    @ruta("/bancos/cuentas/<int:cuenta_id>/movimientos", "POST")
    def cargar(cuenta_id):
        archivo_ = request.files.get("archivo")
        crudo = archivo_.read(MAX_ARCHIVO + 1) if archivo_ else b""
        if not crudo:
            raise DatoInvalido("archivo", "Elige el archivo del banco.")
        if len(crudo) > MAX_ARCHIVO:
            raise DatoInvalido("archivo", "El archivo supera 5 MB.")
        return jsonify(bancos.cargar(cuenta_id, crudo, quien())), 201

    @ruta("/bancos/movimientos/<int:mid>/conciliar", "POST")
    def conciliar(mid):
        for order_id in bancos.conciliar(mid, _datos().get("pagos"), quien()):
            matricular(order_id)
        return jsonify(ok=True)

    @ruta("/bancos/movimientos/<int:mid>/clasificar", "POST")
    def clasificar(mid):
        bancos.clasificar(mid, _datos().get("categoria"), _datos().get("nota"))
        return jsonify(ok=True)

    @ruta("/bancos/movimientos/<int:mid>/separar", "POST")
    def separar(mid):
        bancos.separar(mid)
        return jsonify(ok=True)

    # ── Contabilidad ──
    @ruta("/contabilidad")
    def ver_contabilidad():
        mes = request.args.get("mes") or cob.hoy()[:7]
        bancos.mes_valido(mes)
        return jsonify(**contabilidad.seguimiento(mes), anio=contabilidad.anio(mes[:4]), cursos=contabilidad.por_curso(), sin_fecha=cob.sin_fecha(), hoy=cob.hoy())

    @ruta("/contabilidad/<mes>/entrega", "POST")
    def entrega(mes):
        contabilidad.entregar(mes, _datos().get("nota"), quien())
        return jsonify(ok=True), 201

    @ruta("/pagos/fechas", "PUT")
    def fechas():
        cob.poner_fechas(_datos().get("fechas"), quien())
        return jsonify(ok=True)

    @ruta("/contabilidad/<mes>.xlsx")
    def excel(mes):
        contenido, nombre = contabilidad.libro(mes)
        return _descarga(contenido, nombre, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @ruta("/contabilidad/<mes>.zip")
    def paquete(mes):
        archivo_, nombre = contabilidad.paquete(mes)
        return send_file(archivo_, mimetype="application/zip", as_attachment=True, download_name=nombre)

    @ruta("/salud")
    def ver_salud():
        return jsonify(salud.completo(bool(request.args.get("otra_vez"))))

    @ruta("/buscar")
    def buscar():
        return jsonify(resultados=busqueda.buscar(request.args.get("q", "")[:80]))

    comunicaciones.registrar(app, ruta, quien, _datos)
    app.register_blueprint(bp)
