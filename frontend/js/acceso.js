// Ingresar, registrarse, pedir enlace y crear contraseña
(() => {
  const { llamar, alEnviar, volver, persona } = window.sesion;
  const q = (id) => document.getElementById(id);

  // El destino se recuerda en esta pestaña y en la del enlace que llega por correo
  const VOLVER = 'ak_volver';
  const pedido = new URLSearchParams(location.search).get('volver');
  document.querySelectorAll('[data-conserva-volver]').forEach((a) => {
    if (pedido) a.href += `?volver=${encodeURIComponent(pedido)}`;
  });

  function mostrarEnviado(form, email) {
    form.hidden = true;
    const panel = q('enviado');
    panel.querySelector('[data-email]').textContent = email;
    panel.hidden = false;
    panel.focus();
  }

  if (q('form-ingresar')) {
    // «confirmar»: ya hay sesión, pero lo que sigue pide escribir la contraseña otra vez
    const confirmar = new URLSearchParams(location.search).has('confirmar');
    persona().then((p) => {
      if (!p) return;
      if (!confirmar) return location.replace(volver());
      q('form-ingresar').querySelector('h1').textContent = 'Confirma tu contraseña';
      window.sesion.avisar(q('form-ingresar'), 'Por seguridad, escríbela otra vez para administrar.', true);
      q('form-ingresar').elements.email.value = p.email;
      q('form-ingresar').elements.clave.focus();
    });
    alEnviar(q('form-ingresar'), async (datos) => {
      await llamar('/ingresar', 'POST', { email: datos.get('email'), clave: datos.get('clave') });
      location.assign(volver());
    });
  }

  alEnviar(q('form-registro'), async (datos) => {
    await llamar('/registro', 'POST', {
      nombres: datos.get('nombres'),
      apellidos: datos.get('apellidos'),
      email: datos.get('email'),
      celular: datos.get('celular'),
      acepta_terminos: datos.has('acepta_terminos'),
      acepta_comunicaciones: datos.has('acepta_comunicaciones'),
    });
    if (pedido) localStorage.setItem(VOLVER, volver());
    mostrarEnviado(q('form-registro'), datos.get('email'));
  });

  alEnviar(q('form-recuperar'), async (datos) => {
    await llamar('/clave/solicitar', 'POST', { email: datos.get('email') });
    mostrarEnviado(q('form-recuperar'), datos.get('email'));
  });

  const formClave = q('form-clave');
  if (formClave) {
    const token = location.hash.slice(1);
    history.replaceState(null, '', location.pathname);
    llamar('/clave/datos', 'POST', { token }).then((datos) => {
      formClave.querySelector('[data-email]').textContent = datos.email;
      formClave.elements.usuario.value = datos.email;
      if (!datos.nueva) formClave.querySelector('h1').textContent = 'Elige una contraseña nueva';
      formClave.hidden = false;
      formClave.elements.clave.focus();
    }).catch(() => { q('vencido').hidden = false; });

    alEnviar(formClave, async (datos) => {
      await llamar('/clave', 'POST', { token, clave: datos.get('clave') });
      const destino = localStorage.getItem(VOLVER) || 'cuenta.html';
      localStorage.removeItem(VOLVER);
      location.assign(destino);
    });
  }
})();
