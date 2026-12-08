# Aurora per-key colour and brightness — design

Approved by Matt in conversation, 2026-12-08 ("2a", "proceed", per-key brightness
added on request). Builds on `2026-12-04-aurora-pad-design.md` (v1.12.0).

## Intent

Matt sets each of the Aurora's six keys to its own colour and its own brightness from
the bump bar page, next to that key's action. He does not care about lighting
effects; colour and brightness are what matter. The pad keeps the look with
check-out stopped and across replugs.

## Why firmware

The factory firmware's VIA lighting channel holds ONE colour, brightness, effect and
speed for the whole pad; no stock VIA command sets one key. The pad runs QMK
(ATmega32U4, `atmel-dfu` bootloader, upstream `keyboards/momokai/aurora`), so we
build our own firmware with one extra command.

## Approaches

1. **Colours fixed in firmware** — simplest, but every change is a reflash and the
   page cannot edit them. Rejected: Matt wants it in the bump bar config.
2. **Firmware command + page editor (chosen, "2a")** — per-key colours replace the
   effects; set from the page; stored on the pad.
   - (b) per-key colours layered on an animated effect — rejected: more firmware,
     more flash, and Matt does not want effects.

## Goals

- Each key: a colour (`#rrggbb`) and a level (0–255), edited in the key's editor.
- One pad-wide On switch and master Brightness; a key shows at
  `colour × level × master` (master capped by the firmware's 200/255 maximum).
- The page's drawing shows each key in its colour.
- Stored on the pad (EEPROM): survives replug and check-out being down.
- Old firmware: the page says "the pad's firmware has no per-key colour"; keys
  keep working.

## Non-goals / anti-goals

- No effects, speed, hue/sat controls (removed from the page).
- No colour on the M4220 (it has no lights).
- **No new kind of VIA command** in `via.py` beyond the custom channel's one value
  id: anything else could rewrite the keymap, wipe EEPROM or enter the bootloader.

## Firmware (`firmware/aurora/`)

- A QMK keymap `checkout` built from the upstream VIA keymap: `VIA_ENABLE`, LTO,
  encoder map. Keys **F13–F18** baked in at today's positions (top row k1–k3, bottom
  k4–k6); knob push = Mute, turn = Volume Down/Up. Flashing resets VIA's stored
  keymap, so the firmware must carry them.
- All 26 animations removed; one custom effect `per_key` (QMK
  `RGB_MATRIX_CUSTOM_USER`) is the default mode. A compile-time assert pins its
  mode number (2), which check-out sends to turn the lights on.
- Per-key data: 6 × (r, g, b, level) = 24 bytes in QMK's EEPROM user datablock;
  default white, level 255; written only on save.
- Protocol on VIA's custom channel 0, value id 0x01 ("key light"), 32-byte packets:
  - set `07 00 01 key r g b level` (not saved)
  - get `08 00 01 key` → reply bytes 4–7 = r g b level
  - save `09 00 01` → EEPROM
  - key ≥ 6, another value id, or another command → `FF` (unhandled).
- Master brightness and on/off stay on VIA's RGB-matrix channel 3 (brightness id 1,
  effect id 2: 0 = off, 2 = per_key), already allowed.
- Built by `firmware/build.sh` in the `ghcr.io/qmk/qmk_cli` container against a
  **pinned QMK commit**; nothing installed on the host. Output in
  `firmware/build/` (git-ignored). Size check: factory VIA build is 23,974/28,672
  bytes; removing animations frees more than the feature needs.

## check-out

- `bumpbar_pads.Pad`: `effects` is replaced by `lights_on_effect: int | None` (the
  RGB-matrix mode meaning "on"; None = no lights).
- Map file `lights`: `{"on": bool, "brightness": 0-255, "keys": {"k1": {"color":
  "#rrggbb", "level": 0-255}, … all six}}`. Exact keys; anything else is a MapError.
  The v1.12 shape is stale and is set aside by the existing stale-lights rule.
- `via.py`: `get_master/set_master/save_master` (channel 3, ids 1–2 only) and
  `get_key/set_key/save_keys` (channel 0, id 1 only). The gate pins exactly these.
  An unhandled reply to `get_key` raises "the pad's firmware has no per-key colour".
- `LightsSync`: on connect reads master + six keys; sends only what differs; saves
  channel 3 if on/brightness changed and channel 0 if any key changed, once each.
- Web: `PUT /api/bumpbar/lights` takes the new shape. Page: Lights group = On +
  Brightness; key editor gains Colour + Brightness when the pad has lights.
- `.gitignore` gains `bumpbar-*.json`.

## Flashing (work, once, Matt at the pad)

1. Dump the current firmware first (`dfu-programmer … read`), as the rollback. If
   the chip is read-protected, the rollback is the upstream VIA build.
2. Hold the top-left key while plugging in (bootmagic → bootloader).
3. One sudo line: install `dfu-programmer`, erase, flash, launch.

## Left to the builder

File layout inside `firmware/`, test names, UI control styling within `app.css`
patterns, the drawing's tint formula.
