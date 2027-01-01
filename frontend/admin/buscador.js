// Buscar en todo el panel, con el botón de la barra o con Ctrl+K.
const TIPOS = { alumno: "Alumnos", pedido: "Pedidos", comprobante: "Comprobantes", gasto: "Gastos", banco: "Banco" };

export function createSearch({ apiFetch, escHtml, abrir, puedeAbrir }) {
  let el = null, espera = 0, turno = 0, resultados = [];

  async function buscar(texto) {
    const mio = ++turno;
    const caja = el.querySelector(".finder-results");
    if (texto.trim().length < 2) { caja.innerHTML = ""; return; }
    try {
      const res = await apiFetch(`/api/admin/buscar?q=${encodeURIComponent(texto)}`);
      if (!res.ok) throw new Error();
      const datos = await res.json();
      if (mio !== turno || !el) return;
      resultados = datos.resultados;
      let tipo = "";
      caja.innerHTML = resultados.map((r, n) => `${r.tipo !== tipo ? `<p class="small muted">${TIPOS[(tipo = r.tipo)]}</p>` : ""}<button type="button" data-n="${n}"><strong>${escHtml(r.titulo)}</strong><span class="small muted">${escHtml(r.detalle || "")}</span></button>`).join("")
        || '<p class="muted">No hay resultados.</p>';
    } catch {
      if (mio === turno && el) caja.innerHTML = '<p class="muted">No se pudo buscar. Vuelve a intentarlo.</p>';
    }
  }

  function open() {
    if (el || !puedeAbrir() || document.querySelector("dialog[open]")) return;
    el = document.createElement("dialog");
    el.className = "ui-dialog finder";
    el.setAttribute("aria-label", "Buscar en el panel");
    el.innerHTML = '<input type="search" data-no-dirty placeholder="Alumno, pedido, RUC, comprobante, gasto u operación" aria-label="Buscar en el panel"><div class="finder-results" aria-live="polite"></div>';
    const campo = el.querySelector("input");
    campo.addEventListener("input", (ev) => { ev.stopPropagation(); clearTimeout(espera); espera = setTimeout(() => buscar(campo.value), 220); });
    campo.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); el.querySelector("[data-n]")?.click(); } });
    el.addEventListener("click", (ev) => {
      if (ev.target === el) return el.close();
      const b = ev.target.closest("[data-n]");
      if (!b) return;
      const r = resultados[Number(b.dataset.n)];
      el.close();
      abrir(r);
    });
    el.addEventListener("close", () => { clearTimeout(espera); turno += 1; el.remove(); el = null; });
    document.body.appendChild(el);
    el.showModal();
  }

  function init(boton) {
    boton.addEventListener("click", open);
    document.addEventListener("keydown", (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") { ev.preventDefault(); open(); }
    });
  }

  return { init };
}
