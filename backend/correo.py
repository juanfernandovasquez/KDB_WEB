"""Todos los correos: un solo molde (texto y HTML), una sola salida y su registro."""
import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from html import escape

log = logging.getLogger(__name__)
SITIO = (os.environ.get("SITE_URL") or "https://katarzyna.pe").rstrip("/")


_LETRA = "font-family:Montserrat,'Segoe UI',Arial,sans-serif"


def remitente():
    """(nombre, correo) con el que sale todo lo de Akatdemy."""
    nombre, email = parseaddr((os.environ.get("ACADEMIA_MAIL_FROM") or os.environ.get("MAIL_FROM") or "akatdemy@katarzyna.pe").strip())
    return nombre or "Akatdemy", email


def _contacto():
    """Teléfono y correo del pie: los de «Empresa y redes», para no repetirlos a mano en cada mensaje."""
    try:
        from models import fetch_company

        c = fetch_company() or {}
    except Exception:  # pylint: disable=broad-except
        c = {}
    return (c.get("phone") or "").strip(), (c.get("email") or "").strip() or remitente()[1]


def nombre_propio(nombre):
    """«luciana» y «LUCIANA» saludan como «Luciana»; lo bien escrito no se toca."""
    n = str(nombre or '').strip()
    return n.title() if n.islower() or n.isupper() else n


def _parrafo(p):
    estilo = "margin:0 0 16px;font-size:16px;line-height:1.6;color:#18213a"
    lineas = [x.strip() for x in str(p).splitlines() if x.strip()]
    if lineas and all(x.startswith("- ") for x in lineas):
        return f'<ul style="{estilo};padding-left:22px">' + "".join(f'<li style="margin:0 0 6px">{escape(x[2:])}</li>' for x in lineas) + "</ul>"
    return f'<p style="{estilo}">' + "<br>".join(escape(x) for x in lineas) + "</p>"


def _ficha(datos, titulo=""):
    """Un dato por fila: se lee igual en el celular que en la computadora."""
    filas = "".join(
        f'<tr><td style="padding:7px 12px 7px 0;font-size:14px;line-height:1.4;color:#566079;vertical-align:top;width:38%">{escape(str(k))}</td>'
        f'<td style="padding:7px 0;font-size:15px;line-height:1.4;color:#18213a;font-weight:600;vertical-align:top;word-break:break-word">{escape(str(v))}</td></tr>'
        for k, v in datos if v)
    cabeza = f'<tr><td colspan="2" style="padding:4px 0 6px;font-size:16px;font-weight:700;color:#05186d">{escape(titulo)}</td></tr>' if titulo else ""
    return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:4px 0 20px;background:#f5f7fa;border-radius:8px">'
            f'<tr><td style="padding:12px 18px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{cabeza}{filas}</table></td></tr></table>')


def _html(titulo, parrafos, boton, enlace, nota, datos=(), recuadros=(), imagen="", motivo="", baja="", previa=""):
    cuerpo = "".join(_parrafo(p) for p in parrafos)
    if any(v for _, v in datos):
        cuerpo += _ficha(datos)
    for nombre, filas, qr in recuadros:
        cuerpo += _ficha(filas, nombre)
        if str(qr or "").startswith("https://"):
            cuerpo += f'<p style="margin:0 0 20px"><img src="{escape(qr, quote=True)}" width="180" alt="Código QR de {escape(nombre)}" style="display:block;border:0"></p>'
    if boton:
        cuerpo += (
            f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:26px 0"><tr><td style="background:#05186d;border-radius:8px">'
            f'<a href="{escape(enlace, quote=True)}" style="display:inline-block;padding:15px 28px;{_LETRA};font-size:16px;color:#ffffff;font-weight:700;text-decoration:none">{escape(boton)}</a>'
            "</td></tr></table>"
        )
    if nota:
        cuerpo += f'<p style="margin:0 0 12px;font-size:14px;line-height:1.55;color:#566079">{escape(nota)}</p>'
    if boton:
        cuerpo += (f'<p style="margin:0;font-size:13px;line-height:1.5;color:#566079">¿El botón no abre? Copia este enlace en tu navegador:<br>'
                   f'<span style="word-break:break-all;color:#05186d">{escape(enlace)}</span></p>')
    telefono, email = _contacto()
    portada = ""
    if str(imagen or "").startswith("https://"):
        portada = f'<tr><td><img src="{escape(imagen, quote=True)}" width="600" alt="" style="display:block;width:100%;max-width:600px;height:auto;border:0"></td></tr>'
    pie = f'<strong style="color:#18213a">Akatdemy by Katarzyna</strong><br><a href="mailto:{escape(email)}" style="color:#05186d">{escape(email)}</a>'
    if telefono:
        pie += f" &nbsp;·&nbsp; {escape(telefono)}"
    if motivo:
        pie += f"<br><br>{escape(motivo)}"
    if baja:
        pie += f' <a href="{escape(baja, quote=True)}" style="color:#05186d">Dejar de recibir novedades</a>'
    return (
        '<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light"><style>@media (max-width:480px){.ak-m{padding:26px 20px!important}.ak-t{font-size:22px!important}.ak-f{padding:0!important}}</style></head>'
        f'<body class="ak-f" style="margin:0;padding:24px 12px;background:#e9edf5;{_LETRA}">'
        f'<div style="display:none;max-height:0;overflow:hidden;opacity:0">{escape(previa)}</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">'
        '<table role="presentation" cellpadding="0" cellspacing="0" style="width:100%;max-width:600px;background:#ffffff">'
        f'<tr><td class="ak-m" style="padding:24px 40px;background:#05186d;border-bottom:4px solid #b07d2f"><img src="{SITIO}/assets/akatdemy-logo-blanco.png" width="168" alt="Akatdemy" '
        'style="display:block;border:0;color:#ffffff;font-size:20px;font-weight:700"></td></tr>'
        f'{portada}<tr><td class="ak-m" style="padding:36px 40px 32px"><h1 class="ak-t" style="margin:0 0 18px;font-size:26px;line-height:1.25;color:#05186d">{escape(titulo)}</h1>{cuerpo}</td></tr>'
        f'<tr><td class="ak-m" style="padding:22px 40px 28px;background:#f5f7fa;font-size:13px;line-height:1.55;color:#566079">{pie}</td></tr>'
        "</table></td></tr></table></body></html>"
    )


def armar(para, asunto, titulo, parrafos, boton="", enlace="", nota="", datos=(), recuadros=(), imagen="", motivo="", baja="", responder_a=""):
    """El único molde de correo. `datos`: [(etiqueta, valor)]. `recuadros`: [(título, [(etiqueta, valor)], qr)], uno por medio de pago."""
    parrafos = [p for p in parrafos if str(p or "").strip()]
    nombre, email = remitente()
    msg = EmailMessage()
    msg["Subject"] = re.sub(r"\s+", " ", str(asunto)).strip()[:180]
    msg["From"] = formataddr((nombre, email))
    msg["To"] = para
    msg["Date"] = formatdate()
    msg["Message-ID"] = make_msgid(domain=email.split("@")[-1])
    if responder_a:
        msg["Reply-To"] = responder_a
    lineas = [titulo, "", *[x for p in parrafos for x in (p, "")]]
    for cabeza, filas in [("", datos), *[(n, f) for n, f, _ in recuadros]]:
        filas = [f"{k}: {v}" for k, v in filas if v]
        if filas:
            lineas += [*([cabeza] if cabeza else []), *filas, ""]
    if boton:
        lineas += [f"{boton}:", enlace, ""]
    if nota:
        lineas += [nota, ""]
    telefono, contacto = _contacto()
    lineas += ["Akatdemy by Katarzyna", " · ".join(x for x in (contacto, telefono) if x)]
    if motivo:
        lineas += ["", motivo]
    if baja:
        lineas += [f"Dejar de recibir novedades: {baja}"]
    msg.set_content("\n".join(lineas))
    previa = re.sub(r"\s+", " ", str(parrafos[0]) if parrafos else "")[:140]
    msg.add_alternative(_html(titulo, parrafos, boton, enlace, nota, datos, recuadros, imagen, motivo, baja, previa), subtype="html")
    return msg


def html_de(msg):
    """Cómo se ve: para la vista previa del panel."""
    return msg.get_body(("html",)).get_content()


def activo():
    return (os.environ.get("MAIL_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on")


def crear_tablas():
    from cobranza_db import transaccion

    with transaccion() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS correos (id INTEGER PRIMARY KEY AUTOINCREMENT, para TEXT NOT NULL, asunto TEXT NOT NULL, "
            "enviado INTEGER NOT NULL, error TEXT, created_at TEXT NOT NULL)")
        if "persona_id" not in {f["name"] for f in conn.execute("PRAGMA table_info(correos)")}:
            conn.execute("ALTER TABLE correos ADD COLUMN persona_id INTEGER REFERENCES personas(id) ON DELETE SET NULL")
            conn.execute("UPDATE correos SET persona_id=(SELECT id FROM personas p WHERE p.email=correos.para)")
        conn.execute("CREATE INDEX IF NOT EXISTS ix_correos_persona ON correos(persona_id)")
        conn.execute("DELETE FROM correos WHERE created_at < date('now', '-730 days')")


def _anotar(msg, error=None):
    """Queda el destinatario y el asunto, nunca el contenido: puede llevar enlaces de acceso."""
    from cobranza_db import transaccion
    from cuentas_db import ahora

    try:
        with transaccion() as conn:
            para = str(msg["To"])[:190]
            conn.execute("INSERT INTO correos (para, asunto, enviado, error, created_at, persona_id) VALUES (?,?,?,?,?,(SELECT id FROM personas WHERE email=?))",
                         (para, str(msg["Subject"])[:200], 0 if error else 1, error, ahora(), para))
    except Exception as exc:  # pylint: disable=broad-except
        log.error("No se pudo anotar un correo: %s", exc)


def enviar(msg):
    """Única salida de correo. True si salió. Lanza la excepción de SMTP si el servidor lo rechaza."""
    if not activo():
        return False
    try:
        with conectar() as servidor:
            servidor.send_message(msg)
    except Exception as exc:
        _anotar(msg, f"{type(exc).__name__}: {exc}"[:300])
        raise
    _anotar(msg)
    return True


def conectar():
    """Sesión abierta con el servidor de correo."""
    host = (os.environ.get("SMTP_HOST") or "").strip()
    puerto = int((os.environ.get("SMTP_PORT") or "587").strip())
    usuario, clave = (os.environ.get("SMTP_USER") or "").strip(), (os.environ.get("SMTP_PASS") or "").strip()
    con_ssl = (os.environ.get("SMTP_USE_SSL") or "").strip().lower() in ("1", "true", "yes", "on")
    con_tls = (os.environ.get("SMTP_USE_TLS") or "1").strip().lower() in ("1", "true", "yes", "on")
    contexto = ssl.create_default_context()
    servidor = (
        smtplib.SMTP_SSL(host, puerto, context=contexto, timeout=15) if con_ssl else smtplib.SMTP(host, puerto, timeout=15)
    )
    try:
        if con_tls and not con_ssl:
            servidor.starttls(context=contexto)
        if usuario and clave:
            servidor.login(usuario, clave)
    except Exception:
        servidor.close()
        raise
    return servidor


def _enlace_clave(token):
    # Va tras «#»: el navegador no lo manda al servidor y no queda en los registros
    return f"{SITIO}/crear-clave.html#{token}"


def correo_registro(persona, token):
    return armar(
        persona["email"], "Confirma tu correo para entrar a Akatdemy", f"{nombre_propio(persona['nombres'])}, falta un paso",
        ["Confirma tu correo y crea tu contraseña. Con esa cuenta entras a tus cursos, revisas tus pagos y descargas tus comprobantes."],
        "Crear mi contraseña", _enlace_clave(token),
        "El enlace vale 48 horas. Si no creaste esta cuenta, ignora este mensaje.",
    )


def correo_clave(persona, token):
    return armar(
        persona["email"], "Enlace para cambiar tu contraseña de Akatdemy", f"{nombre_propio(persona['nombres'])}, elige una contraseña nueva",
        ["Nos pediste cambiar la contraseña de tu cuenta. Es la misma para la web y para tus cursos."],
        "Elegir mi contraseña", _enlace_clave(token),
        "El enlace vale 2 horas y se usa una sola vez. Si no lo pediste, ignora este mensaje: tu contraseña no cambia.",
    )


def correo_equipo(persona, token=None):
    return armar(
        persona["email"], "Ya puedes entrar al panel de Akatdemy", f"{nombre_propio(persona['nombres'])}, tienes acceso al panel",
        ["Desde ahora puedes entrar al panel de administración de Akatdemy.",
         "Primero crea tu contraseña. Será la misma para el panel, tu cuenta y tus cursos." if token else "Entra con el correo y la contraseña de tu cuenta de siempre."],
        "Crear mi contraseña" if token else "Entrar al panel", _enlace_clave(token) if token else f"{SITIO}/admin/", "El enlace vale 14 días." if token else "",
    )


def correo_sin_cuenta(email):
    """Pidió cambiar su contraseña con un correo sin cuenta. Solo lo sabe el dueño del correo, nunca la pantalla."""
    return armar(
        email, "No hay una cuenta de Akatdemy con este correo", "Este correo aún no tiene cuenta",
        ["Alguien pidió cambiar la contraseña de Akatdemy con este correo, pero no encontramos una cuenta registrada con él.",
         "Si te inscribiste con otro correo, pide el enlace con ese. Si es tu primera vez, crea tu cuenta gratis."],
        "Crear mi cuenta", f"{SITIO}/registro.html", "Si no fuiste tú, ignora este mensaje.",
    )


def correo_matricula(persona, curso, token=None):
    return armar(
        persona["email"], f"Ya puedes entrar a {curso}", f"{nombre_propio(persona['nombres'])}, tu curso está listo",
        ["Confirmamos tu pago y abrimos tu acceso.",
         "Primero crea tu contraseña. Después verás el curso en tu cuenta." if token else "Lo encuentras en tu cuenta de Akatdemy."],
        "Crear mi contraseña" if token else "Ir a mi curso",
        _enlace_clave(token) if token else f"{SITIO}/cuenta.html",
        "El enlace vale 14 días." if token else "Entra con tu correo y tu contraseña de siempre. Si no la recuerdas, cámbiala en la página de ingreso.",
        datos=[("Curso", curso)],
    )


def correo_invitacion(persona, token):
    return armar(
        persona["email"], "Crea la contraseña de tu cuenta en Akatdemy", f"{nombre_propio(persona['nombres'])}, ya tienes una cuenta",
        ["Desde tu cuenta entras a tus cursos, revisas tus pagos y descargas tus comprobantes. Solo falta tu contraseña."],
        "Crear mi contraseña", _enlace_clave(token), "El enlace vale 14 días.",
    )


# ── Compras ──────────────────────────────────────────────────────────────────

def _monto(centimos):
    return f"S/ {centimos / 100:,.2f}"


def medios_para_pagar():
    """Los mismos medios que muestra la página de pago, para copiarlos sin salir del correo."""
    from models import medios_de_pago

    recuadros = []
    for m in medios_de_pago()[0]:
        if m["clave"] == "transferencia":
            for c in m["cuentas"]:
                recuadros.append((f"Transferencia a {c.get('bank_name') or 'nuestra cuenta'}",
                                  [("N.º de cuenta", c.get("account")), ("CCI", c.get("cci")), ("Moneda", {"PEN": "Soles", "USD": "Dólares"}.get(c.get("currency"), c.get("currency"))),
                                   ("Titular", c.get("holder"))], ""))
        elif m["clave"] == "tarjeta":
            recuadros.append(("Tarjeta", [("Enlace de pago", m["enlace"])], ""))
        else:
            recuadros.append((m["nombre"], [("Número", m["numero"])], m.get("qr_url")))
    return recuadros


def _comprobante_pedido(o):
    if o.get("comprobante_type") == "factura":
        return [("Factura a", o.get("taxpayer_name")), ("RUC", o.get("taxpayer_id"))]
    return [("Boleta a", o.get("taxpayer_name") or o.get("student_name")), ("Documento", o.get("taxpayer_id"))]


def correo_pedido(o, con_constancia):
    ref = f"ORD-{o['id']:04d}"
    return armar(
        o["student_email"], f"Recibimos tu inscripción a {o['course_title']}", f"{nombre_propio(o['student_name'].split(' ')[0])}, recibimos tu inscripción",
        ["Vamos a comprobar tu pago en el banco, en horario de oficina. Cuando lo confirmemos te escribiremos para que entres al curso." if con_constancia
         else "Tu lugar queda registrado. Envíanos la constancia de tu pago para abrir tu acceso."],
        "Ver mi compra" if con_constancia else "Enviar mi constancia", f"{SITIO}/cuenta.html#pagos",
        "Después te enviaremos tu comprobante electrónico a este correo." if o["amount"] else "",
        datos=[("Curso", o["course_title"]), ("Total", _monto(round(o["amount"] * 100))), ("Pedido", ref), *_comprobante_pedido(o)],
        recuadros=() if con_constancia else medios_para_pagar(),
    )


def correo_pedido_equipo(o, para, con_constancia):
    return armar(
        para, f"Nueva inscripción: {o['student_name']}, {o['course_title']}", "Nueva inscripción por revisar",
        ["Adjuntó su constancia. Comprueba el pago en el banco y confírmalo: el acceso al curso y su aviso salen solos." if con_constancia else "Todavía no envía su constancia."],
        "Ver en Cobranzas", f"{SITIO}/admin/?section=cobranzas",
        datos=[("Alumno", o["student_name"]), ("Correo", o["student_email"]), ("Curso", o["course_title"]), ("Total", _monto(round(o["amount"] * 100))),
               ("Pedido", f"ORD-{o['id']:04d}"), ("N.º de operación", o.get("operation_number")), *_comprobante_pedido(o)],
        responder_a=o["student_email"],
    )


def correo_pedir_constancia(o, saldo):
    return armar(
        o["student_email"], f"Falta la constancia de tu pago de {o['course_title']}", f"{nombre_propio(o['student_name'].split(' ')[0])}, falta tu constancia",
        ["Para abrir tu acceso necesitamos la constancia de tu pago: una foto o captura donde se vea el número de operación.",
         "Súbela desde tu cuenta, en Pagos. Si todavía no has pagado, estos son los datos."],
        "Enviar mi constancia", f"{SITIO}/cuenta.html#pagos", "Si ya la enviaste, no tienes que hacer nada más.",
        datos=[("Curso", o["course_title"]), ("Por pagar", _monto(saldo)), ("Pedido", f"ORD-{o['id']:04d}")],
        recuadros=medios_para_pagar(),
    )


def correo_contacto(m, para):
    return armar(
        para, f"Mensaje de {m['name']}: {m.get('subject') or 'consulta desde la web'}", f"{m['name']} escribió desde la web",
        re.split(r"\n\s*\n", m["message"]), "Responder desde el panel", f"{SITIO}/admin/?section=contacto",
        datos=[("Correo", m["email"]), ("Teléfono", m.get("phone")), ("Asunto", m.get("subject"))], responder_a=m["email"],
    )
