/* ── Pagar / Checkout page ──────────────────────────────────────────────────── */
(function () {
  const params = new URLSearchParams(window.location.search);
  const slug = params.get('slug') || '';

  let course = null;
  let voucherUrl = null;
  let persona = null;

  // ── DOM refs ────────────────────────────────────────────────────────────────
  const form         = document.getElementById('pagar-form');
  const btnPay       = document.getElementById('btn-pay');
  const btnPayText   = document.getElementById('btn-pay-text');
  const successBox   = document.getElementById('pagar-success');
  const errorBox     = document.getElementById('pagar-error');
  const errorMsg     = document.getElementById('pagar-error-msg');
  const overlay      = document.getElementById('processing-overlay');
  const summaryLoad  = document.getElementById('summary-loading');
  const summaryBody  = document.getElementById('summary-content');

  // ── Helpers ─────────────────────────────────────────────────────────────────
  function fmt(p) { return `S/ ${Number(p).toFixed(0)}`; }

  function showError(msg) {
    errorMsg.textContent = msg;
    errorBox.classList.remove('hidden');
    errorBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function clearError() { errorBox.classList.add('hidden'); }

  function setField(id, ok, errId, msg) {
    const el = document.getElementById(id);
    if (!el) return ok;
    el.classList.toggle('invalid', !ok);
    const errEl = document.getElementById(errId);
    if (errEl) errEl.textContent = ok ? '' : msg;
    return ok;
  }

  // ── Comprobante toggle ───────────────────────────────────────────────────────
  const lblBoleta   = document.getElementById('lbl-boleta');
  const lblFactura  = document.getElementById('lbl-factura');
  const bFields     = document.getElementById('comp-boleta-fields');
  const fFields     = document.getElementById('comp-factura-fields');

  document.querySelectorAll('input[name="comprobante_type"]').forEach(radio => {
    radio.addEventListener('change', () => {
      const isFact = radio.value === 'factura';
      lblBoleta.classList.toggle('selected', !isFact);
      lblFactura.classList.toggle('selected', isFact);
      bFields.classList.toggle('hidden', isFact);
      fFields.classList.toggle('hidden', !isFact);
    });
  });

  // ── Voucher upload ───────────────────────────────────────────────────────────
  const voucherFile     = document.getElementById('voucher-file');
  const voucherDropzone = document.getElementById('voucher-dropzone');
  const voucherEmpty    = document.getElementById('voucher-empty');
  const voucherPreview  = document.getElementById('voucher-preview');
  const voucherUploading = document.getElementById('voucher-uploading');
  const voucherThumb    = document.getElementById('voucher-thumb');
  const voucherUrlInput = document.getElementById('voucher-url');
  const voucherBrowse   = document.getElementById('voucher-browse');
  const voucherRemove   = document.getElementById('voucher-remove');

  if (voucherBrowse) voucherBrowse.addEventListener('click', () => voucherFile?.click());

  if (voucherDropzone) {
    voucherDropzone.addEventListener('dragover', e => { e.preventDefault(); voucherDropzone.classList.add('dragover'); });
    voucherDropzone.addEventListener('dragleave', () => voucherDropzone.classList.remove('dragover'));
    voucherDropzone.addEventListener('drop', e => {
      e.preventDefault();
      voucherDropzone.classList.remove('dragover');
      const file = e.dataTransfer?.files?.[0];
      if (file) handleVoucherFile(file);
    });
  }

  if (voucherFile) {
    voucherFile.addEventListener('change', () => {
      const file = voucherFile.files?.[0];
      if (file) handleVoucherFile(file);
    });
  }

  if (voucherRemove) {
    voucherRemove.addEventListener('click', () => {
      voucherUrl = null;
      voucherUrlInput.value = '';
      voucherFile.value = '';
      voucherPreview?.classList.add('hidden');
      voucherEmpty?.classList.remove('hidden');
    });
  }

  async function handleVoucherFile(file) {
    const MAX_MB = 5;
    const allowed = ['image/jpeg','image/png','image/webp','application/pdf'];
    const errEl = document.getElementById('err-voucher');

    if (!allowed.includes(file.type)) {
      if (errEl) errEl.textContent = 'Formato no permitido. Usa JPG, PNG, WebP o PDF.';
      return;
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      if (errEl) errEl.textContent = `El archivo supera ${MAX_MB} MB.`;
      return;
    }
    if (errEl) errEl.textContent = '';

    voucherEmpty?.classList.add('hidden');
    voucherPreview?.classList.add('hidden');
    voucherUploading?.classList.remove('hidden');

    try {
      const fd = new FormData();
      fd.append('file', file);
      const uploadRes = await fetch(`${window.API_BASE}/api/checkout/voucher-upload`, {
        method: 'POST',
        body: fd,
      });

      if (!uploadRes.ok) {
        const err = await uploadRes.json().catch(() => ({}));
        throw new Error(err.error || 'Error al subir el archivo.');
      }

      const { public_url } = await uploadRes.json();

      voucherUrl = public_url;
      voucherUrlInput.value = public_url;

      if (file.type.startsWith('image/')) {
        const reader = new FileReader();
        reader.onload = e => { if (voucherThumb) voucherThumb.src = e.target.result; };
        reader.readAsDataURL(file);
      } else {
        if (voucherThumb) {
          voucherThumb.src = '';
          voucherThumb.alt = '';
          voucherThumb.style.display = 'none';
        }
      }

      voucherUploading?.classList.add('hidden');
      voucherPreview?.classList.remove('hidden');
      if (file.type === 'application/pdf') {
        const nameEl = voucherPreview?.querySelector('#voucher-filename');
        if (nameEl) nameEl.textContent = file.name;
      }

    } catch (err) {
      voucherUploading?.classList.add('hidden');
      voucherEmpty?.classList.remove('hidden');
      if (errEl) errEl.textContent = err.message || 'Error al subir el archivo. Intenta de nuevo.';
    }
  }

  // ── Medios de pago: solo los encendidos en el panel ─────────────────────────
  const instrucciones = document.getElementById('pay-instructions');
  const dato = (nombre, valor, copiar) => (valor ? `<tr><td>${nombre}</td><td>${escStr(valor)}${copiar ? ` <button type="button" class="pay-copy" data-copy="${escStr(copiar)}" aria-label="Copiar ${nombre}">Copiar</button>` : ''}</td></tr>` : '');
  const pasos = {
    transferencia: m => m.cuentas.map(c => `
      <div class="pay-instr-box bank-card">
        <div class="bank-card-header"><span class="bank-card-name">${escStr(c.bank_name)}</span>${c.currency ? `<span class="bank-card-currency">${escStr(c.currency)}</span>` : ''}</div>
        <table class="bank-table">${dato('Titular', c.holder)}${dato('N.º de cuenta', c.account, c.account)}${dato('CCI', c.cci, String(c.cci || '').replace(/\D/g, ''))}</table>
      </div>`).join(''),
    billetera: m => `
      <div class="pay-instr-box pay-wallet-box">
        ${m.qr_url ? `<div class="pay-wallet-qr"><img class="pay-qr-img" src="${escStr(m.qr_url)}" alt="Código QR de ${m.nombre}" /></div>` : ''}
        <div class="pay-wallet-info"><p class="pay-wallet-label">${m.qr_url ? 'Escanea el código o paga a este número' : `Paga con ${m.nombre} a este número`}</p>
          <p class="pay-account-num">${escStr(m.numero.replace(/(\d{3})(?=\d)/g, '$1 '))}</p>
          <button type="button" class="pay-copy" data-copy="${escStr(m.numero)}">Copiar número</button></div>
      </div>`,
    tarjeta: m => `
      <div class="pay-instr-box"><p>Paga en la página segura de tarjetas, guarda la constancia y vuelve aquí para adjuntarla.</p>
        <p><a class="pay-card-btn" href="${escStr(m.enlace)}" target="_blank" rel="noopener">Pagar con tarjeta</a></p></div>`,
  };
  let medio = null;

  function elegirMedio(m) {
    medio = m;
    instrucciones.innerHTML = (pasos[m.clave] || pasos.billetera)(m);
    document.querySelectorAll('.pay-method-opt').forEach(el => el.classList.toggle('selected', el.control.value === m.clave));
    document.getElementById('grupo-operacion').hidden = m.clave === 'tarjeta';
  }

  async function loadPaymentConfig() {
    try {
      const resp = await fetch(`${window.API_BASE}/api/payment-config`);
      if (!resp.ok) throw new Error();
      const { medios = [] } = await resp.json();
      if (!medios.length) throw new Error();
      const picker = document.getElementById('pay-picker');
      picker.hidden = medios.length < 2;
      picker.insertAdjacentHTML('beforeend', medios.map((m, i) =>
        `<label class="pay-method-opt"><input type="radio" name="pay_method" value="${m.clave}"${i ? '' : ' checked'} /> ${m.nombre}</label>`).join(''));
      picker.addEventListener('change', ev => elegirMedio(medios.find(m => m.clave === ev.target.value)));
      elegirMedio(medios[0]);
    } catch (_) {
      instrucciones.innerHTML = '<div class="pay-instr-box"><p>No pudimos cargar los datos de pago. Recarga la página o <a href="contacto.html">escríbenos</a>.</p></div>';
    }
  }

  instrucciones.addEventListener('click', async ev => {
    const boton = ev.target.closest('[data-copy]');
    if (!boton) return;
    const texto = boton.textContent;
    try { await navigator.clipboard.writeText(boton.dataset.copy); boton.textContent = 'Copiado'; } catch (_) { return; }
    setTimeout(() => { boton.textContent = texto; }, 2000);
  });

  function escStr(s) {
    return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }

  // Con el RUC completo se trae la razón social; si alguien ya la escribió, no se pisa
  const ruc = document.getElementById('taxpayer_ruc');
  const razon = document.getElementById('taxpayer_razon');
  const notaRuc = document.getElementById('nota-ruc');
  let razonPuesta = '';
  ruc.addEventListener('input', async () => {
    const numero = ruc.value.replace(/\D/g, '');
    notaRuc.textContent = '';
    if (razonPuesta && razon.value === razonPuesta) razon.value = '';
    razonPuesta = '';
    if (!persona || numero.length !== 11) return;
    const previa = persona.facturacion || {};
    const d = previa.ruc === numero ? previa : await window.sesion.llamar('/ruc', 'POST', { ruc: numero }).catch(() => ({}));
    if (numero !== ruc.value.replace(/\D/g, '')) return;
    if (d.razon_social && !razon.value) razon.value = razonPuesta = d.razon_social;
    notaRuc.textContent = d.aviso || '';
  });

  // ── Load course ─────────────────────────────────────────────────────────────
  // No impide comprar: también sirve para renovar
  async function avisarSiYaLoTiene() {
    const mio = await window.sesion.llamar(`/curso/${encodeURIComponent(slug)}`).catch(() => ({}));
    const [texto, enlace, url] = {
      activo: ['Ya tienes acceso a este curso.', 'Entrar al curso', mio.url],
      en_camino: ['Ya registraste una compra de este curso.', 'Ver su estado', 'cuenta.html#pagos'],
    }[mio.estado] || [];
    if (!texto) return;
    const aviso = document.getElementById('pagar-ya');
    aviso.querySelector('span').textContent = texto;
    aviso.querySelector('a').textContent = enlace;
    aviso.querySelector('a').href = url;
    aviso.hidden = false;
  }

  async function loadCourse() {
    if (!slug) { window.location.href = 'academia.html'; return; }

    try {
      const resp = await fetch(`${window.API_BASE}/api/courses/${encodeURIComponent(slug)}`);
      if (!resp.ok) throw new Error('not found');
      course = await resp.json();

      const bc = document.getElementById('breadcrumb-course');
      if (bc) { bc.textContent = course.title; bc.href = `curso.html?slug=${encodeURIComponent(slug)}`; }

      document.getElementById('summary-title').textContent   = course.title;
      document.getElementById('summary-price').textContent   = fmt(course.price);
      document.getElementById('summary-subtotal').textContent = fmt(course.price);
      document.getElementById('summary-total').textContent   = fmt(course.price);
      document.title = `Inscripción — ${course.title} | Akatdemy by Katarzyna`;

      const imgEl = document.getElementById('summary-img');
      if (course.image_url) {
        imgEl.src = course.image_url;
        imgEl.alt = course.title;
      } else {
        const thumb = document.querySelector('.summary-thumb');
        if (thumb) thumb.style.background = 'var(--brand-blue,#06186d)';
        imgEl.style.display = 'none';
      }

      if (course.original_price && course.original_price > course.price) {
        const orig = document.getElementById('summary-original');
        if (orig) { orig.textContent = fmt(course.original_price); orig.classList.remove('hidden'); }
      }

      btnPayText.textContent = `Confirmar inscripción · ${fmt(course.price)}`;

      summaryLoad.classList.add('hidden');
      summaryBody.classList.remove('hidden');
    } catch {
      window.location.href = 'academia.html';
    }
  }

  // ── Alumno: el de la sesión o el que se escribe ─────────────────────────────
  const alumno = campo => (persona ? persona[campo] || '' : document.getElementById(campo).value.trim());
  const correoAlumno = () => (persona ? persona.email : document.getElementById('student_email').value.trim().toLowerCase());

  async function loadPersona() {
    const ingresar = document.getElementById('pagar-ingresar');
    ingresar.href = `ingresar.html?volver=${encodeURIComponent(`/pagar.html?slug=${encodeURIComponent(slug)}`)}`;
    persona = await window.sesion.persona();
    if (persona) avisarSiYaLoTiene();
    if (!persona) return;
    document.getElementById('datos-alumno').classList.add('hidden');
    document.getElementById('pagar-cuenta').textContent = `Te inscribes como ${persona.nombres} ${persona.apellidos}, con el correo ${persona.email}.`;
    const dni = document.getElementById('taxpayer_id_boleta');
    if (persona.num_doc && !dni.value) {
      dni.value = persona.num_doc;
      document.getElementById('taxpayer_doc_type').value = persona.tipo_doc || 'DNI';
    }
    document.getElementById('grupo-celular').hidden = !!persona.celular;
    // Su última factura: la misma empresa, lista para usar
    const { tipo, ruc: suRuc, razon_social: suRazon } = persona.facturacion || {};
    if (suRuc && !ruc.value) { ruc.value = suRuc; razon.value = razonPuesta = suRazon; }
    if (suRuc && tipo === 'factura') document.querySelector('input[name="comprobante_type"][value="factura"]').click();
  }

  const numeroDoc = () => document.getElementById('taxpayer_id_boleta').value.replace(/[\s.-]/g, '').toUpperCase();

  // ── Validation ──────────────────────────────────────────────────────────────
  function validate() {
    let ok = true;
    const email  = document.getElementById('student_email');
    const email2 = document.getElementById('student_email2');
    const isFact = document.querySelector('input[name="comprobante_type"]:checked')?.value === 'factura';

    ['err-nombres','err-apellidos','err-email','err-email2','err-taxpayer-boleta','err-ruc','err-razon','err-voucher','err-celular']
      .forEach(id => { const el = document.getElementById(id); if (el) el.textContent = ''; });
    ['nombres','apellidos'].forEach(id => document.getElementById(id)?.classList.remove('invalid'));
    [email, email2, document.getElementById('celular')].forEach(el => el?.classList.remove('invalid'));
    document.getElementById('voucher-dropzone')?.classList.remove('invalid');

    if (!persona) {
      if (!alumno('nombres')) {
        setField('nombres', false, 'err-nombres', 'Escribe tus nombres.');
        ok = false;
      }
      if (!alumno('apellidos')) {
        setField('apellidos', false, 'err-apellidos', 'Escribe tus apellidos.');
        ok = false;
      }

      const emailVal = (email?.value || '').trim().toLowerCase();
      if (!emailVal || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(emailVal)) {
        setField('student_email', false, 'err-email', 'Ingresa un correo válido.');
        ok = false;
      }

      const email2Val = (email2?.value || '').trim().toLowerCase();
      if (emailVal !== email2Val) {
        setField('student_email2', false, 'err-email2', 'Los correos no coinciden.');
        ok = false;
      }
    }

    if (!isFact) {
      const esDni = document.getElementById('taxpayer_doc_type').value === 'DNI';
      const doc = numeroDoc();
      if (!(esDni ? /^\d{8}$/ : /^[A-Z0-9]{6,15}$/).test(doc)) {
        setField('taxpayer_id_boleta', false, 'err-taxpayer-boleta', esDni ? 'El DNI tiene 8 dígitos.' : 'Revisa el número de tu documento.');
        ok = false;
      }
    } else {
      const ruc = (document.getElementById('taxpayer_ruc')?.value || '').replace(/\D/g, '');
      if (!ruc || ruc.length !== 11) {
        setField('taxpayer_ruc', false, 'err-ruc', 'Ingresa un RUC válido (11 dígitos).');
        ok = false;
      }
      const razon = (document.getElementById('taxpayer_razon')?.value || '').trim();
      if (!razon) {
        setField('taxpayer_razon', false, 'err-razon', 'La razón social es requerida.');
        ok = false;
      }
    }

    if (!voucherUrl) {
      const errEl = document.getElementById('err-voucher');
      if (errEl) errEl.textContent = 'Debes adjuntar la constancia de pago.';
      document.getElementById('voucher-dropzone')?.classList.add('invalid');
      ok = false;
    }

    return ok;
  }

  // ── Form submit ──────────────────────────────────────────────────────────────
  if (!form) {
    console.error('[pagar] #pagar-form not found in DOM');
  } else {
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      clearError();
      if (!validate()) return;
      if (!course) { showError('Error cargando el curso. Recarga la página.'); return; }

      const isFact = document.querySelector('input[name="comprobante_type"]:checked')?.value === 'factura';
      const taxpayer_id   = isFact
        ? (document.getElementById('taxpayer_ruc')?.value || '').replace(/\D/g, '')
        : (document.getElementById('taxpayer_id_boleta')?.value || '').replace(/\D/g, '');
      const taxpayer_name = isFact
        ? (document.getElementById('taxpayer_razon')?.value || '').trim()
        : `${alumno('nombres')} ${alumno('apellidos')}`.trim();

      overlay?.classList.remove('hidden');
      btnPay.disabled = true;

      try {
        const resp = await fetch(`${window.API_BASE}/api/checkout`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            course_slug:        course.slug,
            nombres:            alumno('nombres'),
            apellidos:          alumno('apellidos'),
            student_email:      correoAlumno(),
            comprobante_type:   isFact ? 'factura' : 'boleta',
            taxpayer_id,
            taxpayer_doc_type:  document.getElementById('taxpayer_doc_type').value,
            taxpayer_name,
            payment_method:     medio?.clave,
            operation_number:   medio?.clave === 'tarjeta' ? undefined : document.getElementById('operation_number').value.trim() || undefined,
            celular:            persona?.celular ? undefined : document.getElementById('celular').value.trim() || undefined,
            voucher_url:        voucherUrl || undefined,
          }),
        });

        overlay?.classList.add('hidden');

        const data = await resp.json().catch(() => ({}));

        if (!resp.ok) {
          if (data.campo === 'celular') setField('celular', false, 'err-celular', data.error);
          showError(data.error || `Error ${resp.status} al procesar la solicitud.`);
          btnPay.disabled = false;
          return;
        }

        document.getElementById('success-order-ref').textContent  = data.order_ref || `#${data.order_id}`;
        document.getElementById('success-course-name').textContent = data.course_title || course.title;
        document.getElementById('success-email-addr').textContent  =
          correoAlumno();

        form.classList.add('hidden');
        successBox.classList.remove('hidden');
        successBox.scrollIntoView({ behavior: 'smooth', block: 'start' });

        document.querySelectorAll('.pagar-step').forEach(s => {
          s.classList.add('done');
          s.classList.remove('active');
        });

      } catch (err) {
        overlay?.classList.add('hidden');
        showError('Hubo un problema de conexión. Intenta nuevamente.');
        btnPay.disabled = false;
      }
    });
  }

  loadPersona();
  loadCourse();
  loadPaymentConfig();
})();
