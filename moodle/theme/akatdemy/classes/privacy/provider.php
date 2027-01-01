<?php
// Tema de Akatdemy, hijo de Boost. Licencia GPL v3 o posterior.
namespace theme_akatdemy\privacy;

/** No guarda datos personales. */
class provider implements \core_privacy\local\metadata\null_provider {
    public static function get_reason(): string {
        return 'privacy:metadata';
    }
}
