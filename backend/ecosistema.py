"""Lo que une la web, el panel y el Moodle.

- El Moodle es la fuente de las matrículas: fechas, último acceso y avance se leen de su plugin
  (auth/akatdemy/estado.php) y aquí queda una copia, que se sigue mostrando si el Moodle no responde.
- La web es la fuente de los datos de la persona: nombre, correo y bloqueo se llevan al Moodle.
- Un pedido pagado se matricula solo, una vez.
"""
import logging
import os
import threading
import time
from urllib.parse import urlencode

import requests

import cobranza_db as cob
import cuentas_db as cdb
import moodle_service
from cuentas_db import DatoInvalido, ahora, texto

log = logging.getLogger(__name__)
FRESCO, LOTE, DIA = 300, 100, 86400


def ingreso_unico():
    """El plugin del Moodle ya está instalado y comparte su secreto con la web."""
    return len((os.environ.get("MOODLE_SSO_SECRET") or "").strip()) >= 32


def crear_tablas():
    with cob.transaccion() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS moodle_matriculas (moodle_user_id INTEGER NOT NULL, moodle_course_id INTEGER NOT NULL, titulo TEXT, "
            "inicio INTEGER NOT NULL, fin INTEGER NOT NULL, activa INTEGER NOT NULL, ultimo_acceso INTEGER, avance INTEGER, "
            "PRIMARY KEY (moodle_user_id, moodle_course_id))"
        )
        conn.execute("CREATE TABLE IF NOT EXISTS moodle_lecturas (moodle_user_id INTEGER PRIMARY KEY, leido_at INTEGER NOT NULL, admin INTEGER NOT NULL DEFAULT 0)")
        existentes = {f["name"] for f in conn.execute("PRAGMA table_info(orders)")}
        for columna in ("matricula_estado", "matricula_at", "matricula_error"):
            if columna not in existentes:
                conn.execute(f"ALTER TABLE orders ADD COLUMN {columna} TEXT")


# ── Leer el Moodle ───────────────────────────────────────────────────────────

def leer(usuarios, espera=15):
    """Copia el estado de esos usuarios. Quien ya no existe en el Moodle queda sin matrículas."""
    usuarios = sorted({int(u) for u in usuarios if u})
    for i in range(0, len(usuarios), LOTE):
        lote = usuarios[i:i + LOTE]
        respuesta = _plugin("estado.php", {"usuarios": lote}, espera)
        filas = [(u["id"], c["curso"], texto(c["titulo"], 250), c["inicio"], c["fin"], int(c["activa"]), c["ultimo_acceso"], c["avance"])
                 for u in respuesta["usuarios"] for c in u["cursos"]]
        marcas = ",".join("?" * len(lote))
        with cob.transaccion() as conn:
            conn.execute(f"DELETE FROM moodle_matriculas WHERE moodle_user_id IN ({marcas})", lote)
            conn.executemany("INSERT INTO moodle_matriculas VALUES (?,?,?,?,?,?,?,?)", filas)
            admins = {u["id"] for u in respuesta["usuarios"] if u.get("admin")}
            conn.executemany("INSERT OR REPLACE INTO moodle_lecturas VALUES (?,?,?)", [(u, int(time.time()), int(u in admins)) for u in lote])


def _plugin(archivo, datos, espera):
    r = requests.post(
        f"{moodle_service.MOODLE_BASE_URL}/auth/akatdemy/{archivo}", json=datos, timeout=espera, allow_redirects=False,
        headers={"X-Akatdemy-Secret": os.environ["MOODLE_SSO_SECRET"].strip()},
    )
    if r.status_code != 200:
        raise RuntimeError(f"El Moodle respondió {r.status_code}")
    return r.json()


def ingresar_con_clave_del_moodle(email, clave):
    """Primer ingreso de quien ya era alumno: su contraseña del Moodle le sirve aquí. Devuelve la persona o None."""
    persona = cdb.persona_por_email(email)
    if persona and (persona["password_hash"] or persona["estado"] != "activo"):
        return None
    usuario = _plugin("clave.php", {"email": email, "clave": clave}, 10)["usuario"]
    if not usuario or (persona and persona["moodle_user_id"] not in (None, usuario["id"])):
        return None
    persona_id = persona["id"] if persona else crear_desde_otro_sitio(email, usuario["nombres"], usuario["apellidos"])
    cdb.marcar(persona_id, moodle_user_id=usuario["id"])
    cdb.adoptar_clave(persona_id, clave)
    en_segundo_plano(llevar_persona, persona_id)
    return cdb.persona_por_id(persona_id)


def crear_desde_otro_sitio(email, nombres, apellidos, origen="moodle"):
    # El Moodle guarda «.» cuando no se sabe el apellido
    dudoso = not apellidos.strip(" .") or not nombres.strip(" .")
    persona_id = cdb.crear_persona({"email": email, "nombres": nombres.strip() or ".", "apellidos": apellidos.strip() or "."}, origen)
    if dudoso:
        cdb.marcar(persona_id, nombre_por_revisar=1)
    return persona_id


def importar_alumnos():
    """Da perfil a quien está matriculado en el Moodle y no lo tiene, y une los que ya existen. No envía correos."""
    usuarios = {u["id"]: u for u in moodle_service.all_moodle_users()}
    leer(usuarios)
    matriculados = {f["moodle_user_id"] for f in cob.consultar(
        "SELECT DISTINCT m.moodle_user_id FROM moodle_matriculas m JOIN moodle_lecturas l USING (moodle_user_id) WHERE l.admin=0")}
    resultado = {"nuevos": 0, "unidos": 0, "omitidos": 0}
    for uid in sorted(matriculados & set(usuarios)):
        u = usuarios[uid]
        if cob.consultar("SELECT 1 FROM personas WHERE moodle_user_id=?", (uid,)):
            continue
        persona = cdb.persona_por_email(u["email"])
        try:
            if persona and persona["moodle_user_id"]:
                raise DatoInvalido("", "Su perfil está unido a otro usuario del Moodle.")
            persona_id = persona["id"] if persona else crear_desde_otro_sitio(u["email"], u.get("firstname") or "", u.get("lastname") or "")
        except DatoInvalido as exc:
            log.warning("Usuario %s del Moodle sin perfil: %s", uid, exc)
            resultado["omitidos"] += 1
            continue
        cdb.marcar(persona_id, moodle_user_id=uid)
        resultado["unidos" if persona else "nuevos"] += 1
    return resultado


def refrescar(usuarios, maximo=FRESCO, espera=15):
    """Lee lo que tenga más de `maximo` segundos. False si el Moodle no respondió: vale la copia."""
    usuarios = {u for u in usuarios if u}
    if not usuarios or not ingreso_unico():
        return True
    marcas = ",".join("?" * len(usuarios))
    frescos = {f["moodle_user_id"] for f in cob.consultar(
        f"SELECT moodle_user_id FROM moodle_lecturas WHERE leido_at > ? AND moodle_user_id IN ({marcas})", (time.time() - maximo, *usuarios))}
    try:
        leer(usuarios - frescos, espera)
        return True
    except Exception as exc:  # pylint: disable=broad-except
        log.warning("No se pudo leer el Moodle: %s", exc)
        return False


def vigente(m, momento=None):
    momento = momento or time.time()
    return bool(m["activa"]) and m["inicio"] <= momento and (not m["fin"] or m["fin"] > momento)


def cursos_de(persona, maximo=FRESCO):
    """Cursos de la persona. Con el plugin manda el Moodle; sin él, lo que dicen sus pedidos."""
    pedidos = [o for o in cdb.pedidos_de(persona["id"]) if o["moodle_course_id"]]
    uid = persona["moodle_user_id"]
    leido = False
    if ingreso_unico() and uid:
        refrescar([uid], maximo, espera=5)
        leido = bool(cob.consultar("SELECT 1 FROM moodle_lecturas WHERE moodle_user_id=?", (uid,)))
    if leido:
        filas = cob.consultar(
            "SELECT m.*, c.slug, c.image_url AS imagen, COALESCE(c.title, m.titulo) AS titulo_web, c.is_published "
            "FROM moodle_matriculas m LEFT JOIN courses c ON c.moodle_course_id=m.moodle_course_id WHERE m.moodle_user_id=? "
            "GROUP BY m.moodle_course_id ORDER BY m.inicio DESC", (uid,))
    else:
        filas = {}
        for o in pedidos:
            if o["moodle_enrolled"]:
                inicio = _epoca(o["moodle_enrolled_at"] or o["created_at"])
                # Una compra repetida del mismo curso se muestra una vez, con la matrícula más reciente
                if o["moodle_course_id"] not in filas or inicio > filas[o["moodle_course_id"]]["inicio"]:
                    filas[o["moodle_course_id"]] = {
                        "moodle_course_id": o["moodle_course_id"], "titulo_web": o["titulo"], "imagen": o["course_image"], "slug": o["course_slug"],
                        "inicio": inicio, "fin": inicio + moodle_service.ENROLLMENT_DAYS * DIA, "activa": 1, "ultimo_acceso": None, "avance": None,
                        "is_published": 1}
        filas = list(filas.values())
    return [{
        "curso": m["moodle_course_id"], "titulo": m["titulo_web"], "imagen": m["imagen"], "slug": m["slug"], "url": enlace(m["moodle_course_id"]),
        "renovable": bool(m["slug"] and m["is_published"]), "inicio": m["inicio"], "fin": m["fin"] or None, "vigente": vigente(m),
        "ultimo_acceso": m["ultimo_acceso"], "avance": m["avance"],
    } for m in filas]


def _epoca(iso):
    from datetime import datetime, timezone

    return int(datetime.fromisoformat(iso[:19]).replace(tzinfo=timezone.utc).timestamp())


def enlace(moodle_course_id):
    ruta = f"/course/view.php?id={moodle_course_id}"
    return f"/api/cuenta/moodle?{urlencode({'destino': ruta})}" if ingreso_unico() else moodle_service.MOODLE_BASE_URL + ruta


def curso_para(persona, slug):
    """Qué tiene la persona con un curso publicado: activo, por verificar, vencido o nada."""
    fila = next((c for c in cursos_de(persona) if c["slug"] == slug), None)
    if fila and fila["vigente"]:
        return {"estado": "activo", "url": fila["url"]}
    if any(o["course_slug"] == slug and not o["moodle_enrolled"] and o["matricula_estado"] != "retirado" for o in cdb.pedidos_de(persona["id"])):
        return {"estado": "en_camino"}
    return {"estado": "vencido"} if fila else {"estado": None}


# ── Llevar cambios al Moodle ─────────────────────────────────────────────────

def llevar_persona(persona_id):
    """Una persona, un usuario: lo crea en el Moodle si falta y le lleva nombre, correo y bloqueo.
    Si ya tiene contraseña en la web, el Moodle deja de usar la suya. Si falla, queda anotado y se reintenta."""
    p = cdb.persona_por_id(persona_id)
    if not p:
        return
    cdb.marcar(persona_id, moodle_pendiente=1)
    uid = p["moodle_user_id"]
    if not uid:
        uid = moodle_service.get_or_create_moodle_user(p["email"], p["nombres"], p["apellidos"])[0]
        cdb.marcar(persona_id, moodle_user_id=uid)
    # Un administrador del Moodle no se toca desde aquí: conserva su propia entrada
    if not es_admin(uid):
        moodle_service.update_moodle_user(uid, p["email"], p["nombres"], p["apellidos"], p["estado"] == "bloqueado",
                                          "akatdemy" if ingreso_unico() and p["password_hash"] else None)
    cdb.marcar(persona_id, moodle_pendiente=0)


def cerrar_usuario(persona):
    """Se eliminó el perfil: su usuario del Moodle queda suspendido, y vuelve a activarse si se registra otra vez."""
    if not es_admin(persona["moodle_user_id"]):
        moodle_service.update_moodle_user(persona["moodle_user_id"], persona["email"], persona["nombres"], persona["apellidos"], True)


def es_admin(uid):
    if not ingreso_unico():
        return False
    fila = cob.consultar("SELECT admin FROM moodle_lecturas WHERE moodle_user_id=?", (uid,))
    if not fila:
        leer([uid])
        fila = cob.consultar("SELECT admin FROM moodle_lecturas WHERE moodle_user_id=?", (uid,))
    return bool(fila[0]["admin"])


def reintentar():
    for f in cob.consultar("SELECT id FROM personas WHERE moodle_pendiente=1 ORDER BY id LIMIT 20"):
        try:
            llevar_persona(f["id"])
        except Exception as exc:  # pylint: disable=broad-except
            log.warning("La persona %s sigue pendiente de llevar al Moodle: %s", f["id"], exc)


def en_segundo_plano(tarea, *args):
    def correr():
        try:
            tarea(*args)
        except Exception as exc:  # pylint: disable=broad-except
            log.error("%s%s: %s", tarea.__name__, args, exc)

    threading.Thread(target=correr, daemon=True).start()


def ampliar(persona, moodle_course_id, hasta):
    """Cambia hasta cuándo puede entrar, sin mover el inicio."""
    hasta = cob.fecha_valida(hasta, "hasta")
    if hasta < cob.hoy():
        raise DatoInvalido("hasta", "Elige una fecha desde hoy.")
    curso = next((c for c in cursos_de(persona, 0) if c["curso"] == moodle_course_id), None)
    if not curso or not persona["moodle_user_id"]:
        raise DatoInvalido("", "No está matriculado en ese curso.")
    # Hasta el final de ese día en Lima (UTC-5)
    moodle_service.enroll_user_in_course(persona["moodle_user_id"], moodle_course_id, curso["inicio"], _epoca(f"{hasta}T00:00:00") + DIA + 5 * 3600 - 1)
    refrescar([persona["moodle_user_id"]], 0)


# ── Matrícula de un pedido pagado ────────────────────────────────────────────

def tomar_matricula(order_id):
    """Reserva el pedido: dos avisos a la vez no matriculan ni escriben dos veces al alumno."""
    limite = cob.datetime.now(cob.timezone.utc) - cob.timedelta(minutes=10)
    with cob.transaccion() as conn:
        return bool(conn.execute(
            "UPDATE orders SET matricula_estado='en_curso', matricula_at=?, matricula_error=NULL WHERE id=? AND status='paid' "
            "AND COALESCE(moodle_enrolled,0)=0 AND (COALESCE(matricula_estado,'')<>'en_curso' OR matricula_at < ?)",
            (cob.datetime.now(cob.timezone.utc).isoformat(), order_id, limite.isoformat()),
        ).rowcount)


def cerrar_matricula(order_id, error=None):
    with cob.transaccion() as conn:
        conn.execute("UPDATE orders SET matricula_estado=?, matricula_error=? WHERE id=?",
                     ("error" if error else "hecha", texto(error, 300) or None, order_id))


def retirar(order_id):
    """Desmatricular vale para todos los pedidos de ese curso; no se vuelve a matricular solo."""
    with cob.transaccion() as conn:
        conn.execute(
            "UPDATE orders SET moodle_enrolled=0, matricula_estado='retirado' WHERE moodle_enrolled=1 AND persona_id=(SELECT persona_id FROM orders WHERE id=?) "
            "AND course_id=(SELECT course_id FROM orders WHERE id=?)", (order_id, order_id))


def otro_pedido_del_curso(order_id):
    return bool(cob.consultar(
        "SELECT 1 FROM orders o JOIN orders x ON x.id=? WHERE o.id<>x.id AND o.persona_id=x.persona_id AND o.course_id=x.course_id AND o.moodle_enrolled=1",
        (order_id,)))


# ── Inicio del panel ─────────────────────────────────────────────────────────

def _dinero():
    """Las cifras de hoy: qué hay en el banco, qué entró y salió este mes, qué falta cobrar y pagar. En soles."""
    import bancos
    import contabilidad
    import gastos

    mes = contabilidad.seguimiento(cob.hoy()[:7])["totales"]
    saldos = [(c["meses"][0]["final"], c["meses"][0]["mes"]) for c in bancos.tablero()["cuentas"] if c["moneda"] == "PEN" and c["meses"]]
    conocidos = [s for s, _ in saldos if s is not None]
    return {
        "banco": sum(conocidos) if conocidos else None, "banco_mes": max((m for _, m in saldos), default=None), "cobrado": mes["cobrado"], "pagado": mes["pagado"],
        "por_cobrar": sum(o["saldo"] for o in cob.cobranzas()), "por_pagar": sum(g["a_pagar"] for g in gastos.listar() if not g["pago_id"]),
    }


def pendientes():
    """Lo que espera a una persona, en el orden en que conviene atenderlo."""
    momento = int(time.time())
    conectado = None
    if ingreso_unico():
        conectado = refrescar([f["u"] for f in cob.consultar("SELECT moodle_user_id u FROM personas WHERE moodle_user_id IS NOT NULL")], 900)
        if conectado:
            en_segundo_plano(reintentar)
    nombre = "p.id persona_id, p.nombres || ' ' || p.apellidos AS alumno"
    pedido = f"SELECT o.id order_id, o.course_title AS curso, o.matricula_error AS detalle, {nombre} FROM orders o JOIN personas p ON p.id=o.persona_id "
    acceso = (f"SELECT m.fin, COALESCE(c.title, m.titulo) AS curso, {nombre} FROM moodle_matriculas m JOIN personas p ON p.moodle_user_id=m.moodle_user_id "
              "LEFT JOIN courses c ON c.moodle_course_id=m.moodle_course_id WHERE m.activa=1 AND ")
    vigentes = f"SELECT order_id FROM ({cob._VIGENTES})"
    listas = {
        "por_verificar": cob.consultar(
            f"SELECT pg.order_id, pg.monto, o.course_title AS curso, {nombre} FROM pagos pg JOIN orders o ON o.id=pg.order_id JOIN personas p ON p.id=o.persona_id "
            "WHERE pg.estado='por_verificar' AND o.status<>'paid' ORDER BY pg.id"),
        "sin_matricula": cob.consultar(
            pedido + "JOIN courses c ON c.id=o.course_id WHERE o.status='paid' AND COALESCE(o.moodle_enrolled,0)=0 AND c.moodle_course_id IS NOT NULL "
            "AND COALESCE(o.matricula_estado,'')<>'retirado' ORDER BY o.id"),
        "sin_pago": cob.consultar(pedido + "WHERE o.status<>'paid' AND o.moodle_enrolled=1 AND o.amount>0 ORDER BY o.id"),
        "fuera_del_moodle": cob.consultar(
            pedido + "JOIN courses c ON c.id=o.course_id JOIN moodle_lecturas l ON l.moodle_user_id=p.moodle_user_id WHERE o.moodle_enrolled=1 "
            "AND NOT EXISTS (SELECT 1 FROM moodle_matriculas m WHERE m.moodle_user_id=p.moodle_user_id AND m.moodle_course_id=c.moodle_course_id) ORDER BY o.id")
        if conectado else [],
        "sin_comprobante": cob.consultar(
            pedido + f"WHERE o.status='paid' AND o.amount>0 AND COALESCE(o.comprobante_number,'')='' AND o.id NOT IN ({vigentes}) ORDER BY o.id"),
        "por_vencer": cob.consultar(acceso + "m.fin BETWEEN ? AND ? ORDER BY m.fin", (momento, momento + 7 * DIA)),
        "sin_entrar": cob.consultar(acceso + "m.ultimo_acceso IS NULL AND m.inicio < ? AND (m.fin=0 OR m.fin > ?) ORDER BY m.inicio", (momento - 5 * DIA, momento)),
    }
    import bancos
    import gastos

    listas["mensajes"] = cob.consultar("SELECT id order_id, name alumno, COALESCE(NULLIF(subject,''), substr(message,1,80)) curso FROM contact_messages WHERE status='new' ORDER BY id DESC")
    listas["recordatorios"] = cob.consultar("SELECT id order_id, nombre alumno, json_extract(datos,'$.curso') curso FROM envios WHERE estado='por_aprobar' ORDER BY id")
    listas.update(gastos.por_atender())
    banco = cob.consultar(f"SELECT COUNT(*) n FROM movimientos_banco WHERE {bancos._PENDIENTE}")
    return {"listas": listas, "banco": banco[0]["n"], "dinero": _dinero(), "moodle": "sin_instalar" if conectado is None else "conectado" if conectado else "sin_respuesta"}
