<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.
defined('MOODLE_INTERNAL') || die();

/**
 * Quien viene de la web tiene una sola página de cursos y perfil: la nuestra (perfil.php).
 * Los administradores y quien ingresa de otra forma siguen viendo las páginas del Moodle.
 */
function auth_akatdemy_after_require_login() {
    global $SCRIPT, $SESSION, $USER;

    if (empty($SESSION->akatdemy) || AJAX_SCRIPT || CLI_SCRIPT || ($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET') {
        return;
    }
    $ver = ['/my/courses.php' => 'cursos', '/my/index.php' => 'cursos'][$SCRIPT] ?? null;
    if (in_array($SCRIPT, ['/user/profile.php', '/user/view.php', '/user/edit.php'])
            && in_array(optional_param('id', 0, PARAM_INT), [0, (int) $USER->id])) {
        $ver = 'datos';
    }
    if ($ver) {
        redirect(new moodle_url('/auth/akatdemy/perfil.php', ['ver' => $ver]));
    }
}
