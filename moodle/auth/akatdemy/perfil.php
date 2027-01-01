<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.

// Mi perfil dentro del Moodle: muestra la misma página de la web, con las secciones que se arman en su panel.
require('../../config.php');
require_once($CFG->dirroot . '/auth/akatdemy/auth.php');

$ver = optional_param('ver', 'cursos', PARAM_ALPHANUM);
$url = new moodle_url('/auth/akatdemy/perfil.php', ['ver' => $ver]);
$PAGE->set_url($url);
$PAGE->set_context(context_system::instance());
$PAGE->set_pagelayout('standard');
$PAGE->set_title(get_string('miperfil', 'auth_akatdemy'));
require_login(null, false);

$sitio = rtrim((string) get_config('auth_akatdemy', 'sitio'), '/');
$entrar = new moodle_url('/auth/akatdemy/entrar.php', ['destino' => $url->out_as_local_url(false)]);
if (!is_siteadmin() && empty($SESSION->akatdemy)) {
    redirect($entrar);
}

echo $OUTPUT->header();
if (is_siteadmin()) {
    echo $OUTPUT->notification(get_string('soloalumnos', 'auth_akatdemy'), 'info', false);
    echo html_writer::link($sitio . '/admin/?section=perfil', get_string('editarperfil', 'auth_akatdemy'), ['class' => 'btn btn-primary']);
    echo $OUTPUT->footer();
    die;
}
$marco = (new moodle_url($sitio . '/cuenta.html', ['en' => 'moodle', 'u' => $USER->id]))->out(false) . '#' . $ver;
echo html_writer::tag('iframe', '', ['id' => 'akatdemy-perfil', 'src' => $marco, 'title' => get_string('miperfil', 'auth_akatdemy')]);
$datos = json_encode(['sitio' => $sitio, 'entrar' => $entrar->out(false)], JSON_HEX_TAG | JSON_UNESCAPED_SLASHES);
echo <<<HTML
<script>
(() => {
  const { sitio, entrar } = $datos;
  const marco = document.getElementById('akatdemy-perfil');
  window.addEventListener('message', (ev) => {
    if (ev.origin !== sitio || ev.source !== marco.contentWindow) return;
    if (ev.data.alto) marco.style.height = Math.ceil(ev.data.alto) + 'px';
    // La sesión de la web terminó o es de otra persona: se vuelve a preguntar, una vez
    if (ev.data.ingresar && Date.now() - Number(sessionStorage.getItem('akatdemy') || 0) > 20000) {
      sessionStorage.setItem('akatdemy', Date.now());
      location.assign(entrar);
    }
  });
})();
</script>
HTML;
echo $OUTPUT->footer();
