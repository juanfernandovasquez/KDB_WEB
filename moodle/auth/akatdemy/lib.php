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

/**
 * «Salir» en una pestaña cuya sesión del Moodle ya venció: el Moodle no avisa a los métodos de ingreso,
 * así que se cierra aquí la web. Sin esto volvería a entrar solo.
 */
function auth_akatdemy_after_config() {
    global $CFG, $SCRIPT;

    if ($SCRIPT !== '/login/logout.php' || CLI_SCRIPT || isloggedin()) {
        return;
    }
    require_once($CFG->dirroot . '/auth/akatdemy/auth.php');
    if (is_enabled_auth('akatdemy') && auth_plugin_akatdemy::lista()) {
        redirect(auth_plugin_akatdemy::salida());
    }
}
