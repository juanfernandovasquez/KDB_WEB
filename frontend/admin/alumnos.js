// Alumnos: perfiles, alta manual, invitación a crear contraseña y bloqueo.
import { confirmDialog, toast } from "./ui.js?v=20270108";

const q = (id) => document.getElementById(id);
const CAMPOS = ["nombres", "apellidos", "email", "celular", "tipo_doc", "num_doc", "ciudad", "profesion", "notas"];
const ORIGENES = { web: "Se registró en la web", compra: "Llegó por una compra", panel: "Creado en el panel", migracion: "Compró antes de tener cuentas", moodle: "Ya era alumno en el Moodle" };

export function createStudentsSection({ apiFetch, escHtml, openOrder, newSale }) {
  let editing = null; // perfil abierto; null = alta

  const send = async (path, method, body) => {
    const res = await apiFetch(`/api/admin/personas${path}`, {
      method,
      ...(body && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Object.assign(new Error(data.error || "No se pudo completar"), { campo: data.campo });
    return data;
  };

  function accountState(p) {
    if (p.estado === "bloqueado") return ["bloqueada", "badge-inactive", "Bloqueada"];
    if (p.tiene_clave) return ["activa", "badge-active", "Activa"];
    if (p.clave_moodle) return ["moodle", "badge-active", "Contraseña del Moodle"];
    return p.invitado_at ? ["sin-clave", "badge-inactive", "Invitación enviada"] : ["sin-clave", "badge-inactive", "Sin contraseña"];
  }

  async function load() {
    const tbody = q("ac-students-body");
    const people = await send("", "GET");
    q("ac-students-count").textContent = people.length;
    if (!people.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="muted small">Todavía no hay alumnos. Agrega uno o espera el primer registro.</td></tr>';
      return;
    }
    tbody.innerHTML = people.map((p) => {
      const [state, badge, label] = accountState(p);
      const name = `${p.nombres} ${p.apellidos}`.trim();
      return `<tr data-state="${state}">
        <td><strong>${escHtml(name)}</strong><br><span class="small muted">${p.num_doc ? `${escHtml(p.tipo_doc)} ${escHtml(p.num_doc)}` : "Sin documento"}</span></td>
        <td>${escHtml(p.email)}<br><span class="small muted">${escHtml(p.celular || "")}</span></td>
        <td><span class="${badge}">${label}</span>${p.equipo ? '<br><span class="small muted">Equipo del panel</span>' : ""}</td>
        <td>${p.pedidos ? `${p.pagados} de ${p.pedidos} pagadas` : "Ninguna"}<br><span class="small muted">${p.matriculas ? "Matriculado" : ""}</span></td>
        <td class="nowrap">S/ ${Number(p.total_pagado).toFixed(2)}</td>
        <td><div class="row-actions">
          <button type="button" class="secondary small-btn" data-student-edit="${p.id}">Ver perfil</button>
          <button type="button" class="ghost small-btn" data-student-sale="${escHtml(p.email)}">Nueva venta</button>
        </div></td>
      </tr>`;
    }).join("");
  }

  function setError(message = "", campo = "") {
    q("student-error").textContent = message;
    CAMPOS.forEach((c) => q(`student-${c}`).setAttribute("aria-invalid", c === campo));
    if (campo) q(`student-${campo}`)?.focus();
  }

  const day = (epoch) => new Date(epoch * 1000).toLocaleDateString("es-PE", { day: "2-digit", month: "2-digit", year: "numeric" });
  const inputDay = (epoch) => new Date(epoch * 1000).toLocaleDateString("sv", { timeZone: "America/Lima" });
  const soles = (c) => `S/ ${(c / 100).toFixed(2)}`;
  const PAGO = { pagado: "Pagado", por_verificar: "Pago por verificar", vencido: "Vencido", debe: "Debe", parcial: "Pago parcial" };

  function showDocuments(documentos) {
    q("student-documents").innerHTML = documentos.map((d) => `<li>
      <div><strong>${escHtml(d.titulo)}</strong><br><span class="small muted">Subido el ${d.created_at.slice(0, 10).split("-").reverse().join("/")}</span></div>
      <div class="row-actions"><button type="button" class="ghost small-btn" data-doc-open="${d.id}" data-name="${escHtml(d.titulo)}">Descargar</button><button type="button" class="danger small-btn" data-doc-remove="${d.id}">Quitar</button></div></li>`).join("")
      || '<li class="muted small">No tiene documentos.</li>';
  }

  function showHistory({ cursos, pedidos, moodle, documentos, correos }) {
    showDocuments(documentos);
    q("student-mails").innerHTML = correos.map((c) => `<li><span>${escHtml(c.asunto)}</span><span class="small muted">${c.created_at.slice(0, 10).split("-").reverse().join("/")}${c.enviado ? "" : ", no salió"}</span></li>`).join("") || '<li class="muted small">Todavía no le enviamos ninguno.</li>';
    q("student-courses").innerHTML = cursos.map((c) => `<li>
      <div><strong>${escHtml(c.titulo)}</strong><br><span class="small muted">${[
        c.vigente ? (c.fin ? `Acceso hasta el ${day(c.fin)}` : "Acceso sin límite") : c.fin ? `Terminó el ${day(c.fin)}` : "Sin acceso",
        moodle ? (c.ultimo_acceso ? `entró el ${day(c.ultimo_acceso)}` : "nunca ha entrado") : "",
        c.avance === null ? "" : `avance ${c.avance} %`].filter(Boolean).join(", ")}</span></div>
      ${moodle ? `<div class="row-actions"><input type="date" value="${c.fin ? inputDay(c.fin) : ""}" aria-label="Acceso hasta" data-until="${c.curso}"><button type="button" class="ghost small-btn" data-extend="${c.curso}">Cambiar fecha</button></div>` : ""}
    </li>`).join("") || '<li class="muted small">No está matriculado en ningún curso.</li>';
    q("student-purchases").innerHTML = pedidos.map((p) => `<li>
      <div><strong>${escHtml(p.curso)}</strong><br><span class="small muted">ORD-${String(p.id).padStart(4, "0")}, ${p.created_at.slice(0, 10).split("-").reverse().join("/")}, ${PAGO[p.estado]}${p.saldo && p.pagado ? `, debe ${soles(p.saldo)}` : ""}</span></div>
      <div class="row-actions"><strong>${soles(p.total)}</strong><button type="button" class="ghost small-btn" data-open-sale="${p.id}">Abrir</button></div></li>`).join("") || '<li class="muted small">No tiene compras.</li>';
  }

  async function open(id) {
    const data = id ? await send(`/${id}`, "GET") : null;
    editing = data?.persona || null;
    q("student-history").hidden = !editing;
    if (editing) showHistory(data);
    q("student-title").textContent = editing ? `${editing.nombres} ${editing.apellidos}` : "Nuevo alumno";
    CAMPOS.forEach((c) => { q(`student-${c}`).value = editing?.[c] || (c === "tipo_doc" ? "DNI" : ""); });
    q("student-invite-row").hidden = !!editing;
    q("student-invite").checked = true;
    q("student-account").hidden = !editing;
    if (editing) {
      const blocked = editing.estado === "bloqueado";
      q("student-origin").textContent = [
        ORIGENES[editing.origen],
        editing.ultimo_ingreso_at ? `Último ingreso: ${editing.ultimo_ingreso_at.slice(0, 10)}` : "Nunca ha ingresado",
        editing.acepta_comunicaciones ? "Acepta novedades por correo" : "No acepta novedades por correo",
        editing.nombre_por_revisar ? "Nombre sin confirmar: revísalo antes de emitir un certificado" : "",
      ].filter(Boolean).join(". ");
      q("student-send").textContent = editing.tiene_clave ? "Enviar enlace para cambiar contraseña" : "Invitar a crear contraseña";
      q("student-send").hidden = blocked;
      q("student-block").textContent = blocked ? "Desbloquear cuenta" : "Bloquear cuenta";
    }
    setError();
    q("student-dialog").showModal();
  }

  async function save(ev) {
    ev.preventDefault();
    const button = q("student-save");
    button.disabled = true;
    setError();
    try {
      const values = Object.fromEntries(CAMPOS.map((c) => [c, q(`student-${c}`).value.trim()]));
      if (editing) {
        // Solo viaja lo que cambió, para no pisar lo que otra persona actualizó
        const changes = Object.fromEntries(Object.entries(values).filter(([c, v]) => v !== (editing[c] || (c === "tipo_doc" ? "DNI" : ""))));
        if ("tipo_doc" in changes) changes.num_doc = values.num_doc;
        if ("num_doc" in changes) changes.tipo_doc = values.tipo_doc;
        const { aviso } = await send(`/${editing.id}`, "PUT", changes);
        toast(aviso || "Perfil guardado", aviso ? "error" : "ok");
      } else {
        const invite = q("student-invite").checked;
        const { invitacion } = await send("", "POST", { ...values, invitar: invite });
        if (invite && !invitacion) toast("Alumno creado, pero la invitación no salió. Envíala desde su perfil.", "error");
        else toast(invite ? "Alumno creado e invitado" : "Alumno creado");
      }
      q("student-dialog").close();
      await load();
    } catch (err) {
      setError(err.message, err.campo);
    }
    button.disabled = false;
  }

  // Acciones de la cuenta: cierran el perfil y refrescan la lista
  async function act(question, run, done) {
    const person = editing;
    q("student-dialog").close();
    if (question && !(await confirmDialog(...question))) return;
    try {
      await run(person);
      toast(done);
      await load();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function init() {
    q("ac-students-body").addEventListener("click", (ev) => {
      const edit = ev.target.closest("[data-student-edit]");
      const sale = ev.target.closest("[data-student-sale]");
      if (edit) open(edit.dataset.studentEdit).catch((err) => toast(err.message, "error"));
      if (sale) newSale(sale.dataset.studentSale).catch((err) => toast(err.message, "error"));
    });
    q("student-purchases").addEventListener("click", (ev) => {
      const venta = ev.target.closest("[data-open-sale]");
      if (!venta) return;
      q("student-dialog").close();
      openOrder(Number(venta.dataset.openSale));
    });
    q("student-courses").addEventListener("click", async (ev) => {
      const curso = ev.target.closest("[data-extend]")?.dataset.extend;
      if (!curso) return;
      ev.target.disabled = true;
      setError();
      try {
        await send(`/${editing.id}/cursos/${curso}`, "PUT", { hasta: q("student-courses").querySelector(`[data-until="${curso}"]`).value });
        toast("Fecha de acceso cambiada");
        showHistory(await send(`/${editing.id}`, "GET"));
      } catch (err) {
        setError(err.message);
      }
      ev.target.disabled = false;
    });
    const reloadDocuments = async () => showDocuments((await send(`/${editing.id}`, "GET")).documentos);
    q("student-doc-add").addEventListener("click", async (ev) => {
      const [archivo] = q("student-doc-file").files;
      setError();
      if (!archivo) { setError("Elige el archivo del documento."); return; }
      const datos = new FormData();
      datos.append("titulo", q("student-doc-title").value.trim() || archivo.name.replace(/\.[^.]+$/, ""));
      datos.append("archivo", archivo);
      ev.target.disabled = true;
      try {
        const res = await apiFetch(`/api/admin/personas/${editing.id}/documentos`, { method: "POST", body: datos });
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "No se pudo subir");
        q("student-doc-title").value = q("student-doc-file").value = "";
        await reloadDocuments();
        toast("Documento agregado a su perfil");
      } catch (err) {
        setError(err.message);
      }
      ev.target.disabled = false;
    });
    q("student-documents").addEventListener("click", async (ev) => {
      const { docOpen, docRemove, name } = ev.target.dataset;
      if (!docOpen && !docRemove) return;
      setError();
      try {
        if (docRemove) {
          if (!(await confirmDialog("Quitar este documento\nEl alumno dejará de verlo y el archivo se borra."))) return;
          await send(`/${editing.id}/documentos/${docRemove}`, "DELETE");
          await reloadDocuments();
          return;
        }
        const res = await apiFetch(`/api/admin/personas/${editing.id}/documentos/${docOpen}`);
        if (!res.ok) throw new Error("No se pudo descargar");
        const archivo = await res.blob();
        const enlace = document.createElement("a");
        enlace.href = URL.createObjectURL(archivo);
        enlace.download = `${name}.${{ "application/pdf": "pdf", "image/png": "png" }[archivo.type] || "jpg"}`;
        enlace.click();
        setTimeout(() => URL.revokeObjectURL(enlace.href), 60000);
      } catch (err) {
        setError(err.message);
      }
    });
    q("student-import").addEventListener("click", async (ev) => {
      ev.target.disabled = true;
      try {
        const r = await send("/importar", "POST");
        toast(r.nuevos + r.unidos ? `${r.nuevos} perfiles nuevos y ${r.unidos} unidos` : "Todos los alumnos del Moodle ya tienen perfil");
        if (r.omitidos) toast(`${r.omitidos} no se pudieron unir. Revisa sus correos en el Moodle.`, "error");
        await load();
      } catch (err) {
        toast(err.message, "error");
      }
      ev.target.disabled = false;
    });
    q("student-new").addEventListener("click", () => open());
    q("student-form").addEventListener("submit", save);
    q("student-cancel").addEventListener("click", () => q("student-dialog").close());
    q("student-send").addEventListener("click", () => act(
      [`Enviar correo a ${editing.email}\nRecibirá un enlace para ${editing.tiene_clave ? "cambiar" : "crear"} su contraseña.`, { confirmLabel: "Enviar", danger: false }],
      (p) => send(`/${p.id}/invitar`, "POST"), "Correo enviado",
    ));
    q("student-block").addEventListener("click", () => {
      const block = editing.estado !== "bloqueado";
      act(
        block ? ["Bloquear esta cuenta\nNo podrá ingresar a la web ni al Moodle. Conserva sus matrículas.", { confirmLabel: "Bloquear" }] : null,
        (p) => send(`/${p.id}`, "PUT", { estado: block ? "bloqueado" : "activo" }), block ? "Cuenta bloqueada" : "Cuenta desbloqueada",
      );
    });
    q("student-delete").addEventListener("click", () => act(
      ["Eliminar este perfil\nSolo se puede si no tiene compras. También se cierra su usuario en el Moodle. No se puede deshacer."], (p) => send(`/${p.id}`, "DELETE"), "Perfil eliminado",
    ));
  }

  return { load, init, open };
}
