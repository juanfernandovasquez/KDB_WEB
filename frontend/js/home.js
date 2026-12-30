/* Portada: lee y pinta el contenido editable desde el panel.
   El HTML de index.html y partials/footer.html trae los textos por defecto;
   lo guardado en el panel (página "home", campo story.html como JSON) los reemplaza. */
(function () {
  const ICONS = {
    online: ['Online y a tu ritmo', '<path d="M1.5 8.500L11 4l9.500 4.500L11 13z"/><path d="M1.500 8.500v5.500M5 10.500v4.500c1.500 1.700 3.500 2.500 6 2.600"/><circle cx="18" cy="17.500" r="4.300"/><path d="M18 15.300v2.400l1.500.9"/>'],
    chat: ['Conversación', '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'],
    certificado: ['Certificado', '<path d="M12 1.800l2 1.500 2.500-.1.800 2.400 2 1.500-.8 2.400.8 2.400-2 1.500-.8 2.400-2.500-.1-2 1.500-2-1.500-2.500.1-.8-2.400-2-1.500.8-2.400-.8-2.400 2-1.500.8-2.400 2.500.1z"/><circle cx="12" cy="9.500" r="3.400"/><path d="M8 16v6.500l4-2 4 2V16"/>'],
    docentes: ['Docentes', '<path d="M22 10v6M2 10l10-5 10 5-10 5z"/><path d="M6 12v5c3 3 9 3 12 0v-5"/>'],
    reloj: ['Tiempo', '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>'],
    escudo: ['Respaldo', '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'],
    monitor: ['Pantalla', '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>'],
    archivo: ['Material', '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>'],
    estrella: ['Calidad', '<path d="M12 2l3.090 6.260L22 9.270l-5 4.870 1.180 6.880L12 17.770l-6.180 3.250L7 14.140 2 9.270l6.910-1.010z"/>'],
    personas: ['Comunidad', '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.870M16 3.130a4 4 0 0 1 0 7.750"/>'],
    check: ['Logro', '<path d="M20 6L9 17l-5-5"/>'],
    rayo: ['Rapidez', '<path d="M13 2L3 14h9l-1 8 10-12h-9z"/>'],
  };
  const CHECK_SVG = '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="10" fill="#946725"/><path d="M5.500 10.300l3 3 6-6.500" fill="none" stroke="#fff" stroke-width="1.600" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  const iconSvg = (key) => `<svg viewBox="0 0 24 24" aria-hidden="true">${(ICONS[key] || ICONS.estrella)[1]}</svg>`;
  const text = (root, sel) => (root.querySelector(sel)?.textContent || '').trim();
  const attr = (root, sel, name) => root.querySelector(sel)?.getAttribute(name) || '';

  // Contenido actual de un documento (la página ya cargada o el HTML por defecto)
  function read(root) {
    return {
      hero: {
        title: text(root, '.home-hero h1'),
        text: text(root, '.home-hero p'),
        btn_label: text(root, '.home-hero-btn'),
        btn_href: attr(root, '.home-hero-btn', 'href'),
        image_url: attr(root, '.home-hero-photo img', 'src'),
        image_alt: attr(root, '.home-hero-photo img', 'alt'),
      },
      intro: {
        title: text(root, '.home-intro h2'),
        text: text(root, '.home-intro-copy > p'),
        image_url: attr(root, '.home-intro-photo img', 'src'),
        image_alt: attr(root, '.home-intro-photo img', 'alt'),
        bullets: Array.from(root.querySelectorAll('.home-intro li')).map((li) => li.textContent.trim()),
      },
      mission: { title: text(root, '.home-mission h2'), text: text(root, '.home-mission p') },
      vision: { title: text(root, '.home-vision h2'), text: text(root, '.home-vision p') },
      benefits: {
        title: text(root, '.home-benefits > h2'),
        items: Array.from(root.querySelectorAll('.home-benefit')).map((el) => ({
          icon: el.dataset.icon || 'estrella',
          title: text(el, 'h3'),
          text: text(el, 'p'),
        })),
      },
    };
  }

  function setText(sel, value) {
    const el = document.querySelector(sel);
    if (!el || value == null) return;
    el.textContent = value;
    el.hidden = !value;
  }

  function setImage(sel, url, alt) {
    const img = document.querySelector(sel);
    if (!img || !url) return;
    if (img.getAttribute('src') !== url) {
      img.src = url;
      img.removeAttribute('width');
      img.removeAttribute('height');
    }
    img.alt = alt || '';
  }

  function render(content) {
    const { hero = {}, intro = {}, mission = {}, vision = {}, benefits = {}, cta } = content;

    setText('.home-hero h1', hero.title);
    setText('.home-hero p', hero.text);
    setText('.home-hero-btn', hero.btn_label);
    window.setSafeHref(document.querySelector('.home-hero-btn'), hero.btn_href);
    setImage('.home-hero-photo img', hero.image_url, hero.image_alt);

    setText('.home-intro h2', intro.title);
    setText('.home-intro-copy > p', intro.text);
    setImage('.home-intro-photo img', intro.image_url, intro.image_alt);
    if (Array.isArray(intro.bullets)) {
      document.querySelector('.home-intro ul').replaceChildren(...intro.bullets.map((bullet) => {
        const li = document.createElement('li');
        li.innerHTML = `${CHECK_SVG}<span></span>`;
        li.lastElementChild.textContent = bullet;
        return li;
      }));
    }

    setText('.home-mission h2', mission.title);
    setText('.home-mission p', mission.text);
    setText('.home-vision h2', vision.title);
    setText('.home-vision p', vision.text);

    setText('.home-benefits > h2', benefits.title);
    if (Array.isArray(benefits.items)) {
      document.querySelector('.home-benefits').hidden = !benefits.items.length;
      document.querySelector('.home-benefits-grid').replaceChildren(...benefits.items.map((item) => {
        const card = document.createElement('article');
        card.className = 'home-benefit';
        card.dataset.icon = item.icon;
        card.innerHTML = `<span class="home-benefit-icon">${iconSvg(item.icon)}</span><h3></h3><p></p>`;
        card.querySelector('h3').textContent = item.title;
        card.querySelector('p').textContent = item.text;
        return card;
      }));
    }

    window.renderFooterCta(cta);
  }

  window.HomePage = { ICONS, iconSvg, read, render };

  if (document.body?.dataset.page === 'home') {
    // page-reveal.js espera esta promesa para no mostrar primero los textos por defecto
    window.pageContentReady = window.loadHomeContent().then((content) => {
      if (content) render(content);
    }).catch((err) => console.error('No se pudo cargar el contenido de la portada', err));
  }
})();
