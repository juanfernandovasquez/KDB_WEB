// Salud: la página, los datos y las comunicaciones. Solo muestra; cada aviso dice dónde se arregla.
import { toast } from "./ui.js?v=20270108";
import { createKit, q } from "./piezas.js?v=20270108";

const ESTADO = { ok: ["Bien", "badge-active"], aviso: ["Revisar", "badge-inactive"], error: ["Falla", "badge-danger"], sin_datos: ["Sin datos", "badge-inactive"] };
const hora = (iso) => new Date(`${iso}Z`).toLocaleString("es-PE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", timeZone: "America/Lima" });

export function createHealthSection({ apiFetch, escHtml, goTo, abrir }) {
  const { pill, vacio, send, intentar } = createKit({ apiFetch, escHtml });

  async function load(otraVez = false) {
    q("health-again").disabled = true;
    if (!q("health-cards").children.length) q("health-cards").innerHTML = '<div class="card"><p class="muted">Revisando la página, el Moodle y el correo…</p></div>';
    try {
      pintar(await send(`salud${otraVez ? "?otra_vez=1" : ""}`));
    } finally { q("health-again").disabled = false; }
  }

  function pintar(d) {
    const todas = d.grupos.flatMap((g) => g.tarjetas);
    const malas = todas.filter((t) => t.estado === "error").length, avisos = todas.filter((t) => t.estado === "aviso").length;
    q("health-title").textContent = malas ? `${malas} ${malas === 1 ? "falla" : "fallas"} por atender` : avisos ? `Funciona, con ${avisos} ${avisos === 1 ? "aviso" : "avisos"}` : "Todo funciona";
    q("health-time").textContent = `Revisado a las ${d.hora}`;
    q("health-cards").innerHTML = d.grupos.map((g) => `<section class="card"><h2>${g.nombre}</h2><div class="health-grid">${g.tarjetas.map((t) => `<article>
      <header><h3>${escHtml(t.titulo)}</h3>${pill(ESTADO[t.estado])}</header><p>${escHtml(t.resumen)}</p>
      <dl>${t.medidas.map(([k, v]) => `<div><dt>${escHtml(k)}</dt><dd>${escHtml(String(v))}</dd></div>`).join("")}</dl>
      ${t.nota ? `<p class="small muted">${escHtml(t.nota)}</p>` : ""}${t.ir ? `<button type="button" class="ghost small-btn" data-go="${t.ir}">Abrir</button>` : ""}</article>`).join("")}</div></section>`).join("");
    const enlace = (f) => (f.pedido ? ["pedido", f.pedido] : f.persona ? ["alumno", f.persona] : f.gasto ? ["gasto", f.gasto] : null);
    q("health-records").innerHTML = `<p class="muted">${d.revisiones.length ? `${d.revisadas} revisiones, ${d.revisiones.length} con algo por completar.` : `${d.revisadas} revisiones, todo en orden.`}</p>` + d.revisiones.map((r) => `<details><summary>${escHtml(r.titulo)} <span class="todo-n">${r.total}</span></summary>
      <p class="small">${escHtml(r.porque)} <button type="button" class="link-btn" data-go="${r.ir}">Abrir sección</button></p><ul class="bill-list">${r.filas.map((f) => `<li><div>${escHtml(f.texto || "")}<br><span class="small muted">${escHtml(f.detalle || "")}</span></div>${enlace(f) ? `<button type="button" class="ghost small-btn" data-open="${enlace(f)[0]}" data-id="${enlace(f)[1]}">Abrir</button>` : ""}</li>`).join("")}</ul>
      ${r.total > r.filas.length ? `<p class="small muted">Se muestran ${r.filas.length} de ${r.total}.</p>` : ""}</details>`).join("");
    q("health-mails").innerHTML = d.correos.map((c) => `<tr data-state="${c.enviado ? "ok" : "error"}"><td class="nowrap">${hora(c.created_at)}</td><td>${escHtml(c.para)}</td><td>${escHtml(c.asunto)}</td><td>${pill(c.enviado ? ["Enviado", "badge-active"] : ["Falló", "badge-danger"])}${c.error ? `<br><span class="small muted">${escHtml(c.error)}</span>` : ""}</td></tr>`).join("")
      || vacio(4, "Aquí aparecerá cada correo que envíe la plataforma desde ahora.");
    q("health-log").innerHTML = d.bitacora.map((b) => `<tr><td class="nowrap">${hora(b.created_at)}</td><td>${escHtml(b.quien || "Sistema")}</td><td>${escHtml(b.accion)}<br><span class="small muted">${escHtml(b.detalle || "")}</span></td></tr>`).join("") || vacio(3, "Aquí quedará quién registró cada pago, gasto y comprobante.");
  }

  function init() {
    q("health-again").addEventListener("click", intentar(async () => { await load(true); toast("Revisión terminada"); }));
    q("salud-section").addEventListener("click", intentar(async (ev) => {
      const b = ev.target.closest("[data-go], [data-open]");
      if (b?.dataset.go) await goTo(b.dataset.go);
      if (b?.dataset.open) await abrir({ tipo: b.dataset.open, id: Number(b.dataset.id) });
    }));
  }

  return { init, load: () => load() };
}
