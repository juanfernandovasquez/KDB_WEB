(function () {
  function reveal() {
    // Si la página carga contenido del panel lo espera, pero nunca más de 1 segundo
    const timeout = new Promise(function (resolve) { setTimeout(resolve, 1000); });
    Promise.race([window.pageContentReady, timeout]).then(function () {
      requestAnimationFrame(function () {
        document.body.classList.add('page-ready');
      });
    });
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', reveal);
  } else {
    reveal();
  }
})();
