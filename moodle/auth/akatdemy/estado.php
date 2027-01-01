<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.

// De servidor a servidor y solo de lectura: matrículas, último acceso y avance de los usuarios pedidos.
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
$ids = array_slice(array_filter(array_map('intval', (array) ($pedido->usuarios ?? []))), 0, 200);
if (!$ids) {
    die('{"usuarios":[]}');
}

[$en, $params] = $DB->get_in_or_equal($ids, SQL_PARAMS_NAMED);
$usuarios = [];
foreach ($DB->get_records_select('user', "id $en AND deleted = 0", $params, '', 'id') as $u) {
    $usuarios[$u->id] = [];
}
$filas = $DB->get_records_sql("SELECT ue.id, ue.userid, ue.status, ue.timestart, ue.timeend, e.status AS metodo, e.courseid, ul.timeaccess
      FROM {user_enrolments} ue
      JOIN {enrol} e ON e.id = ue.enrolid
      JOIN {course} c ON c.id = e.courseid AND c.visible = 1
 LEFT JOIN {user_lastaccess} ul ON ul.userid = ue.userid AND ul.courseid = e.courseid
     WHERE ue.userid $en", $params);
foreach ($filas as $f) {
    if (!isset($usuarios[$f->userid])) {
        continue;
    }
    $activa = $f->status == ENROL_USER_ACTIVE && $f->metodo == ENROL_INSTANCE_ENABLED;
    $previa = $usuarios[$f->userid][$f->courseid] ?? null;
    // Con dos matrículas en el mismo curso vale la que da más acceso; fin 0 es sin límite.
    if ($previa && [$previa['activa'], $previa['fin'] ?: PHP_INT_MAX] >= [$activa, (int) $f->timeend ?: PHP_INT_MAX]) {
        continue;
    }
    $curso = get_course($f->courseid);
    $avance = \core_completion\progress::get_course_progress_percentage($curso, $f->userid);
    $usuarios[$f->userid][$f->courseid] = [
        'curso' => (int) $f->courseid,
        'titulo' => format_string($curso->fullname, true, ['context' => context_course::instance($curso->id), 'escape' => false]),
        'inicio' => (int) $f->timestart, 'fin' => (int) $f->timeend, 'activa' => $activa,
        'ultimo_acceso' => $f->timeaccess ? (int) $f->timeaccess : null,
        // Sin actividades con seguimiento no hay avance que mostrar.
        'avance' => $avance === null ? null : (int) floor($avance),
    ];
}
$salida = [];
foreach ($usuarios as $id => $cursos) {
    $salida[] = ['id' => $id, 'admin' => is_siteadmin($id), 'cursos' => array_values($cursos)];
}
echo json_encode(['usuarios' => $salida]);
