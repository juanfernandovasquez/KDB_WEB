<?php
// Ingreso único con la cuenta de Akatdemy (katarzyna.pe). Licencia GPL v3 o posterior.
namespace auth_akatdemy\privacy;

/** No guarda datos personales. */
class provider implements \core_privacy\local\metadata\null_provider {
    public static function get_reason(): string {
        return 'privacy:metadata';
    }
}
