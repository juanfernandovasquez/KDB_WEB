<?php
// Tema de Akatdemy, hijo de Boost. Licencia GPL v3 o posterior.
defined('MOODLE_INTERNAL') || die();

/** Variables propias, Boost y retoques, en ese orden. */
function theme_akatdemy_scss(): string {
    global $CFG;

    return file_get_contents(__DIR__ . '/scss/antes.scss')
        . file_get_contents($CFG->dirroot . '/theme/boost/scss/preset/default.scss')
        . file_get_contents(__DIR__ . '/scss/despues.scss');
}

/**
 * Quien viene de la web tiene un menú corto que lo devuelve a su cuenta.
 * Solo cambia en su visita: la configuración del Moodle y el menú de los administradores quedan igual.
 */
function theme_akatdemy_page_init(moodle_page $page) {
    global $CFG, $SESSION;

    $page->requires->css(new moodle_url('https://fonts.googleapis.com/css2?family=Montserrat:wght@400;500;600;700&display=swap'));
    // Los estilos del diseño anterior siguen guardados en «HTML adicional», pero con este tema no se cargan.
    if (strpos((string) ($CFG->additionalhtmlhead ?? ''), 'id="kdb-custom"') !== false) {
        $CFG->additionalhtmlhead = '';
    }
    $sitio = rtrim((string) get_config('auth_akatdemy', 'sitio'), '/');
    if (empty($SESSION->akatdemy) || $sitio === '') {
        return;
    }
    $perfil = '/auth/akatdemy/perfil.php';
    $page->theme->removedprimarynavitems = ['home', 'myhome', 'courses'];
    $CFG->custommenuitems = "Mis cursos|$perfil?ver=cursos\nMás cursos|$sitio/academia.html";
    $CFG->customusermenuitems = "Mi perfil|$perfil?ver=datos\nMis pagos|$perfil?ver=pagos\nMis facturas|$perfil?ver=comprobantes";
    $page->add_body_class('akatdemy-alumno');
}
