<?php
// Tema de Akatdemy, hijo de Boost. Licencia GPL v3 o posterior.
defined('MOODLE_INTERNAL') || die();

require_once(__DIR__ . '/lib.php');

$THEME->name = 'akatdemy';
$THEME->parents = ['boost'];
$THEME->sheets = [];
$THEME->editor_sheets = [];
$THEME->editor_scss = ['editor'];
$THEME->usefallback = true;
$THEME->enable_dock = false;
$THEME->yuicssmodules = [];
$THEME->rendererfactory = 'theme_overridden_renderer_factory';
$THEME->requiredblocks = '';
$THEME->addblockposition = BLOCK_ADDBLOCK_POSITION_FLATNAV;
$THEME->iconsystem = \core\output\icon_system::FONTAWESOME;
$THEME->haseditswitch = true;
$THEME->usescourseindex = true;
// La cabecera ya dice el nombre de la actividad: no se repite debajo (como en Boost; esto no se hereda).
$THEME->activityheaderconfig = ['notitle' => true];
// Solo el estilo base de Boost: el CSS adicional que tenía configurado no se hereda.
$THEME->scss = fn($theme) => theme_akatdemy_scss();
