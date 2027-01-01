// Sesión del alumno: llamadas a /api/cuenta y piezas de formulario que comparten sus páginas
(() => {
  async function llamar(ruta, metodo = 'GET', datos) {
    const opciones = { method: metodo, credentials: 'same-origin' };
    if (datos instanceof FormData) opciones.body = datos;
    else if (metodo !== 'GET') {
      opciones.headers = { 'Content-Type': 'application/json' };
      opciones.body = JSON.stringify(datos || {});
    }
    let res;
    try {
      res = await fetch(`${window.API_BASE || ''}/api/cuenta${ruta}`, opciones);
    } catch (_) {
      throw new Error('No hay conexión. Revisa tu internet e inténtalo otra vez.');
    }
    const cuerpo = await res.json().catch(() => ({}));
    if (!res.ok) {
      const error = new Error(cuerpo.error || 'No se pudo completar. Inténtalo otra vez.');
      error.estado = res.status;
      error.campo = cuerpo.campo;
      throw error;
    }
    return cuerpo;
  }

  let actual;
  // Una sola consulta por página, aunque la pidan el menú y el contenido
  const persona = () => (actual ||= llamar('').then((r) => r.persona).catch(() => null));

  function avisar(form, texto, bien = false) {
    const aviso = form.querySelector('.ac-aviso');
    aviso.textContent = texto;
    aviso.classList.toggle('bien', bien);
    aviso.hidden = !texto;
  }

  function limpiar(form) {
    avisar(form, '');
    form.querySelectorAll('.campo-error').forEach((el) => el.remove());
    form.querySelectorAll('[aria-invalid]').forEach((el) => {
      el.removeAttribute('aria-invalid');
      el.removeAttribute('aria-describedby');
    });
  }

  function marcarCampo(form, nombre, texto) {
    const campo = nombre && form.elements[nombre];
    if (!campo) return avisar(form, texto);
    const error = document.createElement('span');
    error.className = 'campo-error';
    error.id = `error-${nombre}`;
    error.textContent = texto;
    campo.closest('.campo').append(error);
    campo.setAttribute('aria-invalid', 'true');
    campo.setAttribute('aria-describedby', error.id);
    campo.focus();
  }

  // Envía el formulario y deja lo escrito si algo falla
  function alEnviar(form, accion) {
    form?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const boton = form.querySelector('[type="submit"]');
      limpiar(form);
      boton.disabled = true;
      try {
        await accion(new FormData(form));
      } catch (err) {
        marcarCampo(form, err.campo, err.message);
      }
      boton.disabled = false;
    });
  }

  // Solo direcciones de este sitio
  function volver() {
    const destino = new URLSearchParams(location.search).get('volver') || '';
    return /^\/(?![/\\])/.test(destino) ? destino : 'cuenta.html';
  }

  window.sesion = { llamar, persona, avisar, alEnviar, volver };
})();
