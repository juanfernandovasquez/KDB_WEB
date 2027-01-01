<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.
defined('MOODLE_INTERNAL') || die();

require_once($CFG->libdir . '/authlib.php');

/**
 * La contraseña vive en katarzyna.pe. El Moodle manda allá a quien no ingresó y
 * recibe un código de un solo uso (ver entrar.php).
 */
class auth_plugin_akatdemy extends auth_plugin_base {

    public function __construct() {
        $this->authtype = 'akatdemy';
        $this->config = get_config('auth_akatdemy');
    }

    /** La contraseña solo existe en la web: el formulario del Moodle y su aplicación móvil la consultan allí. */
    public function user_login($username, $password) {
        global $CFG, $DB;

        $usuario = $DB->get_record('user', ['username' => $username, 'mnethostid' => $CFG->mnet_localhost_id, 'auth' => 'akatdemy', 'deleted' => 0], 'id');
        if (!$usuario || !self::lista() || $password === '') {
            return false;
        }
        $respuesta = self::preguntar('/api/moodle/clave', ['moodle_user_id' => (int) $usuario->id, 'clave' => $password]);
        return !empty($respuesta->valida);
    }

    /** Petición a la web con el secreto compartido. */
    public static function preguntar(string $ruta, array $datos): ?stdClass {
        global $CFG;
        require_once($CFG->libdir . '/filelib.php');

        $config = get_config('auth_akatdemy');
        $curl = new curl();
        $curl->setHeader(['Content-Type: application/json', 'X-Akatdemy-Secret: ' . $config->secreto]);
        $respuesta = json_decode($curl->post(rtrim($config->sitio, '/') . $ruta, json_encode($datos), ['CURLOPT_TIMEOUT' => 15]));
        return $respuesta instanceof stdClass ? $respuesta : null;
    }

    /** Guarda la huella de la contraseña usada: si algún día se quita el plugin, el alumno puede seguir entrando. */
    public function prevent_local_passwords() {
        return false;
    }

    public function is_internal() {
        return false;
    }

    public function can_change_password() {
        return true;
    }

    public function change_password_url() {
        return new moodle_url(rtrim($this->config->sitio ?? '', '/') . '/cuenta.html#datos');
    }

    /** Lleva a la web a quien llega sin sesión. /login/index.php?manual=1 muestra el formulario del Moodle. */
    public function loginpage_hook() {
        global $SESSION;

        if (!self::lista() || !empty($this->config->pausada) || optional_param('manual', 0, PARAM_BOOL) || data_submitted()
                || !empty($SESSION->loginerrormsg)) {
            return;
        }
        $destino = '/auth/akatdemy/perfil.php';
        if (!empty($SESSION->wantsurl)) {
            $destino = self::destino(str_replace((new moodle_url('/'))->out(false), '/', $SESSION->wantsurl));
        }
        redirect(new moodle_url('/auth/akatdemy/entrar.php', ['destino' => $destino]));
    }

    /** Al salir del Moodle se vuelve a Mi cuenta, no al formulario de ingreso. */
    public function logoutpage_hook() {
        global $redirect, $SESSION;

        if (self::lista() && !empty($SESSION->akatdemy)) {
            $redirect = rtrim($this->config->sitio, '/') . '/index.html';
        }
    }

    /** ¿Están la dirección de la web y el secreto? */
    public static function lista(): bool {
        $config = get_config('auth_akatdemy');
        return !empty($config->sitio) && strlen($config->secreto ?? '') >= 32;
    }

    /** Solo rutas de este Moodle. */
    public static function destino(string $valor): string {
        return preg_match('~^/(?![/\\\\])[\w\-./?=&%]*$~', $valor) ? $valor : '/auth/akatdemy/perfil.php';
    }
}
