// Dejar de recibir novedades. Se confirma con un botón: los filtros de correo abren los enlaces solos.
(() => {
  const caja = document.getElementById('baja');
  const boton = caja.querySelector('button');
  const aviso = caja.querySelector('.ac-aviso');
  const t = location.hash.slice(1);
  let volver = false;

  if (!t) {
    boton.hidden = true;
    caja.querySelector('p').textContent = 'Abre esta página desde el enlace que viene al final de nuestros correos.';
  }
  boton.addEventListener('click', async () => {
    boton.disabled = true;
    aviso.hidden = true;
    try {
      const res = await fetch(`${window.API_BASE}/api/baja`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ t, volver }) });
      const datos = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(datos.error || 'No se pudo guardar. Inténtalo otra vez.');
      caja.querySelector('h1').textContent = volver ? 'Volverás a recibir novedades' : 'Listo, no te enviaremos más novedades';
      caja.querySelector('p').textContent = volver ? 'Te avisaremos de nuevos cursos y publicaciones.' : 'Los mensajes sobre tus pagos, accesos y comprobantes te seguirán llegando.';
      volver = !volver;
      boton.textContent = volver ? 'Fue un error, quiero recibirlas' : 'Dejar de recibirlas';
    } catch (err) {
      aviso.textContent = err.message;
      aviso.hidden = false;
    }
    boton.disabled = false;
  });
})();
