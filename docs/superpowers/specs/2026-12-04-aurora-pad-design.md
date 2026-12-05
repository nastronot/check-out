# Aurora macro pad as work's bump bar — design

**Date:** 2026-12-04 · **Target version:** v1.12.0 · **Status:** draft for review

## Intent

Matt has a **momokai Aurora**: a 6-key macro pad with a push-click knob and
RGB backlighting. It is being set up on dad and then **moves to work for good**.
Work has no bump bar today. On work the Aurora will:

- keep its knob as the **desktop's** volume control, with push to mute. The pad's
  own firmware already does this: no check-out involvement.
- run **six check-out actions**, one per key, chosen on check-out's bump bar page
  (`#/bumpbar`) exactly as the old bar's keys are.
- have its **backlight** (on/off, brightness, colour, effect) set from that same
  page.

Dad keeps the old TG3 M4220 bar (unplugged at the moment). **Each machine has
exactly one pad**: dad = `m4220`, work = `aurora`. Two pads on one machine is
not a case to support.

**Success:**
1. On work, a key press runs its action within a blink and never reaches a window.
2. The knob keeps changing volume and muting, with check-out running or not.
3. The bump bar page on work draws the Aurora (6 keys plus the knob), lets Matt
   pick each key's action, and sets the lights. Changes take effect with no
   restart.
4. Dad's old bar behaves exactly as it does today once it is plugged back in.

**Decided (with Matt, 2026-12-04):**
- One bump bar service that knows both pads, chosen per machine (approach 1 below).
- **No shift layer on the Aurora**: six keys, six actions.
- The pad's own keymap stays **F13–F18** permanently (already written on
  2026-12-04, below). "Remapping" means choosing an action per key on the page,
  never rewriting the pad's keymap.

## Bench facts (dad, 2026-12-04)

| | |
|---|---|
| USB ID | `69f9:0009`, "momokai Aurora". ATmega32U4, QMK firmware. Upstream board: `qmk_firmware/keyboards/momokai/aurora` |
| Input nodes | 5: "momokai Aurora" (boot keyboard, interface 0), and on interface 2: "Mouse", "System Control", "Consumer Control", "Keyboard" (NKRO) |
| by-id links | `usb-momokai_Aurora-event-kbd` (interface 0), `…-if02-event-kbd` (NKRO keyboard), `…-event-if02` (Consumer Control), `…-if02-event-mouse`, `…-if02-event-joystick` (System Control) |
| Raw HID | interface 1, usage page `0xFF60` usage `0x61`: QMK's raw HID channel, used by VIA. 32-byte reports in and out. `/dev/hidraw16` on dad today (the number moves) |
| VIA | answers. Protocol version **12**. 4 dynamic layers; layers 1–3 all `KC_TRNS` (0x0001) |
| Key layout | knob above the middle; then a 3 × 2 grid. Matrix: knob push `(0,1)`; top row `(1,0) (1,1) (1,2)`; bottom row `(2,0) (2,1) (2,2)` |
| Factory keymap | knob push Mute, turn VolDown/VolUp; keys Esc ↑ W / ← ↓ → (not the upstream default) |
| **Keymap now** | written 2026-12-04 over VIA, read back: top **F13 F14 F15**, bottom **F16 F17 F18**; knob unchanged. No Hyprland bind uses F13–F18 (checked) |
| Lights | 6 WS2812 RGB LEDs, one under each key. QMK RGB matrix, max brightness 200/255, sleeps with the host. Read live: effect 1 (solid colour), hue 0 / sat 0 (white), brightness 255, speed 127 |
| Held keys | QMK reports real key-down and key-up (unlike the M4220's 40 ms taps). Not needed: no shift |
| Access | `/dev/hidraw*` is `root 0600` by default. A `uaccess` rule (below) gives the seat user an ACL. Installed on dad by hand at `/etc/udev/rules.d/70-momokai-aurora.rules` |

The probe and remap scripts used for these facts are throwaway; the VIA
commands are listed under "VIA commands" below.

## Goals

- A **pad profile** per supported pad, chosen by `CHECKOUT_BUMPBAR=m4220|aurora`
  (default `m4220`, so dad changes nothing).
- The service grabs the Aurora's **key-carrying nodes only** and leaves the
  Consumer Control node (the knob) to the desktop.
- The page draws whichever pad the machine has, and edits its map and (Aurora
  only) its lights.
- Work gets the service, the udev rule and the env setting through chezmoi
  (the rule's install prompts for sudo once, during `chezmoi apply`).

## Non-goals

- Two pads on one machine.
- Shift, long-press or hold gestures on the Aurora.
- Mapping the knob in check-out. It stays the desktop's.
- Per-key colours (needs custom firmware; VIA cannot do it).
- Editing the pad's own keymap from the page.

## Anti-goals (a failure even if it works)

- **The knob stops changing volume** because check-out grabbed its node.
- **A key reaches a window while the service runs** (an arrow, a letter).
  While the service is *down* (stopped, crashed, the 2 s retry, before the
  first grab at login) F13–F18 do reach the desktop. That is accepted
  (Claude's call): nothing binds them, which is why they were chosen. The
  docs say so, and say **never bind F13–F18 in Hyprland**.
- **check-out sends anything to the pad beyond the VIA commands listed below.**
  Same rule as the serial port: only confirmed-safe bytes. In particular never
  the VIA commands for bootloader jump (`0x0B`), EEPROM reset (`0x0A`), keymap
  writes (`0x05`, `0x13`, `0x15`) or macro writes.
- **A new free-form command path.** The page picks from fixed choices only
  (open CORS on :8000, see CLAUDE.md "Bump bar").
- Dad's old bar changing behaviour.

## Constraints

- File ownership stays one-directional: **the web writes `bumpbar.json`, the
  service writes `bumpbar-status.json`, and only the service touches the pad**
  (input nodes and hidraw).
- The service is a systemd **user** service; it needs the Wayland environment
  per command as today (vault note `usb-keypad-as-a-macro-pad-on-linux`).
- Access by `uaccess`, never the `input` group.
- chezmoi owns units, `~/.config/checkout/env` and service enabling on dad and
  work. A unit change in the repo must also land in
  `~/.local/share/chezmoi/dot_config/systemd/user/`.
- UI is desktop-only, sized for 2048 × 1030 and portrait sides (CLAUDE.md "UI
  layout"); use the shared `app.css` patterns.

## Approaches

1. **One service, pad profiles, lights through `bumpbar.json` (chosen).** A pad
   profile says: buttons, key codes, layers, shift key (or none), which nodes to
   grab, whether it has lights. The web writes the desired lights into
   `bumpbar.json`; the service sees the file change and sends them to the pad.
   Keeps file ownership and needs no new command channel.
2. **A separate Aurora service.** Duplicates grab, runner, status and logging;
   the page would need a second backend. Rejected.
3. **Hyprland binds on F13–F18 calling the web API.** No grab needed, but the
   key map would live in Hyprland's config (owned by chezmoi), not on the page,
   and lights would need their own script. Rejected: Matt wants both on the
   bump bar page.

## Design

### Pad profiles (`checkout/bumpbar_pads.py`, new; pure data)

A `Pad` record per pad:

| field | m4220 | aurora |
|---|---|---|
| `id`, `name` | `m4220`, "TG3 M4220" | `aurora`, "momokai Aurora" |
| buttons (id, legend, colour) | today's 10 | 6: `k1`…`k6`, row by row, legends `F13`…`F18` (builder may pick nicer ids/legends) |
| keycodes → button | today's (`_WIRE_COLS`, `ROTATED`) | `KEY_F13`…`KEY_F18` = 183…188 |
| layers | `tap`, `shift` | `tap` |
| shift button | `shift` (grey) | none |
| default device | today's by-id path | `/dev/input/by-id/usb-momokai_Aurora-event-kbd` |
| grab | every node of the USB device | every node **except Consumer Control** |
| lights | no | yes (VIA RGB matrix) |
| default map | today's | see below |

`bumpbar_map.py` keeps its role (validate, load, save) but takes the buttons,
layers and shift from the active pad instead of module constants.
`CHECKOUT_BUMPBAR` is read in `config.py`; `CHECKOUT_BUMPBAR_DEVICE` still
overrides the path.

**Aurora default map (my proposal; Matt edits it on the page anyway):**
top row `mode_prev`, `mode_next`, `mode_cycle`; bottom row `mode_option`,
`news_toggle`, `open_headline`.

### Grab and read

- Which nodes: the same sysfs walk as today (`device_nodes`), then the profile's
  filter. For the Aurora, skip the node whose input `name` ends in
  "Consumer Control". Mouse and System Control are grabbed (they carry nothing
  in this keymap; grabbing keeps stray codes away from the desktop).
- **Read keys from every grabbed node, not just the first.** With NKRO on, QMK
  sends keys on the interface-2 "Keyboard" node, not the boot keyboard node.
  Today's loop reads only `devices[0]`; it must read EV_KEY from all grabbed
  nodes (harmless for the M4220, whose other nodes send nothing mapped).
- Key handling for a pad without shift: press → action, no shift state. The
  `repeat` flag keeps today's meaning (auto-repeat allowed for that action). QMK
  does not auto-repeat; the kernel does for held keys (value 2), so `repeat`
  actions repeat on hold and others ignore value 2.

### One map file per pad (Claude's call)

The map file path comes from the pad: `m4220` keeps `./bumpbar.json`
(unchanged, so dad's custom map is untouched), `aurora` uses
`./bumpbar-aurora.json`. `CHECKOUT_BUMPBAR_PATH` still overrides. So the dad
bench can never overwrite the old bar's map, and validation stays strict (no
tolerated foreign buttons). Tests pin the path per pad.

### Bench on dad (Claude's call)

During the bench, dad's `~/.config/checkout/env` gets a temporary
`CHECKOUT_BUMPBAR=aurora` line, then `systemctl --user restart checkout-web
checkout-bumpbar`. Both units read that file, so the page and the service
agree. A later `chezmoi apply` puts dad back to `m4220`, which is the right
end state once the pad leaves. No bench script like `bench-hp.sh` is needed:
there is one pad and one web on one port.

### Lights

**Stored** in the pad's map file (`bumpbar-aurora.json`) under a `lights` key
(written by the web):

```json
{ "tap": { … }, "lights": { "effect": 1, "brightness": 255, "hue": 0, "sat": 0, "speed": 127 } }
```

`effect: 0` means off. Missing `lights` = leave the pad as it is (do not touch
it). Validation rejects a `lights` key on a pad without lights, and out-of-range
values (all 0–255; `effect` must be in the pad's effect list).

**Applied** by the service:
- On connect: read the pad's current values. If `bumpbar.json` has `lights`
  and they differ, send them and **save** (persist to the pad's EEPROM, so the
  pad looks right with check-out stopped).
- On `bumpbar.json` change: send any changed value and save.
- Status reports what the pad says after applying (`lights` in
  `bumpbar-status.json`), plus a lights error (for example: hidraw not
  accessible) separate from the key map error.

**Finding the hidraw node:** the `hidraw*` under the same USB device whose
`report_descriptor` begins `06 60 ff 09 61` (usage page 0xFF60, usage 0x61).
Never by number.

**VIA commands** (the complete list the service may send; 32-byte packets, a
leading report-id byte 0 on write; the reply echoes the command byte):

| purpose | bytes |
|---|---|
| protocol version | `01` → `01 hi lo` (expect 12) |
| get lighting value | `08 03 <id>` → `08 03 <id> <v…>` |
| set lighting value | `07 03 <id> <v…>` |
| save lighting | `09 03` |

Lighting ids on channel 3 (QMK RGB matrix): `1` brightness, `2` effect,
`3` speed, `4` colour (hue, sat). A reply whose first byte is `0xFF` means
"unhandled": treat as an error, send nothing more.

**Effect list:** VIA's effect number is QMK's RGB-matrix mode number, which
counts only the effects compiled in. The order comes from QMK's effect list;
upstream `keyboard.json` enables 26 plus solid colour. **The builder confirms
the numbering on the pad** (step through numbers, watch the keys) and records
it in the pad profile. The page offers: Off, Solid, and a short curated set of
the confirmed effects (Matt reviews the set on the bench).

**Saving and wear:** the page sends a change when a control is released
(slider `change`, not `input`), so a drag is one save. The pad's EEPROM is
rated around 100,000 writes; this is far below that.

### Web API

- `GET /api/bumpbar` adds `pad` (id, name, layers, shift or null, buttons,
  `has_lights`, `effects` when it has lights, `knob` description for drawing)
  and `lights` (stored) alongside today's fields. `buttons`, `shift`, `layers`
  stay as fields, now taken from the active pad.
- `PUT /api/bumpbar/lights` validates and writes the `lights` key, keeping the
  map. `PUT /api/bumpbar/map` keeps any `lights` key it finds.
- The web learns the pad from `CHECKOUT_BUMPBAR` too. **The web unit must read
  `~/.config/checkout/env`** (it does not today; only the daemon does).

### Page (`#/bumpbar`)

- The pad drawing follows `pad.buttons`. The Aurora: a 3 × 2 grid of keys with
  their F-labels, the knob drawn above the middle key, labelled
  "volume · push mute (desktop)" and not clickable.
- Key editor and Key map: no shift column or shift controls when the pad has no
  shift.
- A **Lights** group (Aurora only) in the side panel, shared `app.css`
  patterns: an on/off switch in the group head (`.group__aside`), brightness
  slider, colour (hue/saturation picker or a small set of swatches: builder's
  call), effect `.seg` or select, speed slider (only for effects that use it).
- Must still fit 2048 × 1030 without scrolling.

### Deploy

- `deploy/udev/70-checkout-bumpbar.rules` gains two Aurora lines:
  `SUBSYSTEM=="input"` and `KERNEL=="hidraw*"`, both
  `ATTRS{idVendor}=="69f9", ATTRS{idProduct}=="0009", TAG+="uaccess"`.
- **chezmoi installs the rule (Claude's call)**, on dad and work, with a
  root-run `run_onchange_after_…-install-checkout-udev.sh.tmpl` in the same
  shape as `…49-install-polkit-rules.sh.tmpl`: a content hash comment so it
  reruns on change, `sudo -v`, `sudo install -Dm644`, then `udevadm control
  --reload && udevadm trigger`. chezmoi holds a copy under `assets/udev/`
  (the repo file stays the source for `install.sh` machines; a test or a note
  keeps the two equal). The sudo prompt appears during `chezmoi apply`, in a
  real terminal. This replaces the "print a reminder" line in the enable
  script. The hand-made `/etc/udev/rules.d/70-momokai-aurora.rules` on dad is
  deleted once the chezmoi rule is installed.
- `install.sh --bumpbar` gains an optional pad name (`--bumpbar aurora`), written
  to `~/.config/checkout/env` like `--display`.
- **chezmoi:** `dot_config/checkout/env.tmpl` gets `CHECKOUT_BUMPBAR=m4220` on
  dad and `aurora` on work; `checkout-bumpbar.service` and `checkout-web.service`
  get `EnvironmentFile=-%h/.config/checkout/env`; the enable script enables
  `checkout-bumpbar` on work as well as dad. Repo unit templates get the same
  `EnvironmentFile` line.
- Work's `.venv` needs `requirements-bumpbar.txt` (evdev). Lights need no new
  library: hidraw is plain `os.read`/`os.write`.

### Testing

- Pad profiles: key codes → buttons for both pads; the M4220's tables unchanged
  (existing tests keep passing untouched).
- Node filter: fake sysfs tree with the Aurora's 5 nodes → Consumer Control
  excluded.
- Read loop: keys arriving on a non-first node are handled.
- VIA client: packet building and reply parsing against a fake fd; a test that
  **only the four listed command bytes can be sent** (like the driver tests that
  pin the serial bytes).
- hidraw discovery from a fake sysfs (descriptor match, not number).
- Map/lights validation, including a `lights` key on the M4220 rejected.
- API: `GET` carries the pad; `PUT lights` keeps the map and vice versa.
- UI: vitest for the pad-shape helpers and shift-less Key map.
- Bench on dad before the move: knob still works with the service running;
  F13–F18 run actions and reach no window; lights change and survive unplug.

### Docs

CLAUDE.md "Bump bar" section (two pads, `CHECKOUT_BUMPBAR`, the VIA command
list as a safety rule), `docs/hardware.md` (Aurora bench facts above), README
env list, a vault device note like `tg3-m4220-bump-bar-sends-instant-taps`.

## Left to the builder

- Button ids and legends for the Aurora; the colour control's form.
- Module split (a `via.py` for the VIA client is suggested).
- How the profile filter is expressed (name suffix vs capability check), as long
  as Consumer Control is never grabbed.
- Whether status polls the pad's lights periodically or only after applying.
