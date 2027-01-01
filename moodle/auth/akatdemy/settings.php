<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.
defined('MOODLE_INTERNAL') || die();

if ($ADMIN->fulltree) {
    $settings->add(new admin_setting_configtext('auth_akatdemy/sitio', get_string('sitio', 'auth_akatdemy'),
        get_string('sitio_desc', 'auth_akatdemy'), 'https://katarzyna.pe', PARAM_URL));
    $settings->add(new admin_setting_configpasswordunmask('auth_akatdemy/secreto', get_string('secreto', 'auth_akatdemy'),
        get_string('secreto_desc', 'auth_akatdemy'), ''));
    $settings->add(new admin_setting_configcheckbox('auth_akatdemy/pausada', get_string('pausada', 'auth_akatdemy'),
        get_string('pausada_desc', 'auth_akatdemy'), 0));
}
