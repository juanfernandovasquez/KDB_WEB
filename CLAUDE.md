# KDB_WEB — Guía para agentes

## Qué es este proyecto

Sitio web corporativo de **Katarzyna / KDB Legal & Tributario** (dominio: `katarzyna.pe`, también `kdb.pe`).
Tiene dos partes:
- **Frontend**: HTML estático servido directamente por Nginx.
- **Backend**: API Flask/Python servida por Gunicorn, consumida por el frontend vía `fetch`.

No es un SPA ni usa React/Vue. El HTML es estático y el JS hace llamadas a la API para cargar contenido dinámico.

---

## Estructura del repositorio

```
KAT_WEB/
├── frontend/          ← Páginas HTML + CSS + JS (servidas por Nginx)
│   ├── index.html
│   ├── nosotros.html
│   ├── servicios.html
│   ├── publicaciones.html
│   ├── publicacion.html
│   ├── kdbweb.html
│   ├── kdbweb-*.html  ← Páginas del módulo legal (una por categoría)
│   ├── admin/         ← Panel de administración (index.html + JS)
│   ├── css/           ← Hojas de estilo por página/componente
│   ├── js/            ← Lógica de frontend
│   ├── partials/      ← header.html, footer.html, hero.html (cargados por JS)
│   ├── assets/        ← Logos, imágenes
│   └── schemas/       ← JSON schemas de referencia para datos
├── backend/           ← API Flask
│   ├── app.py         ← Punto de entrada, todas las rutas
│   ├── db.py          ← Init de SQLite, migraciones inline
│   ├── models.py      ← Todas las funciones de DB (CRUD)
│   ├── s3_service.py  ← Integración AWS S3 para media
│   ├── wsgi.py        ← Entry point para Gunicorn
│   ├── requirements.txt
│   ├── .env.example   ← Plantilla de variables de entorno
│   ├── .env           ← Variables locales (NO commitear)
│   └── venv/          ← Entorno virtual local (NO commitear)
├── deploy/
│   ├── kdbweb.service ← Servicio systemd
│   ├── nginx.conf     ← Config de Nginx (referencia)
│   ├── nginx-limits.conf ← Rate limiting Nginx
│   └── gunicorn.conf.py
├── docs/
│   ├── DEPLOY.md
│   ├── SECURITY.md
│   └── data-contracts.md
└── examples/          ← JSON de ejemplo para estructuras de datos
```

---

## Stack técnico

| Componente | Tecnología |
|---|---|
| Backend | Python 3.12, Flask 2.3.3 |
| Base de datos | SQLite (archivo: `backend/data/subscriptions.db`) |
| Almacenamiento media | AWS S3 (boto3) |
| Servidor web | Nginx → Gunicorn (2 workers, puerto 8000) |
| Proceso | systemd (`kdbweb.service`) |
| Frontend | HTML5 + CSS vanilla + JS vanilla |
| Autenticación admin | Token Bearer + cookie `admin_token` (sesiones 8h) |

---

## Servidor de producción

| Campo | Valor |
|---|---|
| IP | `104.131.189.133` |
| Acceso SSH | `ssh root@104.131.189.133` (clave `~/.ssh/id_ed25519`) |
| Ruta del proyecto | `/var/www/kdbweb/` |
| Servicio | `kdbweb` (systemd) |
| DB en producción | `/var/www/kdbweb/backend/data/subscriptions.db` |
| Venv en producción | `/var/www/kdbweb/backend/venv/` |
| Dominios | `katarzyna.pe`, `www.katarzyna.pe`, `kdb.pe`, `www.kdb.pe` |

### Comandos frecuentes en producción

```bash
# Ver estado del servicio
ssh root@104.131.189.133 "systemctl status kdbweb --no-pager"

# Ver logs en tiempo real
ssh root@104.131.189.133 "journalctl -u kdbweb -f"

# Ver últimos 50 logs
ssh root@104.131.189.133 "journalctl -u kdbweb -n 50 --no-pager"

# Reiniciar backend
ssh root@104.131.189.133 "systemctl restart kdbweb"

# Pull + reiniciar (deploy completo)
ssh root@104.131.189.133 "cd /var/www/kdbweb && git pull origin master && systemctl restart kdbweb"

# Verificar que levantó bien
ssh root@104.131.189.133 "sleep 2 && systemctl is-active kdbweb"
```

---

## Flujo de deploy

**Cambios en frontend** (HTML/CSS/JS):
```bash
git add <archivos>
git commit -m "descripción"
git push origin master
ssh root@104.131.189.133 "cd /var/www/kdbweb && git pull origin master"
# NO necesita reiniciar kdbweb — Nginx sirve los archivos directamente
```

**Cambios en backend** (Python):
```bash
git add <archivos>
git commit -m "descripción"
git push origin master
ssh root@104.131.189.133 "cd /var/www/kdbweb && git pull origin master && systemctl restart kdbweb"
```

**Rama principal**: `master` (no existe `main`)

---

## Desarrollo local

```bash
# Activar entorno virtual
backend\venv\Scripts\activate   # Windows
# source backend/venv/bin/activate   # Linux/Mac

# Correr backend local
cd backend
python app.py
# → Escucha en http://127.0.0.1:5000

# El frontend puede abrirse directamente en el browser (file://)
# config.js detecta automáticamente si usar 127.0.0.1:5000 o el mismo origin
```

**Variables de entorno locales**: `backend/.env` (copiar de `.env.example`).
En local el `.env` puede dejarse con los defaults; S3 y mail son opcionales.

---

## API del backend

Todas las rutas están en `backend/app.py`. Resumen:

### Públicas (sin auth)
| Método | Ruta | Descripción |
|---|---|---|
| GET | `/health` | Healthcheck |
| GET | `/api/company` | Datos de la empresa |
| GET | `/api/pages` | Visibilidad de páginas |
| GET | `/api/page/<page>` | Contenido de una página (hero, team, etc.) |
| GET | `/api/publications` | Lista publicaciones activas |
| GET | `/api/publications/<id>` | Publicación por ID |
| GET | `/api/publications/slug/<slug>` | Publicación por slug |
| GET | `/api/kdbweb` | Entradas del módulo legal |
| GET | `/api/kdbweb/search?q=texto` | Búsqueda en el módulo legal |
| GET | `/api/kdbweb/<slug>` | Entrada legal por slug |
| GET | `/api/katweb/boletines` | Boletines del Tribunal Fiscal |
| GET | `/api/categories` | Categorías de publicaciones |
| POST | `/subscribe` | Registrar email (newsletter) |
| POST | `/api/contact` | Enviar mensaje de contacto |

### Requieren admin (`@require_admin`)
| Método | Ruta | Descripción |
|---|---|---|
| POST | `/auth/login` | Login admin |
| POST | `/auth/logout` | Logout |
| GET | `/auth/me` | Info del admin actual |
| GET/POST | `/auth/admins` | Listar/crear admins (solo `super`) |
| PUT/DELETE | `/auth/admins/<id>` | Editar/borrar admin (solo `super`) |
| GET/POST | `/config/company` | Datos de empresa |
| GET/POST | `/config/page/<page>` | Contenido editable de página |
| GET/POST | `/config/pages` | Visibilidad de páginas |
| POST | `/api/publications` | Crear publicación |
| PUT/DELETE | `/api/publications/<id>` | Editar/borrar publicación |
| POST | `/api/kdbweb` | Guardar entradas legales |
| POST | `/api/katweb/boletines` | Guardar boletines |
| GET | `/api/media` | Listar media en S3 |
| POST | `/api/media/presign` | URL para subir imagen a S3 |
| POST | `/api/media/delete` | Eliminar imagen de S3 |
| POST | `/api/media/rename` | Renombrar imagen en S3 |
| POST | `/api/media/folder` | Crear carpeta en S3 |
| GET | `/subscriptions` | Listar suscriptores |

### Auth
El token se pasa como `Authorization: Bearer <token>` o como cookie `admin_token`.
Roles: `super` (puede gestionar admins) y `editor`.
Bootstrap del primer admin: `POST /auth/bootstrap` (requiere `ADMIN_BOOTSTRAP_TOKEN` en prod).

---

## Base de datos (SQLite)

Tablas principales:

| Tabla | Contenido |
|---|---|
| `company_info` | Datos de la empresa (fila única, id=1) |
| `page_settings` | Visibilidad por página (habilitada/deshabilitada) |
| `hero_slides` | Slides del hero por página |
| `page_story` | Sección "historia/quiénes somos" por página |
| `page_about` | Sección "about" por página |
| `team_members` | Miembros del equipo por página |
| `team_meta` | Título/subtítulo de sección equipo |
| `services_items` | Servicios por página |
| `services_meta` | Título/subtítulo de sección servicios |
| `publications` | Artículos/publicaciones del blog |
| `categories` | Categorías de publicaciones |
| `kdbweb_entries` | Entradas del módulo legal (con `meta_json` estructurado) |
| `katweb_boletines` | Boletines del Tribunal Fiscal |
| `subscriptions` | Emails suscritos al newsletter |
| `contact_messages` | Mensajes del formulario de contacto |
| `admin_users` | Usuarios administradores |
| `admin_sessions` | Sesiones activas (tokens) |
| `personas` | Alumnos: datos, acceso y su usuario del Moodle |
| `empresas` | Quién paga las facturas (por RUC) |
| `persona_sesiones`, `persona_tokens` | Sesiones y enlaces de un solo uso (solo su huella) |
| `pagos` | Pagos de cada pedido; de ellos sale `orders.status` |
| `comprobantes`, `comprobante_lineas` | Boletas, facturas y notas de crédito |
| `cuentas_banco`, `movimientos_banco`, `conciliaciones` | Cuentas, movimientos y su cruce con los pagos |
| `estados_cuenta`, `reglas_banco` | Saldos oficiales de cada mes y reglas para identificar cargos |
| `gastos`, `pagos_gasto`, `conciliaciones_gasto`, `proveedores`, `categorias_gasto` | Compras, su pago y su cruce con el banco |
| `archivos` | Sustentos de gastos, comprobantes y estados de cuenta (el archivo va en `backend/data/documentos/`) |
| `entregas_contables`, `bitacora`, `correos` | Meses entregados al contador, quién hizo qué y cada correo enviado |
| `campanas`, `envios`, `avisos` | Correos masivos, cada envío y los avisos automáticos |
| `interesados`, `correo_bajas`, `respuestas` | Interesados agregados a mano, bajas y respuestas a Contacto |
| `emisor` | Datos fiscales del emisor (fila única) |
| `db_migrations` | Registro de migraciones de una sola ejecución |

Las migraciones son inline en `db.py:init_db()`. Se ejecutan al iniciar la app con `ensure_db()`.

---

## Cuentas de alumnos (`backend/cuentas.py`, `cuentas_db.py`, `correo.py`)

- **Todo se une por llaves:** `orders.persona_id` → `personas` y `orders.empresa_id` → `empresas` (la que paga la factura, por RUC). Nunca por nombre. `create_order` vincula solo.
- **Una sola forma de crear la contraseña:** el enlace por correo (registro, invitación o cambio). Abrirlo confirma el correo, así nadie registra el de otro. Las respuestas no revelan si un correo tiene cuenta.
- La base guarda solo la huella de sesiones y enlaces. Cookie del alumno: `ak_sesion` (30 días); la del panel es otra.
- Comprar sin sesión crea el perfil y envía una invitación; no cambia los datos de una cuenta que ya existe.
- **Ingreso único al Moodle:** plugin `moodle/auth/akatdemy` y tema `moodle/theme/akatdemy` (se copian al servidor del Moodle, `104.248.235.172:/var/www/moodle_1click`). `entrar.php` → `/api/cuenta/moodle` → código de un solo uso (60 s) → `/api/moodle/canje` con `MOODLE_SSO_SECRET`. Sin ese secreto todo sigue como antes: claves del Moodle por correo. Los administradores del Moodle entran con `/login/index.php?manual=1`.
- Pruebas: `cd backend && venv/Scripts/python -m pytest tests` (base temporal; no tocan correo, Moodle ni producción).

---

## Una persona, una cuenta (`equipo.py`)

- El mismo correo y contraseña sirven en la web, el Moodle y el panel. `admin_users` es solo el permiso (rol, activo) de una persona, por `persona_id`. El alta pide correo y nombre, nunca contraseña.
- `equipo.ingresar()` es la única comprobación de contraseña. La que alguien tenía antes en el panel le sirve hasta que usa la de su cuenta. `equipo.reconocer()` halla a la persona aunque solo exista en el Moodle o en el panel.
- Al panel se pasa desde la web si la contraseña se escribió hace menos de 8 horas (`/auth/cuenta`). Salir en la web, el panel o el Moodle cierra los tres en ese navegador (`cuentas.cerrar_todo`, `auth/akatdemy/salir.php` y, desde el Moodle, `/api/moodle/salida` con firma). Administrar el Moodle desde la web exige ser `super`.
- **Una sola puerta y una sola portada:** se ingresa en `/ingresar.html`. `/admin/` sin sesión lleva allí, y a quien no es del equipo lo devuelve a su cuenta. La portada del Moodle lleva a la web a quien no ingresó. Salir termina siempre en la portada de la web.
- **Los pasos entre sitios** están en el menú de la cuenta (`header.js`), arriba en el panel (`.sidebar-sitios`) y en el menú del Moodle (`theme/akatdemy/lib.php`). Nada que ve un alumno menciona el panel.
- Solo un `super` cambia el correo o bloquea a alguien del equipo. Siempre queda un `super` activo.

---

## Público y comunicaciones (`comunicaciones.py`, `correo.py`)

- **Público:** una fila por correo, calculada de personas, pedidos, empresas, suscriptores, contacto e `interesados`. No hay lista aparte que sincronizar.
- **Todo correo se arma con `correo.armar()`** y sale por `correo.enviar()`. Imágenes solo por https; los medios de pago salen de `medios_de_pago()`, los mismos que ve la página de pago.
- **Nada sale sin una persona:** una campaña se confirma con el número exacto de destinatarios que se revisó. Los avisos nacen apagados. Los recordatorios de pago nunca salen solos: esperan en «Por aprobar».
- Cada fila de `envios` se reserva antes de salir. Lo que quedó a medias no se repite; una campaña interrumpida se continúa a mano. Límite: `CORREO_DIARIO` (300) menos 60 reservados para accesos y comprobantes.
- Las bajas (`correo_bajas`) valen para campañas y para el aviso «Terminó»; no para pagos, accesos ni comprobantes. Un disparador las iguala con `personas.acepta_comunicaciones`.
- Avisos: `kdbweb-avisos.timer` corre `comunicaciones.py` a las 9:00 de Perú. Panel: `comunicaciones.js`.

---

## Web, panel y Moodle como un solo sistema (`backend/ecosistema.py`)

- **Quién manda en cada dato:** la persona (nombre, correo, bloqueo) vive en la web y se lleva al Moodle; las matrículas (fechas, último acceso, avance) viven en el Moodle y la web guarda una copia (`moodle_matriculas`) que lee de `moodle/auth/akatdemy/estado.php`. Si el Moodle cae, vale la última copia.
- **Quien ya era alumno conserva su contraseña:** en su primer ingreso la web la comprueba con `auth/akatdemy/clave.php` y guarda su huella. `importar_alumnos()` (botón «Traer del Moodle») da perfil a los matriculados a mano, sin enviar correos.
- **Pedido pagado = acceso.** Todo lo que confirma un pago llama a `_matricular(order_id)`. `tomar_matricula` reserva el pedido para no matricular ni escribir dos veces. Los errores quedan en `orders.matricula_error` y salen en Pendientes. Un pedido `retirado` no se vuelve a matricular solo.
- **Buscar usuarios del Moodle solo con `find_moodle_user`**: la búsqueda del Moodle usa comodines.
- **Un solo usuario.** `ecosistema.llevar_persona()` es la única vía: crea el usuario del Moodle al confirmar el correo (método `akatdemy`) y le lleva nombre, correo y bloqueo. Si falla queda `personas.moodle_pendiente=1` y se reintenta. La contraseña solo vive en la web; el Moodle y su aplicación la consultan en `/api/moodle/clave`. Los administradores del Moodle no se tocan.
- **Mi perfil (`cuenta.html`) es una sola página** y también se muestra dentro del Moodle (`auth/akatdemy/perfil.php`, marco con `?en=moodle`). `/my/`, `/my/courses.php` y el perfil del Moodle llevan ahí. Por eso Nginx permite el marco solo en `/cuenta.html` y solo a `cursos.katarzyna.pe`.
- **Sus secciones se arman en el panel** (Perfil del alumno, `backend/perfil.py`, `frontend/admin/perfil.js`): cinco fijas con datos (se renombran, ordenan u ocultan) y las propias, para todos o solo para quienes llevan un curso. Los documentos por alumno se guardan en `backend/data/documentos/`, fuera de la carpeta pública.
- **Vista del alumno en el Moodle:** el tema le oculta temas vacíos, la barra de una sola pestaña, el pie técnico y el idioma (`.akatdemy-alumno` en `despues.scss` y `lib.php`). Quien administra lo ve todo.
- Instalar o revertir en el Moodle: `auth/akatdemy/cli/configurar.php`.
- Panel: `frontend/admin/inicio.js` (Pendientes) es la sección de entrada.

---

## Finanzas (`cobranza_db.py`, `comprobantes.py`, `ubl.py`, `gastos.py`, `archivos.py`, `bancos.py`, `contabilidad.py`, `cobranza_rutas.py`)

- Montos en **céntimos enteros** (`orders.amount` sigue en soles). Todo precio es final, con IGV; `comprobantes.desglosar()` es el único lugar donde se calcula.
- `orders.status` sale de los pagos confirmados. No escribirlo a mano: usar `registrar_pago`, `resolver_pago` (confirma, rechaza o corrige) o `marcar_pagado`.
- **Ventas y cobros** (`ventas.js`) es la única pantalla de pedidos: lista con el siguiente paso de cada uno y una ficha donde se edita todo. `cob.editar_venta` cambia curso, monto, cliente y notas; con comprobante vigente solo vencimiento y notas. Se da acceso **solo cuando un cambio deja el pedido pagado**, para no devolverlo a quien se le retiró.
- Un pago registrado en el panel se puede borrar; el que envió el alumno solo se rechaza. Unido al banco, no cambia de monto.
- Comprobantes: «Por emitir» (una o varias ventas) y borradores editables (`crear_borrador(..., editar=id)`). Lo emitido no se edita.
- **Emisión simulada por defecto.** Solo es real con `SUNAT_MODO=real` y `APISPERU_TOKEN`. Lo simulado lleva numeración aparte, no se envía por correo ni lo ve el alumno. **No emitir en real sin autorización expresa del usuario.**
- El número se toma antes de enviar. Sin respuesta clara queda `por_verificar`: se consulta a SUNAT, nunca se reenvía a ciegas. Lo emitido se corrige con nota de crédito.
- El banco propone cruces solo por N.º de operación y monto exactos, sin ambigüedad. Los confirma una persona.
- **Dos caminos para emitir:** la plataforma (APISPERU) y el portal de SUNAT con Clave SOL (`comprobantes.origen='sol'`). Del portal se trae el XML, que se guarda byte a byte, o solo el número. La Clave SOL nunca se pide ni se guarda aquí.
- **Gastos:** `gastos.crear_pago` es la única forma de pagarlos; un pago puede cubrir varios del mismo beneficiario. Lo pagado no cambia de monto sin deshacer el pago.
- **Bancos:** cada cuenta se ve por mes; `bancos.meses` dice si cuadra con el estado de cuenta. Las cuentas salen de Medios de pago (`cuentas_publicadas`). Las reglas solo identifican cargos.
- **Contabilidad:** `seguimiento(mes)` da las cifras y lo que falta; `paquete(mes)` arma el ZIP para el contador. Lo simulado nunca cuenta. Un pago sin fecha no entra a ningún mes.
- `transaccion()` no se anida: `archivos.guardar` y `correo.enviar` abren la suya.
- Panel: `piezas.js` (piezas comunes), `ventas.js`, `cobranza.js` (comprobantes), `gastos.js`, `bancos.js`, `contabilidad.js`.

---

## Salud y buscador (`salud.py`, `busqueda.py`)

- Salud solo mira: no envía correos, no emite ni corrige. Servicios en paralelo con 5 minutos de memoria; los registros se leen al momento. Panel: `salud.js`.
- Todo correo sale por `correo.enviar()`, que lo anota en `correos` sin guardar su contenido.
- Copia diaria a las 03:00 en `/var/backups/kdbweb` (base y documentos, 7 días). Está en el mismo servidor.
- Buscador del panel: Ctrl+K (`buscador.js`).

---

## Módulo KDBWEB (base legal)

Sección especial del sitio que expone jurisprudencia, legislación y doctrina tributaria peruana.

**Categorías raíz** (en orden de posición):
1. `constitucion` — Constitución
2. `tratados-internacionales` — Tratados Internacionales (tiene `meta_json` con lista de convenios CDI)
3. `legislacion-tributaria-aduanera` — Legislación (tiene `meta_json` con tabs: tributaria/aduanera)
4. `jurisprudencia` — Jurisprudencia
5. `doctrina` — Doctrina

**Subcategorías de `jurisprudencia`**:
- `tribunal-fiscal` — Resoluciones del Tribunal Fiscal (tiene boletines)
- `casaciones-de-la-corte-suprema` — Casaciones
- `sentencias-del-tc` — Sentencias del Tribunal Constitucional

Cada entrada tiene:
- Campos de hero (kicker, title, subtitle, image_url, CTAs)
- `content_html` — HTML libre sanitizado con bleach
- `meta_json` — JSON estructurado específico por tipo de página (convenios, tabs de legislación, categorías de doctrina, herramientas del Tribunal Fiscal)

**Invariante crítica**: `replace_kdbweb_entries()` tiene una "restore guard" — si el payload entrante tiene `meta_json` null para un slug que ya tenía datos, restaura el valor anterior. Esto previene que un bug en el frontend borre datos estructurados.

---

## Frontend — Páginas HTML

Cada página HTML carga sus datos dinámicamente llamando a la API:
- `js/config.js` — Define `window.API_BASE` (auto-detecta local vs producción)
- `js/api.js` — Funciones `fetch` centralizadas
- `js/header.js`, `js/footer.js` — Cargan `partials/header.html` y `partials/footer.html`
- `js/hero.js` — Renderiza slides del hero
- `js/content.js` — Renderiza secciones story/about/team/services

Páginas del módulo KDBWEB (`kdbweb-*.html`):
- Cada una llama a `/api/kdbweb/<slug>` para obtener su contenido
- Tienen renderers específicos según el tipo de contenido (convenios, legislación con tabs, etc.)

**Panel de administración**: `frontend/admin/index.html`
- JS: `admin/main.js`, `admin/editors.js`, `admin/utils.js`, `admin/katweb-admin.js`
- Gestiona toda la edición de contenido (requiere login)

---

## Nginx — Routing

| Ruta | Destino |
|---|---|
| `/admin/` | Alias a `frontend/admin/` (SPA-like con `try_files`) |
| `/auth/*` | Proxy → Gunicorn:8000 (con rate limit) |
| `/subscribe` | Proxy → Gunicorn:8000 (con rate limit) |
| `/api/contact` | Proxy → Gunicorn:8000 (con rate limit) |
| `/api/*`, `/config/*`, `/subscriptions/*`, `/health` | Proxy → Gunicorn:8000 |
| `/*` | Archivos estáticos de `frontend/` |

---

## Variables de entorno clave (`.env`)

| Variable | Descripción |
|---|---|
| `APP_ENV` | `production` o `development` |
| `SECRET_KEY` | Clave secreta Flask (obligatoria en prod) |
| `DB_PATH` | Ruta a SQLite. Default: `./subscriptions.db` en la carpeta del app |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | Credenciales S3 |
| `S3_BUCKET` | Nombre del bucket S3 |
| `S3_PUBLIC_BASE_URL` | URL base pública de imágenes S3 |
| `ADMIN_BOOTSTRAP_TOKEN` | Token requerido para crear el primer admin en prod |
| `MAIL_ENABLED` | `1` para activar envío de correos por contacto |
| `CORS_ENABLED` | `0` en prod (mismo origen), `1` en dev si frontend está en otro puerto |

---

## Cosas importantes a no romper

1. **No commitear** `backend/.env`, `backend/venv/`, `backend/data/`, `backend/subscriptions.db`
2. **`meta_json`** en `kdbweb_entries`: siempre preservar el restore guard en `models.py:replace_kdbweb_entries()`
3. **`db.py:init_db()`** corre en cada arranque — las migraciones deben ser idempotentes (usan `IF NOT EXISTS`, `INSERT OR IGNORE`, `ALTER TABLE` con try/except)
4. **El frontend usa `window.API_BASE`** — no hardcodear URLs de API en HTML/JS
5. **HTML sanitizado con bleach** — todo `content_html` pasa por bleach antes de guardarse
6. **Rate limiting** activo en `/auth/*`, `/subscribe`, `/api/contact` — en dev no aplica
7. **Rama `master`** — no existe rama `main`
