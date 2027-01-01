<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.

// Quien cierra su sesión en la web o en el panel pasa por aquí para cerrar también la del Moodle.
require('../../config.php');
require_once($CFG->dirroot . '/auth/akatdemy/auth.php');

if (isloggedin()) {
    require_logout();
}
$vuelta = optional_param('a', '', PARAM_ALPHA) === 'panel' ? '/admin/' : '/index.html';
redirect(auth_plugin_akatdemy::lista() ? rtrim(get_config('auth_akatdemy', 'sitio'), '/') . $vuelta : $CFG->wwwroot);
