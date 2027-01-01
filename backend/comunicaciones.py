"""Público y comunicaciones: a quién se le escribe, qué se le dice y qué se le envió.

- El público se une por correo, que es único: alumno, comprador, empresa, suscriptor o contacto es una sola fila.
- Campañas: una persona las redacta, ve a quién llegan, se envía una prueba y las confirma. Respetan las bajas.
- Avisos: salen solos una vez al día si están encendidos. Los de cobro nunca: quedan por aprobar.
- Un solo motor de envío. Cada fila de `envios` se reserva antes de salir, así nadie recibe dos veces lo mismo.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import smtplib
import time
from datetime import datetime, timedelta

import cobranza_db as cob
import correo
import ecosistema
from cuentas_db import DatoInvalido, ahora, texto, validar_email

log = logging.getLogger(__name__)
DIA = 86400
LIMITE_DIARIO = int(os.environ.get("CORREO_DIARIO", "300"))
RESERVA = 60  # para accesos, contraseñas y comprobantes, que siempre salen
SIN_LATIDO = 180  # segundos tras los que un envío en marcha se da por interrumpido
MOTIVO_CAMPANA = "Recibes este correo porque tienes relación con Akatdemy."

GRUPOS = {
    "alumnos": "Alumnos con o sin curso vigente", "incompletos": "No terminaron su compra", "cuentas": "Tienen cuenta y aún no compran",
    "empresas": "Empresas", "suscriptores": "Suscriptores del boletín", "contactos": "Escribieron por Contacto", "interesados": "Interesados agregados a mano",
}

# Textos de fábrica. Si alguien los edita en el panel, estos ya no los pisan.
AVISOS = {
    "pago_pendiente": {
        "nombre": "Falta el pago", "cuando": "Días desde la inscripción sin pago", "dias": 2, "aprobar": 1,
        "asunto": "Tu inscripción a {{curso}} espera tu pago", "titulo": "{{nombre}}, tu lugar sigue registrado",
        "cuerpo": "Te inscribiste a {{curso}} y todavía no vemos tu pago de {{monto}}.\n\nSi ya pagaste, sube tu constancia desde tu cuenta. Si aún no, estos son los datos.",
        "boton": "Enviar mi constancia", "enlace": "/cuenta.html#pagos"},
    "curso_empieza": {
        "nombre": "El curso empieza pronto", "cuando": "Días antes de la primera clase", "dias": 2, "aprobar": 0,
        "asunto": "{{curso}} empieza el {{fecha}}", "titulo": "{{nombre}}, nos vemos el {{fecha}}",
        "cuerpo": "Tu curso {{curso}} empieza el {{fecha}}.\n\nEntra antes a tu cuenta para comprobar que tu acceso funciona y revisar los materiales.",
        "boton": "Ir a mi curso", "enlace": "/cuenta.html"},
    "no_entro": {
        "nombre": "Aún no entró a su curso", "cuando": "Días con acceso sin haber entrado", "dias": 5, "aprobar": 0,
        "asunto": "Tu acceso a {{curso}} ya está abierto", "titulo": "{{nombre}}, tu curso te espera",
        "cuerpo": "Tienes abierto {{curso}} y todavía no has entrado. Tu acceso dura hasta el {{fecha}}.\n\nSi algo no te deja entrar, escríbenos y lo resolvemos.",
        "boton": "Empezar mi curso", "enlace": "/cuenta.html"},
    "acceso_termina": {
        "nombre": "Su acceso está por terminar", "cuando": "Días antes de que termine", "dias": 7, "aprobar": 0,
        "asunto": "Tu acceso a {{curso}} termina el {{fecha}}", "titulo": "{{nombre}}, te queda poco tiempo de acceso",
        "cuerpo": "Podrás entrar a {{curso}} hasta el {{fecha}}.\n\nAprovecha estos días para terminar las clases y descargar los materiales.",
        "boton": "Continuar mi curso", "enlace": "/cuenta.html"},
    "termino": {
        "nombre": "Terminó e invitación al siguiente", "cuando": "Días después de terminar", "dias": 1, "aprobar": 0, "promocional": 1,
        "asunto": "Gracias por llevar {{curso}}", "titulo": "{{nombre}}, gracias por aprender con nosotros",
        "cuerpo": "Terminó tu curso {{curso}}. Esperamos que ya lo estés aplicando en tu trabajo.\n\nSi quieres seguir, mira los cursos que tenemos abiertos.",
        "boton": "Ver los cursos", "enlace": "/academia.html"},
}
VARIABLES = {"nombre", "curso", "fecha", "monto"}
_CAMPOS = ("asunto", "titulo", "cuerpo", "boton", "enlace")


def crear_tablas():
    with cob.transaccion() as conn:
        for sql in (
            """CREATE TABLE IF NOT EXISTS interesados (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL UNIQUE COLLATE NOCASE, nombre TEXT NOT NULL DEFAULT '',
               celular TEXT, origen TEXT NOT NULL, autoriza INTEGER NOT NULL DEFAULT 0, quien TEXT, created_at TEXT NOT NULL)""",
            """CREATE TABLE IF NOT EXISTS correo_bajas (email TEXT PRIMARY KEY COLLATE NOCASE, motivo TEXT NOT NULL, created_at TEXT NOT NULL)""",
            """CREATE TABLE IF NOT EXISTS avisos (clave TEXT PRIMARY KEY, activo INTEGER NOT NULL DEFAULT 0, dias INTEGER NOT NULL, asunto TEXT NOT NULL, titulo TEXT NOT NULL,
               cuerpo TEXT NOT NULL, boton TEXT NOT NULL, enlace TEXT NOT NULL, editado_at TEXT, editado_por TEXT)""",
            """CREATE TABLE IF NOT EXISTS campanas (id INTEGER PRIMARY KEY AUTOINCREMENT, asunto TEXT NOT NULL, titulo TEXT NOT NULL, cuerpo TEXT NOT NULL, boton TEXT NOT NULL DEFAULT '',
               enlace TEXT NOT NULL DEFAULT '', imagen TEXT NOT NULL DEFAULT '', curso_id INTEGER REFERENCES courses(id) ON DELETE SET NULL, audiencia TEXT NOT NULL DEFAULT '{}',
               estado TEXT NOT NULL DEFAULT 'borrador', detalle TEXT, latido INTEGER, quien TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, enviada_at TEXT)""",
            """CREATE TABLE IF NOT EXISTS envios (id INTEGER PRIMARY KEY AUTOINCREMENT, campana_id INTEGER REFERENCES campanas(id) ON DELETE CASCADE, aviso TEXT, ref TEXT,
               persona_id INTEGER REFERENCES personas(id) ON DELETE SET NULL, email TEXT NOT NULL, nombre TEXT NOT NULL, datos TEXT NOT NULL DEFAULT '{}', estado TEXT NOT NULL,
               error TEXT, quien TEXT, created_at TEXT NOT NULL, enviado_at TEXT, UNIQUE (campana_id, email), UNIQUE (aviso, ref))""",
            "CREATE INDEX IF NOT EXISTS ix_envios_estado ON envios(estado)",
            """CREATE TABLE IF NOT EXISTS respuestas (id INTEGER PRIMARY KEY AUTOINCREMENT, mensaje_id INTEGER NOT NULL REFERENCES contact_messages(id) ON DELETE CASCADE,
               texto TEXT NOT NULL, quien TEXT NOT NULL, created_at TEXT NOT NULL)""",
            # La casilla de su perfil y la lista de bajas dicen siempre lo mismo, la cambie quien la cambie
            """CREATE TRIGGER IF NOT EXISTS tr_baja_perfil AFTER UPDATE OF acepta_comunicaciones ON personas WHEN NEW.acepta_comunicaciones <> OLD.acepta_comunicaciones BEGIN
               DELETE FROM correo_bajas WHERE email=NEW.email AND motivo='baja' AND NEW.acepta_comunicaciones=1;
               INSERT OR IGNORE INTO correo_bajas (email, motivo, created_at) SELECT NEW.email, 'baja', strftime('%Y-%m-%dT%H:%M:%S','now') WHERE NEW.acepta_comunicaciones=0; END""",
        ):
            conn.execute(sql)
        if "inicia_el" not in {f["name"] for f in conn.execute("PRAGMA table_info(courses)")}:
            conn.execute("ALTER TABLE courses ADD COLUMN inicia_el TEXT")
        for clave, a in AVISOS.items():
            conn.execute("INSERT OR IGNORE INTO avisos (clave, dias, asunto, titulo, cuerpo, boton, enlace) VALUES (?,?,?,?,?,?,?)", (clave, a["dias"], *[a[c] for c in _CAMPOS]))


# ── Público ──────────────────────────────────────────────────────────────────

def publico():
    """Una fila por correo, con todo lo que se sabe de esa persona o empresa."""
    gente, momento = {}, int(time.time())

    def sumar(email, nombre, de, **mas):
        email = str(email or "").strip().lower()
        if not email or "@" not in email:
            return None
        f = gente.setdefault(email, {"email": email, "nombre": "", "de": [], "cursos": [], "persona_id": None, "autoriza": False, "bloqueado": False, "celular": None, "desde": None})
        f["nombre"] = f["nombre"] or str(nombre or "").strip()
        if de and de not in f["de"]:
            f["de"].append(de)
        f["autoriza"] = f["autoriza"] or bool(mas.get("autoriza"))
        f["celular"] = f["celular"] or mas.get("celular")
        f["desde"] = min(x for x in (f["desde"], mas.get("desde")) if x) if f["desde"] or mas.get("desde") else None
        return f

    cursos = {}
    for m in cob.consultar("SELECT m.moodle_user_id u, c.id, c.title, m.activa, m.fin FROM moodle_matriculas m JOIN courses c ON c.moodle_course_id=m.moodle_course_id"):
        cursos.setdefault(("m", m["u"]), {})[m["id"]] = {"id": m["id"], "titulo": m["title"], "vigente": bool(m["activa"] and (not m["fin"] or m["fin"] > momento))}
    pendientes = set()
    for o in cob.consultar("SELECT persona_id p, course_id, course_title, status, moodle_enrolled FROM orders WHERE persona_id IS NOT NULL"):
        if o["status"] == "paid" or o["moodle_enrolled"]:
            cursos.setdefault(("p", o["p"]), {})[o["course_id"]] = {"id": o["course_id"], "titulo": o["course_title"], "vigente": False}
        elif o["status"] == "pending":
            pendientes.add(o["p"])
    for p in cob.consultar("SELECT id, email, nombres, apellidos, celular, estado, acepta_comunicaciones a, moodle_user_id u, created_at FROM personas"):
        suyos = {**cursos.get(("p", p["id"]), {}), **cursos.get(("m", p["u"]), {})}
        f = sumar(p["email"], f"{p['nombres']} {p['apellidos']}", "alumnos" if suyos else None if p["id"] in pendientes else "cuentas", autoriza=p["a"], celular=p["celular"], desde=p["created_at"])
        if f is None:
            continue
        if p["id"] in pendientes:
            f["de"].append("incompletos")
        f.update(persona_id=p["id"], cursos=list(suyos.values()), bloqueado=p["estado"] != "activo", pila=p["nombres"])
    for e in cob.consultar("SELECT razon_social, email_facturacion e, telefono, created_at FROM empresas WHERE COALESCE(email_facturacion,'')<>''"):
        sumar(e["e"], e["razon_social"], "empresas", celular=e["telefono"], desde=e["created_at"])
    for x in cob.consultar("SELECT email, created_at FROM subscriptions"):
        sumar(x["email"], "", "suscriptores", autoriza=True, desde=x["created_at"])
    for x in cob.consultar("SELECT name, email, phone, created_at FROM contact_messages ORDER BY id DESC"):
        sumar(x["email"], x["name"], "contactos", celular=x["phone"], desde=x["created_at"])
    for x in cob.consultar("SELECT * FROM interesados"):
        f = sumar(x["email"], x["nombre"], "interesados", autoriza=x["autoriza"], celular=x["celular"], desde=x["created_at"])
        f["origen"] = x["origen"]
    bajas = {b["email"].lower(): b["motivo"] for b in cob.consultar("SELECT * FROM correo_bajas")}
    for f in gente.values():
        f["baja"] = bajas.get(f["email"])
    return sorted(gente.values(), key=lambda f: f["desde"] or "", reverse=True)


def agregar_interesados(lineas, origen, autoriza, quien):
    """Una persona por línea: «correo» o «nombre, correo, celular». Quien ya está en el público no se agrega otra vez."""
    origen = texto(origen)
    if not origen:
        raise DatoInvalido("origen", "Indica de dónde salieron, por ejemplo: charla de marzo.")
    conocidos, nuevos, repetidos, malas = {f["email"] for f in publico()}, [], 0, []
    for linea in str(lineas or "").splitlines()[:2000]:
        partes = [x.strip() for x in re.split(r"[,;\t]", linea) if x.strip()]
        if not partes:
            continue
        email = next((x.strip("<>").lower() for x in partes if "@" in x), "")
        try:
            email = validar_email(email)
        except DatoInvalido:
            malas.append(linea.strip()[:80])
            continue
        if email in conocidos:
            repetidos += 1
            continue
        conocidos.add(email)
        resto = [x for x in partes if "@" not in x]
        celular = next((x for x in resto if re.fullmatch(r"\+?[\d\s-]{7,16}", x)), None)
        nuevos.append((email, texto(" ".join(x for x in resto if x != celular)), celular, origen, int(bool(autoriza)), quien, ahora()))
    if not nuevos and not repetidos:
        raise DatoInvalido("lineas", "No encontramos ningún correo válido.")
    with cob.transaccion() as conn:
        conn.executemany("INSERT INTO interesados (email, nombre, celular, origen, autoriza, quien, created_at) VALUES (?,?,?,?,?,?,?)", nuevos)
        cob.anotar(conn, quien, "Interesados agregados", f"{len(nuevos)}, {origen}")
    return {"nuevos": len(nuevos), "repetidos": repetidos, "malas": malas[:10]}


def quitar(email, quien):
    """Quita a un interesado o suscriptor. Un alumno, una empresa o quien escribió se gestiona en su sección."""
    email = validar_email(email)
    with cob.transaccion() as conn:
        n = conn.execute("DELETE FROM interesados WHERE email=?", (email,)).rowcount + conn.execute("DELETE FROM subscriptions WHERE lower(email)=?", (email,)).rowcount
        if not n:
            raise DatoInvalido("", "Esa persona no está en una lista que se pueda quitar aquí.")
        cob.anotar(conn, quien, "Quitado del público", email)


# ── Mensajes ─────────────────────────────────────────────────────────────────

def _fecha(iso):
    meses = "enero febrero marzo abril mayo junio julio agosto setiembre octubre noviembre diciembre".split()
    return f"{int(iso[8:10])} de {meses[int(iso[5:7]) - 1]}"


def _dia(epoca):
    return _fecha((datetime.utcfromtimestamp(epoca) - timedelta(hours=5)).isoformat())  # hora de Perú


def validar_texto(m, permitidas):
    for campo, nombre in (("asunto", "el asunto"), ("titulo", "el título"), ("cuerpo", "el mensaje")):
        if not str(m.get(campo) or "").strip():
            raise DatoInvalido(campo, f"Escribe {nombre}.")
    for campo in _CAMPOS:
        valor = str(m.get(campo) or "")
        if "[COMPLETAR" in valor.upper():
            raise DatoInvalido(campo, "Falta reemplazar un texto marcado con [COMPLETAR].")
        otras = set(re.findall(r"\{\{\s*(.*?)\s*\}\}", valor)) - permitidas
        if otras or "{{" in re.sub(r"\{\{\s*\w+\s*\}\}", "", valor):
            raise DatoInvalido(campo, f"No existe {{{{{', '.join(sorted(otras)) or '…'}}}}}. Puedes usar {', '.join('{{%s}}' % v for v in sorted(permitidas))}.")
    if m.get("boton") and not m.get("enlace"):
        raise DatoInvalido("enlace", "Escribe a dónde lleva el botón.")
    if m.get("enlace") and not re.match(r"^(https://|/)\S+$", m["enlace"]):
        raise DatoInvalido("enlace", "El enlace debe empezar con https://.")
    if m.get("imagen") and not str(m["imagen"]).startswith("https://"):
        raise DatoInvalido("imagen", "La imagen debe tener una dirección https://.")


def _llenar(plantilla, datos):
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(datos.get(m.group(1)) or ""), str(plantilla or ""))


def mensaje(m, para, datos, baja="", recuadros=(), ficha=()):
    """El correo listo. Sin nombre, «{{nombre}}, …» empieza bien igual."""
    def ll(valor):
        t = _llenar(valor, datos).strip()
        if not datos.get("nombre"):
            t = re.sub(r"^(Hola)?[\s,]+", lambda x: "Hola. " if x.group(1) else "", t)
            t = t[:1].upper() + t[1:]
        return t

    enlace = m.get("enlace") or ""
    return correo.armar(
        para, ll(m["asunto"]), ll(m["titulo"]), re.split(r"\n\s*\n", ll(m["cuerpo"])), m.get("boton") or "", f"{correo.SITIO}{enlace}" if enlace.startswith("/") else enlace,
        imagen=m.get("imagen") or "", motivo=MOTIVO_CAMPANA if baja else "", baja=baja, recuadros=recuadros, datos=ficha)


def _firma(envio_id):
    clave = (os.environ.get("SECRET_KEY") or "desarrollo").encode()
    return f"{envio_id}-{hmac.new(clave, f'baja:{envio_id}'.encode(), hashlib.sha256).hexdigest()[:32]}"


def cambiar_baja(codigo, volver=False):
    """El enlace del correo identifica el envío, no muestra el correo de nadie."""
    envio_id = str(codigo or "").split("-")[0]
    if not envio_id.isdigit() or not hmac.compare_digest(_firma(int(envio_id)), str(codigo)):
        raise DatoInvalido("", "Este enlace no es válido. Escríbenos y te quitamos de la lista.")
    filas = cob.consultar("SELECT email FROM envios WHERE id=?", (int(envio_id),))
    if not filas:
        raise DatoInvalido("", "Este enlace ya no es válido. Escríbenos y te quitamos de la lista.")
    email = filas[0]["email"]
    with cob.transaccion() as conn:
        if volver:
            conn.execute("DELETE FROM correo_bajas WHERE email=? AND motivo='baja'", (email,))
        else:
            conn.execute("INSERT OR IGNORE INTO correo_bajas (email, motivo, created_at) VALUES (?,'baja',?)", (email, ahora()))
        conn.execute("UPDATE personas SET acepta_comunicaciones=?, acepta_comunicaciones_at=? WHERE email=?", (int(volver), ahora(), email))


# ── Campañas ─────────────────────────────────────────────────────────────────

def _audiencia(valor):
    a = valor if isinstance(valor, dict) else {}
    enteros = lambda xs: [int(x) for x in xs or [] if str(x).isdigit()]  # noqa: E731
    return {"grupos": [x for x in a.get("grupos") or [] if x in GRUPOS], "cursos": enteros(a.get("cursos")), "sin_autorizar": bool(a.get("sin_autorizar"))}


def destinatarios(audiencia, curso_id=None):
    """(a quiénes llega, cuántos quedan fuera y por qué). Nadie aparece dos veces."""
    a, van, fuera = _audiencia(audiencia), [], {"bajas": 0, "ya_lo_tienen": 0, "sin_autorizar": 0}
    for f in publico():
        suyos = {c["id"] for c in f["cursos"]}
        if f["bloqueado"] or not (set(f["de"]) & set(a["grupos"]) or suyos & set(a["cursos"])):
            continue
        if f["baja"]:
            fuera["bajas"] += 1
        elif curso_id and curso_id in suyos:
            fuera["ya_lo_tienen"] += 1
        elif not f["autoriza"] and not a["sin_autorizar"]:
            fuera["sin_autorizar"] += 1
        else:
            van.append(f)
    return van, fuera


def cupo():
    """Cuántos correos de campaña caben todavía en 24 horas."""
    n = cob.consultar("SELECT COUNT(*) n FROM correos WHERE enviado=1 AND created_at > ?", ((datetime.utcnow() - timedelta(days=1)).isoformat(),))[0]["n"]
    return max(LIMITE_DIARIO - RESERVA - n, 0)


def _campana(campana_id):
    filas = cob.consultar("SELECT * FROM campanas WHERE id=?", (campana_id,))
    if not filas:
        raise DatoInvalido("", "Esa campaña no existe.")
    c = filas[0]
    c["audiencia"] = json.loads(c["audiencia"])
    if c["estado"] == "enviando" and (c["latido"] or 0) < time.time() - SIN_LATIDO:
        c.update(estado="interrumpida", detalle="Se detuvo antes de terminar. Puedes continuar: nadie lo recibirá dos veces.")
    return c


def ver_campanas():
    cuentas = {}
    for f in cob.consultar("SELECT campana_id c, estado, COUNT(*) n FROM envios WHERE campana_id IS NOT NULL GROUP BY 1, 2"):
        cuentas.setdefault(f["c"], {})[f["estado"]] = f["n"]
    return [{**_campana(f["id"]), "conteo": cuentas.get(f["id"], {})} for f in cob.consultar("SELECT id FROM campanas ORDER BY id DESC")]


def guardar_campana(datos, quien, campana_id=None):
    m = {c: str(datos.get(c) or "").strip() for c in (*_CAMPOS, "imagen")}
    m["asunto"], m["titulo"], m["cuerpo"] = texto(m["asunto"], 150), texto(m["titulo"], 150), m["cuerpo"][:6000]
    if not m["asunto"]:
        raise DatoInvalido("asunto", "Escribe el asunto.")
    curso = int(datos["curso_id"]) if str(datos.get("curso_id") or "").isdigit() else None
    valores = (*[m[c] for c in (*_CAMPOS, "imagen")], curso, json.dumps(_audiencia(datos.get("audiencia"))), ahora())
    with cob.transaccion() as conn:
        if campana_id:
            if not conn.execute("UPDATE campanas SET asunto=?, titulo=?, cuerpo=?, boton=?, enlace=?, imagen=?, curso_id=?, audiencia=?, updated_at=? WHERE id=? AND estado='borrador'",
                                (*valores, campana_id)).rowcount:
                raise DatoInvalido("", "Esa campaña ya empezó a enviarse y no se puede cambiar.")
            return campana_id
        return conn.execute("INSERT INTO campanas (asunto, titulo, cuerpo, boton, enlace, imagen, curso_id, audiencia, updated_at, created_at, quien) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (*valores, ahora(), quien)).lastrowid


def borrar_campana(campana_id):
    with cob.transaccion() as conn:
        if not conn.execute("DELETE FROM campanas WHERE id=? AND estado='borrador'", (campana_id,)).rowcount:
            raise DatoInvalido("", "Solo se borra un borrador. Lo enviado queda en el historial.")


def _pila(f):
    """Su nombre de pila. De una empresa o de un correo suelto no se inventa uno."""
    return correo.nombre_propio((f.get("pila") or ("" if "empresas" in f["de"] else f["nombre"])).strip().split(" ")[0])


def revisar_campana(campana_id):
    """Lo que se aprueba antes de enviar: a quiénes llega, quiénes no y cómo se ve con datos reales."""
    c = _campana(campana_id)
    van, fuera = destinatarios(c["audiencia"], c["curso_id"])
    ejemplo = {"nombre": _pila(van[0]) if van else "Ana"}
    return {"total": len(van), "fuera": fuera, "cupo": cupo(), "lista": [{"email": f["email"], "nombre": f["nombre"]} for f in van],
            "asunto": _llenar(c["asunto"], ejemplo), "html": correo.html_de(mensaje(c, "vista@previa.pe", ejemplo, baja=f"{correo.SITIO}/baja.html"))}


def probar_campana(campana_id, para):
    c = _campana(campana_id)
    validar_texto(c, {"nombre"})
    persona = cob.consultar("SELECT nombres FROM personas WHERE email=?", (para,))
    msg = mensaje(c, validar_email(para), {"nombre": correo.nombre_propio(persona[0]["nombres"].split(" ")[0]) if persona else ""}, baja=f"{correo.SITIO}/baja.html")
    msg.replace_header("Subject", f"[Prueba] {msg['Subject']}")
    if not correo.enviar(msg):
        raise DatoInvalido("", "El envío de correos está apagado en el servidor.")


def empezar_campana(campana_id, total, quien):
    """Empieza, o continúa si quedó a medias. `total` es lo que la persona vio y aprobó: si cambió, se vuelve a mostrar."""
    c = _campana(campana_id)
    if not correo.activo():
        raise DatoInvalido("", "El envío de correos está apagado en el servidor.")
    if c["estado"] not in ("borrador", "pausada", "interrumpida"):
        raise DatoInvalido("", "Esa campaña ya se está enviando o ya terminó.")
    van = []
    if c["estado"] == "borrador":
        validar_texto(c, {"nombre"})
        van, _ = destinatarios(c["audiencia"], c["curso_id"])
        if not van:
            raise DatoInvalido("", "No hay a quién enviarla. Revisa los destinatarios.")
        if len(van) != total:
            raise DatoInvalido("", f"La lista cambió: ahora son {len(van)}. Revísala otra vez antes de enviar.")
    with cob.transaccion() as conn:
        # Solo uno la empieza, aunque dos personas pulsen a la vez
        if not conn.execute("UPDATE campanas SET estado='enviando', detalle=NULL, latido=?, quien=? WHERE id=? AND (estado IN ('borrador','pausada') OR (estado='enviando' AND latido<?))",
                            (int(time.time()), quien, campana_id, int(time.time()) - SIN_LATIDO)).rowcount:
            raise DatoInvalido("", "Esa campaña ya se está enviando.")
        conn.executemany("INSERT OR IGNORE INTO envios (campana_id, persona_id, email, nombre, datos, estado, quien, created_at) VALUES (?,?,?,?,?,'pendiente',?,?)",
                         [(campana_id, f["persona_id"], f["email"], f["nombre"], json.dumps({"nombre": _pila(f)}), quien, ahora()) for f in van])
        # Quedaron a medio salir: no se sabe si llegaron, así que no se repiten
        conn.execute("UPDATE envios SET estado='error', error='Se interrumpió al enviarlo; no se repite' WHERE campana_id=? AND estado='enviando'", (campana_id,))
        cob.anotar(conn, quien, "Campaña enviada" if van else "Campaña continuada", c["asunto"])
    ecosistema.en_segundo_plano(enviar_campana, campana_id)


def _siguiente(campana_id):
    """Reserva un envío. Dos procesos nunca toman el mismo."""
    with cob.transaccion() as conn:
        f = conn.execute("SELECT * FROM envios WHERE campana_id=? AND estado='pendiente' ORDER BY id LIMIT 1", (campana_id,)).fetchone()
        if f:
            conn.execute("UPDATE envios SET estado='enviando' WHERE id=?", (f["id"],))
            conn.execute("UPDATE campanas SET latido=? WHERE id=?", (int(time.time()), campana_id))
        return dict(f) if f else None


def _cerrar(envio_id, estado, error=None):
    with cob.transaccion() as conn:
        conn.execute("UPDATE envios SET estado=?, error=?, enviado_at=? WHERE id=?", (estado, error, ahora() if estado == "enviado" else None, envio_id))


def _despachar(envio_id, email, msg):
    """True si salió. False si falló el servidor; un correo que no existe se da de baja y no cuenta como falla."""
    try:
        if not correo.enviar(msg):
            _cerrar(envio_id, "pendiente")
            return False
        _cerrar(envio_id, "enviado")
        return True
    except smtplib.SMTPRecipientsRefused as exc:
        codigo = next(iter(exc.recipients.values()), (0, b""))[0]
        if 500 <= codigo < 600:
            with cob.transaccion() as conn:
                conn.execute("INSERT OR IGNORE INTO correo_bajas (email, motivo, created_at) VALUES (?,'rebote',?)", (email, ahora()))
        _cerrar(envio_id, "error", "El correo no existe o rechaza mensajes")
        return True
    except Exception as exc:  # pylint: disable=broad-except
        log.error("Envío %s: %s", envio_id, exc)
        _cerrar(envio_id, "error", "El servidor de correo no lo aceptó")
        return False


def enviar_campana(campana_id):
    c, fallas, detalle = _campana(campana_id), 0, None
    while True:
        if not cupo():
            detalle = f"Se alcanzó el límite de {LIMITE_DIARIO} correos en 24 horas. Continúa mañana."
        elif fallas >= 3:
            detalle = "El servidor de correo falló tres veces seguidas. Revisa Salud antes de continuar."
        e = None if detalle else _siguiente(campana_id)
        if not e:
            break
        if cob.consultar("SELECT 1 FROM correo_bajas WHERE email=?", (e["email"],)):
            _cerrar(e["id"], "omitido", "Pidió no recibir novedades")
            continue
        firma = _firma(e["id"])
        msg = mensaje(c, e["email"], json.loads(e["datos"]), baja=f"{correo.SITIO}/baja.html#{firma}")
        msg["List-Unsubscribe"] = f"<{correo.SITIO}/api/baja?t={firma}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        fallas = 0 if _despachar(e["id"], e["email"], msg) else fallas + 1
    with cob.transaccion() as conn:
        conn.execute("UPDATE campanas SET estado=?, detalle=?, enviada_at=? WHERE id=?", ("pausada" if detalle else "enviada", detalle, None if detalle else ahora(), campana_id))


# ── Avisos ───────────────────────────────────────────────────────────────────

def candidatos(clave, dias):
    """{ref: datos} de quienes hoy cumplen la condición. Ventanas cortas: encender un aviso no escribe a alumnos antiguos."""
    hoy, momento, res = cob.hoy(), int(time.time()), {}
    if clave == "pago_pendiente":
        limite = (datetime.utcnow() - timedelta(days=dias)).isoformat()
        viejo = (datetime.utcnow() - timedelta(days=45)).isoformat()
        for o in cob.cobranzas():
            # Si su pago está por verificar o ya tiene acceso, no se le cobra: lo revisa una persona
            if o["estado"] in ("debe", "vencido", "parcial") and viejo < o["created_at"] < limite and not o["matriculado"]:
                res[f"pedido:{o['id']}"] = {"persona_id": o["persona_id"], "curso": o["curso"], "monto": f"S/ {o['saldo'] / 100:,.2f}", "pedido": f"ORD-{o['id']:04d}"}
        return res
    filas = cob.consultar(
        "SELECT m.*, c.title, c.inicia_el, p.id persona_id FROM moodle_matriculas m JOIN personas p ON p.moodle_user_id=m.moodle_user_id "
        "JOIN courses c ON c.moodle_course_id=m.moodle_course_id JOIN moodle_lecturas l ON l.moodle_user_id=m.moodle_user_id WHERE m.activa=1 AND l.admin=0")
    for m in filas:
        ref = f"{m['moodle_course_id']}:{m['moodle_user_id']}:{m['fin']}"
        vigente, fecha = ecosistema.vigente(m, momento), _dia(m["fin"]) if m["fin"] else ""
        if clave == "curso_empieza":
            limite = (datetime.fromisoformat(hoy) + timedelta(days=dias)).date().isoformat()
            si, fecha = bool(m["inicia_el"]) and vigente and hoy < m["inicia_el"] <= limite, _fecha(m["inicia_el"]) if m["inicia_el"] else ""
            ref = f"{ref}:{m['inicia_el']}"
        elif clave == "no_entro":
            ya = not m["inicia_el"] or m["inicia_el"] <= hoy
            si = vigente and ya and m["fin"] and not m["ultimo_acceso"] and momento - (dias + 14) * DIA < m["inicio"] < momento - dias * DIA
        elif clave == "acceso_termina":
            si = vigente and momento < m["fin"] <= momento + dias * DIA
        else:
            si = m["fin"] and momento - (dias + 7) * DIA < m["fin"] <= momento - dias * DIA
        if si:
            res[ref] = {"persona_id": m["persona_id"], "curso": m["title"], "fecha": fecha}
    return res


def _quitar_ya_avisados(clave, hallados):
    """Una vez por motivo. El de cobro puede repetirse a los 7 días, hasta tres veces."""
    previos = {}
    for e in cob.consultar("SELECT ref, created_at, enviado_at, estado FROM envios WHERE aviso=?", (clave,)):
        previos.setdefault(e["ref"].split("#")[0], []).append(e)
    nuevos, limite = {}, (datetime.utcnow() - timedelta(days=7)).isoformat()
    for ref, x in hallados.items():
        suyos = previos.get(ref, [])
        if not suyos:
            nuevos[ref] = x
        elif clave == "pago_pendiente" and len(suyos) < 3 and all(e["estado"] != "por_aprobar" and (e["enviado_at"] or e["created_at"]) < limite for e in suyos):
            nuevos[f"{ref}#{len(suyos) + 1}"] = x
    return nuevos


def preparar_avisos():
    """La revisión diaria. Devuelve cuántos salieron y cuántos quedaron por aprobar."""
    if ecosistema.ingreso_unico():
        ecosistema.refrescar([f["u"] for f in cob.consultar("SELECT moodle_user_id u FROM personas WHERE moodle_user_id IS NOT NULL")], 900)
    cuenta = {"enviados": 0, "por_aprobar": 0}
    for a in cob.consultar("SELECT * FROM avisos WHERE activo=1"):
        for ref, x in _quitar_ya_avisados(a["clave"], candidatos(a["clave"], a["dias"])).items():
            p = cob.consultar("SELECT email, nombres, apellidos, estado FROM personas WHERE id=?", (x["persona_id"],))[0]
            if p["estado"] != "activo":
                continue
            estado = "por_aprobar" if AVISOS[a["clave"]]["aprobar"] else "pendiente"
            datos = {**x, "nombre": correo.nombre_propio(p["nombres"].split(" ")[0])}
            with cob.transaccion() as conn:
                n = conn.execute("INSERT OR IGNORE INTO envios (aviso, ref, persona_id, email, nombre, datos, estado, created_at) VALUES (?,?,?,?,?,?,?,?)",
                                 (a["clave"], ref, x["persona_id"], p["email"], f"{p['nombres']} {p['apellidos']}".strip(), json.dumps(datos), estado, ahora())).rowcount
            cuenta["por_aprobar"] += n if estado == "por_aprobar" else 0
        for e in cob.consultar("SELECT id FROM envios WHERE aviso=? AND estado='pendiente'", (a["clave"],)):
            cuenta["enviados"] += enviar_aviso(e["id"], "automático") == "enviado"
    return cuenta


def _mensaje_aviso(a, e, baja=""):
    d = json.loads(e["datos"])
    cobro = a["clave"] == "pago_pendiente"
    return mensaje(a, e["email"], d, baja=baja, recuadros=correo.medios_para_pagar() if cobro else (),
                   ficha=[("Curso", d["curso"]), ("Por pagar", d.get("monto")), ("Pedido", d.get("pedido"))] if cobro else ())


def enviar_aviso(envio_id, quien):
    """Vuelve a comprobar el motivo justo antes de salir: quien pagó o ya entró en el camino no recibe nada."""
    with cob.transaccion() as conn:
        e = conn.execute("SELECT * FROM envios WHERE id=? AND aviso IS NOT NULL", (envio_id,)).fetchone()
        if not e or not conn.execute("UPDATE envios SET estado='enviando', quien=? WHERE id=? AND estado IN ('pendiente','por_aprobar')", (quien, envio_id)).rowcount:
            return "ya_atendido"
        e = dict(e)
    a = cob.consultar("SELECT * FROM avisos WHERE clave=?", (e["aviso"],))[0]
    vigente = candidatos(a["clave"], a["dias"]).get(e["ref"].split("#")[0])
    if not vigente:
        _cerrar(envio_id, "omitido", "Ya no hacía falta")
        return "omitido"
    promocional = AVISOS[a["clave"]].get("promocional")
    bajas = cob.consultar("SELECT motivo FROM correo_bajas WHERE email=?", (e["email"],))
    if bajas and (promocional or bajas[0]["motivo"] == "rebote"):
        _cerrar(envio_id, "omitido", "Su correo no recibe mensajes" if bajas[0]["motivo"] == "rebote" else "Pidió no recibir novedades")
        return "omitido"
    e["datos"] = json.dumps({**json.loads(e["datos"]), **vigente})  # el saldo de hoy, no el de ayer
    baja = f"{correo.SITIO}/baja.html#{_firma(envio_id)}" if promocional else ""
    _despachar(envio_id, e["email"], _mensaje_aviso(a, e, baja))
    return cob.consultar("SELECT estado FROM envios WHERE id=?", (envio_id,))[0]["estado"]


def ver_avisos():
    avisos = []
    for a in cob.consultar("SELECT * FROM avisos"):
        fijo = AVISOS.get(a["clave"])
        if fijo:
            hoy = _quitar_ya_avisados(a["clave"], candidatos(a["clave"], a["dias"]))
            avisos.append({**a, **{k: fijo[k] for k in ("nombre", "cuando", "aprobar")}, "cumplen": len(hoy)})
    orden = list(AVISOS)
    cola = []
    for e in cob.consultar("SELECT * FROM envios WHERE estado='por_aprobar' ORDER BY id"):
        a = next(x for x in avisos if x["clave"] == e["aviso"])
        msg = _mensaje_aviso(a, e)
        cola.append({"id": e["id"], "nombre": e["nombre"], "email": e["email"], "persona_id": e["persona_id"], "aviso": a["nombre"], "asunto": msg["Subject"],
                     "html": correo.html_de(msg), "datos": json.loads(e["datos"]), "created_at": e["created_at"]})
    return {"avisos": sorted(avisos, key=lambda a: orden.index(a["clave"])), "cola": cola}


def _ejemplo(clave, m):
    """Datos reales de alguien que hoy cumple la condición; si no hay nadie, unos de muestra."""
    hallados = candidatos(clave, m["dias"])
    x = next(iter(hallados.values()), None)
    if x:
        x = {**x, "nombre": correo.nombre_propio(cob.consultar("SELECT nombres FROM personas WHERE id=?", (x["persona_id"],))[0]["nombres"].split(" ")[0])}
    else:
        curso = cob.consultar("SELECT title FROM courses WHERE is_published=1 ORDER BY id DESC LIMIT 1")
        x = {"nombre": "Ana", "curso": curso[0]["title"] if curso else "tu curso", "fecha": _fecha(cob.hoy()), "monto": "S/ 290.00", "pedido": "ORD-0000"}
    return x, bool(hallados)


def _limpio(clave, datos):
    if clave not in AVISOS:
        raise DatoInvalido("", "Ese aviso no existe.")
    m = {"asunto": texto(datos.get("asunto"), 150), "titulo": texto(datos.get("titulo"), 150), "cuerpo": str(datos.get("cuerpo") or "").strip()[:4000],
         "boton": texto(datos.get("boton"), 60), "enlace": AVISOS[clave]["enlace"], "clave": clave}
    m["dias"] = int(datos["dias"]) if str(datos.get("dias") or "").isdigit() else 0
    if not 1 <= m["dias"] <= 60:
        raise DatoInvalido("dias", "Elige entre 1 y 60 días.")
    validar_texto(m, VARIABLES - ({"fecha"} if clave == "pago_pendiente" else {"monto"}))
    return m


def previa_aviso(clave, datos, para=""):
    m = _limpio(clave, datos)
    x, real = _ejemplo(clave, m)
    msg = _mensaje_aviso(m, {"email": para or "vista@previa.pe", "datos": json.dumps(x)}, f"{correo.SITIO}/baja.html" if AVISOS[clave].get("promocional") else "")
    if para:
        msg.replace_header("Subject", f"[Prueba] {msg['Subject']}")
        if not correo.enviar(msg):
            raise DatoInvalido("", "El envío de correos está apagado en el servidor.")
    return {"asunto": msg["Subject"], "html": correo.html_de(msg), "real": real}


def guardar_aviso(clave, datos, quien):
    m, activo = _limpio(clave, datos), int(bool(datos.get("activo")))
    with cob.transaccion() as conn:
        antes = conn.execute("SELECT activo FROM avisos WHERE clave=?", (clave,)).fetchone()["activo"]
        conn.execute("UPDATE avisos SET activo=?, dias=?, asunto=?, titulo=?, cuerpo=?, boton=?, editado_at=?, editado_por=? WHERE clave=?",
                     (activo, m["dias"], m["asunto"], m["titulo"], m["cuerpo"], m["boton"], ahora(), quien, clave))
        if not activo:  # lo que esperaba no sale al volver a encenderlo
            conn.execute("UPDATE envios SET estado='omitido', error='El aviso se apagó' WHERE aviso=? AND estado IN ('pendiente','por_aprobar')", (clave,))
        if antes != activo:
            cob.anotar(conn, quien, "Aviso encendido" if activo else "Aviso apagado", AVISOS[clave]["nombre"])


def resolver_cola(ids, aprobar, quien):
    """Aprueba o descarta uno por uno lo que se marcó."""
    ids = [int(x) for x in ids or [] if str(x).isdigit()][:50]
    if not ids:
        raise DatoInvalido("", "Marca al menos uno.")
    if not aprobar:
        with cob.transaccion() as conn:
            conn.executemany("UPDATE envios SET estado='omitido', error='Descartado', quien=? WHERE id=? AND estado='por_aprobar'", [(quien, x) for x in ids])
            cob.anotar(conn, quien, "Recordatorios descartados", str(len(ids)))
        return {"descartados": len(ids)}
    if not correo.activo():
        raise DatoInvalido("", "El envío de correos está apagado en el servidor.")
    with cob.transaccion() as conn:
        cob.anotar(conn, quien, "Recordatorios aprobados", str(len(ids)))

    def tarea():
        for x in ids:
            enviar_aviso(x, quien)

    ecosistema.en_segundo_plano(tarea)
    return {"enviando": len(ids)}


# ── Mensajes de contacto ─────────────────────────────────────────────────────

def mensajes():
    respuestas = {}
    for r in cob.consultar("SELECT * FROM respuestas ORDER BY id"):
        respuestas.setdefault(r["mensaje_id"], []).append(r)
    return [{**m, "respuestas": respuestas.get(m["id"], [])} for m in cob.consultar(
        "SELECT m.id, m.name, m.email, m.phone, m.subject, m.message, m.status, m.created_at, p.id persona_id FROM contact_messages m LEFT JOIN personas p ON p.email=m.email ORDER BY m.id DESC LIMIT 500")]


def responder(mensaje_id, respuesta, quien):
    filas = cob.consultar("SELECT * FROM contact_messages WHERE id=?", (mensaje_id,))
    respuesta = str(respuesta or "").strip()[:4000]
    if not filas:
        raise DatoInvalido("", "Ese mensaje ya no existe.")
    if not respuesta:
        raise DatoInvalido("texto", "Escribe tu respuesta.")
    m = filas[0]
    nombre = texto(m["name"]).split(" ")[0]
    msg = correo.armar(m["email"], f"Respuesta a tu consulta{': ' + texto(m['subject'], 100) if m['subject'] else ''}", f"Hola, {correo.nombre_propio(nombre)}", re.split(r"\n\s*\n", respuesta),
                       datos=[("Nos escribiste", texto(m["message"], 400))], responder_a=correo._contacto()[1])
    if not correo.enviar(msg):
        raise DatoInvalido("", "El envío de correos está apagado en el servidor.")
    with cob.transaccion() as conn:
        conn.execute("INSERT INTO respuestas (mensaje_id, texto, quien, created_at) VALUES (?,?,?,?)", (mensaje_id, respuesta, quien, ahora()))
        conn.execute("UPDATE contact_messages SET status='atendido' WHERE id=?", (mensaje_id,))


def atender(mensaje_id, si):
    with cob.transaccion() as conn:
        conn.execute("UPDATE contact_messages SET status=? WHERE id=?", ("atendido" if si else "new", mensaje_id))


# ── Rutas ────────────────────────────────────────────────────────────────────

def registrar(app, ruta, quien, datos):
    from flask import jsonify, request

    def _mi_correo():
        try:
            return validar_email(quien())
        except DatoInvalido as exc:
            raise DatoInvalido("", "Tu usuario del panel no es un correo, así que no hay a dónde enviar la prueba.") from exc

    @ruta("/publico")
    def ver_publico():
        return jsonify(gente=publico(), grupos=GRUPOS, cursos=cob.consultar("SELECT id, title AS titulo FROM courses ORDER BY id DESC"))

    @ruta("/publico", "POST")
    def sumar_publico():
        d = datos()
        return jsonify(agregar_interesados(d.get("lineas"), d.get("origen"), d.get("autoriza"), quien())), 201

    @ruta("/publico/quitar", "POST")
    def quitar_publico():
        quitar(datos().get("email"), quien())
        return jsonify(ok=True)

    @ruta("/campanas")
    def lista_campanas():
        return jsonify(
            campanas=ver_campanas(), grupos=GRUPOS, cupo=cupo(),
            cursos=cob.consultar("SELECT id, title AS titulo, subtitle AS resumen, slug, image_url AS imagen, price AS precio, duration AS duracion, inicia_el, is_published AS publicado FROM courses ORDER BY id DESC"),
            publicaciones=cob.consultar("SELECT id, title AS titulo, excerpt AS resumen, slug, hero_image_url AS imagen FROM publications WHERE active=1 ORDER BY id DESC LIMIT 50"))

    @ruta("/campanas", "POST")
    def nueva_campana():
        return jsonify(id=guardar_campana(datos(), quien())), 201

    @ruta("/campanas/<int:cid>", "PUT")
    def cambiar_campana(cid):
        return jsonify(id=guardar_campana(datos(), quien(), cid))

    @ruta("/campanas/<int:cid>", "DELETE")
    def borrar_la_campana(cid):
        borrar_campana(cid)
        return jsonify(ok=True)

    @ruta("/campanas/<int:cid>/revisar")
    def revisar(cid):
        return jsonify(revisar_campana(cid))

    @ruta("/campanas/<int:cid>/prueba", "POST")
    def probar(cid):
        probar_campana(cid, _mi_correo())
        return jsonify(para=_mi_correo())

    @ruta("/campanas/<int:cid>/enviar", "POST")
    def enviar_la_campana(cid):
        empezar_campana(cid, datos().get("total"), quien())
        return jsonify(ok=True), 202

    @ruta("/campanas/<int:cid>/envios")
    def envios_de(cid):
        return jsonify(cob.consultar("SELECT email, nombre, estado, error, enviado_at FROM envios WHERE campana_id=? ORDER BY id", (cid,)))

    @ruta("/avisos")
    def avisos():
        return jsonify(ver_avisos())

    @ruta("/avisos/<clave>", "PUT")
    def cambiar_aviso(clave):
        guardar_aviso(clave, datos(), quien())
        return jsonify(ok=True)

    @ruta("/avisos/<clave>/previa", "POST")
    def previa_de_aviso(clave):
        d = datos()
        return jsonify(previa_aviso(clave, d, _mi_correo() if d.get("enviarme") else ""))

    @ruta("/avisos/cola", "POST")
    def cola():
        d = datos()
        return jsonify(resolver_cola(d.get("ids"), bool(d.get("aprobar")), quien()))

    @ruta("/mensajes")
    def ver_mensajes():
        return jsonify(mensajes())

    @ruta("/mensajes/<int:mid>/responder", "POST")
    def contestar(mid):
        responder(mid, datos().get("texto"), quien())
        return jsonify(ok=True), 201

    @ruta("/mensajes/<int:mid>/atendido", "PUT")
    def atendido(mid):
        atender(mid, bool(datos().get("atendido")))
        return jsonify(ok=True)

    @app.route("/api/baja", methods=["POST"])
    def baja():
        d = datos()
        try:
            cambiar_baja(request.args.get("t") or d.get("t"), bool(d.get("volver")))
        except DatoInvalido as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(ok=True)


if __name__ == "__main__":  # la tarea diaria del servidor
    from db import ensure_db

    logging.basicConfig(level=logging.INFO)
    ensure_db()
    log.info("Avisos: %s", preparar_avisos())
