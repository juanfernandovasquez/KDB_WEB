// Mi cuenta: las secciones que se arman en el panel. La misma página se muestra dentro del Moodle (?en=moodle)
(() => {
  const { llamar, persona, avisar, alEnviar } = window.sesion;
  const q = (id) => document.getElementById(id);
  const EN_MOODLE = document.documentElement.classList.contains('en-moodle');
  const ANTES = { perfil: 'datos', compras: 'pagos' }; // enlaces de correos anteriores
  let secciones = [];
  const CAMPOS = ['nombres', 'apellidos', 'tipo_doc', 'num_doc', 'celular', 'ciudad', 'profesion'];
  const fecha = (iso) => new Date(`${iso.slice(0, 19)}Z`).toLocaleDateString('es-PE', { day: 'numeric', month: 'long', year: 'numeric' });

  const deEpoca = (s) => fecha(new Date(s * 1000).toISOString());

  function crear(etiqueta, clase, texto) {
    const el = document.createElement(etiqueta);
    if (clase) el.className = clase;
    if (texto) el.textContent = texto;
    return el;
  }

  function enlace(texto, href, clase) {
    const a = crear('a', clase, texto);
    a.href = href;
    return a;
  }

  function vacio(titulo, texto) {
    const el = crear('div', 'cu-vacio');
    el.append(crear('h2', '', titulo), crear('p', '', texto), enlace('Ver los cursos', 'academia.html', 'ac-btn'));
    return el;
  }

  function mostrar() {
    const pedida = ANTES[location.hash.slice(1)] || location.hash.slice(1);
    const elegida = (secciones.find((s) => s.id === pedida) || secciones[0])?.id;
    document.querySelectorAll('.cu-seccion').forEach((el) => { el.hidden = el.id !== elegida; });
    document.querySelectorAll('.cu-tabs a').forEach((a) => {
      if (a.hash === `#${elegida}`) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    });
    window.scrollTo(0, 0);
  }

  function marco(imagen, titulo) {
    const el = crear('article', 'cu-curso');
    const foto = crear('div', 'cu-curso-foto');
    if (imagen) {
      const img = crear('img');
      img.src = imagen;
      img.alt = '';
      foto.append(img);
    }
    const texto = crear('div', 'cu-curso-texto');
    texto.append(crear('h2', '', titulo));
    el.append(foto, texto);
    return [el, texto];
  }

  function tarjetaCurso(c) {
    const [el, texto] = marco(c.imagen, c.titulo);
    if (c.avance !== null) {
      const avance = crear('div', 'cu-avance');
      const barra = crear('progress');
      barra.max = 100;
      barra.value = c.avance;
      barra.setAttribute('aria-label', `Avance en ${c.titulo}`);
      avance.append(barra, crear('span', '', c.avance === 100 ? 'Completado' : `${c.avance} %`));
      texto.append(avance);
    }
    const lineas = [];
    if (c.vigente) {
      lineas.push(c.ultimo_acceso ? `Entraste por última vez el ${deEpoca(c.ultimo_acceso)}` : 'Aún no has empezado');
      if (c.fin) lineas.push(`Tienes acceso hasta el ${deEpoca(c.fin)}`);
    } else if (c.inicio * 1000 > Date.now()) lineas.push(`Empieza el ${deEpoca(c.inicio)}`);
    else lineas.push(c.fin ? `Tu acceso terminó el ${deEpoca(c.fin)}` : 'Tu acceso está cerrado');
    lineas.forEach((t) => texto.append(crear('p', '', t)));
    if (c.vigente) texto.append(enlace(c.ultimo_acceso ? 'Continuar' : 'Entrar al curso', c.url, 'ac-btn'));
    else if (c.renovable && c.fin && c.fin * 1000 < Date.now()) texto.append(enlace('Renovar acceso', `pagar.html?slug=${encodeURIComponent(c.slug)}`, 'ac-btn ac-btn--claro'));
    return el;
  }

  function tarjetaEspera(p) {
    const [el, texto] = marco(p.imagen, p.titulo);
    texto.append(crear('p', 'cu-estado espera', p.estado === 'pagado' ? 'Estamos preparando tu acceso' : 'Estamos verificando tu pago'),
      crear('p', '', 'Te avisaremos por correo cuando puedas entrar.'));
    return el;
  }

  const soles = (c) => `S/ ${(c / 100).toFixed(2)}`;
  const PAGOS = { confirmado: 'confirmado', por_verificar: 'por verificar', rechazado: 'no lo encontramos en el banco' };

  function estadoDe(p) {
    if (p.estado === 'pagado') return p.con_acceso ? ['Pagado', 'listo'] : ['Pagado. Estamos preparando tu acceso', 'espera'];
    if (p.estado === 'por_verificar') return ['Estamos verificando tu pago', 'espera'];
    return [`Falta pagar ${soles(p.saldo)}`, 'espera'];
  }

  function formConstancia(p) {
    const form = crear('form', 'cu-constancia');
    form.innerHTML = `<h3>Envía la constancia de tu pago</h3><div class="campo"><label>Foto o PDF <input type="file" name="file" accept="image/*,application/pdf" required /></label></div>
      <div class="campo"><label>N.º de operación <input type="text" name="operacion" maxlength="40" autocomplete="off" /></label></div><p class="ac-aviso" role="alert" hidden></p><button type="submit" class="ac-btn">Enviar constancia</button>`;
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const boton = form.querySelector('button');
      const aviso = form.querySelector('.ac-aviso');
      aviso.hidden = true;
      boton.disabled = true;
      try {
        if (!form.elements.file.files.length) throw new Error('Elige la foto o el PDF de tu constancia.');
        await llamar(`/pedidos/${p.id}/constancia`, 'POST', new FormData(form));
        location.reload();
      } catch (err) {
        aviso.textContent = err.message;
        aviso.hidden = false;
        boton.disabled = false;
      }
    });
    form.noValidate = true;
    return form;
  }

  function filaPago(p) {
    const el = crear('article', 'cu-compra');
    const [estado, clase] = estadoDe(p);
    const lista = crear('ul', 'cu-pagos');
    p.pagos.forEach((x) => lista.append(crear('li', '', `${soles(x.monto)} por ${x.medio.toLowerCase()}${x.fecha ? `, ${fecha(`${x.fecha.slice(0, 10)}T12:00:00`)}` : ''}: ${PAGOS[x.estado] || x.estado}`)));
    el.append(crear('h2', '', p.titulo), crear('p', 'monto', soles(p.total)),
      crear('p', '', `${p.ref}, ${fecha(p.fecha)}${p.empresa ? `, factura a ${p.empresa}` : ''}`), crear('p', `cu-estado ${clase}`, estado));
    if (p.pagos.length) el.append(lista);
    if (['debe', 'parcial', 'vencido'].includes(p.estado)) el.append(formConstancia(p));
    return el;
  }

  function filaArchivo(titulo, detalle, enlaces) {
    const el = crear('article', 'cu-compra');
    const archivos = crear('div', 'archivos');
    enlaces.forEach(([texto, url]) => {
      if (!/^(https:\/\/|\/api\/)/.test(url || '')) return;
      const a = enlace(texto, url);
      if (url.startsWith('https')) { a.target = '_blank'; a.rel = 'noopener'; } else a.download = '';
      archivos.append(a);
    });
    el.append(crear('h2', '', titulo), archivos, crear('p', '', detalle));
    return el;
  }

  function armar(lista) {
    secciones = lista;
    q('cu-tabs').replaceChildren(...lista.map((s) => enlace(s.titulo, `#${s.id}`)));
    lista.forEach((s) => {
      if (!q(s.id)) {
        const el = crear('section', 'cu-seccion cu-libre');
        el.id = s.id;
        el.innerHTML = s.html || ''; // el servidor ya lo limpió
        q('datos').after(el);
      }
      q(s.id).setAttribute('aria-label', s.titulo);
    });
    mostrar();
  }

  function ponerFoto(url) {
    q('cu-foto').hidden = !url;
    q('cu-iniciales').hidden = !!url;
    if (url) q('cu-foto').src = url;
    q('cu-elegir-foto').textContent = url ? 'Cambiar foto' : 'Subir foto';
  }

  function ponerDatos(p) {
    q('cu-nombre').textContent = `${p.nombres} ${p.apellidos}`.trim();
    q('cu-oficio').textContent = [p.profesion, p.ciudad].filter(Boolean).join(', ') || p.email;
    q('cu-iniciales').textContent = [p.nombres, p.apellidos].map((x) => (x || '').trim().charAt(0)).join('').toUpperCase();
    ponerFoto(p.foto_url);
    q('correo').value = p.email;
    const form = q('form-datos');
    CAMPOS.forEach((c) => { form.elements[c].value = p[c] || (c === 'tipo_doc' ? 'DNI' : ''); });
    form.elements.acepta_comunicaciones.checked = p.acepta_comunicaciones;
    form.elements.tipo_doc.disabled = form.elements.num_doc.disabled = !!p.num_doc;
    q('form-cambiar').elements.usuario.value = p.email;
  }

  async function iniciar() {
    const yo = await persona();
    if (EN_MOODLE) {
      // Los enlaces salen del marco, menos las pestañas
      document.addEventListener('click', (ev) => {
        const a = ev.target.closest('a');
        if (a && !a.getAttribute('href')?.startsWith('#') && a.target !== '_blank') a.target = '_top';
      }, true);
      new ResizeObserver(() => parent.postMessage({ alto: q('marco-alto').offsetHeight }, '*')).observe(q('marco-alto'));
      if (!yo || String(yo.moodle_user_id) !== new URLSearchParams(location.search).get('u')) {
        q('cu-fuera').hidden = false;
        parent.postMessage({ ingresar: true }, '*');
        return;
      }
    }
    if (!yo) {
      location.replace(`ingresar.html?volver=${encodeURIComponent(`/cuenta.html${location.hash}`)}`);
      return;
    }
    ponerDatos(yo);
    q('cuenta').hidden = false;
    armar([{ id: 'datos', titulo: 'Mis datos' }]);
    window.addEventListener('hashchange', mostrar);

    const motivo = new URLSearchParams(location.search).get('aviso');
    const aviso = (texto) => { q('cu-aviso').textContent = texto; q('cu-aviso').hidden = false; };
    if (motivo === 'admin') {
      aviso('Tu usuario administra el Moodle, pero tu cuenta no es súper del panel. Pide ese permiso en Usuarios, dentro del panel.');
    } else if (motivo === 'moodle') {
      aviso('No pudimos abrir la plataforma de cursos. Inténtalo en unos minutos o escríbenos a akatdemy@katarzyna.pe.');
    } else if (yo.nombre_por_revisar) {
      aviso('Revisa que tus nombres y apellidos estén bien en tus datos: salen así en tus certificados.');
    }

    try {
      const { cursos, pedidos, comprobantes, documentos, secciones: lista } = await llamar('/resumen');
      const poner = (id, filas, titulo, texto) => q(id).replaceChildren(...(filas.length ? filas : [vacio(titulo, texto)]));
      const enEspera = pedidos.filter((p) => !p.con_acceso && ['pagado', 'por_verificar'].includes(p.estado));
      poner('cu-cursos', [...enEspera.map(tarjetaEspera), ...cursos.filter((c) => c.vigente).map(tarjetaCurso), ...cursos.filter((c) => !c.vigente).map(tarjetaCurso)],
        'Todavía no tienes cursos', 'Cuando te inscribas en uno, entrarás desde aquí.');
      poner('pagos', pedidos.map(filaPago), 'Todavía no tienes pagos', 'Aquí verás el estado de cada compra.');
      poner('comprobantes', comprobantes.map((c) => filaArchivo(c.nombre, c.titulo, [['PDF', c.pdf], ['XML', c.xml]])),
        'Todavía no tienes facturas ni boletas', 'Cuando emitamos tu comprobante podrás descargarlo aquí.');
      q('documentos').replaceChildren(...documentos.map((d) => filaArchivo(d.titulo, `Desde el ${fecha(d.created_at)}`, [['Descargar', d.url]])));
      armar(lista);
    } catch (err) {
      aviso(err.message);
    }
  }

  alEnviar(q('form-datos'), async (form) => {
    const datos = Object.fromEntries(form);
    datos.acepta_comunicaciones = form.has('acepta_comunicaciones');
    const { persona: nueva } = await llamar('', 'PUT', datos);
    ponerDatos(nueva);
    avisar(q('form-datos'), 'Datos guardados.', true);
  });

  alEnviar(q('form-cambiar'), async (form) => {
    await llamar('/cambiar-clave', 'POST', { actual: form.get('actual'), clave: form.get('clave') });
    q('form-cambiar').reset();
    avisar(q('form-cambiar'), 'Contraseña cambiada. Cerramos tus otras sesiones.', true);
  });

  q('cu-elegir-foto').addEventListener('click', () => q('cu-archivo-foto').click());
  q('cu-archivo-foto').addEventListener('change', async (ev) => {
    const [archivo] = ev.target.files;
    ev.target.value = '';
    if (!archivo) return;
    const boton = q('cu-elegir-foto');
    boton.disabled = true;
    avisar(q('form-datos'), '');
    try {
      const datos = new FormData();
      datos.append('foto', archivo);
      ponerFoto((await llamar('/foto', 'POST', datos)).foto_url);
      avisar(q('form-datos'), 'Foto guardada.', true);
    } catch (err) {
      avisar(q('form-datos'), err.message);
    }
    boton.disabled = false;
  });

  q('cu-salir').addEventListener('click', async () => {
    try {
      location.assign((await llamar('/salir', 'POST')).destino);
    } catch (err) {
      q('cu-aviso').textContent = err.message;
      q('cu-aviso').hidden = false;
    }
  });

  iniciar();
})();
