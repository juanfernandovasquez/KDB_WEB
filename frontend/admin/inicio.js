// Pendientes: una sola lista de lo que espera a una persona, venga de pagos, del Moodle o del banco.
import { soles } from "./piezas.js?v=20270108";
import { toast } from "./ui.js?v=20270108";

const q = (id) => document.getElementById(id);
const VISIBLES = 5;
const dia = (epoch) => new Date(epoch * 1000).toLocaleDateString("es-PE", { day: "numeric", month: "long" });

// go: sección que muestra todo. item: "order" abre la ficha de la venta y "student" abre el perfil
const GRUPOS = {
  mensajes: { title: "Mensajes por responder", hint: "Escribieron desde la página de contacto.", item: "message", go: "contacto" },
  recordatorios: { title: "Recordatorios de pago por aprobar", hint: "Míralos antes de que salgan.", item: "reminder", go: "comunicaciones" },
  por_verificar: { title: "Pagos por verificar", hint: "Compruébalos en el banco. Al confirmar, el alumno recibe su acceso.", item: "order", go: "cobranzas" },
  sin_matricula: { title: "Pagaron y no tienen acceso", hint: "La matrícula no se completó. Vuelve a intentarlo.", item: "enrol", go: "cobranzas" },
  fuera_del_moodle: { title: "No figuran en el Moodle", hint: "Aquí consta su matrícula, pero el Moodle no la tiene.", item: "student", go: "cobranzas" },
  sin_pago: { title: "Tienen acceso sin pago confirmado", hint: "Registra el pago o retira el acceso desde su ficha.", item: "order", go: "cobranzas" },
  por_vencer: { title: "Su acceso termina esta semana", hint: "Puedes ampliar la fecha desde su perfil.", item: "student", go: "alumnos" },
  sin_entrar: { title: "Aún no han entrado a su curso", hint: "Llevan más de cinco días matriculados.", item: "student", go: "alumnos" },
  gastos_por_pagar: { title: "Gastos por pagar", hint: "Vencidos o que vencen esta semana.", item: "expense", go: "gastos" },
  gastos_sin_sustento: { title: "Gastos sin sustento", hint: "Al contador le faltará el número, el RUC o el archivo.", item: "expense", go: "gastos" },
  sin_comprobante: { title: "Pagos sin comprobante", hint: "Falta su boleta o factura.", item: "order", go: "comprobantes" },
};
const BOTON = { order: "Abrir venta", student: "Ver perfil", enrol: "Dar acceso", expense: "Ver gasto", message: "Responder", reminder: "Ver recordatorio" };

export function createTodoSection({ apiFetch, escHtml, goTo, openStudent, openOrder, openExpense }) {
  const abiertos = new Set();
  let datos = null;

  function fila(tipo, x) {
    const detalle = [x.curso, x.monto && `S/ ${(x.monto / 100).toFixed(2)}`, x.fin && `hasta el ${dia(x.fin)}`, x.vence_at && `vence el ${x.vence_at.split("-").reverse().join("/")}`, ["enrol", "expense"].includes(tipo) && x.detalle].filter(Boolean).join(", ");
    return `<li><div><strong>${escHtml(x.alumno)}</strong><br><span class="small muted">${escHtml(detalle)}</span></div>
      <button type="button" class="${tipo === "student" ? "ghost" : "secondary"} small-btn" data-todo="${tipo}" data-id="${{ student: x.persona_id, expense: x.gasto_id }[tipo] ?? x.order_id}">${BOTON[tipo]}</button></li>`;
  }

  function pintar() {
    const grupos = Object.entries(GRUPOS).filter(([k]) => datos.listas[k].length).map(([k, g]) => {
      const lista = datos.listas[k];
      const visibles = abiertos.has(k) ? lista : lista.slice(0, VISIBLES);
      return `<section class="card todo"><div class="card-head"><div><h2>${g.title} <span class="todo-n">${lista.length}</span></h2><p>${g.hint}</p></div>
        <button type="button" class="ghost small-btn" data-go="${g.go}">Abrir sección</button></div>
        <ul class="bill-list">${visibles.map((x) => fila(g.item, x)).join("")}</ul>
        ${lista.length > visibles.length ? `<button type="button" class="ghost small-btn" data-more="${k}">Ver los ${lista.length}</button>` : ""}</section>`;
    });
    if (datos.banco) {
      grupos.push(`<section class="card todo"><div class="card-head"><div><h2>Movimientos del banco sin identificar <span class="todo-n">${datos.banco}</span></h2><p>Únelos con su pago o gasto, o indica qué son.</p></div>
        <button type="button" class="secondary small-btn" data-go="bancos">Abrir Bancos</button></div></section>`);
    }
    const { banco, cobrado, pagado, por_cobrar, por_pagar } = datos.dinero;
    q("todo-money").innerHTML = [["En el banco", banco, "bancos"], ["Cobrado este mes", cobrado, "contabilidad"], ["Pagado este mes", pagado, "contabilidad"], ["Por cobrar", por_cobrar, "cobranzas"], ["Por pagar", por_pagar, "gastos"]]
      .map(([t, v, ir]) => `<div><dt><button type="button" class="link-btn" data-go="${ir}">${t}</button></dt><dd>${v === null ? "Sin dato" : soles(v)}</dd></div>`).join("");
    q("todo-list").innerHTML = grupos.join("") || '<div class="card"><h2>Todo al día</h2><p class="muted">No hay pagos, accesos, gastos ni comprobantes pendientes.</p></div>';
    const aviso = { sin_instalar: "El Moodle todavía no está conectado: faltan las fechas de acceso y las visitas de los alumnos.",
      sin_respuesta: "El Moodle no responde. Los datos de los cursos son los últimos que se leyeron." }[datos.moodle];
    q("todo-moodle").hidden = !aviso;
    q("todo-moodle").textContent = aviso || "";
  }

  async function load() {
    const res = await apiFetch("/api/admin/inicio");
    if (!res.ok) throw new Error("No se pudieron cargar los pendientes");
    datos = await res.json();
    pintar();
  }

  async function darAcceso(boton) {
    boton.disabled = true;
    const res = await apiFetch(`/api/admin/orders/${boton.dataset.id}/provision`, { method: "POST" });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "No se pudo dar el acceso");
    toast("Dando acceso. Se actualiza en unos segundos.");
    setTimeout(() => load().catch((err) => toast(err.message, "error")), 6000);
  }

  function init() {
    q("inicio-section").addEventListener("click", async (ev) => {
      const b = ev.target.closest("[data-todo], [data-go], [data-more]");
      if (!b) return;
      try {
        if (b.dataset.go) goTo(b.dataset.go);
        else if (b.dataset.more) { abiertos.add(b.dataset.more); pintar(); }
        else if (b.dataset.todo === "enrol") await darAcceso(b);
        else {
          // Las ventanas viven en su sección: primero se abre esa
          const [seccion, abrir] = { student: ["alumnos", openStudent], expense: ["gastos", openExpense], message: ["contacto", () => {}], reminder: ["comunicaciones", () => document.querySelector('[data-tab="com-tab-queue"]').click()] }[b.dataset.todo] || ["cobranzas", openOrder];
          await goTo(seccion);
          await abrir(Number(b.dataset.id));
        }
      } catch (err) {
        b.disabled = false;
        toast(err.message, "error");
      }
    });
  }

  return { load, init };
}
