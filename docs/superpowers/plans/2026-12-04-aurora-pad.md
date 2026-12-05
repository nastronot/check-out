# Aurora pad as work's bump bar — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The bump bar service, API and page support a second pad, the momokai Aurora (6 keys, no shift, VIA-controlled lights), chosen per machine by `CHECKOUT_BUMPBAR`, with dad's M4220 unchanged.

**Architecture:** A new `checkout/bumpbar_pads.py` holds one `Pad` record per pad; `bumpbar_map`, the service, the web and the page read the active pad instead of M4220 constants. Lights are desired state in the pad's map file (web writes) that the service applies over hidraw with a tiny VIA client (`checkout/via.py`) limited to four command bytes. Deploy adds the env setting, `EnvironmentFile` on the web and bump bar units, and a chezmoi-installed udev rule.

**Tech Stack:** Python 3 stdlib + python-evdev (service), FastAPI (web), Svelte + vitest (UI), systemd user units, chezmoi.

**Spec:** `docs/superpowers/specs/2026-12-04-aurora-pad-design.md`

## Global Constraints

- `CHECKOUT_BUMPBAR` = `m4220` | `aurora`; unset = `m4220`. Dad's behaviour and `./bumpbar.json` are untouched.
- Map file per pad: `m4220` → `./bumpbar.json`, `aurora` → `./bumpbar-aurora.json`; `CHECKOUT_BUMPBAR_PATH` still overrides.
- The service may send the pad only VIA bytes `0x01`, `0x07`, `0x08`, `0x09` (first byte of the 32-byte packet), lighting channel `0x03` only. Never `0x0A`, `0x0B`, `0x05`, `0x13`, `0x15`, or macro commands.
- Never grab the Aurora's node whose input name ends in `Consumer Control`.
- Ownership: web writes the map file; service writes `bumpbar-status.json`; only the service opens input nodes and hidraw.
- No free-form commands: lights fields are integers 0–255; `effect` must be in the pad's effect list.
- UI fits 2048 × 1030 without scrolling; use the shared `app.css` patterns (`.group`, `.group__aside`, `.seg`, `.ctl-row`, `.num-grid`).
- Version **1.12.0** (`checkout/__init__.py`, `ui/package.json`). Conventional commits; each ends `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Baseline: `.venv/bin/python -m pytest -q` → 660 passed, 3 skipped; `cd ui && npx vitest run` green. Both stay green after every task.

## Review Focus

1. **Pad unplugged mid-lights-write, or hidraw vanishes:** the service logs, marks lights unavailable, keeps handling keys until the input nodes go, and re-applies on reconnect. Never crashes. (Task 5 test `test_lights_sync_survives_transport_error`.)
2. **hidraw not accessible (no udev rule):** keys still work; `bumpbar-status.json` carries `lights_error` with the path and "permission denied". (Task 5 test `test_lights_sync_reports_open_error`.)
3. **Map file with bad `lights`** (hand-edited, out of range, or on the M4220): a map error, the last good map kept, nothing sent to the pad. (Task 2 tests.)
4. **A slider dragged end to end:** the page sends once on release; if several writes land between ticks the service applies only the latest file state, one save. (Task 5 test `test_lights_sync_applies_latest_only_once`; Task 7 uses `on:change`.)
5. **Unknown `CHECKOUT_BUMPBAR` value:** the service idles with `error: "unknown pad 'x'"` in its status (no crash loop); `GET /api/bumpbar` returns 200 with `pad_error` set. (Task 1 + Task 4 + Task 6 tests.)

---

### Task 0: Bench — confirm effect numbers and the key node (with Matt)

Needs Matt watching the pad on dad. Uses the existing throwaway probe style (`/tmp/claude-1000/s/202067860307/scratchpad/via_probe.py`); nothing is committed except the findings.

- [ ] **Step 1:** Save the pad's current light values (expect effect 1, hue 0, sat 0, brightness 255, speed 127).
- [ ] **Step 2:** For each candidate effect, `07 03 02 <n>` (set effect, no save), Matt names what he sees. Candidates from the upstream compile order: 0 off, 1 solid, 4 breathing, 9 cycle all, 14 raindrops, 16 hue breathing, 17 hue wave, 22 solid reactive simple. If a number looks wrong, step neighbours until the intended effect is found.
- [ ] **Step 3:** Restore the saved values with `07` writes and **no `09` save**, then read back to confirm.
- [ ] **Step 4:** With the service stopped, run `python -m evdev.evtest`-style capture (`evtest` or a 10-line evdev script) on all 5 Aurora nodes; Matt presses F13. Record which node(s) carry it.
- [ ] **Step 5:** Matt picks the effects to offer from the confirmed list. Write the confirmed table (number, name, uses speed) and the key-node finding into `docs/hardware.md` under a new "momokai Aurora macro pad (input, v1.12.0)" section with the spec's bench-facts table. Commit `docs: Aurora bench facts and confirmed effect numbers`.

Output used by Task 1: the effect tuple.

---

### Task 1: Pad profiles and config

**Files:**
- Create: `checkout/bumpbar_pads.py`
- Modify: `checkout/config.py:74-86`, `checkout/bumpbar_map.py` (move M4220 tables out, keep names as aliases)
- Test: `tests/test_bumpbar_pads.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Button: id: str; legend: str; color: str
  @dataclass(frozen=True)
  class Effect: id: int; label: str; uses_speed: bool
  @dataclass(frozen=True)
  class Pad:
      id: str; name: str
      buttons: tuple[Button, ...]
      keycodes: Mapping[int, str]          # evdev code -> button id
      layers: tuple[str, ...]              # ("tap", "shift") | ("tap",)
      shift: str | None                    # layer-key button id, or None
      device: str                          # default keyboard node path
      map_file: str                        # default map path
      skip_nodes: tuple[str, ...]          # input-name suffixes never grabbed
      effects: tuple[Effect, ...]          # empty = no lights
      default_map: Mapping[str, Mapping[str, str]]
      cols: int                            # drawing grid columns (m4220 2, aurora 3)
      knob: str | None                     # drawing label, or None
      @property has_lights -> bool
  class PadError(ValueError)
  PADS: dict[str, Pad]                     # "m4220", "aurora"
  def get(pad_id: str) -> Pad              # PadError("unknown pad 'x'")
  def active() -> Pad                      # get(config.BUMPBAR_PAD), read at call time
  def info(pad: Pad) -> dict               # JSON for the API (Task 6)
  ```
  `config.BUMPBAR_PAD: str`, `config.BUMPBAR_PATH: str` (per-pad default), `config.BUMPBAR_DEVICE: str | None` (None = pad default).

- [ ] **Step 1: Write failing tests** in `tests/test_bumpbar_pads.py`:
  - `test_m4220_profile_matches_todays_tables`: `get("m4220").keycodes == bumpbar_map.KEYCODES`, `.shift == "shift"`, `.layers == ("tap", "shift")`, `.default_map == bumpbar_map.default_map()`, `not .has_lights`, `.skip_nodes == ()`.
  - `test_aurora_keycodes`: `get("aurora").keycodes == {183: "k1", 184: "k2", 185: "k3", 186: "k4", 187: "k5", 188: "k6"}`, legends `F13`…`F18`, `.shift is None`, `.layers == ("tap",)`, `.skip_nodes == ("Consumer Control",)`, `.has_lights`, `.cols == 3`.
  - `test_aurora_default_map`: `{"tap": {"k1": "mode_prev", "k2": "mode_next", "k3": "mode_cycle", "k4": "mode_option", "k5": "news_toggle", "k6": "open_headline"}}`; every action in `ACTION_IDS`.
  - `test_aurora_effects_include_off_and_solid`: effect ids contain 0 and 1; all 0–255; ids unique.
  - `test_unknown_pad_raises`: `get("x")` raises `PadError` with `"unknown pad 'x'"`.
  - `test_active_reads_config_at_call_time` (monkeypatch `config.BUMPBAR_PAD = "aurora"` → `active().id == "aurora"`).
  - `test_map_path_per_pad`: reload `checkout.config` with `CHECKOUT_BUMPBAR=aurora` and no `CHECKOUT_BUMPBAR_PATH` → `"./bumpbar-aurora.json"`; with `m4220` → `"./bumpbar.json"`; an explicit `CHECKOUT_BUMPBAR_PATH` wins. (Restore with a final reload.)
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_bumpbar_pads.py -q` → fails (module missing).
- [ ] **Step 3: Implement.** Move `_BUTTONS`, `_WIRE_COLS`, `ROTATED`, `_keycodes`, `_DEFAULT` from `bumpbar_map.py` into the M4220 profile; `bumpbar_map` keeps `SHIFT`, `LAYERS`, `BUTTONS`, `KEYCODES`, `ROTATED` as M4220 aliases so existing tests import unchanged. Aurora effects: the tuple confirmed in Task 0. Aurora `device`: `/dev/input/by-id/usb-momokai_Aurora-event-kbd`; `map_file` `./bumpbar-aurora.json`; `knob`: `"volume · push mute (desktop)"`. Config: `BUMPBAR_PAD = os.environ.get("CHECKOUT_BUMPBAR", "m4220")`; path default as in Global Constraints (compute from the string, no import of `bumpbar_pads`, to avoid a cycle); `BUMPBAR_DEVICE = os.environ.get("CHECKOUT_BUMPBAR_DEVICE") or None`.
- [ ] **Step 4: Run** the new tests and the full suite → all pass (660 + new).
- [ ] **Step 5: Commit** `feat(bumpbar): pad profiles, CHECKOUT_BUMPBAR picks m4220 or aurora`.

---

### Task 2: Map validation per pad, with lights

**Files:**
- Modify: `checkout/bumpbar_map.py`
- Test: `tests/test_bumpbar_map.py` (add; existing tests untouched)

**Interfaces:**
- Consumes: `bumpbar_pads.Pad`, `bumpbar_pads.active()`.
- Produces (every `pad` defaults to `bumpbar_pads.active()` when None):
  ```python
  LIGHT_KEYS = ("effect", "brightness", "hue", "sat", "speed")
  def default_map(pad: Pad | None = None) -> dict
  def button_info(pad: Pad | None = None) -> list[dict]
  def button_for(code: int, pad: Pad | None = None) -> str | None
  def validate_lights(data, pad: Pad) -> dict          # MapError on any problem
  def validate_map(data, pad: Pad | None = None) -> dict   # may carry "lights"
  def load_map(path: str, pad: Pad | None = None) -> dict
  def save_map(path: str, data, pad: Pad | None = None) -> dict
  def save_lights(path: str, lights, pad: Pad | None = None) -> dict  # keeps the key map
  ```

- [ ] **Step 1: Write failing tests:**
  - `test_aurora_map_rejects_shift_layer` (`{"shift": {}}` → MapError "unknown layer").
  - `test_aurora_map_rejects_m4220_button` (`{"tap": {"next": "none"}}` → MapError "unknown button").
  - `test_lights_roundtrip`: `save_map(p, {"tap": {}, "lights": L}, aurora)` then `load_map(p, aurora)["lights"] == L` for `L = {"effect": 1, "brightness": 255, "hue": 0, "sat": 0, "speed": 127}`.
  - `test_lights_rejected_on_m4220` (`{"lights": L}` with M4220 → MapError "has no lights").
  - `test_lights_out_of_range` parametrized: brightness 256, hue -1, `"speed": "fast"`, `True` for effect, an effect id not in `aurora.effects`, a missing key, an extra key → MapError.
  - `test_missing_lights_means_untouched`: `load_map` of a file with only `tap` has no `"lights"` key.
  - `test_save_lights_keeps_map`: a saved custom `tap` survives `save_lights`; `save_map` without `lights` keeps the stored `lights`.
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement.** `validate_lights` requires exactly `LIGHT_KEYS`, ints (not bool) 0–255, `effect in {e.id for e in pad.effects}`. `validate_map` accepts top-level keys = `pad.layers` plus `"lights"` (only if `pad.has_lights`), rejects `pad.shift` as a button. `save_map` merges an absent `lights` from the file on disk; `save_lights` loads, replaces `lights`, writes atomically (`atomic_write_json`, prefix `.bumpbar-`).
- [ ] **Step 4: Run** full suite → pass.
- [ ] **Step 5: Commit** `feat(bumpbar): validate maps per pad; lights stored in the map file`.

---

### Task 3: VIA client (lights only)

**Files:**
- Create: `checkout/via.py`
- Test: `tests/test_via.py`

**Interfaces:**
- Produces:
  ```python
  ALLOWED = frozenset({0x01, 0x07, 0x08, 0x09})
  class ViaError(OSError)
  class Transport(Protocol):
      def write(self, data: bytes) -> None: ...
      def read(self, timeout: float) -> bytes | None: ...
      def close(self) -> None: ...
  class HidrawTransport:                 # os.open O_RDWR; write b"\x00"+packet; select+os.read
      def __init__(self, path: str) -> None
  def find_hidraw(kbd_path: str, sysfs: str = "/sys/class/hidraw", devdir: str = "/dev") -> str | None
  class Via:
      def __init__(self, transport: Transport) -> None
      def protocol_version(self) -> int
      def get_lights(self) -> dict        # {"effect","brightness","hue","sat","speed"}
      def set_lights(self, changes: dict) -> None   # only the keys given
      def save_lights(self) -> None
  ```

- [ ] **Step 1: Write failing tests** with a `FakeTransport` recording writes and replying from a script:
  - `test_packets_are_32_bytes` and `test_get_lights_parses` (replies `08 03 01 ff`, `08 03 02 01`, `08 03 03 7f`, `08 03 04 00 00` → the factory dict).
  - `test_set_lights_sends_only_changed` (`{"brightness": 0}` → one packet `07 03 01 00 …`; `{"hue": 10}` → `07 03 04 0a <current sat>`: colour is sent as hue+sat together, so `set_lights` fills the missing half from `get_lights`).
  - `test_save_sends_09_03`.
  - `test_only_allowed_commands_can_be_sent`: `Via._send(bytes([0x0B]))` raises `ViaError`; same for `0x0A`, `0x05`.
  - `test_unhandled_reply_raises` (reply first byte `0xFF` → `ViaError`); `test_timeout_raises` (read → None).
  - `test_find_hidraw_by_descriptor`: fake sysfs with two hidraw dirs under the same USB device (`device` symlinks as in `tests/test_bumpbar.py`'s fake tree), one descriptor `05 01 09 06…`, one `06 60 ff 09 61…` → returns `/dev/hidrawN` of the second; a different USB device's FF60 node is ignored; none → None.
  - `test_hidraw_transport_prefixes_report_id` using `os.pipe()` for the write side.
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement.** Reply check: first byte equals the command sent, else `ViaError`. `find_hidraw` resolves the keyboard node's USB device with `bumpbar._usb_device`'s walk (move that helper into `via.py` or a shared `checkout/usbsys.py` and import it from both; builder's call) and matches `report_descriptor` prefix `bytes.fromhex("0660ff0961")`. Read timeout 1.0 s.
- [ ] **Step 4: Run** full suite → pass.
- [ ] **Step 5: Commit** `feat(bumpbar): minimal VIA client for the pad's lights`.

---

### Task 4: Service — pad-driven grab, read every node, no-shift keypad

**Files:**
- Modify: `checkout/bumpbar.py`
- Test: `tests/test_bumpbar.py` (add)

**Interfaces:**
- Consumes: `Pad`, `bumpbar_map.button_for(code, pad)`, `default_map(pad)`, `load_map(path, pad)`.
- Produces:
  ```python
  def device_nodes(kbd_path, sysfs=..., devdir=..., skip: tuple[str, ...] = ()) -> list[str]
  def open_devices(kbd_path: str, skip: tuple[str, ...] = ()) -> list | None
  class Keypad:  __init__(self, pad: Pad | None = None, clock=time.monotonic)
  class MapWatcher: __init__(self, path: str, pad: Pad | None = None)
  ```
  `Service.__init__` gains `pad: Pad | None = None`; status gains `"pad": pad.id`.

- [ ] **Step 1: Write failing tests:**
  - `test_device_nodes_skips_consumer_control`: fake sysfs with 5 nodes of one USB device, each with `device/name` (`momokai Aurora`, `… Mouse`, `… System Control`, `… Consumer Control`, `… Keyboard`) → `skip=("Consumer Control",)` returns 4 paths, kbd first, none the Consumer Control one; `skip=()` returns 5 (today's M4220 behaviour).
  - `test_keys_read_from_every_node`: a `Service` with an `opener` returning two fake devices where only the **second** yields `EV_KEY 183 value 1` → the runner receives `mode_prev`.
  - `test_shiftless_keypad`: `Keypad(aurora)`: code 183 value 1 → `("k1", "tap", "mode_prev")`; `.layer` always `"tap"`; value 2 on a non-repeat action → None; value 2 on a `repeat` action (map k1 to `volume_up`) → fires.
  - `test_unknown_pad_idles_with_error`: `main()` path with `config.BUMPBAR_PAD = "x"` writes status `error == "unknown pad 'x'"` and keeps running until `stop()` (drive `Service`/run loop with a stop after two ticks; no exception escapes).
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement.** `device_nodes` reads `/sys/class/input/<event>/device/name` and drops names ending in any `skip` suffix. In `run`, collect `EV_KEY` from **every** ready device (remove the `dev is devices[0]` check). `Keypad.feed` with `pad.shift is None` never arms. `main()`: resolve `bumpbar_pads.active()`; on `PadError` write the status error and idle in a `RETRY_S` sleep loop until SIGTERM. Device path = `config.BUMPBAR_DEVICE or pad.device`; capture mode uses the same. Update the module docstring (two pads).
- [ ] **Step 4: Run** full suite → pass (existing M4220 tests unchanged).
- [ ] **Step 5: Commit** `feat(bumpbar): grab per pad, read keys from every node, shift-less keypad`.

---

### Task 5: Service — apply lights

**Files:**
- Modify: `checkout/bumpbar.py` (new `LightsSync`, wired into `Service.run`)
- Test: `tests/test_bumpbar.py` (add)

**Interfaces:**
- Consumes: `via.Via`, `via.find_hidraw`, `via.HidrawTransport`, `via.ViaError`, `MapWatcher.current()` (now may carry `"lights"`).
- Produces:
  ```python
  class LightsSync:
      def __init__(self, pad: Pad, status: StatusWriter, connect=None) -> None
          # connect(kbd_path) -> Via ; default: Via(HidrawTransport(find_hidraw(kbd_path)))
      def on_connect(self, kbd_path: str, desired: dict | None) -> None
      def apply(self, desired: dict | None) -> None   # call every loop tick; no-op if unchanged
      def on_disconnect(self) -> None
  ```
  Status fields added: `lights` (the pad's values after the last apply, or None), `lights_error` (str | None).

- [ ] **Step 1: Write failing tests** with a fake `Via`:
  - `test_lights_sync_noop_without_lights_pad` (M4220: `connect` never called).
  - `test_on_connect_applies_and_saves_when_different`: pad reports factory values, desired brightness 0 → `set_lights({"brightness": 0})`, then `save_lights()` once; status `lights["brightness"] == 0`.
  - `test_on_connect_equal_values_no_save`.
  - `test_missing_desired_touches_nothing` (desired None → no set, no save; status `lights` = what the pad reports).
  - `test_lights_sync_applies_latest_only_once`: three `apply()` calls with the same desired dict → one set + one save.
  - `test_lights_sync_survives_transport_error`: `set_lights` raises `ViaError` → `lights_error` set, no exception; a later `on_connect` retries.
  - `test_lights_sync_reports_open_error`: `connect` raises `PermissionError("[Errno 13] … /dev/hidraw16")` → `lights_error` contains `"/dev/hidraw16"`; keys still handled (Service test: a key event after this still reaches the runner).
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement.** Diff desired vs last-applied; send only changed keys; one `save_lights()` per apply that sent anything. Call `on_connect` right after a successful open, `apply(watcher.current().get("lights"))` once per loop tick, `on_disconnect` on unplug (close the transport). Map errors already keep the last good map, so a bad file sends nothing new.
- [ ] **Step 4: Run** full suite → pass.
- [ ] **Step 5: Commit** `feat(bumpbar): service applies the pad's lights from the map file`.

---

### Task 6: Web API — pad, lights

**Files:**
- Modify: `web/app.py:220-272`
- Test: `tests/test_web_bumpbar.py` (add)

**Interfaces:**
- Consumes: `bumpbar_pads.active()`, `bumpbar_pads.info()`, `bumpbar_map.*(…, pad)`, `save_lights`.
- Produces: `GET /api/bumpbar` adds `pad` (`info(pad)`: `id, name, layers, shift, buttons, cols, knob, has_lights, effects: [{id,label,uses_speed}]`), `lights` (stored or null), `pad_error` (str | null). Existing fields keep their names, now from the active pad. `PUT /api/bumpbar/lights` (body = lights dict) → the stored map; 400 on `MapError`; 400 `"this pad has no lights"` on the M4220. `POST /api/bumpbar/map/reset` keeps stored lights.

- [ ] **Step 1: Write failing tests** (monkeypatch `config.BUMPBAR_PAD` / `BUMPBAR_PATH` like the existing fixture):
  - `test_get_bumpbar_aurora_pad` → `pad.id == "aurora"`, 6 buttons, `shift is None`, `layers == ["tap"]`, `has_lights`, `lights is None` before any save.
  - `test_put_lights_then_map_keeps_both`; `test_put_map_then_lights_keeps_both`; `test_reset_keeps_lights`.
  - `test_put_lights_rejects_bad` (brightness 300 → 400).
  - `test_put_lights_on_m4220_400`.
  - `test_unknown_pad_get_200_with_pad_error` (`pad_error == "unknown pad 'x'"`, `map`/`buttons` empty, no 500).
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement.** Resolve the pad once per request.
- [ ] **Step 4: Run** full suite → pass.
- [ ] **Step 5: Commit** `feat(web): bump bar API serves the active pad and its lights`.

---

### Task 7: Page — draw either pad, Lights group

**Files:**
- Modify: `ui/src/lib/bumpbar.ts`, `ui/src/lib/api.ts:88-101`, `ui/src/lib/components/BumpBarPage.svelte`
- Test: `ui/src/test/bumpbar.test.ts` (create; there is no bump bar UI test file yet)

**Interfaces:**
- Consumes: Task 6's JSON.
- Produces (TS):
  ```ts
  export interface BumpEffect { id: number; label: string; uses_speed: boolean }
  export interface BumpLights { effect: number; brightness: number; hue: number; sat: number; speed: number }
  export interface BumpPad { id: string; name: string; layers: Layer[]; shift: string | null;
    buttons: BumpButton[]; cols: number; knob: string | null; has_lights: boolean; effects: BumpEffect[] }
  // BumpBar gains: pad: BumpPad; lights: BumpLights | null; pad_error: string | null
  // BumpMap becomes Partial<Record<Layer, Record<string, string>>> & { lights?: BumpLights }
  export const OFF_EFFECT = 0;
  export function keyTip(pad: BumpPad, map: BumpMap, actions: BumpAction[], id: string): string
  export function lightsOn(l: BumpLights | null): boolean        // effect !== 0
  export function withLights(l: BumpLights, patch: Partial<BumpLights>): BumpLights
  export function hueCss(l: BumpLights): string                  // hsl() for the swatch, 0–255 scaled
  // api.ts: export const putBumpbarLights = (l: BumpLights) => req<BumpMap>('/api/bumpbar/lights', {method:'PUT', …})
  ```

- [ ] **Step 1: Write failing vitest** `ui/src/test/bumpbar.test.ts`:
  - `keyTip` on a shift-less pad → the tap action label only (no "· shift:"); on the M4220 → today's text `"next mode  ·  shift: next track"` for `next`.
  - `lightsOn` false for effect 0, true for 1, false for null.
  - `withLights` returns a new object with the patch applied.
  - `hueCss({hue: 0, sat: 0, …})` → a white-ish `hsl(0 0% …)`; `hue 128` → `hsl(180 …)` (`Math.round(h * 360 / 256)`).
- [ ] **Step 2: Run** `cd ui && npx vitest run src/test/bumpbar.test.ts` → fail.
- [ ] **Step 3: Implement the helpers and the page:**
  - `.keys` grid uses `--cols: {data.pad.cols}`; Aurora caps are plain dark keys with the F-label. When `pad.knob`, draw a round knob above the middle column, `title={pad.knob}`, not a button.
  - Key editor: one select per `pad.layers`; no shift note when `pad.shift` is null. Key map: drop the Shift column when `pad.layers.length === 1`.
  - A **Lights** `.group` in the key-editor panel when `pad.has_lights`: `.group__aside` switch on/off (off → `effect 0`; on → the last non-zero effect, or 1); `.ctl-row` "Effect" select of `pad.effects` without 0; brightness `<input type=range 0..255>`; colour: hue range 0–255 plus saturation range 0–255 with a `hueCss` swatch; speed range only when the chosen effect `uses_speed`. Every control commits with `on:change` (one PUT per release) through a `storeLights` mirroring `store` and its `mapGen` guard.
  - Status line: show `status.lights_error` with the other errors; show `pad_error` instead of the drawing when set.
- [ ] **Step 4: Run** vitest → pass; `npm run build` clean; then the page check: start `uvicorn web.app:app --port 8011` with `CHECKOUT_BUMPBAR=aurora CHECKOUT_BUMPBAR_PATH=<scratch>/bumpbar-aurora.json`, open `/#/bumpbar` at 2048 × 1030 (and 1080 × 1920), confirm no page scroll and the Lights group renders; screenshot both.
- [ ] **Step 5: Commit** `feat(ui): bump bar page draws the Aurora and sets its lights`.

---

### Task 8: Deploy — env, units, udev, chezmoi

**Files:**
- Modify: `deploy/udev/70-checkout-bumpbar.rules`, `deploy/install.sh`, `deploy/systemd/checkout-bumpbar.service`, `deploy/systemd/checkout-web.service`, `tests/test_deploy.py`
- chezmoi (`~/.local/share/chezmoi`): `dot_config/checkout/env.tmpl`, `dot_config/systemd/user/checkout-bumpbar.service`, `dot_config/systemd/user/checkout-web.service`, `run_onchange_after_20-enable-user-services.sh.tmpl`; create `assets/udev/70-checkout-bumpbar.rules` and `run_onchange_after_47-install-checkout-udev.sh.tmpl`

- [ ] **Step 1: Write failing tests** in `tests/test_deploy.py`:
  - `test_udev_rule_covers_aurora_input_and_hidraw`: the rule file has both `SUBSYSTEM=="input", ATTRS{idVendor}=="69f9", ATTRS{idProduct}=="0009", TAG+="uaccess"` and `KERNEL=="hidraw*", ATTRS{idVendor}=="69f9", ATTRS{idProduct}=="0009", TAG+="uaccess"`; still no `GROUP="input"`.
  - `test_web_and_bumpbar_read_env_file`: both units contain `EnvironmentFile=-%h/.config/checkout/env`.
  - `test_install_bumpbar_takes_pad`: `install.sh` usage text has `--bumpbar [m4220|aurora]` and writes `CHECKOUT_BUMPBAR=` to the env file.
  - `test_chezmoi_udev_copy_matches` (skip when `~/.local/share/chezmoi` is absent): the chezmoi asset equals the repo rule byte for byte.
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement the repo side.** `install.sh`: `--bumpbar` takes an optional next argument `m4220|aurora` (default m4220), written to `~/.config/checkout/env` alongside the display lines, never clobbering them; the printed udev hint stays.
- [ ] **Step 4: Implement the chezmoi side.** `env.tmpl`: `CHECKOUT_BUMPBAR=m4220` (dad), `CHECKOUT_BUMPBAR=aurora` (work). Units: add the `EnvironmentFile` line. Enable script: enable `checkout-bumpbar` on work too (same venv gate); drop the "print a reminder" udev comment. New root script `…47-install-checkout-udev.sh.tmpl` in the shape of `…49-install-polkit-rules.sh.tmpl`: hash comment of `assets/udev/70-checkout-bumpbar.rules`, `sudo -v`, `sudo install -Dm644` to `/etc/udev/rules.d/`, `sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=input --subsystem-match=hidraw`. Validate with `chezmoi execute-template < file` for both hostnames' branches and `bash -n`.
- [ ] **Step 5: Run** full suite → pass; `chezmoi diff` shows only the intended changes.
- [ ] **Step 6: Commit** both repos: check-out `feat(deploy): CHECKOUT_BUMPBAR in the env file, Aurora udev lines`; chezmoi `feat(checkout): aurora bump bar on work, udev rule installed by chezmoi`. Push chezmoi (personal infra; after verification). Do **not** run `chezmoi apply` (it prompts for sudo): Matt runs it in a real terminal in Task 10.

---

### Task 9: Docs and version

**Files:**
- Modify: `CLAUDE.md` (Bump bar section: two pads, `CHECKOUT_BUMPBAR`, the four VIA bytes as a safety rule, F13–F18 never bound; env override list), `README.md` (bump bar section + env list), `docs/hardware.md` (Task 0 section, finished), `checkout/__init__.py` and `ui/package.json` → `1.12.0`
- Vault: link the spec from `~/mathom/engineering/momokai-aurora-macro-pad-speaks-via-over-hidraw.md` only if a fact changed during the build.

- [ ] **Step 1:** Write the docs. CLAUDE.md stays under 40,000 characters (`wc -c CLAUDE.md`).
- [ ] **Step 2:** Full suite + vitest + `npm run build` green.
- [ ] **Step 3: Commit** `docs: v1.12.0 — Aurora pad, CHECKOUT_BUMPBAR, VIA lights`.

---

### Task 10: Bench on dad, then hand-off for work

- [ ] **Step 1:** Matt runs `chezmoi apply` in a real terminal on dad (sudo prompt for the udev rule). Then remove the hand-made rule: `sudo rm /etc/udev/rules.d/70-momokai-aurora.rules && sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=hidraw` (Matt, real terminal).
- [ ] **Step 2:** Temporary bench: append `CHECKOUT_BUMPBAR=aurora` to `~/.config/checkout/env`; `.venv/bin/pip install -r requirements-bumpbar.txt`; `systemctl --user restart checkout-web checkout-bumpbar` (enable/start bumpbar if needed).
- [ ] **Step 3: Verify with Matt:** knob changes volume and mutes with the service running; F13–F18 each run their action (journal: `journalctl --user -u checkout-bumpbar -n 20`) and nothing reaches a focused text field; the page draws the Aurora; light changes on the page show on the pad; unplug + replug: keys and lights come back, lights unchanged. `bumpbar-status.json` has `pad: "aurora"`, `lights_error: null`.
- [ ] **Step 4:** Restore dad: `chezmoi apply` (resets the env file to `m4220`); restart both units; confirm `/api/bumpbar` reports `m4220`.
- [ ] **Step 5:** Push check-out (`git push`, verify it landed). Report the work steps for Matt: on work, `chezmoi apply` (real terminal, sudo for the udev rule), `pip install -r requirements-bumpbar.txt` into work's venv, plug the pad in, `systemctl --user enable --now checkout-bumpbar`, check `#/bumpbar`.
