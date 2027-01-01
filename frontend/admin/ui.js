// Piezas compartidas del panel: avisos, diálogos, pestañas y listas ordenables.

const q = (id) => document.getElementById(id);

export function toast(message, type = "ok") {
  const el = document.createElement("div");
  el.className = `toast toast--${type}`;
  el.textContent = message;
  q("toasts").appendChild(el);
  setTimeout(() => el.remove(), type === "error" ? 7000 : 3500);
}

function dialog({ title, message = "", confirmLabel = "Aceptar", danger = false, input = null }) {
  return new Promise((resolve) => {
    const el = document.createElement("dialog");
    el.className = "ui-dialog";
    el.innerHTML = `
      <form method="dialog">
        <h2></h2>
        <p></p>
        ${input === null ? "" : '<input type="text">'}
        <div class="ui-dialog-actions">
          <button type="button" class="ghost" data-cancel>Cancelar</button>
          <button type="submit" class="${danger ? "danger-solid" : "cta"}" value="ok"></button>
        </div>
      </form>`;
    el.querySelector("h2").textContent = title;
    const p = el.querySelector("p");
    p.textContent = message;
    p.hidden = !message;
    el.querySelector('[type="submit"]').textContent = confirmLabel;
    const field = el.querySelector("input");
    if (field) field.value = input;
    el.querySelector("[data-cancel]").addEventListener("click", () => el.close(""));
    el.addEventListener("close", () => {
      const ok = el.returnValue === "ok";
      el.remove();
      if (field) resolve(ok ? field.value.trim() : null);
      else resolve(ok);
    });
    document.body.appendChild(el);
    el.showModal();
    if (field) field.select();
  });
}

// La primera línea del mensaje es el título y el resto la explicación
export function confirmDialog(text, options = {}) {
  const [title, ...rest] = text.split("\n").filter(Boolean);
  return dialog({ title, message: rest.join("\n"), confirmLabel: "Eliminar", danger: true, ...options });
}

export const promptDialog = (title, value = "") => dialog({ title, input: value, confirmLabel: "Guardar" });

// Botones para subir, bajar y quitar dentro de cualquier [data-rep-item]
export const repTools = () => `
  <div class="rep-tools">
    <button type="button" data-rep="up" aria-label="Subir" title="Subir">↑</button>
    <button type="button" data-rep="down" aria-label="Bajar" title="Bajar">↓</button>
    <button type="button" data-rep="remove" aria-label="Quitar" title="Quitar">✕</button>
  </div>`;

export function repItem(html, className = "") {
  const el = document.createElement("div");
  el.className = `rep-item ${className}`.trim();
  el.dataset.repItem = "";
  el.innerHTML = `<div class="rep-body">${html}</div>${repTools()}`;
  return el;
}

const notifyChange = (el) => el.dispatchEvent(new Event("input", { bubbles: true }));

function selectTab(button) {
  const bar = button.closest(".tabs");
  bar.querySelectorAll("[data-tab]").forEach((btn) => {
    const active = btn === button;
    btn.setAttribute("aria-selected", String(active));
    q(btn.dataset.tab).classList.toggle("hidden", !active);
  });
}

function filterTable(tbodyId) {
  const term = (document.querySelector(`[data-filter-table="${tbodyId}"]`)?.value || "").toLowerCase().trim();
  const state = document.querySelector(`[data-filter-state="${tbodyId}"]`)?.value || "";
  q(tbodyId).querySelectorAll("tr").forEach((row) => {
    const matches = row.textContent.toLowerCase().includes(term) && (!state || (row.dataset.state || "").split(" ").includes(state));
    row.hidden = !matches;
  });
}

export function initUi() {
  document.addEventListener("click", (ev) => {
    const tab = ev.target.closest("[data-tab]");
    if (tab) return selectTab(tab);

    const tool = ev.target.closest("[data-rep]");
    if (!tool) return;
    const item = tool.closest("[data-rep-item]");
    const list = item.parentElement;
    if (tool.dataset.rep === "remove") item.remove();
    if (tool.dataset.rep === "up") item.previousElementSibling?.before(item);
    if (tool.dataset.rep === "down") item.nextElementSibling?.after(item);
    if (tool.isConnected) tool.focus();
    notifyChange(list);
  });

  document.addEventListener("input", (ev) => {
    const id = ev.target.dataset?.filterTable || ev.target.dataset?.filterState;
    if (id) filterTable(id);
  });

  // Al recargar una tabla se vuelve a aplicar la búsqueda escrita
  document.querySelectorAll("[data-filter-table]").forEach((input) => {
    const id = input.dataset.filterTable;
    new MutationObserver(() => filterTable(id)).observe(q(id), { childList: true });
  });
}

// katweb-admin.js es un script clásico y no puede importar este módulo
window.adminUi = { toast, confirmDialog };
