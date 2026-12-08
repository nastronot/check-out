# check-out firmware for the momokai Aurora

A QMK keymap (`aurora/keymaps/checkout`) that gives the Aurora per-key colour
and brightness, set from check-out's bump bar page. Why and how it works:
`docs/hardware.md` ("check-out's firmware"). License: GPL-2.0-or-later, like the
QMK code it builds on.

## Build (dad or work: needs Docker, nothing else)

```bash
firmware/build.sh      # → firmware/build/momokai_aurora_checkout.hex
```

It fetches QMK at the pinned commit into `~/.cache/check-out/qmk_firmware`,
copies the keymap in and compiles in `ghcr.io/qmk/qmk_cli`. The two
`_Static_assert`s in `keymap.c` stop the build if the per-key mode stops being
2 or the six keys stop fitting the EEPROM block.

## Flash (at the pad, once per firmware change)

Needs `dfu-programmer` (Arch: `extra`) and sudo, so a real terminal.

1. **Bootloader:** unplug the pad, hold the **top-left key**, plug it in, let go.
   It shows up as `03eb:2ff4 Atmel ... atmega32u4 DFU bootloader` in `lsusb`; the
   keys and lights are dead until step 3. Entering this way also resets the pad's
   settings (EEPROM): the stored key colours go back to white, and check-out sends
   its own again when the pad reconnects.
2. **Back up what is on it** (skip only if the chip says its security bit is set):
   `sudo dfu-programmer atmega32u4 read > ~/aurora-backup.hex`
3. **Flash:**
   `sudo dfu-programmer atmega32u4 erase --force && sudo dfu-programmer atmega32u4 flash ~/dev/check-out/firmware/build/momokai_aurora_checkout.hex && sudo dfu-programmer atmega32u4 launch`
4. Restart the bump bar service so it reconnects to the lights:
   `systemctl --user restart checkout-bumpbar`

A bad flash is not fatal: the bootloader lives in a protected section, so step 1
always works again. To go back, flash `~/aurora-backup.hex` the same way, or the
upstream VIA build (`qmk compile -kb momokai/aurora -km via` with the keymap from
`the-via/qmk_userspace_via`). The backup is the firmware only: the factory build
keeps its keymap in EEPROM, so after a rollback the keys are the factory ones
(Esc, arrows) and must be set to F13–F18 again over VIA (`docs/hardware.md`).
