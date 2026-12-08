// check-out firmware for the momokai Aurora: per-key colour and level.
// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once

#include <stdint.h>

// VIA custom channel 0, this value id = "key light". check-out's via.py
// (KEY_LIGHT_ID) sends exactly this; tests compare the two.
#define CHECKOUT_KEY_LIGHT 0x01
// The RGB-matrix mode number of the per_key effect: check-out sends it to turn
// the lights on (checkout/bumpbar_pads.py AURORA.lights_on_effect). keymap.c
// asserts it at build time.
#define CHECKOUT_PER_KEY_MODE 2
#define CHECKOUT_KEYS 6

typedef struct {
    uint8_t r, g, b, level;
} key_light_t;

extern key_light_t checkout_key_lights[CHECKOUT_KEYS];

// The LED under key n (k1-k3 top row, k4-k6 bottom row).
uint8_t checkout_led_for(uint8_t key);
