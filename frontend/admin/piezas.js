// Piezas que comparten Ventas, Comprobantes, Gastos, Bancos y Contabilidad. Los montos llegan en céntimos.
import { toast } from "./ui.js?v=20270108";

export const q = (id) => document.getElementById(id);
export const numero = (c) => (Math.abs(c) / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const soles = (c, moneda = "PEN") => `${c < 0 ? "−" : ""}${moneda === "USD" ? "US$" : "S/"} ${numero(c)}`;
export const dia = (iso) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "Sin fecha");
export const orden = (id) => `ORD-${String(id).padStart(4, "0")}`;
export const nombreMes = (mes) => {
  const t = new Date(`${mes}-15T12:00:00`).toLocaleDateString("es-PE", { month: "long", year: "numeric" });
  return t[0].toUpperCase() + t.slice(1);
};

export function createKit({ apiFetch, escHtml }) {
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
  function ventana({ titulo, cuerpo, guardar, onSubmit, alAbrir, clase = "" }) {
    const el = document.createElement("dialog");
    el.className = `ui-dialog student-dialog ${clase}`;
    el.innerHTML = `<form novalidate data-no-dirty><h2>${escHtml(titulo)}</h2><p class="small bill-error" role="alert"></p>${cuerpo}
      <div class="ui-dialog-actions"><button type="button" class="ghost" data-close>${guardar ? "Cancelar" : "Cerrar"}</button>
      ${guardar ? `<button type="submit" class="cta">${guardar}</button>` : ""}</div></form>`;
    const form = el.querySelector("form");
    // Una ventana sobre otra repetiría los mismos id y sus etiquetas apuntarían a la de abajo
    const capas = document.querySelectorAll("dialog[open]").length;
    if (capas) ["id", "for"].forEach((a) => form.querySelectorAll(`[${a}^="bill-"]`).forEach((x) => x.setAttribute(a, `${x.getAttribute(a)}-${capas}`)));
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

  const archivos = (lista) => (lista || []).map((a) => `<button type="button" class="link-btn" data-file="${a.id}" data-name="${escHtml(a.nombre)}">${escHtml(a.nombre)}</button>`).join("");

  // Sube un archivo suelto del formulario, si lo hay
  async function subir(ruta, control) {
    for (const f of control?.files || []) {
      const datos = new FormData();
      datos.append("archivo", f);
      await send(ruta, "POST", datos);
    }
  }

  return { pill, opciones, vacio, entrada, lista, send, descargar, intentar, ventana, archivos, subir };
}
