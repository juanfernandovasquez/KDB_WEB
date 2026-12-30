// Contenido editable de la portada; también trae la llamada final del pie
window.loadHomeContent = function () {
  window.homeContentRequest = window.homeContentRequest || fetch(`${window.API_BASE || ''}/api/page/home`)
    .then((res) => (res.ok ? res.json() : null))
    .then((page) => {
      try {
        const data = JSON.parse(page?.story?.html || '');
        return data && data.hero ? data : null;
      } catch (_) {
        return null;
      }
    });
  return window.homeContentRequest;
};

window.setSafeHref = function (el, href) {
  if (!el || !href) return;
  const isScript = /^[\s\u0000-\u001f]*(javascript|data|vbscript):/i.test(href);
  if (!isScript) el.setAttribute('href', href);
};

window.renderFooterCta = function (cta) {
  const box = document.querySelector('.ak-cta');
  if (!box || !cta) return;
  box.querySelector('h2').textContent = cta.title || '';
  box.querySelector('p').textContent = cta.text || '';
  [['.ak-cta-gold', cta.btn1_label, cta.btn1_href], ['.ak-cta-outline', cta.btn2_label, cta.btn2_href]].forEach(([sel, label, href]) => {
    const btn = box.querySelector(sel);
    btn.textContent = label || '';
    btn.hidden = !label;
    window.setSafeHref(btn, href);
  });
};

async function loadFooter() {
  const target = document.getElementById('site-footer');
  if (!target) return;
  const resp = await fetch('./partials/footer.html', { cache: 'no-cache' });
  const html = await resp.text();
  target.outerHTML = html;
  if (document.body.hasAttribute('data-footer-cta')) {
    window.loadHomeContent().then((content) => window.renderFooterCta(content?.cta)).catch(() => {});
  }
  await populateFooter();
  await applyFooterVisibility();
  window.dispatchEvent(new CustomEvent('footer:loaded'));
}

async function populateFooter() {
  const info = await fetchCompanyData();
  const footer = document.querySelector('footer');
  if (!footer) return;
  const setText = (id, value) => {
    const el = document.getElementById(id);
    if (el && value) el.textContent = value;
  };
  // Solo enlaza las redes que tienen una URL real cargada en el panel
  const setLink = (id, href) => {
    const el = document.getElementById(id);
    if (!el || !/^https?:/.test(href || '')) return;
    el.href = href;
    // Instagram y TikTok muestran el usuario que viene en el enlace
    const label = el.querySelector('span');
    const user = new URL(href).pathname.split('/').filter(Boolean)[0];
    if (label && user) label.textContent = `@${user.replace(/^@/, '')}`;
  };

  setText('footer-address', info.address);
  setText('footer-phone', info.phone);
  setText('footer-email', info.email);

  const phoneDigits = (info.phone || '').replace(/\D/g, '');
  if (phoneDigits) {
    document.getElementById('footer-phone').href = `tel:+${phoneDigits}`;
    document.getElementById('whatsapp-btn').href = `https://wa.me/${phoneDigits}`;
  }
  if (info.email) document.getElementById('footer-email').href = `mailto:${info.email}`;

  setLink('footer-linkedin', info.linkedin);
  setLink('footer-instagram', info.instagram);
  setLink('footer-tiktok', info.tiktok);

  const brochureBtn = document.getElementById('footer-brochure-btn');
  if (brochureBtn) {
    if (info.brochure_url) {
      brochureBtn.href = info.brochure_url;
      brochureBtn.style.display = '';
    } else {
      brochureBtn.style.display = 'none';
    }
  }
}

async function fetchCompanyData() {
  try {
    if (window.apiClient?.getCompany) {
      return await window.apiClient.getCompany();
    }
    const base = window.API_BASE || '';
    const res = await fetch(`${base}/api/company`);
    if (res.ok) {
      return await res.json();
    }
  } catch (e) {
    // fallback
  }
  return window.companyInfo || {};
}

async function applyFooterVisibility() {
  const footer = document.querySelector('footer');
  if (!footer) return;
  try {
    const pages = window.pageVisibility || await fetchPageVisibility();
    if (!pages) return;
    footer.querySelectorAll('[data-page-key]').forEach((el) => {
      const key = el.dataset.pageKey;
      if (!key) return;
      if (pages[key] === false) {
        el.style.display = 'none';
        el.setAttribute('aria-hidden', 'true');
      }
    });
  } catch (_) {
    // ignore visibility failures
  }
}

async function fetchPageVisibility() {
  try {
    const base = window.API_BASE || '';
    const res = await fetch(`${base}/api/pages`);
    if (!res.ok) return null;
    const data = await res.json();
    return data.pages || null;
  } catch (_) {
    return null;
  }
}

document.addEventListener('DOMContentLoaded', loadFooter);
