async function loadHeader() {
  const target = document.getElementById('site-header');
  if (!target) return;
  const session = hasSession();
  const pages = await fetchPageVisibility();
  const resp = await fetch('./partials/header.html', { cache: 'no-cache' });
  const html = await resp.text();
  target.outerHTML = html;
  applySession(session);
  initHeaderEvents();
  if (pages) {
    window.pageVisibility = pages;
    applyPageVisibility(pages);
  } else {
    await applyPageVisibility();
  }
  applyActiveNavState();
  initCookieBanner();
  applyFavicon();
  updateCourseMenu();
  setupGlobalImageReveal(document);
}

// Con sesión abierta el menú ofrece "Mi cuenta" en vez de ingresar o registrarse
async function hasSession() {
  try {
    if (window.sesion) return await window.sesion.persona();
    const res = await fetch(`${window.API_BASE || ''}/api/cuenta`, { credentials: 'same-origin' });
    return res.ok && (await res.json()).persona;
  } catch (_) {
    return false;
  }
}

async function applySession(session) {
  const persona = await session;
  if (!persona) return;
  showSession(persona);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) recheckSession(); });
  window.addEventListener('pageshow', (ev) => { if (ev.persisted) recheckSession(); });
}

function showSession(persona) {
  // El panel y el aula solo se escriben en la página de quien es del equipo
  document.querySelectorAll('[data-equipo]').forEach((el) => {
    el.hidden = !persona?.equipo;
    el.replaceChildren();
    if (!persona?.equipo) return;
    const titulo = document.createElement('p');
    titulo.textContent = 'Equipo';
    el.append(titulo, ...[['Panel de administración', '/admin/'], ['Aula virtual', persona.aula]].filter(([, href]) => href).map(([texto, href]) => {
      const a = document.createElement('a');
      a.textContent = texto;
      a.href = href;
      return a;
    }));
  });
  const nombre = (persona?.nombres || '').trim().split(/\s+/)[0];
  document.querySelectorAll('[data-nombre]').forEach((el) => { el.textContent = nombre || 'Mi cuenta'; });
  document.querySelectorAll('[data-inicial]').forEach((el) => { el.textContent = (nombre || persona?.email || '').charAt(0).toUpperCase(); });
  document.querySelectorAll('[data-sin-sesion]').forEach((el) => { el.hidden = !!persona; });
  document.querySelectorAll('[data-con-sesion]').forEach((el) => { el.hidden = !persona; });
}

// Si se salió desde el panel, el Moodle u otra pestaña, esta también lo muestra
async function recheckSession() {
  try {
    const res = await fetch(`${window.API_BASE || ''}/api/cuenta`, { credentials: 'same-origin', cache: 'no-store' });
    if (!res.ok) return;
    const { persona } = await res.json();
    if (!persona && document.getElementById('cu-salir')) location.reload(); // Mi cuenta tiene datos personales a la vista
    else showSession(persona);
  } catch (_) { /* sin conexión se deja como está */ }
}

function initAccountMenu() {
  const boton = document.getElementById('cuenta-boton');
  const menu = document.getElementById('cuenta-menu');
  const abrir = (si) => {
    menu.hidden = !si;
    boton.setAttribute('aria-expanded', String(si));
  };
  boton?.addEventListener('click', () => abrir(menu.hidden));
  document.addEventListener('click', (ev) => { if (menu && !ev.target.closest('.ak-cuenta')) abrir(false); });
  document.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape' || !menu || menu.hidden) return;
    abrir(false);
    boton.focus();
  });
  document.querySelectorAll('[data-salir]').forEach((el) => el.addEventListener('click', async () => {
    el.disabled = true;
    try {
      const res = await fetch(`${window.API_BASE || ''}/api/cuenta/salir`, {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: '{}',
      });
      if (!res.ok) throw new Error();
      location.assign((await res.json()).destino);
    } catch (_) {
      el.disabled = false;
      el.textContent = 'No se pudo cerrar. Intenta otra vez';
    }
  }));
}

function initHeaderEvents() {
  initAccountMenu();
  const menuBtn = document.getElementById('menu-btn');
  const sidePanel = document.getElementById('side-panel');
  const closeBtn = document.getElementById('close-btn');

  const closeMenu = () => {
    sidePanel?.classList.remove('show');
    closeBtn?.classList.remove('show');
    if (menuBtn) menuBtn.setAttribute('aria-expanded', 'false');
  };

  const openMenu = () => {
    sidePanel?.classList.add('show');
    closeBtn?.classList.add('show');
    if (menuBtn) menuBtn.setAttribute('aria-expanded', 'true');
  };

  menuBtn?.addEventListener('click', () => {
    if (sidePanel?.classList.contains('show')) {
      closeMenu();
    } else {
      openMenu();
    }
  });

  closeBtn?.addEventListener('click', () => {
    closeMenu();
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') closeMenu();
  });

  sidePanel?.addEventListener('click', (ev) => {
    if (ev.target.closest('a')) {
      closeMenu();
    }
  });
}

// Categorías de cursos en el menú "Cursos"
async function updateCourseMenu() {
  const menus = document.querySelectorAll('[data-course-menu]');
  if (!menus.length || window.pageVisibility?.academia === false) return;
  try {
    const base = window.API_BASE || '';
    const [catRes, courseRes] = await Promise.all([
      fetch(`${base}/api/courses/categories`),
      fetch(`${base}/api/courses`),
    ]);
    if (!catRes.ok || !courseRes.ok) return;
    const used = new Set((await courseRes.json()).map((course) => course.category));
    const categories = (await catRes.json()).filter((category) => used.has(category.slug));
    menus.forEach((menu) => {
      categories.forEach((category) => {
        const link = document.createElement('a');
        link.href = `academia.html?cat=${encodeURIComponent(category.slug)}`;
        link.textContent = category.label;
        menu.appendChild(link);
      });
    });
  } catch (_) {
    // si la API falla queda el enlace a todos los cursos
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
  } catch (_) {
    // ignore
  }
  return window.companyInfo || {};
}

async function applyFavicon() {
  const info = await fetchCompanyData();
  if (info?.favicon_url) setFavicon(info.favicon_url);
}

function setFavicon(url) {
  if (!url) return;
  const head = document.head || document.getElementsByTagName('head')[0];
  if (!head) return;
  let link = head.querySelector('link[rel="icon"]');
  if (!link) {
    link = document.createElement('link');
    link.rel = 'icon';
    head.appendChild(link);
  }
  link.href = url;
}

async function fetchPageVisibility() {
  try {
    const base = window.API_BASE || '';
    const res = await fetch(`${base}/api/pages`);
    if (!res.ok) return;
    const data = await res.json();
    return data.pages || {};
  } catch (_) {
    // ignore visibility failures
  }
}

function applyPageVisibility(pagesOverride) {
  const pages = pagesOverride || window.pageVisibility || {};
  document.querySelectorAll('[data-page-key]').forEach((el) => {
    const key = el.dataset.pageKey;
    if (!key) return;
    if (pages[key] === false) {
      el.style.display = 'none';
      el.setAttribute('aria-hidden', 'true');
    }
  });
}

function applyActiveNavState() {
  const page = document.body?.dataset?.page?.replace('kdbweb-detail', 'kdbweb');
  if (!page) return;
  document.querySelectorAll('.main-nav a[data-page-key], .side-panel a[data-page-key]').forEach((el) => {
    el.classList.toggle('is-active', el.dataset.pageKey === page);
  });
}

const COOKIE_CONSENT_NAME = 'kdb_cookie_consent';
const COOKIE_CONSENT_VALUE = 'accepted';
const COOKIE_CONSENT_DAYS = 180;
const COOKIE_BANNER_DELAY_MS = 15000;

function getCookie(name) {
  const pairs = (document.cookie || '').split(';').map((c) => c.trim());
  for (const pair of pairs) {
    if (!pair) continue;
    const idx = pair.indexOf('=');
    const key = idx >= 0 ? pair.slice(0, idx) : pair;
    if (decodeURIComponent(key) === name) {
      return decodeURIComponent(pair.slice(idx + 1));
    }
  }
  return '';
}

function setCookie(name, value, days) {
  const date = new Date();
  date.setTime(date.getTime() + days * 24 * 60 * 60 * 1000);
  const expires = `expires=${date.toUTCString()}`;
  const secure = window.location.protocol === 'https:' ? '; Secure' : '';
  document.cookie = `${encodeURIComponent(name)}=${encodeURIComponent(value)}; ${expires}; path=/; SameSite=Lax${secure}`;
}

function initCookieBanner() {
  if (!document.body) return;
  if (getCookie(COOKIE_CONSENT_NAME) === COOKIE_CONSENT_VALUE) return;
  if (document.getElementById('cookie-banner')) return;

  const banner = document.createElement('div');
  banner.id = 'cookie-banner';
  banner.className = 'cookie-banner';
  banner.setAttribute('role', 'dialog');
  banner.setAttribute('aria-label', 'Aviso de cookies');
  banner.innerHTML = `
    <div class="cookie-banner-content">
      <div class="cookie-text">
        <strong>Cookies</strong>
        <p>Usamos cookies para mejorar tu experiencia. Al continuar aceptas nuestra <a href="cookies.html">Politica de cookies</a> y <a href="privacidad.html">Politica de privacidad</a>.</p>
      </div>
      <div class="cookie-actions">
        <button type="button" class="cookie-accept" data-action="cookie-accept">Aceptar</button>
        <button type="button" class="cookie-close" data-action="cookie-close" aria-label="Cerrar">X</button>
      </div>
    </div>
  `;
  document.body.appendChild(banner);
  document.body.classList.add('cookie-banner-visible');
  const revealBanner = () => {
    const height = banner.offsetHeight || 0;
    document.documentElement.style.setProperty('--cookie-banner-height', `${height}px`);
    banner.classList.add('is-visible');
  };
  const scheduleReveal = () => {
    window.setTimeout(revealBanner, COOKIE_BANNER_DELAY_MS);
  };

  if (document.readyState === 'complete') {
    scheduleReveal();
  } else {
    window.addEventListener('load', scheduleReveal, { once: true });
  }

  const hideBanner = (persist) => {
    if (persist) {
      setCookie(COOKIE_CONSENT_NAME, COOKIE_CONSENT_VALUE, COOKIE_CONSENT_DAYS);
    }
    banner.classList.remove('is-visible');
    banner.classList.add('is-hidden');
    document.body.classList.remove('cookie-banner-visible');
    document.documentElement.style.setProperty('--cookie-banner-height', '0px');
    window.setTimeout(() => banner.remove(), 240);
  };

  const acceptBtn = banner.querySelector('[data-action="cookie-accept"]');
  const closeBtn = banner.querySelector('[data-action="cookie-close"]');
  acceptBtn?.addEventListener('click', () => hideBanner(true));
  closeBtn?.addEventListener('click', () => hideBanner(true));
}

function setupGlobalImageReveal(root = document) {
  const revealImage = (img) => {
    if (!img || img.dataset.revealBound === '1') return;
    img.dataset.revealBound = '1';
    img.classList.add('image-reveal');
    const show = () => img.classList.add('is-loaded');
    if (img.complete && img.naturalWidth > 0) {
      requestAnimationFrame(show);
      return;
    }
    img.addEventListener('load', () => requestAnimationFrame(show), { once: true });
    img.addEventListener('error', show, { once: true });
  };

  root.querySelectorAll('img').forEach(revealImage);

  if (document.body && !document.body.__imageRevealObserver) {
    const observer = new MutationObserver((mutations) => {
      mutations.forEach((mutation) => {
        mutation.addedNodes.forEach((node) => {
          if (!(node instanceof Element)) return;
          if (node.tagName === 'IMG') revealImage(node);
          node.querySelectorAll?.('img').forEach(revealImage);
        });
      });
    });
    observer.observe(document.body, { childList: true, subtree: true });
    document.body.__imageRevealObserver = observer;
  }
}

document.addEventListener('DOMContentLoaded', loadHeader);
