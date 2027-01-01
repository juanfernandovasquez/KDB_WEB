// Contabilidad: cómo va el mes, qué falta para entregarlo y la descarga para el contador.
import { toast } from "./ui.js?v=20270108";
import { createKit, dia, nombreMes, orden, q, soles } from "./piezas.js?v=20270108";

export function createAccountingSection({ apiFetch, escHtml, goTo }) {
  const { vacio, entrada, send, descargar, intentar, ventana } = createKit({ apiFetch, escHtml });
  let d = null;

  async function load() {
    d = await send(`contabilidad?mes=${q("acc-month").value}`);
    q("acc-month").value = d.mes;
    q("acc-month").max = d.hoy.slice(0, 7);
    const t = d.totales;
    const cifra = (titulo, valor, nota) => `<div><dt>${titulo}</dt><dd>${soles(valor)}</dd><dd class="small muted">${nota}</dd></div>`;
    q("acc-totals").innerHTML = cifra("Ventas", t.ventas, `Comprobantes: ${d.documentos.ventas}`) + cifra("Compras y gastos", t.compras, `Documentos: ${d.documentos.compras}`)
      + cifra("IGV por pagar, estimado", t.igv, `${soles(t.ventas_igv)} menos ${soles(t.compras_igv)}`) + cifra("Cobrado menos pagado", t.resultado, `${soles(t.cobrado)} menos ${soles(t.pagado)}`);
    const faltan = d.control.filter((c) => c.n);
    q("acc-control").innerHTML = faltan.length ? faltan.map((c) => `<li><div><strong>${escHtml(c.titulo)}${c.n > 1 ? `: ${c.n}` : ""}</strong><br><span class="small muted">${escHtml(c.ayuda)}</span></div><button type="button" class="ghost small-btn" data-go="${c.ir}">Resolver</button></li>`).join("")
      : '<li><strong>El mes está completo</strong></li>';
    const ultima = d.entregas[0];
    q("acc-delivery").textContent = !ultima ? "Todavía no se ha entregado al contador." : `Entregado el ${dia(ultima.created_at)} por ${ultima.quien}.${d.nuevos ? ` Después cambiaron ${d.nuevos} registros: conviene enviarlo otra vez.` : ""}`;
    q("acc-dates").hidden = !d.sin_fecha.length;
    q("acc-dates-text").textContent = `Pagos anteriores sin fecha: ${d.sin_fecha.length}. No entran a ningún mes hasta que la pongas.`;
    q("acc-year").innerHTML = d.anio.map((f) => `<tr><td><button type="button" class="link-btn" data-month="${f.mes}">${nombreMes(f.mes)}</button></td><td class="nowrap">${soles(f.totales.ventas)}</td><td class="nowrap">${soles(f.totales.compras)}</td>
      <td class="nowrap">${soles(f.totales.igv)}</td><td class="nowrap">${soles(f.totales.resultado)}</td><td>${f.faltan ? `${f.faltan} por completar` : "Completo"}</td><td>${f.entregado_at ? `${dia(f.entregado_at)}${f.nuevos ? ", con cambios" : ""}` : "Sin entregar"}</td></tr>`).join("");
    q("acc-courses").innerHTML = d.cursos.map((c) => `<tr><td>${escHtml(c.curso)}</td><td>${c.alumnos}</td><td class="nowrap">${soles(c.cobrado)}</td><td class="nowrap">${soles(c.gastado)}</td><td class="nowrap"><strong>${soles(c.cobrado - c.gastado)}</strong></td></tr>`).join("") || vacio(5, "Todavía no hay cursos.");
  }

  const ponerFechas = () => ventana({
    titulo: "Fechas de pagos anteriores",
    cuerpo: `<p class="small">Se propone la fecha del pedido. Corrígela con la del depósito si fue otro día, o déjala vacía si aún no la sabes.</p>
      <ul class="bill-list">${d.sin_fecha.map((p) => `<li><div><strong>${escHtml(p.alumno)}</strong><br><span class="small muted">${orden(p.order_id)}, ${soles(p.monto)}</span></div><input type="date" data-pay="${p.id}" value="${p.pedido_at}" max="${d.hoy}" aria-label="Fecha del pago de ${escHtml(p.alumno)}"></li>`).join("")}</ul>`,
    guardar: "Guardar fechas",
    onSubmit: async (_, form) => {
      await send("pagos/fechas", "PUT", { fechas: Object.fromEntries([...form.querySelectorAll("[data-pay]")].filter((i) => i.value).map((i) => [i.dataset.pay, i.value])) });
      toast("Fechas guardadas");
      await load();
    },
  });

  function init() {
    q("acc-month").addEventListener("change", intentar(load));
    q("acc-dates-btn").addEventListener("click", ponerFechas);
    for (const [id, ext] of [["acc-zip", "zip"], ["acc-excel", "xlsx"]]) {
      q(id).addEventListener("click", intentar(async (ev) => {
        ev.target.disabled = true;
        try { await descargar(`contabilidad/${d.mes}.${ext}`, `Contabilidad_${d.mes}.${ext}`); } finally { ev.target.disabled = false; }
      }));
    }
    q("acc-deliver").addEventListener("click", () => ventana({
      titulo: `Entregado: ${nombreMes(d.mes)}`,
      cuerpo: `<p class="small">Anota que ya le enviaste el paquete al contador. Si algo cambia después, aparecerá aquí.</p>${entrada("nota", "Nota", "", 'type="text" maxlength="300"')}`,
      guardar: "Marcar como entregado",
      onSubmit: async (campos) => { await send(`contabilidad/${d.mes}/entrega`, "POST", campos); toast("Entrega anotada"); await load(); },
    }));
    q("contabilidad-section").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-go], [data-month]");
      if (b?.dataset.go) await goTo(b.dataset.go);
      if (b?.dataset.month) { q("acc-month").value = b.dataset.month; await load(); window.scrollTo({ top: 0 }); }
    }));
  }

  return { init, load };
}
