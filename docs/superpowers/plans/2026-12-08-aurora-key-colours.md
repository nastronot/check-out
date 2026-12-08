# Aurora per-key colour Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Each Aurora key gets its own colour and brightness, set from the bump bar page and stored on the pad by custom QMK firmware.

**Architecture:** A QMK keymap in `firmware/aurora/` adds one VIA custom-channel value (key light) and a `per_key` RGB-matrix effect; `via.py` gains exactly those commands; the map file's `lights` becomes `{on, brightness, keys}`; `LightsSync`, the API and the page follow.

**Tech Stack:** QMK (C, AVR, Docker `ghcr.io/qmk/qmk_cli`), Python 3, FastAPI, Svelte/TS, pytest, vitest.

**Spec:** `docs/superpowers/specs/2026-12-08-aurora-key-colours-design.md`

## Global Constraints

- `via.py` may send only: `01`; `07/08` channel 3 value ids 1–2; `09` channel 3; `07/08/09` channel 0 value id 1. A test pins it.
- Custom channel 0, value id `0x01`; set `07 00 01 key r g b level`; get `08 00 01 key` → reply[4:8]; save `09 00 01`.
- `per_key` mode number = 2 (compile-time assert); effect 0 = off.
- Lights shape: `{"on": bool, "brightness": int 0-255, "keys": {k1..k6: {"color": "#rrggbb", "level": int 0-255}}}`, exact keys.
- Keys F13–F18: k1–k3 matrix row 1 cols 0–2, k4–k6 row 2 cols 0–2. LED for key n = `g_led_config.matrix_co[1 + n/3][n%3]`.
- QMK pinned at `261e936c14c7b732a2fd6c9bd2a5ac4f405a987f`.
- M4220 unchanged. Version 1.13.0.

## Review Focus

1. Pad still on old firmware → `lights_error` names the firmware, keys keep working, nothing is set.
2. A stored v1.12 lights block → set aside, key map kept, a new save replaces it.
3. Brightness read-back differs from what was written (VIA scales by 200) → no save loop each tick.
4. A key index or value id out of range never reaches the wire (gate) and the firmware answers `FF`.
5. The page with no stored lights → shows what the pad has, first edit stores a complete valid block.

---

### Task 1: Firmware

**Files:** Create `firmware/aurora/keymaps/checkout/{keymap.c,config.h,rules.mk,rgb_matrix_user.inc,checkout_lights.h}`, `firmware/build.sh`, `firmware/README.md`; Modify `.gitignore` (`firmware/build/`, `bumpbar-*.json`); Test `tests/test_firmware.py`.

**Interfaces:** Produces the wire contract in Global Constraints.

- [ ] Write `tests/test_firmware.py`: `test_keymap_sends_f13_to_f18` (LAYOUT args = KC_MUTE, KC_F13..KC_F18), `test_value_id_matches_via` (`CHECKOUT_KEY_LIGHT` == `via.KEY_LIGHT_ID`), `test_per_key_mode_matches_pad` (the static assert's number == `AURORA.lights_on_effect`), `test_build_script_pins_qmk` (QMK_REF in build.sh), `test_build_script_is_bash_clean`. Run: FAIL (files missing).
- [ ] Write the keymap files and `build.sh`. Run `firmware/build.sh`. Expected: "firmware size is fine", hex in `firmware/build/`.
- [ ] Run tests: PASS (the via/pad constants come in Tasks 2–3; mark those two tests' imports to fail until then, or land them with Task 3). Commit.

### Task 2: via.py

**Files:** Modify `checkout/via.py`, `tests/test_via.py`.

**Interfaces:** Produces `KEY_LIGHT_ID = 0x01`, `Via.get_master() -> {"effect": int, "brightness": int}`, `set_master(effect: int | None = None, brightness: int | None = None)`, `save_master()`, `get_key(n) -> (r, g, b, level)`, `set_key(n, r, g, b, level)`, `save_keys()`, `NoKeyLights(ViaError)`. Removes `get_lights/set_lights/save_lights`.

- [ ] Tests: packets for each method; `test_gate_*` refuses channel 3 ids 3–4, channel 0 id ≠ 1, key ≥ 6 before writing; `test_get_key_unhandled_names_firmware`. FAIL → implement → PASS → commit.

### Task 3: Pad + map

**Files:** Modify `checkout/bumpbar_pads.py`, `checkout/bumpbar_map.py`, `tests/test_bumpbar_pads.py`, `tests/test_bumpbar_map.py`.

**Interfaces:** `Pad.lights_on_effect: int | None` (AURORA 2, M4220 None), `has_lights`; `Effect` removed; `bumpbar_map.validate_lights` new shape; `default_lights(pad) -> dict` (on, 200, all white 255).

- [ ] Tests: valid shape; missing key / extra key / bad hex / level 256 / bool → MapError; v1.12 block is stale (set aside). FAIL → implement → PASS → commit.

### Task 4: LightsSync

**Files:** Modify `checkout/bumpbar.py`, `tests/test_bumpbar.py`.

- [ ] Tests: connect reads master + 6 keys into status; apply sends only changed keys then ONE `save_keys`; on/brightness change → `set_master` + ONE `save_master`; no change → nothing sent; old firmware → `lights_error` with "firmware", keys still handled; brightness read back as 199 after writing 255 → no second write on the next tick. FAIL → implement → PASS → commit.

### Task 5: Web API

**Files:** Modify `web/app.py` (if needed), `tests/test_web_bumpbar.py`.

- [ ] Tests: PUT lights new shape 200; old shape 400; GET info has `has_lights` and no `effects`. FAIL → implement → PASS → commit.

### Task 6: Page

**Files:** Modify `ui/src/lib/bumpbar.ts`, `ui/src/lib/api.ts`, `ui/src/lib/components/BumpBarPage.svelte`, `ui/src/test/bumpbar.test.ts`.

**Interfaces:** `BumpLights`, `defaultLights(pad)`, `withKey(l, id, patch)`, `keyCss(l, id) -> string` (`rgb()` of colour × level × brightness / 255², `transparent`/dark when off).

- [ ] vitest for helpers FAIL → implement → PASS; Lights group = On + Brightness; editor Colour + Brightness; drawing tint. svelte-check 0, build clean, screenshots 2048×1030 + 1080×1920 (wait for data before the shot). Commit.

### Task 7: Docs + version

**Files:** `docs/hardware.md`, `CLAUDE.md`, `README.md`, `firmware/README.md`, `checkout/__init__.py`, `ui/package.json`.

- [ ] Version 1.13.0; flashing runbook; full suite green. Commit.

### Task 8 (after review): flash at work with Matt

- [ ] Dump, bootmagic, flash, verify each key's colour from the page, keys F13–F18, knob.
