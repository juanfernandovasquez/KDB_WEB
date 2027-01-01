// Bancos: cada cuenta por mes, su estado de cuenta, si cuadra y a qué corresponde cada movimiento.
import { confirmDialog, toast } from "./ui.js?v=20270108";
import { createKit, dia, nombreMes, orden, q, soles } from "./piezas.js?v=20270108";

const MES = { cuadra: ["Cuadra", "badge-active"], no_cuadra: ["No cuadra", "badge-danger"], por_confirmar: ["Falta el estado de cuenta", "badge-inactive"] };

export function createBanksSection({ apiFetch, escHtml }) {
  const { pill, opciones, vacio, entrada, lista, send, descargar, intentar, ventana, archivos, subir } = createKit({ apiFetch, escHtml });
  let d = { cuentas: [], movimientos: [] }, cuentaId = null, mes = null;
  const cuenta = () => d.cuentas.find((c) => c.id === d.cuenta);
  const resumen = () => cuenta()?.meses.find((m) => m.mes === d.mes);

  async function load() {
    const filtro = new URLSearchParams({ ...(cuentaId && { cuenta: cuentaId }), ...(mes && { mes }) });
    d = await send(`bancos?${filtro}`);
    const c = cuenta(), m = resumen(), moneda = c?.moneda;
    q("bank-account").innerHTML = opciones(Object.fromEntries(d.cuentas.map((x) => [x.id, `${x.banco} ${x.numero}`])), String(d.cuenta ?? ""));
    const meses = [...new Set([...(c?.meses.map((x) => x.mes) || []), ...(d.mes ? [d.mes] : [])])].sort().reverse();
    q("bank-month").innerHTML = meses.length ? opciones(Object.fromEntries(meses.map((x) => [x, nombreMes(x)])), d.mes) : '<option value="">Sin movimientos</option>';
    q("bank-month").value = d.mes || "";
    q("bank-upload").disabled = !c;
    q("bank-summary").hidden = !m;
    if (m) {
      const cifra = (t, v) => `<div><dt>${t}</dt><dd>${v === null ? "Sin dato" : soles(v, moneda)}</dd></div>`;
      q("bank-totals").innerHTML = cifra("Saldo inicial", m.inicial) + cifra("Entró", m.abonos) + cifra("Salió", m.cargos) + cifra("Saldo final", m.final);
      const notas = [];
      if (m.diferencia) notas.push(`Hay una diferencia de ${soles(m.diferencia, moneda)} entre el saldo final y los movimientos. Puede faltar un movimiento.`);
      if (m.salto) notas.push(`El saldo inicial no es el final del mes anterior: difiere en ${soles(m.salto, moneda)}.`);
      if (!m.oficial) notas.push("Registra los saldos del estado de cuenta para confirmar que el mes está completo.");
      else if (!m.archivos.length) notas.push("Falta adjuntar el PDF del estado de cuenta.");
      q("bank-state").innerHTML = `${pill(MES[m.estado])} <span>${notas.map(escHtml).join(" ")}</span> ${archivos(m.archivos)}`;
      const fuera = [...d.fuera.cobros.map((p) => `${p.alumno}, ${orden(p.order_id)}, ${dia(p.fecha)}, ${soles(p.monto)}`), ...d.fuera.gastos.map((p) => `${p.beneficiario || p.concepto}, ${dia(p.fecha)}, ${soles(-p.monto, p.moneda)}`)];
      q("bank-outside").hidden = !fuera.length;
      q("bank-outside").innerHTML = `<summary>Registrados en el sistema, pero no en este mes del banco (${fuera.length})</summary><ul>${fuera.map((t) => `<li>${escHtml(t)}</li>`).join("")}</ul>`;
    }
    q("bank-pending").textContent = m?.pendientes || 0;
    q("bank-body").innerHTML = d.movimientos.map((x) => `<tr data-state="${x.propuesta ? "propuesta" : x.estado}">
      <td class="nowrap">${dia(x.fecha)}</td>
      <td>${escHtml(x.descripcion)}${x.operacion ? `<br><span class="small muted">Operación ${escHtml(x.operacion)}</span>` : ""}</td>
      <td class="nowrap">${soles(x.monto, x.moneda)}</td>
      <td>${corresponde(x)}</td>
      <td><div class="row-actions">${x.propuesta ? `<button type="button" class="secondary small-btn" data-move="${x.id}" data-do="aceptar">Confirmar cruce</button>` : ""}
        ${x.estado === "pendiente" ? `<button type="button" class="ghost small-btn" data-move="${x.id}" data-do="resolver">Elegir</button>` : `<button type="button" class="ghost small-btn" data-move="${x.id}" data-do="separar">Deshacer</button>`}</div></td></tr>`).join("")
      || vacio(5, c ? "Sube los movimientos que descargas del banco, en Excel o CSV." : "Agrega una cuenta bancaria para empezar.");
  }

  function corresponde(x) {
    if (x.pagos.length) return x.pagos.map((p) => `${escHtml(p.alumno)} <span class="small muted">${orden(p.order_id)}</span>`).join("<br>");
    if (x.pago_gasto) return `${escHtml(x.pago_gasto.beneficiario || "Gasto")}<br><span class="small muted">${escHtml(x.pago_gasto.concepto)}</span>`;
    if (x.categoria) return escHtml(d.categorias[x.categoria]) + (x.nota ? `<br><span class="small muted">${escHtml(x.nota)}</span>` : "");
    if (x.propuesta) return `¿${escHtml(x.propuesta.alumno || x.propuesta.beneficiario || x.propuesta.concepto)}?<br><span class="small muted">Misma operación y monto</span>`;
    return pill(["Sin identificar", "badge-inactive"]);
  }

  function resolver(m) {
    const abono = m.monto > 0, total = Math.abs(m.monto);
    const casilla = (tipo, id, texto) => `<label><input type="checkbox" data-pick="${tipo}" value="${id}"> ${escHtml(texto)}</label>`;
    const op = (x) => (x.operacion ? `, operación ${x.operacion}` : "");
    const pagos = abono && m.moneda === "PEN" ? d.pagos_libres.filter((p) => p.monto <= total).map((p) => casilla("pago", p.id, `${soles(p.monto)}, ${p.alumno}, ${orden(p.order_id)}${op(p)}`)) : [];
    const hechos = abono ? [] : d.pagos_gasto.filter((p) => p.moneda === m.moneda && p.monto === total).map((p) => casilla("hecho", p.id, `${soles(p.monto, p.moneda)}, ${p.beneficiario || p.concepto}, pagado el ${dia(p.fecha)}${op(p)}`));
    const porPagar = abono ? [] : d.por_pagar.map((g) => casilla("gasto", g.id, `${soles(g.a_pagar)}, ${g.proveedor || ""} ${g.concepto}`));
    const grupo = (titulo, filas) => (filas.length ? `<fieldset class="bill-join"><legend>${titulo}</legend>${filas.join("")}</fieldset>` : "");
    ventana({
      titulo: `${dia(m.fecha)}, ${soles(m.monto, m.moneda)}`,
      cuerpo: `<p class="small">${escHtml(m.descripcion)}</p>${grupo("Pagos de alumnos que llegaron en este abono", pagos)}${grupo("Pagos de gastos ya registrados", hechos)}${grupo("Gastos por pagar que cubre este cargo", porPagar)}
        ${!abono && !hechos.length && !porPagar.length ? '<p class="small">Si es un gasto, regístralo primero en Gastos y vuelve aquí.</p>' : ""}
        <h3>Si no es ninguno, elige qué es</h3><div class="form-grid">${lista("categoria", "Tipo de movimiento", { "": "Elegir", ...d.categorias }, "")}${entrada("nota", "Nota", "", 'type="text" maxlength="300"')}</div>`,
      guardar: "Guardar",
      onSubmit: async (campos, form) => {
        const de = (tipo) => [...form.querySelectorAll(`[data-pick="${tipo}"]:checked`)].map((x) => Number(x.value));
        const [p, h, g] = [de("pago"), de("hecho"), de("gasto")];
        if ([p.length, h.length, g.length, campos.categoria].filter(Boolean).length !== 1 || h.length > 1) throw new Error("Elige una sola opción: los pagos, los gastos o el tipo de movimiento.");
        if (p.length) await send(`bancos/movimientos/${m.id}/conciliar`, "POST", { pagos: p });
        else if (h.length || g.length) await send(`bancos/movimientos/${m.id}/gasto`, "POST", h.length ? { pago: h[0] } : { gastos: g });
        else await send(`bancos/movimientos/${m.id}/clasificar`, "POST", campos);
        toast("Movimiento identificado");
        await load();
      },
    });
  }

  const estadoDeCuenta = () => {
    const c = cuenta(), m = resumen();
    const v = (n) => (n === null || n === undefined ? "" : (n / 100).toFixed(2));
    const el = ventana({
      titulo: `Estado de cuenta, ${c.banco} ${c.numero.slice(-4)}`,
      cuerpo: `<p class="small">Copia los saldos tal como salen en el documento del banco.</p><div class="form-grid">
        ${entrada("mes", "Mes", d.mes || "", 'type="month"', "full")}${entrada("saldo_inicial", "Saldo inicial", v(m?.inicial), 'type="text" inputmode="decimal"')}${entrada("saldo_final", "Saldo final", v(m?.final), 'type="text" inputmode="decimal"')}
        ${entrada("adjunto", "Estado de cuenta en PDF", "", 'type="file" accept=".pdf,.jpg,.jpeg,.png"', "full")}</div>
        ${m ? `<ul class="bill-list">${m.archivos.map((a) => `<li><span>${archivos([a])}</span><button type="button" class="ghost small-btn" data-remove="${a.id}">Quitar archivo</button></li>`).join("")}
          ${m.n ? '<li><span class="small muted">¿Cargaste el archivo en la cuenta equivocada?</span><button type="button" class="ghost small-btn" data-clear>Quitar los movimientos del mes</button></li>' : ""}</ul>` : ""}`,
      guardar: "Guardar",
      onSubmit: async ({ adjunto, ...campos }, form) => {
        const { id } = await send(`bancos/cuentas/${c.id}/${campos.mes || "0"}`, "PUT", campos);
        mes = campos.mes;
        await subir(`bancos/estados/${id}/archivos`, form.elements.adjunto);
        toast("Estado de cuenta guardado");
        await load();
      },
    });
    el.addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-file], [data-remove], [data-clear]");
      if (!b) return;
      if (b.dataset.file) return descargar(`archivos/${b.dataset.file}`, b.dataset.name);
      if (b.dataset.remove) {
        if (!(await confirmDialog("Quitar este archivo\nSe borra del servidor."))) return;
        await send(`archivos/${b.dataset.remove}`, "DELETE");
      } else {
        if (!(await confirmDialog(`Quitar los ${m.n} movimientos de ${nombreMes(m.mes)}\nPuedes volver a cargarlos desde el archivo del banco.`, { confirmLabel: "Quitar" }))) return;
        await send(`bancos/cuentas/${c.id}/${m.mes}`, "DELETE");
      }
      el.close();
      await load();
    }));
  };

  const reglas = () => ventana({
    titulo: "Reglas automáticas",
    cuerpo: `<p class="small">Un cargo cuya descripción contenga el texto se identifica solo. Los abonos siempre los revisa una persona.</p>
      <div class="bill-rules">${[...d.reglas, {}, {}].map((r) => `<div data-rule><input type="text" maxlength="60" value="${escHtml(r.contiene || "")}" placeholder="Texto del banco" aria-label="Texto que contiene">
        <select class="form-select" aria-label="Tipo de movimiento">${opciones({ "": "Elegir", ...d.categorias }, r.categoria || "")}</select></div>`).join("")}</div>`,
    guardar: "Guardar",
    onSubmit: async (_, form) => {
      const lista_ = [...form.querySelectorAll("[data-rule]")].map((f) => ({ contiene: f.querySelector("input").value.trim(), categoria: f.querySelector("select").value })).filter((r) => r.contiene);
      const { aplicadas } = await send("bancos/reglas", "PUT", { reglas: lista_ });
      toast(aplicadas ? `Reglas guardadas. Identificaron ${aplicadas} movimientos.` : "Reglas guardadas");
      await load();
    },
  });

  const nuevaCuenta = () => ventana({
    titulo: "Nueva cuenta bancaria",
    cuerpo: `<p class="small">Las cuentas de Medios de pago ya aparecen aquí. Agrega las que no se muestran a los alumnos.</p><div class="form-grid">${entrada("banco", "Banco")}${lista("moneda", "Moneda", { PEN: "Soles", USD: "Dólares" }, "PEN")}
      ${entrada("numero", "Número de cuenta")}${entrada("cci", "CCI")}${entrada("titular", "Titular", "", 'type="text"', "full")}</div>`,
    guardar: "Agregar",
    onSubmit: async (campos) => { await send("bancos/cuentas", "POST", campos); toast("Cuenta agregada"); await load(); },
  });

  function init() {
    q("bank-account").addEventListener("change", intentar(async (ev) => { cuentaId = ev.target.value; mes = null; await load(); }));
    q("bank-month").addEventListener("change", intentar(async (ev) => { mes = ev.target.value; await load(); }));
    q("bank-new").addEventListener("click", nuevaCuenta);
    q("bank-rules").addEventListener("click", reglas);
    q("bank-statement").addEventListener("click", () => cuenta() && estadoDeCuenta());
    q("bank-upload").addEventListener("click", () => q("bank-file").click());
    q("bank-file").addEventListener("change", intentar(async (ev) => {
      const archivo = ev.target.files[0];
      ev.target.value = "";
      if (!archivo) return;
      const datos = new FormData();
      datos.append("archivo", archivo);
      const r = await send(`bancos/cuentas/${d.cuenta}/movimientos`, "POST", datos);
      toast(r.nuevos ? `${r.nuevos} movimientos nuevos de ${r.leidos}` : "Esos movimientos ya estaban cargados");
      mes = r.mes;
      await load();
    }));
    q("bank-state").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-file]");
      if (b) await descargar(`archivos/${b.dataset.file}`, b.dataset.name);
    }));
    q("bank-body").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-move]");
      if (!b) return;
      const m = d.movimientos.find((x) => x.id === Number(b.dataset.move));
      if (b.dataset.do === "resolver") return resolver(m);
      b.disabled = true;
      try {
        if (b.dataset.do === "aceptar") await (m.monto > 0 ? send(`bancos/movimientos/${m.id}/conciliar`, "POST", { pagos: [m.propuesta.id] }) : send(`bancos/movimientos/${m.id}/gasto`, "POST", { pago: m.propuesta.id }));
        else if (await confirmDialog("Deshacer\nEl movimiento vuelve a quedar sin identificar. El pago registrado no cambia.", { confirmLabel: "Deshacer" })) await send(`bancos/movimientos/${m.id}/separar`, "POST");
        await load();
      } finally { b.disabled = false; }
    }));
  }

  async function open(cuenta_, mes_) {
    cuentaId = cuenta_;
    mes = mes_;
    await load();
  }

  return { init, load, open };
}
