"""Datos de facturación que ya tenemos, para no pedirlos otra vez. Solo propone: no crea ni cambia fichas.

Primero mira lo propio (empresas por RUC, alumnos por documento, compras anteriores). Si no está y hay
APISPERU_DNIRUC_TOKEN, lo pide al padrón público (dniruc.apisperu.com). Ese servicio solo consulta: no emite nada.
Sin token o sin respuesta, se escribe a mano.
"""
import logging
import os
import time

import requests

from cobranza_db import consultar
from cuentas_db import persona_por_email, ruc_valido, texto

log = logging.getLogger(__name__)
URL = "https://dniruc.apisperu.com/api/v1"
_recientes = {}  # número → (momento, datos). Solo en memoria: el DNI es un dato personal
RECUERDA = 900


def activo():
    return bool(os.environ.get("APISPERU_DNIRUC_TOKEN", "").strip())


def _padron(clase, numero):
    """Respuesta del padrón, o {} si no hay servicio, no responde o no lo encuentra."""
    if not activo():
        return {}
    ahora = time.monotonic()
    for viejo in [k for k, (t, _) in list(_recientes.items()) if ahora - t > RECUERDA]:
        _recientes.pop(viejo, None)
    if numero in _recientes:
        return _recientes[numero][1]
    try:
        r = requests.get(f"{URL}/{clase}/{numero}", timeout=8, headers={"Authorization": f"Bearer {os.environ['APISPERU_DNIRUC_TOKEN'].strip()}"})
        d = r.json()
    except (requests.RequestException, ValueError):
        log.warning("El padrón de %s no responde", clase.upper())
        return {}
    if r.status_code != 200 or not isinstance(d, dict) or d.get("success") is False or str(d.get(clase) or "") != numero:
        if r.status_code != 404:
            log.warning("El padrón de %s respondió %s", clase.upper(), r.status_code)
        return {}
    _recientes[numero] = (ahora, d)
    return d


def _limpio(v):
    v = texto(v, 200)
    return "" if v in ("-", "--") else v


def _ruc_oficial(ruc):
    d = _padron("ruc", ruc)
    if not _limpio(d.get("razonSocial")):
        return None
    calle = _limpio(d.get("direccion"))
    zona = [z for z in (_limpio(d.get(k)) for k in ("distrito", "provincia", "departamento")) if z]
    if calle and zona and zona[0].upper() not in calle.upper():
        calle = f"{calle}, {' - '.join(zona)}"
    mal = [v.upper() for v, bien in ((_limpio(d.get("estado")), "ACTIVO"), (_limpio(d.get("condicion")), "HABIDO")) if v and v.upper() != bien]
    return {"nombre": _limpio(d["razonSocial"]).upper(), "direccion": calle[:200], "aviso": f"SUNAT indica que está {' y '.join(mal)}." if mal else ""}


def por_documento(numero):
    """Para el panel: de quién es ese RUC, DNI u otro documento. {} si no se sabe."""
    numero = str(numero or "").strip().upper()
    if ruc_valido(numero):
        e = (consultar("SELECT razon_social, direccion, email_facturacion FROM empresas WHERE ruc=?", (numero,)) or [{}])[0]
        propia = "" if str(e.get("razon_social") or "").startswith("RUC ") else e.get("razon_social") or ""
        oficial = (None if propia and e.get("direccion") else _ruc_oficial(numero)) or {}
        nombre = oficial.get("nombre") or propia
        return {"nombre": nombre, "direccion": e.get("direccion") or oficial.get("direccion") or "", "email": e.get("email_facturacion") or "",
                "aviso": oficial.get("aviso", ""), "de": "Empresas" if e else "SUNAT"} if nombre else {}
    p = consultar("SELECT nombres, apellidos, email, tipo_doc FROM personas WHERE num_doc=?", (numero,)) if numero else []
    if p:
        return {"nombre": f"{p[0]['nombres']} {p[0]['apellidos']}".strip(), "email": p[0]["email"], "tipo_doc": p[0]["tipo_doc"], "de": "Alumnos"}
    if numero.isdigit() and len(numero) == 8:
        d = _padron("dni", numero)
        nombre = " ".join(x for x in (_limpio(d.get(k)) for k in ("nombres", "apellidoPaterno", "apellidoMaterno")) if x)
        if nombre:
            return {"nombre": nombre, "de": "el padrón de DNI"}
    return {}


def ultima_factura(persona_id):
    """La empresa a la que esa persona pidió su última factura y el tipo de comprobante de su última compra."""
    f = consultar("SELECT e.ruc, e.razon_social, e.direccion FROM orders o JOIN empresas e ON e.id=o.empresa_id "
                  "WHERE o.persona_id=? AND o.comprobante_type='factura' ORDER BY o.id DESC LIMIT 1", (persona_id,))
    t = consultar("SELECT comprobante_type t FROM orders WHERE persona_id=? AND comprobante_type IS NOT NULL ORDER BY id DESC LIMIT 1", (persona_id,))
    return {"tipo": t[0]["t"] if t else "boleta", "ruc": f[0]["ruc"] if f else "", "razon_social": f[0]["razon_social"] if f else "",
            "direccion": (f[0]["direccion"] or "") if f else ""}


def por_email(email):
    """Para el panel: lo que ya sabemos de un alumno."""
    p = persona_por_email(email)
    if not p:
        return {}
    return {"nombre": f"{p['nombres']} {p['apellidos']}".strip(), "nombres": p["nombres"], "apellidos": p["apellidos"], "celular": p["celular"] or "", "tipo_doc": p["tipo_doc"], "num_doc": p["num_doc"] or "", **ultima_factura(p["id"])}


def ruc_para_la_web(ruc):
    """Solo lo que es público. Nunca un DNI (serviría para averiguar nombres) ni si la empresa ya es cliente."""
    oficial = _ruc_oficial(ruc) if ruc_valido(ruc) else None
    return {"razon_social": oficial["nombre"], "aviso": oficial["aviso"]} if oficial else {}
