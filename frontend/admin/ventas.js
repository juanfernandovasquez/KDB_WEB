// Ventas y cobros: cada venta con su pago, su comprobante y su acceso al curso, y todo lo que se puede corregir.
import { confirmDialog, toast } from "./ui.js?v=20270108";
import { createKit, dia, orden, q, soles } from "./piezas.js?v=20270108";

const COBRO = {
  por_verificar: ["Por verificar", "badge-inactive"], vencido: ["Vencido", "badge-danger"], debe: ["Por cobrar", "badge-inactive"],
  parcial: ["Pago parcial", "badge-inactive"], pagado: ["Pagado", "badge-active"], sin_costo: ["Sin costo", "badge-active"],
};
const PAGO = { por_verificar: "Por verificar", confirmado: "Confirmado", rechazado: "Rechazado" };
const TIPO = { factura: "Factura", boleta: "Boleta" };
const DOC = { DNI: "DNI", CE: "Carné de extranjería", PASAPORTE: "Pasaporte" };
const AL_DIA = ["pagado", "sin_costo"];

export function createSalesSection({ apiFetch, escHtml, docs, openStudent }) {
  const { pill, vacio, entrada, lista, send, intentar, ventana } = createKit({ apiFetch, escHtml });
  let ventas = [], medios = {}, cursos = [], hoy = "";

  const buscar = (id) => ventas.find((v) => v.id === id);
  const sinComprobante = (v) => v.total > 0 && !v.comprobante && !v.comprobante_anterior;
  const sinAcceso = (v) => AL_DIA.includes(v.estado) && !v.matriculado;
  const porCompletar = (x) => x.estado === "confirmado" && (!x.fecha || (!x.operacion && !["efectivo", "tarjeta"].includes(x.medio)));

  // Lo que le falta a una venta, en el orden en que se hace
  function siguiente(v) {
    if (v.estado === "por_verificar") return ["abrir", "Verificar pago"];
    if (!AL_DIA.includes(v.estado)) return ["pago", "Registrar pago"];
    if (!v.matriculado) return ["acceso", "Dar acceso"];
    return sinComprobante(v) ? ["emitir", "Emitir"] : null;
  }

  async function load() {
    ({ pedidos: ventas, medios, hoy, cursos } = await send("cobranzas"));
    const debe = ventas.filter((v) => v.saldo);
    const tarjetas = [["Por cobrar", soles(debe.reduce((t, v) => t + v.saldo, 0)), "con_deuda"], ["Pagos por verificar", ventas.filter((v) => v.estado === "por_verificar").length, "por_verificar"],
      ["Pagadas sin comprobante", ventas.filter((v) => v.estado === "pagado" && sinComprobante(v)).length, "por_emitir"], ["Pagadas sin acceso", ventas.filter(sinAcceso).length, "sin_acceso"]];
    q("sale-totals").innerHTML = tarjetas.map(([t, n, ver]) => `<div><dt><button type="button" class="link-btn" data-ver="${ver}">${t}</button></dt><dd>${n}</dd></div>`).join("");
    const faltan = ventas.flatMap((v) => v.pagos).filter(porCompletar).length;
    q("sale-complete").hidden = !faltan;
    q("sale-complete").textContent = `Completar ${faltan} ${faltan === 1 ? "pago" : "pagos"}`;
    q("sale-body").innerHTML = ventas.map((v) => {
      const sigue = siguiente(v);
      const estados = [v.estado, v.saldo && "con_deuda", v.estado === "pagado" && sinComprobante(v) && "por_emitir", sinAcceso(v) && "sin_acceso"].filter(Boolean);
      const c = v.comprobante;
      return `<tr data-state="${estados.join(" ")}">
      <td class="nowrap"><strong>${orden(v.id)}</strong><br><span class="small muted">${dia(v.created_at)}</span></td>
      <td><strong>${escHtml(v.alumno)}</strong><br><span class="small muted">${escHtml(v.email)}</span>${v.empresa ? `<br><span class="small muted">Paga ${escHtml(v.empresa)}</span>` : ""}</td>
      <td>${escHtml(v.curso || "Sin curso")}</td>
      <td class="nowrap">${v.total ? soles(v.total) : "Sin costo"}${v.saldo && v.pagado ? `<br><span class="small muted">Debe ${soles(v.saldo)}</span>` : ""}</td>
      <td>${v.total ? pill(COBRO[v.estado]) : '<span class="muted">No aplica</span>'}${v.saldo && v.vence_at ? `<br><span class="small muted">Vence ${dia(v.vence_at)}</span>` : ""}</td>
      <td>${!v.total ? '<span class="muted">No aplica</span>' : c ? `${TIPO[c.tipo]}<br><span class="small muted">${c.correlativo ? `${c.serie}-${c.correlativo}` : "En borrador"}${c.modo === "simulado" ? ", de prueba" : ""}</span>`
        : v.comprobante_anterior ? `${TIPO[v.tipo] || "Boleta"}<br><span class="small muted">${escHtml(v.comprobante_anterior)}</span>` : '<span class="muted">Falta</span>'}</td>
      <td>${pill(v.matriculado ? ["Con acceso", "badge-active"] : ["Sin acceso", "badge-inactive"])}</td>
      <td><div class="row-actions">${sigue ? `<button type="button" class="secondary small-btn" data-sale="${v.id}" data-do="${sigue[0]}">${sigue[1]}</button>` : ""}
        <button type="button" class="ghost small-btn" data-sale="${v.id}" data-do="abrir">Abrir</button></div></td></tr>`;
    }).join("") || vacio(8, "Todavía no hay ventas. Llegan solas desde la web, o crea una con «Nueva venta».");
  }

  // Una tarjeta, otra sección o el buscador dejan la lista filtrada
  function filtrar({ texto = "", estado = "" }) {
    const campo = document.querySelector('[data-filter-table="sale-body"]');
    campo.value = texto;
    document.querySelector('[data-filter-state="sale-body"]').value = estado;
    campo.dispatchEvent(new Event("input", { bubbles: true }));
  }

  // ── Pagos ──────────────────────────────────────────────────────────────────

  async function adjuntar(pagoId, control) {
    if (!control?.files.length) return;
    const datos = new FormData();
    datos.append("archivo", control.files[0]);
    await send(`pagos/${pagoId}/constancia`, "POST", datos);
  }

  const camposPago = (v, x) => `<div class="form-grid">
    ${entrada("monto", "Monto (S/)", ((x ? x.monto : v.saldo) / 100).toFixed(2), 'type="text" inputmode="decimal"')}
    ${entrada("fecha", "Fecha del pago", x ? x.fecha : hoy, `type="date" max="${hoy}"`)}
    ${lista("medio", "Medio", medios, x?.medio || (medios[v.medio] ? v.medio : "transferencia"))}
    ${entrada("operacion", "N.º de operación", x ? x.operacion : v.pagos.length ? "" : v.operacion, 'type="text" maxlength="40"')}
    ${entrada("nota", "Nota interna", x?.nota, 'type="text" maxlength="300"', "full")}
    ${entrada("constancia", x?.constancia_url ? "Cambiar la constancia" : "Constancia (foto o PDF)", "", 'type="file" accept="image/*,application/pdf"', "full")}</div>`;

  function pago(v, x, alTerminar) {
    ventana({
      titulo: x ? "Editar pago" : "Registrar pago",
      cuerpo: `<p class="small">${escHtml(v.alumno)}, ${orden(v.id)}. ${v.saldo ? `Debe ${soles(v.saldo)} de ${soles(v.total)}.` : `Total ${soles(v.total)}.`}${x?.movimiento_id ? " Está unido al banco: el monto solo cambia si lo separas en Bancos." : ""}</p>${camposPago(v, x)}`,
      guardar: x ? "Guardar cambios" : "Registrar pago",
      onSubmit: async ({ constancia, ...d }, form) => {
        const id = x ? x.id : (await send(`cobranzas/${v.id}/pagos`, "POST", d)).id;
        if (x) await send(`pagos/${id}`, "PUT", d);
        // El pago ya quedó: si el archivo falla se avisa, sin registrarlo dos veces
        await adjuntar(id, form.elements.constancia).catch((err) => toast(`El pago se guardó, pero no su constancia: ${err.message}`, "error"));
        toast(x ? "Pago corregido" : "Pago registrado. Si quedó completo, el alumno recibe su acceso.");
        await load();
        alTerminar?.();
      },
    });
  }

  // Muchos pagos a la vez: solo lo que falta, con su constancia al lado
  function completar() {
    const filas = ventas.flatMap((v) => v.pagos.filter(porCompletar).map((x) => ({ v, x })));
    ventana({
      titulo: "Completar pagos", clase: "wide-dialog",
      cuerpo: `<p class="small">Con la fecha entran al mes correcto en Contabilidad, y con el número de operación el banco propone su cruce. Deja vacío lo que no sepas.</p>
        <div class="table-responsive"><table class="subs-table bill-grid"><thead><tr><th>Alumno</th><th>Monto</th><th>Fecha del pago</th><th>N.º de operación</th><th>Constancia</th></tr></thead><tbody>${filas.map(({ v, x }) => `<tr data-pago="${x.id}">
          <td><strong>${escHtml(v.alumno)}</strong><br><span class="small muted">${orden(v.id)}, del ${dia(v.created_at)}</span></td><td class="nowrap">${soles(x.monto)}<br><span class="small muted">${medios[x.medio]}</span></td>
          <td><input type="date" name="fecha" max="${hoy}" value="${x.fecha || ""}" aria-label="Fecha del pago de ${escHtml(v.alumno)}"></td>
          <td><input type="text" name="operacion" maxlength="40" value="${escHtml(x.operacion || "")}" aria-label="Operación de ${escHtml(v.alumno)}"></td>
          <td>${x.constancia_url ? `<a href="${escHtml(x.constancia_url)}" target="_blank" rel="noopener">Ver</a>` : '<span class="muted">No hay</span>'}</td></tr>`).join("")}</tbody></table></div>`,
      guardar: "Guardar",
      onSubmit: async (_, form) => {
        let hechos = 0;
        for (const fila of form.querySelectorAll("[data-pago]")) {
          const cambio = Object.fromEntries([...fila.querySelectorAll("input")].filter((i) => i.value.trim() !== i.defaultValue).map((i) => [i.name, i.value]));
          if (!Object.keys(cambio).length) continue;
          await send(`pagos/${fila.dataset.pago}`, "PUT", cambio).catch((err) => { throw new Error(`${fila.querySelector("strong").textContent}: ${err.message} Se guardaron ${hechos}.`); });
          fila.querySelectorAll("input").forEach((i) => { i.defaultValue = i.value; });
          hechos += 1;
        }
        if (!hechos) throw new Error("Escribe al menos una fecha o un número de operación.");
        toast(hechos === 1 ? "1 pago completado" : `${hechos} pagos completados`);
        await load();
      },
    });
  }

  // ── Ficha de la venta ──────────────────────────────────────────────────────

  function recorrido(v) {
    const ok = v.pagos.filter((x) => x.estado === "confirmado");
    const pasos = [["Pago", !v.saldo], ["Acceso al curso", !!v.matriculado], ["Comprobante", !!v.comprobante_anterior || (v.comprobante?.estado === "emitido" && v.comprobante.modo === "real")],
      ["Banco", !v.saldo && ok.length > 0 && ok.every((x) => x.movimiento_id || x.medio === "efectivo")]];
    return `<ol class="bill-path">${pasos.slice(0, v.total ? 4 : 2).map(([t, hecho]) => `<li class="${hecho ? "done" : ""}">${t}<span class="small">${hecho ? "Listo" : "Pendiente"}</span></li>`).join("")}</ol>`;
  }

  const boton = (accion, texto, clase = "ghost", id = "") => `<button type="button" class="${clase} small-btn" data-act="${accion}"${id ? ` data-id="${id}"` : ""}>${texto}</button>`;

  function partePagos(v) {
    if (!v.total) return "";
    const filas = v.pagos.map((x) => `<li><div><strong>${soles(x.monto)}</strong>, ${medios[x.medio]}, ${dia(x.fecha).toLowerCase()}<br>
        <span class="small muted">${[PAGO[x.estado], x.operacion ? `operación ${escHtml(x.operacion)}` : "sin N.º de operación", x.movimiento_id && "está en el banco", x.nota && escHtml(x.nota)].filter(Boolean).join(", ")}</span></div>
      <div class="row-actions">${x.estado === "por_verificar" ? boton("confirmar", "Confirmar", "secondary", x.id) + boton("rechazar", "Rechazar", "ghost", x.id) : ""}
        ${x.constancia_url ? `<a class="ghost small-btn" href="${escHtml(x.constancia_url)}" target="_blank" rel="noopener">Constancia</a>` : ""}
        ${boton("editar-pago", "Editar", "ghost", x.id)}
        ${x.movimiento_id ? "" : x.origen !== "web" ? boton("borrar-pago", "Borrar", "ghost", x.id) : x.estado === "confirmado" ? boton("deshacer", "Quitar confirmación", "ghost", x.id) : ""}</div></li>`).join("");
    return `<h3>Pagos</h3><ul class="bill-list">${filas || '<li class="muted small">Aún no hay pagos.</li>'}</ul>
      ${v.saldo ? `<div class="row">${boton("pago", "Registrar pago", "secondary")}${boton("pedir", "Pedir constancia por correo")}</div>` : ""}`;
  }

  function parteComprobante(v) {
    if (!v.total) return "";
    const c = v.comprobante;
    if (c) {
      return `<h3>Comprobante</h3><ul class="bill-list"><li><div><strong>${TIPO[c.tipo]} ${c.correlativo ? `${c.serie}-${c.correlativo}` : "en borrador"}</strong><br><span class="small muted">${c.modo === "simulado" ? "Es una prueba: no llegó a SUNAT. Bórrala para emitir el válido." : c.estado === "emitido" ? "Emitido" : "Todavía no se emite"}</span></div>
        ${boton("ver-doc", "Abrir comprobante", "secondary", c.id)}</li></ul>`;
    }
    if (v.comprobante_anterior) {
      return `<h3>Comprobante</h3><ul class="bill-list"><li><div><strong>${escHtml(v.comprobante_anterior)}</strong><br><span class="small muted">Emitido fuera de la plataforma</span></div><div class="row-actions">
        ${v.comprobante_url ? `<a class="ghost small-btn" href="${escHtml(v.comprobante_url)}" target="_blank" rel="noopener">PDF</a>` : ""}${v.xml_url ? `<a class="ghost small-btn" href="${escHtml(v.xml_url)}" target="_blank" rel="noopener">XML</a>${boton("enviar-xml", "Enviar al alumno")}` : ""}
        ${boton("quitar-numero", "Quitar")}</div></li></ul>`;
    }
    return `<h3>Comprobante</h3><div class="form-grid">
        ${lista("tipo", "Tipo", TIPO, v.tipo === "factura" ? "factura" : "boleta")}
        ${lista("taxpayer_doc_type", "Documento", DOC, v.taxpayer_doc_type || v.tipo_doc || "DNI")}
        ${entrada("taxpayer_id", "Número", v.ruc || v.taxpayer_id || (v.tipo === "factura" ? "" : v.num_doc), 'type="text" maxlength="15"')}
        ${entrada("taxpayer_name", "A nombre de", v.empresa || v.taxpayer_name || (v.tipo === "factura" ? "" : v.alumno), 'type="text" maxlength="200"')}</div>
      <div class="row">${boton("emitir", "Emitir comprobante", "secondary")}${boton("importar", "Importar XML de SUNAT")}${boton("anotar", "Ya lo emití, anotar su número")}</div>`;
  }

  function ficha(id, desde = 0) {
    const v = buscar(id);
    if (!v) return toast("Esa venta ya no existe.", "error");
    const fijo = !!(v.comprobante || v.comprobante_anterior);
    const opciones = Object.fromEntries([...(v.course_id ? [] : [["", v.curso || "Sin curso"]]), ...cursos.map((c) => [String(c.id), c.titulo])]);
    let sucio = false;
    const guardar = async (form) => {
      const d = Object.fromEntries(new FormData(form));
      await send(`cobranzas/${id}`, "PUT", d);
      sucio = false;
    };
    const el = ventana({
      titulo: `${v.alumno}, ${orden(id)}`, clase: "wide-dialog",
      cuerpo: `<p class="small">${escHtml(v.email)} <button type="button" class="link-btn" data-act="alumno">Ver su perfil</button></p>
        ${recorrido(v)}
        ${partePagos(v)}
        ${parteComprobante(v)}
        <h3>Acceso al curso</h3><ul class="bill-list"><li><div>${v.matriculado ? "Tiene acceso en el Moodle." : AL_DIA.includes(v.estado) ? "Todavía no tiene acceso." : "Lo recibe cuando complete su pago."}${v.matricula_error ? `<br><span class="small bill-warn">${escHtml(v.matricula_error)}</span>` : ""}</div>
          ${v.matriculado ? boton("retirar", "Retirar acceso") : boton("acceso", AL_DIA.includes(v.estado) ? "Dar acceso" : "Dar acceso sin pago", AL_DIA.includes(v.estado) ? "secondary" : "ghost")}</li></ul>
        <h3>Venta</h3><div class="form-grid">
          ${lista("course_id", "Curso", opciones, String(v.course_id || ""), "full")}
          ${entrada("monto", "Total con IGV (S/)", (v.total / 100).toFixed(2), 'type="text" inputmode="decimal"')}
          ${entrada("vence_at", "Fecha límite de pago", v.vence_at, 'type="date"')}
          <div class="field full"><label for="bill-notas">Notas internas</label><textarea id="bill-notas" name="notas" rows="2" maxlength="1000">${escHtml(v.notas || "")}</textarea></div></div>
        ${fijo ? '<p class="small">El curso y el monto no cambian mientras tenga un comprobante.</p>' : ""}
        <p class="sale-delete">${boton("eliminar", "Eliminar esta venta", "danger")}</p>`,
      guardar: "Guardar cambios",
      alAbrir: (form) => {
        form.elements.course_id.disabled = fijo || !!v.matriculado;
        form.elements.monto.readOnly = fijo;
        form.addEventListener("input", () => { sucio = true; });
        if (!form.elements.tipo) return;
        const ajustar = () => {
          const factura = form.elements.tipo.value === "factura";
          form.elements.taxpayer_doc_type.closest(".field").hidden = factura;
          form.querySelector('label[for="bill-taxpayer_id"]').textContent = factura ? "RUC" : "Número";
        };
        form.elements.tipo.addEventListener("change", () => {
          const factura = form.elements.tipo.value === "factura";
          form.elements.taxpayer_id.value = factura ? v.ruc || "" : v.num_doc || "";
          form.elements.taxpayer_name.value = factura ? v.empresa || "" : v.alumno;
          ajustar();
        });
        form.elements.taxpayer_id.addEventListener("change", async () => {
          const doc = form.elements.taxpayer_id.value.trim();
          if (!/^(\d{8}|\d{11})$/.test(doc)) return;
          const d = await send("autocompletar", "POST", { documento: doc }).catch(() => ({}));
          if (d.nombre && doc === form.elements.taxpayer_id.value.trim()) form.elements.taxpayer_name.value = d.nombre;
        });
        ajustar();
      },
      onSubmit: async (_, form) => {
        await guardar(form);
        toast("Venta guardada");
        await load();
      },
    });
    el.scrollTop = desde;

    const volver = async () => {
      const alto = el.scrollTop;
      await load();
      el.close();
      if (buscar(id)) ficha(id, alto);
    };
    const de = (pagoId) => v.pagos.find((x) => x.id === Number(pagoId));
    const seguro = (texto, confirmLabel, danger = true) => confirmDialog(texto, { confirmLabel, danger });
    const estadoPago = (pagoId, estado) => send(`pagos/${pagoId}`, "PUT", { estado });

    const actos = {
      alumno: async () => { el.close(); await openStudent(v.persona_id); },
      pago: () => pago(v, null, volver),
      "editar-pago": (b) => pago(v, de(b.dataset.id), volver),
      confirmar: async (b) => { await estadoPago(b.dataset.id, "confirmado"); toast("Pago confirmado. Si quedó completo, el alumno recibe su acceso."); return true; },
      rechazar: async (b) => (await seguro("Rechazar este pago\nLa venta seguirá pendiente de cobro.", "Rechazar")) && (await estadoPago(b.dataset.id, "rechazado"), true),
      deshacer: async (b) => (await seguro("Quitar la confirmación\nEl pago vuelve a quedar por verificar.", "Quitar")) && (await estadoPago(b.dataset.id, "por_verificar"), true),
      "borrar-pago": async (b) => (await seguro(`Borrar el pago de ${soles(de(b.dataset.id).monto)}\nÚsalo si se registró por error. Queda anotado quién lo borró.`, "Borrar")) && (await send(`pagos/${b.dataset.id}`, "DELETE"), true),
      pedir: async () => {
        if (!(await seguro(`Pedir la constancia a ${v.email}\nSe le envía un correo con el monto y los medios de pago.`, "Enviar correo", false))) return;
        toast((await send(`orders/${id}/request_voucher`, "POST")).message);
      },
      emitir: async () => { el.close(); await docs.facturar(id, { alTerminar: load }); },
      importar: async () => { el.close(); await docs.importar(id, load); },
      "ver-doc": async (b) => { el.close(); await docs.abrir(Number(b.dataset.id), load); },
      anotar: () => ventana({
        titulo: "Anotar un comprobante emitido",
        cuerpo: `<p class="small">Solo queda su número en esta venta. Si tienes el XML, mejor impórtalo: así entra a Comprobantes y a Contabilidad.</p><div class="form-grid">${entrada("numero", "Número", "", 'type="text" maxlength="20" placeholder="E001-25"')}${entrada("pdf", "PDF (opcional)", "", 'type="file" accept="application/pdf"')}</div>`,
        guardar: "Guardar",
        onSubmit: async ({ numero }, form) => {
          if (!numero.trim()) throw Object.assign(new Error("Escribe el número del comprobante."), { campo: "numero" });
          await send(`orders/${id}`, "PUT", { comprobante_number: numero.trim().toUpperCase() });
          if (form.elements.pdf.files.length) {
            const datos = new FormData();
            datos.append("file", form.elements.pdf.files[0]);
            await send(`orders/${id}/comprobante-upload`, "POST", datos).catch((err) => toast(`Se guardó el número, pero no el PDF: ${err.message}`, "error"));
          }
          await volver();
        },
      }),
      "quitar-numero": async () => (await seguro(`Quitar el comprobante ${v.comprobante_anterior} de esta venta\nEn SUNAT no cambia nada. Podrás anotar otro o emitirlo aquí.`, "Quitar"))
        && (await send(`orders/${id}`, "PUT", { comprobante_number: null, comprobante_url: null, xml_url: null, comprobante_issued_at: null }), true),
      "enviar-xml": async () => (await seguro(`Enviar el comprobante a ${v.email}`, "Enviar", false)) && toast((await send(`orders/${id}/send-xml-pdf`, "POST")).message),
      acceso: () => acceso(v, volver),
      retirar: async () => (await seguro(`Retirar el acceso de ${v.alumno}\nYa no podrá entrar a «${v.curso}» en el Moodle. El pago no cambia.`, "Retirar acceso")) && (await send(`orders/${id}/unenroll`, "POST"), toast("Acceso retirado"), true),
      eliminar: async () => {
        if (!(await seguro(`Eliminar la venta ${orden(id)}\nSe borran también sus pagos${v.matriculado ? " y el alumno pierde el acceso al curso" : ""}. No se puede deshacer.`, "Eliminar"))) return;
        const r = await send(`orders/${id}`, "DELETE");
        toast(r.warning || "Venta eliminada", r.warning ? "error" : "ok");
        return true;
      },
    };
    el.addEventListener("click", async (ev) => {
      const b = ev.target.closest("[data-act]");
      if (!b || b.disabled) return;
      const form = el.querySelector("form");
      b.disabled = true;
      form.querySelector(".bill-error").textContent = "";
      try {
        // Lo que se estaba escribiendo se guarda antes de seguir con otra acción
        if (sucio && b.dataset.act !== "eliminar") { await guardar(form); await load(); }
        if (await actos[b.dataset.act](b) === true) await volver();
      } catch (err) {
        form.querySelector(".bill-error").textContent = err.message;
        toast(err.message, "error");
      }
      b.disabled = false;
    });
  }

  async function acceso(v, alTerminar) {
    const alDia = AL_DIA.includes(v.estado);
    if (!alDia) return toast("Falta su pago. Regístralo, o pon el total en 0 si es una beca.", "error");
    if (!(await confirmDialog(`Dar acceso a ${v.alumno}\nEntrará a «${v.curso}» en el Moodle y recibirá un correo de bienvenida.`, { confirmLabel: "Dar acceso", danger: false }))) return;
    // Una venta sin costo no tiene pago que la marque como lista
    if (v.status === "paid") await send(`orders/${v.id}/provision`, "POST");
    else await send(`orders/${v.id}`, "PUT", { status: "paid" });
    toast("Dando acceso. Se actualiza en unos segundos.");
    setTimeout(() => (alTerminar || load)().catch((err) => toast(err.message, "error")), 5000);
  }

  // ── Nueva venta ────────────────────────────────────────────────────────────

  function nueva({ email = "" } = {}) {
    let creada = null; // si falla el pago, al reintentar no se crea otra venta
    ventana({
      titulo: "Nueva venta", clase: "wide-dialog",
      cuerpo: `<h3>Alumno</h3><div class="form-grid">
          ${entrada("student_email", "Correo", email, 'type="email" list="sale-people" autocomplete="off"', "full")}<datalist id="sale-people"></datalist>
          ${entrada("nombres", "Nombres")}${entrada("apellidos", "Apellidos")}${entrada("celular", "Celular (opcional)", "", 'type="tel"')}</div>
        <h3>Curso</h3><div class="form-grid">${lista("course_id", "Curso", { "": "Elige un curso", ...Object.fromEntries(cursos.map((c) => [String(c.id), c.titulo])) }, "")}
          ${entrada("amount", "Total con IGV (S/)", "", 'type="text" inputmode="decimal"')}</div>
        <div data-cobro><h3>Comprobante</h3><div class="form-grid">${lista("comprobante_type", "Tipo", TIPO, "boleta")}${lista("taxpayer_doc_type", "Documento", DOC, "DNI")}
          ${entrada("taxpayer_id", "Número", "", 'type="text" maxlength="15"')}${entrada("taxpayer_name", "A nombre de", "", 'type="text" maxlength="200"')}</div>
        <h3>Pago</h3><div class="form-grid">${lista("pagado", "¿Ya pagó?", { no: "Todavía no", si: "Sí, todo" }, "no")}${lista("medio", "Medio", medios, "transferencia")}
          ${entrada("fecha", "Fecha del pago", hoy, `type="date" max="${hoy}"`)}${entrada("operacion", "N.º de operación", "", 'type="text" maxlength="40"')}
          ${entrada("constancia", "Constancia (foto o PDF)", "", 'type="file" accept="image/*,application/pdf"', "full")}</div></div>
        <p class="small" data-gratis hidden>Sin costo: no lleva pago ni comprobante. Después dale el acceso desde su ficha.</p>
        <div class="field"><label for="bill-notes">Notas internas</label><textarea id="bill-notes" name="notes" rows="2" maxlength="1000"></textarea></div>`,
      guardar: "Crear venta",
      alAbrir: (form) => {
        const f = form.elements;
        const puesto = {};
        // Completa lo que ya tenemos; nunca pisa lo escrito a mano
        const poner = (campo, valor) => { if ((!f[campo].value || f[campo].value === puesto[campo]) && (valor || puesto[campo])) f[campo].value = puesto[campo] = valor || ""; };
        let persona = {};
        const ajustar = () => {
          const factura = f.comprobante_type.value === "factura";
          const gratis = f.amount.value.trim() !== "" && Number(f.amount.value.replace(",", "")) === 0;
          form.querySelector("[data-cobro]").hidden = gratis;
          form.querySelector("[data-gratis]").hidden = !gratis;
          f.taxpayer_doc_type.closest(".field").hidden = factura;
          form.querySelector('label[for="bill-taxpayer_id"]').textContent = factura ? "RUC" : "Número";
          ["medio", "fecha", "operacion", "constancia"].forEach((k) => { f[k].closest(".field").hidden = f.pagado.value === "no"; });
        };
        const contribuyente = () => {
          const factura = f.comprobante_type.value === "factura";
          poner("taxpayer_id", factura ? persona.ruc : persona.num_doc);
          poner("taxpayer_name", factura ? persona.razon_social : persona.nombre || `${f.nombres.value} ${f.apellidos.value}`.trim());
        };
        const traer = async () => {
          persona = f.student_email.value.trim() ? await send("autocompletar", "POST", { email: f.student_email.value.trim() }).catch(() => ({})) : {};
          ["nombres", "apellidos", "celular"].forEach((k) => poner(k, persona[k]));
          if (persona.tipo_doc) f.taxpayer_doc_type.value = persona.tipo_doc;
          if (persona.tipo === "factura" && persona.ruc) f.comprobante_type.value = "factura";
          contribuyente();
          ajustar();
        };
        form.addEventListener("change", (ev) => {
          const nombre = ev.target.name;
          if (nombre === "student_email") traer();
          if (nombre === "course_id") poner("amount", String(cursos.find((c) => String(c.id) === f.course_id.value)?.precio ?? ""));
          if (["comprobante_type", "nombres", "apellidos"].includes(nombre)) contribuyente();
          if (nombre === "taxpayer_id" && /^(\d{8}|\d{11})$/.test(f.taxpayer_id.value.trim())) {
            send("autocompletar", "POST", { documento: f.taxpayer_id.value.trim() }).then((d) => poner("taxpayer_name", d.nombre)).catch(() => {});
          }
          ajustar();
        });
        form.addEventListener("input", (ev) => { if (ev.target === f.amount) ajustar(); });
        send("personas").then((gente) => { form.querySelector("#sale-people").innerHTML = gente.map((p) => `<option value="${escHtml(p.email)}">${escHtml(`${p.nombres} ${p.apellidos}`.trim())}</option>`).join(""); }).catch(() => {});
        ajustar();
        if (email) traer();
      },
      onSubmit: async ({ pagado, medio, fecha, operacion, constancia, ...d }, form) => {
        const falta = [["student_email", "el correo"], ["nombres", "los nombres"], ["course_id", "el curso"], ["amount", "el total (0 si no tiene costo)"]].find(([k]) => !d[k].trim());
        if (falta) throw Object.assign(new Error(`Falta ${falta[1]}.`), { campo: falta[0] });
        creada ||= (await send("orders", "POST", { ...d, student_name: `${d.nombres} ${d.apellidos}`.trim(), payment_method: medio })).id;
        await load();
        const v = buscar(creada);
        if (pagado === "si" && v.saldo) {
          const { id } = await send(`cobranzas/${creada}/pagos`, "POST", { monto: v.saldo / 100, medio, fecha, operacion });
          await adjuntar(id, form.elements.constancia).catch((err) => toast(`El pago se guardó, pero no su constancia: ${err.message}`, "error"));
          await load();
        }
        toast("Venta creada");
        setTimeout(() => ficha(creada));
      },
    });
  }

  function init() {
    q("sale-body").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-sale]");
      const v = b && buscar(Number(b.dataset.sale));
      if (!v) return;
      if (b.dataset.do === "pago") return pago(v);
      if (b.dataset.do === "emitir") return docs.facturar(v.id, { alTerminar: load });
      if (b.dataset.do === "acceso") return acceso(v);
      ficha(v.id);
    }));
    q("sale-totals").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-ver]");
      if (b) filtrar({ estado: b.dataset.ver });
    });
    q("sale-new").addEventListener("click", () => nueva());
    q("sale-complete").addEventListener("click", completar);
  }

  return {
    init, load, filtrar,
    open: async (id) => { await load(); ficha(id); },
    nueva: async (datos) => { await load(); nueva(datos); },
  };
}
