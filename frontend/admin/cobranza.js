// Comprobantes: lo que falta emitir, los borradores y lo emitido. Los montos llegan en céntimos.
import { confirmDialog, toast } from "./ui.js?v=20270108";

import { createKit, dia, orden, q, soles } from "./piezas.js?v=20270108";

const TIPO = { factura: "Factura", boleta: "Boleta", nota_credito: "Nota de crédito" };
const COMPROBANTE = {
  borrador: ["Borrador", "badge-inactive"], enviando: ["Sin respuesta", "badge-danger"], emitido: ["Emitido", "badge-active"],
  rechazado: ["Rechazado", "badge-danger"], por_verificar: ["Sin respuesta", "badge-danger"],
};

export function createBillingSections({ apiFetch, escHtml, goTo }) {
  const { pill, vacio, entrada, lista, send, descargar, intentar, ventana, archivos, subir } = createKit({ apiFetch, escHtml });
  let pedidos = [], comprobantes = [], motivos = [], emisor = {}, cobros = {}, modo = "";

  // Con el documento completo, trae nombre, dirección y correo. No pisa lo que alguien escribió
  function completarDoc(form) {
    const f = form.elements;
    const campos = { nombre: f.cliente_nombre, direccion: f.cliente_direccion, email: f.cliente_email };
    const puesto = {};
    const nota = document.createElement("span");
    nota.className = "small muted";
    nota.setAttribute("role", "status");
    f.cliente_doc.closest(".field").append(nota);
    let ultimo = "";
    const buscar = async () => {
      const doc = f.cliente_doc.value.trim();
      const listo = f.tipo.value === "factura" ? /^\d{11}$/.test(doc) : doc.length >= (f.cliente_tipo_doc.value === "DNI" ? 8 : 6);
      if (doc === ultimo) return;
      ultimo = doc;
      nota.textContent = "";
      const d = listo ? await send("autocompletar", "POST", { documento: doc }).catch(() => ({})) : {};
      if (doc !== f.cliente_doc.value.trim()) return; // llegó tarde: ya cambió el número
      Object.entries(campos).forEach(([k, el]) => {
        if (el.value && el.value !== puesto[k]) return;
        if (d[k] || puesto[k]) el.value = puesto[k] = d[k] || "";
      });
      nota.textContent = d.nombre ? `${d.nombre}, según ${d.de}. ${d.aviso || ""}`.trim() : listo ? "No lo tenemos: completa sus datos y quedan guardados." : "";
    };
    f.cliente_doc.addEventListener("input", buscar);
    return buscar;
  }

  const sinComprobante = (p) => p.total > 0 && !p.comprobante && !p.comprobante_anterior;
  const traerPedidos = async () => { ({ pedidos } = await send("cobranzas")); };

  // A quién se le emite, con lo que ya sabemos del pedido
  function clienteDe(p, tipo = p.tipo === "factura" ? "factura" : "boleta") {
    const suyo = String(p.taxpayer_id || "");
    const factura = tipo === "factura";
    return {
      tipo,
      cliente_tipo_doc: (suyo.length !== 11 && p.taxpayer_doc_type) || p.tipo_doc || "DNI",
      cliente_doc: factura ? p.ruc || (suyo.length === 11 ? suyo : "") : suyo.length === 11 ? p.num_doc || "" : suyo || p.num_doc || "",
      cliente_nombre: factura ? p.empresa || (suyo.length === 11 && p.taxpayer_name) || "" : (suyo.length !== 11 && p.taxpayer_name) || p.alumno,
      cliente_direccion: (factura && p.empresa_direccion) || "",
      cliente_email: (factura && p.empresa_email) || p.email || "",
    };
  }

  function faltaPara(p) {
    const c = clienteDe(p);
    if (c.tipo === "factura") return !/^\d{11}$/.test(c.cliente_doc) ? "Falta un RUC válido" : !c.cliente_nombre ? "Falta la razón social" : "";
    return !c.cliente_doc ? `Falta su ${c.cliente_tipo_doc === "DNI" ? "DNI" : "documento"}` : c.cliente_tipo_doc === "DNI" && !/^\d{8}$/.test(c.cliente_doc) ? "Su DNI no tiene 8 dígitos" : "";
  }

  // Comprobante de un pedido, o de una venta que no pasó por la web (id vacío). Con `borrador` se edita ese. Al guardar se pasa a emitir
  async function facturar(id = "", { borrador = null, alTerminar } = {}) {
    await traerPedidos();
    const libres = pedidos.filter(sinComprobante);
    const suyos = borrador ? borrador.lineas.map((l) => l.order_id).filter(Boolean) : [];
    ventana({
      titulo: borrador ? "Editar borrador" : "Nuevo comprobante",
      cuerpo: `<div class="form-grid">
        ${borrador ? "" : `<div class="field full"><label for="bill-pedido">Qué se cobra</label><select id="bill-pedido" name="pedido" class="form-select">
          <option value="">Otra venta, sin pedido en la web</option>${libres.map((p) => `<option value="${p.id}"${p.id === id ? " selected" : ""}>${orden(p.id)}, ${escHtml(p.alumno)}, ${escHtml(p.curso)}, ${soles(p.total)}</option>`).join("")}</select></div>`}
        ${entrada("concepto", "Descripción", "", 'type="text" maxlength="250" placeholder="Curso, asesoría…"')}
        ${entrada("monto", "Total con IGV (S/)", "", 'type="text" inputmode="decimal"')}
        ${lista("tipo", "Tipo", { boleta: "Boleta", factura: "Factura" }, "boleta")}
        ${lista("cliente_tipo_doc", "Documento", { DNI: "DNI", CE: "Carné de extranjería", PASAPORTE: "Pasaporte" }, "DNI")}
        ${entrada("cliente_doc", "Número de documento", "", 'type="text" maxlength="15"')}
        ${entrada("cliente_nombre", "Nombre o razón social", "", 'type="text" maxlength="200"')}
        ${entrada("cliente_direccion", "Dirección", "", 'type="text" maxlength="200"')}
        ${entrada("cliente_email", "Correo para enviarlo", "", 'type="email"')}
        ${lista("forma_pago", "Forma de pago", { contado: "Contado", credito: "Crédito" }, "contado")}
        ${entrada("vence_at", "Vence", "", 'type="date"')}
        ${entrada("orden_compra", "Orden de compra", "", 'type="text" maxlength="20"')}</div>
        <div data-joins></div><div data-lines></div>
        <label class="student-invite"><input type="checkbox" name="solo_borrador"> Guardar solo como borrador, sin emitir todavía</label>`,
      guardar: "Continuar",
      alAbrir: (form) => {
        const f = form.elements;
        const campo = (nombre) => f[nombre].closest(".field");
        const elegido = () => libres.find((x) => x.id === Number(f.pedido?.value));
        const conPedido = () => (borrador ? suyos.length > 0 : !!f.pedido.value);
        // Qué dirá cada línea. Vacío usa el texto de siempre, que se ve como ejemplo
        const lineas = () => {
          const caja = form.querySelector("[data-lines]");
          const previo = Object.fromEntries([...caja.querySelectorAll("[data-line]")].map((x) => [x.dataset.line, x.value]));
          const filas = borrador ? borrador.lineas.filter((l) => l.order_id).map((l) => ({ id: l.order_id, texto: l.descripcion, total: l.total }))
            : [elegido(), ...[...form.querySelectorAll("[data-join]:checked")].map((x) => libres.find((p) => p.id === Number(x.value)))].filter(Boolean)
              .map((p) => ({ id: p.id, texto: "", ejemplo: `Curso: ${p.curso}${f.tipo.value === "factura" ? ` - ${p.alumno}` : ""}`, total: p.total }));
          caja.innerHTML = filas.length ? `<h3>Descripción en el comprobante</h3>${filas.map((l) => `<div class="field"><label for="bill-line-${l.id}">${orden(l.id)}, ${soles(l.total)}</label><input type="text" id="bill-line-${l.id}" data-line="${l.id}" maxlength="250" value="${escHtml(previo[l.id] ?? l.texto)}" placeholder="${escHtml(l.ejemplo || "")}"></div>`).join("")}` : "";
        };
        const ajustar = () => {
          const factura = f.tipo.value === "factura";
          campo("concepto").hidden = campo("monto").hidden = conPedido();
          campo("cliente_tipo_doc").hidden = factura;
          campo("forma_pago").hidden = campo("orden_compra").hidden = !factura;
          campo("vence_at").hidden = !factura || f.forma_pago.value !== "credito";
          form.querySelector('label[for="bill-cliente_doc"]').textContent = factura ? "RUC" : "Número de documento";
          lineas();
        };
        const buscarDoc = completarDoc(form);
        const cliente = () => {
          const p = elegido();
          Object.entries(p ? clienteDe(p, f.tipo.value) : { cliente_doc: "", cliente_nombre: "", cliente_direccion: "", cliente_email: "" }).forEach(([k, v]) => { f[k].value = v; });
          buscarDoc();
        };
        const elegir = () => {
          const p = elegido();
          f.tipo.value = p?.tipo === "factura" ? "factura" : "boleta";
          cliente();
          f.vence_at.value = p?.vence_at || "";
          // Una empresa puede pagar a varios alumnos en una sola factura
          const juntos = p ? libres.filter((x) => x.id !== p.id && (x.persona_id === p.persona_id || (p.empresa_id && x.empresa_id === p.empresa_id))) : [];
          form.querySelector("[data-joins]").innerHTML = juntos.length ? `<fieldset class="bill-join"><legend>Incluir también</legend>${juntos.map((x) => `<label><input type="checkbox" data-join value="${x.id}"> ${orden(x.id)}, ${escHtml(x.alumno)}, ${escHtml(x.curso)}, ${soles(x.total)}</label>`).join("")}</fieldset>` : "";
        };
        form.addEventListener("change", (ev) => { if (ev.target.matches("[data-line]")) return; if (ev.target === f.pedido) elegir(); if (ev.target === f.tipo && !borrador) cliente(); ajustar(); });
        if (borrador) {
          ["tipo", "cliente_doc", "cliente_nombre", "cliente_direccion", "cliente_email", "forma_pago", "vence_at", "orden_compra"].forEach((k) => { f[k].value = borrador[k] || ""; });
          if (borrador.cliente_tipo_doc !== "RUC") f.cliente_tipo_doc.value = borrador.cliente_tipo_doc;
          if (!suyos.length) { f.concepto.value = borrador.lineas[0].descripcion; f.monto.value = (borrador.total / 100).toFixed(2); }
        } else elegir();
        ajustar();
      },
      onSubmit: async ({ pedido, solo_borrador: soloBorrador, ...d }, form) => {
        const extra = [...form.querySelectorAll("[data-join]:checked")].map((x) => Number(x.value));
        const detalles = Object.fromEntries([...form.querySelectorAll("[data-line]")].filter((x) => x.value.trim()).map((x) => [x.dataset.line, x.value.trim()]));
        const cuerpo = { ...d, detalles, pedidos: borrador ? suyos : pedido ? [Number(pedido), ...extra] : [] };
        const { id: nuevo } = borrador ? await send(`comprobantes/${borrador.id}`, "PUT", cuerpo) : await send("comprobantes", "POST", cuerpo);
        // Cuando esta ventana ya se cerró, sigue la confirmación de emitir
        setTimeout(intentar(async () => {
          await loadComprobantes();
          if (soloBorrador || !(await acciones.emitir(comprobantes.find((c) => c.id === nuevo)))) toast("Quedó como borrador en Comprobantes");
          await alTerminar?.();
        }));
      },
    });
  }

  // Varios a la vez: cada pedido con su propio comprobante
  async function emitirVarios() {
    const elegidos = [...q("bill-todo-body").querySelectorAll("input:checked")].map((x) => pedidos.find((p) => p.id === Number(x.value))).filter(Boolean);
    if (!elegidos.length) return;
    const real = modo === "real";
    const total = soles(elegidos.reduce((t, p) => t + p.total, 0));
    if (!(await confirmDialog(`${real ? "Emitir a SUNAT" : "Emitir de prueba"} ${elegidos.length} ${elegidos.length === 1 ? "comprobante" : "comprobantes"}\nUno por venta, por ${total} en total. ${real ? "Una vez aceptados solo se corrigen con notas de crédito." : "No llegan a SUNAT y puedes borrarlos."}`, { confirmLabel: real ? "Emitir" : "Emitir de prueba", danger: false }))) return;
    const boton = q("bill-todo-emit");
    boton.disabled = true;
    const malos = [];
    for (const [i, p] of elegidos.entries()) {
      boton.textContent = `Emitiendo ${i + 1} de ${elegidos.length}`;
      try {
        const { id } = await send("comprobantes", "POST", { ...clienteDe(p), pedidos: [p.id] });
        const r = await send(`comprobantes/${id}/emitir`, "POST");
        if (r.estado !== "emitido") malos.push(`${p.alumno}: ${r.respuesta}`);
      } catch (err) { malos.push(`${p.alumno}: ${err.message}`); }
    }
    boton.disabled = false;
    await loadComprobantes();
    toast(malos.length ? `${elegidos.length - malos.length} emitidos. Revisa ${malos.join(" ")}` : `${elegidos.length} ${elegidos.length === 1 ? "emitido" : "emitidos"}`, malos.length ? "error" : "ok");
  }

  function contarElegidos() {
    const n = q("bill-todo-body").querySelectorAll("input:checked").length;
    q("bill-todo-emit").hidden = !n;
    q("bill-todo-emit").textContent = `Emitir ${n} ${n === 1 ? "elegido" : "elegidos"}`;
  }

  function pintarPorEmitir() {
    const libres = pedidos.filter(sinComprobante);
    const listos = libres.filter((p) => p.estado === "pagado");
    q("bill-todo-tab").textContent = `Por emitir (${listos.length})`;
    q("bill-todo-body").innerHTML = libres.map((p) => {
      const c = clienteDe(p);
      const falta = faltaPara(p);
      return `<tr data-state="${p.estado === "pagado" ? "pagado" : "debe"}">
        <td>${falta ? "" : `<input type="checkbox" value="${p.id}" aria-label="Elegir ${escHtml(p.alumno)}">`}</td>
        <td><strong>${escHtml(p.alumno)}</strong><br><span class="small muted">${orden(p.id)}, ${escHtml(p.curso)}</span></td>
        <td>${TIPO[c.tipo]}<br><span class="small muted">${escHtml([c.cliente_doc, c.cliente_nombre].filter(Boolean).join(", "))}</span></td>
        <td class="nowrap">${soles(p.total)}</td>
        <td>${p.estado === "pagado" ? pill(["Pagado", "badge-active"]) : pill(["Aún no paga", "badge-inactive"])}${falta ? `<br><span class="small bill-warn">${falta}</span>` : ""}</td>
        <td><button type="button" class="secondary small-btn" data-invoice="${p.id}">${falta ? "Completar" : "Emitir"}</button></td></tr>`;
    }).join("") || vacio(6, "Todas las ventas tienen su comprobante.");
    contarElegidos();
  }

  // ── Comprobantes ───────────────────────────────────────────────────────────

  async function loadComprobantes() {
    const [datos] = await Promise.all([send("comprobantes"), traerPedidos()]);
    ({ comprobantes, motivos, emisor, modo, cobros } = datos);
    pintarPorEmitir();
    q("bill-mode").hidden = modo === "real";
    q("bill-docs-body").innerHTML = comprobantes.map((c) => {
      const [accion, texto] = ["borrador", "rechazado"].includes(c.estado) ? ["emitir", "Emitir"] : ["por_verificar", "enviando"].includes(c.estado) ? ["verificar", "Verificar"]
        : c.modo === "real" && !c.enviado_at ? ["enviar", "Enviar"] : ["pdf", "PDF"];
      return `<tr data-state="${c.estado === "enviando" ? "por_verificar" : c.estado}">
        <td class="nowrap"><strong>${c.numero || "Sin número"}</strong><br><span class="small muted">${TIPO[c.tipo]}${c.ref_numero ? ` de ${c.ref_numero}` : ""}${c.origen === "sol" ? ", con Clave SOL" : ""}</span></td>
        <td class="nowrap">${c.fecha_emision ? dia(c.fecha_emision) : ""}</td>
        <td>${escHtml(c.cliente_nombre)}<br><span class="small muted">${c.cliente_tipo_doc} ${escHtml(c.cliente_doc)}</span></td>
        <td>${escHtml(c.detalle || "")}</td>
        <td class="nowrap">${c.tipo === "nota_credito" ? "−" : ""}${soles(c.total)}</td>
        <td class="small">${c.cobro ? escHtml(cobros[c.cobro]) : ""}</td>
        <td>${estadoDe(c)}</td>
        <td><div class="row-actions">${c.origen === "sol" && !c.tiene_xml && accion === "pdf" ? "" : `<button type="button" class="secondary small-btn" data-doc="${c.id}" data-do="${accion}">${texto}</button>`}
          <button type="button" class="ghost small-btn" data-doc="${c.id}" data-do="abrir">Abrir</button></div></td></tr>`;
    }).join("") || vacio(8, "Todavía no hay comprobantes. Emite uno desde «Por emitir» o importa el XML de uno que ya emitiste en SUNAT.");
  }

  const estadoDe = (c) => `${pill(COMPROBANTE[c.estado])}${c.modo === "simulado" ? '<br><span class="small muted">Prueba</span>' : ""}
    ${c.acreditado ? `<br><span class="small muted">${c.acreditado >= c.total ? "Anulado con nota" : `Con nota por ${soles(c.acreditado)}`}</span>` : ""}
    ${c.enviado_at ? `<br><span class="small muted">Enviado ${dia(c.enviado_at)}</span>` : ""}
    ${c.estado !== "emitido" && c.respuesta ? `<br><span class="small muted">${escHtml(c.respuesta)}</span>` : ""}`;

  // Todo lo que se puede hacer con un comprobante, explicado, en un solo lugar
  function verDoc(c, alTerminar) {
    const real = c.modo === "real", emitido = c.estado === "emitido", libre = c.estado === "borrador" && !c.numero;
    const sinPdf = c.origen === "sol" && !c.tiene_xml;
    const actos = [
      ["borrador", "rechazado"].includes(c.estado) && ["emitir", real || modo === "real" ? "Emitir a SUNAT" : "Emitir de prueba", "secondary"],
      libre && c.tipo !== "nota_credito" && ["editar", "Editar"],
      libre && ["sol", "Emitir con Clave SOL"],
      ["por_verificar", "enviando"].includes(c.estado) && ["verificar", "Verificar en SUNAT", "secondary"],
      !sinPdf && ["pdf", "Descargar PDF"],
      emitido && !sinPdf && ["xml", "Descargar XML"],
      emitido && real && ["enviar", c.enviado_at ? "Enviar otra vez" : "Enviar por correo", "secondary"],
      emitido && c.tipo !== "nota_credito" && c.acreditado < c.total && ["nota", "Anular o corregir con nota"],
      libre ? ["descartar", "Descartar borrador", "danger"] : c.modo === "simulado" && c.origen !== "sol" && ["descartar", "Borrar prueba", "danger"],
      c.origen === "sol" && !c.acreditado && ["quitar", "Quitar registro", "danger"],
    ].filter(Boolean);
    const datos = [["Cliente", c.cliente_nombre], [c.cliente_tipo_doc, c.cliente_doc], ["Correo", c.cliente_email], ["Detalle", c.detalle], ["Emisión", c.fecha_emision && dia(c.fecha_emision)], ["Vence", c.vence_at && dia(c.vence_at)],
      ["Corrige", c.ref_numero], ["Motivo", c.motivo], ["Valor de venta", soles(c.base)], ["IGV", soles(c.igv)], ["Total", soles(c.total)], ["Cobro", c.cobro && cobros[c.cobro]]].filter(([, v]) => v);
    const el = ventana({
      titulo: `${TIPO[c.tipo]} ${c.numero || "en borrador"}`,
      cuerpo: `<p>${estadoDe(c)}</p><dl class="bill-copy bill-data">${datos.map(([k, v]) => `<div><dt>${escHtml(k)}</dt><dd>${escHtml(v)}</dd></div>`).join("")}</dl>
        ${c.archivos.length ? `<div class="row">${archivos(c.archivos)}</div>` : ""}
        <div class="row bill-acts">${actos.map(([a, t, clase = "ghost"]) => `<button type="button" class="${clase} small-btn" data-act="${a}">${t}</button>`).join("")}</div>
        ${emitido ? '<p class="small">Lo emitido no se edita. Si algo está mal, se anula o corrige con una nota de crédito y se emite otro.</p>' : ""}`,
    });
    el.addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-act], [data-file]");
      if (!b) return;
      if (b.dataset.file) return descargar(`archivos/${b.dataset.file}`, b.dataset.name);
      b.disabled = true;
      try {
        const queda = ["pdf", "xml"].includes(b.dataset.act);
        if (!queda) el.close();
        await acciones[b.dataset.act](c, alTerminar);
        if (!queda) await alTerminar?.();
      } finally { b.disabled = false; }
    }));
  }

  const acciones = {
    abrir: (c, alTerminar) => verDoc(c, alTerminar),
    editar: async (c, alTerminar) => facturar("", { borrador: await send(`comprobantes/${c.id}`), alTerminar }),
    pdf: (c) => descargar(`comprobantes/${c.id}/pdf`, `${c.numero || "borrador"}.pdf`),
    xml: (c) => descargar(`comprobantes/${c.id}/xml`, `${c.numero}.xml`),
    async emitir(c) {
      const { errores, avisos, modo } = await send(`comprobantes/${c.id}/revision`);
      if (errores.length) throw new Error(errores.join(" "));
      const real = modo === "real";
      const texto = [real ? "Emitir a SUNAT" : "Emitir de prueba", `${TIPO[c.tipo]} a ${c.cliente_nombre} por ${soles(c.total)}.`,
        real ? "Una vez aceptada solo se corrige con una nota de crédito." : "No se envía a SUNAT ni sirve como comprobante.", ...avisos].join("\n");
      if (!(await confirmDialog(texto, { confirmLabel: real ? "Emitir" : "Emitir de prueba", danger: false }))) return false;
      const r = await send(`comprobantes/${c.id}/emitir`, "POST");
      toast(r.estado === "emitido" ? `${real ? "Emitido" : "Prueba emitida"}: ${r.numero}` : r.respuesta, r.estado === "emitido" ? "ok" : "error");
      await loadComprobantes();
      return true;
    },
    async verificar(c) {
      const r = await send(`comprobantes/${c.id}/verificar`, "POST");
      toast(r.estado === "emitido" ? "SUNAT lo tiene aceptado" : r.respuesta, r.estado === "emitido" ? "ok" : "error");
      await loadComprobantes();
    },
    async descartar(c) {
      if (!(await confirmDialog(c.numero ? `Borrar la prueba ${c.numero}\nNunca llegó a SUNAT. También se borran sus notas de prueba.` : "Descartar este borrador\nEl pedido quedará sin comprobante.", { confirmLabel: c.numero ? "Borrar" : "Descartar" }))) return;
      await send(`comprobantes/${c.id}`, "DELETE");
      await loadComprobantes();
    },
    // La clave se escribe solo en la página de SUNAT; aquí se trae el resultado
    sol: (c) => {
      const datos = [["Comprobante", TIPO[c.tipo]], [c.cliente_tipo_doc, c.cliente_doc], ["Cliente", c.cliente_nombre], ["Detalle", c.detalle], ["Valor de venta", soles(c.base)], ["IGV", soles(c.igv)], ["Total", soles(c.total)],
        ...(c.ref_numero ? [["Corrige", c.ref_numero], ["Motivo", c.motivo]] : [])].filter(([, v]) => v);
      const el = ventana({
        titulo: "Emitir con Clave SOL",
        cuerpo: `<ol class="bill-steps"><li>Entra al portal de SUNAT con tu Clave SOL y emite el comprobante con estos datos.
            <dl class="bill-copy">${datos.map(([k, v]) => `<div><dt>${escHtml(k)}</dt><dd>${escHtml(v)}</dd><button type="button" class="link-btn" data-copy="${escHtml(String(v).replace(/^S\/ |,(?=\d{3})/g, ""))}">Copiar</button></div>`).join("")}</dl>
            <a class="btn secondary small-btn" href="https://www.sunat.gob.pe/sol.html" target="_blank" rel="noopener">Abrir SUNAT</a></li>
          <li>Descarga el XML y súbelo aquí. Con él se completan el número y la fecha.
            <div class="form-grid">${entrada("archivo", "XML de SUNAT", "", 'type="file" accept=".xml"', "full")}${entrada("adjunto", "PDF de SUNAT (opcional)", "", 'type="file" accept=".pdf"', "full")}</div></li></ol>
          <details><summary>No tengo el XML</summary><div class="form-grid">${entrada("numero", "Número", "", 'type="text" maxlength="13" placeholder="E001-25"')}${entrada("fecha", "Fecha de emisión", "", 'type="date"')}</div></details>`,
        guardar: "Registrar como emitido",
        onSubmit: async (_, form) => {
          const d = new FormData(form);
          if (!form.elements.archivo.files.length) d.delete("archivo");
          d.delete("adjunto");
          const r = await send(`comprobantes/${c.id}/sol`, "POST", d);
          toast(`Registrado: ${r.numero}`);
          await subir(`comprobantes/${c.id}/archivos`, form.elements.adjunto).catch((err) => toast(`Falta su PDF: ${err.message}`, "error"));
          await loadComprobantes();
        },
      });
      el.addEventListener("click", intentar(async (ev) => {
        const b = ev.target.closest("[data-copy]");
        if (!b) return;
        await navigator.clipboard.writeText(b.dataset.copy);
        b.textContent = "Copiado";
      }));
    },
    async quitar(c) {
      if (!(await confirmDialog(`Quitar ${c.numero} de la plataforma\nEn SUNAT sigue emitido. Úsalo solo si lo registraste por error.`, { confirmLabel: "Quitar" }))) return;
      await send(`comprobantes/${c.id}/registro`, "DELETE");
      await loadComprobantes();
    },
    enviar: (c) => ventana({
      titulo: `Enviar ${c.numero}`, cuerpo: `<p class="small">Va con el PDF y el XML adjuntos.</p>${entrada("email", "Correo", c.cliente_email, 'type="email"')}`, guardar: "Enviar",
      onSubmit: async (d) => {
        const r = await send(`comprobantes/${c.id}/enviar`, "POST", d);
        toast(`Enviado a ${r.enviado_a}`);
        await loadComprobantes();
      },
    }),
    nota: (c) => ventana({
      titulo: `Nota de crédito para ${c.numero}`,
      cuerpo: `<p class="small">Se guarda como borrador. Queda ${soles(c.total - c.acreditado)} por corregir.</p><div class="form-grid">
        ${lista("motivo_codigo", "Motivo", Object.fromEntries(motivos.map((m) => [m.codigo, m.nombre])), "01")}
        ${entrada("monto", "Monto (S/)", "", 'type="text" inputmode="decimal"')}
        ${entrada("motivo", "Explicación", "", 'type="text" maxlength="200"', "full")}</div>`,
      guardar: "Guardar borrador",
      alAbrir: (form) => {
        const ajustar = () => { form.elements.monto.closest(".field").hidden = motivos.find((m) => m.codigo === form.elements.motivo_codigo.value).total; };
        form.addEventListener("change", ajustar);
        ajustar();
      },
      onSubmit: async (d) => {
        await send(`comprobantes/${c.id}/nota`, "POST", d);
        toast("Borrador guardado");
        await loadComprobantes();
      },
    }),
  };

  async function importar(id, alTerminar) {
    await traerPedidos();
    const libres = pedidos.filter(sinComprobante);
    ventana({
      titulo: "Importar XML de SUNAT",
      cuerpo: `<p class="small">Para comprobantes que ya emitiste en el portal con tu Clave SOL.</p>${entrada("archivo", "Archivo XML", "", 'type="file" accept=".xml"')}
        ${libres.length ? `<fieldset class="bill-join"><legend>¿A qué pedidos corresponde?</legend>${libres.map((p) => `<label><input type="checkbox" name="pedidos" value="${p.id}"${p.id === id ? " checked" : ""}> ${orden(p.id)}, ${escHtml(p.alumno)}, ${soles(p.total)}</label>`).join("")}</fieldset><p class="small muted">Déjalo sin marcar si es una nota de crédito o una venta que no está en la web.</p>` : ""}`,
      guardar: "Importar",
      onSubmit: async (_, form) => {
        await send("comprobantes/importar", "POST", new FormData(form));
        toast("Comprobante registrado");
        await loadComprobantes();
        await alTerminar?.();
      },
    });
  }

  const editarEmisor = () => ventana({
    titulo: "Datos del emisor",
    cuerpo: `<p class="small">Salen en todos los comprobantes, tal como están en SUNAT.</p><div class="form-grid">
      ${entrada("ruc", "RUC", emisor.ruc, 'type="text" maxlength="11"')}${entrada("razon_social", "Razón social", emisor.razon_social)}
      ${entrada("nombre_comercial", "Nombre comercial", emisor.nombre_comercial)}${entrada("direccion", "Dirección fiscal", emisor.direccion)}
      ${entrada("distrito", "Distrito", emisor.distrito)}${entrada("provincia", "Provincia", emisor.provincia)}
      ${entrada("departamento", "Departamento", emisor.departamento)}${entrada("ubigeo", "Ubigeo", emisor.ubigeo, 'type="text" maxlength="6"')}</div>`,
    guardar: "Guardar",
    onSubmit: async (d) => {
      await send("emisor", "PUT", d);
      toast("Datos guardados");
      await loadComprobantes();
    },
  });

  function init() {
    q("bill-todo-body").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-invoice]");
      if (b) await facturar(Number(b.dataset.invoice));
    }));
    q("bill-todo-body").addEventListener("change", contarElegidos);
    q("bill-todo-emit").addEventListener("click", intentar(emitirVarios));
    q("bill-docs-body").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-doc]");
      if (!b) return;
      b.disabled = true; // un doble clic no emite dos veces
      try {
        await acciones[b.dataset.do](comprobantes.find((c) => c.id === Number(b.dataset.doc)));
      } finally {
        b.disabled = false;
      }
    }));
    q("bill-new").addEventListener("click", intentar(() => facturar()));
    q("bill-issuer").addEventListener("click", editarEmisor);
    q("bill-import").addEventListener("click", intentar(() => importar()));
  }

  // Desde el buscador: deja la tabla filtrada en ese comprobante
  async function findDoc(titulo) {
    const campo = document.querySelector('[data-filter-table="bill-docs-body"]');
    campo.value = titulo.replace(/^Borrador, /, "").replace(/^(\w+)-(\d+), .*/, (_, serie, n) => `${serie}-${n.padStart(8, "0")}`);
    document.querySelector('[data-filter-state="bill-docs-body"]').value = "";
    document.querySelector('[data-tab="bill-tab-docs"]').click();
    await loadComprobantes();
    campo.dispatchEvent(new Event("input", { bubbles: true }));
  }

  // Desde una venta: su comprobante, sin pasar por la lista
  async function abrir(id, alTerminar) {
    await loadComprobantes();
    const c = comprobantes.find((x) => x.id === id);
    if (c) verDoc(c, alTerminar);
  }

  return { init, findDoc, loadComprobantes, facturar, importar, abrir };
}
