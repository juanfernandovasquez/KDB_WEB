<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.

// Quien cierra su sesión en la web pasa por aquí para cerrar también la del Moodle.
require('../../config.php');
require_once($CFG->dirroot . '/auth/akatdemy/auth.php');

if (isloggedin() && !empty($SESSION->akatdemy)) {
    require_logout();
}
redirect(auth_plugin_akatdemy::lista() ? get_config('auth_akatdemy', 'sitio') : $CFG->wwwroot);
