// Editores de la portada y de la página de cursos.
import { repItem } from "./ui.js?v=20261231";

const q = (id) => document.getElementById(id);
const SITE_ROOT = new URL("../", document.baseURI).href;

const parseJson = (text) => {
  try {
    const data = JSON.parse(text || "");
    return data && typeof data === "object" ? data : {};
  } catch (_) {
    return {};
  }
};

async function fetchPage(apiFetch, page) {
  const res = await apiFetch(`/config/page/${page}`);
  if (!res.ok) throw new Error(`No se pudo cargar el contenido (${res.status})`);
  return res.json();
}

// Se reenvía la página completa: el servidor reemplaza lo que no recibe
async function savePageJson(apiFetch, pageKey, pageData, json) {
  const html = JSON.stringify(json);
  const res = await apiFetch(`/config/page/${pageKey}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...pageData, story: { ...pageData.story, html } }),
  });
  if (!res.ok) throw new Error(`No se pudo guardar (${res.status})`);
  pageData.story = { ...pageData.story, html };
}

const field = (name, label, tag = "input", rows = 2) => `
  <div class="field"><label>${label}
    ${tag === "input" ? `<input type="text" data-key="${name}">` : `<textarea rows="${rows}" data-key="${name}"></textarea>`}
  </label></div>`;

const fillItem = (item, data) => {
  item.querySelectorAll("[data-key]").forEach((el) => { el.value = data[el.dataset.key] || ""; });
  return item;
};
const readItems = (listId) => Array.from(q(listId).children).map((item) =>
  Object.fromEntries(Array.from(item.querySelectorAll("[data-key]")).map((el) => [el.dataset.key, el.value.trim()])));

/* ── Portada ─────────────────────────────────────────────────────────────── */

export function createHomeEditor({ apiFetch, setImgPicker, pages }) {
  const { ICONS, iconSvg, read } = window.HomePage;
  const DEVICE_WIDTH = { desktop: 1280, mobile: 402 };
  const CARD_TARGET = {
    "home-card-hero": ".home-hero",
    "home-card-intro": ".home-intro",
    "home-card-purpose": ".home-purpose",
    "home-card-benefits": ".home-benefits",
    "home-card-cta": ".ak-cta",
  };
  let pageData = null;
  // En pantallas chicas la vista de computadora no se lee
  let device = window.innerWidth < 900 ? "mobile" : "desktop";
  let bound = false;

  const inputs = () => document.querySelectorAll("#home-section [data-home]");

  // Los textos por defecto son los que trae el propio HTML del sitio
  async function loadDefaults() {
    const parse = async (path) => {
      const res = await fetch(SITE_ROOT + path, { cache: "no-cache" });
      if (!res.ok) throw new Error(`No se pudo leer ${path}`);
      return new DOMParser().parseFromString(await res.text(), "text/html");
    };
    const [home, footer] = await Promise.all([parse("index.html"), parse("partials/footer.html")]);
    const cta = footer.querySelector(".ak-cta");
    const [gold, outline] = cta.querySelectorAll("a");
    return {
      ...read(home),
      cta: {
        title: cta.querySelector("h2").textContent.trim(),
        text: cta.querySelector("p").textContent.trim(),
        btn1_label: gold.textContent.trim(),
        btn1_href: gold.getAttribute("href"),
        btn2_label: outline.textContent.trim(),
        btn2_href: outline.getAttribute("href"),
      },
    };
  }

  const bulletItem = (text = "") => fillItem(repItem(
    '<input type="text" data-key="text" aria-label="Punto destacado">', "rep-item--line"), { text });

  function benefitItem(data = { icon: "estrella" }) {
    const icons = Object.entries(ICONS).map(([key, [label]]) =>
      `<button type="button" data-icon="${key}" title="${label}" aria-label="Ícono: ${label}">${iconSvg(key)}</button>`).join("");
    const item = repItem(`
      <div class="icon-choice" role="group" aria-label="Ícono">${icons}</div>
      <input type="hidden" data-key="icon">
      ${field("title", "Título")}
      ${field("text", "Texto", "textarea", 3)}`);
    fillItem(item, data);
    markIcon(item);
    return item;
  }

  function markIcon(item) {
    const current = item.querySelector('[data-key="icon"]').value;
    item.querySelectorAll("[data-icon]").forEach((btn) => btn.setAttribute("aria-pressed", String(btn.dataset.icon === current)));
  }

  function syncLink(wrap) {
    const select = wrap.querySelector("[data-link-page]");
    const url = wrap.querySelector("[data-link-url]");
    const known = pages.some((page) => page.value === url.value);
    select.value = known ? url.value : "__custom__";
    url.hidden = known;
  }

  function fill(content) {
    inputs().forEach((el) => {
      const [group, key] = el.dataset.home.split(".");
      const value = content[group]?.[key] || "";
      if (el.closest(".image-picker-field")) setImgPicker(el.id, value);
      else el.value = value;
    });
    document.querySelectorAll("#home-section [data-link-field]").forEach(syncLink);
    q("home-bullets").replaceChildren(...(content.intro.bullets || []).map(bulletItem));
    q("home-benefits-list").replaceChildren(...(content.benefits.items || []).map(benefitItem));
  }

  function collect() {
    const content = {};
    inputs().forEach((el) => {
      const [group, key] = el.dataset.home.split(".");
      content[group] = content[group] || {};
      content[group][key] = el.value.trim();
    });
    content.intro.bullets = readItems("home-bullets").map((item) => item.text).filter(Boolean);
    content.benefits.items = readItems("home-benefits-list").filter((item) => item.title || item.text);
    return content;
  }

  /* Vista previa: la portada real dentro de un iframe, pintada con el borrador */
  const frameWindow = () => q("home-preview").contentWindow;

  function paint() {
    const win = frameWindow();
    if (pageData && win?.HomePage && win.document.querySelector(".home-hero")) win.HomePage.render(collect());
  }

  function fitPreview() {
    const box = q("home-preview-box");
    const frame = q("home-preview");
    if (!box.clientWidth) return;
    document.querySelectorAll("[data-preview]").forEach((btn) => btn.setAttribute("aria-pressed", String(btn.dataset.preview === device)));
    const width = DEVICE_WIDTH[device];
    const scale = Math.min(1, box.clientWidth / width);
    frame.style.width = `${width}px`;
    frame.style.height = `${box.clientHeight / scale}px`;
    frame.style.transform = `scale(${scale})`;
    frame.style.left = `${(box.clientWidth - width * scale) / 2}px`;
  }

  function scrollPreview(cardId) {
    const win = frameWindow();
    const target = win?.document.querySelector(CARD_TARGET[cardId]);
    if (target) win.scrollTo({ top: target.getBoundingClientRect().top + win.scrollY - 80, behavior: "smooth" });
  }

  function bind() {
    if (bound) return;
    bound = true;
    const section = q("home-section");
    const options = pages.map((page) => new Option(page.label, page.value));
    section.querySelectorAll("[data-link-page]").forEach((select) => {
      select.append(...options.map((option) => option.cloneNode(true)), new Option("Otra dirección…", "__custom__"));
      select.addEventListener("change", () => {
        const url = select.closest("[data-link-field]").querySelector("[data-link-url]");
        const custom = select.value === "__custom__";
        url.hidden = !custom;
        url.value = custom ? "" : select.value;
        if (custom) url.focus();
        paint();
      });
    });
    section.addEventListener("input", paint);
    section.addEventListener("focusin", (ev) => {
      const card = ev.target.closest(".card[id]");
      if (card) scrollPreview(card.id);
    });
    section.addEventListener("click", (ev) => {
      const icon = ev.target.closest("[data-icon]");
      if (icon) {
        const item = icon.closest("[data-rep-item]");
        const input = item.querySelector('[data-key="icon"]');
        input.value = icon.dataset.icon;
        markIcon(item);
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
      const deviceBtn = ev.target.closest("[data-preview]");
      if (deviceBtn) {
        device = deviceBtn.dataset.preview;
        section.querySelectorAll("[data-preview]").forEach((btn) => btn.setAttribute("aria-pressed", String(btn === deviceBtn)));
        fitPreview();
      }
    });
    const add = (listId, item) => {
      q(listId).append(item);
      item.querySelector('input[type="text"]').focus();
      item.dispatchEvent(new Event("input", { bubbles: true }));
    };
    q("home-bullet-add").addEventListener("click", () => add("home-bullets", bulletItem()));
    q("home-benefit-add").addEventListener("click", () => add("home-benefits-list", benefitItem()));

    new ResizeObserver(fitPreview).observe(q("home-preview-box"));
    const frame = q("home-preview");
    frame.addEventListener("load", async () => {
      const win = frame.contentWindow;
      win.document.addEventListener("click", (ev) => {
        if (ev.target.closest("a")) ev.preventDefault();
      }, true);
      win.addEventListener("footer:loaded", paint);
      await win.pageContentReady;
      paint();
    });
    frame.src = `${SITE_ROOT}index.html`;
  }

  return {
    async load() {
      const [page, defaults] = await Promise.all([fetchPage(apiFetch, "home"), loadDefaults()]);
      const saved = parseJson(page.story?.html);
      bind();
      fill({ ...defaults, ...saved });
      pageData = page;
      fitPreview();
      paint();
    },
    save: () => savePageJson(apiFetch, "home", pageData, collect()),
  };
}

/* ── Página de cursos ────────────────────────────────────────────────────── */

export function createCatalogEditor({ apiFetch }) {
  let pageData = null;
  let bound = false;

  const statItem = (data = {}) => fillItem(repItem(
    `<div class="form-grid form-grid--stat">${field("num", "Cifra")}${field("label", "Qué cuenta")}</div>`), data);
  const testimonialItem = (data = {}) => fillItem(repItem(`
    ${field("text", "Testimonio", "textarea", 3)}
    <div class="form-grid">${field("author", "Nombre")}${field("role", "Cargo o empresa")}</div>`), data);

  async function loadDefaults() {
    const res = await fetch(`${SITE_ROOT}academia.html`, { cache: "no-cache" });
    const doc = new DOMParser().parseFromString(await res.text(), "text/html");
    return {
      title: doc.querySelector(".catalog-hero h1")?.textContent.trim() || "",
      text: doc.querySelector(".catalog-hero p")?.textContent.trim() || "",
    };
  }

  function bind() {
    if (bound) return;
    bound = true;
    const add = (listId, item) => {
      q(listId).append(item);
      item.querySelector("[data-key]").focus();
      item.dispatchEvent(new Event("input", { bubbles: true }));
    };
    q("ac-stat-add").addEventListener("click", () => add("ac-stats-rows", statItem()));
    q("ac-testimonial-add").addEventListener("click", () => add("ac-testimonials-rows", testimonialItem()));
  }

  return {
    async load() {
      const [page, defaults] = await Promise.all([fetchPage(apiFetch, "academia"), loadDefaults()]);
      const saved = parseJson(page.story?.html);
      const catalog = { ...defaults, ...saved.catalog };
      bind();
      q("cat-title").value = catalog.title;
      q("cat-text").value = catalog.text;
      q("ac-stats-rows").replaceChildren(...(saved.stats || []).map(statItem));
      q("ac-testimonials-rows").replaceChildren(...(saved.testimonials || []).map(testimonialItem));
      pageData = page;
    },
    save: () => savePageJson(apiFetch, "academia", pageData, {
      ...parseJson(pageData.story?.html),
      catalog: { title: q("cat-title").value.trim(), text: q("cat-text").value.trim() },
      stats: readItems("ac-stats-rows").filter((item) => item.num || item.label),
      testimonials: readItems("ac-testimonials-rows").filter((item) => item.text || item.author),
    }),
  };
}
