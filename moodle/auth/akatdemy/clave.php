<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.

// De servidor a servidor: comprueba la contraseña que el alumno ya tenía en el Moodle, la primera vez que entra en la web.
define('NO_MOODLE_COOKIES', true);
define('AJAX_SCRIPT', true);
require('../../config.php');
require_once($CFG->dirroot . '/auth/akatdemy/auth.php');

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

$recibido = $_SERVER['HTTP_X_AKATDEMY_SECRET'] ?? '';
if (!is_enabled_auth('akatdemy') || !auth_plugin_akatdemy::lista() || !hash_equals(get_config('auth_akatdemy', 'secreto'), $recibido)) {
    http_response_code(403);
    die('{}');
}
$pedido = json_decode(file_get_contents('php://input'));
$correo = core_text::strtolower(trim((string) ($pedido->email ?? '')));
$clave = (string) ($pedido->clave ?? '');

$usuarios = $correo === '' || $clave === '' ? [] : $DB->get_records_select('user',
    'LOWER(email) = :correo AND deleted = 0 AND suspended = 0 AND confirmed = 1 AND mnethostid = :host',
    ['correo' => $correo, 'host' => $CFG->mnet_localhost_id], '', '*', 0, 2);
$usuario = count($usuarios) === 1 ? reset($usuarios) : null;
// Los administradores ingresan solo por el Moodle.
if ($usuario && (isguestuser($usuario) || is_siteadmin($usuario) || !in_array($usuario->auth, ['manual', 'email']) || login_is_lockedout($usuario))) {
    $usuario = null;
}
if ($usuario && !validate_internal_user_password($usuario, $clave)) {
    login_attempt_failed($usuario);
    $usuario = null;
}
if (!$usuario) {
    die('{"usuario":null}');
}
login_attempt_valid($usuario);
echo json_encode(['usuario' => ['id' => (int) $usuario->id, 'nombres' => $usuario->firstname, 'apellidos' => $usuario->lastname]]);
