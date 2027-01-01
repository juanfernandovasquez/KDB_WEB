<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.

require('../../config.php');
require_once($CFG->dirroot . '/auth/akatdemy/auth.php');

$codigo = optional_param('code', '', PARAM_ALPHANUMEXT);
$estado = optional_param('state', '', PARAM_ALPHANUM);
$destino = auth_plugin_akatdemy::destino(optional_param('destino', '', PARAM_RAW_TRIMMED));

$PAGE->set_url('/auth/akatdemy/entrar.php');
$PAGE->set_context(context_system::instance());

if (!is_enabled_auth('akatdemy') || !auth_plugin_akatdemy::lista()) {
    redirect(new moodle_url('/login/index.php', ['manual' => 1]));
}
$config = get_config('auth_akatdemy');
$sitio = rtrim($config->sitio, '/');

// «Mi perfil» es de los alumnos: quien administra entra a sus cursos del Moodle.
$deadmin = strpos($destino, '/auth/akatdemy/perfil.php') === 0 ? '/my/courses.php' : $destino;

if ($codigo === '') {
    // Aunque ya haya sesión se vuelve a preguntar a la web: en una computadora compartida puede ser otra persona.
    if (is_siteadmin()) {
        redirect(new moodle_url($deadmin));
    }
    // El estado queda en la sesión: un enlace preparado por otra persona no sirve para ingresar.
    $SESSION->akatdemy_estado = random_string(32);
    redirect(new moodle_url($sitio . '/api/cuenta/moodle', ['state' => $SESSION->akatdemy_estado, 'destino' => $destino]));
}

$esperado = $SESSION->akatdemy_estado ?? '';
unset($SESSION->akatdemy_estado);
if ($esperado === '' || !hash_equals($esperado, $estado)) {
    redirect(new moodle_url($sitio . '/cuenta.html'));
}

$respuesta = auth_plugin_akatdemy::preguntar('/api/moodle/canje', ['code' => $codigo]);
$usuario = empty($respuesta->moodle_user_id) ? false : $DB->get_record('user', [
    'id' => (int) $respuesta->moodle_user_id, 'deleted' => 0, 'suspended' => 0, 'mnethostid' => $CFG->mnet_localhost_id,
]);

// Un administrador entra desde la web solo si ella lo confirma: es súper del panel y acaba de escribir su contraseña.
if (!$usuario || isguestuser($usuario) || (is_siteadmin($usuario) && empty($respuesta->admin))) {
    redirect(new moodle_url($sitio . '/cuenta.html', ['aviso' => $usuario && is_siteadmin($usuario) ? 'admin' : 'moodle']));
}

if (isloggedin() && !isguestuser() && $USER->id != $usuario->id) {
    require_logout();
    redirect(new moodle_url('/auth/akatdemy/entrar.php', ['destino' => $destino]));
}
if ($USER->id != $usuario->id) {
    complete_user_login($usuario);
}
$SESSION->akatdemy = true;
$SESSION->akatdemy_equipo = !empty($respuesta->equipo);
redirect(new moodle_url(is_siteadmin() ? $deadmin : $destino));
