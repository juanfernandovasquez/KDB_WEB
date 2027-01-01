import { confirmDialog, initUi, promptDialog, repTools, toast } from "./ui.js?v=20261231";
import { createStudentsSection } from "./alumnos.js?v=20270104";
import { createProfileSection } from "./perfil.js?v=20270101";
import { createBillingSections } from "./cobranza.js?v=20270104";
import { createExpensesSection } from "./gastos.js?v=20270103";
import { createBanksSection } from "./bancos.js?v=20270102";
import { createAccountingSection } from "./contabilidad.js?v=20270103";
import { createHealthSection } from "./salud.js?v=20270102";
import { createSearch } from "./buscador.js?v=20270102";
import { createTodoSection } from "./inicio.js?v=20270102";
import { createCatalogEditor, createHomeEditor } from "./page-editors.js?v=20261231";

(() => {

  const API_BASE = window.API_BASE || "";
  let adminToken = "";
  const getAuthToken = () => adminToken || "";
  const setAuthToken = (token) => {
    adminToken = token || "";
    // Expose token to katweb-admin.js (same origin, no security issue)
    window.__katwebAdminToken__ = adminToken;
    document.dispatchEvent(new CustomEvent("katweb:token-ready", { detail: adminToken }));
  };
  const apiFetch = async (path, options = {}) => {
    const token = getAuthToken();
    const headers = new Headers(options.headers || {});
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const res = await window.fetch(`${API_BASE}${path}`, { ...options, headers });
    // La sesión dura 8 horas: al vencer se pide ingresar otra vez sin perder lo escrito
    if (res.status === 401 && !path.startsWith("/auth/")) {
      setText("admin-login-status", "Tu sesión venció. Ingresa otra vez para continuar.");
      showAuthOverlay(true);
      bindAuthHandlers();
    }
    return res;
  };

  window.addEventListener("error", (ev) => {
    console.error("Global error:", ev.message, ev.error);
  });

  const q = (id) => document.getElementById(id);

  const getVal = (id) => (q(id)?.value || "").trim();
  const setVal = (id, val) => {
    const el = q(id);
    if (el) el.value = val || "";
  };
  const setText = (id, val) => {
    const el = q(id);
    if (el) el.textContent = val || "";
  };

  const showAuthOverlay = (show) => {
    const overlay = q("admin-auth");
    if (!overlay) return;
    overlay.classList.toggle("show", !!show);
    overlay.setAttribute("aria-hidden", show ? "false" : "true");
  };

  const setCurrentAdminLabel = (label) => {
    const el = q("admin-user-label");
    if (el) el.textContent = label || "";
  };

  const safe = (str) => {
    const s = str == null ? "" : String(str);
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  };
  const slugify = (value) => {
    return (value || "")
      .toString()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "");
  };
  const removeImageNode = (img, editor) => {
    if (!img) return;
    const wrap = img.closest(".img-resizable");
    const target = wrap || img;
    const hostEditor = editor || target.closest(".editor-surface");
    const sel = document.getSelection();
    if (hostEditor && sel) {
      try {
        hostEditor.focus();
        const range = document.createRange();
        range.selectNode(target);
        sel.removeAllRanges();
        sel.addRange(range);
        const ok = document.execCommand("delete", false, null);
        if (ok) {
          selectedImage = null;
          return;
        }
      } catch (err) {
        console.warn("removeImageNode fallback", err);
      }
    }
    target.remove();
    selectedImage = null;
  };
  const linkEnsurers = {};
  const PUBLICATION_TEXT_COLORS = {
    "#0b3b91": "text-color-brand-blue",
    "#b07d2f": "text-color-brand-gold",
    "#233656": "text-color-deep-blue",
    "#4b5563": "text-color-gray",
    "#111111": "text-color-black",
  };
  const PUBLICATION_HIGHLIGHTS = {
    "#fff4bf": "highlight-soft-yellow",
    "#dbeafe": "highlight-soft-blue",
    "#dcfce7": "highlight-soft-green",
    "#fee2e2": "highlight-soft-red",
    "#f3e8ff": "highlight-soft-lilac",
  };
  let publicationEditor = null;
  let publicationEditorReady = null;
  let publicationEditorSelection = null;
  let mediaTargetTiptap = null;
  let imagePickerEl = null;
  let selectedImage = null;
  let mediaTargetEditor = null;
  let mediaTargetInput = null;
  let mediaCache = [];
  let mediaFolders = [];
  let currentMediaPrefix = "";
  let mediaViewMode = "grid";
  let mediaNavHistory = [];
  let mediaNavFuture = [];
  let selectedMediaItem = null;
  let movePickerKey = null;
  const resolveCssColor = (value) => {
    if (!value) return "";
    const probe = document.createElement("span");
    probe.style.color = value;
    document.body.appendChild(probe);
    const resolved = window.getComputedStyle(probe).color;
    probe.remove();
    return resolved || value;
  };
  const buildResolvedColorMap = (source) => {
    const map = {};
    Object.entries(source).forEach(([hex, cls]) => {
      map[resolveCssColor(hex)] = { hex, cls };
      map[hex.toLowerCase()] = { hex, cls };
    });
    return map;
  };
  const PUBLICATION_TEXT_COLOR_LOOKUP = () => buildResolvedColorMap(PUBLICATION_TEXT_COLORS);
  const PUBLICATION_HIGHLIGHT_LOOKUP = () => buildResolvedColorMap(PUBLICATION_HIGHLIGHTS);
  const isHttpUrl = (value) => {
    const clean = (value || "").trim().toLowerCase();
    return clean.startsWith("http://") || clean.startsWith("https://");
  };

  // Renders an image picker field (no URL text visible, only preview + buttons)
  const imgPickerField = (fieldName, value) => {
    const url = (value || "").trim();
    const hasImg = !!url;
    return `
      <div class="image-picker-field">
        <input type="hidden" data-field="${fieldName}" value="${safe(url)}">
        <div class="img-picker-preview">
          <img class="img-picker-thumb" src="${safe(url)}" alt="Vista previa" style="display:${hasImg ? "block" : "none"}">
          <span class="img-picker-empty" style="display:${hasImg ? "none" : ""}">Sin imagen</span>
        </div>
        <div class="img-picker-actions">
          <button type="button" class="secondary small-btn media-picker-btn">Elegir imagen</button>
          <button type="button" class="ghost small-btn img-picker-clear" style="display:${hasImg ? "" : "none"}">Quitar</button>
        </div>
      </div>
    `;
  };

  // Sets an image picker field value and updates the preview
  const setImgPicker = (id, url) => {
    const input = q(id);
    if (!input) return;
    const cleanUrl = (url || "").trim();
    input.value = cleanUrl;
    const field = input.closest(".image-picker-field");
    if (!field) return;
    const thumb = field.querySelector(".img-picker-thumb");
    const empty = field.querySelector(".img-picker-empty");
    const clearBtn = field.querySelector(".img-picker-clear");
    const hasImg = !!cleanUrl;
    // Las imágenes propias del sitio se guardan como "./assets/..." y el panel vive en /admin/
    if (thumb) { thumb.src = cleanUrl.replace(/^\.\//, "../"); thumb.style.display = hasImg ? "block" : "none"; }
    if (empty) empty.style.display = hasImg ? "none" : "";
    if (clearBtn) clearBtn.style.display = hasImg ? "" : "none";
  };
  const insertImageIntoEditor = (editor, url) => {
    const cleanUrl = (url || "").trim();
    if (!cleanUrl) return;
    if (!isHttpUrl(cleanUrl)) {
      toast("La dirección de la imagen debe empezar con http:// o https://", "error");
      return;
    }
    editor.focus();
    const sel = window.getSelection();
    const anchorInEditor = sel && sel.rangeCount > 0 && editor.contains(sel.anchorNode);
    if (!anchorInEditor) {
      const range = document.createRange();
      range.selectNodeContents(editor);
      range.collapse(false);
      sel.removeAllRanges();
      sel.addRange(range);
    }
    document.execCommand("insertImage", false, cleanUrl);
    editor.querySelectorAll("img").forEach((img) => {
      img.onload = () => {
        img.style.height = "auto";
        img.style.maxWidth = "100%";
      };
      const wrap = makeResizable(img);
      img.classList.add("img-align-center");
      img.style.maxWidth = "100%";
      img.style.height = "auto";
      if (wrap) wrap.style.maxWidth = "100%";
    });
    const lastImg = editor.querySelector("img:last-of-type");
    if (lastImg) selectImage(lastImg, editor);
    editor.focus();
  };
  const applyMediaSelection = (url) => {
    const cleanUrl = (url || "").trim();
    if (!cleanUrl) return;
    if (mediaTargetInput) {
      if (!isHttpUrl(cleanUrl)) {
        toast("La dirección de la imagen debe empezar con http:// o https://", "error");
        return;
      }
      mediaTargetInput.value = cleanUrl;
      mediaTargetInput.dispatchEvent(new Event("input", { bubbles: true }));
      // Update image-picker-field preview if this input lives inside one
      const pickerField = mediaTargetInput.closest(".image-picker-field");
      if (pickerField) {
        const thumb = pickerField.querySelector(".img-picker-thumb");
        const empty = pickerField.querySelector(".img-picker-empty");
        const clearBtn = pickerField.querySelector(".img-picker-clear");
        if (thumb) { thumb.src = cleanUrl; thumb.style.display = "block"; }
        if (empty) empty.style.display = "none";
        if (clearBtn) clearBtn.style.display = "";
      }
      return;
    }
    if (mediaTargetTiptap) {
      mediaTargetTiptap.chain().focus().setImage({ src: cleanUrl, alt: "" }).run();
      return;
    }
    if (mediaTargetEditor) {
      insertImageIntoEditor(mediaTargetEditor, cleanUrl);
    }
  };
  const setMediaStatus = (msg) => {
    const el = q("media-status");
    if (el) el.textContent = msg || "";
  };
  const formatFileSize = (bytes) => {
    if (!bytes) return "";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };
  const formatFileDate = (iso) => {
    if (!iso) return "";
    try { return new Date(iso).toLocaleDateString("es-PE", { day: "2-digit", month: "short", year: "numeric" }); } catch { return ""; }
  };
  const getFileName = (key) => {
    if (currentMediaPrefix && key.startsWith(currentMediaPrefix)) return key.slice(currentMediaPrefix.length);
    return key.split("/").pop() || key;
  };
  const renderMediaBreadcrumb = () => {
    const bc = q("media-breadcrumb");
    if (!bc) return;
    const parts = currentMediaPrefix ? currentMediaPrefix.replace(/\/$/, "").split("/").filter(Boolean) : [];
    const segs = [{ label: "Raíz", prefix: "" }, ...parts.map((p, i) => ({ label: p, prefix: parts.slice(0, i + 1).join("/") + "/" }))];
    bc.innerHTML = segs.map((s, i) => {
      const isLast = i === segs.length - 1;
      const sep = i > 0 ? `<span class="bc-sep">›</span>` : "";
      return `${sep}<button type="button" class="bc-seg${isLast ? " active" : ""}" data-prefix="${safe(s.prefix)}">${safe(s.label)}</button>`;
    }).join("");
  };
  const updateExplorerNavBtns = () => {
    const b = q("media-back"); const f = q("media-forward");
    if (b) b.disabled = !mediaNavHistory.length;
    if (f) f.disabled = !mediaNavFuture.length;
  };
  const setSelectedMediaItem = (item) => {
    selectedMediaItem = item;
    const panel = q("media-preview");
    document.querySelectorAll(".expl-file, .expl-file-row").forEach(el => el.classList.toggle("expl-selected", item ? el.dataset.key === item.key : false));
    if (!item || !panel) { panel?.classList.add("hidden"); return; }
    panel.classList.remove("hidden");
    const img = q("preview-img"); const nm = q("preview-name"); const mt = q("preview-meta");
    if (img) img.src = item.url;
    if (nm) nm.textContent = getFileName(item.key);
    if (mt) mt.textContent = [item.size ? formatFileSize(item.size) : null, item.last_modified ? formatFileDate(item.last_modified) : null].filter(Boolean).join("  ·  ");
  };
  const FOLDER_SVG = `<svg viewBox="0 0 56 44" fill="none" xmlns="http://www.w3.org/2000/svg" style="width:52px;height:40px;display:block">
    <rect x="0" y="10" width="56" height="34" rx="4" fill="#e8a000"/>
    <path d="M0 18 L56 18 L56 44 C56 46.2 54.2 44 52 44 L4 44 C1.8 44 0 46.2 0 44 Z" fill="#ffc107"/>
    <path d="M0 10 C0 7.8 1.8 6 4 6 L19 6 L23 10 Z" fill="#ffa000"/>
  </svg>`;
  const renderMediaBrowser = () => {
    const container = q("media-files");
    if (!container) return;
    renderMediaBreadcrumb();
    updateExplorerNavBtns();
    const term = (q("media-search")?.value || "").toLowerCase().trim();
    const files = mediaCache.filter(item => !term || (item.key || "").toLowerCase().includes(term));
    const folders = term ? [] : (Array.isArray(mediaFolders) ? mediaFolders : []);
    if (mediaViewMode === "grid") {
      container.className = "explorer-files grid";
      if (!files.length && !folders.length) {
        container.innerHTML = `<div class="expl-empty"><span style="font-size:2.5rem">📂</span><span>Carpeta vacía</span></div>`;
        return;
      }
      const folderHtml = folders.map(pref => {
        const label = pref.startsWith(currentMediaPrefix) ? pref.slice(currentMediaPrefix.length).replace(/\/$/, "") : pref.replace(/\/$/, "");
        if (!label) return "";
        return `<div class="expl-folder" data-prefix="${safe(pref)}" title="${safe(label)}">${FOLDER_SVG}<span class="expl-folder-name">${safe(label)}</span></div>`;
      }).join("");
      const fileHtml = files.map(item => {
        const name = getFileName(item.key);
        const sel = selectedMediaItem?.key === item.key ? " expl-selected" : "";
        return `<div class="expl-file${sel}" data-key="${safe(item.key)}" data-url="${safe(item.url)}" title="${safe(name)}">
          <div class="expl-thumb-wrap"><img class="expl-file-thumb" src="${safe(item.url)}" alt="${safe(name)}" loading="lazy" width="120" height="120"></div>
          <span class="expl-file-name">${safe(name)}</span>
          <div class="expl-file-actions">
            <button type="button" class="media-icon-btn" data-action="move" title="Mover">⇥</button>
            <button type="button" class="media-icon-btn" data-action="rename" title="Renombrar">✎</button>
            <button type="button" class="media-icon-btn danger" data-action="delete" title="Eliminar">✕</button>
          </div>
        </div>`;
      }).join("");
      container.innerHTML = folderHtml + fileHtml;
    } else {
      container.className = "explorer-files list";
      if (!files.length && !folders.length) {
        container.innerHTML = `<div class="expl-empty"><span style="font-size:2.5rem">📂</span><span>Carpeta vacía</span></div>`;
        return;
      }
      const folderRows = folders.map(pref => {
        const label = pref.startsWith(currentMediaPrefix) ? pref.slice(currentMediaPrefix.length).replace(/\/$/, "") : pref.replace(/\/$/, "");
        if (!label) return "";
        return `<tr class="expl-folder-row" data-prefix="${safe(pref)}"><td><span style="font-size:1.1rem">📁</span></td><td class="list-name">${safe(label)}</td><td class="list-size">Carpeta</td><td class="list-date">—</td><td></td></tr>`;
      }).join("");
      const fileRows = files.map(item => {
        const name = getFileName(item.key);
        const sel = selectedMediaItem?.key === item.key ? " expl-selected" : "";
        return `<tr class="expl-file-row${sel}" data-key="${safe(item.key)}" data-url="${safe(item.url)}">
          <td><img class="list-thumb" src="${safe(item.url)}" alt="${safe(name)}" loading="lazy" width="38" height="28"></td>
          <td class="list-name">${safe(name)}</td>
          <td class="list-size">${safe(formatFileSize(item.size))}</td>
          <td class="list-date">${safe(formatFileDate(item.last_modified))}</td>
          <td class="list-actions">
            <button type="button" class="media-icon-btn" data-action="move" data-key="${safe(item.key)}" title="Mover">⇥</button>
            <button type="button" class="media-icon-btn" data-action="rename" data-key="${safe(item.key)}" title="Renombrar">✎</button>
            <button type="button" class="media-icon-btn danger" data-action="delete" data-key="${safe(item.key)}" title="Eliminar">✕</button>
          </td>
        </tr>`;
      }).join("");
      container.innerHTML = `<table class="expl-list-table"><thead><tr><th style="width:46px"></th><th>Nombre</th><th style="width:90px">Tamaño</th><th style="width:120px">Fecha</th><th style="width:100px"></th></tr></thead><tbody>${folderRows}${fileRows}</tbody></table>`;
    }
  };
  const closeMovePopover = () => {
    document.getElementById("media-move-popover")?.remove();
    movePickerKey = null;
  };
  const showMovePopover = (key, anchorEl) => {
    closeMovePopover();
    movePickerKey = key;
    const folders = Array.isArray(mediaFolders) ? mediaFolders : [];
    const items = [];
    const parentPrefix = (() => {
      const clean = currentMediaPrefix.replace(/\/$/, "");
      if (!clean) return null;
      const idx = clean.lastIndexOf("/");
      return idx < 0 ? "" : clean.slice(0, idx + 1);
    })();
    // Parent folder option
    if (parentPrefix !== null) {
      const parentName = parentPrefix ? parentPrefix.replace(/\/$/, "").split("/").pop() : "Raíz";
      items.push({ label: `📁 ↑ ${parentName}`, prefix: parentPrefix });
    }
    // Root option only if parent isn't already root
    if (parentPrefix !== null && parentPrefix !== "") {
      items.push({ label: "📁 Raíz", prefix: "" });
    }
    // Subfolders at current level
    folders.forEach(pref => {
      const label = pref.startsWith(currentMediaPrefix) ? pref.slice(currentMediaPrefix.length).replace(/\/$/, "") : pref.replace(/\/$/, "");
      if (label) items.push({ label: `📁 ${label}`, prefix: pref });
    });
    if (!items.length) { setMediaStatus("No hay otras carpetas disponibles"); return; }
    const popover = document.createElement("div");
    popover.id = "media-move-popover";
    popover.className = "move-popover";
    popover.innerHTML = `<div class="move-popover-title">Mover a:</div>` +
      items.map(it => `<button class="move-folder-btn" data-target="${safe(it.prefix)}">${safe(it.label)}</button>`).join("");
    const rect = anchorEl.getBoundingClientRect();
    popover.style.position = "fixed";
    popover.style.zIndex = "9999";
    popover.style.top = (rect.bottom + 4) + "px";
    popover.style.right = Math.max(4, window.innerWidth - rect.right) + "px";
    popover.addEventListener("click", async (ev) => {
      const btn = ev.target.closest(".move-folder-btn");
      if (!btn || !movePickerKey) return;
      ev.stopPropagation();
      const targetPrefix = btn.dataset.target;
      const key = movePickerKey;
      closeMovePopover();
      setMediaStatus("Moviendo imagen...");
      try {
        const res = await apiFetch("/api/media/move", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ key, target_prefix: targetPrefix })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) { setMediaStatus(data.error || "No se pudo mover la imagen"); return; }
        setMediaStatus("Imagen movida");
        mediaCache = mediaCache.filter(i => i.key !== key);
        if (selectedMediaItem?.key === key) setSelectedMediaItem(null);
        renderMediaBrowser();
      } catch { setMediaStatus("No se pudo mover la imagen"); }
    });
    document.body.appendChild(popover);
    setTimeout(() => document.addEventListener("click", closeMovePopover, { once: true }), 0);
  };
  const navigateToPrefix = async (prefix, pushHistory = true) => {
    if (pushHistory) { mediaNavHistory.push(currentMediaPrefix); mediaNavFuture = []; }
    currentMediaPrefix = normalizePrefix(prefix);
    setSelectedMediaItem(null);
    await loadMediaLibrary();
  };
  const loadMediaLibrary = async () => {
    setMediaStatus("Cargando...");
    const container = q("media-files");
    if (container) container.innerHTML = `<div class="expl-empty"><span style="font-size:1.5rem">⏳</span><span>Cargando...</span></div>`;
    try {
      const params = new URLSearchParams();
      if (currentMediaPrefix) params.set("prefix", currentMediaPrefix);
      params.set("delimiter", "1");
      const url = params.toString() ? `/api/media?${params.toString()}` : "/api/media";
      const res = await apiFetch(url);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setMediaStatus(data.error || "No se pudo cargar el repositorio");
        mediaCache = []; mediaFolders = [];
        renderMediaBrowser();
        return;
      }
      mediaCache = Array.isArray(data.items) ? data.items : [];
      mediaFolders = Array.isArray(data.folders) ? data.folders : [];
      if (typeof data.prefix === "string") currentMediaPrefix = normalizePrefix(data.prefix);
      const delBtn = q("media-delete-folder");
      if (delBtn) delBtn.disabled = !currentMediaPrefix;
      const count = mediaCache.length + mediaFolders.length;
      setMediaStatus(count ? `${mediaCache.length} imagen${mediaCache.length !== 1 ? "es" : ""}, ${mediaFolders.length} carpeta${mediaFolders.length !== 1 ? "s" : ""}` : "Carpeta vacía");
      renderMediaBrowser();
    } catch (err) {
      console.error("Error loading media", err);
      setMediaStatus("Error al cargar el repositorio");
    }
  };
  const openMediaModal = async () => {
    const modal = q("media-modal");
    if (!modal) return;
    modal.classList.remove("hidden");
    modal.setAttribute("aria-hidden", "false");
    const prefixInput = q("media-prefix");
    if (prefixInput) prefixInput.value = currentMediaPrefix;
    await loadMediaLibrary();
    q("media-search")?.focus();
  };
  const openMediaModalForEditor = async (editor) => {
    mediaTargetTiptap = null;
    mediaTargetEditor = editor || null;
    mediaTargetInput = null;
    await openMediaModal();
  };
  const openMediaModalForInput = async (input) => {
    mediaTargetTiptap = null;
    mediaTargetInput = input || null;
    mediaTargetEditor = null;
    await openMediaModal();
  };
  const openMediaModalForTiptap = async (editor) => {
    mediaTargetTiptap = editor || null;
    mediaTargetEditor = null;
    mediaTargetInput = null;
    await openMediaModal();
  };
  const closeMediaModal = () => {
    const modal = q("media-modal");
    if (!modal) return;
    modal.classList.add("hidden");
    modal.setAttribute("aria-hidden", "true");
    mediaTargetEditor = null;
    mediaTargetInput = null;
    mediaTargetTiptap = null;
    selectedMediaItem = null;
    q("media-preview")?.classList.add("hidden");
  };
  const normalizePrefix = (value) => {
    let prefix = (value || "").trim().replace(/^\/+/, "");
    if (prefix && !prefix.endsWith("/")) prefix += "/";
    return prefix;
  };
  const getParentPrefix = (value) => {
    const clean = normalizePrefix(value).replace(/\/$/, "");
    if (!clean) return "";
    const idx = clean.lastIndexOf("/");
    if (idx === -1) return "";
    return clean.slice(0, idx + 1);
  };
  const compressImageFile = (file, maxWidth = 1920, quality = 0.82) => {
    if (!file.type.startsWith("image/")) return Promise.resolve(file);
    if (file.type === "image/svg+xml" || file.type === "image/gif") return Promise.resolve(file);
    return new Promise((resolve) => {
      const img = new Image();
      const objectUrl = URL.createObjectURL(file);
      img.onload = () => {
        URL.revokeObjectURL(objectUrl);
        let { width, height } = img;
        if (width <= maxWidth && file.size < 300 * 1024) { resolve(file); return; }
        if (width > maxWidth) { height = Math.round(height * maxWidth / width); width = maxWidth; }
        const canvas = document.createElement("canvas");
        canvas.width = width; canvas.height = height;
        canvas.getContext("2d").drawImage(img, 0, 0, width, height);
        const isPng = file.type === "image/png";
        const outType = isPng ? "image/png" : "image/jpeg";
        canvas.toBlob((blob) => {
          if (!blob || blob.size >= file.size) { resolve(file); return; }
          resolve(new File([blob], file.name, { type: outType, lastModified: file.lastModified }));
        }, outType, isPng ? undefined : quality);
      };
      img.onerror = () => { URL.revokeObjectURL(objectUrl); resolve(file); };
      img.src = objectUrl;
    });
  };
  const uploadMediaFile = async (file) => {
    if (!file) return;
    setMediaStatus("Optimizando imagen...");
    file = await compressImageFile(file);
    setMediaStatus("Subiendo imagen...");
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      if (currentMediaPrefix) form.append("prefix", currentMediaPrefix);
      const res = await apiFetch("/api/media/upload", { method: "POST", body: form });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setMediaStatus(data.error || "Error al subir la imagen");
        return;
      }
      mediaCache.unshift({
        key: data.key || file.name,
        url: data.url,
        size: file.size || 0,
        last_modified: new Date().toISOString(),
      });
      renderMediaBrowser();
      setMediaStatus("Imagen subida");
    } catch (err) {
      console.error("Error uploading media", err);
      setMediaStatus("Error al subir la imagen");
    }
  };
  const makeResizable = (img) => {
    if (!img) return img;
    const existingWrapper = img.closest(".img-resizable");
    if (existingWrapper) return existingWrapper;
    const wrapper = document.createElement("span");
    wrapper.className = "img-resizable";
    wrapper.contentEditable = "false";
    wrapper.draggable = true;
    img.replaceWith(wrapper);
    wrapper.appendChild(img);
    img.draggable = true;
    const del = document.createElement("button");
    del.type = "button";
    del.className = "img-delete";
    del.textContent = "×";
    del.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      removeImageNode(img, wrapper.closest(".editor-surface"));
    });
    wrapper.appendChild(del);
    ["img-wrap-square", "img-wrap-block", "img-align-left", "img-align-center", "img-align-right"].forEach((cls) => {
      if (img.classList.contains(cls)) wrapper.classList.add(cls);
    });
    const syncSizeToImg = () => {
      const rect = wrapper.getBoundingClientRect();
      if (rect.width) {
        const w = `${rect.width}px`;
        wrapper.style.width = w;
        img.style.width = w;
        img.dataset.imgWidth = w;
      }
      if (rect.height && rect.height > 4) {
        const h = `${rect.height}px`;
        wrapper.style.height = h;
        img.style.height = h;
        img.dataset.imgHeight = h;
      } else {
        wrapper.style.height = "auto";
        img.style.height = img.style.height || "auto";
      }
    };
    // restore saved sizes if present (data attrs, inline style, or width/height attrs)
    const savedW = img.dataset.imgWidth || img.style.width || img.getAttribute("width");
    const savedH = img.dataset.imgHeight || img.style.height || img.getAttribute("height");
    if (savedW) {
      wrapper.style.width = savedW;
      img.style.width = savedW;
    }
    if (savedH) {
      wrapper.style.height = savedH;
      img.style.height = savedH;
    }
    // default sizing solo si no hay datos previos
    if (!img.style.width && !savedW) {
      img.style.width = "100%";
      wrapper.style.width = "100%";
    }
    img.style.height = img.style.height || "auto";

    ["mouseup", "mouseleave", "touchend"].forEach((evt) => {
      wrapper.addEventListener(evt, syncSizeToImg);
    });
    // initial sync
    syncSizeToImg();
    return wrapper;
  };

  const ensureResizableImages = (editor) => {
    if (!editor) return;
    editor.querySelectorAll("img").forEach((img) => makeResizable(img));
  };

  let draggingEditorImage = false;

  const enableImageDrag = (editor) => {
    if (!editor) return;
    let dragged = null;
    let dragGhost = null;
    let dragOriginParent = null;
    let dragOriginNext = null;
    const restoreIfOutsideEditor = (node) => {
      if (!node) return false;
      if (editor.contains(node)) return true;
      if (dragOriginParent) dragOriginParent.insertBefore(node, dragOriginNext);
      return false;
    };
    const getBlockContainerAtPoint = (ev) => {
      const el = document.elementFromPoint(ev.clientX, ev.clientY);
      if (!el || !editor.contains(el)) return null;
      return el.closest("div, p, li, blockquote, h1, h2, h3, h4, h5, h6");
    };
    const moveNodeAtPoint = (ev, node) => {
      const range =
        (document.caretRangeFromPoint && document.caretRangeFromPoint(ev.clientX, ev.clientY)) ||
        (() => {
          const pos = document.caretPositionFromPoint?.(ev.clientX, ev.clientY);
          if (pos) {
            const r = document.createRange();
            r.setStart(pos.offsetNode, pos.offset);
            r.collapse(true);
            return r;
          }
          return null;
        })();
      // Avoid inserting into itself or its descendants (causes HierarchyRequestError)
      if (range && node.contains(range.startContainer)) return;
      if (range && range.startContainer === editor) {
        const block = getBlockContainerAtPoint(ev);
        if (block && block !== editor) {
          const blockRange = document.createRange();
          blockRange.selectNodeContents(block);
          blockRange.collapse(false);
          blockRange.insertNode(node);
          return;
        }
      }
      try {
        if (range) {
          editor.focus();
          range.insertNode(node);
          return;
        }
      } catch (err) {
        console.warn("moveNodeAtPoint fallback", err);
      }
      editor.appendChild(node);
    };

    editor.addEventListener("dragstart", (ev) => {
      const wrap = ev.target.closest(".img-resizable");
      if (!wrap) return;
      dragged = wrap;
      dragOriginParent = wrap.parentNode;
      dragOriginNext = wrap.nextSibling;
      draggingEditorImage = true;
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("text/plain", "img-drag");
      // crear un ghost minimal para evitar que se mueva fuera de su contenedor
      if (!dragGhost) {
        dragGhost = document.createElement("div");
        dragGhost.style.width = "1px";
        dragGhost.style.height = "1px";
        dragGhost.style.opacity = "0";
        dragGhost.style.position = "fixed";
        dragGhost.style.top = "0";
        dragGhost.style.left = "0";
        document.body.appendChild(dragGhost);
      }
      ev.dataTransfer.setDragImage(dragGhost, 0, 0);
    });
    editor.addEventListener("dragover", (ev) => {
      if (!dragged) return;
      if (!editor.contains(ev.target)) return;
      ev.preventDefault();
      ev.stopPropagation();
      const wrap = ev.target.closest(".img-resizable");
      if (wrap && wrap !== dragged) wrap.classList.add("drag-over");
    });
    editor.addEventListener("dragleave", (ev) => {
      const wrap = ev.target.closest(".img-resizable");
      if (wrap) wrap.classList.remove("drag-over");
    });
    editor.addEventListener("drop", (ev) => {
      if (!dragged) return;
      if (!editor.contains(ev.target)) {
        if (dragOriginParent) {
          dragOriginParent.insertBefore(dragged, dragOriginNext);
        }
        dragged = null;
        draggingEditorImage = false;
        return;
      }
      ev.preventDefault();
      ev.stopPropagation();
      const wrap = ev.target.closest(".img-resizable");
      if (wrap && wrap !== dragged && wrap.parentNode) {
        wrap.classList.remove("drag-over");
        dragged.parentNode?.removeChild(dragged);
        wrap.parentNode.insertBefore(dragged, wrap);
      } else {
        dragged.parentNode?.removeChild(dragged);
        moveNodeAtPoint(ev, dragged);
      }
      restoreIfOutsideEditor(dragged);
      dragged = null;
      draggingEditorImage = false;
      dragOriginParent = null;
      dragOriginNext = null;
      if (dragGhost) {
        dragGhost.remove();
        dragGhost = null;
      }
    });
    editor.addEventListener("dragend", () => {
      if (dragged) restoreIfOutsideEditor(dragged);
      dragged = null;
      draggingEditorImage = false;
      if (dragGhost) {
        dragGhost.remove();
        dragGhost = null;
      }
      editor.querySelectorAll(".img-resizable.drag-over").forEach((w) => w.classList.remove("drag-over"));
    });
  };

  // Evita que las imagenes del editor se suelten fuera del área de edición
  ["dragover", "drop"].forEach((evtName) => {
    document.addEventListener(evtName, (ev) => {
      if (!draggingEditorImage) return;
      const editorSurface = ev.target?.closest?.(".editor-surface");
      if (!editorSurface) {
        ev.preventDefault();
        ev.stopPropagation();
        return;
      }
      // Dentro del editor permitimos, pero evitamos que se seleccione texto del toolbar
      if (ev.target.closest && ev.target.closest(".editor-toolbar")) {
        ev.preventDefault();
        ev.stopPropagation();
      }
    });
  });

  const selectImage = (img, editor) => {
    selectedImage = img;
    if (!editor) return;
    editor.querySelectorAll("img").forEach((im) => im.classList.remove("img-selected"));
    editor.querySelectorAll(".img-resizable.img-selected").forEach((w) => w.classList.remove("img-selected"));
    if (img) {
      img.classList.add("img-selected");
      img.closest(".img-resizable")?.classList.add("img-selected");
    }
  };

  const getSelectedOrAnchoredImage = (editor) => {
    if (selectedImage && editor.contains(selectedImage)) return selectedImage;
    const sel = document.getSelection();
    const node = sel?.anchorNode ? sel.anchorNode.parentElement : null;
    const wrap = node?.closest?.(".img-resizable");
    if (wrap && editor.contains(wrap)) return wrap.querySelector("img");
    const img = node?.closest?.("img");
    if (img && editor.contains(img)) return img;
    const selected = editor.querySelector("img.img-selected");
    return selected || null;
  };

  const getAlignmentFromBlock = (node) => {
    if (!node) return null;
    const block = node.closest("div, p, li, blockquote, h1, h2, h3, h4, h5, h6");
    if (!block) return null;
    const style = (block.getAttribute("style") || "").toLowerCase();
    if (style.includes("text-align: right")) return "img-align-right";
    if (style.includes("text-align: center")) return "img-align-center";
    if (style.includes("text-align: left")) return "img-align-left";
    return null;
  };

  const withEditorSelection = (editor) => {
    if (!editor) return null;
    editor.focus();
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return null;
    let range = sel.getRangeAt(0);
    if (!editor.contains(range.commonAncestorContainer)) {
      const endRange = document.createRange();
      endRange.selectNodeContents(editor);
      endRange.collapse(false);
      sel.removeAllRanges();
      sel.addRange(endRange);
      range = sel.getRangeAt(0);
    }
    return { sel, range };
  };

  const applyInlineStyle = (editor, styleName, styleValue) => {
    const ctx = withEditorSelection(editor);
    if (!ctx || !styleName || !styleValue) return;
    const { sel } = ctx;
    let { range } = ctx;
    if (range.collapsed) {
      const span = document.createElement("span");
      span.style[styleName] = styleValue;
      span.appendChild(document.createTextNode("\u200B"));
      range.insertNode(span);
      const textNode = span.firstChild;
      const newRange = document.createRange();
      newRange.setStart(textNode, 1);
      newRange.collapse(true);
      sel.removeAllRanges();
      sel.addRange(newRange);
      return;
    }
    const span = document.createElement("span");
    span.style[styleName] = styleValue;
    const contents = range.extractContents();
    span.appendChild(contents);
    range.insertNode(span);
    const newRange = document.createRange();
    newRange.selectNodeContents(span);
    newRange.collapse(false);
    sel.removeAllRanges();
    sel.addRange(newRange);
  };

  const applyFontSize = (editor, sizePx) => {
    const size = Number.parseInt(sizePx, 10);
    if (!editor || !Number.isFinite(size) || size < 8 || size > 96) {
      toast("Usa un tamaño entre 8 y 96.", "error");
      return;
    }
    applyInlineStyle(editor, "fontSize", `${size}px`);
  };

  const applyTextColor = (editor, value) => {
    if (!value) return;
    applyInlineStyle(editor, "color", value);
  };

  const applyTextHighlight = (editor, value) => {
    if (!value) return;
    applyInlineStyle(editor, "backgroundColor", value);
  };

  const insertHtmlAtSelection = (editor, html) => {
    const ctx = withEditorSelection(editor);
    if (!ctx || !html) return;
    const { sel } = ctx;
    let { range } = ctx;
    const temp = document.createElement("div");
    temp.innerHTML = html;
    const frag = document.createDocumentFragment();
    let node;
    let lastNode = null;
    while ((node = temp.firstChild)) {
      lastNode = frag.appendChild(node);
    }
    range.deleteContents();
    range.insertNode(frag);
    if (lastNode) {
      const newRange = document.createRange();
      newRange.setStartAfter(lastNode);
      newRange.collapse(true);
      sel.removeAllRanges();
      sel.addRange(newRange);
    }
    editor.focus();
  };

  const insertTableAtSelection = (editor) => {
    const rows = Number.parseInt(prompt("Número de filas:", "3"), 10);
    const cols = Number.parseInt(prompt("Número de columnas:", "3"), 10);
    if (!Number.isFinite(rows) || !Number.isFinite(cols) || rows < 1 || cols < 1 || rows > 12 || cols > 8) {
      toast("Usa entre 1 y 12 filas, y entre 1 y 8 columnas.", "error");
      return;
    }
    const header = `<tr>${Array.from({ length: cols }, (_, i) => `<th>Columna ${i + 1}</th>`).join("")}</tr>`;
    const body = Array.from({ length: rows - 1 }, () => `<tr>${Array.from({ length: cols }, () => `<td>Dato</td>`).join("")}</tr>`).join("");
    insertHtmlAtSelection(editor, `<table><thead>${header}</thead><tbody>${body}</tbody></table><p><br></p>`);
  };

  const applyTextClass = (editor, className) => {
    if (!editor || !className) return;
    editor.focus();
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return;
    let range = sel.getRangeAt(0);
    if (!editor.contains(range.commonAncestorContainer)) return;
    const startNode = sel.anchorNode || range.startContainer;
    const startEl = startNode?.nodeType === Node.TEXT_NODE ? startNode.parentElement : startNode;
    const block = startEl?.closest?.("p, div, li, blockquote, h1, h2, h3, h4, h5, h6");
    if (block && editor.contains(block)) {
      block.classList.remove("text-title", "text-subtitle");
      block.classList.add(className);
      return;
    }
    if (range.collapsed) {
      const span = document.createElement("span");
      span.className = className;
      span.appendChild(document.createTextNode("\u200B"));
      range.insertNode(span);
      const textNode = span.firstChild;
      const newRange = document.createRange();
      newRange.setStart(textNode, 1);
      newRange.collapse(true);
      sel.removeAllRanges();
      sel.addRange(newRange);
      return;
    }
    const span = document.createElement("span");
    span.className = className;
    const contents = range.extractContents();
    span.appendChild(contents);
    range.insertNode(span);
    const newRange = document.createRange();
    newRange.selectNodeContents(span);
    newRange.collapse(false);
    sel.removeAllRanges();
    sel.addRange(newRange);
  };

  const serializeEditorContent = (editor) => {
    if (!editor) return "";
    const clone = editor.cloneNode(true);
    // unwrap resizable wrappers, transfer styles/classes, remove delete buttons
    clone.querySelectorAll(".img-resizable").forEach((wrap) => {
      const img = wrap.querySelector("img");
      if (!img) {
        wrap.remove();
        return;
      }
      // transfer alignment/wrap classes
      ["img-wrap-square", "img-wrap-block", "img-align-left", "img-align-center", "img-align-right"].forEach((cls) => {
        if (wrap.classList.contains(cls)) img.classList.add(cls);
      });
      // transfer width from wrapper if defined
      const wrapWidth = wrap.style.width || wrap.style.maxWidth;
      if (wrapWidth) {
        img.style.width = wrapWidth;
        img.dataset.imgWidth = wrapWidth;
      }
      if (wrap.style.height) {
        img.style.height = wrap.style.height;
        img.dataset.imgHeight = wrap.style.height;
      }
      img.style.maxWidth = img.style.maxWidth || "100%";
      // clean transient attrs/classes
      img.removeAttribute("draggable");
      img.classList.remove("img-selected");
      const del = wrap.querySelector(".img-delete");
      if (del) del.remove();
      wrap.replaceWith(img);
    });
    // safety: remove any stray delete buttons
    clone.querySelectorAll(".img-delete").forEach((n) => n.remove());
    return clone.innerHTML;
  };
  const requireImage = (editor) => {
    const img = getSelectedOrAnchoredImage(editor);
    if (!img) {
      toast("Primero selecciona una imagen del contenido.", "error");
      return null;
    }
    return img;
  };
  let currentPage = null;
  let currentSection = null;
  const getSectionFromPath = () => {
    const params = new URLSearchParams(window.location.search);
    const fromQuery = params.get("section");
    if (fromQuery && LEGAL_PAGE_SET.has(fromQuery)) {
      currentLegalPage = fromQuery;
      return "legales";
    }
    if (fromQuery === "academia") return "cursos";
    if (fromQuery && SECTIONS[fromQuery]) return fromQuery;
    const hash = (window.location.hash || "").replace(/^#/, "");
    if (hash && LEGAL_PAGE_SET.has(hash)) {
      currentLegalPage = hash;
      return "legales";
    }
    if (hash && SECTIONS[hash]) return hash;
    return "inicio";
  };
  const buildAdminUrl = (section) => {
    const base = window.location.pathname;
    return section === "inicio" ? base : `${base}?section=${encodeURIComponent(section)}`;
  };
  const pushAdminState = (section, replace = false) => {
    const url = buildAdminUrl(section);
    const state = { section };
    if (replace) {
      history.replaceState(state, "", url);
    } else {
      history.pushState(state, "", url);
    }
  };
let subsCache = [];
let subsFiltered = [];
let subsPage = 1;
const subsPageSize = 10;
let contactCache = [];
let contactFiltered = [];
let contactPage = 1;
const contactPageSize = 10;
let pubsCache = [];
let pubsFiltered = [];
let pubsPage = 1;
const pubsPageSize = 10;
let categoriesCache = [];
let currentPubEditing = null;
let publicationsHeroData = null;
let publicationsHeroSlides = [];
let kdbwebEntries = [];
let kdbwebEditingSlug = null;
let kdbwebPageData = null;
  let kdbwebHeroSlides = [];
  let currentLegalPage = "cookies";
const kdbwebCollapsed = new Set();
let pageVisibility = {};
let adminUsers = [];
let currentAdminUserId = null;
  let adminInitialized = false;

  const HERO_PAGES = [
    { value: '', label: 'Sin enlace' },
    { value: 'index.html', label: 'Portada' },
    { value: 'academia.html', label: 'Página de cursos' },
    { value: 'kdbweb.html', label: 'KATWeb' },
    { value: 'contacto.html', label: 'Contacto' },
    { value: 'nosotros.html', label: 'Nosotros' },
    { value: 'servicios.html', label: 'Servicios' },
    { value: 'publicaciones.html', label: 'Publicaciones' },
  ];

  function heroHrefField(fieldName, currentValue) {
    const cv = (currentValue || '').trim();
    const knownPage = HERO_PAGES.find(p => p.value !== '' && p.value === cv);
    const isCustom = cv !== '' && !knownPage;
    const options = HERO_PAGES.map(p =>
      `<option value="${p.value}"${(!isCustom && cv === p.value) ? ' selected' : ''}>${safe(p.label)}</option>`
    ).join('');
    return `
      <select class="hero-href-select" data-href-field="${fieldName}">
        ${options}
        <option value="__custom__"${isCustom ? ' selected' : ''}>Otra dirección…</option>
      </select>
      <input type="text" data-field="${fieldName}" value="${safe(cv)}"
             class="hero-href-custom" style="${isCustom ? '' : 'display:none;'}"
             placeholder="https://...">`;
  }

  const heroCard = (slide = {}) => {
    const val = (field) => safe(slide[field]);
    return `
      <div class="rep-item hero-card" data-rep-item>
        <div class="rep-body">
          <div class="form-grid">
            <div class="field full"><label>Título</label><input type="text" data-field="title" value="${val("title")}"></div>
            <div class="field full"><label>Texto</label><textarea rows="3" data-field="description">${val("description")}</textarea></div>
            <div class="field"><label>Botón principal: texto</label><input type="text" data-field="primary_label" value="${val("primary_label")}"></div>
            <div class="field"><label>Botón principal: lleva a</label>${heroHrefField('primary_href', slide.primary_href)}</div>
            <div class="field"><label>Botón secundario: texto</label><input type="text" data-field="secondary_label" value="${val("secondary_label")}"></div>
            <div class="field"><label>Botón secundario: lleva a</label>${heroHrefField('secondary_href', slide.secondary_href)}</div>
            <div class="field"><label>Imagen</label>${imgPickerField("image_url", slide.image_url)}</div>
          </div>
        </div>
        ${repTools()}
      </div>
    `;
  };

  const richDescription = (kind, uid, fieldName, html) => `
    <div class="rich-editor">
      <div class="editor-toolbar" id="${kind}-description-toolbar-${uid}">
        <button type="button" data-cmd="bold" title="Negrita"><strong>B</strong></button>
        <button type="button" data-cmd="italic" title="Cursiva"><em>I</em></button>
        <button type="button" data-cmd="underline" title="Subrayado"><u>U</u></button>
        <button type="button" data-cmd="insertUnorderedList" title="Lista con viñetas">• Lista</button>
        <button type="button" data-cmd="insertOrderedList" title="Lista numerada">1. Lista</button>
        <button type="button" data-cmd="createLink" title="Insertar enlace">Enlace</button>
        <button type="button" data-cmd="unlink">Quitar enlace</button>
        <button type="button" data-cmd="removeFormat" title="Limpiar formato">Limpiar</button>
      </div>
      <div id="${kind}-description-editor-${uid}" class="editor-surface" contenteditable="true" data-editor-field="${fieldName}">${html || ""}</div>
    </div>`;

  const serviceCard = (svc = {}, idx = 0) => {
    const uid = safe(svc._uid || svc.id || `service-${idx}-${Date.now()}`);
    return `
      <div class="rep-item service-card-admin" data-rep-item data-uid="${uid}">
        <div class="rep-body">
          <div class="form-grid">
            <div class="field full"><label>Título</label><input type="text" data-field="title" value="${safe(svc.title)}"></div>
            <div class="field full"><label>Descripción</label>${richDescription("service", uid, "description", svc.description)}</div>
            <div class="field"><label>Imagen</label>${imgPickerField("image_url", svc.image_url)}</div>
            <div class="field"><label>Ícono</label>${imgPickerField("icon_url", svc.icon_url)}</div>
          </div>
        </div>
        ${repTools()}
      </div>
    `;
  };

  const teamCard = (member = {}, idx = 0) => {
    const uid = safe(member._uid || member.id || `member-${idx}-${Date.now()}`);
    return `
      <div class="rep-item team-card-admin" data-rep-item data-uid="${uid}">
        <div class="rep-body">
          <div class="form-grid">
            <div class="field"><label>Nombre</label><input type="text" data-field="name" value="${safe(member.name)}"></div>
            <div class="field"><label>Cargo</label><input type="text" data-field="role" value="${safe(member.role)}"></div>
            <div class="field"><label>Foto</label>${imgPickerField("image_url", member.image_url)}</div>
            <div class="field"><label>LinkedIn</label><input type="url" data-field="linkedin" value="${safe(member.linkedin)}"></div>
            <div class="field full"><label>Descripción</label>${richDescription("team", uid, "more_url", member.more_url)}</div>
          </div>
        </div>
        ${repTools()}
      </div>
    `;
  };

    function serializeCards(selector) {
      return Array.from(document.querySelectorAll(selector)).map((card) => {
        const inputs = card.querySelectorAll("input, textarea");
        const obj = { _uid: card.dataset.uid };
        inputs.forEach((input) => {
          obj[input.dataset.field] = (input.value || "").trim();
        });
        card.querySelectorAll("[data-editor-field]").forEach((editor) => {
          obj[editor.dataset.editorField] = serializeEditorContent(editor).trim();
        });
        return obj;
      });
    }

  const initTeamDescriptionEditors = (scope = document) => {
    scope.querySelectorAll(".team-card-admin").forEach((card) => {
      const uid = card.dataset.uid;
      if (!uid) return;
      setupRichEditor(`team-description-toolbar-${uid}`, `team-description-editor-${uid}`);
    });
  };

  const initServiceDescriptionEditors = (scope = document) => {
    scope.querySelectorAll(".service-card-admin").forEach((card) => {
      const uid = card.dataset.uid;
      if (!uid) return;
      setupRichEditor(`service-description-toolbar-${uid}`, `service-description-editor-${uid}`);
    });
  };

  function serializeServices() {
    return Array.from(document.querySelectorAll("#services-cards .service-card-admin")).map((card) => {
      const title = (card.querySelector('[data-field="title"]')?.value || "").trim();
      const description = serializeEditorContent(card.querySelector('[data-editor-field="description"]')).trim();
      const image_url = (card.querySelector('[data-field="image_url"]')?.value || "").trim();
      const icon_url = (card.querySelector('[data-field="icon_url"]')?.value || "").trim();
      return { title, description, bullets: [], image_url, icon_url };
    });
  }

  // Lo que el formulario no muestra (logo antiguo, Facebook) se reenvía tal como estaba
  let companyData = {};

  async function loadCompany() {
    const res = await apiFetch("/config/company");
    if (!res.ok) throw new Error("No se pudieron cargar los datos de la empresa");
    companyData = await res.json();
    const url = (value) => (value === "#" ? "" : value);
    setVal("c-name", companyData.name);
    setVal("c-tagline", companyData.tagline);
    setVal("c-phone", companyData.phone);
    setVal("c-email", companyData.email);
    setVal("c-address", companyData.address);
    setVal("c-instagram", url(companyData.instagram));
    setVal("c-tiktok", url(companyData.tiktok));
    setVal("c-linkedin", url(companyData.linkedin));
    setImgPicker("c-favicon-url", companyData.favicon_url);
    setText("c-brochure-display", companyData.brochure_url ? "brochure.pdf" : "Sin archivo");
  }

  async function saveCompany() {
    const socials = { instagram: "Instagram", tiktok: "TikTok", linkedin: "LinkedIn" };
    const payload = {
      ...companyData,
      name: getVal("c-name"),
      tagline: getVal("c-tagline"),
      phone: getVal("c-phone"),
      email: getVal("c-email"),
      address: getVal("c-address"),
      favicon_url: getVal("c-favicon-url"),
    };
    Object.entries(socials).forEach(([key, label]) => {
      payload[key] = getVal(`c-${key}`);
      if (payload[key] && !isHttpUrl(payload[key])) {
        q(`c-${key}`).focus();
        throw new Error(`El enlace de ${label} debe empezar con https://`);
      }
    });
    const res = await apiFetch("/config/company", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error("No se pudieron guardar los datos");
    companyData = payload;
  }

  const PAGE_LABELS = {
    home: "Portada",
    academia: "Página de cursos",
    nosotros: "Nosotros",
    servicios: "Servicios",
    publicaciones: "Publicaciones",
    kdbweb: "KATWeb",
    contacto: "Contacto",
    cookies: "Política de cookies",
    terminos: "Términos y condiciones",
    privacidad: "Política de privacidad",
  };
  const LEGAL_PAGE_KEYS = ["cookies", "terminos", "privacidad"];
  const LEGAL_PAGE_SET = new Set(LEGAL_PAGE_KEYS);

  function renderPageVisibility(pages) {
    q("page-visibility-grid").innerHTML = Object.keys(PAGE_LABELS).filter((key) => key in pages).map((key) => `
      <label class="page-toggle-item pay-toggle">
        <span>${safe(PAGE_LABELS[key] || key)}</span>
        <input type="checkbox" data-page-toggle="${safe(key)}" ${pages[key] !== false ? "checked" : ""}>
        <span class="pay-toggle-track"><span class="pay-toggle-thumb"></span></span>
      </label>`).join("");
  }

  // Marca en el menú las páginas que los visitantes no pueden ver
  function markHiddenPages() {
    const pageOf = { catalogo: "academia" };
    document.querySelectorAll(".sidebar [data-page]").forEach((btn) => {
      const key = pageOf[btn.dataset.page] || btn.dataset.page;
      btn.classList.toggle("is-hidden-page", pageVisibility[key] === false);
    });
    q("page-hidden-notice").classList.toggle("hidden", pageVisibility[currentPage] !== false);
  }

  async function loadPageVisibility() {
    const res = await apiFetch("/config/pages");
    if (!res.ok) throw new Error("No se pudo cargar la visibilidad de las páginas");
    pageVisibility = (await res.json()).pages || {};
    renderPageVisibility(pageVisibility);
    markHiddenPages();
  }

  async function savePageVisibility() {
    const pages = { ...pageVisibility };
    document.querySelectorAll("[data-page-toggle]").forEach((input) => {
      pages[input.dataset.pageToggle] = input.checked;
    });
    const res = await apiFetch("/config/pages", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pages }),
    });
    if (!res.ok) throw new Error("No se pudo guardar la visibilidad");
    pageVisibility = pages;
    markHiddenPages();
  }

  const setEditorHtml = (id, html) => {
    const editor = q(id);
    editor.innerHTML = html || "";
    if (typeof linkEnsurers[id] === "function") linkEnsurers[id](editor);
  };

  const storyHtml = (story) =>
    story.html || (Array.isArray(story.paragraphs) ? story.paragraphs : []).map((p) => `<p>${safe(p)}</p>`).join("");

  const editorParagraphs = (editor) =>
    (editor.textContent || "").split(/\n+/).map((line) => line.trim()).filter(Boolean);

  function readStoryForm() {
    const editor = q("story-content-editor");
    return {
      title: q("story-title-editor").innerHTML,
      html: editor.innerHTML,
      paragraphs: editorParagraphs(editor),
      image_url: getVal("story-image"),
    };
  }

  function setStoryForm(story = {}) {
    setImgPicker("story-image", story.image_url || "");
    q("story-title-editor").innerHTML = story.title || "";
    setEditorHtml("story-content-editor", storyHtml(story));
  }

  function setServicesForm(services = [], meta = {}) {
    setVal("services-title", meta.title || "");
    setVal("services-subtitle", meta.subtitle || "");
    const cont = q("services-cards");
    if (!cont) return;
    cont.innerHTML = "";
    const list = services.length ? services : [{}];
    list.forEach((svc, idx) => {
      cont.insertAdjacentHTML("beforeend", serviceCard(svc, idx));
    });
    initServiceDescriptionEditors(cont);
  }

  let legalPageData = {};

  async function loadLegalPage(pageKey) {
    if (LEGAL_PAGE_SET.has(pageKey)) currentLegalPage = pageKey;
    q("legal-page-select").value = currentLegalPage;
    q("section-view").href = `../${currentLegalPage}.html`;
    const res = await apiFetch("/config/page/" + currentLegalPage);
    if (!res.ok) throw new Error("No se pudo cargar el documento");
    legalPageData = await res.json();
    const story = legalPageData.story || {};
    setVal("legal-title", story.title);
    setEditorHtml("legal-content-editor", storyHtml(story));
    ensureResizableImages(q("legal-content-editor"));
  }

  async function saveLegalPage() {
    const editor = q("legal-content-editor");
    const story = {
      title: getVal("legal-title"),
      html: serializeEditorContent(editor),
      paragraphs: editorParagraphs(editor),
    };
    await postPage(currentLegalPage, { ...legalPageData, story });
  }

  async function postPage(page, payload) {
    const res = await apiFetch("/config/page/" + page, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(`No se pudo guardar (${res.status})`);
  }

  // Nosotros y Servicios comparten el formulario; cada una muestra solo sus tarjetas
  let pageData = {};

  async function loadPage(page) {
    const res = await apiFetch("/config/page/" + page);
    if (!res.ok) throw new Error(`No se pudo cargar la página (${res.status})`);
    pageData = await res.json();
    const isNosotros = page === "nosotros";
    ["story-section", "about-section", "team-wrapper"].forEach((id) => q(id).classList.toggle("hidden", !isNosotros));
    q("services-section").classList.toggle("hidden", isNosotros);

    q("hero-slides").innerHTML = (pageData.hero?.length ? pageData.hero : [{}]).map(heroCard).join("");
    if (isNosotros) {
      setStoryForm(pageData.story || {});
      setEditorHtml("about-content-editor", pageData.about?.content);
      setVal("team-title", pageData.team_meta?.title);
      setVal("team-subtitle", pageData.team_meta?.subtitle);
      const cont = q("team-cards");
      cont.innerHTML = (pageData.team || []).map(teamCard).join("");
      initTeamDescriptionEditors(cont);
    } else {
      setServicesForm(pageData.services || [], pageData.services_meta || {});
    }
    markHiddenPages();
  }

  async function savePage() {
    const payload = { ...pageData, hero: serializeCards("#hero-slides .hero-card") };
    if (currentPage === "nosotros") {
      payload.story = readStoryForm();
      payload.about = { ...pageData.about, content: q("about-content-editor").innerHTML };
      payload.team = serializeCards("#team-cards .team-card-admin");
      payload.team_meta = { title: getVal("team-title"), subtitle: getVal("team-subtitle") };
    } else {
      payload.services = serializeServices();
      payload.services_meta = { title: getVal("services-title"), subtitle: getVal("services-subtitle") };
    }
    await postPage(currentPage, payload);
    pageData = payload;
  }

  async function loadSubscriptions() {
    const status = q("status-subs");
    status.textContent = "Cargando...";
    try {
      const res = await apiFetch("/subscriptions");
      if (!res.ok) {
        status.textContent = "Error al cargar suscriptores";
        return;
      }
      subsCache = (await res.json()) || [];
      subsPage = 1;
      applySubsFilters(true);
      status.textContent = subsCache.length ? `${subsCache.length} suscriptores` : "Sin suscriptores";
    } catch (err) {
      console.error("Error cargando suscriptores", err);
      status.textContent = "Error al cargar suscriptores";
    }
  }

  // --- Publicaciones ---
  function parseDate(val) {
    if (!val) return null;
    try {
      // force UTC midnight to avoid TZ shifts
      const d = new Date(`${val}T00:00:00Z`);
      return isNaN(d.getTime()) ? null : d;
    } catch {
      return null;
    }
  }

  function renderPublicationsTable() {
    const tbody = q("pub-table-body");
    if (!tbody) return;
    tbody.innerHTML = "";
    const totalPages = Math.max(1, Math.ceil(pubsFiltered.length / pubsPageSize));
    pubsPage = Math.min(totalPages, Math.max(1, pubsPage));
    const start = (pubsPage - 1) * pubsPageSize;
    const slice = pubsFiltered.slice(start, start + pubsPageSize);
    slice.forEach((p) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${safe(p.title)}</td>
        <td>${safe(p.category || "")}</td>
        <td class="nowrap">${safe(p.published_at || "")}</td>
        <td>${p.active ? '<span class="badge-active">Activa</span>' : '<span class="badge-inactive">Inactiva</span>'}</td>
        <td>
          <button type="button" class="secondary small-btn" data-action="pub-edit" data-id="${p.id}">Editar</button>
          <button type="button" class="danger small-btn" data-action="pub-delete" data-id="${p.id}">Eliminar</button>
        </td>
      `;
      tbody.appendChild(tr);
    });
    const status = q("status-publications");
    if (status) status.textContent = pubsFiltered.length ? `${pubsFiltered.length} publicaciones` : "Sin publicaciones";
    const pageInfo = q("pub-page-info");
    if (pageInfo) pageInfo.textContent = pubsFiltered.length ? `Página ${pubsPage} de ${totalPages}` : "";
  }

  function applyPubFilters() {
    const term = (q("pub-filter-title")?.value || "").toLowerCase().trim();
    const cat = q("pub-filter-category")?.value || "";
    const activeVal = q("pub-filter-active")?.value || "";
    const start = parseDate(q("pub-filter-start")?.value || "");
    const end = parseDate(q("pub-filter-end")?.value || "");
    if (end) {
      // include end date entire day by adding 1 day for comparison
      end.setDate(end.getDate() + 1);
    }
    pubsFiltered = pubsCache.filter((p) => {
      const matchTitle = !term || (p.title || "").toLowerCase().includes(term);
      const matchCat = !cat || String(p.category_id || "") === String(cat);
      const matchActive = activeVal === "" || String(p.active) === activeVal;
      const pubDate = parseDate(p.published_at);
      const matchStart = !start || (pubDate && pubDate >= start);
      const matchEnd = !end || (pubDate && pubDate < end);
      return matchTitle && matchCat && matchActive && matchStart && matchEnd;
    });
    // sort by published_at desc
    pubsFiltered.sort((a, b) => {
      const da = parseDate(a.published_at);
      const db = parseDate(b.published_at);
      if (!da && !db) return 0;
      if (!da) return 1;
      if (!db) return -1;
      return db - da;
    });
    pubsPage = 1;
    renderPublicationsTable();
  }

  // --- KDBWEB ---
  function buildKdbwebTree(entries) {
    const nodes = new Map();
    (entries || []).forEach((entry) => {
      if (!entry || !entry.slug) return;
      nodes.set(entry.slug, { ...entry, children: [] });
    });
    const roots = [];
    (entries || []).forEach((entry) => {
      if (!entry || !entry.slug) return;
      const node = nodes.get(entry.slug);
      const parentSlug = entry.parent_slug;
      if (parentSlug && nodes.has(parentSlug)) {
        nodes.get(parentSlug).children.push(node);
      } else {
        roots.push(node);
      }
    });
    return roots;
  }

  function renderKdbwebNode(node, depth) {
    const slug = safe(node.slug || "");
    const title = safe(node.title || node.card_title || "");
    const parentSlug = safe(node.parent_slug || "");
    const hasChildren = Array.isArray(node.children) && node.children.length > 0;
    const collapsed = kdbwebCollapsed.has(node.slug);
    const toggleLabel = hasChildren ? (collapsed ? "+" : "-") : "";
    const toggleDisabled = hasChildren ? "" : "disabled";
    const childrenHtml = (node.children || []).map((child) => renderKdbwebNode(child, depth + 1)).join("");
    const depthClass = `depth-${Math.min(depth, 3)}`;
    const rowClass = `kdbweb-row ${depthClass}`.trim();
    return `
      <div class="kdbweb-item${collapsed ? " is-collapsed" : ""}" data-slug="${slug}">
        <div class="${rowClass}" data-slug="${slug}" data-parent="${parentSlug}" style="--depth:${depth}" draggable="true">
          <button type="button" class="tree-toggle${hasChildren ? "" : " is-empty"}" data-action="kdbweb-toggle" data-slug="${slug}" ${toggleDisabled}>${toggleLabel}</button>
          <div class="kdbweb-labels">
            <span class="kdbweb-title">${title}</span>
          </div>
          <div class="kdbweb-actions">
            <button type="button" class="secondary small-btn" data-action="kdbweb-edit" data-slug="${slug}">Editar</button>
          </div>
        </div>
        <div class="kdbweb-children${collapsed ? " is-collapsed" : ""}" data-kdbweb-children="true" data-parent="${slug}">
          ${childrenHtml}
        </div>
      </div>
    `;
  }

  function renderKdbwebTree() {
    const tree = q("kdbweb-tree");
    if (!tree) return;
    const known = new Set((kdbwebEntries || []).map((entry) => entry.slug));
    Array.from(kdbwebCollapsed).forEach((slug) => {
      if (!known.has(slug)) kdbwebCollapsed.delete(slug);
    });
    const roots = buildKdbwebTree(kdbwebEntries);
    tree.innerHTML = roots.map((node) => renderKdbwebNode(node, 0)).join("");
  }

  function syncKdbwebEntriesFromDom() {
    const tree = q("kdbweb-tree");
    if (!tree) return;
    const entriesBySlug = new Map();
    kdbwebEntries.forEach((entry) => {
      if (entry && entry.slug) entriesBySlug.set(entry.slug, entry);
    });
    const newEntries = [];
    const walk = (container, parentSlug) => {
      const items = Array.from(container.children).filter((el) => el.classList.contains("kdbweb-item"));
      items.forEach((item) => {
        const slug = item.dataset.slug || "";
        const entry = entriesBySlug.get(slug);
        if (!entry) return;
        entry.parent_slug = parentSlug || null;
        newEntries.push(entry);
        const childContainer = item.querySelector(":scope > .kdbweb-children");
        if (childContainer) walk(childContainer, slug);
      });
    };
    walk(tree, null);
    newEntries.forEach((entry, idx) => {
      entry.position = idx;
    });
    kdbwebEntries = newEntries;
  }

  function openKdbwebForm(entry) {
    const panel = q("kdbweb-edit-panel");
    if (!panel) return;
    panel.classList.remove("hidden");
    window.scrollTo(0, 0);
    setText("kdbweb-edit-title", entry.title || "Editar página");
    setVal("kdbweb-form-title", entry.title || "");
    setVal("kdbweb-form-slug", entry.slug || "");
    setVal("kdbweb-form-summary", entry.summary || "");
    setImgPicker("kdbweb-form-hero-image", entry.hero_image_url || "");
    kdbwebEditingSlug = entry.slug || null;
    // Notify katweb-admin.js so it can show slug-specific meta editors
    document.dispatchEvent(new CustomEvent("katweb:open-form", { detail: entry }));
  }

  function closeKdbwebForm() {
    const panel = q("kdbweb-edit-panel");
    if (panel) panel.classList.add("hidden");
    kdbwebEditingSlug = null;
    setText("status-kdbweb-edit", "");
    clearDirty();
  }

  function saveKdbwebEdit(silent = false) {
    if (!kdbwebEditingSlug) return;
    const entry = kdbwebEntries.find((e) => e.slug === kdbwebEditingSlug);
    if (!entry) return;
    entry.title = getVal("kdbweb-form-title");
    entry.card_title = entry.title;
    entry.summary = getVal("kdbweb-form-summary");
    entry.hero_image_url = getVal("kdbweb-form-hero-image");
    // Keep hero fields in sync with publication-like behavior (no extra UI fields)
    entry.hero_title = entry.title;
    entry.hero_subtitle = entry.summary;
    entry.hero_kicker = "KDBWEB";
    entry.content_html = "";
    // Let katweb-admin.js populate entry.meta_json from active structured editor
    document.dispatchEvent(new CustomEvent("katweb:collect-meta", { detail: entry }));
    renderKdbwebTree();
    if (!silent) setText("status-kdbweb-edit", "Cambios listos para guardar.");
  }

  async function loadKdbwebEntries() {
    const status = q("status-kdbweb-list");
    if (status) status.textContent = "Cargando páginas…";
    try {
      const res = await apiFetch("/api/kdbweb");
      if (!res.ok) throw new Error("kdbweb list");
      const list = await res.json();
      const details = await Promise.all(
        (list || []).map(async (entry) => {
          try {
            const detailRes = await apiFetch(`/api/kdbweb/${encodeURIComponent(entry.slug)}`);
            if (!detailRes.ok) throw new Error("detail");
            return await detailRes.json();
          } catch (err) {
            console.warn(`[KDBWEB] No se pudo cargar el detalle de "${entry.slug}". Guarda con precaución.`, err);
            return { ...entry, content_html: "", _detailFailed: true };
          }
        }),
      );
      kdbwebEntries = details || [];
      if (kdbwebCollapsed.size === 0) {
        const parents = new Set();
        kdbwebEntries.forEach((entry) => {
          if (entry.parent_slug) parents.add(entry.parent_slug);
        });
        parents.forEach((slug) => kdbwebCollapsed.add(slug));
      }
      renderKdbwebTree();
      if (status) status.textContent = kdbwebEntries.length ? `${kdbwebEntries.length} páginas` : "Sin páginas";
    } catch (err) {
      console.error("Error cargando KDBWEB", err);
      if (status) status.textContent = "No se pudieron cargar las páginas";
    }
  }

  async function saveKdbwebEntries() {
    if (kdbwebEditingSlug) saveKdbwebEdit(true);
    const status = q("status-kdbweb");
    if (status) status.textContent = "Guardando...";
    try {
      // Re-fetch detail for any entries that failed to load, to avoid wiping their meta_json
      const entriesToSave = await Promise.all(kdbwebEntries.map(async (e) => {
        if (!e._detailFailed) return e;
        try {
          const r = await apiFetch(`/api/kdbweb/${encodeURIComponent(e.slug)}`);
          if (r.ok) {
            const fresh = await r.json();
            // Merge: keep any local title/summary changes but restore meta_json from DB
            return { ...e, meta_json: fresh.meta_json, _detailFailed: false };
          }
        } catch (_) {}
        return e; // still failed — meta_json may be absent; console warns above
      }));
      const res = await apiFetch("/api/kdbweb", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ entries: entriesToSave }),
      });
      if (!res.ok) throw new Error("save");
      if (status) status.textContent = "";
      toast("KATWeb guardado");
      clearDirty();
      return true;
    } catch (err) {
      console.error("Error guardando KDBWEB", err);
      if (status) status.textContent = "";
      toast("No se pudo guardar KATWeb", "error");
      return false;
    }
  }

  async function loadKdbwebHero() {
    const status = q("status-kdbweb-hero");
    if (status) status.textContent = "Cargando banner...";
    try {
      const res = await apiFetch("/config/page/kdbweb");
      if (!res.ok) throw new Error("hero");
      kdbwebPageData = await res.json();
      kdbwebHeroSlides = (kdbwebPageData && kdbwebPageData.hero) || [];
      renderKdbwebHeroForm();
      if (status) status.textContent = "";
    } catch (err) {
      console.error("Error cargando banner KDBWEB", err);
      if (status) status.textContent = "Error al cargar banner";
    }
  }

  function renderKdbwebHeroForm() {
    const cont = q("kdbweb-hero-slides");
    if (!cont) return;
    cont.innerHTML = "";
    (kdbwebHeroSlides.length ? kdbwebHeroSlides : [{}]).forEach((h, idx) => cont.insertAdjacentHTML("beforeend", heroCard(h, idx)));
  }

  async function saveKdbwebHero() {
    const status = q("status-kdbweb-hero");
    if (status) status.textContent = "Guardando banner...";
    const hero = serializeCards("#kdbweb-hero-slides .hero-card");
    const payload = {
      hero,
      story: kdbwebPageData?.story || {},
      team: kdbwebPageData?.team || [],
      about: kdbwebPageData?.about || {},
      team_meta: kdbwebPageData?.team_meta || {},
      services: kdbwebPageData?.services || [],
      services_meta: kdbwebPageData?.services_meta || {},
    };
    try {
      const res = await apiFetch("/config/page/kdbweb", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error("save hero");
      if (status) status.textContent = "";
      toast("Banner guardado");
      clearDirty();
    } catch (err) {
      console.error("Error guardando banner KDBWEB", err);
      if (status) status.textContent = "Error al guardar banner";
    }
  }

  async function loadKdbwebAdmin() {
    await loadKdbwebHero();
    await loadKdbwebEntries();
  }

  // ── Academia ──────────────────────────────────────────────────────────────

  let acEditId = null;
  let acCourses = [];
  let acEventsBound = false;
  let _courseCategoriesCache = [];

  function acSlugify(str) {
    return str.toLowerCase()
      .normalize('NFD').replace(/[̀-ͯ]/g, '')
      .replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  }

  function acLessonTypeOptions(selected) {
    return ['video','pdf','quiz','bullet'].map(t => {
      const labels = { video:'Video', pdf:'PDF', quiz:'Quiz', bullet:'Bullet' };
      return `<option value="${t}"${selected===t?' selected':''}>${labels[t]}</option>`;
    }).join('');
  }

  function acModuleHtml(mod, mi) {
    const lessons = (mod.lessons || []).map((l, li) => {
      const isBullet = l.type === 'bullet';
      return `
      <div class="ac-lesson-row" data-li="${li}">
        <input type="text" class="ac-lesson-title" placeholder="${isBullet ? 'Texto del punto' : 'Lección '+(li+1)}" value="${escHtml(l.title||'')}">
        <input type="text" class="ac-lesson-dur" placeholder="12:30" style="width:80px${isBullet?';display:none':''}" value="${escHtml(l.duration||'')}">
        <select class="ac-lesson-type form-select" style="width:90px">
          ${acLessonTypeOptions(l.type||'video')}
        </select>
        <button type="button" class="secondary small-btn danger ac-del-lesson">✕</button>
      </div>`;
    }).join('');

    return `
      <div class="ac-module-block" data-mi="${mi}" style="border:1px solid #e4e9f4;margin-bottom:.75rem;padding:1rem;">
        <div class="row" style="gap:.5rem;margin-bottom:.5rem;align-items:center;">
          <strong style="min-width:24px;color:var(--brand-blue,#06186d);">${mi+1}</strong>
          <input type="text" class="ac-mod-title" placeholder="Título del módulo" value="${escHtml(mod.title||'')}" style="flex:1">
          <input type="text" class="ac-mod-dur" placeholder="38 min" style="width:80px" value="${escHtml(mod.duration||'')}">
          <button type="button" class="secondary small-btn danger ac-del-module">Quitar</button>
        </div>
        <div class="ac-lessons-list">${lessons}</div>
        <button type="button" class="secondary small-btn ac-add-lesson" style="margin-top:.5rem;">+ Lección</button>
      </div>`;
  }

  function acGetModules() {
    return [...q('ac-modules-list').querySelectorAll('.ac-module-block')].map(block => ({
      title: block.querySelector('.ac-mod-title')?.value?.trim() || '',
      duration: block.querySelector('.ac-mod-dur')?.value?.trim() || '',
      lessons_count: block.querySelectorAll('.ac-lesson-row').length,
      lessons: [...block.querySelectorAll('.ac-lesson-row')].map(row => ({
        title: row.querySelector('.ac-lesson-title')?.value?.trim() || '',
        duration: row.querySelector('.ac-lesson-dur')?.value?.trim() || '',
        type: row.querySelector('.ac-lesson-type')?.value || 'video',
      })),
    }));
  }

  function acRenderModules(modules) {
    const list = q('ac-modules-list');
    list.innerHTML = (modules || []).map((m, i) => acModuleHtml(m, i)).join('');
  }

  function acRenumberModules() {
    q('ac-modules-list').querySelectorAll('.ac-module-block strong').forEach((el, i) => {
      el.textContent = String(i + 1);
    });
  }

  // ── Dynamic text-item list editors for courses ──────────────────────────────
  function acDynListHtml(containerId, items) {
    const container = q(containerId);
    if (!container) return;
    if (!items || !items.length) {
      container.innerHTML = '<p class="small muted ac-dynlist-empty">Sin ítems. Haz clic en "+ Agregar".</p>';
      return;
    }
    container.innerHTML = items.map((text, i) => `
      <div class="ac-dynlist-row" data-di="${i}" style="display:flex;gap:.5rem;margin-bottom:.4rem;align-items:center;">
        <input type="text" class="ac-dynlist-item" style="flex:1;" value="${escHtml(String(text||''))}">
        <button type="button" class="secondary small-btn danger ac-dynlist-del">✕</button>
      </div>`).join('');
    container.querySelectorAll('.ac-dynlist-del').forEach(btn => {
      btn.addEventListener('click', () => btn.closest('.ac-dynlist-row').remove());
    });
  }

  function acDynListAdd(containerId) {
    const container = q(containerId);
    if (!container) return;
    const empty = container.querySelector('.ac-dynlist-empty');
    if (empty) empty.remove();
    const row = document.createElement('div');
    row.className = 'ac-dynlist-row';
    row.style.cssText = 'display:flex;gap:.5rem;margin-bottom:.4rem;align-items:center;';
    row.innerHTML = `<input type="text" class="ac-dynlist-item" style="flex:1;" placeholder="Nuevo ítem…">
      <button type="button" class="secondary small-btn danger ac-dynlist-del">✕</button>`;
    row.querySelector('.ac-dynlist-del').addEventListener('click', () => row.remove());
    container.appendChild(row);
    row.querySelector('input').focus();
  }

  function acDynListGet(containerId) {
    const container = q(containerId);
    if (!container) return [];
    return [...container.querySelectorAll('.ac-dynlist-item')]
      .map(inp => inp.value.trim())
      .filter(Boolean);
  }

  function acMakeInstructorRow(inst) {
    inst = inst || {};
    const div = document.createElement('div');
    div.className = 'ac-instructor-row';
    div.style.cssText = 'border:1px solid #e4e9f4;padding:1rem;margin-bottom:.75rem;display:grid;gap:.6rem;';
    div.innerHTML =
      '<div style="display:flex;gap:.5rem;align-items:center;">' +
        '<div class="image-picker-field" style="flex:none;">' +
          '<input type="hidden" class="ac-inst-photo" value="' + escHtml(inst.photo_url || '') + '" />' +
          '<div class="img-picker-preview" style="margin-bottom:.3rem;">' +
            (inst.photo_url
              ? '<img class="img-picker-thumb" src="' + escHtml(inst.photo_url) + '" alt="" style="width:56px;height:56px;object-fit:cover;border-radius:50%;" /><span class="img-picker-empty" style="display:none">Sin foto</span>'
              : '<img class="img-picker-thumb" alt="" style="width:56px;height:56px;object-fit:cover;border-radius:50%;display:none;" /><span class="img-picker-empty">Sin foto</span>') +
          '</div>' +
          '<div class="img-picker-actions" style="display:flex;gap:.3rem;flex-wrap:wrap;">' +
            '<button type="button" class="secondary small-btn media-picker-btn" style="font-size:.72rem;">Foto</button>' +
            '<button type="button" class="secondary small-btn danger img-picker-clear" style="font-size:.72rem;' + (inst.photo_url ? '' : 'display:none') + '">✕</button>' +
          '</div>' +
        '</div>' +
        '<div style="flex:1;display:grid;gap:.4rem;">' +
          '<input type="text" class="ac-inst-name" placeholder="Nombre del instructor" value="' + escHtml(inst.name || '') + '" />' +
          '<input type="text" class="ac-inst-role" placeholder="Cargo o especialidad" value="' + escHtml(inst.role || '') + '" />' +
        '</div>' +
        '<button type="button" class="secondary small-btn danger ac-del-instructor" style="align-self:flex-start;">✕</button>' +
      '</div>' +
      '<textarea class="ac-inst-bio" rows="2" placeholder="Breve descripción del instructor" style="width:100%;box-sizing:border-box;">' + escHtml(inst.bio || '') + '</textarea>';
    div.querySelector('.ac-del-instructor').addEventListener('click', () => div.remove());
    return div;
  }

  function acRenderInstructors(list) {
    const container = q('ac-instructors-list');
    if (!container) return;
    container.innerHTML = '';
    (list || []).forEach(inst => container.appendChild(acMakeInstructorRow(inst)));
  }

  function acGetInstructors() {
    const container = q('ac-instructors-list');
    if (!container) return [];
    return [...container.querySelectorAll('.ac-instructor-row')].map(row => ({
      name:      row.querySelector('.ac-inst-name')?.value.trim() || '',
      role:      row.querySelector('.ac-inst-role')?.value.trim() || '',
      bio:       row.querySelector('.ac-inst-bio')?.value.trim() || '',
      photo_url: row.querySelector('.ac-inst-photo')?.value.trim() || '',
    })).filter(i => i.name);
  }

  // ── Course category management ────────────────────────────────────────────
  let _moodleCatDisplayCache = [];

  async function loadCourseCategories() {
    // Local KDB cats (para el dropdown del formulario de curso)
    try {
      const res = await apiFetch('/api/courses/categories');
      if (res.ok) _courseCategoriesCache = await res.json();
    } catch (_) { _courseCategoriesCache = []; }

    const sel = q('ac-category');
    if (sel) {
      const current = sel.value;
      sel.innerHTML = _courseCategoriesCache.map(function(c) {
        return '<option value="' + c.id + '">' + escHtml(c.label) + '</option>';
      }).join('');
      if (current && [...sel.options].some(function(o) { return o.value === current; })) {
        sel.value = current;
      } else if (sel.options.length) {
        sel.selectedIndex = 0;
      }
    }

    // Categorías de Moodle enriquecidas (para la tabla de gestión)
    try {
      const mRes = await apiFetch('/api/admin/moodle/categories');
      if (mRes.ok) _moodleCatDisplayCache = await mRes.json();
    } catch (_) { _moodleCatDisplayCache = []; }

    renderCourseCategoriesTable();
  }

  function renderCourseCategoriesTable() {
    const tbody = q('ac-categories-tbody');
    if (!tbody) return;

    const cats = _moodleCatDisplayCache.length ? _moodleCatDisplayCache : _courseCategoriesCache.map(function(c) {
      return { moodle_category_id: c.moodle_category_id, name: c.label, description: '', coursecount: 0, visible: true, kdb_id: c.id, kdb_slug: c.slug, parent: 0 };
    });

    if (!cats.length) {
      tbody.innerHTML = '<tr><td colspan="4" class="muted small" style="padding:1rem;">Sin categorías.</td></tr>';
      return;
    }

    let html = '';
    cats.forEach(function(c) {
      const kdbId = c.kdb_id || '';
      const kdbSlug = c.kdb_slug || '';
      const visTag = c.visible
        ? '<span class="status-tag tag-success">Visible</span>'
        : '<span class="status-tag tag-pending">Oculta</span>';
      const coursesBadge = '<span style="display:inline-flex;align-items:center;gap:.2rem;background:#f0f4ff;color:#3451b2;border-radius:999px;padding:2px 10px;font-size:.78rem;font-weight:600;">' + (c.coursecount || 0) + ' curso' + (c.coursecount === 1 ? '' : 's') + '</span>';
      const descHtml = c.description ? '<div class="small muted" style="margin-top:.2rem;line-height:1.35;">' + escHtml(c.description) + '</div>' : '';
      const idnumHtml = c.idnumber ? '<code class="small muted" style="margin-top:.15rem;display:block;">' + escHtml(c.idnumber) + '</code>' : '<span class="small muted" style="opacity:.5;">—</span>';

      html +=
        '<tr data-cat-id="' + kdbId + '">' +
        '<td><span style="font-weight:600;">' + escHtml(c.name) + '</span>' + descHtml + '</td>' +
        '<td>' + idnumHtml + '</td>' +
        '<td style="text-align:center;">' + coursesBadge + '</td>' +
        '<td>' + visTag + '</td>' +
        '<td style="display:flex;gap:.4rem;flex-wrap:wrap;">' +
          '<button type="button" class="secondary small-btn ac-edit-cat-btn" data-id="' + kdbId + '">Editar</button>' +
          '<button type="button" class="secondary small-btn danger ac-del-cat-btn" data-id="' + kdbId + '" data-label="' + escHtml(c.name) + '">Eliminar</button>' +
        '</td></tr>' +
        '<tr class="ac-edit-cat-row hidden" data-for-cat="' + kdbId + '">' +
        '<td colspan="5" style="padding:.6rem 0;">' +
          '<div style="display:flex;gap:.5rem;align-items:flex-start;flex-wrap:wrap;">' +
            '<div style="display:flex;flex-direction:column;gap:.3rem;flex:1;min-width:220px;">' +
              '<input type="text" class="ac-edit-cat-label" placeholder="Nombre" value="' + escHtml(c.name) + '" />' +
              '<input type="text" class="ac-edit-cat-idnumber" placeholder="Número ID (ej: tributario)" value="' + escHtml(c.idnumber || '') + '" />' +
              '<textarea class="ac-edit-cat-desc" placeholder="Descripción (opcional)" rows="2" style="resize:vertical;">' + escHtml(c.description || '') + '</textarea>' +
            '</div>' +
            '<div style="display:flex;flex-direction:column;gap:.3rem;">' +
              '<button type="button" class="cta small-btn ac-edit-cat-save" data-id="' + kdbId + '" data-slug="' + escHtml(kdbSlug) + '">Guardar</button>' +
              '<button type="button" class="secondary small-btn ac-edit-cat-cancel" data-id="' + kdbId + '">Cancelar</button>' +
              '<span class="ac-edit-cat-status small muted"></span>' +
            '</div>' +
          '</div>' +
        '</td></tr>';
    });

    tbody.innerHTML = html;

    tbody.querySelectorAll('.ac-edit-cat-btn').forEach(function(btn) {
      btn.addEventListener('click', function() {
        const editRow = tbody.querySelector('.ac-edit-cat-row[data-for-cat="' + btn.dataset.id + '"]');
        if (editRow) editRow.classList.toggle('hidden');
      });
    });
    tbody.querySelectorAll('.ac-edit-cat-cancel').forEach(function(btn) {
      btn.addEventListener('click', function() {
        const editRow = tbody.querySelector('.ac-edit-cat-row[data-for-cat="' + btn.dataset.id + '"]');
        if (editRow) editRow.classList.add('hidden');
      });
    });
    tbody.querySelectorAll('.ac-edit-cat-save').forEach(function(btn) {
      btn.addEventListener('click', async function() {
        const editRow = tbody.querySelector('.ac-edit-cat-row[data-for-cat="' + btn.dataset.id + '"]');
        const label = editRow.querySelector('.ac-edit-cat-label').value.trim();
        const idnumber = editRow.querySelector('.ac-edit-cat-idnumber').value.trim();
        const description = editRow.querySelector('.ac-edit-cat-desc').value.trim();
        const status = editRow.querySelector('.ac-edit-cat-status');
        if (!label) { status.textContent = 'El nombre es requerido.'; return; }
        status.textContent = 'Guardando…';
        try {
          const res = await apiFetch('/api/courses/categories/' + btn.dataset.id, {
            method: 'PUT', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ slug: btn.dataset.slug, label, idnumber, description, position: 0 }),
          });
          const data = await res.json().catch(function() { return {}; });
          if (!res.ok) { status.textContent = 'Error: ' + (data.error || res.status); return; }
          status.textContent = '✓ Guardado';
          setTimeout(function() { loadCourseCategories(); }, 800);
        } catch (err) { status.textContent = 'Error: ' + err.message; }
      });
    });
    tbody.querySelectorAll('.ac-del-cat-btn').forEach(function(btn) {
      btn.addEventListener('click', function() { acDeleteCourseCategory(btn.dataset.id, btn.dataset.label); });
    });
  }

  async function acAddCourseCategory() {
    const label = (q('ac-new-cat-label')?.value || '').trim();
    const status = q('ac-cat-status');
    if (!label) {
      if (status) status.textContent = 'El nombre es requerido.';
      return;
    }
    const position = _courseCategoriesCache.length;
    try {
      if (status) status.textContent = 'Guardando…';
      const res = await apiFetch('/api/courses/categories', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label, position }),
      });
      if (!res.ok) {
        const err = await res.json().catch(function() { return {}; });
        if (status) status.textContent = 'Error: ' + (err.error || res.status);
        return;
      }
      if (q('ac-new-cat-label')) q('ac-new-cat-label').value = '';
      if (status) { status.textContent = '✓ Categoría agregada'; setTimeout(function() { if (status) status.textContent = ''; }, 2500); }
      await loadCourseCategories();
    } catch (err) {
      if (status) status.textContent = 'Error: ' + err.message;
    }
  }

  async function acDeleteCourseCategory(id, label) {
    if (!(await confirmDialog('¿Eliminar la categoría "' + label + '"?\n\nLos cursos con esta categoría quedarán sin categoría asignada.'))) return;
    try {
      const res = await apiFetch('/api/courses/categories/' + id, { method: 'DELETE' });
      if (!res.ok) {
        const err = await res.json().catch(function() { return {}; });
        toast('Error: ' + (err.error || res.status), "error");
        return;
      }
      await loadCourseCategories();
    } catch (err) {
      toast('Error: ' + err.message, "error");
    }
  }

  async function acOpenForm(course) {
    acEditId = course?.id || null;
    q('ac-id').value = acEditId || '';
    q('ac-form-title').textContent = acEditId ? 'Editar curso' : 'Nuevo curso';
    q('ac-title').value = course?.title || '';
    q('ac-slug').value = course?.slug || '';
    // Slug: solo visible en edición (en creación se genera automáticamente)
    const slugWrap = q('ac-slug-wrap');
    if (slugWrap) slugWrap.style.display = acEditId ? '' : 'none';
    q('ac-subtitle').value = course?.subtitle || '';
    q('ac-description').value = course?.description || '';
    const _catSel = q('ac-category');
    if (_catSel) {
      const _catVal = course?.category_id ? String(course.category_id) : '';
      _catSel.value = _catVal;
      if (_catVal && _catSel.value !== _catVal && _catSel.options.length) _catSel.selectedIndex = 0;
    }
    q('ac-price').value = course?.price || '';
    q('ac-original-price').value = course?.original_price || '';
    q('ac-duration').value = course?.duration || '';
    q('ac-level').value = course?.level || 'Todos los niveles';
    q('ac-moodle-course-id').value = course?.moodle_course_id || '';
    const createMoodleBtn = q('ac-create-in-moodle');
    if (createMoodleBtn) {
      createMoodleBtn.style.display = (acEditId && !course?.moodle_course_id) ? '' : 'none';
      if (q('ac-create-moodle-status')) q('ac-create-moodle-status').textContent = '';
    }
    q('ac-published').value = course?.is_published ? '1' : '0';
    setImgPicker('ac-image-url', course?.image_url || '');
    q('ac-video-url').value = course?.video_url || '';
    acRenderModules(course?.modules || []);
    acDynListHtml('ac-learn-list',    course?.what_you_learn || []);
    acDynListHtml('ac-includes-list', course?.includes_list  || []);
    acDynListHtml('ac-audience-list', course?.audience       || []);
    acRenderInstructors(course?.instructors || []);
    // Banner Moodle
    const banner = q('ac-moodle-ref-banner');
    const refId = q('ac-moodle-ref-id');
    if (banner && refId) {
      if (course?.moodle_course_id) {
        refId.textContent = course.moodle_course_id;
        banner.classList.remove('hidden');
        banner.style.display = 'flex';
      } else {
        banner.classList.add('hidden');
        banner.style.display = 'none';
      }
    }

    q('ac-form-card').classList.remove('hidden');
    window.scrollTo(0, 0);
    q('ac-save-status').textContent = '';

    // Si el curso tiene Moodle ID, cargar datos frescos desde Moodle
    if (course?.id && course?.moodle_course_id) {
      q('ac-save-status').textContent = 'Sincronizando con Moodle…';
      try {
        const res = await apiFetch(`/api/admin/courses/${course.id}/moodle`);
        if (res.ok) {
          const md = await res.json();
          if (md.title) q('ac-title').value = md.title;
          if (md.description) q('ac-description').value = md.description;
          // No sobreescribir is_published con visible de Moodle — son independientes
          const mdCat = _courseCategoriesCache.find((cat) => cat.slug === md.kdb_category_slug);
          if (mdCat && _catSel) _catSel.value = String(mdCat.id); // las opciones van por id, no por slug
          q('ac-save-status').textContent = '↺ Sincronizado desde Moodle';
          setTimeout(() => { q('ac-save-status').textContent = ''; }, 2500);
        } else {
          q('ac-save-status').textContent = '';
        }
      } catch (_) {
        q('ac-save-status').textContent = '';
      }
    }
  }

  function acCloseForm() {
    acEditId = null;
    clearDirty();
    q('ac-form-card').classList.add('hidden');
  }

  async function acSaveCourse() {
    const status = q('ac-save-status');
    const title = q('ac-title').value.trim();
    const slug = q('ac-slug').value.trim();
    if (!title) {
      status.textContent = 'El título es requerido.';
      return;
    }
    const modules = acGetModules();
    const payload = {
      title,
      slug,
      subtitle: q('ac-subtitle').value.trim(),
      description: q('ac-description').value.trim(),
      category_id: parseInt(q('ac-category').value) || null,
      price: parseFloat(q('ac-price').value) || 0,
      original_price: parseFloat(q('ac-original-price').value) || null,
      image_url: q('ac-image-url').value.trim() || null,
      video_url: q('ac-video-url').value.trim() || null,
      duration: q('ac-duration').value.trim(),
      level: q('ac-level').value,
      moodle_course_id: parseInt(q('ac-moodle-course-id').value) || null,
      is_published: q('ac-published').value === '1',
      modules_count: modules.length,
      lessons_count: modules.reduce((s, m) => s + m.lessons.length, 0),
      modules,
      what_you_learn: acDynListGet('ac-learn-list'),
      includes_list:  acDynListGet('ac-includes-list'),
      audience:       acDynListGet('ac-audience-list'),
      instructors:    acGetInstructors(),
    };
    status.textContent = 'Guardando…';
    try {
      const method = acEditId ? 'PUT' : 'POST';
      const path = acEditId ? `/api/admin/courses/${acEditId}` : '/api/admin/courses';
      const res = await apiFetch(path, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        status.textContent = `Error: ${data.error || res.status}`;
        return;
      }
      const moodleId = data.moodle_course_id || payload.moodle_course_id;
      status.textContent = moodleId ? '✓ Guardado y sincronizado con Moodle' : '✓ Guardado';
      // Show slug assigned by server on creation
      if (!acEditId && data.slug) {
        q('ac-slug').value = data.slug;
        const slugWrap = q('ac-slug-wrap');
        if (slugWrap) { slugWrap.style.display = ''; }
      }
      toast(moodleId ? 'Curso guardado y sincronizado con Moodle' : 'Curso guardado');
      status.textContent = '';
      acCloseForm();
      loadCoursesAdmin();
    } catch (err) {
      status.textContent = `Error: ${err.message || 'No se pudo guardar'}`;
    }
  }

  async function acDeleteCourse(id, title) {
    if (!(await confirmDialog(`¿Eliminar el curso "${title}"?\nEsta acción no se puede deshacer.`))) return;
    const res = await apiFetch(`/api/admin/courses/${id}`, { method: 'DELETE' });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      toast(data.error || 'No se pudo eliminar el curso', 'error');
      return;
    }
    toast('Curso eliminado');
    loadCoursesAdmin();
  }

  async function syncCoursesWithMoodle() {
    setText('ac-sync-status', 'Sincronizando con Moodle…');
    try {
      await apiFetch('/api/admin/moodle/categories/sync', { method: 'POST' });
      await loadCourseCategories();
    } catch (err) { console.error('Error sincronizando categorías', err); }
    await loadCoursesAdmin();
  }

  async function loadCoursesAdmin() {
    // Se muestra lo guardado y se vuelve a pintar cuando Moodle responde con el estado al día
    await renderCoursesAdmin();
    setText('ac-sync-status', 'Sincronizando con Moodle…');
    try { await apiFetch('/api/admin/moodle/courses/sync', { method: 'POST' }); } catch (_) {}
    setText('ac-sync-status', '');
    await renderCoursesAdmin();
  }

  async function renderCoursesAdmin() {
    const tbody = q('ac-table-body');
    const countEl = q('ac-count');
    if (!tbody.children.length) tbody.innerHTML = '<tr><td colspan="5" class="muted small">Cargando…</td></tr>';
    try {
      const cRes = await apiFetch('/api/admin/courses');
      acCourses = await cRes.json().catch(() => []);
      const courses = Array.isArray(acCourses) ? acCourses : [];
      countEl.textContent = courses.length;
      if (!courses.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="muted small">Sin cursos. Pulsa "Nuevo curso" para crear el primero.</td></tr>';
      } else {
        tbody.innerHTML = courses.map(c => {
          const catLabel = (c.category_id
            ? _courseCategoriesCache.find(cat => cat.id === c.category_id)?.label
            : _courseCategoriesCache.find(cat => cat.slug === c.category)?.label)
            || c.category || '—';
          const moodleTag = c.moodle_course_id
            ? `<a href="https://cursos.katarzyna.pe/course/view.php?id=${c.moodle_course_id}" target="_blank" class="status-tag tag-success" style="margin-left:.35rem;font-size:.72rem;text-decoration:none;">Moodle #${c.moodle_course_id} ↗</a>`
            : `<span class="status-tag tag-pending" style="margin-left:.35rem;font-size:.72rem;">Sin vincular</span>`;
          const kdbBadge = c.is_published
            ? `<span class="badge-active">Publicado en el sitio</span>`
            : `<span class="badge-inactive">Borrador</span>`;
          const moodleVisBadge = c.moodle_course_id
            ? (c.moodle_visible
                ? `<span class="badge-active" style="margin-top:.25rem;">Visible en Moodle</span>`
                : `<span class="badge-inactive" style="margin-top:.25rem;">Oculto en Moodle</span>`)
            : '';
          return `<tr>
            <td><strong>${escHtml(c.title)}</strong>${moodleTag}<br><small class="muted">${escHtml(c.slug)}</small></td>
            <td>${escHtml(catLabel)}</td>
            <td>S/ ${Number(c.price).toFixed(0)}${c.original_price ? ` <small class="muted" style="text-decoration:line-through">S/ ${Number(c.original_price).toFixed(0)}</small>` : ''}</td>
            <td><div class="stack-tight">${kdbBadge}${moodleVisBadge}</div></td>
            <td><div class="row-actions">
              <a class="secondary small-btn button-link" href="../curso.html?slug=${encodeURIComponent(c.slug)}" target="_blank">Ver</a>
              <button type="button" class="secondary small-btn ac-edit-btn" data-id="${c.id}">Editar</button>
              <button type="button" class="secondary small-btn danger ac-del-btn" data-id="${c.id}" data-title="${escHtml(c.title)}">Eliminar</button>
            </div></td>
          </tr>`;
        }).join('');
        // bind edit/delete
        tbody.querySelectorAll('.ac-edit-btn').forEach(btn => {
          btn.addEventListener('click', async () => {
            try {
              const r = await apiFetch(`/api/admin/courses/${btn.dataset.id}`);
              const course = await r.json();
              acOpenForm(course);
            } catch {
              toast('No se pudo cargar el curso', 'error');
            }
          });
        });
        tbody.querySelectorAll('.ac-del-btn').forEach(btn => {
          btn.addEventListener('click', () => acDeleteCourse(btn.dataset.id, btn.dataset.title));
        });
      }
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="5" class="muted small">Error: ${escHtml(err.message)}</td></tr>`;
    }

  }

  async function loadOrdersAdmin() {
    const ordTbody = q('ac-orders-body');
    const ordCount = q('ac-orders-count');
    try {
      const oRes = await apiFetch('/api/admin/orders');
      const orders = await oRes.json().catch(() => []);
      _ordersCache = Array.isArray(orders) ? orders : [];
      ordCount.textContent = _ordersCache.length;
      if (!_ordersCache.length) {
        ordTbody.innerHTML = '<tr><td colspan="7" class="muted small">Sin órdenes aún.</td></tr>';
      } else {
        ordTbody.innerHTML = _ordersCache.map(o => {
          const d = new Date(o.created_at + 'Z').toLocaleDateString('es-PE', { day:'2-digit', month:'short', year:'2-digit' });
          const ordRef = `ORD-${String(o.id).padStart(4,'0')}`;
          const compNumBadge = o.comprobante_number
            ? `<span class="badge-active small">${escHtml(o.comprobante_number)}</span>`
            : `<span class="badge-inactive small">Pendiente</span>`;
          const paidBadge = o.status === 'paid'
            ? `<span class="badge-active">Pagado</span>`
            : `<span class="badge-inactive">Pago pendiente</span>`;
          const moodleBadge = o.moodle_enrolled
            ? `<span class="badge-active">Matriculado</span>`
            : `<span class="badge-inactive">Sin matricular</span>`;
          const voucherCell = o.voucher_url
            ? `<a href="${escHtml(o.voucher_url)}" target="_blank" class="small voucher-link">📎 Ver</a>`
            : `<span class="small muted">—</span>`;
          const notesSnippet = o.notes
            ? `<div class="order-notes-preview small muted" title="${escHtml(o.notes)}">📝 ${escHtml(o.notes.substring(0,30))}${o.notes.length>30?'…':''}</div>`
            : '';
          const state = o.status !== 'paid' ? 'pendiente' : (o.moodle_enrolled ? 'completa' : 'sin-matricula');
          return `<tr data-order-id="${o.id}" data-state="${state}">
            <td class="small nowrap"><strong>${escHtml(ordRef)}</strong><br><span class="muted">${d}</span></td>
            <td>${escHtml(o.student_name)}<br><a href="mailto:${escHtml(o.student_email)}" class="small muted">${escHtml(o.student_email)}</a>${notesSnippet}</td>
            <td class="small">${escHtml(o.course_title || o.course_slug || '—')}</td>
            <td>${voucherCell}</td>
            <td>${(o.comprobante_type === 'factura' ? 'Factura' : 'Boleta')}<br>${compNumBadge}</td>
            <td><div class="stack-tight">${paidBadge}${moodleBadge}</div></td>
            <td><div class="row-actions">
              <button type="button" class="secondary small-btn ac-ord-manage" data-id="${o.id}">Gestionar</button>
              <button type="button" class="danger small-btn ac-ord-delete" data-id="${o.id}" data-ref="${escHtml(ordRef)}" data-enrolled="${o.moodle_enrolled ? '1' : '0'}" aria-label="Eliminar orden">Eliminar</button>
            </div></td>
          </tr>`;
        }).join('');

        ordTbody.querySelectorAll('.ac-ord-manage').forEach(btn => {
          btn.addEventListener('click', () => openManageModal(Number(btn.dataset.id)));
        });

        ordTbody.querySelectorAll('.ac-ord-delete').forEach(btn => {
          btn.addEventListener('click', async () => {
            const enrolled = btn.dataset.enrolled === '1';
            const msg = enrolled
              ? `¿Eliminar la orden ${btn.dataset.ref}?\n\n⚠️ Este alumno está matriculado en Moodle. Al confirmar también será dado de baja del curso.\n\nEsta acción no se puede deshacer.`
              : `¿Eliminar la orden ${btn.dataset.ref}?\n\nEsta acción no se puede deshacer.`;
            if (!(await confirmDialog(msg))) return;
            const res = await apiFetch(`/api/admin/orders/${btn.dataset.id}`, { method: 'DELETE' });
            const d = await res.json().catch(() => ({}));
            if (res.ok) {
              toast(d.warning || 'Orden eliminada', d.warning ? 'error' : 'ok');
              await loadOrdersAdmin();
            } else { toast(d.error || 'Error al eliminar.', "error"); }
          });
        });
      }
    } catch {
      ordTbody.innerHTML = '<tr><td colspan="7" class="muted small">Error al cargar órdenes.</td></tr>';
    }

  }

  // Lo hecho en una orden también cambia los totales del alumno
  const reloadOrdersAndStudents = () => Promise.all([loadOrdersAdmin(), students.load()]);

  async function showStudentDetail(email, name) {
    const modal = q('ac-student-modal');
    const title = q('ac-student-modal-name');
    const emailLabel = q('ac-student-modal-email');
    const tbody = q('ac-student-orders-body');
    const etbody = q('ac-student-enrollments-body');
    if (!modal) return;
    title.textContent = name || email;
    if (emailLabel) emailLabel.textContent = name ? email : '';
    tbody.innerHTML = '<tr><td colspan="9" class="muted small">Cargando…</td></tr>';
    if (etbody) etbody.innerHTML = '<tr><td colspan="4" class="muted small">Cargando…</td></tr>';
    modal.classList.remove('hidden');
    try {
      const res = await apiFetch(`/api/admin/students/${encodeURIComponent(email)}/orders`);
      const orders = await res.json().catch(() => []);
      // Merge into cache so openManageModal can find them
      orders.forEach(o => {
        const idx = _ordersCache.findIndex(c => c.id === o.id);
        if (idx >= 0) _ordersCache[idx] = o; else _ordersCache.push(o);
      });

      // ── Cursos inscritos (deduplicado por course_id, más reciente primero) ──
      if (etbody) {
        const seen = new Set();
        const enrolled = orders.filter(o => {
          if (!o.moodle_enrolled) return false;
          const key = o.course_id || o.course_title;
          if (seen.has(key)) return false;
          seen.add(key);
          return true;
        });
        if (!enrolled.length) {
          etbody.innerHTML = '<tr><td colspan="5" class="muted small">Sin cursos inscritos en Moodle.</td></tr>';
        } else {
          etbody.innerHTML = enrolled.map(o => `<tr>
            <td><strong>${escHtml(o.course_title || '—')}</strong></td>
            <td><small>${escHtml((o.moodle_enrolled_at || o.created_at || '').slice(0, 10))}</small></td>
            <td><span class="badge-active">Matriculado</span></td>
            <td><small class="muted">ORD-${String(o.id).padStart(4, '0')}</small></td>
            <td><button type="button" class="danger small-btn ac-unenroll-btn" data-order-id="${o.id}" data-course="${escHtml(o.course_title || '')}">Dar de baja</button></td>
          </tr>`).join('');
          etbody.querySelectorAll('.ac-unenroll-btn').forEach(btn => {
            btn.addEventListener('click', async () => {
              if (!(await confirmDialog(`¿Dar de baja a ${name || email} del curso "${btn.dataset.course}"?\n\nEsto lo desmatriculará de Moodle.`, { confirmLabel: 'Dar de baja' }))) return;
              btn.disabled = true; btn.textContent = '…';
              const r = await apiFetch(`/api/admin/orders/${btn.dataset.orderId}/unenroll`, { method: 'POST' });
              if (r.ok) { await showStudentDetail(email, name); }
              else { const d = await r.json().catch(() => ({})); toast(d.error || 'Error al dar de baja.', "error"); btn.disabled = false; btn.textContent = 'Dar de baja'; }
            });
          });
        }
      }

      // ── Formulario inscribir en curso ──
      const enrollToggle = q('ac-enroll-toggle');
      const enrollForm = q('ac-enroll-form');
      const enrollSelect = q('ac-enroll-course-select');
      const enrollSubmit = q('ac-enroll-submit');
      const enrollStatus = q('ac-enroll-status');
      if (enrollToggle && enrollForm) {
        enrollForm.style.display = 'none';
        enrollToggle.onclick = () => {
          const open = enrollForm.style.display !== 'none' && enrollForm.style.display !== '';
          enrollForm.style.display = open ? 'none' : 'flex';
        };
        // Populate courses select
        if (enrollSelect && enrollSelect.options.length <= 1) {
          try {
            const cr = await apiFetch('/api/admin/courses');
            const courses = await cr.json().catch(() => []);
            courses.filter(c => c.moodle_course_id).forEach(c => {
              const opt = document.createElement('option');
              opt.value = c.id;
              opt.textContent = c.title;
              enrollSelect.appendChild(opt);
            });
          } catch {}
        }
        if (enrollSubmit) {
          enrollSubmit.onclick = async () => {
            const courseId = enrollSelect?.value;
            if (!courseId) { if (enrollStatus) enrollStatus.textContent = 'Selecciona un curso.'; return; }
            enrollSubmit.disabled = true;
            if (enrollStatus) enrollStatus.textContent = 'Creando orden…';
            const r = await apiFetch('/api/admin/orders', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ course_id: parseInt(courseId), student_name: name, student_email: email }),
            });
            const order = await r.json().catch(() => ({}));
            if (r.ok && order.id) {
              enrollForm.style.display = 'none';
              modal.classList.add('hidden');
              const idx = _ordersCache.findIndex(c => c.id === order.id);
              if (idx >= 0) _ordersCache[idx] = order; else _ordersCache.push(order);
              await reloadOrdersAndStudents();
              openManageModal(order.id);
            } else {
              if (enrollStatus) enrollStatus.textContent = order.error || 'Error al crear la orden.';
              enrollSubmit.disabled = false;
            }
          };
        }
      }

      if (!orders.length) {
        tbody.innerHTML = '<tr><td colspan="9" class="muted small">Sin órdenes.</td></tr>';
        return;
      }
      const compLabel = t => t === 'factura' ? 'Factura' : 'Boleta';
      const statusBadge = s => s === 'paid'
        ? '<span class="badge-active">Pagado</span>'
        : s === 'pending'
        ? '<span class="badge-inactive">Pendiente</span>'
        : `<span class="badge-inactive">${escHtml(s)}</span>`;
      tbody.innerHTML = orders.map(o => {
        const opnum = o.operation_number ? `<br><small class="muted">#${escHtml(o.operation_number)}</small>` : '';
        const voucherIcon = o.voucher_url ? ` <a href="${escHtml(o.voucher_url)}" target="_blank" title="Ver constancia">📎</a>` : '';
        const compNum = o.comprobante_number ? `<br><small class="muted">${escHtml(o.comprobante_number)}</small>` : '';
        return `<tr>
          <td><strong>ORD-${String(o.id).padStart(4,'0')}</strong><br><small class="muted">${escHtml((o.created_at||'').slice(0,10))}</small></td>
          <td>${escHtml(o.course_title||'—')}</td>
          <td>S/ ${Number(o.amount||0).toFixed(2)}${opnum}</td>
          <td>${compLabel(o.comprobante_type)}${compNum}<br><small class="muted">${escHtml(o.taxpayer_id||'')}</small></td>
          <td>${statusBadge(o.status)}${voucherIcon}</td>
          <td>${o.moodle_enrolled ? '<span class="badge-active">Matriculado</span>' : '<span class="badge-inactive">No</span>'}</td>
          <td>${o.notes ? `<span class="small muted" title="${escHtml(o.notes)}">📝</span>` : ''}</td>
          <td><button type="button" class="secondary small-btn ac-stud-ord-manage" data-id="${o.id}">⚙ Gestionar</button></td>
          <td><button type="button" class="danger small-btn ac-stud-ord-delete" data-id="${o.id}" data-enrolled="${o.moodle_enrolled ? '1' : '0'}" title="Eliminar orden">✕</button></td>
        </tr>`;
      }).join('');
      tbody.querySelectorAll('.ac-stud-ord-manage').forEach(btn => {
        btn.addEventListener('click', () => {
          modal.classList.add('hidden');
          openManageModal(Number(btn.dataset.id));
        });
      });
      tbody.querySelectorAll('.ac-stud-ord-delete').forEach(btn => {
        btn.addEventListener('click', async () => {
          const enrolled = btn.dataset.enrolled === '1';
          const ordRef = `ORD-${String(btn.dataset.id).padStart(4, '0')}`;
          const msg = enrolled
            ? `¿Eliminar la orden ${ordRef}?\n\n⚠️ Este alumno está matriculado en Moodle. Al confirmar también será dado de baja del curso.\n\nEsta acción no se puede deshacer.`
            : `¿Eliminar la orden ${ordRef}?\n\nEsta acción no se puede deshacer.`;
          if (!(await confirmDialog(msg))) return;
          const res = await apiFetch(`/api/admin/orders/${btn.dataset.id}`, { method: 'DELETE' });
          const d = await res.json().catch(() => ({}));
          if (res.ok) {
            if (d.warning) toast(`⚠️ ${d.warning}`, "error");
            await showStudentDetail(email, name); await reloadOrdersAndStudents();
          } else { toast(d.error || 'Error al eliminar.', "error"); }
        });
      });
    } catch {
      tbody.innerHTML = '<tr><td colspan="9" class="muted small">Error al cargar.</td></tr>';
    }
  }

  // ── Gestionar orden modal ────────────────────────────────────────────────────

  let _ordersCache = [];
  let _managedOrderId = null;
  let _paymentConfigCache = null;

  async function loadPaymentConfigForOrders() {
    try {
      const res = await apiFetch('/api/payment-config');
      if (res.ok) _paymentConfigCache = await res.json();
    } catch (_) {}
  }

  function renderMgmtBankInfo(order, el) {
    if (!_paymentConfigCache) { el.style.display = 'none'; return; }
    const method = (order.payment_method || '').toLowerCase();
    let html = '';
    if (method === 'yape' && _paymentConfigCache.yape_number) {
      html = `<strong>Yape:</strong> ${escHtml(_paymentConfigCache.yape_number)}`;
    } else if (method === 'plin' && _paymentConfigCache.plin_number) {
      html = `<strong>Plin:</strong> ${escHtml(_paymentConfigCache.plin_number)}`;
    } else if (method === 'transferencia' && Array.isArray(_paymentConfigCache.bank_accounts) && _paymentConfigCache.bank_accounts.length) {
      html = _paymentConfigCache.bank_accounts.map(b => {
        const name = escHtml(b.bank_name || b.name || '');
        const acct = escHtml(b.account_number || b.account || '');
        const cci  = b.cci ? ` · <span class="muted">CCI: ${escHtml(b.cci)}</span>` : '';
        return `<div><strong>${name}</strong>${acct ? ' — ' + acct : ''}${cci}</div>`;
      }).join('');
    }
    if (html) { el.innerHTML = html; el.style.display = ''; }
    else el.style.display = 'none';
  }

  function openManageModal(orderId) {
    const o = _ordersCache.find(x => x.id === orderId);
    if (!o) return;
    _managedOrderId = orderId;

    const ordRef = `ORD-${String(o.id).padStart(4,'0')}`;
    const d = new Date(o.created_at + 'Z').toLocaleDateString('es-PE', { day:'2-digit', month:'short', year:'numeric' });

    // Summary
    q('mgmt-ref').textContent = ordRef;
    q('mgmt-student').textContent = o.student_name || '—';
    const emailEl = q('mgmt-email'); emailEl.textContent = o.student_email || '—'; emailEl.href = `mailto:${o.student_email}`;
    q('mgmt-course').textContent = o.course_title || o.course_slug || '—';
    q('mgmt-amount').textContent = `S/ ${Number(o.amount || 0).toFixed(2)}`;
    q('mgmt-method').textContent = o.payment_method || '—';
    const opnumRow = q('mgmt-opnum-row');
    if (o.operation_number) { q('mgmt-opnum').textContent = o.operation_number; opnumRow.style.display = ''; }
    else { opnumRow.style.display = 'none'; }
    q('mgmt-date').textContent = d;
    q('mgmt-comp-type-info').textContent = `${o.comprobante_type === 'factura' ? 'Factura' : 'Boleta'}${o.taxpayer_id ? ' · ' + o.taxpayer_id : ''}`;

    // Pago section
    const isPaid = o.status === 'paid';
    q('mgmt-pay-badge').innerHTML = isPaid
      ? '<span class="badge-active">Pagado</span>'
      : '<span class="badge-inactive">Pendiente</span>';
    renderMgmtBankInfo(o, q('mgmt-bank-info'));
    q('mgmt-pay-form').style.display = '';
    q('mgmt-confirm-pay').style.display = isPaid ? 'none' : '';
    q('mgmt-confirm-pay').textContent = '✓ Confirmar pago';
    q('mgmt-confirm-pay').disabled = false;
    const saveOpnumBtn = q('mgmt-save-opnum');
    if (saveOpnumBtn) saveOpnumBtn.style.display = isPaid ? '' : 'none';
    q('mgmt-pay-opnum').value = o.operation_number || '';
    q('mgmt-pay-opnum').placeholder = isPaid ? 'N° operación (editar)' : 'Ej. 12345678';
    q('mgmt-pay-status').textContent = '';

    // Constancia section
    const voucherCur = q('mgmt-voucher-current');
    voucherCur.innerHTML = o.voucher_url
      ? `<a href="${escHtml(o.voucher_url)}" target="_blank" class="voucher-link small">📎 Ver constancia adjunta</a>`
      : '<span class="small muted">Sin constancia</span>';
    q('mgmt-voucher-file').value = '';
    q('mgmt-voucher-status').textContent = '';
    q('mgmt-voucher-dropzone').classList.remove('dragover');
    q('mgmt-req-voucher').textContent = '📩 Solicitar al alumno';
    q('mgmt-req-voucher').disabled = false;
    q('mgmt-req-voucher').style.display = '';

    // XML SUNAT section
    const xmlCur = q('mgmt-xml-current');
    if (xmlCur) {
      xmlCur.innerHTML = o.xml_url
        ? `<div style="display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;"><a href="${escHtml(o.xml_url)}" target="_blank" class="voucher-link small">📄 Ver XML cargado</a><button type="button" class="link-btn danger small" id="mgmt-xml-delete">✕ Quitar</button></div>`
        : '<span class="small muted">Sin XML cargado</span>';
      const xmlDel = document.getElementById('mgmt-xml-delete');
      if (xmlDel) xmlDel.addEventListener('click', async () => {
        const res = await mgmtApiCall(`/api/admin/orders/${_managedOrderId}`, { xml_url: null });
        if (res.ok) { q('mgmt-xml-status').textContent = '✓ XML eliminado.'; await mgmtRefresh(); }
        else q('mgmt-xml-status').textContent = 'Error al eliminar.';
      });
    }
    const sendXmlBtn = q('mgmt-send-xml-pdf');
    if (sendXmlBtn) sendXmlBtn.style.display = o.xml_url ? '' : 'none';
    if (q('mgmt-xml-file')) q('mgmt-xml-file').value = '';
    if (q('mgmt-xml-status')) q('mgmt-xml-status').textContent = '';

    // Comprobante section
    q('mgmt-comp-type').textContent = o.comprobante_type === 'factura' ? 'Factura' : 'Boleta';
    const taxpayerEl = q('mgmt-taxpayer-info');
    taxpayerEl.textContent = [o.taxpayer_id, o.taxpayer_name].filter(Boolean).join(' · ') || '';
    q('mgmt-comp-number').value = o.comprobante_number || '';
    q('mgmt-comp-status').textContent = '';
    const compDocCur = q('mgmt-comp-doc-current');
    if (compDocCur) {
      compDocCur.innerHTML = o.comprobante_url
        ? `<div style="display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;"><a href="${escHtml(o.comprobante_url)}" target="_blank" class="voucher-link small">📄 Ver documento adjunto</a><button type="button" class="link-btn danger small" id="mgmt-comp-doc-delete">✕ Quitar</button></div>`
        : '<span class="small muted">Sin documento adjunto</span>';
      const delBtn = document.getElementById('mgmt-comp-doc-delete');
      if (delBtn) delBtn.addEventListener('click', async () => {
        const res = await mgmtApiCall(`/api/admin/orders/${_managedOrderId}`, { comprobante_url: null });
        if (res.ok) { q('mgmt-comp-status').textContent = '✓ Documento eliminado.'; await mgmtRefresh(); }
        else q('mgmt-comp-status').textContent = 'Error al eliminar.';
      });
    }
    q('mgmt-comp-doc-file') && (q('mgmt-comp-doc-file').value = '');

    // Moodle section
    q('mgmt-moodle-badge').innerHTML = o.moodle_enrolled
      ? '<span class="badge-active">Inscrito</span>'
      : '<span class="badge-inactive">No inscrito</span>';
    q('mgmt-provision-btn-wrap').style.display = (o.status === 'paid' && !o.moodle_enrolled) ? '' : 'none';
    const provBtn = q('mgmt-provision'); provBtn.disabled = false; provBtn.textContent = 'Dar acceso al curso';
    q('mgmt-unenroll-btn-wrap').style.display = o.moodle_enrolled ? '' : 'none';
    const unenBtn = q('mgmt-unenroll'); unenBtn.disabled = false; unenBtn.textContent = '🚫 Desmatricular';
    q('mgmt-moodle-status').textContent = '';

    // Notas
    q('mgmt-notes').value = o.notes || '';
    q('mgmt-notes-status').textContent = '';

    q('ac-manage-modal').classList.remove('hidden');
  }

  async function mgmtApiCall(path, body) {
    return apiFetch(path, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
  }

  async function mgmtRefresh() {
    const id = _managedOrderId;
    await reloadOrdersAndStudents();
    if (id) openManageModal(id);
  }

  async function uploadMgmtVoucher(file) {
    const id = _managedOrderId;
    const statusEl = q('mgmt-voucher-status');
    if (file.size > 10 * 1024 * 1024) { statusEl.textContent = 'Archivo demasiado grande (máx 10 MB).'; return; }
    statusEl.textContent = 'Subiendo archivo…';
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await apiFetch(`/api/admin/orders/${id}/voucher-upload`, { method: 'POST', body: fd });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        statusEl.textContent = `Error: ${err.error || res.status}`;
        return;
      }
      const { voucher_url } = await res.json();
      const o = _ordersCache.find(x => x.id === id);
      if (o) o.voucher_url = voucher_url;
      statusEl.textContent = '✓ Constancia guardada.';
      setTimeout(() => mgmtRefresh(), 1000);
    } catch (err) {
      statusEl.textContent = `Error: ${err.message}`;
    }
  }

  async function uploadMgmtComprobante(file) {
    const id = _managedOrderId;
    const statusEl = q('mgmt-comp-status');
    if (file.size > 10 * 1024 * 1024) { statusEl.textContent = 'Archivo demasiado grande (máx 10 MB).'; return; }
    statusEl.textContent = 'Subiendo archivo…';
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await apiFetch(`/api/admin/orders/${id}/comprobante-upload`, { method: 'POST', body: fd });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        statusEl.textContent = `Error: ${err.error || res.status}`;
        return;
      }
      statusEl.textContent = '✓ Documento guardado.';
      setTimeout(() => mgmtRefresh(), 1000);
    } catch (err) {
      statusEl.textContent = `Error: ${err.message}`;
    }
  }

  async function uploadMgmtXml(file) {
    const id = _managedOrderId;
    const statusEl = q('mgmt-xml-status');
    if (file.size > 5 * 1024 * 1024) { statusEl.textContent = 'Archivo demasiado grande (máx 5 MB).'; return; }
    if (!file.name.toLowerCase().endsWith('.xml')) { statusEl.textContent = 'Solo se permiten archivos .xml'; return; }
    statusEl.textContent = 'Subiendo XML…';
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await apiFetch(`/api/admin/orders/${id}/xml-upload`, { method: 'POST', body: fd });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        statusEl.textContent = `Error: ${err.error || res.status}`;
        return;
      }
      statusEl.textContent = '✓ XML guardado.';
      setTimeout(() => mgmtRefresh(), 1000);
    } catch (err) {
      statusEl.textContent = `Error: ${err.message}`;
    }
  }

  function bindAcademiaEvents() {
    if (acEventsBound) return;
    acEventsBound = true;

    bindOnce('ac-add-cat-btn', acAddCourseCategory);
    const _catLabelEl = q('ac-new-cat-label');
    const _catSlugEl = q('ac-new-cat-slug');
    if (_catLabelEl && _catSlugEl && !_catLabelEl.dataset.slugBound) {
      _catLabelEl.dataset.slugBound = '1';
      _catLabelEl.addEventListener('input', function() { _catSlugEl.value = acSlugify(_catLabelEl.value); });
    }
    bindOnce('ac-new-btn', () => acOpenForm(null));
    bindOnce('ac-form-cancel', acCloseForm);
    bindOnce('ac-save-btn', acSaveCourse);
    bindOnce('ac-create-in-moodle', async () => {
      const courseId = q('ac-id')?.value;
      if (!courseId) return;
      const btn = q('ac-create-in-moodle');
      const status = q('ac-create-moodle-status');
      btn.disabled = true;
      if (status) status.textContent = 'Creando en Moodle…';
      const res = await apiFetch(`/api/admin/courses/${courseId}/moodle`, { method: 'POST' });
      const d = await res.json().catch(() => ({}));
      if (res.ok) {
        q('ac-moodle-course-id').value = d.moodle_course_id;
        btn.style.display = 'none';
        if (status) status.textContent = `✓ Creado en Moodle (ID: ${d.moodle_course_id})`;
        loadCoursesAdmin();
      } else {
        if (status) status.textContent = `Error: ${d.error || 'No se pudo crear'}`;
        btn.disabled = false;
      }
    });


    // Dynamic list "+" buttons for course fields
    bindOnce('ac-add-learn',      () => acDynListAdd('ac-learn-list'));
    bindOnce('ac-add-include',    () => acDynListAdd('ac-includes-list'));
    bindOnce('ac-add-audience',   () => acDynListAdd('ac-audience-list'));
    bindOnce('ac-add-instructor', () => {
      const container = q('ac-instructors-list');
      if (container) container.appendChild(acMakeInstructorRow({}));
    });

    // ── Gestionar orden modal ───────────────────────────────────────────────
    bindOnce('ac-manage-close', () => q('ac-manage-modal').classList.add('hidden'));

    // Confirm pay / save operation number
    bindOnce('mgmt-confirm-pay', async () => {
      const id = _managedOrderId;
      const o = _ordersCache.find(x => x.id === id);
      const isPaid = o?.status === 'paid';
      const opnum = (q('mgmt-pay-opnum').value || '').trim();
      const statusEl = q('mgmt-pay-status');
      statusEl.textContent = 'Guardando…';
      const body = isPaid ? {} : { status: 'paid', payment_method: 'manual' };
      if (opnum) body.operation_number = opnum;
      const res = await mgmtApiCall(`/api/admin/orders/${id}`, body);
      if (res.ok) {
        statusEl.textContent = isPaid ? '✓ N° de operación guardado.' : '✓ Pago confirmado.';
        await mgmtRefresh();
      } else statusEl.textContent = 'Error al guardar.';
    });

    // Save operation number (also used above - separate "Guardar N° op" button for paid orders)
    bindOnce('mgmt-save-opnum', async () => {
      const id = _managedOrderId;
      const opnum = (q('mgmt-pay-opnum').value || '').trim();
      const statusEl = q('mgmt-pay-status');
      statusEl.textContent = 'Guardando…';
      const res = await mgmtApiCall(`/api/admin/orders/${id}`, { operation_number: opnum });
      if (res.ok) { statusEl.textContent = '✓ Guardado.'; await mgmtRefresh(); }
      else statusEl.textContent = 'Error al guardar.';
    });

    // Voucher upload in modal
    {
      const dropzone = q('mgmt-voucher-dropzone');
      const fileInput = q('mgmt-voucher-file');
      const browse = q('mgmt-voucher-browse');
      if (dropzone && fileInput) {
        browse?.addEventListener('click', e => { e.stopPropagation(); fileInput.click(); });
        dropzone.addEventListener('click', () => fileInput.click());
        dropzone.addEventListener('dragover', e => { e.preventDefault(); dropzone.classList.add('dragover'); });
        dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
        dropzone.addEventListener('drop', e => {
          e.preventDefault(); dropzone.classList.remove('dragover');
          const f = e.dataTransfer.files[0]; if (f) uploadMgmtVoucher(f);
        });
        fileInput.addEventListener('change', () => { if (fileInput.files[0]) uploadMgmtVoucher(fileInput.files[0]); });
      }
    }

    // Comprobante document upload
    {
      const dropzone = q('mgmt-comp-doc-dropzone');
      const fileInput = q('mgmt-comp-doc-file');
      const browse = q('mgmt-comp-doc-browse');
      if (dropzone && fileInput) {
        browse?.addEventListener('click', e => { e.stopPropagation(); fileInput.click(); });
        dropzone.addEventListener('click', () => fileInput.click());
        dropzone.addEventListener('dragover', e => { e.preventDefault(); dropzone.classList.add('dragover'); });
        dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
        dropzone.addEventListener('drop', e => {
          e.preventDefault(); dropzone.classList.remove('dragover');
          const f = e.dataTransfer.files[0]; if (f) uploadMgmtComprobante(f);
        });
        fileInput.addEventListener('change', () => { if (fileInput.files[0]) uploadMgmtComprobante(fileInput.files[0]); });
      }
    }

    // XML SUNAT upload
    {
      const dropzone = q('mgmt-xml-dropzone');
      const fileInput = q('mgmt-xml-file');
      const browse = q('mgmt-xml-browse');
      if (dropzone && fileInput) {
        browse?.addEventListener('click', e => { e.stopPropagation(); fileInput.click(); });
        dropzone.addEventListener('click', () => fileInput.click());
        dropzone.addEventListener('dragover', e => { e.preventDefault(); dropzone.classList.add('dragover'); });
        dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
        dropzone.addEventListener('drop', e => {
          e.preventDefault(); dropzone.classList.remove('dragover');
          const f = e.dataTransfer.files[0]; if (f) uploadMgmtXml(f);
        });
        fileInput.addEventListener('change', () => { if (fileInput.files[0]) uploadMgmtXml(fileInput.files[0]); });
      }
    }

    // Enviar XML + PDF al alumno
    bindOnce('mgmt-send-xml-pdf', async () => {
      const id = _managedOrderId;
      const o = _ordersCache.find(x => x.id === id);
      const statusEl = q('mgmt-xml-status');
      const btn = q('mgmt-send-xml-pdf');
      btn.disabled = true; btn.textContent = 'Enviando…';
      statusEl.textContent = '';
      try {
        const res = await apiFetch(`/api/admin/orders/${id}/send-xml-pdf`, { method: 'POST' });
        const data = await res.json().catch(() => ({}));
        if (res.ok) {
          statusEl.textContent = `✓ ${data.message || 'Enviado correctamente.'}`;
          btn.textContent = '✓ Enviado';
        } else {
          statusEl.textContent = `Error: ${data.error || res.status}`;
          btn.disabled = false; btn.textContent = '📧 Enviar XML + PDF al alumno';
        }
      } catch (err) {
        statusEl.textContent = `Error: ${err.message}`;
        btn.disabled = false; btn.textContent = '📧 Enviar XML + PDF al alumno';
      }
    });

    // Request voucher email
    bindOnce('mgmt-req-voucher', async () => {
      const id = _managedOrderId;
      const o = _ordersCache.find(x => x.id === id);
      if (!(await confirmDialog(`¿Enviar correo a ${o?.student_email} solicitando la constancia de pago?`, { confirmLabel: 'Enviar correo', danger: false }))) return;
      const btn = q('mgmt-req-voucher');
      btn.disabled = true; btn.textContent = 'Enviando…';
      const res = await apiFetch(`/api/admin/orders/${id}/request_voucher`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (res.ok) { btn.textContent = '✓ Correo enviado'; }
      else { toast(data.error || 'Error al enviar correo.', "error"); btn.disabled = false; btn.textContent = '📩 Solicitar al alumno'; }
    });

    // Save comprobante number
    bindOnce('mgmt-save-comp', async () => {
      const id = _managedOrderId;
      const num = (q('mgmt-comp-number').value || '').trim();
      const statusEl = q('mgmt-comp-status');
      if (!num) { statusEl.textContent = 'Ingresa el N° de comprobante.'; return; }
      statusEl.textContent = 'Guardando…';
      const res = await mgmtApiCall(`/api/admin/orders/${id}`, { comprobante_number: num });
      if (res.ok) { statusEl.textContent = '✓ Guardado.'; await mgmtRefresh(); }
      else statusEl.textContent = 'Error al guardar.';
    });

    // Send Moodle credentials
    bindOnce('mgmt-provision', async () => {
      const id = _managedOrderId;
      const o = _ordersCache.find(x => x.id === id);
      if (!(await confirmDialog(`¿Enviar credenciales Moodle a ${o?.student_name} (${o?.student_email})?\n\nEsto enviará el correo de bienvenida.`, { confirmLabel: 'Enviar credenciales', danger: false }))) return;
      const btn = q('mgmt-provision');
      btn.disabled = true; btn.textContent = 'Enviando…';
      const res = await apiFetch(`/api/admin/orders/${id}/provision`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        q('mgmt-moodle-status').textContent = '✓ Procesando matrícula…';
        btn.textContent = '✓ Enviado';
        setTimeout(() => mgmtRefresh(), 2000);
      } else {
        toast(data.error || 'Error al enviar credenciales.', "error");
        btn.disabled = false; btn.textContent = '📧 Enviar credenciales';
      }
    });

    // Unenroll from Moodle
    bindOnce('mgmt-unenroll', async () => {
      const id = _managedOrderId;
      const o = _ordersCache.find(x => x.id === id);
      if (!(await confirmDialog(`¿Desmatricular a ${o?.student_name} del curso en Moodle?\n\nEsto revocará su acceso al curso.`, { confirmLabel: 'Desmatricular' }))) return;
      const btn = q('mgmt-unenroll');
      btn.disabled = true; btn.textContent = 'Desmatriculando…';
      const res = await apiFetch(`/api/admin/orders/${id}/unenroll`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (res.ok) { q('mgmt-moodle-status').textContent = '✓ Desmatriculado.'; await mgmtRefresh(); }
      else { toast(data.error || 'Error al desmatricular.', "error"); btn.disabled = false; btn.textContent = '🚫 Desmatricular'; }
    });

    // Save notes
    bindOnce('mgmt-save-notes', async () => {
      const id = _managedOrderId;
      const notes = (q('mgmt-notes').value || '').trim();
      const statusEl = q('mgmt-notes-status');
      statusEl.textContent = 'Guardando…';
      const res = await mgmtApiCall(`/api/admin/orders/${id}`, { notes });
      if (res.ok) { statusEl.textContent = '✓ Guardado.'; await mgmtRefresh(); }
      else statusEl.textContent = 'Error al guardar.';
    });

    // Close modal on overlay click
    q('ac-manage-modal')?.addEventListener('click', e => {
      if (e.target === q('ac-manage-modal')) q('ac-manage-modal').classList.add('hidden');
    });
    bindOnce('ac-add-module', () => {
      const list = q('ac-modules-list');
      const mi = list.querySelectorAll('.ac-module-block').length;
      const tmp = document.createElement('div');
      tmp.innerHTML = acModuleHtml({ title: '', duration: '', lessons: [] }, mi);
      list.appendChild(tmp.firstElementChild);
    });

    // auto-slug from title
    const titleInput = q('ac-title');
    if (titleInput) {
      titleInput.addEventListener('input', () => {
        if (!acEditId) q('ac-slug').value = acSlugify(titleInput.value);
      });
    }

    // Module list event delegation (set up once, works for all dynamic content)
    const modList = q('ac-modules-list');
    if (modList) {
      modList.addEventListener('change', (ev) => {
        const sel = ev.target.closest('.ac-lesson-type');
        if (!sel) return;
        const row = sel.closest('.ac-lesson-row');
        const durInput = row?.querySelector('.ac-lesson-dur');
        const titleInput = row?.querySelector('.ac-lesson-title');
        if (!durInput) return;
        const isBullet = sel.value === 'bullet';
        durInput.style.display = isBullet ? 'none' : '';
        if (titleInput) titleInput.placeholder = isBullet ? 'Texto del punto' : 'Título de la lección';
      });
      modList.addEventListener('click', (ev) => {
        if (ev.target.closest('.ac-del-module')) {
          ev.target.closest('.ac-module-block').remove();
          acRenumberModules();
        } else if (ev.target.closest('.ac-del-lesson')) {
          ev.target.closest('.ac-lesson-row').remove();
        } else if (ev.target.closest('.ac-add-lesson')) {
          const block = ev.target.closest('.ac-module-block');
          const container = block.querySelector('.ac-lessons-list');
          const li = container.querySelectorAll('.ac-lesson-row').length;
          const tmp = document.createElement('div');
          tmp.innerHTML = `<div class="ac-lesson-row"><input type="text" class="ac-lesson-title" placeholder="Lección ${li+1}"><input type="text" class="ac-lesson-dur" placeholder="12:30" style="width:80px"><select class="ac-lesson-type form-select" style="width:90px">${acLessonTypeOptions('video')}</select><button type="button" class="secondary small-btn danger ac-del-lesson">✕</button></div>`;
          container.appendChild(tmp.firstElementChild);
        }
      });
    }
  }

  function bindOnce(id, fn) {
    const el = q(id);
    if (el && !el.dataset.bound) { el.dataset.bound = '1'; el.addEventListener('click', fn); }
  }

  function escHtml(str) {
    return String(str ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  // endregion Academia

  async function loadPublicationsAdmin() {
    const status = q("status-publications");
    if (status) status.textContent = "Cargando publicaciones...";
    try {
      const [catsRes, pubsRes, heroRes] = await Promise.all([apiFetch("/api/categories"), apiFetch("/api/publications?all=1"), apiFetch("/config/page/publicaciones")]);
      const cats = catsRes.ok ? await catsRes.json() : [];
      const pubs = pubsRes.ok ? await pubsRes.json() : [];
      const heroData = heroRes.ok ? await heroRes.json() : {};
      categoriesCache = cats || [];
      pubsCache = pubs || [];
      pubsFiltered = pubsCache.slice();
      pubsPage = 1;
      publicationsHeroData = heroData || {};
      publicationsHeroSlides = (heroData && heroData.hero) || [];
      const catFilter = q("pub-filter-category");
      if (catFilter) {
        catFilter.innerHTML = `<option value="">Todas las categorías</option>${categoriesCache.map((c) => `<option value="${c.id}">${safe(c.name)}</option>`).join("")}`;
      }
      renderCategoriesAdmin();
      applyPubFilters();
      renderPubHeroForm();
      if (status) status.textContent = pubsCache.length ? `${pubsCache.length} publicaciones` : "Sin publicaciones";
    } catch (err) {
      console.error("Error cargando publicaciones admin", err);
      if (status) status.textContent = "Error al cargar publicaciones";
    }
  }

  async function openPublicationForm(pub) {
    currentPubEditing = pub && pub.id ? pub.id : null;
    setText("pub-edit-title", pub?.id ? "Editar publicación" : "Nueva publicación");
    const panel = q("pub-edit-panel");
    const setValSafe = (id, v) => {
      const el = q(id);
      if (el) el.value = v || "";
    };
    setValSafe("pub-form-title", pub?.title || "");
    setValSafe("pub-form-slug", pub?.slug || "");
    const slugInput = q("pub-form-slug");
    if (slugInput) {
      slugInput.readOnly = true;
      slugInput.dataset.auto = pub?.id ? "0" : "1";
    }
    const contentEditor = q("pub-content-editor");
    if (contentEditor) contentEditor.innerHTML = "";
    setValSafe("pub-form-content", pub?.content_html || "");
    setValSafe("pub-form-date", pub?.published_at || "");
    setValSafe("pub-form-author", pub?.author || "");
    setImgPicker("pub-hero-image", pub?.hero_image_url || "");
    const catSel = q("pub-form-category");
    if (catSel) {
      catSel.innerHTML = categoriesCache.map((c) => `<option value="${c.id}">${safe(c.name)}</option>`).join("");
      catSel.value = pub?.category_id || "";
    }
    const activeSel = q("pub-form-active");
    if (activeSel) activeSel.value = pub?.active ? "1" : "0";
    panel.classList.remove("hidden");
    window.scrollTo(0, 0);
    setText("status-pub-edit", "Cargando editor…"); // la primera vez descarga el editor de texto
    publicationEditorReady = setupPublicationEditor(pub?.content_html || "");
    await publicationEditorReady;
    setText("status-pub-edit", "");
    clearDirty();
  }

  function closePublicationForm() {
    currentPubEditing = null;
    destroyPublicationEditor();
    q("pub-edit-panel")?.classList.add("hidden");
    setText("status-pub-edit", "");
    clearDirty();
  }

  async function savePublicationForm() {
    const status = q("status-pub-edit");
    if (status) status.textContent = "Guardando...";
    if (publicationEditorReady) await publicationEditorReady;
    const content_html = publicationEditor
      ? normalizePublicationHtmlForStorage(publicationEditor.getHTML().trim())
      : q("pub-form-content")?.value.trim();
    const slugInput = q("pub-form-slug");
    const rawTitle = q("pub-form-title")?.value.trim();
    const currentSlug = slugInput?.value.trim();
    const computedSlug = slugify(rawTitle);
    const payload = {
      title: rawTitle,
      slug: currentSlug || computedSlug,
      content_html,
      category_id: q("pub-form-category")?.value,
      published_at: q("pub-form-date")?.value || null,
      active: q("pub-form-active")?.value === "1" ? 1 : 0,
      author: q("pub-form-author")?.value.trim(),
      hero_image_url: q("pub-hero-image")?.value.trim(),
    };
    if (slugInput && (!currentPubEditing || slugInput.dataset.auto === "1")) {
      slugInput.value = payload.slug;
    }
    if (!payload.title) {
      if (status) status.textContent = "Título requerido";
      return;
    }
    if (!payload.category_id) {
      if (status) status.textContent = "Categoría requerida";
      return;
    }
    try {
      if (currentPubEditing) {
        const res = await apiFetch(`/api/publications/${currentPubEditing}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.error || "Error al actualizar");
        }
      } else {
        const res = await apiFetch("/api/publications", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.error || "Error al crear");
        }
      }
      if (status) status.textContent = "";
      toast("Publicación guardada");
      await loadPublicationsAdmin();
      closePublicationForm();
    } catch (err) {
      console.error("Error guardando publicación", err);
      if (status) status.textContent = err.message || "Error al guardar";
    }
  }

  // categories admin actions
  q('add-category-btn')?.addEventListener('click', async () => {
    const name = getVal('new-category-name');
    if (!name) return;
    const res = await apiFetch('/api/categories', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) });
    if (!res.ok) return toast('No se pudo crear la categoría', 'error');
    q('new-category-name').value = '';
      await loadPublicationsAdmin();
    });

  function renderCategoriesAdmin() {
    const wrap = q("categories-list");
    if (!wrap) return;
    wrap.innerHTML = "";
    if (!categoriesCache.length) {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td colspan="3" class="muted">No hay categorías creadas.</td>`;
      wrap.appendChild(tr);
      return;
    }
    categoriesCache.forEach((c) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${safe(c.name)}</td>
        <td>${safe(c.posts || 0)}</td>
        <td><button type="button" class="danger small-btn" data-action="delete-category" data-id="${safe(c.id)}">Eliminar</button></td>
      `;
      wrap.appendChild(tr);
    });
  }

  function renderPubHeroForm() {
    const cont = q("pub-hero-slides");
    if (!cont) return;
    cont.innerHTML = "";
    const slides = publicationsHeroSlides && publicationsHeroSlides.length ? publicationsHeroSlides : [{}];
    slides.forEach((h, idx) => {
      cont.insertAdjacentHTML("beforeend", heroCard(h, idx));
    });
    setText("status-pub-hero", "");
  }

  async function savePubHero() {
    const status = q("status-pub-hero");
    if (status) status.textContent = "Guardando...";
    const heroSlides = serializeCards("#pub-hero-slides .hero-card");
    const payload = {
      hero: heroSlides,
      story: publicationsHeroData?.story || {},
      about: publicationsHeroData?.about || {},
      team: publicationsHeroData?.team || [],
      team_meta: publicationsHeroData?.team_meta || {},
      services: publicationsHeroData?.services || [],
      services_meta: publicationsHeroData?.services_meta || {},
    };
    try {
      const res = await apiFetch("/config/page/publicaciones", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error("Error al guardar");
      if (status) status.textContent = "Hero guardado";
      publicationsHeroSlides = heroSlides;
      await loadPublicationsAdmin();
    } catch (err) {
      console.error("Error guardando hero publicaciones", err);
      if (status) status.textContent = "Error al guardar hero";
    }
  }



  function renderSubscriptions(list) {
    const tbody = q("subs-body");
    if (!tbody) return;
    tbody.innerHTML = "";
    const total = list.length;
    const totalPages = Math.max(1, Math.ceil(total / subsPageSize));
    if (subsPage > totalPages) subsPage = totalPages;
    const start = (subsPage - 1) * subsPageSize;
    const pageItems = list.slice(start, start + subsPageSize);

    pageItems.forEach((sub) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${safe(sub.email)}</td>
        <td>${safe(sub.created_at)}</td>
        <td><button class="danger small-btn" data-action="delete-sub" data-id="${safe(sub.id)}">Eliminar</button></td>
      `;
      tbody.appendChild(tr);
    });

    const info = q("subs-page-info");
    if (info) info.textContent = `Página ${subsPage} de ${totalPages}`;
    const prev = q("subs-prev");
    const next = q("subs-next");
    if (prev) prev.disabled = subsPage <= 1;
    if (next) next.disabled = subsPage >= totalPages;
  }

  function applySubsFilters(resetPage = false) {
    if (resetPage) subsPage = 1;
    const term = (q("subs-filter-email")?.value || "").toLowerCase().trim();
    const start = q("subs-filter-start")?.value;
    const end = q("subs-filter-end")?.value;
    subsFiltered = subsCache.filter((sub) => {
      const emailOk = !term || (sub.email || "").toLowerCase().includes(term);
      let dateOk = true;
      if (start) {
        dateOk = dateOk && new Date(sub.created_at) >= new Date(start);
      }
      if (end) {
        const endDate = new Date(end);
        endDate.setDate(endDate.getDate() + 1);
        dateOk = dateOk && new Date(sub.created_at) < endDate;
      }
      return emailOk && dateOk;
    });
    renderSubscriptions(subsFiltered);
    const status = q("status-subs");
    if (status) status.textContent = subsFiltered.length ? `${subsFiltered.length} suscriptores` : "Sin suscriptores";
  }

  function changeSubsPage(delta) {
    const totalPages = Math.max(1, Math.ceil(subsFiltered.length / subsPageSize));
    subsPage = Math.min(totalPages, Math.max(1, subsPage + delta));
    renderSubscriptions(subsFiltered);
  }

  async function deleteSubscription(id) {
    if (!(await confirmDialog("¿Eliminar este correo de la lista?"))) return;
    const status = q("status-subs");
    status.textContent = "Eliminando...";
    const res = await apiFetch(`/subscriptions/${id}`, { method: "DELETE" });
    if (!res.ok) {
      status.textContent = "Error al eliminar";
      return;
    }
    await loadSubscriptions();
    status.textContent = "Eliminado";
  }
    async function exportSubscriptions() {
      const status = q("status-subs");
      status.textContent = "Exportando...";
      try {
        const data = subsFiltered.length ? subsFiltered : subsCache;
      const rows = [["email", "created_at"], ...data.map((s) => [s.email, s.created_at])];
      const csv = rows.map((r) => r.map((c) => `"${String(c || "").replace(/"/g, '""')}"`).join(",")).join("\n");
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "suscriptores.csv";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      status.textContent = "Exportado";
    } catch (err) {
      console.error("Error exportando suscriptores", err);
        status.textContent = "Error al exportar";
      }
    }

    function truncateText(text, limit = 160) {
      const s = (text || "").trim();
      if (s.length <= limit) return s;
      return s.slice(0, limit) + "...";
    }

    async function loadContactMessages() {
      const status = q("status-contact");
      if (status) status.textContent = "Cargando...";
      try {
        const res = await apiFetch("/api/contact?limit=500");
        if (!res.ok) {
          if (status) status.textContent = "Error al cargar mensajes";
          return;
        }
        contactCache = (await res.json()) || [];
        contactPage = 1;
        applyContactFilters(true);
        if (status) status.textContent = contactCache.length ? `${contactCache.length} mensajes` : "Sin mensajes";
      } catch (err) {
        console.error("Error cargando mensajes", err);
        if (status) status.textContent = "Error al cargar mensajes";
      }
    }

    function renderContactMessages(list) {
      const tbody = q("contact-body");
      if (!tbody) return;
      tbody.innerHTML = "";
      const total = list.length;
      const totalPages = Math.max(1, Math.ceil(total / contactPageSize));
      if (contactPage > totalPages) contactPage = totalPages;
      const start = (contactPage - 1) * contactPageSize;
      const pageItems = list.slice(start, start + contactPageSize);

      pageItems.forEach((msg) => {
        const created = msg.created_at ? new Date(msg.created_at) : null;
        const createdText = created && !Number.isNaN(created.getTime())
          ? created.toLocaleString("es-ES", { dateStyle: "medium", timeStyle: "short" })
          : "";
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td>${safe(msg.name)}</td>
          <td>${safe(msg.email)}</td>
          <td>${safe(msg.subject || "")}</td>
          <td class="message">${safe(truncateText(msg.message))}</td>
          <td>${safe(createdText)}</td>
          <td><div class="row-actions"><button type="button" class="secondary small-btn" data-action="contact-view" data-id="${safe(msg.id)}">Ver</button>
          <button type="button" class="danger small-btn" data-action="contact-delete" data-id="${safe(msg.id)}">Eliminar</button></div></td>
        `;
        tbody.appendChild(tr);
      });

      const info = q("contact-page-info");
      if (info) info.textContent = `Página ${contactPage} de ${totalPages}`;
      const prev = q("contact-prev");
      const next = q("contact-next");
      if (prev) prev.disabled = contactPage <= 1;
      if (next) next.disabled = contactPage >= totalPages;
    }

    function applyContactFilters(resetPage = false) {
      if (resetPage) contactPage = 1;
      const term = getVal("contact-filter-text").toLowerCase();
      const start = q("contact-filter-start")?.value;
      const end = q("contact-filter-end")?.value;
      contactFiltered = contactCache.filter((msg) => {
        const textOk = [msg.name, msg.email, msg.subject].join(" ").toLowerCase().includes(term);
        let dateOk = true;
        if (start) {
          const startDate = new Date(`${start}T00:00:00Z`);
          dateOk = dateOk && new Date(msg.created_at) >= startDate;
        }
        if (end) {
          const endDate = new Date(`${end}T23:59:59Z`);
          dateOk = dateOk && new Date(msg.created_at) <= endDate;
        }
        return textOk && dateOk;
      });
      renderContactMessages(contactFiltered);
      const status = q("status-contact");
      if (status) status.textContent = contactFiltered.length ? `${contactFiltered.length} mensajes` : "Sin mensajes";
    }

    function changeContactPage(delta) {
      const totalPages = Math.max(1, Math.ceil(contactFiltered.length / contactPageSize));
      contactPage = Math.min(totalPages, Math.max(1, contactPage + delta));
      renderContactMessages(contactFiltered);
    }

    async function exportContactMessages() {
      const status = q("status-contact");
      if (status) status.textContent = "Exportando...";
      try {
        const data = contactFiltered.length ? contactFiltered : contactCache;
        const rows = [
          ["name", "email", "phone", "subject", "message", "created_at", "status"],
          ...data.map((m) => [m.name, m.email, m.phone, m.subject, m.message, m.created_at, m.status]),
        ];
        const csv = rows.map((r) => r.map((c) => `"${String(c || "").replace(/"/g, '""')}"`).join(",")).join("\n");
        const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "mensajes-contacto.csv";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        if (status) status.textContent = "Exportado";
      } catch (err) {
        console.error("Error exportando mensajes", err);
        if (status) status.textContent = "Error al exportar";
      }
    }

  function resetAdminForm() {
    currentAdminUserId = null;
    q("admin-user-panel").classList.add("hidden");
    clearDirty();
  }

  const adminName = (u) => `${u.nombres || ""} ${u.apellidos || ""}`.replace(/ \.$/, "").trim() || u.username;
  const ADMIN_ROLES = { super: "Súper", editor: "Editor" };

  function renderAdminUsers() {
    q("admin-user-table").innerHTML = adminUsers.map((u) => `
      <tr>
        <td><strong>${escHtml(adminName(u))}</strong><br><span class="small muted">${escHtml(u.username)}</span></td>
        <td>${ADMIN_ROLES[u.role] || escHtml(u.role)}</td>
        <td>${Number(u.active) ? '<span class="badge-active">Activo</span>' : '<span class="badge-inactive">Desactivado</span>'}${u.tiene_clave ? "" : '<br><span class="small muted">Falta crear su contraseña</span>'}</td>
        <td class="nowrap">${u.ultimo_ingreso_at ? u.ultimo_ingreso_at.slice(0, 10).split("-").reverse().join("/") : "Nunca"}</td>
        <td><div class="row-actions">
          <button type="button" class="secondary small-btn" data-action="admin-edit" data-id="${u.id}">Editar</button>
          <button type="button" class="danger small-btn" data-action="admin-delete" data-id="${u.id}">Quitar acceso</button>
        </div></td>
      </tr>`).join("");
  }

  async function loadAdminUsers() {
    const status = q("admin-user-status");
    if (status) status.textContent = "Cargando usuarios...";
    try {
      const res = await apiFetch("/auth/admins");
      const data = await res.json().catch(() => []);
      if (!res.ok) {
        if (status) status.textContent = data.error || "No autorizado";
        adminUsers = [];
        renderAdminUsers();
        return;
      }
      adminUsers = Array.isArray(data) ? data : [];
      renderAdminUsers();
      if (status) status.textContent = adminUsers.length ? `${adminUsers.length} usuarios` : "Sin usuarios";
    } catch (err) {
      console.error("Error cargando usuarios admin", err);
      if (status) status.textContent = "Error al cargar usuarios";
    }
  }

  function openAdminUserForm(user) {
    currentAdminUserId = user?.id || null;
    setText("admin-user-title", user?.id ? adminName(user) : "Dar acceso al panel");
    q("admin-user-panel").classList.remove("hidden");
    q("admin-user-username").value = user?.username || "";
    q("admin-user-username").readOnly = !!user?.id;
    document.querySelectorAll("[data-new-user]").forEach((el) => { el.hidden = !!user?.id; });
    q("admin-user-nombres").value = q("admin-user-apellidos").value = "";
    q("admin-user-role").value = user?.role || "editor";
    q("admin-user-active").value = !user?.id || user.active ? "1" : "0";
    q("admin-user-active").closest(".field").hidden = !user?.id;
  }

  async function saveAdminUser() {
    const button = q("admin-user-save");
    const role = q("admin-user-role").value;
    const body = currentAdminUserId ? { role, active: q("admin-user-active").value === "1" }
      : { email: getVal("admin-user-username"), nombres: getVal("admin-user-nombres"), apellidos: getVal("admin-user-apellidos"), role };
    button.disabled = true;
    try {
      const res = await apiFetch(`/auth/admins${currentAdminUserId ? `/${currentAdminUserId}` : ""}`, {
        method: currentAdminUserId ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "No autorizado");
      if (currentAdminUserId) toast("Guardado");
      else toast(data.enviado ? "Tiene acceso y ya le avisamos por correo" : "Tiene acceso, pero el correo no salió. Avísale tú.", data.enviado ? "ok" : "error");
      resetAdminForm();
      await loadAdminUsers();
    } catch (err) {
      toast(err.message, "error");
    }
    button.disabled = false;
  }

  function setActive(section) {
    document.querySelectorAll(".sidebar [data-page]").forEach((btn) => {
      const active = btn.dataset.page === section;
      btn.classList.toggle("active", active);
      if (active) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
  }

  function openContactModal(message) {
    const modal = q("contact-modal");
    const meta = q("contact-modal-meta");
    const body = q("contact-modal-message");
    if (!modal || !meta || !body) return;
    const parts = [];
    if (message.name) parts.push(message.name);
    if (message.email) parts.push(`<${message.email}>`);
    if (message.phone) parts.push(message.phone);
    if (message.subject) parts.push(`• ${message.subject}`);
    meta.textContent = parts.join(" ");
    body.textContent = message.message || "";
    modal.classList.remove("hidden");
    modal.setAttribute("aria-hidden", "false");
  }

  function closeContactModal() {
    const modal = q("contact-modal");
    if (!modal) return;
    modal.classList.add("hidden");
    modal.setAttribute("aria-hidden", "true");
  }

  // --- Publicaciones admin UI helpers
  function publicationCard(post = {}) {
    const val = (f) => safe(post[f]);
    const uid = post.id ? `pub-${post.id}` : `pub-${Date.now()}`;
    // include current category id as data attribute so initialization can select the right option
    const activeVal = post.active === 0 || post.active === false ? "0" : "1";
    return `
      <div class="card pub-card" data-id="${post.id || ""}" data-uid="${uid}" data-cat="${val("category_id")}">
        <div class="row between">
          <div class="small" style="display:flex; flex-direction:column; gap:4px;">
            <label class="small" style="margin:0;">Estado</label>
            <select data-field="active" aria-label="Estado publicación">
              <option value="1" ${activeVal === "1" ? "selected" : ""}>Activa</option>
              <option value="0" ${activeVal === "0" ? "selected" : ""}>Inactiva</option>
            </select>
          </div>
          <div>
            <button type="button" class="small-btn" data-action="edit-pub">Editar</button>
            <button type="button" class="danger small-btn" data-action="delete-pub">Eliminar</button>
          </div>
        </div>
        <label>Título</label><input data-field="title" value="${val("title")}" placeholder="${val("title")}">
        <label>Slug</label><input data-field="slug" value="${val("slug")}" placeholder="${val("slug")}">

        <label>Extracto</label>
        <div class="rich-editor pub-excerpt-editor">
          <div class="editor-toolbar" id="excerpt-toolbar-${uid}">
            <button type="button" data-cmd="undo">Deshacer</button>
            <button type="button" data-cmd="redo">Rehacer</button>
            <button type="button" data-cmd="bold"><strong>B</strong></button>
            <button type="button" data-cmd="italic"><em>I</em></button>
            <button type="button" data-cmd="underline"><u>U</u></button>
            <button type="button" data-cmd="styleTitle">Titulo</button>
            <button type="button" data-cmd="styleSubtitle">Subtitulo</button>
            <select class="editor-block-select" data-cmd="formatBlock">
              <option value="">Bloque</option>
              <option value="P">Parrafo</option>
              <option value="H2">H2</option>
              <option value="H3">H3</option>
              <option value="H4">H4</option>
            </select>
            <select class="font-size-select" data-cmd="fontSizePx">
              <option value="">Tamano</option>
              <option value="10">10 px</option>
              <option value="11">11 px</option>
              <option value="12">12 px</option>
              <option value="14">14 px</option>
              <option value="16">16 px</option>
              <option value="18">18 px</option>
              <option value="20">20 px</option>
              <option value="24">24 px</option>
              <option value="28">28 px</option>
              <option value="32">32 px</option>
            </select>
            <select class="editor-palette-select" data-cmd="textColor">
              <option value="">Color texto</option>
              <option value="#0b3b91">Azul marca</option>
              <option value="#b07d2f">Dorado marca</option>
              <option value="#233656">Azul oscuro</option>
              <option value="#4b5563">Gris</option>
              <option value="#111111">Negro</option>
            </select>
            <select class="editor-palette-select" data-cmd="textBackgroundColor">
              <option value="">Resaltado</option>
              <option value="#fff4bf">Amarillo suave</option>
              <option value="#dbeafe">Azul suave</option>
              <option value="#dcfce7">Verde suave</option>
              <option value="#fee2e2">Rojo suave</option>
              <option value="#f3e8ff">Lila suave</option>
            </select>
            <button type="button" data-cmd="insertUnorderedList">Lista</button>
            <button type="button" data-cmd="insertOrderedList">1. Lista</button>
            <button type="button" data-cmd="blockquote">Cita</button>
            <button type="button" data-cmd="insertHorizontalRule">Linea</button>
            <button type="button" data-cmd="createLink">Enlace</button>
            <button type="button" data-cmd="unlink">Quitar enlace</button>
            <button type="button" data-cmd="textAlignLeft">Alinear izq</button>
            <button type="button" data-cmd="textAlignCenter">Centrar</button>
            <button type="button" data-cmd="textAlignRight">Alinear der</button>
            <button type="button" data-cmd="insertTable">Tabla</button>
            <button type="button" data-cmd="removeFormat">Limpiar</button>
          </div>
          <div id="excerpt-editor-${uid}" class="editor-surface" contenteditable="true" data-editor-field="excerpt">${post.excerpt || ''}</div>
        </div>

        <label>Contenido (HTML)</label>
        <div class="rich-editor pub-content-editor">
          <div class="editor-toolbar" id="content-toolbar-${uid}">
            <button type="button" data-cmd="undo">Deshacer</button>
            <button type="button" data-cmd="redo">Rehacer</button>
            <button type="button" data-cmd="bold"><strong>B</strong></button>
            <button type="button" data-cmd="italic"><em>I</em></button>
            <button type="button" data-cmd="underline"><u>U</u></button>
            <button type="button" data-cmd="styleTitle">Titulo</button>
            <button type="button" data-cmd="styleSubtitle">Subtitulo</button>
            <select class="editor-block-select" data-cmd="formatBlock">
              <option value="">Bloque</option>
              <option value="P">Parrafo</option>
              <option value="H2">H2</option>
              <option value="H3">H3</option>
              <option value="H4">H4</option>
            </select>
            <select class="font-size-select" data-cmd="fontSizePx">
              <option value="">Tamano</option>
              <option value="10">10 px</option>
              <option value="11">11 px</option>
              <option value="12">12 px</option>
              <option value="14">14 px</option>
              <option value="16">16 px</option>
              <option value="18">18 px</option>
              <option value="20">20 px</option>
              <option value="24">24 px</option>
              <option value="28">28 px</option>
              <option value="32">32 px</option>
            </select>
            <select class="editor-palette-select" data-cmd="textColor">
              <option value="">Color texto</option>
              <option value="#0b3b91">Azul marca</option>
              <option value="#b07d2f">Dorado marca</option>
              <option value="#233656">Azul oscuro</option>
              <option value="#4b5563">Gris</option>
              <option value="#111111">Negro</option>
            </select>
            <select class="editor-palette-select" data-cmd="textBackgroundColor">
              <option value="">Resaltado</option>
              <option value="#fff4bf">Amarillo suave</option>
              <option value="#dbeafe">Azul suave</option>
              <option value="#dcfce7">Verde suave</option>
              <option value="#fee2e2">Rojo suave</option>
              <option value="#f3e8ff">Lila suave</option>
            </select>
            <button type="button" data-cmd="insertUnorderedList">Lista</button>
            <button type="button" data-cmd="insertOrderedList">1. Lista</button>
            <button type="button" data-cmd="blockquote">Cita</button>
            <button type="button" data-cmd="insertHorizontalRule">Linea</button>
            <button type="button" data-cmd="createLink">Enlace</button>
            <button type="button" data-cmd="unlink">Quitar enlace</button>
            <button type="button" data-cmd="insertImage">Imagen</button>
            <button type="button" data-cmd="textAlignLeft">Alinear izq</button>
            <button type="button" data-cmd="textAlignCenter">Centrar</button>
            <button type="button" data-cmd="textAlignRight">Alinear der</button>
            <button type="button" data-cmd="wrapSquare">Ajuste cuadrado</button>
            <button type="button" data-cmd="wrapBlock">Ajuste arriba/abajo</button>
            <button type="button" data-cmd="insertTable">Tabla</button>
            <button type="button" data-cmd="removeFormat">Limpiar</button>
          </div>
          <div id="content-editor-${uid}" class="editor-surface" contenteditable="true" data-editor-field="content_html">${post.content_html || ''}</div>
        </div>

        <label>Categoría</label>
        <select data-field="category_id" class="pub-category-select">
          <option value="">(Sin categoría)</option>
        </select>
        <label>Fecha de publicación</label>
        <div class="row">
          <input type="date" data-field="published_at" value="${val("published_at") || ''}" placeholder="${val("published_at") || ''}" aria-label="Fecha de publicación">
        </div>
        ${val("published_at") ? '<small class="muted">Fecha guardada en DB: <span class="saved-pub-date" data-date="' + val("published_at") + '">' + val("published_at") + '</span></small>' : '<small class="muted">Dejar vacío para asignar la fecha actual al guardar</small>'}
      </div>
    `;
  }

  // ── Secciones del panel ─────────────────────────────────────────────────
  // save: muestra el botón "Guardar cambios" de la barra superior. view: página pública.

  const homeEditor = createHomeEditor({ apiFetch, setImgPicker, pages: HERO_PAGES });
  const catalogEditor = createCatalogEditor({ apiFetch });

  const students = createStudentsSection({ apiFetch, escHtml, openOrders: showStudentDetail });
  students.init();
  const profile = createProfileSection({ apiFetch, escHtml, richDescription, setupRichEditor, editorHtml: serializeEditorContent });
  profile.init();
  const billing = createBillingSections({ apiFetch, escHtml });
  billing.init();
  const goTo = (key) => navigateToSection(key);
  const expenses = createExpensesSection({ apiFetch, escHtml });
  expenses.init();
  const banks = createBanksSection({ apiFetch, escHtml });
  banks.init();
  const accounting = createAccountingSection({ apiFetch, escHtml, goTo });
  accounting.init();

  // Abre cualquier registro desde el buscador o desde Salud: primero su sección y luego su ventana
  async function openRecord(r) {
    const [section, open] = {
      alumno: ["alumnos", () => students.open(r.id)], pedido: ["cobranzas", () => billing.openOrder(r.id)], gasto: ["gastos", () => expenses.open(r.id)],
      banco: ["bancos", () => banks.open(r.cuenta_id, r.mes)], comprobante: ["comprobantes", () => billing.findDoc(r.titulo)],
    }[r.tipo];
    try {
      await goTo(section);
      if (currentSection === section) await open();
    } catch (err) { toast(err.message, "error"); }
  }
  const health = createHealthSection({ apiFetch, escHtml, goTo, abrir: openRecord });
  health.init();
  createSearch({ apiFetch, escHtml, abrir: openRecord, puedeAbrir: () => q("admin-auth").getAttribute("aria-hidden") !== "false" }).init(q("finder-open"));
  const todo = createTodoSection({
    apiFetch, escHtml, goTo: (key) => navigateToSection(key),
    openStudent: (id) => students.open(id), openOrder: (id) => billing.openOrder(id), openExpense: (id) => expenses.open(id),
  });
  todo.init();

  const SECTIONS = {
    inicio: { el: "inicio-section", title: "Pendientes", desc: "El dinero de hoy y lo que espera tu atención.", load: todo.load },
    home: { el: "home-section", title: "Portada", desc: "Textos y fotos de la página de inicio.", view: "index.html", load: homeEditor.load, save: homeEditor.save },
    catalogo: { el: "catalogo-section", title: "Página de cursos", desc: "Encabezado, cifras y testimonios del catálogo.", view: "academia.html", load: catalogEditor.load, save: catalogEditor.save },
    nosotros: { el: "page-section", page: "nosotros", title: "Nosotros", desc: "Historia y equipo.", view: "nosotros.html", load: () => loadPage("nosotros"), save: savePage },
    servicios: { el: "page-section", page: "servicios", title: "Servicios", desc: "Servicios que ofrece la firma.", view: "servicios.html", load: () => loadPage("servicios"), save: savePage },
    publicaciones: { el: "publications-section", title: "Publicaciones", desc: "Artículos del blog y sus categorías.", view: "publicaciones.html", load: loadPublicationsAdmin },
    kdbweb: { el: "kdbweb-section", title: "KATWeb", desc: "Base legal: constitución, tratados, legislación, jurisprudencia y doctrina.", view: "kdbweb.html", load: loadKdbwebAdmin },
    legales: { el: "legales-section", title: "Textos legales", desc: "Términos, privacidad y cookies.", view: "terminos.html", load: () => loadLegalPage(currentLegalPage), save: saveLegalPage },
    cursos: { el: "cursos-section", title: "Cursos", desc: "Catálogo y categorías, sincronizados con Moodle.", view: "academia.html", load: loadCoursesSection },
    ordenes: { el: "ordenes-section", title: "Órdenes", desc: "Compras de cursos: pago, comprobante y matrícula.", load: loadOrdersSection },
    alumnos: { el: "alumnos-section", title: "Alumnos", desc: "Perfiles, acceso a la web y compras de cada persona.", load: loadOrdersSection },
    perfil: { el: "perfil-section", title: "Perfil del alumno", desc: "Lo que ve cada alumno en su perfil, en la web y en el Moodle.", view: "cuenta.html", load: profile.load, save: profile.save },
    cobranzas: { el: "cobranzas-section", title: "Cobranzas", desc: "Qué pagó y qué debe cada pedido.", load: billing.loadCobranzas },
    comprobantes: { el: "comprobantes-section", title: "Comprobantes", desc: "Boletas, facturas y notas de crédito.", load: billing.loadComprobantes },
    bancos: { el: "bancos-section", title: "Bancos", desc: "Estados de cuenta por mes y a qué corresponde cada movimiento.", load: banks.load },
    gastos: { el: "gastos-section", title: "Gastos", desc: "Qué se compró, con qué comprobante y si ya se pagó.", load: expenses.load },
    contabilidad: { el: "contabilidad-section", title: "Contabilidad", desc: "Cómo va el mes y qué falta para entregarlo al contador.", load: accounting.load },
    salud: { el: "salud-section", title: "Salud", desc: "Estado de la página, los datos y las comunicaciones.", load: health.load },
    pagos: { el: "pagos-section", title: "Medios de pago", desc: "Cómo pagan los alumnos.", load: loadPagosAdmin, save: savePagosAdmin },
    contacto: { el: "contact-section", title: "Contacto", desc: "Mensajes enviados desde el formulario del sitio.", load: loadContactMessages },
    subs: { el: "subs-section", title: "Suscriptores", desc: "Correos registrados en el boletín.", load: loadSubscriptions },
    company: { el: "company-section", title: "Empresa y redes", desc: "Datos de contacto y enlaces que aparecen en todo el sitio.", view: "index.html", load: loadCompany, save: saveCompany },
    paginas: { el: "paginas-section", title: "Páginas visibles", desc: "Elige qué páginas pueden abrir los visitantes.", load: loadPageVisibility, save: savePageVisibility },
    usuarios: { el: "users-section", title: "Usuarios", desc: "Personas con acceso a este panel. Cada una entra con su misma cuenta de la web.", load: loadUsersSection },
  };

  async function loadCoursesSection() {
    acCloseForm();
    await loadCourseCategories();
    await renderCoursesAdmin();
    // Moodle tarda varios segundos: se trabaja con lo guardado mientras responde
    syncCoursesWithMoodle();
  }

  async function loadOrdersSection() {
    await Promise.all([loadPaymentConfigForOrders(), reloadOrdersAndStudents()]);
  }

  async function loadUsersSection() {
    resetAdminForm();
    await loadAdminUsers();
  }

  let isDirty = false;

  function setDirty(value) {
    isDirty = value;
    const canSave = !!SECTIONS[currentSection]?.save;
    q("dirty-flag").hidden = !value;
    q("section-discard").hidden = !(value && canSave);
    q("section-save").hidden = !canSave;
    q("section-save").disabled = !value;
  }

  const clearDirty = () => setDirty(false);

  const confirmLeave = async () =>
    !isDirty || confirmDialog("Tienes cambios sin guardar\nSi sales ahora se pierden.", { confirmLabel: "Salir sin guardar" });

  async function loadSection() {
    const key = currentSection;
    const main = q("main");
    main.setAttribute("aria-busy", "true");
    try {
      await SECTIONS[key].load();
    } catch (err) {
      console.error("Error cargando", key, err);
      toast(err.message || "No se pudo cargar la sección", "error");
    }
    if (key === currentSection) {
      main.removeAttribute("aria-busy");
      if (SECTIONS[key].save) clearDirty();
    }
  }

  async function saveSection() {
    const btn = q("section-save");
    btn.disabled = true;
    btn.textContent = "Guardando…";
    try {
      await SECTIONS[currentSection].save();
      toast("Cambios guardados");
      clearDirty();
    } catch (err) {
      console.error("Error guardando", currentSection, err);
      toast(err.message || "No se pudo guardar", "error");
      btn.disabled = false;
    }
    btn.textContent = "Guardar cambios";
  }

  function applySection(key) {
    const section = SECTIONS[key];
    currentSection = key;
    currentPage = section.page || null;
    setActive(key);
    Object.values(SECTIONS).forEach(({ el }) => q(el).classList.add("hidden"));
    q(section.el).classList.remove("hidden");
    q("pub-edit-panel").classList.add("hidden");
    q("kdbweb-edit-panel").classList.add("hidden");
    setText("section-title", section.title);
    setText("section-desc", section.desc);
    document.title = `${section.title} | Panel Akatdemy`;
    const view = q("section-view");
    view.hidden = !section.view;
    if (section.view) view.href = `../${section.view}`;
    clearDirty();
    window.scrollTo(0, 0);
    return loadSection();
  }

  async function navigateToSection(key) {
    if (!(await confirmLeave())) return;
    pushAdminState(key);
    await applySection(key);
  }

  // ── Pagos ──────────────────────────────────────────────────────────────────

  const payBankRowHtml = (bank) => `
    <div class="rep-item pay-bank-row" data-rep-item>
      <div class="rep-body"><div class="form-grid">
        <div class="field"><label>Banco</label><input type="text" class="pb-name" placeholder="BCP" value="${escHtml(bank.bank_name || '')}"></div>
        <div class="field"><label>Moneda</label><input type="text" class="pb-currency" placeholder="PEN" value="${escHtml(bank.currency || 'PEN')}"></div>
        <div class="field full"><label>Titular</label><input type="text" class="pb-holder" value="${escHtml(bank.holder || '')}"></div>
        <div class="field"><label>N° de cuenta</label><input type="text" class="pb-account" value="${escHtml(bank.account || '')}"></div>
        <div class="field"><label>CCI</label><input type="text" class="pb-cci" value="${escHtml(bank.cci || '')}"></div>
      </div></div>
      ${repTools()}
    </div>`;

  function payGetBanks() {
    return [...q('pay-banks-list').querySelectorAll('.pay-bank-row')].map((row) => {
      const val = (key) => row.querySelector(`.pb-${key}`).value.trim();
      return { bank_name: val('name'), currency: val('currency') || 'PEN', holder: val('holder'), account: val('account'), cci: val('cci') };
    });
  }

  async function loadPagosAdmin() {
    const res = await apiFetch('/api/payment-config');
    if (!res.ok) throw new Error('No se pudieron cargar los medios de pago');
    const data = await res.json();
    setVal('pay-yape-number', data.yape_number || '');
    setImgPicker('pay-yape-qr-url', data.yape_qr_url || '');
    setVal('pay-plin-number', data.plin_number || '');
    setImgPicker('pay-plin-qr-url', data.plin_qr_url || '');
    const banks = Array.isArray(data.bank_accounts) ? data.bank_accounts : [];
    q('pay-banks-list').innerHTML = banks.map(payBankRowHtml).join('');
    const setToggle = (id, labelId, val) => {
      const el = q(id); if (!el) return;
      el.checked = val !== false;
      const lbl = q(labelId); if (lbl) lbl.textContent = el.checked ? 'Habilitado' : 'Deshabilitado';
    };
    setToggle('pay-yape-enabled', 'pay-yape-enabled-label', data.yape_enabled);
    setToggle('pay-plin-enabled', 'pay-plin-enabled-label', data.plin_enabled);
    setToggle('pay-bank-enabled', 'pay-bank-enabled-label', data.bank_enabled);
    setToggle('pay-card-enabled', 'pay-card-enabled-label', data.card_enabled);
    setVal('pay-card-link', data.card_link || '');
    // Lo que de verdad ve quien compra, no solo lo que está encendido
    [['bank', 'transferencia'], ['yape', 'yape'], ['plin', 'plin'], ['card', 'tarjeta']].forEach(([id, clave]) => {
      const falta = data.faltan?.[clave];
      const el = q(`pay-${id}-state`);
      el.textContent = data.publicados?.includes(clave) ? 'Se ve en la página de pago.' : falta ? `Encendido, pero no se ve en la página de pago. ${falta}` : 'No se ve en la página de pago.';
      el.classList.toggle('is-missing', !!falta);
    });
  }

  async function savePagosAdmin() {
    const payload = {
      yape_number: (q('pay-yape-number')?.value || '').trim(),
      yape_qr_url: (q('pay-yape-qr-url')?.value || '').trim(),
      plin_number: (q('pay-plin-number')?.value || '').trim(),
      plin_qr_url: (q('pay-plin-qr-url')?.value || '').trim(),
      bank_accounts: payGetBanks(),
      yape_enabled: q('pay-yape-enabled')?.checked !== false,
      plin_enabled: q('pay-plin-enabled')?.checked !== false,
      bank_enabled: q('pay-bank-enabled')?.checked !== false,
      card_enabled: !!q('pay-card-enabled')?.checked,
      card_link: (q('pay-card-link')?.value || '').trim(),
    };
    const res = await apiFetch('/config/payment', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error('No se pudieron guardar los medios de pago');
    await loadPagosAdmin();
  }

  function setupRichEditor(toolbarId, editorId) {
    const toolbar = q(toolbarId);
    const editor = q(editorId);
    if (!toolbar || !editor) return;
    if (toolbar.dataset.bound === "1") return;
    toolbar.dataset.bound = "1";

    // Lazy-create hidden file input for image uploads
    if (!imagePickerEl) {
      imagePickerEl = document.createElement("input");
      imagePickerEl.type = "file";
      imagePickerEl.accept = "image/*";
      imagePickerEl.style.display = "none";
      document.body.appendChild(imagePickerEl);
    }

    const ensureLinkTargets = () => {
      editor.querySelectorAll("a").forEach((a) => {
        a.target = "_blank";
        a.rel = "noopener noreferrer";
      });
    };
    linkEnsurers[editorId] = ensureLinkTargets;

    toolbar.addEventListener("click", (ev) => {
      if (ev.target.closest("button[data-cmd]")) ev.preventDefault();
      const btn = ev.target.closest("button[data-cmd]");
      if (!btn) return;
      const cmd = btn.dataset.cmd;
      if (cmd === "createLink") {
        const selection = document.getSelection();
        const anchor = selection?.anchorNode ? selection.anchorNode.parentElement.closest("a") : null;
        const currentHref = anchor?.getAttribute("href") || "https://";
        const url = prompt("Dirección del enlace:", currentHref);
        if (!url) return;
        document.execCommand(cmd, false, url);
        ensureLinkTargets();
        editor.focus();
        return;
      }

      if (cmd === "insertImage") {
        openMediaModalForEditor(editor);
        return;
      }

      if (cmd === "wrapSquare" || cmd === "wrapBlock") {
        const img = requireImage(editor);
        if (!img) return;
        const wrap = makeResizable(img);
        const alignClass =
          ["img-align-left", "img-align-center", "img-align-right"].find((cls) => wrap.classList.contains(cls) || img.classList.contains(cls)) ||
          getAlignmentFromBlock(wrap);
        wrap.classList.remove("img-wrap-square", "img-wrap-block", "img-align-left", "img-align-center", "img-align-right");
        img.classList.remove("img-wrap-square", "img-wrap-block", "img-align-left", "img-align-center", "img-align-right");
        if (cmd === "wrapSquare") {
          wrap.classList.add("img-wrap-square");
          img.classList.add("img-wrap-square");
          if (alignClass) {
            wrap.classList.add(alignClass);
            img.classList.add(alignClass);
          }
        } else {
          wrap.classList.add("img-wrap-block");
          img.classList.add("img-wrap-block");
        }
        editor.focus();
        return;
      }

      if (cmd === "alignLeft" || cmd === "alignCenter" || cmd === "alignRight") {
        const img = requireImage(editor);
        if (!img) return;
        const target = makeResizable(img);
        img.classList.remove("img-align-left", "img-align-center", "img-align-right");
        target.classList.remove("img-align-left", "img-align-center", "img-align-right");
        if (cmd === "alignLeft") { img.classList.add("img-align-left"); target.classList.add("img-align-left"); }
        if (cmd === "alignCenter") { img.classList.add("img-align-center"); target.classList.add("img-align-center"); }
        if (cmd === "alignRight") { img.classList.add("img-align-right"); target.classList.add("img-align-right"); }
        document.execCommand("justify" + cmd.replace("align", ""), false, null);
        editor.focus();
        return;
      }
      if (cmd === "textAlignLeft" || cmd === "textAlignCenter" || cmd === "textAlignRight" || cmd === "textAlignJustify") {
        const map = {
          textAlignLeft: "justifyLeft",
          textAlignCenter: "justifyCenter",
          textAlignRight: "justifyRight",
          textAlignJustify: "justifyFull",
        };
        const img = getSelectedOrAnchoredImage(editor);
        if (img && cmd !== "textAlignJustify") {
          const wrap = makeResizable(img);
          const clsMap = {
            textAlignLeft: "img-align-left",
            textAlignCenter: "img-align-center",
            textAlignRight: "img-align-right",
          };
          const alignCls = clsMap[cmd];
          wrap.classList.remove("img-align-left", "img-align-center", "img-align-right");
          img.classList.remove("img-align-left", "img-align-center", "img-align-right");
          wrap.classList.add(alignCls);
          img.classList.add(alignCls);
          editor.focus();
          return;
        }
        const justifyCmd = map[cmd];
        editor.focus();
        const sel = window.getSelection();
        const anchorInEditor = sel && sel.rangeCount > 0 && editor.contains(sel.anchorNode);
        if (!anchorInEditor) {
          const range = document.createRange();
          range.selectNodeContents(editor);
          range.collapse(false);
          sel.removeAllRanges();
          sel.addRange(range);
        }
        document.execCommand(justifyCmd, false, null);
        return;
      }

      if (cmd === "formatBlock") {
        const block = (btn.dataset.value || "P").toUpperCase();
        document.execCommand(cmd, false, block);
        editor.focus();
        ensureLinkTargets();
        return;
      }

      if (cmd === "blockquote") {
        document.execCommand("formatBlock", false, "BLOCKQUOTE");
        editor.focus();
        ensureLinkTargets();
        return;
      }

      if (cmd === "insertHorizontalRule") {
        document.execCommand("insertHorizontalRule", false, null);
        editor.focus();
        ensureLinkTargets();
        return;
      }

      if (cmd === "insertTable") {
        insertTableAtSelection(editor);
        ensureLinkTargets();
        return;
      }

      if (cmd === "styleTitle" || cmd === "styleSubtitle") {
        const className = cmd === "styleTitle" ? "text-title" : "text-subtitle";
        applyTextClass(editor, className);
        ensureLinkTargets();
        return;
      }

      if (cmd === "fontSizePx") {
        const raw = btn.dataset.value;
        if (!raw) return;
        applyFontSize(editor, raw);
        ensureLinkTargets();
        return;
      }

      // other toolbar commands: unlink, removeFormat, simple exec
      if (cmd === "unlink") {
        document.execCommand("unlink", false, null);
        editor.focus();
        ensureLinkTargets();
        return;
      }

      if (cmd === "removeFormat") {
        document.execCommand(cmd, false, null);
        editor.focus();
        ensureLinkTargets();
        return;
      }

      if (cmd === "undo" || cmd === "redo") {
        document.execCommand(cmd, false, null);
        editor.focus();
        ensureLinkTargets();
        return;
      }

      // fallback: execute command
      document.execCommand(cmd, false, null);
      editor.focus();
      ensureLinkTargets();
    });

    // keep links target attributes in sync on input
    editor.addEventListener("input", () => {
      ensureLinkTargets();
      ensureResizableImages(editor);
    });
    toolbar.addEventListener("change", (ev) => {
      const control = ev.target.closest("select[data-cmd], input[data-cmd]");
      if (!control) return;
      const cmd = control.dataset.cmd;
      if (cmd === "fontSizePx") {
        const size = control.value;
        if (!size) return;
        applyFontSize(editor, size);
        ensureLinkTargets();
        control.value = "";
        return;
      }
      if (cmd === "formatBlock") {
        const block = control.value;
        if (!block) return;
        document.execCommand("formatBlock", false, block.toUpperCase());
        ensureLinkTargets();
        control.value = "";
        editor.focus();
        return;
      }
      if (cmd === "textColor") {
        applyTextColor(editor, control.value);
        ensureLinkTargets();
        control.value = "";
        return;
      }
      if (cmd === "textBackgroundColor") {
        applyTextHighlight(editor, control.value);
        ensureLinkTargets();
        control.value = "";
      }
    });
    editor.addEventListener("keydown", (ev) => {
      if (ev.key !== "Backspace" && ev.key !== "Delete") return;
      const img = getSelectedOrAnchoredImage(editor);
      if (!img) return;
      ev.preventDefault();
      removeImageNode(img, editor);
    });
    editor.addEventListener("click", (ev) => {
      const img = ev.target.closest("img");
      const wrap = ev.target.closest(".img-resizable");
      const picked = img || wrap?.querySelector("img");
      if (picked) {
        selectImage(picked, editor);
      } else {
        selectImage(null, editor);
      }
    });
    editor.addEventListener("mousedown", (ev) => {
      const img = ev.target.closest("img") || ev.target.closest(".img-resizable")?.querySelector("img");
      if (!img) return;
      // select the image wrapper to make dragging/alignment easier
      const wrap = img.closest(".img-resizable");
      if (wrap) {
        selectImage(img, editor);
        const range = document.createRange();
        range.selectNode(wrap);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
      }
    });
    enableImageDrag(editor);
  }

  async function loadTiptapModules() {
    if (window.__KDB_TIPTAP__) return window.__KDB_TIPTAP__;
    const [
      core,
      starterKitMod,
      underlineMod,
      linkMod,
      textStyleMod,
      colorMod,
      highlightMod,
      textAlignMod,
      imageMod,
      tableMod,
      tableRowMod,
      tableHeaderMod,
      tableCellMod,
    ] = await Promise.all([
      import("https://esm.sh/@tiptap/core@2.26.1"),
      import("https://esm.sh/@tiptap/starter-kit@2.26.1"),
      import("https://esm.sh/@tiptap/extension-underline@2.26.1"),
      import("https://esm.sh/@tiptap/extension-link@2.26.1"),
      import("https://esm.sh/@tiptap/extension-text-style@2.26.1"),
      import("https://esm.sh/@tiptap/extension-color@2.26.1"),
      import("https://esm.sh/@tiptap/extension-highlight@2.26.1"),
      import("https://esm.sh/@tiptap/extension-text-align@2.26.1"),
      import("https://esm.sh/@tiptap/extension-image@2.26.1"),
      import("https://esm.sh/@tiptap/extension-table@2.26.1"),
      import("https://esm.sh/@tiptap/extension-table-row@2.26.1"),
      import("https://esm.sh/@tiptap/extension-table-header@2.26.1"),
      import("https://esm.sh/@tiptap/extension-table-cell@2.26.1"),
    ]);
    window.__KDB_TIPTAP__ = {
      Editor: core.Editor,
      StarterKit: starterKitMod.default,
      Underline: underlineMod.default,
      Link: linkMod.default,
      TextStyle: textStyleMod.default,
      Color: colorMod.default,
      Highlight: highlightMod.default,
      TextAlign: textAlignMod.default,
      Image: imageMod.default,
      Table: tableMod.default,
      TableRow: tableRowMod.default,
      TableHeader: tableHeaderMod.default,
      TableCell: tableCellMod.default,
      FontSize: core.Extension.create({
        name: "fontSize",
        addGlobalAttributes() {
          return [{
            types: ["textStyle"],
            attributes: {
              fontSize: {
                default: null,
                parseHTML: element => element.style.fontSize || null,
                renderHTML: attributes => attributes.fontSize ? { style: `font-size: ${attributes.fontSize}` } : {},
              },
            },
          }];
        },
        addCommands() {
          return {
            setFontSize: fontSize => ({ chain }) => chain().setMark("textStyle", { fontSize }).run(),
            unsetFontSize: () => ({ chain }) => chain().setMark("textStyle", { fontSize: null }).removeEmptyTextStyle().run(),
          };
        },
      }),
    };
    return window.__KDB_TIPTAP__;
  }

  function destroyPublicationEditor() {
    if (!publicationEditor) return;
    publicationEditor.destroy();
    publicationEditor = null;
    publicationEditorReady = null;
    publicationEditorSelection = null;
  }

  function preparePublicationHtmlForEditor(html) {
    if (!html) return "";
    const temp = document.createElement("div");
    temp.innerHTML = html;
    const textClassToHex = Object.fromEntries(Object.entries(PUBLICATION_TEXT_COLORS).map(([hex, cls]) => [cls, hex]));
    const highlightClassToHex = Object.fromEntries(Object.entries(PUBLICATION_HIGHLIGHTS).map(([hex, cls]) => [cls, hex]));
    temp.querySelectorAll("span").forEach((span) => {
      const colorClass = [...span.classList].find((cls) => textClassToHex[cls]);
      if (colorClass && !span.style.color) {
        span.style.color = textClassToHex[colorClass];
      }
    });
    temp.querySelectorAll("mark").forEach((mark) => {
      const highlightClass = [...mark.classList].find((cls) => highlightClassToHex[cls]);
      const color = mark.getAttribute("data-color") || (highlightClass ? highlightClassToHex[highlightClass] : "");
      if (color && !mark.style.backgroundColor) {
        mark.style.backgroundColor = color;
      }
      if (color && !mark.getAttribute("data-color")) {
        mark.setAttribute("data-color", color);
      }
    });
    return temp.innerHTML;
  }

  function normalizePublicationHtmlForStorage(html) {
    if (!html) return "";
    const temp = document.createElement("div");
    temp.innerHTML = html;
    const textLookup = PUBLICATION_TEXT_COLOR_LOOKUP();
    const highlightLookup = PUBLICATION_HIGHLIGHT_LOOKUP();
    temp.querySelectorAll("span[style], span[class]").forEach((span) => {
      const resolved = resolveCssColor(span.style.color || span.getAttribute("data-color") || "");
      const hit = textLookup[resolved] || textLookup[(span.style.color || "").toLowerCase()];
      Object.values(PUBLICATION_TEXT_COLORS).forEach((cls) => span.classList.remove(cls));
      if (hit) {
        span.classList.add(hit.cls);
        span.setAttribute("data-color", hit.hex);
      } else {
        span.removeAttribute("data-color");
      }
      span.style.removeProperty("color");
      if (!span.getAttribute("style")?.trim()) span.removeAttribute("style");
    });
    temp.querySelectorAll("mark").forEach((mark) => {
      const resolved = resolveCssColor(mark.style.backgroundColor || mark.getAttribute("data-color") || "");
      const hit = highlightLookup[resolved] || highlightLookup[(mark.style.backgroundColor || "").toLowerCase()];
      Object.values(PUBLICATION_HIGHLIGHTS).forEach((cls) => mark.classList.remove(cls));
      if (hit) {
        mark.classList.add(hit.cls);
        mark.setAttribute("data-color", hit.hex);
      } else {
        mark.removeAttribute("data-color");
      }
      mark.style.removeProperty("background-color");
      if (!mark.getAttribute("style")?.trim()) mark.removeAttribute("style");
    });
    return temp.innerHTML;
  }



  function capturePublicationSelectionFromDOM() {
    if (!publicationEditor) return;
    const editorRoot = document.querySelector("#pub-content-editor .ProseMirror");
    const sel = window.getSelection();
    if (!editorRoot || !sel || sel.rangeCount === 0) return;
    const anchorNode = sel.anchorNode;
    const focusNode = sel.focusNode;
    if (!anchorNode || !focusNode) return;
    if (!editorRoot.contains(anchorNode) || !editorRoot.contains(focusNode)) return;
    try {
      const from = publicationEditor.view.posAtDOM(anchorNode, sel.anchorOffset);
      const to = publicationEditor.view.posAtDOM(focusNode, sel.focusOffset);
      publicationEditorSelection = {
        from: Math.min(from, to),
        to: Math.max(from, to),
      };
    } catch (_) {
      // ignore
    }
  }

  async function setupPublicationEditor(initialHtml) {
    const editorEl = q("pub-content-editor");
    const textarea = q("pub-form-content");
    const toolbar = q("pub-content-toolbar");
    if (!editorEl || !toolbar) return null;
    editorEl.removeAttribute("contenteditable");
    try {
      if (publicationEditor) {
        publicationEditor.commands.setContent(initialHtml || "", false);
        if (textarea) textarea.value = publicationEditor.getHTML();
        return publicationEditor;
      }
      const {
        Editor,
        StarterKit,
        Underline,
        Link,
        TextStyle,
        Color,
        Highlight,
        TextAlign,
        Image,
        Table,
        TableRow,
        TableHeader,
        TableCell,
        FontSize,
      } = await loadTiptapModules();

      publicationEditor = new Editor({
        element: editorEl,
        extensions: [
          StarterKit.configure({ heading: { levels: [2, 3, 4] } }),
          Underline,
          Link.configure({ openOnClick: false }),
          TextStyle,
          FontSize,
          Color,
          Highlight.configure({ multicolor: true }),
          TextAlign.configure({ types: ["heading", "paragraph"] }),
          Image.configure({ HTMLAttributes: { class: "tiptap-image" } }),
          Table.configure({ resizable: true }),
          TableRow,
          TableHeader,
          TableCell,
        ],
        content: preparePublicationHtmlForEditor(initialHtml || ""),
      editorProps: {
        attributes: {
          class: "editor-surface tiptap-surface",
        },
      },
      onUpdate: ({ editor }) => {
        if (textarea) textarea.value = editor.getHTML();
      },
      onSelectionUpdate: ({ editor }) => {
        publicationEditorSelection = {
          from: editor.state.selection.from,
          to: editor.state.selection.to,
        };
      },
    });

    window.__pubEditor = publicationEditor;

    toolbar.addEventListener("mousedown", (ev) => {
      const target = ev.target.closest("[data-cmd]");
      if (!target) return;
      capturePublicationSelectionFromDOM();
      if (target.matches("button[data-cmd]")) {
        ev.preventDefault();
      }
    });

    toolbar.onclick = (ev) => {
      if (ev.target.closest("button[data-cmd]")) ev.preventDefault();
      const btn = ev.target.closest("button[data-cmd]");
      if (!btn || !publicationEditor) return;
      const cmd = btn.dataset.cmd;
      const value = btn.dataset.value;
      const chain = publicationEditor.chain().focus();
      if (publicationEditorSelection) {
        chain.setTextSelection(publicationEditorSelection);
      }

        if (cmd === "undo") return publicationEditor.commands.undo();
        if (cmd === "redo") return publicationEditor.commands.redo();
        if (cmd === "bold") return chain.toggleBold().run();
        if (cmd === "italic") return chain.toggleItalic().run();
        if (cmd === "underline") return chain.toggleUnderline().run();
        if (cmd === "insertUnorderedList") return chain.toggleBulletList().run();
        if (cmd === "insertOrderedList") return chain.toggleOrderedList().run();
        if (cmd === "blockquote") return chain.toggleBlockquote().run();
        if (cmd === "insertHorizontalRule") return chain.setHorizontalRule().run();
        if (cmd === "createLink") {
          const previous = publicationEditor.getAttributes("link").href || "https://";
          const href = prompt("Dirección del enlace:", previous);
          if (!href) return;
          return chain.extendMarkRange("link").setLink({ href, target: "_blank", rel: "noopener noreferrer" }).run();
        }
        if (cmd === "unlink") return chain.unsetLink().run();
        if (cmd === "insertImage") return openMediaModalForTiptap(publicationEditor);
        if (cmd === "textAlignLeft") return chain.setTextAlign("left").run();
        if (cmd === "textAlignCenter") return chain.setTextAlign("center").run();
        if (cmd === "textAlignRight") return chain.setTextAlign("right").run();
        if (cmd === "textAlignJustify") return chain.setTextAlign("justify").run();
        if (cmd === "insertTable") {
          const rows = Number.parseInt(prompt("Número de filas:", "3"), 10);
          const cols = Number.parseInt(prompt("Número de columnas:", "3"), 10);
          if (!Number.isFinite(rows) || !Number.isFinite(cols) || rows < 1 || cols < 1 || rows > 12 || cols > 8) return;
          return chain.insertTable({ rows, cols, withHeaderRow: true }).run();
        }
        if (cmd === "addRowAfter") return chain.addRowAfter().run();
        if (cmd === "addColumnAfter") return chain.addColumnAfter().run();
        if (cmd === "deleteRow") return chain.deleteRow().run();
        if (cmd === "deleteColumn") return chain.deleteColumn().run();
        if (cmd === "removeFormat") return chain.unsetAllMarks().clearNodes().run();
      if (cmd === "styleTitle") return chain.setHeading({ level: 2 }).run();
      if (cmd === "styleSubtitle") return chain.setHeading({ level: 3 }).run();
      if (cmd === "textColor" && value) return chain.setColor(value).run();
      if (cmd === "textBackgroundColor" && value) return chain.toggleHighlight({ color: value }).run();
    };

      toolbar.onchange = (ev) => {
        const control = ev.target.closest("select[data-cmd]");
        if (!control || !publicationEditor) return;
      const cmd = control.dataset.cmd;
      const value = control.value;
      if (!value) return;
      const chain = publicationEditor.chain().focus();
      if (publicationEditorSelection) {
        chain.setTextSelection(publicationEditorSelection);
      }
      if (cmd === "formatBlock") {
          if (value === "P") chain.setParagraph().run();
          if (value === "H2") chain.setHeading({ level: 2 }).run();
          if (value === "H3") chain.setHeading({ level: 3 }).run();
          if (value === "H4") chain.setHeading({ level: 4 }).run();
        }
        if (cmd === "fontSizePx") chain.setFontSize(`${value}px`).run();
        if (cmd === "textColor") chain.setColor(value).run();
        if (cmd === "textBackgroundColor") chain.toggleHighlight({ color: value }).run();
        control.value = "";
      };

      if (textarea) textarea.value = publicationEditor.getHTML();
      return publicationEditor;
    } catch (err) {
      console.error("TipTap failed, falling back to legacy editor", err);
      editorEl.innerHTML = initialHtml || "";
      setupRichEditor("pub-content-toolbar", "pub-content-editor");
      if (textarea) textarea.value = serializeEditorContent(editorEl);
      return null;
    }
  }

  // Publicaciones: eventos del UI
  document.addEventListener('change', (ev) => {
    const select = ev.target.closest('.hero-href-select');
    if (!select) return;
    const fieldName = select.dataset.hrefField;
    const card = select.closest('.field');
    if (!card || !fieldName) return;
    const input = card.querySelector(`input[data-field="${fieldName}"]`);
    if (!input) return;
    if (select.value === '__custom__') {
      input.style.display = '';
      input.value = '';
      input.focus();
    } else {
      input.style.display = 'none';
      input.value = select.value;
    }
  });

  document.addEventListener('click', async (ev) => {
    const actionTarget = ev.target.closest('[data-action]');
    if (!actionTarget) return;
    const action = actionTarget.dataset.action;
    if (action === 'contact-view') {
      const id = Number(actionTarget.dataset.id);
      const message = contactCache.find((m) => Number(m.id) === id);
      if (message) openContactModal(message);
      return;
    }
    if (action === 'contact-delete') {
      const id = Number(actionTarget.dataset.id);
      if (!id) return;
      if (!(await confirmDialog('¿Eliminar este mensaje?'))) return;
      const status = q("status-contact");
      if (status) status.textContent = "Eliminando...";
      apiFetch(`/api/contact/${id}`, { method: "DELETE" })
        .then((res) => {
          if (!res.ok) throw new Error("Error");
          contactCache = contactCache.filter((m) => Number(m.id) !== id);
          applyContactFilters(true);
          if (status) status.textContent = "Mensaje eliminado";
        })
        .catch(() => {
          if (status) status.textContent = "Error al eliminar";
        });
      return;
    }
    if (action === 'kdbweb-edit') {
      const slug = actionTarget.dataset.slug;
      const entry = kdbwebEntries.find((item) => item.slug === slug);
      if (entry) openKdbwebForm(entry);
      return;
    }
    if (action === 'kdbweb-toggle') {
      const slug = actionTarget.dataset.slug;
      if (!slug) return;
      if (kdbwebCollapsed.has(slug)) {
        kdbwebCollapsed.delete(slug);
      } else {
        kdbwebCollapsed.add(slug);
      }
      renderKdbwebTree();
      return;
    }
    if (action === 'pub-edit') {
      const id = Number(actionTarget.dataset.id);
      const pub = pubsCache.find((p) => Number(p.id) === id);
      openPublicationForm(pub || {});
      return;
    }
    if (action === 'pub-delete') {
      const id = Number(actionTarget.dataset.id);
      if (!(await confirmDialog('¿Eliminar esta publicación?\nEsta acción no se puede deshacer.'))) return;
      apiFetch(`/api/publications/${id}`, { method: 'DELETE' }).then(() => loadPublicationsAdmin()).catch(() => toast('Error al eliminar', "error"));
      return;
    }
    if (action === 'admin-edit') {
      const id = Number(actionTarget.dataset.id);
      const user = adminUsers.find((u) => Number(u.id) === id);
      if (user) openAdminUserForm(user);
      return;
    }
    if (action === 'admin-delete') {
      const id = Number(actionTarget.dataset.id);
      if (!id) return;
      if (!(await confirmDialog('Quitar el acceso al panel\nConserva su cuenta y sus cursos.', { confirmLabel: 'Quitar acceso' }))) return;
      apiFetch(`/auth/admins/${id}`, { method: 'DELETE' })
        .then(async (res) => {
          if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || 'No se pudo quitar');
          adminUsers = adminUsers.filter((u) => Number(u.id) !== id);
          renderAdminUsers();
        })
        .catch((err) => toast(err.message, "error"));
      return;
    }
    if (action === 'delete-category') {
      const id = actionTarget.dataset.id;
      const cat = categoriesCache.find((c) => String(c.id) === String(id));
      if (cat && Number(cat.posts) > 0) {
        toast(`No se puede eliminar. La categoria "${cat.name}" tiene ${cat.posts} publicacion(es). Cambia la categoria de esos posts antes de eliminar.`, "error");
        return;
      }
      if (!(await confirmDialog('¿Eliminar esta categoría?'))) return;
      apiFetch(`/api/categories/${id}`, { method: 'DELETE' }).then(() => loadPublicationsAdmin());
      return;
    }
  });

  const startAdmin = () => {
    if (adminInitialized) return;
    adminInitialized = true;
    init();
  };

  const checkAuth = async () => {
    try {
      const res = await apiFetch("/auth/me");
      if (!res.ok) return false;
      const data = await res.json();
      setCurrentAdminLabel(data.username ? data.username : "");
      return true;
    } catch (_) {
      return false;
    }
  };

  // Con la sesión de la web recién iniciada no hace falta otra contraseña
  const enterFromAccount = async () => {
    try {
      const res = await apiFetch("/auth/cuenta", { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (data.email) {
        q("admin-login-username").value = data.email;
        setText("admin-login-status", data.error);
      }
      if (!res.ok) return false;
      setAuthToken(data.token || "");
      setCurrentAdminLabel(data.admin?.username || "");
      return true;
    } catch (_) {
      return false;
    }
  };

  const bindAuthHandlers = () => {
    const loginForm = q("admin-login-form");
    const status = q("admin-login-status");
    if (loginForm && loginForm.dataset.bound !== "1") {
      loginForm.dataset.bound = "1";
      loginForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        if (status) status.textContent = "Ingresando...";
        const username = getVal("admin-login-username");
        const password = getVal("admin-login-password");
        try {
          const res = await apiFetch("/auth/login", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ username, password }),
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            if (status) status.textContent = data.error || "Usuario o contraseña incorrectos";
            return;
          }
          setAuthToken(data.token || "");
          setCurrentAdminLabel(data?.admin?.username ? data.admin.username : "");
          if (status) status.textContent = "";
          q("admin-login-password").value = "";
          showAuthOverlay(false);
          startAdmin();
        } catch (err) {
          if (status) status.textContent = "Error al ingresar";
        }
      });
    }
  };

  const bootstrapAuth = async () => {
    const ok = (await checkAuth()) || (await enterFromAccount());
    if (ok) {
      showAuthOverlay(false);
      startAdmin();
      return;
    }
    showAuthOverlay(true);
    bindAuthHandlers();
  };

  function init() {
    initUi();
    bindAcademiaEvents();
    const sidebarToggle = q("sidebar-toggle");
    const sidebarBackdrop = q("sidebar-backdrop");
    const sidebar = document.querySelector(".sidebar");
    const closeSidebar = () => document.body.classList.remove("sidebar-open");
    if (sidebarToggle) {
      sidebarToggle.addEventListener("click", () => {
        document.body.classList.toggle("sidebar-open");
      });
    }
    if (sidebarBackdrop) {
      sidebarBackdrop.addEventListener("click", closeSidebar);
    }
    if (sidebar) {
      sidebar.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-page]")) closeSidebar();
      });
    }

    const bind = (id, handler) => {
      const el = q(id);
      if (!el) {
        console.warn("Elemento no encontrado:", id);
        return;
      }
      el.addEventListener("click", handler);
    };

    bind("admin-logout", async () => {
      if (!(await confirmLeave())) return;
      clearDirty();
      try {
        await apiFetch("/auth/logout", { method: "POST" });
      } catch (_) {}
      setAuthToken("");
      setCurrentAdminLabel("");
      setText("admin-login-status", "");
      showAuthOverlay(true);
      bindAuthHandlers();
    });

    bind("admin-user-save", saveAdminUser);
    bind("admin-user-cancel", resetAdminForm);
    bind("admin-user-new", () => openAdminUserForm({}));

    bind("brochure-upload-btn", () => { const fi = q("c-brochure-file"); if (fi) fi.click(); });
    bind("brochure-clear-btn", async () => {
      if (!(await confirmDialog("¿Quitar el brochure?\nEl botón de descarga desaparecerá del pie.", { confirmLabel: "Quitar" }))) return;
      const res = await apiFetch("/api/brochure/delete", { method: "POST" });
      if (!res.ok) return toast("No se pudo quitar el brochure", "error");
      setText("c-brochure-display", "Sin archivo");
      toast("Brochure quitado");
    });
    q("c-brochure-file").addEventListener("change", async (ev) => {
      ev.stopPropagation(); // se publica al subirlo: no cuenta como cambio sin guardar
      const file = ev.target.files[0];
      if (!file) return;
      setText("c-brochure-display", "Subiendo…");
      const formData = new FormData();
      formData.append("file", file);
      const res = await apiFetch("/api/brochure/upload", { method: "POST", body: formData });
      setText("c-brochure-display", res.ok ? "brochure.pdf" : "Error al subir");
      toast(res.ok ? "Brochure publicado" : "No se pudo subir el PDF", res.ok ? "ok" : "error");
      ev.target.value = "";
    });
      setupRichEditor("about-toolbar", "about-content-editor");
      setupRichEditor("story-title-toolbar", "story-title-editor");
      setupRichEditor("story-toolbar", "story-content-editor");
      setupRichEditor("kw-const-right-toolbar", "kw-const-right-editor");
      setupRichEditor("kw-tratados-right-toolbar", "kw-tratados-right-editor");
      setupRichEditor("kw-leg-right-toolbar",     "kw-leg-right-editor");
    setupRichEditor("legal-content-toolbar", "legal-content-editor");
    const legalSelect = q("legal-page-select");
    legalSelect.addEventListener("change", async (ev) => {
      ev.stopPropagation();
      const next = legalSelect.value;
      legalSelect.value = currentLegalPage;
      if (!(await confirmLeave())) return;
      currentLegalPage = next;
      loadSection();
    });
    bind("add-pub-hero", () => {
      const cont = q("pub-hero-slides");
      if (!cont) return;
      cont.insertAdjacentHTML("beforeend", heroCard({}, cont.children.length));
    });
    bind("reload-pub-hero", renderPubHeroForm);
    bind("save-pub-hero", savePubHero);
    bind("add-kdbweb-hero", () => {
      const cont = q("kdbweb-hero-slides");
      if (!cont) return;
      cont.insertAdjacentHTML("beforeend", heroCard({}, cont.children.length));
    });
    bind("reload-kdbweb-hero", loadKdbwebHero);
    bind("save-kdbweb-hero", saveKdbwebHero);
    bind("add-hero", () => {
      const cont = q("hero-slides");
      cont.insertAdjacentHTML("beforeend", heroCard({}, cont.children.length));
    });
    bind("add-service", () => {
      const cont = q("services-cards");
      if (!cont) return;
      const svc = { _uid: `service-${Date.now()}` };
      cont.insertAdjacentHTML("beforeend", serviceCard(svc, cont.children.length));
      initServiceDescriptionEditors(cont);
    });
    bind("add-team", () => {
      const cont = q("team-cards");
      const m = { _uid: `member-${Date.now()}` };
      cont.insertAdjacentHTML("beforeend", teamCard(m, cont.children.length));
      initTeamDescriptionEditors(cont);
    });
    bind("refresh-subs", () => {
      loadSubscriptions();
    });
    bind("export-subs", () => {
      exportSubscriptions();
    });
    ["subs-filter-email", "subs-filter-start", "subs-filter-end"].forEach((id) => {
      const el = q(id);
      if (el) el.addEventListener("input", () => applySubsFilters(true));
    });
    bind("subs-filter-clear", () => {
      ["subs-filter-email", "subs-filter-start", "subs-filter-end"].forEach((id) => {
        const el = q(id);
        if (el) el.value = "";
      });
      applySubsFilters(true);
    });
    bind("subs-prev", () => changeSubsPage(-1));
    bind("subs-next", () => changeSubsPage(1));
    bind("refresh-contact", () => {
      loadContactMessages();
    });
    bind("export-contact", () => {
      exportContactMessages();
    });
    ["contact-filter-text", "contact-filter-start", "contact-filter-end"].forEach((id) => {
      const el = q(id);
      if (el) el.addEventListener("input", () => applyContactFilters(true));
      if (el && el.tagName === "SELECT") el.addEventListener("change", () => applyContactFilters(true));
    });
    bind("contact-filter-clear", () => {
      ["contact-filter-text", "contact-filter-start", "contact-filter-end"].forEach((id) => {
        const el = q(id);
        if (el) el.value = "";
      });
      applyContactFilters(true);
    });
    bind("contact-prev", () => changeContactPage(-1));
    bind("contact-next", () => changeContactPage(1));
    bind("contact-modal-close", closeContactModal);
    bind("contact-modal-backdrop", closeContactModal);
    bind("ac-student-modal-close", () => q("ac-student-modal")?.classList.add("hidden"));
    q("ac-student-modal")?.addEventListener("click", e => { if (e.target === q("ac-student-modal")) q("ac-student-modal").classList.add("hidden"); });

    // ── Nuevo alumno modal ────────────────────────────────────────────
    bind("ac-new-student-btn", async () => {
      const modal = q("ac-new-student-modal");
      if (!modal) return;
      // Populate course select if empty
      const sel = q("ns-course");
      if (sel && sel.options.length <= 1) {
        try {
          const cr = await apiFetch('/api/admin/courses');
          const courses = await cr.json().catch(() => []);
          courses.filter(c => c.moodle_course_id).forEach(c => {
            const opt = document.createElement('option');
            opt.value = c.id;
            opt.textContent = c.title;
            opt.dataset.price = c.price || '';
            sel.appendChild(opt);
          });
        } catch {}
      }
      apiFetch('/api/admin/personas').then((r) => (r.ok ? r.json() : [])).then((people) => {
        q("ns-people").innerHTML = people.map((p) => `<option value="${escHtml(p.email)}">${escHtml(`${p.nombres} ${p.apellidos}`.trim())}</option>`).join('');
      }).catch(() => {});
      // Reset form
      q("ac-new-student-form")?.reset();
      nsPerson = {};
      Object.keys(nsAuto).forEach((k) => delete nsAuto[k]);
      if (q("ns-status")) q("ns-status").textContent = '';
      if (q("ns-submit")) q("ns-submit").disabled = false;
      modal.classList.remove("hidden");
    });
    // Lo que ya tenemos se completa solo; nunca pisa lo escrito a mano
    const nsAuto = {};
    const nsFill = (id, value) => {
      const el = q(id);
      if (el.value && el.value !== nsAuto[id]) return;
      if (value || nsAuto[id]) el.value = nsAuto[id] = value || '';
    };
    const nsAsk = (body) => apiFetch('/api/admin/autocompletar', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
    let nsPerson = {};
    const nsTaxpayer = () => {
      const factura = q("ns-comp-type").value === 'factura';
      nsFill("ns-taxpayer-id", factura ? nsPerson.ruc : nsPerson.num_doc);
      nsFill("ns-taxpayer-name", factura ? nsPerson.razon_social : nsPerson.nombre);
    };
    q("ns-email").addEventListener("change", async () => {
      const email = q("ns-email").value.trim();
      const found = email ? await nsAsk({ email }) : {};
      if (email !== q("ns-email").value.trim()) return;
      nsPerson = found;
      nsFill("ns-name", nsPerson.nombre);
      if (nsPerson.ruc && nsPerson.tipo === 'factura') q("ns-comp-type").value = 'factura';
      nsTaxpayer();
    });
    q("ns-comp-type").addEventListener("change", nsTaxpayer);
    q("ns-course").addEventListener("change", () => nsFill("ns-amount", q("ns-course").selectedOptions[0]?.dataset.price));
    q("ns-taxpayer-id").addEventListener("change", async () => {
      const documento = q("ns-taxpayer-id").value.trim();
      if (/^(\d{8}|\d{11})$/.test(documento)) nsFill("ns-taxpayer-name", (await nsAsk({ documento })).nombre);
    });
    bind("ac-new-student-close", () => q("ac-new-student-modal")?.classList.add("hidden"));
    q("ac-new-student-modal")?.addEventListener("click", e => { if (e.target === q("ac-new-student-modal")) q("ac-new-student-modal").classList.add("hidden"); });
    q("ac-new-student-form")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const name = (document.getElementById("ns-name")?.value || "").trim();
      const email = (document.getElementById("ns-email")?.value || "").trim();
      const courseId = document.getElementById("ns-course")?.value;
      if (!name || !email || !courseId) { if (q("ns-status")) q("ns-status").textContent = "Completa los campos obligatorios."; return; }
      const btn = q("ns-submit");
      const status = q("ns-status");
      btn.disabled = true;
      status.textContent = "Creando orden…";
      const r = await apiFetch("/api/admin/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          course_id: parseInt(courseId),
          student_name: name,
          student_email: email,
          amount: parseFloat(document.getElementById("ns-amount")?.value || "0") || 0,
          payment_method: document.getElementById("ns-payment-method")?.value || "transferencia",
          comprobante_type: document.getElementById("ns-comp-type")?.value || "boleta",
          taxpayer_id: (document.getElementById("ns-taxpayer-id")?.value || "").trim() || null,
          taxpayer_name: (document.getElementById("ns-taxpayer-name")?.value || "").trim() || null,
          notes: (document.getElementById("ns-notes")?.value || "").trim() || null,
        }),
      });
      const order = await r.json().catch(() => ({}));
      if (r.ok && order.id) {
        q("ac-new-student-modal")?.classList.add("hidden");
        // Merge into cache and open manage modal
        const idx = _ordersCache.findIndex(c => c.id === order.id);
        if (idx >= 0) _ordersCache[idx] = order; else _ordersCache.push(order);
        await reloadOrdersAndStudents();
        openManageModal(order.id);
      } else {
        status.textContent = order.error || "Error al crear la orden.";
        btn.disabled = false;
      }
    });
    bind("media-modal-close", closeMediaModal);
    bind("media-modal-backdrop", closeMediaModal);
    bind("media-refresh", () => loadMediaLibrary());
    bind("media-back", async () => {
      if (!mediaNavHistory.length) return;
      mediaNavFuture.push(currentMediaPrefix);
      currentMediaPrefix = normalizePrefix(mediaNavHistory.pop());
      setSelectedMediaItem(null);
      await loadMediaLibrary();
    });
    bind("media-forward", async () => {
      if (!mediaNavFuture.length) return;
      mediaNavHistory.push(currentMediaPrefix);
      currentMediaPrefix = normalizePrefix(mediaNavFuture.pop());
      setSelectedMediaItem(null);
      await loadMediaLibrary();
    });
    bind("media-view-grid", () => {
      mediaViewMode = "grid";
      q("media-view-grid")?.classList.add("active");
      q("media-view-list")?.classList.remove("active");
      renderMediaBrowser();
    });
    bind("media-view-list", () => {
      mediaViewMode = "list";
      q("media-view-list")?.classList.add("active");
      q("media-view-grid")?.classList.remove("active");
      renderMediaBrowser();
    });
    bind("media-create-folder", async () => {
      const name = await promptDialog("Nombre de la nueva carpeta");
      if (!name) return;
      setMediaStatus("Creando carpeta...");
      apiFetch("/api/media/folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ folder_name: name, prefix: currentMediaPrefix }),
      })
        .then((res) => res.json().catch(() => ({})).then((data) => ({ res, data })))
        .then(({ res, data }) => {
          if (!res.ok) { setMediaStatus(data.error || "No se pudo crear la carpeta"); return; }
          currentMediaPrefix = normalizePrefix(data.prefix || currentMediaPrefix);
          setMediaStatus("Carpeta creada");
          loadMediaLibrary();
        })
        .catch(() => setMediaStatus("No se pudo crear la carpeta"));
    });
    bind("media-delete-folder", async () => {
      if (!currentMediaPrefix) { setMediaStatus("No hay carpeta seleccionada"); return; }
      if (!(await confirmDialog("¿Eliminar esta carpeta? Debe estar vacía."))) return;
      setMediaStatus("Eliminando carpeta...");
      apiFetch("/api/media/folder/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prefix: currentMediaPrefix }),
      })
        .then((res) => res.json().catch(() => ({})).then((data) => ({ res, data })))
        .then(({ res, data }) => {
          if (!res.ok) { setMediaStatus(data.error || "No se pudo eliminar la carpeta"); return; }
          navigateToPrefix(getParentPrefix(currentMediaPrefix), false);
        })
        .catch(() => setMediaStatus("No se pudo eliminar la carpeta"));
    });
    bind("media-optimize-all", async () => {
      if (!(await confirmDialog("¿Optimizar todas las imágenes del bucket? Esto puede tardar varios minutos. Las imágenes ya optimizadas se saltarán automáticamente.", { confirmLabel: 'Optimizar', danger: false }))) return;
      const btn = q("media-optimize-all");
      if (btn) { btn.disabled = true; btn.textContent = "⏳ Optimizando..."; }
      setMediaStatus("Optimizando imágenes... esto puede tardar varios minutos.");
      try {
        const res = await apiFetch("/api/media/optimize-all", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prefix: "" }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) { setMediaStatus(data.error || "No se pudo optimizar"); return; }
        const savedMB = (data.saved_bytes / 1024 / 1024).toFixed(1);
        setMediaStatus(`✓ ${data.optimized} optimizadas, ${data.skipped} omitidas, ${data.errors} errores — ${savedMB} MB ahorrados`);
      } catch {
        setMediaStatus("Error al optimizar las imágenes");
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = "⚡ Optimizar todo"; }
      }
    });
    bind("preview-select-btn", () => {
      if (!selectedMediaItem) return;
      applyMediaSelection(selectedMediaItem.url);
      closeMediaModal();
    });
    const uploadInput = q("media-upload-input");
    if (uploadInput) {
      uploadInput.addEventListener("change", () => {
        const file = uploadInput.files[0];
        if (file) uploadMediaFile(file).then(() => { uploadInput.value = ""; });
      });
    }
    const mediaSearchEl = q("media-search");
    if (mediaSearchEl) mediaSearchEl.addEventListener("input", renderMediaBrowser);
    const breadcrumbEl = q("media-breadcrumb");
    if (breadcrumbEl) {
      breadcrumbEl.addEventListener("click", (ev) => {
        const seg = ev.target.closest(".bc-seg");
        if (seg && !seg.classList.contains("active")) navigateToPrefix(seg.dataset.prefix || "");
      });
    }
    const filesContainer = q("media-files");
    if (filesContainer) {
      filesContainer.addEventListener("click", async (ev) => {
        const actionBtn = ev.target.closest("button[data-action]");
        if (actionBtn) {
          ev.stopPropagation();
          const action = actionBtn.dataset.action;
          const key = actionBtn.dataset.key || actionBtn.closest("[data-key]")?.dataset.key || "";
          if (!key) return;
          if (action === "delete") {
            if (!(await confirmDialog("¿Eliminar esta imagen?"))) return;
            setMediaStatus("Eliminando imagen...");
            apiFetch("/api/media/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key }) })
              .then(r => r.json().catch(() => ({})).then(d => ({ r, d })))
              .then(({ r, d }) => {
                if (!r.ok) { setMediaStatus(d.error || "No se pudo eliminar la imagen"); return; }
                setMediaStatus("Imagen eliminada");
                mediaCache = mediaCache.filter(i => i.key !== key);
                if (selectedMediaItem?.key === key) setSelectedMediaItem(null);
                renderMediaBrowser();
              })
              .catch(() => setMediaStatus("No se pudo eliminar la imagen"));
            return;
          }
          if (action === "move") {
            showMovePopover(key, actionBtn);
            return;
          }
          if (action === "rename") {
            const currentName = key.split("/").pop() || key;
            const newName = await promptDialog("Nuevo nombre de la imagen", currentName);
            if (!newName || newName === currentName) return;
            setMediaStatus("Renombrando imagen...");
            apiFetch("/api/media/rename", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key, new_name: newName }) })
              .then(r => r.json().catch(() => ({})).then(d => ({ r, d })))
              .then(({ r, d }) => {
                if (!r.ok) { setMediaStatus(d.error || "No se pudo renombrar la imagen"); return; }
                setMediaStatus("Imagen renombrada");
                loadMediaLibrary();
              })
              .catch(() => setMediaStatus("No se pudo renombrar la imagen"));
            return;
          }
        }
        const folderEl = ev.target.closest(".expl-folder, .expl-folder-row");
        if (folderEl) { navigateToPrefix(folderEl.dataset.prefix || ""); return; }
        const fileEl = ev.target.closest(".expl-file, .expl-file-row");
        if (fileEl) {
          const key = fileEl.dataset.key; const url = fileEl.dataset.url;
          const item = mediaCache.find(i => i.key === key) || { key, url };
          setSelectedMediaItem(selectedMediaItem?.key === key ? null : item);
          return;
        }
        setSelectedMediaItem(null);
      });
      filesContainer.addEventListener("dblclick", (ev) => {
        const fileEl = ev.target.closest(".expl-file, .expl-file-row");
        if (fileEl && fileEl.dataset.url) { applyMediaSelection(fileEl.dataset.url); closeMediaModal(); }
      });
    }
    // logo picker uses the shared media modal
    if (!document.body.dataset.mediaPickerBound) {
      document.body.dataset.mediaPickerBound = "1";
      document.body.addEventListener("click", (ev) => {
        // Image picker "Elegir" button
        const btn = ev.target.closest(".media-picker-btn");
        if (btn) {
          const field = btn.closest(".image-picker-field");
          const row = btn.closest(".media-input-row") || btn.parentElement;
          const input = field?.querySelector("input") || row?.querySelector("input");
          if (input) openMediaModalForInput(input);
          return;
        }
        // Image picker "Quitar" (clear) button
        const clearBtn = ev.target.closest(".img-picker-clear");
        if (clearBtn) {
          const field = clearBtn.closest(".image-picker-field");
          const input = field?.querySelector("input");
          if (input) {
            input.value = "";
            input.dispatchEvent(new Event("input", { bubbles: true }));
          }
          const thumb = field?.querySelector(".img-picker-thumb");
          const empty = field?.querySelector(".img-picker-empty");
          if (thumb) { thumb.src = ""; thumb.style.display = "none"; }
          if (empty) empty.style.display = "";
          clearBtn.style.display = "none";
        }
      });
    }
    bind("kdbweb-save-all", saveKdbwebEntries);
    bind("kdbweb-reload-all", () => {
      closeKdbwebForm();
      loadKdbwebAdmin();
    });
    bind("kdbweb-save-edit", async () => {
      setText("status-kdbweb-edit", "Guardando…");
      await saveKdbwebEntries();
      setText("status-kdbweb-edit", "");
    });
    bind("kdbweb-cancel-edit", closeKdbwebForm);

    document.querySelectorAll("[data-page], [data-goto]").forEach((btn) => {
      btn.addEventListener("click", () => navigateToSection(btn.dataset.page || btn.dataset.goto));
    });
    bind("section-save", saveSection);
    bind("section-discard", loadSection);
    bind("pay-add-bank", () => {
      q("pay-banks-list").insertAdjacentHTML("beforeend", payBankRowHtml({}));
      setDirty(true);
    });
    document.querySelectorAll('.pay-toggle input[id]').forEach((input) => {
      input.addEventListener("change", () => setText(`${input.id}-label`, input.checked ? "Habilitado" : "Deshabilitado"));
    });

    // Cualquier edición en un formulario marca la sección como pendiente de guardar
    const trackChanges = (ev) => {
      if (ev.target.closest("[data-no-dirty]")) return;
      if (SECTIONS[currentSection].save || ev.target.closest(".edit-panel, .rep-list")) setDirty(true);
    };
    q("main").addEventListener("input", trackChanges);
    q("main").addEventListener("change", trackChanges);
    window.addEventListener("beforeunload", (ev) => {
      if (isDirty) ev.preventDefault();
    });
    document.addEventListener("keydown", (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "s") {
        ev.preventDefault();
        if (!q("section-save").hidden && !q("section-save").disabled) saveSection();
      }
      if (ev.key === "Escape" && !document.querySelector("dialog[open]")) {
        document.querySelectorAll(".modal-overlay:not(.hidden)").forEach((modal) => modal.classList.add("hidden"));
        closeMediaModal();
        closeContactModal();
      }
    });

    const subsBody = q("subs-body");
    if (subsBody) {
      subsBody.addEventListener("click", (ev) => {
        if (ev.target.dataset.action === "delete-sub") {
          const id = ev.target.dataset.id;
          deleteSubscription(id);
        }
      });
    }

    const kdbwebTree = q("kdbweb-tree");
    if (kdbwebTree) {
      let draggedItem = null;
      let draggedParent = "";
      const clearHints = () => {
        kdbwebTree.querySelectorAll(".kdbweb-row.drop-before, .kdbweb-row.drop-after").forEach((el) => {
          el.classList.remove("drop-before", "drop-after");
        });
      };
      kdbwebTree.addEventListener("dragstart", (ev) => {
        const row = ev.target.closest(".kdbweb-row");
        if (!row) return;
        draggedItem = row.closest(".kdbweb-item");
        if (!draggedItem) return;
        draggedParent = row.dataset.parent || "";
        ev.dataTransfer.effectAllowed = "move";
        ev.dataTransfer.setData("text/plain", draggedItem.dataset.slug || "");
        draggedItem.classList.add("dragging");
      });
      kdbwebTree.addEventListener("dragover", (ev) => {
        if (!draggedItem) return;
        ev.preventDefault();
        clearHints();
        const row = ev.target.closest(".kdbweb-row");
        if (!row) return;
        const targetParent = row.dataset.parent || "";
        if (targetParent !== draggedParent) return;
        const targetItem = row.closest(".kdbweb-item");
        if (!targetItem || targetItem === draggedItem || draggedItem.contains(targetItem)) return;
        const rect = row.getBoundingClientRect();
        const before = ev.clientY < rect.top + rect.height / 2;
        row.classList.add(before ? "drop-before" : "drop-after");
      });
      kdbwebTree.addEventListener("drop", (ev) => {
        if (!draggedItem) return;
        ev.preventDefault();
        const row = ev.target.closest(".kdbweb-row");
        if (!row) {
          clearHints();
          if (draggedItem) draggedItem.classList.remove("dragging");
          draggedItem = null;
          return;
        }
        const targetParent = row.dataset.parent || "";
        if (targetParent !== draggedParent) {
          clearHints();
          if (draggedItem) draggedItem.classList.remove("dragging");
          draggedItem = null;
          return;
        }
        const targetItem = row?.closest(".kdbweb-item");
        if (row && targetItem && targetItem !== draggedItem && !draggedItem.contains(targetItem)) {
          const parentContainer = targetItem.parentElement;
          if (parentContainer) {
            const rect = row.getBoundingClientRect();
            const before = ev.clientY < rect.top + rect.height / 2;
            parentContainer.insertBefore(draggedItem, before ? targetItem : targetItem.nextSibling);
          }
        }
        clearHints();
        if (draggedItem) draggedItem.classList.remove("dragging");
        draggedItem = null;
        syncKdbwebEntriesFromDom();
        renderKdbwebTree();
        setDirty(true);
      });
      kdbwebTree.addEventListener("dragend", () => {
        if (draggedItem) draggedItem.classList.remove("dragging");
        draggedItem = null;
        clearHints();
      });
    }

    const initial = getSectionFromPath();
    pushAdminState(initial, true);
    applySection(initial);
    if (initial !== "paginas") loadPageVisibility().catch((err) => console.error(err));
  }

  document.addEventListener("DOMContentLoaded", bootstrapAuth);
  window.addEventListener("popstate", async (ev) => {
    if (!adminInitialized) return;
    const section = ev.state?.section || getSectionFromPath();
    if (section === currentSection) return;
    const previous = currentSection;
    if (await confirmLeave()) applySection(section);
    else pushAdminState(previous);
  });

  // filtros publicaciones
  ["pub-filter-title", "pub-filter-category", "pub-filter-active"].forEach((id) => {
    const el = q(id);
    if (el) el.addEventListener("input", applyPubFilters);
    if (el && el.tagName === "SELECT") el.addEventListener("change", applyPubFilters);
  });
  const clearPub = q("pub-filter-clear");
  if (clearPub) {
    clearPub.addEventListener("click", () => {
      ["pub-filter-title", "pub-filter-category", "pub-filter-active"].forEach((id) => {
        const el = q(id);
        if (el) el.value = "";
      });
      ["pub-filter-start", "pub-filter-end"].forEach((id) => {
        const el = q(id);
        if (el) el.value = "";
      });
      applyPubFilters();
    });
  }
  const addPub = q("pub-add-new");
  if (addPub) addPub.addEventListener("click", () => openPublicationForm({}));
  q("pub-save-edit")?.addEventListener("click", savePublicationForm);
  q("pub-cancel-edit")?.addEventListener("click", () => {
    closePublicationForm();
    renderPublicationsTable();
  });
  const pubTitleInput = q("pub-form-title");
  const pubSlugInput = q("pub-form-slug");
  if (pubTitleInput && pubSlugInput && !pubTitleInput.dataset.slugBound) {
    pubTitleInput.dataset.slugBound = "1";
    pubTitleInput.addEventListener("input", () => {
      if (pubSlugInput.dataset.auto !== "1") return;
      pubSlugInput.value = slugify(pubTitleInput.value.trim());
    });
  }
  ["pub-filter-start", "pub-filter-end"].forEach((id) => {
    const el = q(id);
    if (el) el.addEventListener("change", applyPubFilters);
  });
  q("pub-prev")?.addEventListener("click", () => {
    pubsPage = Math.max(1, pubsPage - 1);
    renderPublicationsTable();
  });
  q("pub-next")?.addEventListener("click", () => {
    const totalPages = Math.max(1, Math.ceil(pubsFiltered.length / pubsPageSize));
    pubsPage = Math.min(totalPages, pubsPage + 1);
    renderPublicationsTable();
  });
})();
