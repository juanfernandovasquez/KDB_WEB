// Perfil del alumno: qué secciones ve, en qué orden y con qué contenido. Se muestra igual en la web y en el Moodle.
import { repItem } from "./ui.js?v=20270108";

const q = (id) => document.getElementById(id);
const FIJAS = {
  cursos: "Sus cursos, con avance y fecha de acceso.",
  datos: "Sus datos, su foto y su contraseña.",
  pagos: "Cada compra, lo que pagó y lo que debe.",
  comprobantes: "Sus boletas, facturas y notas de crédito, en PDF y XML.",
  documentos: "Lo que subes desde su perfil en Alumnos. Aparece cuando tiene al menos uno.",
};

export function createProfileSection({ apiFetch, escHtml, richDescription, setupRichEditor, editorHtml }) {
  let cursos = [];
  let n = 0;

  function tarjeta(s) {
    const uid = `perfil-${n += 1}`;
    const opciones = ['<option value="">Todos los alumnos</option>',
      ...cursos.map((c) => `<option value="${c.moodle_course_id}"${c.moodle_course_id === s.moodle_course_id ? " selected" : ""}>Solo quienes llevan ${escHtml(c.title)}</option>`)].join("");
    const el = repItem(`
      <div class="form-grid">
        <div class="field"><label for="${uid}-t">Título</label><input type="text" id="${uid}-t" maxlength="60" data-k="titulo" value="${escHtml(s.titulo || "")}"></div>
        ${s.clave ? `<div class="field"><p class="small muted">${FIJAS[s.clave]}</p></div>`
    : `<div class="field"><label for="${uid}-c">Quién la ve</label><select id="${uid}-c" class="form-select" data-k="curso">${opciones}</select></div>
        <div class="field full"><label>Contenido</label>${richDescription("perfil", uid, "html", s.html)}</div>`}
      </div>
      <label class="student-invite"><input type="checkbox" data-k="visible"${s.visible ? " checked" : ""}> Visible para los alumnos</label>`);
    el.dataset.clave = s.clave || "";
    el.dataset.id = s.id || "";
    // Las secciones con datos propios se ocultan, no se borran
    if (s.clave) el.querySelector('[data-rep="remove"]').remove();
    q("perfil-list").append(el);
    if (!s.clave) setupRichEditor(`perfil-description-toolbar-${uid}`, `perfil-description-editor-${uid}`);
    return el;
  }

  async function load() {
    const res = await apiFetch("/api/admin/perfil");
    if (!res.ok) throw new Error("No se pudieron cargar las secciones");
    const datos = await res.json();
    cursos = datos.cursos;
    q("perfil-list").replaceChildren();
    datos.secciones.forEach(tarjeta);
  }

  async function save() {
    const secciones = [...q("perfil-list").children].map((el) => {
      const campo = (k) => el.querySelector(`[data-k="${k}"]`);
      const base = { titulo: campo("titulo").value.trim(), visible: campo("visible").checked };
      if (el.dataset.clave) return { ...base, clave: el.dataset.clave };
      return { ...base, id: Number(el.dataset.id) || null, moodle_course_id: Number(campo("curso").value) || null, html: editorHtml(el.querySelector(".editor-surface")) };
    });
    const res = await apiFetch("/api/admin/perfil", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ secciones }) });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "No se pudo guardar");
    await load();
  }

  function init() {
    q("perfil-add").addEventListener("click", () => {
      const el = tarjeta({ titulo: "", visible: 1 });
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.querySelector('[data-k="titulo"]').focus();
    });
  }

  return { load, save, init };
}
