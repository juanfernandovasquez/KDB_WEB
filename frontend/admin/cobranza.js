// Cobranzas y comprobantes. Los montos llegan en céntimos.
import { confirmDialog, toast } from "./ui.js?v=20261231";

import { createKit, dia, orden, q, soles } from "./piezas.js?v=20270102";

const COBRO = {
  por_verificar: ["Por verificar", "badge-inactive"], vencido: ["Vencido", "badge-danger"], debe: ["Por cobrar", "badge-inactive"],
  parcial: ["Pago parcial", "badge-inactive"], pagado: ["Pagado", "badge-active"],
};
const PAGO = { por_verificar: "Por verificar", confirmado: "Confirmado", rechazado: "Rechazado" };
const TIPO = { factura: "Factura", boleta: "Boleta", nota_credito: "Nota de crédito" };
const COMPROBANTE = {
  borrador: ["Borrador", "badge-inactive"], enviando: ["Sin respuesta", "badge-danger"], emitido: ["Emitido", "badge-active"],
  rechazado: ["Rechazado", "badge-danger"], por_verificar: ["Sin respuesta", "badge-danger"],
};

export function createBillingSections({ apiFetch, escHtml, goTo }) {
  const { pill, vacio, entrada, lista, send, descargar, intentar, ventana, archivos, subir } = createKit({ apiFetch, escHtml });
  let pedidos = [], medios = {}, hoy = "", comprobantes = [], motivos = [], emisor = {}, cobros = {};

  // ── Cobranzas ──────────────────────────────────────────────────────────────

  async function loadCobranzas() {
    ({ pedidos, medios, hoy } = await send("cobranzas"));
    const suma = (estados) => pedidos.filter((p) => estados.includes(p.estado)).reduce((t, p) => t + p.saldo, 0);
    q("bill-due").textContent = soles(suma(["debe", "parcial", "vencido", "por_verificar"]));
    q("bill-overdue").textContent = soles(suma(["vencido"]));
    q("bill-check").textContent = pedidos.filter((p) => p.estado === "por_verificar").length;
    q("bill-orders-body").innerHTML = pedidos.map((p) => `<tr data-state="${p.estado}">
      <td class="nowrap">${orden(p.id)}<br><span class="small muted">${dia(p.created_at)}</span></td>
      <td><strong>${escHtml(p.alumno)}</strong><br><span class="small muted">${escHtml(p.empresa || p.email)}</span></td>
      <td>${escHtml(p.curso)}</td>
      <td class="nowrap">${soles(p.total)}${p.saldo && p.pagado ? `<br><span class="small muted">Debe ${soles(p.saldo)}</span>` : ""}</td>
      <td>${pill(COBRO[p.estado])}${p.saldo && p.vence_at ? `<br><span class="small muted">Vence ${dia(p.vence_at)}</span>` : ""}</td>
      <td>${p.comprobante ? `${TIPO[p.comprobante.tipo]} ${p.comprobante.correlativo ? `${p.comprobante.serie}-${p.comprobante.correlativo}` : "en borrador"}${p.comprobante.modo === "simulado" ? '<br><span class="small muted">Prueba</span>' : ""}`
        : p.comprobante_anterior ? `${escHtml(p.comprobante_anterior)}<br><span class="small muted">Hecho por fuera</span>` : '<span class="muted">Falta</span>'}</td>
      <td><div class="row-actions"><button type="button" class="secondary small-btn" data-order="${p.id}">Pagos</button>
        ${!sinComprobante(p) ? "" : `<button type="button" class="ghost small-btn" data-invoice="${p.id}">Emitir comprobante</button>`}</div></td>
    </tr>`).join("") || vacio(7, "Todavía no hay pedidos con costo.");
  }

  // De la compra al curso: qué paso falta
  function recorrido(p) {
    const ok = p.pagos.filter((x) => x.estado === "confirmado");
    const pasos = [["Pago", !p.saldo], ["Comprobante", !!p.comprobante_anterior || (p.comprobante?.estado === "emitido" && p.comprobante.modo === "real")],
      ["Banco", !p.saldo && ok.length > 0 && ok.every((x) => x.movimiento_id || x.medio === "efectivo")], ["Acceso al curso", !!p.matriculado]];
    return `<ol class="bill-path">${pasos.map(([t, hecho]) => `<li class="${hecho ? "done" : ""}">${t}<span class="small">${hecho ? "Listo" : "Pendiente"}</span></li>`).join("")}</ol>`;
  }

  function verPagos(id) {
    const p = pedidos.find((x) => x.id === id);
    if (!p) return toast("Ese pedido no tiene costo: no hay pagos que ver.");
    const filas = p.pagos.map((x) => `<li>
      <div><strong>${soles(x.monto)}</strong> · ${medios[x.medio]} · ${dia(x.fecha)}<br>
        <span class="small muted">${PAGO[x.estado]}${x.operacion ? ` · Operación ${escHtml(x.operacion)}` : ""}${x.movimiento_id ? " · Está en el banco" : ""}</span></div>
      <div class="row-actions">
        ${x.constancia_url ? `<a class="btn ghost small-btn" href="${escHtml(x.constancia_url)}" target="_blank" rel="noopener">Constancia</a>` : ""}
        ${x.estado === "por_verificar" ? `<button type="button" class="secondary small-btn" data-pay="${x.id}" data-to="confirmado">Confirmar y dar acceso</button><button type="button" class="ghost small-btn" data-pay="${x.id}" data-to="rechazado">Rechazar</button>` : ""}
        ${x.estado === "confirmado" && !x.movimiento_id ? `<button type="button" class="ghost small-btn" data-pay="${x.id}" data-to="por_verificar">Deshacer</button>` : ""}
      </div></li>`).join("");
    const el = ventana({
      titulo: `${p.alumno}, ${orden(p.id)}`,
      cuerpo: `<p class="small">${escHtml(p.curso)}. Total ${soles(p.total)}, ${p.saldo ? `debe ${soles(p.saldo)}` : "pagado"}.</p>
        ${recorrido(p)}<ul class="bill-list">${filas || '<li class="muted small">Aún no hay pagos.</li>'}</ul>
        ${p.saldo ? `<h3>Registrar un pago</h3><div class="form-grid">
          ${entrada("monto", "Monto (S/)", (p.saldo / 100).toFixed(2), 'type="text" inputmode="decimal"')}
          ${entrada("fecha", "Fecha del pago", hoy, `type="date" max="${hoy}"`)}
          ${lista("medio", "Medio", medios, medios[p.medio] ? p.medio : "transferencia")}
          ${entrada("operacion", "N.º de operación", p.pagos.length ? "" : p.operacion, 'type="text" maxlength="40"')}
          ${entrada("nota", "Nota", "", 'type="text" maxlength="300"', "full")}</div>
          <div class="bill-due">${entrada("vence_at", "Fecha límite de pago", p.vence_at, 'type="date"')}<button type="button" class="secondary" data-due>Guardar fecha</button></div>` : ""}`,
      guardar: p.saldo ? "Registrar pago" : "",
      onSubmit: async (d) => {
        await send(`cobranzas/${id}/pagos`, "POST", d);
        toast("Pago registrado. Si quedó completo, el alumno recibe su acceso.");
        await loadCobranzas();
      },
    });
    el.addEventListener("click", intentar(async (ev) => {
      const boton = ev.target.closest("[data-pay], [data-due]");
      if (!boton) return;
      if (boton.dataset.pay) {
        const a = boton.dataset.to;
        if (a !== "confirmado" && !(await confirmDialog(a === "rechazado"
          ? "Rechazar este pago\nEl pedido seguirá pendiente." : "Quitar la confirmación\nEl pago vuelve a quedar por verificar.", { confirmLabel: a === "rechazado" ? "Rechazar" : "Quitar" }))) return;
        await send(`pagos/${boton.dataset.pay}`, "PUT", { estado: a });
      } else {
        await send(`cobranzas/${id}/vencimiento`, "PUT", { vence_at: el.querySelector('[name="vence_at"]').value });
      }
      toast("Guardado");
      await loadCobranzas();
      el.close();
      verPagos(id);
    }));
  }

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

  const sinComprobante = (p) => !p.comprobante && !p.comprobante_anterior;

  // Comprobante de un pedido, o de una venta que no pasó por la web (id vacío). Al guardar se pasa a emitir
  function facturar(id = "") {
    const libres = pedidos.filter(sinComprobante);
    ventana({
      titulo: "Nuevo comprobante",
      cuerpo: `<div class="form-grid">
        <div class="field full"><label for="bill-pedido">Qué se cobra</label><select id="bill-pedido" name="pedido" class="form-select">
          <option value="">Otra venta, sin pedido en la web</option>${libres.map((p) => `<option value="${p.id}"${p.id === id ? " selected" : ""}>${orden(p.id)}, ${escHtml(p.alumno)}, ${escHtml(p.curso)}, ${soles(p.total)}</option>`).join("")}</select></div>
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
        <div data-joins></div>
        <label class="student-invite"><input type="checkbox" name="solo_borrador"> Guardar solo como borrador, sin emitir todavía</label>`,
      guardar: "Continuar",
      alAbrir: (form) => {
        const f = form.elements;
        const campo = (nombre) => f[nombre].closest(".field");
        const ajustar = () => {
          const factura = f.tipo.value === "factura";
          campo("concepto").hidden = campo("monto").hidden = !!f.pedido.value;
          campo("cliente_tipo_doc").hidden = factura;
          campo("forma_pago").hidden = campo("orden_compra").hidden = !factura;
          campo("vence_at").hidden = !factura || f.forma_pago.value !== "credito";
          form.querySelector('label[for="bill-cliente_doc"]').textContent = factura ? "RUC" : "Número de documento";
        };
        const buscarDoc = completarDoc(form);
        // Lo que ya sabemos de quien paga; lo demás se busca por su documento
        const cliente = () => {
          const p = libres.find((x) => x.id === Number(f.pedido.value));
          const factura = f.tipo.value === "factura";
          const suyo = String(p?.taxpayer_id || "");
          f.cliente_tipo_doc.value = (!suyo && (p?.taxpayer_doc_type || p?.tipo_doc)) || "DNI";
          f.cliente_doc.value = factura ? p?.ruc || (suyo.length === 11 ? suyo : "") : suyo.length === 11 ? p.num_doc || "" : suyo || p?.num_doc || "";
          f.cliente_nombre.value = !p ? "" : factura ? p.empresa || (suyo.length === 11 && p.taxpayer_name) || "" : (suyo.length !== 11 && p.taxpayer_name) || p.alumno;
          f.cliente_direccion.value = (factura && p?.empresa_direccion) || "";
          f.cliente_email.value = (factura && p?.empresa_email) || p?.email || "";
          buscarDoc();
        };
        const elegir = () => {
          const p = libres.find((x) => x.id === Number(f.pedido.value));
          f.tipo.value = p?.tipo === "factura" ? "factura" : "boleta";
          cliente();
          f.vence_at.value = p?.vence_at || "";
          // Una empresa puede pagar a varios alumnos en una sola factura
          const juntos = p ? libres.filter((x) => x.id !== p.id && (x.persona_id === p.persona_id || (p.empresa_id && x.empresa_id === p.empresa_id))) : [];
          form.querySelector("[data-joins]").innerHTML = juntos.length ? `<fieldset class="bill-join"><legend>Incluir también</legend>${juntos.map((x) => `<label><input type="checkbox" data-join value="${x.id}"> ${orden(x.id)}, ${escHtml(x.alumno)}, ${escHtml(x.curso)}, ${soles(x.total)}</label>`).join("")}</fieldset>` : "";
        };
        form.addEventListener("change", (ev) => { if (ev.target === f.pedido) elegir(); if (ev.target === f.tipo) cliente(); ajustar(); });
        elegir();
        ajustar();
      },
      onSubmit: async ({ pedido, solo_borrador: soloBorrador, ...d }, form) => {
        const extra = [...form.querySelectorAll("[data-join]:checked")].map((x) => Number(x.value));
        const { id: nuevo } = await send("comprobantes", "POST", { ...d, pedidos: pedido ? [Number(pedido), ...extra] : [] });
        // Cuando esta ventana ya se cerró, sigue la confirmación de emitir
        setTimeout(intentar(async () => {
          await loadComprobantes();
          if (soloBorrador || !(await acciones.emitir(comprobantes.find((c) => c.id === nuevo)))) toast("Quedó como borrador en Comprobantes");
          await loadCobranzas();
        }));
      },
    });
  }

  // ── Comprobantes ───────────────────────────────────────────────────────────

  async function loadComprobantes() {
    let modo;
    ({ comprobantes, motivos, emisor, modo, cobros } = await send("comprobantes"));
    q("bill-mode").hidden = modo === "real";
    q("bill-docs-body").innerHTML = comprobantes.map((c) => {
      const real = c.modo === "real";
      const emitido = c.estado === "emitido";
      const boton = (accion, texto, clase = "ghost") => `<button type="button" class="${clase} small-btn" data-doc="${c.id}" data-do="${accion}">${texto}</button>`;
      return `<tr data-state="${c.estado === "enviando" ? "por_verificar" : c.estado}">
        <td class="nowrap"><strong>${c.numero || "Sin número"}</strong><br><span class="small muted">${TIPO[c.tipo]}${c.ref_numero ? ` de ${c.ref_numero}` : ""}${c.origen === "sol" ? ", con Clave SOL" : ""}</span></td>
        <td class="nowrap">${c.fecha_emision ? dia(c.fecha_emision) : ""}</td>
        <td>${escHtml(c.cliente_nombre)}<br><span class="small muted">${c.cliente_tipo_doc} ${escHtml(c.cliente_doc)}</span></td>
        <td>${escHtml(c.detalle || "")}</td>
        <td class="nowrap">${c.tipo === "nota_credito" ? "−" : ""}${soles(c.total)}<br><span class="small muted">IGV ${soles(c.igv)}</span></td>
        <td class="small">${c.cobro ? escHtml(cobros[c.cobro]) : ""}</td>
        <td>${pill(COMPROBANTE[c.estado])}${c.modo === "simulado" ? '<br><span class="small muted">Prueba</span>' : ""}
          ${c.acreditado ? `<br><span class="small muted">${c.acreditado >= c.total ? "Anulado con nota" : `Con nota por ${soles(c.acreditado)}`}</span>` : ""}
          ${c.enviado_at ? `<br><span class="small muted">Enviado ${dia(c.enviado_at)}</span>` : ""}
          ${!emitido && c.respuesta ? `<br><span class="small muted">${escHtml(c.respuesta)}</span>` : ""}</td>
        <td><div class="row-actions">
          ${["borrador", "rechazado"].includes(c.estado) ? boton("emitir", "Emitir", "secondary") : ""}
          ${c.estado === "borrador" && !c.numero ? boton("sol", "Emitir con Clave SOL") : ""}
          ${["por_verificar", "enviando"].includes(c.estado) ? boton("verificar", "Verificar", "secondary") : ""}
          ${c.origen === "sol" && !c.tiene_xml ? archivos(c.archivos) : boton("pdf", "PDF") + (emitido ? boton("xml", "XML") : "")}
          ${emitido && real ? boton("enviar", "Enviar") : ""}
          ${emitido && c.tipo !== "nota_credito" && c.acreditado < c.total ? boton("nota", "Corregir") : ""}
          ${c.estado === "borrador" && !c.numero ? boton("descartar", "Descartar") : c.modo === "simulado" && c.origen !== "sol" ? boton("descartar", "Borrar prueba") : ""}
          ${c.origen === "sol" && !c.acreditado ? boton("quitar", "Quitar registro") : ""}
        </div></td></tr>`;
    }).join("") || vacio(8, "Todavía no hay comprobantes. Crea el primero con «Nuevo comprobante», o importa el XML de uno que ya emitiste en SUNAT.");
  }

  const acciones = {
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

  async function importar() {
    const { pedidos: todos } = await send("cobranzas");
    const libres = todos.filter((p) => !p.comprobante && !p.comprobante_anterior);
    ventana({
      titulo: "Importar XML de SUNAT",
      cuerpo: `<p class="small">Para comprobantes que ya emitiste en el portal con tu Clave SOL.</p>${entrada("archivo", "Archivo XML", "", 'type="file" accept=".xml"')}
        ${libres.length ? `<fieldset class="bill-join"><legend>¿A qué pedidos corresponde?</legend>${libres.map((p) => `<label><input type="checkbox" name="pedidos" value="${p.id}"> ${orden(p.id)}, ${escHtml(p.alumno)}, ${soles(p.total)}</label>`).join("")}</fieldset><p class="small muted">Déjalo sin marcar si es una nota de crédito o una venta que no está en la web.</p>` : ""}`,
      guardar: "Importar",
      onSubmit: async (_, form) => {
        await send("comprobantes/importar", "POST", new FormData(form));
        toast("Comprobante registrado");
        await loadComprobantes();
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
    q("bill-orders-body").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-order], [data-invoice]");
      if (b?.dataset.order) verPagos(Number(b.dataset.order));
      if (b?.dataset.invoice) facturar(Number(b.dataset.invoice));
    });
    q("bill-docs-body").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-doc], [data-file]");
      if (!b) return;
      if (b.dataset.file) return descargar(`archivos/${b.dataset.file}`, b.dataset.name);
      b.disabled = true; // un doble clic no emite dos veces
      try {
        await acciones[b.dataset.do](comprobantes.find((c) => c.id === Number(b.dataset.doc)));
      } finally {
        b.disabled = false;
      }
    }));
    q("bill-new").addEventListener("click", intentar(async () => {
      await loadCobranzas(); // trae los pedidos que aún no tienen comprobante
      facturar();
    }));
    q("bill-issuer").addEventListener("click", editarEmisor);
    q("bill-import").addEventListener("click", intentar(importar));
  }

  // Desde Pendientes: abre los pagos de un pedido sin pasar por la lista
  async function openOrder(id) {
    await loadCobranzas();
    verPagos(id);
  }

  // Desde el buscador: deja la tabla filtrada en ese comprobante
  async function findDoc(titulo) {
    const campo = document.querySelector('[data-filter-table="bill-docs-body"]');
    campo.value = titulo.replace(/^Borrador, /, "").replace(/^(\w+)-(\d+), .*/, (_, serie, n) => `${serie}-${n.padStart(8, "0")}`);
    document.querySelector('[data-filter-state="bill-docs-body"]').value = "";
    await loadComprobantes();
    campo.dispatchEvent(new Event("input", { bubbles: true }));
  }

  return { init, openOrder, findDoc, loadCobranzas, loadComprobantes };
}
