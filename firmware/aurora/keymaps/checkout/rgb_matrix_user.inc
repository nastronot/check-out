// SPDX-License-Identifier: GPL-2.0-or-later
// check-out's one effect: each key in its stored colour, scaled by its level
// and by the pad's brightness (VIA brightness, capped at the 200 maximum).
RGB_MATRIX_EFFECT(per_key)
#ifdef RGB_MATRIX_CUSTOM_EFFECT_IMPLS
#    include "checkout_lights.h"

static bool per_key(effect_params_t *params) {
    RGB_MATRIX_USE_LIMITS(led_min, led_max);
    uint8_t master = rgb_matrix_get_val();
    for (uint8_t key = 0; key < CHECKOUT_KEYS; key++) {
        uint8_t i = checkout_led_for(key);
        if (i < led_min || i >= led_max) continue;
        key_light_t k = checkout_key_lights[key];
        uint8_t     s = scale8(k.level, master);
        rgb_matrix_set_color(i, scale8(k.r, s), scale8(k.g, s), scale8(k.b, s));
    }
    return rgb_matrix_check_finished_leds(led_max);
}
#endif
