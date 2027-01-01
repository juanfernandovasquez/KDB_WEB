// Gastos: qué se compró, con qué sustento, y si ya se pagó y salió del banco.
import { confirmDialog, toast } from "./ui.js?v=20270108";
import { createKit, dia, q, soles } from "./piezas.js?v=20270108";

const ESTADO = { por_pagar: ["Por pagar", "badge-inactive"], vencido: ["Vencido", "badge-danger"], pagado: ["Pagado", "badge-active"] };
const ref = (id) => `G-${String(id).padStart(4, "0")}`;
const monto = (c) => (c ? (c / 100).toFixed(2) : "");

export function createExpensesSection({ apiFetch, escHtml }) {
  const { pill, vacio, entrada, lista, send, descargar, intentar, ventana, archivos, subir } = createKit({ apiFetch, escHtml });
  let d = { gastos: [] };
  const elegidos = new Set();

  async function load() {
    d = await send("gastos");
    [...elegidos].forEach((id) => { if (!d.gastos.some((g) => g.id === id && !g.pago_id)) elegidos.delete(id); });
    const mes = d.hoy.slice(0, 7);
    const suma = (filas, campo) => soles(filas.reduce((t, g) => t + g[campo], 0));
    q("exp-month").textContent = suma(d.gastos.filter((g) => g.fecha.startsWith(mes)), "monto");
    q("exp-due").textContent = suma(d.gastos.filter((g) => !g.pago_id), "a_pagar");
    q("exp-overdue").textContent = suma(d.gastos.filter((g) => g.estado === "vencido"), "a_pagar");
    q("exp-missing").textContent = d.gastos.filter((g) => g.observaciones.length).length;
    q("exp-body").innerHTML = d.gastos.map((g) => `<tr data-state="${g.estado}">
      <td>${g.pago_id ? "" : `<input type="checkbox" data-pick="${g.id}" aria-label="Elegir ${escHtml(g.concepto)}"${elegidos.has(g.id) ? " checked" : ""}>`}</td>
      <td class="nowrap">${dia(g.fecha)}<br><span class="small muted">${ref(g.id)}</span></td>
      <td><strong>${escHtml(g.concepto)}</strong><br><span class="small muted">${escHtml([g.categoria, g.curso].filter(Boolean).join(", "))}</span></td>
      <td>${escHtml(g.proveedor || "")}${g.reembolsar_a ? `<br><span class="small muted">Reembolsar a ${escHtml(g.reembolsar_a)}</span>` : ""}</td>
      <td>${escHtml(d.tipos[g.tipo_doc])}${g.numero_doc ? ` <span class="nowrap">${escHtml(g.numero_doc)}</span>` : ""}${g.archivos.length ? `<br>${archivos(g.archivos)}` : ""}
        ${g.observaciones.map((o) => `<br><span class="small bill-warn">${escHtml(o)}</span>`).join("")}</td>
      <td class="nowrap">${soles(g.monto)}${g.moneda === "USD" ? `<br><span class="small muted">${soles(g.monto_original, "USD")}</span>` : ""}${g.retencion ? `<br><span class="small muted">Retención ${soles(g.retencion)}</span>` : ""}</td>
      <td>${pill(ESTADO[g.estado])}<br><span class="small muted">${g.pago_id ? `${dia(g.pagado_at)}${g.movimiento_id ? ", está en el banco" : g.medio === "efectivo" ? ", en efectivo" : ", sin cruzar"}` : g.vence_at ? `Vence ${dia(g.vence_at)}` : ""}</span></td>
      <td><div class="row-actions">${g.pago_id ? "" : `<button type="button" class="secondary small-btn" data-exp="${g.id}" data-do="pagar">Pagar</button>`}<button type="button" class="ghost small-btn" data-exp="${g.id}" data-do="editar">Ver</button></div></td>
    </tr>`).join("") || vacio(8, "Todavía no hay gastos. Registra el primero o sube el XML que te envió el proveedor.");
    pintarElegidos();
  }

  function pintarElegidos() {
    const filas = d.gastos.filter((g) => elegidos.has(g.id));
    q("exp-pay").hidden = !filas.length;
    q("exp-pay").textContent = `Pagar ${filas.length} juntos, ${soles(filas.reduce((t, g) => t + g.a_pagar, 0))}`;
  }

  function editar(g, previo = null, xml = null) {
    const x = g ? { ...g, monto: monto(g.monto_original), igv: monto(g.igv), retencion: monto(g.retencion) } : { tipo_doc: "factura", fecha: d.hoy, moneda: "PEN", ...previo };
    const categorias = Object.fromEntries([["", "Elegir"], ...d.categorias.filter((c) => c.activa || c.id === x.categoria_id).map((c) => [c.id, c.nombre])]);
    const el = ventana({
      titulo: g ? `${ref(g.id)}, ${g.concepto}` : "Nuevo gasto",
      cuerpo: `${previo?.aviso ? `<p class="bill-note">${escHtml(previo.aviso)}</p>` : ""}<div class="form-grid">
        ${entrada("concepto", "En qué se gastó", x.concepto, 'type="text" maxlength="300"', "full")}
        ${lista("categoria_id", "Categoría", categorias, String(x.categoria_id ?? ""))}
        ${lista("curso_id", "Curso", { "": "Ninguno", ...Object.fromEntries(d.cursos.map((c) => [c.id, c.titulo])) }, String(x.curso_id ?? ""))}
        ${lista("tipo_doc", "Comprobante", d.tipos, x.tipo_doc)}
        ${entrada("numero_doc", "Número", x.numero_doc, 'type="text" maxlength="40" placeholder="F001-123"')}
        ${entrada("proveedor_doc", "RUC o DNI del proveedor", x.proveedor_doc, 'type="text" maxlength="15" list="exp-docs"')}
        ${entrada("proveedor", "Proveedor", x.proveedor, 'type="text" maxlength="200" list="exp-names"')}
        ${entrada("fecha", "Fecha del comprobante", x.fecha, 'type="date"')}
        ${entrada("vence_at", "Vence", x.vence_at, 'type="date"')}
        ${lista("moneda", "Moneda", { PEN: "Soles", USD: "Dólares" }, x.moneda)}
        ${entrada("monto", "Total del comprobante", x.monto, 'type="text" inputmode="decimal"')}
        ${entrada("tipo_cambio", "Tipo de cambio", x.tipo_cambio, 'type="text" inputmode="decimal" placeholder="3.75"')}
        ${entrada("igv", "IGV incluido (S/)", x.igv, 'type="text" inputmode="decimal"')}
        ${entrada("retencion", "Retención (S/)", x.retencion, 'type="text" inputmode="decimal"')}
        ${entrada("reembolsar_a", "Lo pagó alguien del equipo", x.reembolsar_a, 'type="text" maxlength="200" placeholder="Nombre de quien recibe el reembolso"', "full")}
        ${entrada("notas", "Notas", x.notas, 'type="text" maxlength="1000"', "full")}
        ${entrada("adjunto", xml ? "Agregar también el PDF" : "Comprobante en PDF, foto o XML", "", 'type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.xml"', "full")}</div>
        <datalist id="exp-docs">${d.proveedores.filter((p) => p.doc).map((p) => `<option value="${escHtml(p.doc)}">${escHtml(p.nombre)}</option>`).join("")}</datalist>
        <datalist id="exp-names">${d.proveedores.map((p) => `<option value="${escHtml(p.nombre)}">`).join("")}</datalist>
        ${g ? `<ul class="bill-list">${g.archivos.map((a) => `<li><span>${archivos([a])}</span><button type="button" class="ghost small-btn" data-remove="${a.id}">Quitar archivo</button></li>`).join("")}
          ${g.pago_id ? `<li><span>Pagado el ${dia(g.pagado_at)}, ${escHtml(d.medios[g.medio])}${g.operacion ? `, operación ${escHtml(g.operacion)}` : ""}</span>${g.movimiento_id ? '<span class="small muted">Está en el banco</span>' : '<button type="button" class="ghost small-btn" data-undo>Deshacer pago</button>'}</li>`
            : '<li><span class="small muted">Si fue un error, puedes eliminarlo.</span><button type="button" class="ghost small-btn" data-delete>Eliminar gasto</button></li>'}</ul>` : ""}`,
      guardar: "Guardar",
      alAbrir: (form) => {
        const f = form.elements;
        const ajustar = (ev) => {
          const tipo = f.tipo_doc.value;
          const ver = (campo, si) => { f[campo].closest(".field").hidden = !si; };
          ver("numero_doc", tipo !== "sin_comprobante");
          ver("igv", d.con_igv.includes(tipo));
          ver("retencion", tipo === "rh");
          ver("tipo_cambio", f.moneda.value === "USD");
          if (ev?.target === f.proveedor_doc) f.proveedor.value = d.proveedores.find((p) => p.doc === f.proveedor_doc.value.trim())?.nombre || f.proveedor.value;
          if (ev?.target === f.proveedor && !f.proveedor_doc.value) f.proveedor_doc.value = d.proveedores.find((p) => p.nombre === f.proveedor.value)?.doc || "";
        };
        form.addEventListener("change", ajustar);
        ajustar();
      },
      onSubmit: async ({ adjunto, ...campos }, form) => {
        const { id } = await send(g ? `gastos/${g.id}` : "gastos", g ? "PUT" : "POST", campos);
        // El gasto ya está guardado: un archivo que falla no debe invitar a registrarlo otra vez
        try {
          if (xml) await subir(`gastos/${id}/archivos`, { files: [xml] });
          await subir(`gastos/${id}/archivos`, form.elements.adjunto);
          toast("Gasto guardado");
        } catch (err) {
          toast(`El gasto quedó guardado, pero falta su archivo: ${err.message}`, "error");
        }
        await load();
      },
    });
    el.addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-file], [data-remove], [data-undo], [data-delete]");
      if (!b) return;
      if (b.dataset.file) return descargar(`archivos/${b.dataset.file}`, b.dataset.name);
      if (b.dataset.remove) {
        if (!(await confirmDialog("Quitar este archivo\nSe borra del servidor."))) return;
        await send(`archivos/${b.dataset.remove}`, "DELETE");
      } else if ("undo" in b.dataset) {
        const juntos = d.gastos.filter((o) => o.pago_id === g.pago_id).length;
        if (!(await confirmDialog(`Deshacer el pago\n${juntos > 1 ? `Los ${juntos} gastos que se pagaron juntos vuelven` : "El gasto vuelve"} a quedar por pagar.`, { confirmLabel: "Deshacer" }))) return;
        await send(`gastos/pagos/${g.pago_id}`, "DELETE");
      } else {
        if (!(await confirmDialog("Eliminar este gasto\nTambién se borran sus archivos."))) return;
        await send(`gastos/${g.id}`, "DELETE");
      }
      el.close();
      await load();
    }));
  }

  function pagar(filas) {
    const total = filas.reduce((t, g) => t + g.a_pagar, 0);
    const unico = filas.length === 1 ? filas[0] : null;
    const destino = d.proveedores.find((p) => p.nombre === (filas[0].reembolsar_a || filas[0].proveedor));
    ventana({
      titulo: `Registrar pago de ${soles(total)}`,
      cuerpo: `<p class="small">Anota una transferencia que ya hiciste. El sistema no mueve dinero.</p>
        <ul class="bill-list">${filas.map((g) => `<li><span>${escHtml(g.concepto)}</span><strong>${soles(g.a_pagar)}</strong></li>`).join("")}</ul>
        ${destino && (destino.cuenta || destino.cci) ? `<p class="bill-note">${escHtml(destino.nombre)}: ${escHtml([destino.banco, destino.cuenta, destino.cci && `CCI ${destino.cci}`].filter(Boolean).join(", "))}</p>` : ""}
        <div class="form-grid">${entrada("fecha", "Fecha", d.hoy, `type="date" max="${d.hoy}"`)}${lista("medio", "Medio", d.medios, "transferencia")}
        ${lista("cuenta_id", "Salió de", Object.fromEntries(d.cuentas.map((c) => [c.id, `${c.banco} ${c.numero} (${c.moneda === "USD" ? "dólares" : "soles"})`])), "")}
        ${entrada("operacion", "N.º de operación", "", 'type="text" maxlength="40"')}
        ${entrada("monto", "Monto que salió, si fue distinto", "", 'type="text" inputmode="decimal"')}${entrada("nota", "Nota", "", 'type="text" maxlength="300"')}</div>`,
      guardar: "Registrar pago",
      alAbrir: (form) => form.addEventListener("change", () => { form.elements.cuenta_id.closest(".field").hidden = form.elements.medio.value === "efectivo"; }),
      onSubmit: async (campos) => {
        await send("gastos/pagar", "POST", { ...campos, gastos: filas.map((g) => g.id) });
        elegidos.clear();
        toast(unico ? "Pago registrado" : "Pagos registrados");
        await load();
      },
    });
  }

  const verProveedores = () => {
    const el = ventana({
      titulo: "Proveedores",
      cuerpo: `<ul class="bill-list">${d.proveedores.map((p) => `<li><div><strong>${escHtml(p.nombre)}</strong><br><span class="small muted">${escHtml([p.doc, `${p.gastos} gastos`, soles(p.total)].filter(Boolean).join(", "))}</span></div>
        <button type="button" class="ghost small-btn" data-provider="${p.id}">Editar</button></li>`).join("") || '<li class="muted small">Se agregan solos al registrar un gasto.</li>'}</ul>`,
    });
    el.addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-provider]");
      if (!b) return;
      const p = d.proveedores.find((x) => x.id === Number(b.dataset.provider));
      el.close();
      ventana({
        titulo: p.nombre,
        cuerpo: `<div class="form-grid">${entrada("nombre", "Nombre o razón social", p.nombre, 'type="text" maxlength="200"', "full")}${entrada("doc", "RUC o DNI", p.doc, 'type="text" maxlength="15"')}
          ${entrada("email", "Correo", p.email, 'type="email"')}${entrada("banco", "Banco", p.banco)}${entrada("cuenta", "Cuenta", p.cuenta)}${entrada("cci", "CCI", p.cci)}${entrada("notas", "Notas", p.notas)}</div>`,
        guardar: "Guardar",
        onSubmit: async (campos) => { await send(`proveedores/${p.id}`, "PUT", campos); toast("Proveedor guardado"); await load(); },
      });
    });
  };

  const verCategorias = () => ventana({
    titulo: "Categorías de gasto",
    cuerpo: `<div class="bill-rules">${[...d.categorias, {}, {}].map((c) => `<div data-cat="${c.id || ""}"><input type="text" maxlength="60" value="${escHtml(c.nombre || "")}" placeholder="Nueva categoría" aria-label="Nombre de la categoría">
      ${c.id ? `<label><input type="checkbox"${c.activa ? " checked" : ""}> Visible</label>` : ""}</div>`).join("")}</div>`,
    guardar: "Guardar",
    onSubmit: async (_, form) => {
      const categorias = [...form.querySelectorAll("[data-cat]")].map((f) => ({ id: Number(f.dataset.cat) || null, nombre: f.querySelector('[type="text"]').value.trim(), activa: f.querySelector('[type="checkbox"]')?.checked ?? true }));
      await send("gastos/categorias", "PUT", { categorias: categorias.filter((c) => c.id || c.nombre) });
      toast("Categorías guardadas");
      await load();
    },
  });

  function init() {
    q("exp-body").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-exp], [data-file]");
      if (b?.dataset.file) return descargar(`archivos/${b.dataset.file}`, b.dataset.name);
      if (!b) return;
      const g = d.gastos.find((x) => x.id === Number(b.dataset.exp));
      if (b.dataset.do === "pagar") pagar([g]); else editar(g);
    }));
    q("exp-body").addEventListener("change", (ev) => {
      const id = Number(ev.target.dataset.pick);
      if (!id) return;
      if (ev.target.checked) elegidos.add(id); else elegidos.delete(id);
      pintarElegidos();
    });
    q("exp-pay").addEventListener("click", () => pagar(d.gastos.filter((g) => elegidos.has(g.id))));
    q("exp-new").addEventListener("click", () => editar(null));
    q("exp-providers").addEventListener("click", verProveedores);
    q("exp-categories").addEventListener("click", verCategorias);
    q("exp-xml").addEventListener("click", () => q("exp-file").click());
    q("exp-file").addEventListener("change", intentar(async (ev) => {
      const archivo = ev.target.files[0];
      ev.target.value = "";
      if (!archivo) return;
      const datos = new FormData();
      datos.append("archivo", archivo);
      const x = await send("gastos/leer-xml", "POST", datos);
      editar(null, {
        aviso: x.aviso, concepto: x.detalle, tipo_doc: x.tipo, numero_doc: x.numero, proveedor_doc: x.emisor.doc, proveedor: x.emisor.nombre, fecha: x.fecha,
        vence_at: x.vence_at, moneda: x.moneda, monto: monto(x.total), igv: x.moneda === "PEN" ? monto(x.igv) : "",
      }, archivo);
    }));
  }

  async function open(id) {
    await load();
    const g = d.gastos.find((x) => x.id === id);
    if (g) editar(g);
  }

  return { init, load, open };
}
