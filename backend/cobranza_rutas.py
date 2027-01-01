"""Rutas del panel para cobranzas, comprobantes, bancos y contabilidad."""
from flask import Blueprint, Response, g, jsonify, request

import bancos
import cobranza_db as cob
import comprobantes as comp
import contabilidad
from cuentas_db import DatoInvalido

bp = Blueprint("cobranza", __name__, url_prefix="/api/admin")
MAX_ARCHIVO = 5 * 1024 * 1024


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


def archivo_comprobante(c, formato, en_linea=False):
    nombre = c["numero"] or f"borrador-{c['id']}"
    if formato == "xml":
        if not c["xml"]:
            raise DatoInvalido("", "Ese comprobante aún no tiene XML.")
        return _descarga(c["xml"].encode(), f"{nombre}.xml", "application/xml")
    return _descarga(comp.pdf(c), f"{nombre}.pdf", "application/pdf", en_linea)


def registrar(app, require_admin, matricular):
    """`matricular(order_id)` da acceso al curso si el pedido quedó pagado."""

    def ruta(regla, metodo="GET"):
        return lambda fn: bp.route(regla, methods=[metodo])(require_admin()(fn))

    def quien():
        return g.admin["username"]

    @ruta("/cobranzas")
    def cobranzas():
        return jsonify(pedidos=cob.cobranzas(), medios=cob.MEDIOS, modo=comp.modo(), hoy=cob.hoy())

    @ruta("/cobranzas/<int:order_id>/pagos", "POST")
    def nuevo_pago(order_id):
        pago_id = cob.registrar_pago(order_id, _datos(), quien())
        matricular(order_id)
        return jsonify(id=pago_id), 201

    @ruta("/cobranzas/<int:order_id>/vencimiento", "PUT")
    def vencimiento(order_id):
        cob.fijar_vencimiento(order_id, _datos().get("vence_at"))
        return jsonify(ok=True)

    @ruta("/pagos/<int:pago_id>", "PUT")
    def resolver(pago_id):
        datos = _datos()
        matricular(cob.resolver_pago(pago_id, datos.get("estado"), datos, quien()))
        return jsonify(ok=True)

    @ruta("/comprobantes")
    def lista():
        return jsonify(comprobantes=comp.listar(), modo=comp.modo(), emisor=cob.emisor(),
                       motivos=[{"codigo": k, "nombre": n, "total": t} for k, (n, t) in comp.MOTIVOS_NC.items()])

    @ruta("/comprobantes", "POST")
    def nuevo():
        return jsonify(id=comp.crear_borrador(_datos(), quien())), 201

    @ruta("/comprobantes/<int:cid>/revision")
    def revision(cid):
        errores, avisos = comp.revisar(comp.ver(cid))
        return jsonify(errores=errores, avisos=avisos, modo=comp.modo())

    @ruta("/comprobantes/<int:cid>/emitir", "POST")
    def emitir(cid):
        return jsonify(comp.respuesta_json(comp.emitir(cid)))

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
        comp.descartar(cid)
        return jsonify(ok=True)

    @ruta("/comprobantes/<int:cid>/<any(pdf, xml):formato>")
    def archivo(cid, formato):
        return archivo_comprobante(comp.ver(cid), formato, en_linea=True)

    @ruta("/emisor", "PUT")
    def emisor():
        cob.guardar_emisor(_datos())
        return jsonify(ok=True)

    @ruta("/bancos")
    def ver_bancos():
        return jsonify(bancos.tablero())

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
        return jsonify(bancos.cargar(cuenta_id, crudo)), 201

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

    @ruta("/contabilidad/<mes>.xlsx")
    def excel(mes):
        contenido, nombre = contabilidad.libro(mes)
        return _descarga(contenido, nombre, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    app.register_blueprint(bp)
