"""Correos de cuenta con el diseño de Akatdemy (texto y HTML)."""
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from html import escape

log = logging.getLogger(__name__)
SITIO = (os.environ.get("SITE_URL") or "https://katarzyna.pe").rstrip("/")


def _html(titulo, parrafos, boton, enlace, nota):
    cuerpo = "".join(f'<p style="margin:0 0 16px;font-size:16px;line-height:1.6;color:#2b2b2b">{escape(p)}</p>' for p in parrafos)
    if boton:
        cuerpo += (
            f'<p style="margin:26px 0"><a href="{escape(enlace, quote=True)}" style="display:inline-block;padding:14px 26px;'
            f'background:#b07d2f;border-radius:9px;color:#ffffff;font-weight:700;text-decoration:none">{escape(boton)}</a></p>'
            f'<p style="margin:0 0 16px;font-size:13px;line-height:1.5;color:#566079">Si el botón no funciona, copia este enlace '
            f'en tu navegador:<br><span style="word-break:break-all">{escape(enlace)}</span></p>'
        )
    if nota:
        cuerpo += f'<p style="margin:0;font-size:13px;line-height:1.5;color:#566079">{escape(nota)}</p>'
    return (
        '<!doctype html><html lang="es"><body style="margin:0;padding:24px 12px;background:#f5f7fa;font-family:Montserrat,Arial,sans-serif">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#ffffff">'
        f'<tr><td style="padding:22px 32px;background:#05186d"><img src="{SITIO}/assets/akatdemy-logo-blanco.png" width="150" alt="Akatdemy" '
        'style="display:block;border:0;color:#ffffff"></td></tr>'
        f'<tr><td style="padding:32px"><h1 style="margin:0 0 18px;font-size:24px;line-height:1.25;color:#05186d">{escape(titulo)}</h1>{cuerpo}</td></tr>'
        '<tr><td style="padding:18px 32px;border-top:1px solid #d9dfeb;font-size:13px;color:#566079">Akatdemy by Katarzyna · '
        '<a href="mailto:akatdemy@katarzyna.pe" style="color:#05186d">akatdemy@katarzyna.pe</a></td></tr>'
        '</table></td></tr></table></body></html>'
    )


def armar(para, asunto, titulo, parrafos, boton="", enlace="", nota=""):
    msg = EmailMessage()
    msg["Subject"] = asunto
    msg["From"] = (os.environ.get("ACADEMIA_MAIL_FROM") or os.environ.get("MAIL_FROM") or "akatdemy@katarzyna.pe").strip()
    msg["To"] = para
    lineas = [titulo, "", *[x for p in parrafos for x in (p, "")]]
    if boton:
        lineas += [f"{boton}:", enlace, ""]
    if nota:
        lineas += [nota, ""]
    lineas += ["Akatdemy by Katarzyna", "akatdemy@katarzyna.pe"]
    msg.set_content("\n".join(lineas))
    msg.add_alternative(_html(titulo, parrafos, boton, enlace, nota), subtype="html")
    return msg


def activo():
    return (os.environ.get("MAIL_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on")


def crear_tablas():
    from cobranza_db import transaccion

    with transaccion() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS correos (id INTEGER PRIMARY KEY AUTOINCREMENT, para TEXT NOT NULL, asunto TEXT NOT NULL, "
            "enviado INTEGER NOT NULL, error TEXT, created_at TEXT NOT NULL)")
        conn.execute("DELETE FROM correos WHERE created_at < date('now', '-180 days')")


def _anotar(msg, error=None):
    """Queda el destinatario y el asunto, nunca el contenido: puede llevar enlaces de acceso."""
    from cobranza_db import transaccion
    from cuentas_db import ahora

    try:
        with transaccion() as conn:
            conn.execute("INSERT INTO correos (para, asunto, enviado, error, created_at) VALUES (?,?,?,?,?)",
                         (str(msg["To"])[:190], str(msg["Subject"])[:200], 0 if error else 1, error, ahora()))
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
        persona["email"], "Confirma tu correo — Akatdemy", f"Hola, {persona['nombres']}",
        ["Falta un paso para tener tu cuenta en Akatdemy: confirma tu correo y crea tu contraseña."],
        "Crear mi contraseña", _enlace_clave(token),
        "El enlace vale 48 horas. Si no pediste esta cuenta, ignora este mensaje.",
    )


def correo_clave(persona, token):
    return armar(
        persona["email"], "Cambia tu contraseña — Akatdemy", f"Hola, {persona['nombres']}",
        ["Recibimos un pedido para cambiar la contraseña de tu cuenta en Akatdemy."],
        "Elegir una contraseña nueva", _enlace_clave(token),
        "El enlace vale 2 horas. Si no lo pediste, ignora este mensaje: tu contraseña no cambia.",
    )


def correo_equipo(persona, token=None):
    return armar(
        persona["email"], "Ya puedes entrar al panel de Akatdemy", f"Hola, {persona['nombres']}",
        ["Te dieron acceso al panel de administración de Akatdemy.",
         "Primero crea tu contraseña: es la misma para el panel, tu cuenta y tus cursos." if token else "Entra con el correo y la contraseña de tu cuenta de siempre."],
        "Crear mi contraseña" if token else "Entrar al panel", _enlace_clave(token) if token else f"{SITIO}/admin/", "El enlace vale 14 días." if token else "",
    )


def correo_sin_cuenta(email):
    """Pidió cambiar su contraseña con un correo sin cuenta. Solo lo sabe el dueño del correo, nunca la pantalla."""
    return armar(
        email, "No encontramos una cuenta con este correo — Akatdemy", "Este correo aún no tiene cuenta",
        ["Alguien pidió cambiar la contraseña de Akatdemy con este correo, pero no hay una cuenta registrada con él.",
         "Si te inscribiste con otro correo, pide el enlace con ese. Si es tu primera vez, crea tu cuenta gratis."],
        "Crear mi cuenta", f"{SITIO}/registro.html", "Si no fuiste tú, ignora este mensaje.",
    )


def correo_matricula(persona, curso, token=None):
    return armar(
        persona["email"], f"Tu curso está listo — {curso}", f"Hola, {persona['nombres']}",
        [f"Confirmamos tu pago y ya puedes empezar «{curso}».",
         "Primero crea tu contraseña; después verás el curso en tu cuenta." if token else "Lo encuentras en tu cuenta de Akatdemy."],
        "Crear mi contraseña" if token else "Ir a mis cursos",
        _enlace_clave(token) if token else f"{SITIO}/cuenta.html",
        "El enlace vale 14 días." if token else "Entra con tu correo y tu contraseña de siempre. Si no la recuerdas, puedes cambiarla en la página de ingreso.",
    )


def correo_invitacion(persona, token):
    return armar(
        persona["email"], "Tu cuenta en Akatdemy", f"Hola, {persona['nombres']}",
        [
            "Ya tienes una cuenta en Akatdemy. Desde ahí entras a tus cursos, revisas tus pagos y descargas tus comprobantes.",
            "Solo falta que crees tu contraseña.",
        ],
        "Crear mi contraseña", _enlace_clave(token), "El enlace vale 14 días.",
    )
