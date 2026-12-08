// check-out firmware for the momokai Aurora. Built from the upstream VIA keymap
// (qmk_userspace_via keyboards/momokai/aurora/keymaps/via, Copyright 2023 QMK).
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Keys send F13-F18 (check-out's bump bar service reads them; nothing on the
// desktop binds them). The knob stays the desktop's: push Mute, turn volume.
// Lights: one VIA custom value (channel 0, id CHECKOUT_KEY_LIGHT) sets, reads
// and saves each key's colour and level; the per_key effect draws them.

#include QMK_KEYBOARD_H
#include "via.h"
#include "checkout_lights.h"

const uint16_t PROGMEM keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    [0] = LAYOUT(KC_MUTE, KC_F13, KC_F14, KC_F15, KC_F16, KC_F17, KC_F18),
};

#if defined(ENCODER_MAP_ENABLE)
const uint16_t PROGMEM encoder_map[][NUM_ENCODERS][NUM_DIRECTIONS] = {
    [0] = {ENCODER_CCW_CW(KC_VOLD, KC_VOLU)},
};
#endif

_Static_assert(RGB_MATRIX_CUSTOM_per_key == CHECKOUT_PER_KEY_MODE, "per_key must be mode 2: check-out sends that number");
_Static_assert(sizeof(key_light_t) * CHECKOUT_KEYS == EECONFIG_USER_DATA_SIZE, "EEPROM block must hold the six keys");

key_light_t checkout_key_lights[CHECKOUT_KEYS];

uint8_t checkout_led_for(uint8_t key) {
    return g_led_config.matrix_co[1 + key / 3][key % 3];
}

// A fresh or reset EEPROM: every key white at full level.
void eeconfig_init_user_datablock(void) {
    for (uint8_t i = 0; i < CHECKOUT_KEYS; i++) {
        checkout_key_lights[i] = (key_light_t){255, 255, 255, 255};
    }
    eeconfig_update_user_datablock(checkout_key_lights, 0, sizeof(checkout_key_lights));
}

void keyboard_post_init_user(void) {
    eeconfig_read_user_datablock(checkout_key_lights, 0, sizeof(checkout_key_lights));
}

// data = [command, channel, value id, key, r, g, b, level, ...]. Anything not
// ours answers id_unhandled, like the default handler.
void via_custom_value_command_kb(uint8_t *data, uint8_t length) {
    (void)length; // always the 32-byte raw HID report: data[0..7] is in bounds
    uint8_t *command = &data[0];
    uint8_t  key     = data[3];
    if (data[1] != id_custom_channel || data[2] != CHECKOUT_KEY_LIGHT) {
        *command = id_unhandled;
        return;
    }
    switch (*command) {
        case id_custom_set_value:
            if (key >= CHECKOUT_KEYS) break;
            checkout_key_lights[key] = (key_light_t){data[4], data[5], data[6], data[7]};
            return;
        case id_custom_get_value:
            if (key >= CHECKOUT_KEYS) break;
            data[4] = checkout_key_lights[key].r;
            data[5] = checkout_key_lights[key].g;
            data[6] = checkout_key_lights[key].b;
            data[7] = checkout_key_lights[key].level;
            return;
        case id_custom_save:
            eeconfig_update_user_datablock(checkout_key_lights, 0, sizeof(checkout_key_lights));
            return;
    }
    *command = id_unhandled;
}
