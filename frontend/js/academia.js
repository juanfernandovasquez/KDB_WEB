/* Academia page — course catalog + dynamic page content */
(function () {
  const grid = document.getElementById('courses-grid');
  const loading = document.getElementById('courses-loading');
  const empty = document.getElementById('courses-empty');
  const filtersContainer = document.getElementById('academia-filters');

  let allCourses = [];
  var _catMap = {};

  function statNumHtml(num) {
    var s = escHtml(num || '');
    var m = s.match(/^(\d[\d,\.]*)([+%].*)$/);
    if (m) return m[1] + '<span class="stat-suffix">' + m[2] + '</span>';
    return s;
  }

  function parseAcJson(htmlStr) {
    try {
      var parsed = JSON.parse(htmlStr || '{}');
      if (Array.isArray(parsed)) return { stats: parsed };
      return parsed || {};
    } catch (_) { return {}; }
  }

  async function loadPageContent() {
    var data = {};
    try {
      var res = await fetch(window.API_BASE + '/api/page/academia');
      if (res.ok) data = await res.json();
    } catch (_) {}

    var ac = parseAcJson((data.story || {}).html);

    // ── Encabezado ──
    var catalog = ac.catalog || {};
    if (catalog.title) document.querySelector('.catalog-hero h1').textContent = catalog.title;
    if (catalog.text != null) document.querySelector('.catalog-hero p').textContent = catalog.text;

    // ── Cifras ──
    var stats = (ac.stats || []).filter(function (s) { return s.num || s.label; });
    document.getElementById('academia-stats').innerHTML = stats.map(function (s, i) {
      var div = '<div class="academia-stat"><span class="stat-num">' + statNumHtml(s.num) + '</span><span class="stat-label">' + escHtml(s.label) + '</span></div>';
      return (i > 0 ? '<div class="academia-stat-div"></div>' : '') + div;
    }).join('');
    document.querySelector('.ac-stats-bar').hidden = !stats.length;

    // ── Testimonios ──
    if (Array.isArray(ac.testimonials)) {
      document.querySelector('.ac-testimonials').hidden = !ac.testimonials.length;
      document.querySelector('.ac-testimonials-grid').innerHTML = ac.testimonials.map(function (t) {
        return '<div class="ac-testimonial-card">' +
          '<p class="ac-testimonial-text">"' + escHtml(t.text) + '"</p>' +
          '<div class="ac-testimonial-author">' +
            '<div class="ac-testimonial-avatar">' + escHtml((t.author || 'A').charAt(0).toUpperCase()) + '</div>' +
            '<div>' +
              '<strong>' + escHtml(t.author) + '</strong>' +
              '<span>' + escHtml(t.role) + '</span>' +
            '</div>' +
          '</div>' +
        '</div>';
      }).join('');
    }
  }

  loadPageContent();

  function categoryLabel(cat) {
    return _catMap[cat] || cat || 'General';
  }

  async function loadCategories() {
    try {
      var res = await fetch(window.API_BASE + '/api/courses/categories');
      if (!res.ok) return;
      var cats = await res.json();
      _catMap = {};
      cats.forEach(function(c) { _catMap[c.slug] = c.label; });
      // Remove existing category filter buttons (keep "Todos")
      if (filtersContainer) {
        filtersContainer.querySelectorAll('.filter-btn[data-cat]:not([data-cat=""])').forEach(function(b) { b.remove(); });
        cats.forEach(function(c) {
          var btn = document.createElement('button');
          btn.className = 'filter-btn';
          btn.dataset.cat = c.slug;
          btn.textContent = c.label;
          filtersContainer.appendChild(btn);
        });
      }
    } catch (_) {}
  }

  function renderCourses(courses) {
    grid.querySelectorAll('.course-card').forEach(function (c) { c.remove(); });

    if (!courses.length) {
      empty.classList.remove('hidden');
      return;
    }
    empty.classList.add('hidden');

    courses.forEach(function (course) {
      var card = document.createElement('article');
      card.className = 'course-card';

      var img = course.image_url
        ? '<img src="' + escHtml(course.image_url) + '" alt="' + escHtml(course.title) + '" loading="lazy" />'
        : '<div style="background:var(--brand-blue);height:100%;"></div>';

      var originalPrice = course.original_price
        ? '<span class="price-original">S/ ' + Number(course.original_price).toFixed(0) + '</span>'
        : '';

      var duration = course.duration
        ? '<span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>' + escHtml(course.duration) + '</span>'
        : '';

      var level = course.level
        ? '<span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/></svg>' + escHtml(course.level) + '</span>'
        : '';

      var desc = String(course.subtitle || course.description || '');
      card.innerHTML =
        '<div class="course-card-thumb">' + img +
          '<span class="course-card-category">' + escHtml(categoryLabel(course.category)) + '</span>' +
        '</div>' +
        '<div class="course-card-body">' +
          '<h3 class="course-card-title">' + escHtml(course.title) + '</h3>' +
          '<div class="course-card-meta">' + duration + level + '</div>' +
          '<p class="course-card-desc">' + escHtml(desc.slice(0, 120)) + (desc.length > 120 ? '…' : '') + '</p>' +
          '<div class="course-card-footer">' +
            '<div class="course-card-price">' +
              '<span class="price-currency">PEN</span>' +
              '<span class="price-amount">S/ ' + Number(course.price).toFixed(0) + '</span>' +
              originalPrice +
            '</div>' +
            '<div class="course-card-actions">' +
              '<a href="curso.html?slug=' + encodeURIComponent(course.slug) + '" class="btn-card-detail">Ver más</a>' +
              '<a href="pagar.html?slug=' + encodeURIComponent(course.slug) + '" class="btn-card-buy">Comprar</a>' +
            '</div>' +
          '</div>' +
        '</div>';

      var detailUrl = 'curso.html?slug=' + encodeURIComponent(course.slug);
      card.style.cursor = 'pointer';
      card.addEventListener('click', function (e) {
        if (!e.target.closest('.btn-card-buy')) {
          window.location.href = detailUrl;
        }
      });

      grid.appendChild(card);
    });
  }

  function applyFilter(cat) {
    var filtered = cat ? allCourses.filter(function (c) { return c.category === cat; }) : allCourses;
    renderCourses(filtered);
  }

  async function loadCourses() {
    try {
      var resp = await fetch(window.API_BASE + '/api/courses');
      if (!resp.ok) throw new Error('api error');
      allCourses = await resp.json();
      loading.classList.add('hidden');
      // academia.html?cat=slug abre el catálogo ya filtrado
      var initialCat = new URLSearchParams(window.location.search).get('cat') || '';
      var initialBtn = filtersContainer && Array.from(filtersContainer.querySelectorAll('.filter-btn'))
        .find(function (b) { return b.dataset.cat === initialCat; });
      if (initialCat && initialBtn) initialBtn.click();
      else renderCourses(allCourses);
    } catch (_) {
      loading.classList.add('hidden');
      empty.classList.remove('hidden');
      empty.querySelector('p').textContent = 'No se pudieron cargar los cursos. Inténtalo de nuevo.';
    }
  }

  if (filtersContainer) {
    filtersContainer.addEventListener('click', function(e) {
      var btn = e.target.closest('.filter-btn');
      if (!btn) return;
      filtersContainer.querySelectorAll('.filter-btn').forEach(function(b) { b.classList.remove('active'); });
      btn.classList.add('active');
      applyFilter(btn.dataset.cat || '');
    });
  }

  function escHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  async function init() {
    await loadCategories();
    loadCourses();
  }
  init();
})();
