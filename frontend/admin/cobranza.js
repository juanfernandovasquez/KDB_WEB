// Cobranzas, comprobantes y bancos. Los montos llegan en céntimos.
import { confirmDialog, toast } from "./ui.js?v=20261231";

const q = (id) => document.getElementById(id);
const soles = (c) => `S/ ${(c / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const dia = (iso) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "Sin fecha");
const orden = (id) => `ORD-${String(id).padStart(4, "0")}`;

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
const BANCO = { pendiente: ["Pendiente", "badge-inactive"], conciliado: ["Cruzado", "badge-active"], clasificado: ["Clasificado", "badge-active"] };

export function createBillingSections({ apiFetch, escHtml }) {
  let pedidos = [], medios = {}, hoy = "", comprobantes = [], motivos = [], emisor = {}, bancos = {};

  const pill = ([texto, clase]) => `<span class="${clase}">${texto}</span>`;
  const opciones = (mapa, elegido) => Object.entries(mapa).map(([v, t]) => `<option value="${v}"${v === elegido ? " selected" : ""}>${escHtml(t)}</option>`).join("");
  const vacio = (columnas, texto) => `<tr><td colspan="${columnas}" class="muted small">${texto}</td></tr>`;
  const campo = (nombre, etiqueta, control, clase = "") => `<div class="field ${clase}"><label for="bill-${nombre}">${etiqueta}</label>${control}</div>`;
  const entrada = (nombre, etiqueta, valor = "", extra = 'type="text"', clase = "") =>
    campo(nombre, etiqueta, `<input id="bill-${nombre}" name="${nombre}" value="${escHtml(valor ?? "")}" ${extra}>`, clase);
  const lista = (nombre, etiqueta, mapa, elegido, clase = "") =>
    campo(nombre, etiqueta, `<select id="bill-${nombre}" name="${nombre}" class="form-select">${opciones(mapa, elegido)}</select>`, clase);

  async function send(ruta, method = "GET", body) {
    const archivo = body instanceof FormData;
    const res = await apiFetch(`/api/admin/${ruta}`, {
      method, ...(body && { body: archivo ? body : JSON.stringify(body), headers: archivo ? {} : { "Content-Type": "application/json" } }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Object.assign(new Error(data.error || "No se pudo completar"), { campo: data.campo });
    return data;
  }

  // El token viaja en la cabecera: un enlace directo no serviría
  async function descargar(ruta, nombre) {
    const res = await apiFetch(`/api/admin/${ruta}`);
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "No se pudo descargar");
    const enlace = document.createElement("a");
    enlace.href = URL.createObjectURL(await res.blob());
    enlace.download = nombre;
    enlace.click();
    setTimeout(() => URL.revokeObjectURL(enlace.href), 60000);
  }

  const intentar = (fn) => async (...args) => {
    try { await fn(...args); } catch (err) { toast(err.message, "error"); }
  };

  // Ventana con formulario. onSubmit recibe los campos; si falla, el error queda a la vista
  function ventana({ titulo, cuerpo, guardar, onSubmit, alAbrir }) {
    const el = document.createElement("dialog");
    el.className = "ui-dialog student-dialog";
    el.innerHTML = `<form novalidate data-no-dirty><h2>${escHtml(titulo)}</h2><p class="small bill-error" role="alert"></p>${cuerpo}
      <div class="ui-dialog-actions"><button type="button" class="ghost" data-close>${guardar ? "Cancelar" : "Cerrar"}</button>
      ${guardar ? `<button type="submit" class="cta">${guardar}</button>` : ""}</div></form>`;
    const form = el.querySelector("form");
    el.querySelector("[data-close]").addEventListener("click", () => el.close());
    el.addEventListener("close", () => el.remove());
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const boton = form.querySelector('[type="submit"]');
      const error = form.querySelector(".bill-error");
      error.textContent = "";
      form.querySelectorAll("[aria-invalid]").forEach((x) => x.removeAttribute("aria-invalid"));
      boton.disabled = true;
      try {
        await onSubmit(Object.fromEntries(new FormData(form)), form);
        el.close();
      } catch (err) {
        error.textContent = err.message;
        const malo = err.campo && form.elements[err.campo];
        if (malo?.focus) { malo.setAttribute("aria-invalid", "true"); malo.focus(); }
      }
      boton.disabled = false;
    });
    document.body.appendChild(el);
    alAbrir?.(form, el);
    el.showModal();
    return el;
  }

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
        ${p.comprobante || p.comprobante_anterior ? "" : `<button type="button" class="ghost small-btn" data-invoice="${p.id}">Facturar</button>`}</div></td>
    </tr>`).join("") || vacio(7, "Todavía no hay pedidos con costo.");
  }

  function verPagos(id) {
    const p = pedidos.find((x) => x.id === id);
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
        <ul class="bill-list">${filas || '<li class="muted small">Aún no hay pagos.</li>'}</ul>
        ${p.saldo ? `<h3>Registrar un pago</h3><div class="form-grid">
          ${entrada("monto", "Monto (S/)", (p.saldo / 100).toFixed(2), 'type="text" inputmode="decimal"')}
          ${entrada("fecha", "Fecha del pago", hoy, `type="date" max="${hoy}"`)}
          ${lista("medio", "Medio", medios, "transferencia")}
          ${entrada("operacion", "N.º de operación", "", 'type="text" maxlength="40"')}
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

  function facturar(id) {
    const p = pedidos.find((x) => x.id === id);
    const conRuc = p.tipo === "factura";
    // Una empresa puede pagar a varios alumnos en una sola factura
    const juntos = pedidos.filter((x) => x.id !== id && !x.comprobante && !x.comprobante_anterior
      && (x.persona_id === p.persona_id || (p.empresa_id && x.empresa_id === p.empresa_id)));
    ventana({
      titulo: `Comprobante de ${orden(id)}`,
      cuerpo: `<p class="small">Se guarda como borrador. Lo revisas y lo emites en Comprobantes.</p><div class="form-grid">
        ${lista("tipo", "Tipo", { boleta: "Boleta", factura: "Factura" }, conRuc ? "factura" : "boleta")}
        ${lista("cliente_tipo_doc", "Documento", { DNI: "DNI", CE: "Carné de extranjería", PASAPORTE: "Pasaporte" }, "DNI")}
        ${entrada("cliente_doc", "Número de documento", p.taxpayer_id, 'type="text" maxlength="15"')}
        ${entrada("cliente_nombre", "Nombre o razón social", p.taxpayer_name || p.empresa || p.alumno, 'type="text" maxlength="200"')}
        ${entrada("cliente_direccion", "Dirección", "", 'type="text" maxlength="200"')}
        ${entrada("cliente_email", "Correo para enviarlo", p.email, 'type="email"')}
        ${lista("forma_pago", "Forma de pago", { contado: "Contado", credito: "Crédito" }, "contado")}
        ${entrada("vence_at", "Vence", p.vence_at, 'type="date"')}
        ${entrada("orden_compra", "Orden de compra", "", 'type="text" maxlength="20"')}</div>
        ${juntos.length ? `<fieldset class="bill-join"><legend>Incluir también</legend>${juntos.map((x) => `<label><input type="checkbox" data-join value="${x.id}"> ${orden(x.id)}, ${escHtml(x.alumno)}, ${escHtml(x.curso)}, ${soles(x.total)}</label>`).join("")}</fieldset>` : ""}`,
      guardar: "Guardar borrador",
      alAbrir: (form) => {
        const ajustar = () => {
          const f = form.elements;
          const factura = f.tipo.value === "factura";
          f.cliente_tipo_doc.closest(".field").hidden = factura;
          f.forma_pago.closest(".field").hidden = !factura;
          f.orden_compra.closest(".field").hidden = !factura;
          f.vence_at.closest(".field").hidden = !factura || f.forma_pago.value !== "credito";
          form.querySelector('label[for="bill-cliente_doc"]').textContent = factura ? "RUC" : "Número de documento";
        };
        form.addEventListener("change", ajustar);
        ajustar();
      },
      onSubmit: async (d, form) => {
        const extra = [...form.querySelectorAll("[data-join]:checked")].map((x) => Number(x.value));
        await send("comprobantes", "POST", { ...d, pedidos: [id, ...extra] });
        toast("Borrador guardado en Comprobantes");
        await loadCobranzas();
      },
    });
  }

  // ── Comprobantes ───────────────────────────────────────────────────────────

  async function loadComprobantes() {
    let modo;
    ({ comprobantes, motivos, emisor, modo } = await send("comprobantes"));
    q("bill-mode").hidden = modo === "real";
    q("bill-month").value ||= new Date().toLocaleDateString("sv", { timeZone: "America/Lima" }).slice(0, 7);
    q("bill-docs-body").innerHTML = comprobantes.map((c) => {
      const real = c.modo === "real";
      const emitido = c.estado === "emitido";
      const boton = (accion, texto, clase = "ghost") => `<button type="button" class="${clase} small-btn" data-doc="${c.id}" data-do="${accion}">${texto}</button>`;
      return `<tr data-state="${c.estado === "enviando" ? "por_verificar" : c.estado}">
        <td class="nowrap"><strong>${c.numero || "Sin número"}</strong><br><span class="small muted">${TIPO[c.tipo]}${c.ref_numero ? ` de ${c.ref_numero}` : ""}</span></td>
        <td class="nowrap">${c.fecha_emision ? dia(c.fecha_emision) : ""}</td>
        <td>${escHtml(c.cliente_nombre)}<br><span class="small muted">${c.cliente_tipo_doc} ${escHtml(c.cliente_doc)}</span></td>
        <td>${escHtml(c.detalle || "")}</td>
        <td class="nowrap">${c.tipo === "nota_credito" ? "−" : ""}${soles(c.total)}<br><span class="small muted">IGV ${soles(c.igv)}</span></td>
        <td>${pill(COMPROBANTE[c.estado])}${c.modo === "simulado" ? '<br><span class="small muted">Prueba</span>' : ""}
          ${c.acreditado ? `<br><span class="small muted">${c.acreditado >= c.total ? "Anulado con nota" : `Con nota por ${soles(c.acreditado)}`}</span>` : ""}
          ${c.enviado_at ? `<br><span class="small muted">Enviado ${dia(c.enviado_at)}</span>` : ""}
          ${!emitido && c.respuesta ? `<br><span class="small muted">${escHtml(c.respuesta)}</span>` : ""}</td>
        <td><div class="row-actions">
          ${["borrador", "rechazado"].includes(c.estado) ? boton("emitir", "Emitir", "secondary") : ""}
          ${["por_verificar", "enviando"].includes(c.estado) ? boton("verificar", "Verificar", "secondary") : ""}
          ${boton("pdf", "PDF")}${emitido ? boton("xml", "XML") : ""}
          ${emitido && real ? boton("enviar", "Enviar") : ""}
          ${emitido && c.tipo !== "nota_credito" && c.acreditado < c.total ? boton("nota", "Corregir") : ""}
          ${c.estado === "borrador" && !c.numero ? boton("descartar", "Descartar") : ""}
        </div></td></tr>`;
    }).join("") || vacio(7, "Todavía no hay comprobantes. Crea el primero desde Cobranzas, con «Facturar».");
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
      if (!(await confirmDialog(texto, { confirmLabel: "Emitir", danger: false }))) return;
      const r = await send(`comprobantes/${c.id}/emitir`, "POST");
      toast(r.estado === "emitido" ? `Emitido: ${r.numero}` : r.respuesta, r.estado === "emitido" ? "ok" : "error");
      await loadComprobantes();
    },
    async verificar(c) {
      const r = await send(`comprobantes/${c.id}/verificar`, "POST");
      toast(r.estado === "emitido" ? "SUNAT lo tiene aceptado" : r.respuesta, r.estado === "emitido" ? "ok" : "error");
      await loadComprobantes();
    },
    async descartar(c) {
      if (!(await confirmDialog("Descartar este borrador\nEl pedido quedará sin comprobante.", { confirmLabel: "Descartar" }))) return;
      await send(`comprobantes/${c.id}`, "DELETE");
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

  // ── Bancos ─────────────────────────────────────────────────────────────────

  async function loadBancos() {
    const elegida = q("bill-account").value;
    bancos = await send("bancos");
    q("bill-account").innerHTML = opciones(Object.fromEntries(bancos.cuentas.map((c) => [c.id, `${c.banco} ${c.numero}`])), elegida);
    q("bill-upload").disabled = !bancos.cuentas.length;
    q("bill-pending").textContent = bancos.movimientos.filter((m) => m.estado === "pendiente").length;
    q("bill-moves-body").innerHTML = bancos.movimientos.map((m) => `<tr data-state="${m.propuesta ? "propuesta" : m.estado}">
      <td class="nowrap">${dia(m.fecha)}<br><span class="small muted">${escHtml(m.banco)}</span></td>
      <td>${escHtml(m.descripcion)}${m.operacion ? `<br><span class="small muted">Operación ${escHtml(m.operacion)}</span>` : ""}</td>
      <td class="nowrap">${m.monto < 0 ? "−" : ""}${m.moneda === "USD" ? soles(Math.abs(m.monto)).replace("S/", "US$") : soles(Math.abs(m.monto))}</td>
      <td>${m.pagos.length ? m.pagos.map((p) => `${escHtml(p.alumno)} <span class="small muted">${orden(p.order_id)}</span>`).join("<br>")
        : m.categoria ? escHtml(bancos.categorias[m.categoria]) + (m.nota ? `<br><span class="small muted">${escHtml(m.nota)}</span>` : "")
        : m.propuesta ? `¿${escHtml(m.propuesta.alumno)}?<br><span class="small muted">${orden(m.propuesta.order_id)}, misma operación y monto</span>` : pill(BANCO.pendiente)}</td>
      <td><div class="row-actions">
        ${m.propuesta ? `<button type="button" class="secondary small-btn" data-move="${m.id}" data-do="aceptar">Confirmar cruce</button>` : ""}
        ${m.estado === "pendiente" ? `<button type="button" class="ghost small-btn" data-move="${m.id}" data-do="resolver">${m.monto > 0 ? "Elegir" : "Clasificar"}</button>`
          : `<button type="button" class="ghost small-btn" data-move="${m.id}" data-do="separar">Deshacer</button>`}
      </div></td></tr>`).join("") || vacio(5, "Sube los movimientos que descargas del banco, en Excel o CSV.");
  }

  function resolver(m) {
    const libres = m.monto > 0 && m.moneda === "PEN" ? bancos.pagos_libres.filter((p) => p.monto <= m.monto) : [];
    ventana({
      titulo: `${dia(m.fecha)}, ${m.moneda === "USD" ? "US$" : "S/"} ${(m.monto / 100).toFixed(2)}`,
      cuerpo: `<p class="small">${escHtml(m.descripcion)}</p>
        ${libres.length ? `<fieldset class="bill-join"><legend>Pagos que llegaron en este abono</legend>${libres.map((p) => `<label><input type="checkbox" data-join value="${p.id}"> ${soles(p.monto)}, ${escHtml(p.alumno)}, ${orden(p.order_id)}${p.operacion ? `, operación ${escHtml(p.operacion)}` : ""}</label>`).join("")}</fieldset>
          <p class="small">Si no es de un pedido, elige qué es:</p>` : ""}
        <div class="form-grid">${lista("categoria", "Tipo de movimiento", { "": "Elegir", ...bancos.categorias }, "")}${entrada("nota", "Nota", "", 'type="text" maxlength="300"')}</div>`,
      guardar: "Guardar",
      onSubmit: async (d, form) => {
        const pagos = [...form.querySelectorAll("[data-join]:checked")].map((x) => Number(x.value));
        if (pagos.length && d.categoria) throw new Error("Elige los pagos o el tipo de movimiento, no ambos.");
        await (pagos.length ? send(`bancos/movimientos/${m.id}/conciliar`, "POST", { pagos }) : send(`bancos/movimientos/${m.id}/clasificar`, "POST", d));
        toast("Movimiento resuelto");
        await loadBancos();
      },
    });
  }

  const nuevaCuenta = () => ventana({
    titulo: "Nueva cuenta bancaria",
    cuerpo: `<div class="form-grid">${entrada("banco", "Banco")}${lista("moneda", "Moneda", { PEN: "Soles", USD: "Dólares" }, "PEN")}
      ${entrada("numero", "Número de cuenta")}${entrada("cci", "CCI")}${entrada("titular", "Titular", "", 'type="text"', "full")}</div>`,
    guardar: "Agregar",
    onSubmit: async (d) => {
      await send("bancos/cuentas", "POST", d);
      toast("Cuenta agregada");
      await loadBancos();
    },
  });

  function init() {
    q("bill-orders-body").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-order], [data-invoice]");
      if (b?.dataset.order) verPagos(Number(b.dataset.order));
      if (b?.dataset.invoice) facturar(Number(b.dataset.invoice));
    });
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
    q("bill-issuer").addEventListener("click", editarEmisor);
    q("bill-excel").addEventListener("click", intentar(async () => {
      const mes = q("bill-month").value;
      if (!mes) throw new Error("Elige un mes.");
      await descargar(`contabilidad/${mes}.xlsx`, `Contabilidad_${mes}.xlsx`);
    }));
    q("bill-moves-body").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-move]");
      if (!b) return;
      const m = bancos.movimientos.find((x) => x.id === Number(b.dataset.move));
      if (b.dataset.do === "resolver") return resolver(m);
      if (b.dataset.do === "aceptar") await send(`bancos/movimientos/${m.id}/conciliar`, "POST", { pagos: [m.propuesta.id] });
      else if (await confirmDialog("Deshacer\nEl movimiento vuelve a quedar pendiente. El pago del pedido no cambia.", { confirmLabel: "Deshacer" })) await send(`bancos/movimientos/${m.id}/separar`, "POST");
      await loadBancos();
    }));
    q("bill-new-account").addEventListener("click", nuevaCuenta);
    q("bill-upload").addEventListener("click", () => q("bill-file").click());
    q("bill-file").addEventListener("change", intentar(async (ev) => {
      const datos = new FormData();
      datos.append("archivo", ev.target.files[0]);
      ev.target.value = "";
      const r = await send(`bancos/cuentas/${q("bill-account").value}/movimientos`, "POST", datos);
      toast(r.nuevos ? `${r.nuevos} movimientos nuevos de ${r.leidos}` : "Esos movimientos ya estaban cargados");
      await loadBancos();
    }));
  }

  // Desde Pendientes: abre los pagos de un pedido sin pasar por la lista
  async function openOrder(id) {
    await loadCobranzas();
    verPagos(id);
  }

  return { init, openOrder, loadCobranzas, loadComprobantes, loadBancos };
}
