// Público, campañas, avisos automáticos y mensajes de contacto.
import { confirmDialog, toast } from "./ui.js?v=20261231";
import { createKit, dia, q } from "./piezas.js?v=20270102";

const ESTADO = { borrador: ["Borrador", "badge-inactive"], enviando: ["Enviando", "badge-active"], enviada: ["Enviada", "badge-active"], pausada: ["En pausa", "badge-danger"], interrumpida: ["Interrumpida", "badge-danger"] };
const ENVIO = { enviado: "Enviado", error: "No salió", omitido: "No se envió", pendiente: "Espera", enviando: "Saliendo" };
const TIPO = { alumnos: "Alumno", incompletos: "No terminó su compra", cuentas: "Tiene cuenta", empresas: "Empresa", suscriptores: "Suscriptor", contactos: "Escribió", interesados: "Interesado" };
const cuantos = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;

export function createCommsSection({ apiFetch, escHtml, openStudent }) {
  const { pill, vacio, entrada, lista, send, intentar, ventana } = createKit({ apiFetch, escHtml });
  let c = { campanas: [] };
  let a = { avisos: [], cola: [] };
  let gente = { gente: [] };
  let correo = [];
  let reloj = null;

  const area = (nombre, etiqueta, valor, filas, ayuda = "") => `<div class="field full"><label for="bill-${nombre}">${etiqueta}</label><textarea id="bill-${nombre}" name="${nombre}" rows="${filas}">${escHtml(valor || "")}</textarea>${ayuda ? `<p class="hint">${ayuda}</p>` : ""}</div>`;
  // El correo se muestra aislado: no puede ejecutar nada ni tocar el panel
  const marco = (html, titulo) => `<iframe class="mail-frame" sandbox="" title="${escHtml(titulo)}" srcdoc="${escHtml(html)}"></iframe>`;

  // ── Campañas ──
  async function loadCampanas() {
    c = await send("campanas");
    q("camp-quota").textContent = `Hoy puedes enviar ${cuantos(c.cupo, "correo", "correos")} más en campañas.`;
    q("camp-body").innerHTML = c.campanas.map((x) => {
      const total = Object.values(x.conteo).reduce((t, n) => t + n, 0);
      const falta = ["borrador", "pausada", "interrumpida"].includes(x.estado);
      return `<tr><td><strong>${escHtml(x.asunto)}</strong><br><span class="small muted">${dia(x.enviada_at || x.created_at)}, ${escHtml(x.quien || "")}</span></td>
        <td>${pill(ESTADO[x.estado])}${x.detalle ? `<br><span class="small bill-warn">${escHtml(x.detalle)}</span>` : ""}</td>
        <td>${total ? `${x.conteo.enviado || 0} de ${total}${x.conteo.error ? `<br><span class="small muted">${x.conteo.error} no salieron</span>` : ""}` : ""}</td>
        <td><div class="row-actions">${falta ? `<button type="button" class="secondary small-btn" data-camp="${x.id}" data-do="${x.estado === "borrador" ? "revisar" : "seguir"}">${x.estado === "borrador" ? "Revisar y enviar" : "Continuar"}</button>` : ""}
          <button type="button" class="ghost small-btn" data-camp="${x.id}" data-do="${x.estado === "borrador" ? "editar" : "ver"}">${x.estado === "borrador" ? "Editar" : "Ver envíos"}</button>
          <button type="button" class="ghost small-btn" data-camp="${x.id}" data-do="copiar">Copiar</button>
          ${x.estado === "borrador" ? `<button type="button" class="ghost small-btn" data-camp="${x.id}" data-do="borrar">Borrar</button>` : ""}</div></td></tr>`;
    }).join("") || vacio(4, "Todavía no hay campañas. Crea la primera: nada se envía hasta que la revises y la confirmes.");
    clearTimeout(reloj);
    if (c.campanas.some((x) => x.estado === "enviando")) reloj = setTimeout(() => { if (!q("comunicaciones-section").classList.contains("hidden")) loadCampanas().catch(() => {}); }, 5000);
  }

  function editarCampana(x = null, copia = false) {
    const d = x || { audiencia: { grupos: [], cursos: [] } };
    const marca = (nombre, valor, texto, si) => `<label><input type="checkbox" name="${nombre}" value="${valor}"${si ? " checked" : ""}> ${escHtml(texto)}</label>`;
    const fuentes = { "": "Escribir desde cero", ...Object.fromEntries(c.cursos.filter((k) => k.publicado).map((k) => [`c${k.id}`, `Curso: ${k.titulo}`])), ...Object.fromEntries(c.publicaciones.map((k) => [`p${k.id}`, `Publicación: ${k.titulo}`])) };
    ventana({
      titulo: x && !copia ? "Editar campaña" : "Nueva campaña",
      cuerpo: `<div class="form-grid">${lista("fuente", "Sobre qué es", fuentes, d.curso_id ? `c${d.curso_id}` : "", "full")}
        ${entrada("asunto", "Asunto", d.asunto, 'type="text" maxlength="150"', "full")}${entrada("titulo", "Título del correo", d.titulo, 'type="text" maxlength="150"', "full")}
        ${area("cuerpo", "Mensaje", d.cuerpo, 8, "Deja una línea en blanco entre párrafos. Empieza con «- » para hacer una lista. {{nombre}} se cambia por el nombre de cada persona.")}
        ${entrada("boton", "Texto del botón", d.boton, 'type="text" maxlength="60"')}${entrada("enlace", "El botón lleva a", d.enlace, 'type="text" placeholder="https://"')}
        ${entrada("imagen", "Imagen de portada", d.imagen, 'type="url" placeholder="https://"', "full")}</div>
        <fieldset class="bill-join mail-who"><legend>A quién</legend>${Object.entries(c.grupos).map(([k, t]) => marca("grupos", k, t, d.audiencia.grupos.includes(k))).join("")}</fieldset>
        <fieldset class="bill-join mail-who"><legend>Solo alumnos de un curso</legend>${c.cursos.map((k) => marca("cursos", k.id, k.titulo, d.audiencia.cursos.includes(k.id))).join("")}</fieldset>
        <label class="student-invite"><input type="checkbox" name="sin_autorizar"${d.audiencia.sin_autorizar ? " checked" : ""}> Incluir a quienes no marcaron que quieren recibir novedades</label>
        <p class="small muted">Úsalo solo si tienes su permiso por otro medio. Quien se dio de baja nunca la recibe.</p>`,
      guardar: "Guardar y revisar",
      alAbrir: (form) => form.elements.fuente.addEventListener("change", () => {
        const [tipo, id] = [form.elements.fuente.value[0], Number(form.elements.fuente.value.slice(1))];
        const k = (tipo === "c" ? c.cursos : c.publicaciones).find((o) => o.id === id);
        if (!k) return;
        const f = form.elements;
        f.asunto.value = f.titulo.value = k.titulo;
        f.imagen.value = (k.imagen || "").startsWith("https://") ? k.imagen : "";
        f.enlace.value = tipo === "c" ? `/curso.html?slug=${encodeURIComponent(k.slug)}` : `/publicacion.html?slug=${encodeURIComponent(k.slug)}`;
        f.boton.value = tipo === "c" ? "Ver el curso" : "Leer la publicación";
        const datos = tipo === "c" ? [k.duracion && `- Duración: ${k.duracion}`, k.inicia_el && `- Primera clase: ${dia(k.inicia_el)}`, k.precio && `- Inversión: S/ ${Number(k.precio).toFixed(2)}, con IGV`].filter(Boolean).join("\n") : "";
        f.cuerpo.value = [k.resumen || "[COMPLETAR: por qué le interesa a quien lo recibe]", datos].filter(Boolean).join("\n\n");
      }),
      onSubmit: async (campos, form) => {
        const marcados = (n) => [...form.querySelectorAll(`[name="${n}"]:checked`)].map((i) => i.value);
        const { fuente, ...resto } = campos;
        const { id } = await send(x && !copia ? `campanas/${x.id}` : "campanas", x && !copia ? "PUT" : "POST", {
          ...resto, curso_id: fuente.startsWith("c") ? fuente.slice(1) : null,
          audiencia: { grupos: marcados("grupos"), cursos: marcados("cursos"), sin_autorizar: !!form.elements.sin_autorizar.checked },
        });
        await loadCampanas();
        setTimeout(() => intentar(revisarCampana)(id));
      },
    });
  }

  async function revisarCampana(id) {
    const r = await send(`campanas/${id}/revisar`);
    const fuera = [[r.fuera.sin_autorizar, "no marcaron que quieren novedades"], [r.fuera.bajas, "se dieron de baja o su correo no existe"], [r.fuera.ya_lo_tienen, "ya llevan este curso"]].filter(([n]) => n).map(([n, t]) => `<li><span>${n} ${t}</span></li>`).join("");
    const el = ventana({
      titulo: r.total ? `Le llegará a ${cuantos(r.total, "persona", "personas")}` : "No le llega a nadie",
      cuerpo: `${r.total > r.cupo ? `<p class="bill-note">Hoy caben ${r.cupo}. El resto queda en pausa y lo continúas mañana.</p>` : ""}
        ${r.total ? "" : '<p class="small">Elige otros destinatarios. Si aparecen personas que no marcaron que quieren novedades, puedes incluirlas desde Editar.</p>'}
        <p class="small"><strong>Asunto:</strong> ${escHtml(r.asunto)}</p>${marco(r.html, "Vista previa del correo")}
        ${r.total ? `<details class="mail-list"><summary>Ver a quiénes</summary><ul class="bill-list">${r.lista.map((p) => `<li><span>${escHtml(p.nombre || p.email)}</span><span class="small muted">${escHtml(p.email)}</span></li>`).join("")}</ul></details>` : ""}
        ${fuera ? `<h3>No la recibirán</h3><ul class="bill-list">${fuera}</ul>` : ""}
        <div class="row-actions mail-actions"><button type="button" class="secondary small-btn" data-test>Enviarme una prueba</button><button type="button" class="ghost small-btn" data-edit>Editar</button></div>`,
      guardar: r.total ? `Enviar a ${cuantos(r.total, "persona", "personas")}` : "",
      onSubmit: async () => {
        if (!(await confirmDialog(`Enviar la campaña\nSaldrá a ${cuantos(r.total, "persona", "personas")}. Una vez enviada no se puede recuperar.`, { confirmLabel: "Enviar ahora" }))) throw new Error("No se envió nada.");
        await send(`campanas/${id}/enviar`, "POST", { total: r.total });
        toast("La campaña está saliendo");
        await loadCampanas();
      },
    });
    el.classList.add("mail-dialog");
    el.querySelector("[data-test]").addEventListener("click", intentar(async (ev) => {
      ev.target.disabled = true;
      try { toast(`Prueba enviada a ${(await send(`campanas/${id}/prueba`, "POST", {})).para}`); } finally { ev.target.disabled = false; }
    }));
    el.querySelector("[data-edit]").addEventListener("click", () => { el.close(); editarCampana(c.campanas.find((x) => x.id === id)); });
  }

  async function accionCampana(x, que) {
    if (que === "editar") return editarCampana(x);
    if (que === "copiar") return editarCampana(x, true);
    if (que === "revisar") return revisarCampana(x.id);
    if (que === "borrar") {
      if (!(await confirmDialog("Borrar este borrador\nNo se envió a nadie."))) return null;
      await send(`campanas/${x.id}`, "DELETE");
    } else if (que === "seguir") {
      const faltan = x.conteo.pendiente || 0;
      if (!(await confirmDialog(`Continuar la campaña\nFaltan ${cuantos(faltan, "persona", "personas")}. Quien ya la recibió no la recibe otra vez.`, { confirmLabel: "Continuar" }))) return null;
      await send(`campanas/${x.id}/enviar`, "POST", {});
    } else {
      const envios = await send(`campanas/${x.id}/envios`);
      return ventana({ titulo: x.asunto, cuerpo: `<ul class="bill-list">${envios.map((e) => `<li><span>${escHtml(e.nombre || e.email)}<br><span class="small muted">${escHtml(e.email)}</span></span><span class="small ${e.estado === "error" ? "bill-warn" : "muted"}">${ENVIO[e.estado]}${e.error ? `. ${escHtml(e.error)}` : ""}</span></li>`).join("")}</ul>` });
    }
    return loadCampanas();
  }

  // ── Avisos ──
  async function loadAvisos() {
    a = await send("avisos");
    q("auto-queue-n").textContent = a.cola.length || "";
    q("auto-queue-n").hidden = !a.cola.length;
    q("auto-body").innerHTML = a.avisos.map((x) => `<tr><td><strong>${escHtml(x.nombre)}</strong><br><span class="small muted">${escHtml(x.cuando)}: ${x.dias}</span></td>
      <td>${pill(x.activo ? ["Encendido", "badge-active"] : ["Apagado", "badge-inactive"])}<br><span class="small muted">${x.aprobar ? "Espera tu aprobación" : "Sale solo, cada mañana"}</span></td>
      <td>${x.cumplen ? cuantos(x.cumplen, "persona", "personas") : "Nadie"}</td>
      <td><button type="button" class="secondary small-btn" data-auto="${x.clave}">Revisar texto</button></td></tr>`).join("");
    q("auto-queue").innerHTML = a.cola.map((e) => `<li><label class="mail-pick"><input type="checkbox" value="${e.id}"> <span><strong>${escHtml(e.nombre)}</strong><br><span class="small muted">${escHtml([e.datos.curso, e.datos.monto, e.email].filter(Boolean).join(", "))}</span></span></label>
      <button type="button" class="ghost small-btn" data-see="${e.id}">Ver correo</button></li>`).join("") || '<li class="muted small">No hay recordatorios por aprobar.</li>';
    q("auto-queue-actions").hidden = !a.cola.length;
  }

  function editarAviso(x) {
    const palabras = ["{{nombre}}", "{{curso}}", x.clave === "pago_pendiente" ? "{{monto}}" : "{{fecha}}"].join(", ");
    const leer = (form) => ({ ...Object.fromEntries(new FormData(form)), activo: form.elements.activo.checked });
    const el = ventana({
      titulo: x.nombre,
      cuerpo: `<div class="form-grid">${entrada("dias", x.cuando, x.dias, 'type="number" min="1" max="60"')}
        ${entrada("asunto", "Asunto", x.asunto, 'type="text" maxlength="150"', "full")}${entrada("titulo", "Título", x.titulo, 'type="text" maxlength="150"', "full")}
        ${area("cuerpo", "Mensaje", x.cuerpo, 7, `Se completan solos: ${palabras}.`)}${entrada("boton", "Texto del botón", x.boton, 'type="text" maxlength="60"')}</div>
        <label class="student-invite"><input type="checkbox" name="activo"${x.activo ? " checked" : ""}> Encendido</label>
        <p class="small muted">${x.aprobar ? "Aunque esté encendido, ningún recordatorio de pago sale sin que lo apruebes." : `Al encenderlo saldrá cada mañana a quien cumpla la condición. Hoy: ${cuantos(x.cumplen, "persona", "personas")}.`}</p>
        <div class="row-actions mail-actions"><button type="button" class="secondary small-btn" data-preview>Ver cómo queda</button><button type="button" class="ghost small-btn" data-test>Enviarme una prueba</button></div><div data-frame></div>`,
      guardar: "Guardar",
      onSubmit: async (_, form) => {
        const datos = leer(form);
        if (datos.activo && !x.activo && !(await confirmDialog(`Encender «${x.nombre}»\n${x.aprobar ? "Los recordatorios esperarán tu aprobación." : "Empezará a enviarse solo desde la próxima mañana."}`, { confirmLabel: "Encender" }))) throw new Error("Sigue apagado.");
        await send(`avisos/${x.clave}`, "PUT", datos);
        toast("Aviso guardado");
        await loadAvisos();
      },
    });
    el.classList.add("mail-dialog");
    const form = el.querySelector("form");
    const previa = (enviarme) => intentar(async () => {
      const r = await send(`avisos/${x.clave}/previa`, "POST", { ...leer(form), enviarme });
      el.querySelector("[data-frame]").innerHTML = `<p class="small"><strong>Asunto:</strong> ${escHtml(r.asunto)}${r.real ? "" : ". Datos de ejemplo: hoy nadie cumple la condición."}</p>${marco(r.html, "Vista previa del aviso")}`;
      if (enviarme) toast("Prueba enviada a tu correo");
    });
    el.querySelector("[data-preview]").addEventListener("click", previa(false));
    el.querySelector("[data-test]").addEventListener("click", previa(true));
  }

  async function resolverCola(aprobar) {
    const ids = [...q("auto-queue").querySelectorAll("input:checked")].map((i) => i.value);
    if (!ids.length) throw new Error("Marca al menos uno.");
    const n = cuantos(ids.length, "recordatorio", "recordatorios");
    if (!(await confirmDialog(aprobar ? `Enviar ${n}\nSi alguno ya pagó, su recordatorio no sale.` : `Descartar ${n}\nNo se envía nada.`, { confirmLabel: aprobar ? "Enviar" : "Descartar" }))) return;
    await send("avisos/cola", "POST", { ids, aprobar });
    toast(aprobar ? "Están saliendo" : "Descartados");
    setTimeout(() => loadAvisos().catch(() => {}), aprobar ? 3000 : 0);
  }

  // ── Público ──
  async function loadPublico() {
    gente = await send("publico");
    q("pub-count").textContent = cuantos(gente.gente.length, "persona o empresa", "personas y empresas");
    q("pub-body").innerHTML = gente.gente.map((f) => `<tr data-state="${f.de.join(" ")}"><td><strong>${escHtml(f.nombre || "Sin nombre")}</strong><br><span class="small muted">${escHtml(f.email)}${f.celular ? `, ${escHtml(f.celular)}` : ""}</span></td>
      <td>${f.de.map((t) => escHtml(TIPO[t])).join(", ")}${f.origen ? `<br><span class="small muted">${escHtml(f.origen)}</span>` : ""}</td>
      <td>${f.cursos.map((k) => `${escHtml(k.titulo)}${k.vigente ? "" : ' <span class="small muted">(terminó)</span>'}`).join("<br>") || '<span class="muted">Ninguno</span>'}</td>
      <td>${f.baja ? pill([f.baja === "rebote" ? "Su correo no existe" : "Se dio de baja", "badge-danger"]) : f.autoriza ? pill(["Sí", "badge-active"]) : pill(["No lo ha autorizado", "badge-inactive"])}</td>
      <td><div class="row-actions">${f.persona_id ? `<button type="button" class="secondary small-btn" data-person="${f.persona_id}">Ver perfil</button>` : ""}
        ${f.de.some((t) => ["suscriptores", "interesados"].includes(t)) ? `<button type="button" class="ghost small-btn" data-drop="${escHtml(f.email)}">Quitar de la lista</button>` : ""}</div></td></tr>`).join("") || vacio(5, "Todavía no hay nadie.");
    filtrarPublico();
  }

  function filtrarPublico() {
    const busca = q("pub-search").value.trim().toLowerCase();
    const tipo = q("pub-type").value;
    [...q("pub-body").rows].forEach((f) => { f.hidden = !(f.textContent.toLowerCase().includes(busca) && (!tipo || (f.dataset.state || "").split(" ").includes(tipo))); });
  }

  function agregar() {
    ventana({
      titulo: "Agregar interesados",
      cuerpo: `<div class="form-grid">${area("lineas", "Una persona por línea", "", 7, "Por ejemplo: Rosa Díaz, rosa@correo.pe, 999 888 777. Puedes pegar dos columnas de Excel.")}
        ${entrada("origen", "De dónde salieron", "", 'type="text" maxlength="120" placeholder="Charla de marzo"', "full")}</div>
        <label class="student-invite"><input type="checkbox" name="autoriza"> Aceptaron recibir novedades por correo</label>`,
      guardar: "Agregar",
      onSubmit: async (_, form) => {
        const r = await send("publico", "POST", { lineas: form.elements.lineas.value, origen: form.elements.origen.value, autoriza: form.elements.autoriza.checked });
        toast(`${cuantos(r.nuevos, "persona nueva", "personas nuevas")}${r.repetidos ? `, ${r.repetidos} ya estaban` : ""}`);
        if (r.malas.length) toast(`Sin correo válido: ${r.malas.join("; ")}`, "error");
        await loadPublico();
      },
    });
  }

  function exportar() {
    const celda = (v) => `"${String(v ?? "").replace(/^[=+@-]/, "'$&").replace(/"/g, '""')}"`;
    const filas = [...q("pub-body").rows].map((f, i) => (f.hidden ? null : gente.gente[i])).filter(Boolean);
    const csv = ["Nombre,Correo,Celular,Relación,Cursos,Autoriza novedades", ...filas.map((f) => [f.nombre, f.email, f.celular, f.de.map((t) => TIPO[t]).join(" / "), f.cursos.map((k) => k.titulo).join(" / "), f.baja ? "Baja" : f.autoriza ? "Sí" : "No"].map(celda).join(","))].join("\r\n");
    const enlace = document.createElement("a");
    enlace.href = URL.createObjectURL(new Blob([`\ufeff${csv}`], { type: "text/csv" }));
    enlace.download = "publico.csv";
    enlace.click();
    setTimeout(() => URL.revokeObjectURL(enlace.href), 60000);
  }

  // ── Mensajes de contacto ──
  async function loadMensajes() {
    correo = await send("mensajes");
    const faltan = correo.filter((m) => m.status === "new").length;
    q("msg-count").textContent = faltan ? `${faltan} por responder` : "Todo respondido";
    q("msg-body").innerHTML = correo.map((m) => `<tr data-state="${m.status}"><td><strong>${escHtml(m.name)}</strong><br><span class="small muted">${escHtml(m.email)}${m.phone ? `, ${escHtml(m.phone)}` : ""}</span></td>
      <td>${m.subject ? `<strong>${escHtml(m.subject)}</strong><br>` : ""}<span class="mail-cut">${escHtml(m.message)}</span></td><td class="nowrap">${dia(m.created_at)}</td>
      <td>${pill(m.status === "new" ? ["Por responder", "badge-danger"] : [m.respuestas.length ? "Respondido" : "Atendido", "badge-active"])}</td>
      <td><div class="row-actions"><button type="button" class="secondary small-btn" data-msg="${m.id}">${m.status === "new" ? "Responder" : "Ver"}</button></div></td></tr>`).join("") || vacio(5, "Todavía no hay mensajes.");
    filtrarMensajes();
  }

  function filtrarMensajes() {
    const busca = q("msg-search").value.trim().toLowerCase();
    const estado = q("msg-state").value;
    [...q("msg-body").rows].forEach((f) => { f.hidden = !(f.textContent.toLowerCase().includes(busca) && (!estado || f.dataset.state === estado)); });
  }

  function abrirMensaje(m) {
    const el = ventana({
      titulo: m.subject || `Mensaje de ${m.name}`,
      cuerpo: `<p class="small">${escHtml([m.name, m.email, m.phone, dia(m.created_at)].filter(Boolean).join(", "))}</p><blockquote class="mail-quote">${escHtml(m.message)}</blockquote>
        ${m.respuestas.map((r) => `<h3>Respuesta de ${escHtml(r.quien)}, ${dia(r.created_at)}</h3><blockquote class="mail-quote">${escHtml(r.texto)}</blockquote>`).join("")}
        <div class="form-grid">${area("texto", "Tu respuesta", "", 6, "Le llega por correo con el diseño de Akatdemy. Si contesta, su respuesta llega al correo de la empresa.")}</div>
        <div class="row-actions mail-actions">${m.persona_id ? '<button type="button" class="ghost small-btn" data-profile>Ver su perfil</button>' : ""}<button type="button" class="ghost small-btn" data-done>${m.status === "new" ? "Marcar como atendido" : "Volver a dejar por responder"}</button>
          <button type="button" class="ghost small-btn" data-del>Eliminar</button></div>`,
      guardar: "Enviar respuesta",
      onSubmit: async ({ texto }) => { await send(`mensajes/${m.id}/responder`, "POST", { texto }); toast("Respuesta enviada"); await loadMensajes(); },
    });
    el.addEventListener("click", intentar(async (ev) => {
      const d = ev.target.dataset;
      if (!("profile" in d || "done" in d || "del" in d)) return;
      if ("del" in d) {
        if (!(await confirmDialog("Eliminar este mensaje\nTambién se borran sus respuestas."))) return;
        if (!(await apiFetch(`/api/contact/${m.id}`, { method: "DELETE" })).ok) throw new Error("No se pudo eliminar");
      }
      if ("done" in d) await send(`mensajes/${m.id}/atendido`, "PUT", { atendido: m.status === "new" });
      el.close();
      if ("profile" in d) openStudent(m.persona_id); else await loadMensajes();
    }));
  }

  function init() {
    q("camp-new").addEventListener("click", () => editarCampana());
    q("camp-body").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-camp]");
      if (b) await accionCampana(c.campanas.find((x) => x.id === Number(b.dataset.camp)), b.dataset.do);
    }));
    q("auto-body").addEventListener("click", (ev) => { const b = ev.target.closest("[data-auto]"); if (b) editarAviso(a.avisos.find((x) => x.clave === b.dataset.auto)); });
    q("auto-queue").addEventListener("click", (ev) => {
      const e = a.cola.find((x) => x.id === Number(ev.target.dataset.see));
      if (e) ventana({ titulo: e.asunto, cuerpo: `<p class="small">Para ${escHtml(e.nombre)}, ${escHtml(e.email)}</p>${marco(e.html, "Correo por aprobar")}` }).classList.add("mail-dialog");
    });
    q("auto-send").addEventListener("click", intentar(() => resolverCola(true)));
    q("auto-drop").addEventListener("click", intentar(() => resolverCola(false)));
    q("pub-add").addEventListener("click", agregar);
    q("pub-export").addEventListener("click", exportar);
    q("pub-search").addEventListener("input", filtrarPublico);
    q("pub-type").addEventListener("change", filtrarPublico);
    q("pub-body").addEventListener("click", intentar(async (ev) => {
      const { person, drop } = ev.target.dataset;
      if (person) openStudent(Number(person));
      if (drop) {
        if (!(await confirmDialog(`Quitar a ${drop}\nSale del boletín y de los interesados. Si tiene cuenta o compras, se conservan.`, { confirmLabel: "Quitar" }))) return;
        await send("publico/quitar", "POST", { email: drop });
        await loadPublico();
      }
    }));
    q("msg-search").addEventListener("input", filtrarMensajes);
    q("msg-state").addEventListener("change", filtrarMensajes);
    q("msg-body").addEventListener("click", (ev) => { const m = correo.find((x) => x.id === Number(ev.target.dataset.msg)); if (m) abrirMensaje(m); });
  }

  return { init, loadPublico, loadMensajes, loadComunicaciones: async () => { await Promise.all([loadCampanas(), loadAvisos()]); } };
}
