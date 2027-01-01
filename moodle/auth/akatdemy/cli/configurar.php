<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.

// Activa o revierte el plugin y el tema. El secreto se lee de la entrada estándar, no de los argumentos:
//   php auth/akatdemy/cli/configurar.php --sitio=https://katarzyna.pe < archivo-con-el-secreto
//   php auth/akatdemy/cli/configurar.php --revertir
define('CLI_SCRIPT', true);
require(__DIR__ . '/../../../config.php');
require_once($CFG->libdir . '/clilib.php');

[$opciones] = cli_get_params(['sitio' => '', 'revertir' => false]);
$bloqueos = ['field_lock_firstname', 'field_lock_lastname', 'field_lock_email'];
$activos = array_filter(explode(',', $CFG->auth));

if ($opciones['revertir']) {
    $previo = json_decode((string) get_config('auth_akatdemy', 'previo'), true) ?: cli_error('No hay una configuración anterior guardada.');
    set_config('theme', $previo['tema']);
    set_config('auth', implode(',', array_diff($activos, ['akatdemy'])));
    foreach ($bloqueos as $b) {
        set_config($b, $previo[$b] ?: 'unlocked', 'auth_manual');
    }
    unset_config('previo', 'auth_akatdemy');
    // La huella de cada contraseña sigue guardada: vuelven a entrar por el Moodle.
    $DB->set_field('user', 'auth', 'manual', ['auth' => 'akatdemy']);
} else {
    $secreto = trim((string) fgets(STDIN));
    if (!preg_match('~^https://[\w.-]+$~', $opciones['sitio']) || strlen($secreto) < 32) {
        cli_error('Falta --sitio=https://… o un secreto de 32 caracteres en la entrada.');
    }
    if (!get_config('auth_akatdemy', 'previo')) {
        $previo = ['tema' => $CFG->theme];
        foreach ($bloqueos as $b) {
            $previo[$b] = get_config('auth_manual', $b);
        }
        set_config('previo', json_encode($previo), 'auth_akatdemy');
    }
    set_config('sitio', $opciones['sitio'], 'auth_akatdemy');
    set_config('secreto', $secreto, 'auth_akatdemy');
    set_config('auth', implode(',', array_unique([...$activos, 'akatdemy'])));
    set_config('theme', 'akatdemy');
    // El nombre y el correo se cambian en la web, que los trae aquí.
    foreach ($bloqueos as $b) {
        set_config($b, 'locked', 'auth_manual');
        set_config($b, 'locked', 'auth_akatdemy');
    }
}
\core\session\manager::gc();
purge_all_caches();
cli_writeln("Tema: {$CFG->theme}. Ingreso: {$CFG->auth}.");
