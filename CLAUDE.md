# check-out

## Overview
`check-out` is a status board that drives a salvaged **IBM SurePOS 2x20 VFD**
customer display (blue-green vacuum-fluorescent, 2 lines × 20 chars) over a
write-only serial link — or, since v1.8.0, an **HP LD220-HP** pole display
(`CHECKOUT_DISPLAY=ibm|hp`; one display per machine: IBM on dad, HP on work). A
long-running daemon owns the serial port, reads desired state from a JSON file
each tick, renders the active frame to fit the 40-character budget, and writes it
to the display. Phase 1 ships a working clock plus the
architecture seams (state file, frame interface) that a web UI plugs into later.
The governing constraint: the port is **write-only at 9600 baud** and only the
command bytes below are confirmed safe — never emit anything else.

## Hardware reference

See `docs/hardware.md` — the LED module, the
serial link, and the reverse-engineered protocol.

## Architecture
The daemon is the **sole owner** of the serial port (only one process may hold
it). The web UI (Phase 2b) communicates *only* by writing `state.json`; the
daemon communicates back *only* by writing `status.json`. One-directional file
ownership = no races.

```
state.json  (web WRITES, daemon reads)  ──┐
                                          v
daemon loop --> active frame --> renderer (fit to 2x20) --> driver --> serial
                                          │
status.json (daemon WRITES, web reads) <──┘   (mirror of the glass + health)
```

- `driver.py` — `SerialDriver` (the port: open, raw mode, drain) + `VFDDriver` (IBM bytes).
- `driver_epson.py` — `EpsonDriver`, the HP LD220-HP's EPSON-mode bytes. **Only these two
  files emit bytes.** Both drivers keep the same public methods (a test enforces it).
- `displays.py` — `CHECKOUT_DISPLAY` → driver class. Frames keep the logical glyph codes
  `0x15–0x1E`; each driver maps them to wire bytes. The HP defines all 9 in ONE command at
  `'0'..'8'` (each define replaces the whole set) and switches them on per written cell.
  After defining glyphs the daemon calls `driver.glyphs_loaded()`, **never `initialize()`**:
  the HP's init (`ESC @`) erases glyphs.
- `renderer.py` — pure fit/pad/center/ticker logic (no serial).
- `frames/base.py` — `Frame` interface; `frames/{clock,message,ticker,weather}.py`.
- `glyphs.py` — shared hand-drawn label/icon bitmaps (inverted L/R/H/C, degree, colon fade).
- `state.py` — atomic load/save of `state.json` + `status.json`.
- `daemon.py` — the SINGLE FAST LOOP + entrypoint; diffs frames, reconnects, shuts down clean.
- `spectrum.py` — spectrum protocol + bar rendering + DSP + `SpectrumReceiver`/`Sender` (shared).
- `audioviz.py` — the audio capture + FFT process (separate; streams bars over a socket).
- `weather.py` — Open-Meteo request/reply, the weather bottom line, and `WeatherFetcher`.
- `poller.py` — the shared background `Poller` (thread, scheduled wake-ups, backoff) that
  `WeatherFetcher` and `NewsFetcher` build on. New "fetch now and then" features reuse it.
- `news.py` — news sources (AP via Google News, BBC, NYT), RSS parsing, `NewsFetcher`.
  Reusable: a future news ticker reads the same fetcher.
- `frames/news_alert.py` — the NEWS ALERT screen's pure pieces (banner, headline window,
  duration, flash/throb curves).
- `bumpbar.py` — the bump bar SERVICE (separate process): grabs the pad, one-shot shift
  (M4220), runs actions, sends the Aurora's lights (`LightsSync`), writes
  `bumpbar-status.json`. `bumpbar_pads.py` — one `Pad` record per keypad (buttons, key
  codes, layers, nodes to skip, the lights-on mode). `bumpbar_map.py` — the per-pad map file
  (+ `lights`). `bumpbar_actions.py` — the action catalogue + `Runner`. `via.py` — the
  VIA client for the Aurora's lights; `usbsys.py` — which USB device a node is on.

### Single fast loop (v0.9.0)
The daemon runs ONE fast loop (~30Hz, `config.LOOP_HZ`), NOT a 250ms tick. Each
iteration: mtime-gates `state.json` (re-parse only when it changed — a single
`os.stat`), computes the active frame, and **emit-diffs** to the serial port
(writes only when the frame changed). Looping fast is free for normal modes
(clock/message/marquee touch the port only on content change) because
emit-diffing decouples loop rate from write rate; it's what gives `spectrum` its
frame rate — one code path, no mode-transition seam. Per-mode timing is driven
off elapsed wall-clock (`now_ms`): clock ticks 1/s, scroll steps at
`scroll_speed_ms`, marquee re-kicks on text change, animations by their ms params
— all unchanged behaviorally. `status.json` is THROTTLED to ~`config.STATUS_HZ`
(~6Hz) so the mirror file isn't churned 30×/s (still far inside the 5s liveness
window). The loop self-paces with `time.monotonic`; a slow serial write (spectrum)
naturally paces it below `LOOP_HZ`.

### Mode glyph sets (v1.4.0)
A mode that needs its own glyphs declares them in `daemon.mode_glyph_set(mode,
state)` → `(key, {slot: rows})`. `_sync_glyphs` defines the set when the key
changes and restores the user's `state.glyphs` when the new mode has none; a
reset/reconnect re-sends it. Spectrum (keyed by layout + style) and weather use
it. `status.json` `mode_glyphs` mirrors the loaded set so the preview draws it —
**do not copy bitmaps into the UI** for a new mode.

### Weather mode (v1.4.0)
Top `MM/DD/YY DAY HH:MM` (12-hour, no AM/PM); bottom `[H] 93°[L] 74°[C] 82°[R].40"`
(four fixed 5-cell fields, ` --` when missing or ≥1 h stale). H / L are the max / min and R the rain
TOTAL in inches over a **rolling 24 hours from now** (`hourly` with
`forecast_hours=25`, first value dropped: each hourly amount covers the hour
BEFORE its stamp), not the calendar day; C is the current reading. The rain
field uses the fewest digits that fit 3 cells: `.04` / `1.2` / ` 42`. Both lines are always centered
(`DynamicFrame.align`; a frame's `align` overrides the Justify setting), so the UI
hides Justify in weather. State:
`weather_lat`, `weather_lon`, `dynamic_colon` (`on` | `tick` | `twinkle` | `pulse` | `pacman`),
`dynamic_colon_half` (bool), `dynamic_pacman_solo` (bool) +
`dynamic_pacman_sprite` (`ghost` | `heart` | `pacman`, remembered while solo
is off);
the earlier `weather_pacman` key and development colon names migrate on load.
- **Fetch:** `WeatherFetcher` is a background THREAD in the daemon (not a
  service) — one ~600-byte Open-Meteo call, no key, stdlib `urllib`. It runs only
  in weather mode and fetches once per data refresh (`current.time` +
  `interval` 900 s + 60 s), retrying 60 s → 900 s on failure. The loop never
  waits on the network.
- **Colon:** the colon cell changes CHARACTER, one frame list per setting
  (`frames/dynamic.py` `_LOOPS`), spread evenly over a 1 s loop (2 s with
  `dynamic_colon_half`), locked to the wall clock: `on` = the font's standard `:`,
  steady; `tick` = `:` then blank. On/tick/twinkle/pulse end the line with a space
  and the AM/PM marker (exactly 20 cells); `twinkle` = 6 frames straight up and
  down (dot, diamond, four corner dots); `pulse` = 2 frames: the colon's two
  dots, then a taller centre column (twinkle and pulse share glyph slots
  from 5 up, `SLOT_ANIM_1..3`). Every feature keeps the 5 labels in
  slots 0-4 and loads its own glyphs above them via `weather.glyph_set(colon)`
  (key `("dynamic", family)`): on/tick 6/9 (marker), twinkle 9/9 (3 frames +
  marker), pulse 8/9 (2 frames + marker), pacman duo 9/9, pacman solo 7/9. The AM/PM marker (on,
  tick, twinkle, pulse) is ONE slot (8) loaded with AM or PM — the key names which
  (`clock-am`, `twinkle-pm`…), so it reloads at noon/midnight. `pacman` is a different LAYOUT: `9/23/26 WED 8:33`
  (`clock.compact_date_time`: no leading zeros on month/day/hour, one space
  between fields; 15-18 cells) left-aligned, then two sprite cells (18-19).
  **Duo:** pacman (19) eats the chosen sprite (18) — ghost glancing right, a
  beating heart, or a mirrored pacman (`glyphs.mirror`) on the opposite frame.
  **Solo:** the chosen sprite alone in 19 (the solo ghost glances left). Solo
  is also **forced automatically** when the date/time fills all 18 cells.
  `frames/dynamic.py pacman_cast(state, now)` returns the cast — `duo-<sprite>`
  or `<sprite>` — and both the frame and the daemon's glyph set use it;
  `weather.glyph_set("pacman", cast)` loads the sprite frames into slots 5/6
  and, in duo, pacman into 7/8 (key `("dynamic", "pacman-<cast>")`). With the
  5 labels that fills all 9 slots, so pacman's time colon is the font's `:`.
  **Never use the hardware cursor or brightness for it** (see the bench
  TODO below). Weather ignores `animation`.

### Message mode (v1.4.0: scroll merged in) · marquee hidden
`message` is the one text mode (`frames/message.py`): each row picks a source
(message | clock) and may scroll left/right at `scroll_speed_ms`; a single line
with nothing scrolling word-wraps across both rows. The old `scroll` mode was a
near-duplicate — legacy `scroll`/`ticker` states and library items load as
`message`. **Marquee is hidden, not removed:** its button is dropped from the UI
mode list (`ControlPanel.svelte` `MODES`) because the hardware ticker scrolls
only the top row at one fixed speed; its daemon path, state keys and panel still
work — add `'marquee'` back to `MODES` to restore it.

### UI layout (v1.4.0, consolidated v1.9.0, fitted to the real screens v1.11.0)
Two screens on hash routes (`App.svelte`): the display page (`#/`,
`BoardPage.svelte`) and the bump bar page (`#/bumpbar`). **Desktop only, sized for
the real screens** (CSS px): the main monitor on dad and work, about **2048×1030**
usable, and portrait side monitors, **1024×1280** (dad) and **1080×1920** (work).
No phone layout. `BoardPage` is ONE grid with named areas: at ≥1600px wide three
columns, glass + glyph editor + glyph library | Control | Saved messages + News
feeds, and the whole page fits 2048×1030 without scrolling (keep it that way: check
the page height after adding anything). Under 1600px (portrait): the glass across
the top, then Control beside the side lists, then editor beside library. The bump
bar page is pad | key editor | Key map (all keys, tap + shift; a row selects its
key) at ≥1600px; on portrait the Key map drops below.
Preview: a SurePOS-style black housing; its footer is make · model and a
live/offline light + level. Glyph editor: fixed-width draw grid + 3x3 slot grid at
equal height (slot thumbnails use `GlyphCanvas fit="height"`), Clear in its header.
Control = mode + its settings, then a "Display" group (`DisplaySettings.svelte`:
brightness, Blank in the group head) passed in its default slot, with Self-test /
Reset (`CommandBar`) small in its header slot. HW scroll and code page are hidden
behind `DisplaySettings.svelte` `SHOW_HW_SETTINGS = false` — kept, not removed.
News feeds (`NewsFeeds.svelte`) is its own panel, shown only in dynamic mode with
alerts on.
**Shared UI patterns (`app.css`) — use these, don't restyle per panel:** panel
headers are dot + title left, any `.btn` pushed right, `.panel__note` a faint
one-line note before it; `.group` + `.group__head` + `.group__title` split a panel
into titled sections (a rule between them), with `.group__aside` at the right for
a switch that governs the whole group (Alerts, Half speed, Blank); `.seg` rows fill
the width with equal buttons, `.seg--sm` is the compact inline variant; `.ctl-row`
+ `.ctl-row__name` is "short label, then controls on one line"; `.num-grid` of
`.num` (`.num__label` above a `.num__box` holding the input and its `.num__unit`)
lines number fields up in equal columns (`--cols`, default 4); `.cols-2` is two
equal columns; `.readout` is a value at the right of a field label; hints
(`.field__hint`) are one short line, and `.field__hint--clip` cuts a variable one
with an ellipsis; `.btn--mini` is the compact button.

### News alerts (v1.5.0)
Dynamic mode, `news_enabled`: the UI offers TOPICS (`news_topics`), each backed
by curated feeds (`news.TOPICS`, v1.10.0): **tech** = NYT Tech, BBC Tech, Guardian
Tech (editorial order) + Phoronix, 404 Media, Ars (time order); **politics** = NYT
Politics, Guardian US politics, BBC US & Canada (editorial) + Politico, PBS
(time); **mississippi** = Mississippi Today, Mississippi Free Press, WJTV, Magnolia
Tribune, Darkhorse Press (all time order: each post alerts). Other outlets (AP, BBC/NYT top, Wired, The
Hill, Ars AI) stay in `news.SOURCES`, unused by the UI. `NewsFetcher` polls every
`news_interval_min` (default 2) for each feed's **lead story**; the first lead per
feed is recorded silently, a later new lead becomes the pending alert, newest wins.
**Budget:** `news_gap_min` (default 10 → at most 6 an hour): a new lead inside the
gap waits (not taken) and the newest plays when it ends; nothing new → nothing
shown. The top shows `{g2}{g3}{g5}{g0} NEWS ALERT {g6}{g4}{g3}{g7}` (7 bar glyphs,
glyph key `("dynamic", "news")`), the bottom `OUTLET: headline` scrolling in from
off the right edge, 1 + `news_repeat` passes 6 spaces apart, ending once the last
character leaves at the left (`news_alert._tape`), then back to time/weather.
**Feeds list (v1.10.0):** `GET /api/news` (`news.catalogue()`) gives each
topic's feeds; `status.json` `news.sources` carries each fetched feed's `name`,
lead `title`, `link` (http(s) only, `news.safe_link`) and `published`. The UI's
News feeds panel joins the two; unticked topics show "off" (never fetched).
**Conditional GET:** `_http_get_bytes` sends `If-None-Match`/`If-Modified-Since`
and `Accept-Encoding: gzip`; a 304 re-parses the cached body. Large feeds
(Darkhorse Press ~450 KB) would otherwise re-download every check.
`news_effect` flash/throb goes through the generic `Frame.brightness` hook. The
`show_news` command (UI **Show latest**) plays the newest lead. Headlines are
cleaned to ASCII. The stdlib XML parser is used deliberately: expat ≥ 2.4.1
refuses entity bombs and external entities (tests pin it). `status.json`
`news_shown` (v1.7.0) is the last headline PLAYED: outlet, title, link (http(s)
only), `shown_at`. It is kept in every mode until the daemon restarts; the waybar
panel reads it via `/api/status` for its **Read** button.

### Bump bar (v1.9.0; two pads v1.12.0)
**One keypad per machine**, `CHECKOUT_BUMPBAR` (`config.BUMPBAR_PAD`, from
`~/.config/checkout/env`, read by the web AND bump bar units): `m4220` on dad (the
default), `aurora` on work. A pad is a `bumpbar_pads.Pad`; everything else (service,
map, API, page) reads the active one. **Each pad has its own map file** (`bumpbar.json`,
`bumpbar-aurora.json`), so trying one pad never touches the other's map. An unknown
pad idles with the error in the status file (no crash loop).
- **M4220 (dad):** 10 keys, mounted **rotated 180°** (ports on top):
  `bumpbar_pads.ROTATED` maps each key to the code of the position diagonally
  opposite. Grey key = one-shot shift (below).
- **Aurora (work):** QMK macro pad, keys set over VIA to **F13–F18** (nothing binds
  them, so a press goes nowhere if the service is down — **never bind F13–F18 in
  Hyprland**). Six actions, no shift. Its knob (volume, push mute) rides the
  "Consumer Control" node, which is **never grabbed** (`Pad.skip_nodes`); keys are
  read from **every** grabbed node (QMK's NKRO keyboard is a second node).
- **Aurora lights (v1.13.0, needs `firmware/aurora` on the pad):** the web writes
  `lights` = `{on, brightness, keys: {k1..k6: {color "#rrggbb", level}}}` into the
  pad's map file; `LightsSync` sends only what changed over hidraw at once, reads it
  back for the status, and saves to the pad's EEPROM at most every `SAVE_GAP_S` (5 s;
  any web page can PUT, CORS is open); failures (factory firmware included) go to
  `lights_error`, never stopping the keys, and the link is retried every
  `LINK_RETRY_S` (10 s) while the pad is plugged in. "On" = the firmware's `per_key` mode (2). **`via.py`'s
  allow-list (`_allowed`, test-pinned):** version; channel 3 brightness/effect;
  channel 0 value id 1 for keys 0–5. The rest of VIA rewrites the keymap, wipes
  EEPROM or enters the bootloader. **Firmware changes** go through
  `firmware/build.sh` (QMK container, pinned commit) and a reflash at the pad:
  `firmware/README.md`. Its wire constants are tied to Python by `tests/test_firmware.py`
  and `tests/test_bumpbar_pads.py`.
**Opt-in per machine** — `install.sh --bumpbar [m4220|aurora]`; chezmoi enables it on
dad and work and installs the udev rule (`run_onchange_after_47-checkout-udev-rules`).
- **Ownership:** the web WRITES `bumpbar.json` (the map), the service WRITES
  `bumpbar-status.json`. The service never touches `state.json`: check-out actions go
  through the web API (`/api/state`, `/api/command`, library recall), like the UI.
- **Grab:** `EVIOCGRAB` on every input node of the pad's USB device, found through
  sysfs (`device_nodes`) — by-id misses "Consumer Control" — minus `Pad.skip_nodes`.
- **One-shot shift:** the bar sends every key as an instant tap (~40 ms, no repeat), so
  the grey key cannot be held. Tap grey → the next key within `SHIFT_WINDOW_S` (3 s)
  uses the `shift` layer; a shifted `repeat` action (volume/brightness) re-arms it; grey
  twice cancels. The `repeat` flag also gates auto-repeat for keypads that do repeat.
- **Actions are a fixed catalogue** (`bumpbar_actions.ACTIONS`); the page can only pick
  from it — **never add a free-form command**: any local process can reach :8000, and
  with the open CORS (`allow_origins=["*"]`) so can any web page in the browser.
  Desktop commands are argv lists, no shell, 5 s timeout; `hyprlock`/`xdg-open` are
  SPAWNED detached (a timeout would kill the lock screen) and in their own scope via
  `systemd-run --user --scope`: in the service's cgroup a `restart checkout-bumpbar` kills
  them (it killed a Firefox that "open last headline" had started). Uncaptured commands get
  /dev/null stdout+stderr: `wl-copy` forks a child that would hold a pipe open.
- **Context keys (defaults):** PRINT = `mode_cycle` (clock/message → animation,
  spectrum → layout, dynamic → colon feature); ROTATE PAGES = `mode_option` (message →
  next saved message, spectrum → bars/line, dynamic → half speed, clock → nothing);
  RECALL = `news_toggle` → daemon command `toggle_news`, which cancels ANY playing
  alert (pressed or live) or else plays the newest. Grey → PRINT = screenshot.
- **Page:** `#/bumpbar` (hash routes in `App.svelte`; the board is `BoardPage.svelte`).
  The pad is drawn like the real bar — legends only; a key's actions are in the side
  panel and its hover tooltip.
  The masthead link shows only when `/api/bumpbar` says `installed` (a status file
  exists). `bench-hp.sh` points the bump bar paths into `bench-hp/`.
- **Access:** `deploy/udev/70-checkout-bumpbar.rules` (`uaccess`, these devices only —
  not the `input` group; the Aurora's `hidraw` too). chezmoi keeps a byte-for-byte copy
  in `assets/udev/`; a test compares them, so change both. Bench: stop the service, then `python -m checkout.bumpbar
  --capture`. Every press is logged to the journal.

### UI caching (v1.4.0)
`web/app.py` `_UIFiles` serves `index.html` as `Cache-Control: no-cache` and
Vite's content-hashed `assets/*` as `immutable`. Without it a browser kept an old
page after a rebuild and ran a stale bundle (it sent a retired state key twice).

### Cell-diff writes (v1.4.0)
When the glass holds a known frame (`last_emit` is a show), the daemon calls
`driver.show_changes(old, new)`: only changed cells, `0x10 pos <bytes>` per run
(runs ≤2 cells apart merge, never across rows), one `0x14` at the end; a full
`show()` when that is no longer. A one-cell change is 4 bytes instead of 45.
**Anything that writes the glass outside the emit path must set `last_emit` to
None** (`_invalidate_caches` does; a mode change does) or the diff is computed
against the wrong glass.

## Build history

Phases 2 through 3a, v0.3.0 to v0.9.0, are in
`docs/history.md`. This file describes what the code does now.

## Versioning
Semver `major.minor.patch` read as **"big.small.bug"**.

## How to run
```bash
# Daemon (owns the serial port)
pip install -r requirements.txt
python -m checkout.daemon --dry-run   # no display; prints outgoing bytes as hex
python -m checkout.daemon             # live, opens the serial port

# Web control surface (Phase 2b) — separate process, never opens the port
pip install -r web/requirements.txt
( cd ui && npm install && npm run build )   # build the Svelte app -> ui/dist
uvicorn web.app:app --port 8000 --no-access-log   # serves UI + /api; shares state/status json

# Bump bar (dad: M4220, work: Aurora) — separate process, never opens the serial port
pip install -r requirements-bumpbar.txt # evdev
python -m checkout.bumpbar              # grabs the bar; UI page at /#/bumpbar
# dev: `uvicorn web.app:app --reload --no-access-log` + `cd ui && npm run dev` (vite proxies /api)
# --no-access-log: the UI polls /api/status ~2x/s; skip per-request 200 spam (errors/warnings still show)

# Spectrum analyzer (Phase 3a) — separate process, never opens the port
pip install -r requirements-audio.txt   # numpy + sounddevice (PortAudio)
python -m checkout.audioviz --list      # enumerate input devices -> devices.json
python -m checkout.audioviz             # capture + stream bars to the daemon (set mode "spectrum")

# HP LD220-HP next to the installed IBM (setup only): daemon + audioviz + UI on :8001
deploy/bench-hp.sh                      # own files under bench-hp/; Ctrl-C stops it
```
Env overrides: `CHECKOUT_DISPLAY` (`ibm` | `hp`), `CHECKOUT_PORT`, `CHECKOUT_BAUD`, `CHECKOUT_LOOP_HZ`,
`CHECKOUT_STATUS_HZ`, `CHECKOUT_STATE_PATH`, `CHECKOUT_STATUS_PATH`,
`CHECKOUT_LIBRARY_PATH` (web-only), `CHECKOUT_UI_DIST`, `CHECKOUT_SPECTRUM_SOCK`,
`CHECKOUT_DEVICES_PATH` (audioviz), `CHECKOUT_BUMPBAR` (`m4220` | `aurora`), `CHECKOUT_BUMPBAR_PATH`, `CHECKOUT_BUMPBAR_STATUS_PATH`,
`CHECKOUT_BUMPBAR_DEVICE`, `CHECKOUT_API` (bump bar service → web, default `http://127.0.0.1:8000`). Weather needs outbound HTTPS to
`api.open-meteo.com` from the daemon. `CHECKOUT_TICK_MS` is legacy (the loop now
uses `LOOP_HZ`; kept for `--once`).

## Serial permissions
The dev user must belong to the device's group (on Arch this is `uucp`) or run
with `sudo`:
```bash
sudo usermod -aG uucp "$USER"   # then re-login
```
The services don't pick the group up at a plain re-login: they run under the
systemd user manager, which keeps the groups it started with until every session
ends. Until then `sudo setfacl -m u:$USER:rw /dev/ttyUSBn` lets the daemon in (lost
on unplug/reboot). `install.sh` prints both lines when you're missing the port's
group; on dad and work chezmoi adds the group itself.

## Running as a service (v1.3.0, ordering fix v1.3.1)
`deploy/` installs check-out as **three systemd USER services** (plus
`checkout-bumpbar` with `--bumpbar`, v1.9.0, same unit shape) that start on
login: `checkout-daemon` (`python -m checkout.daemon`), `checkout-audioviz`
(`python -m checkout.audioviz`), `checkout-web`
(`uvicorn web.app:app --host 127.0.0.1 --port 8000 --no-access-log`). All three:
`WorkingDirectory`/`ExecStart` rooted at the repo's `.venv`, `Restart=on-failure`
`RestartSec=2`, `[Install] WantedBy=default.target`.
- **Order-independent, NO inter-unit ordering (v1.3.1).** The three units carry NO
  `After=`/`Before=`/`Wants=`/`Requires=` referencing each other or
  `default.target` — they self-coordinate at runtime (audioviz polls `state.json`
  and reconnects to the daemon's datagram socket regardless of start order;
  `SpectrumSender` drops silently if the daemon isn't listening yet; the daemon
  owns the socket lazily). A prior cosmetic `After=checkout-daemon.service` (plus
  the daemon/web `After=default.target`), combined with the `WantedBy=default.target`
  wants, formed a boot-time **ordering cycle** (`default.target` → audioviz →
  daemon → `default.target`); systemd broke it by DELETING audioviz's start job, so
  the spectrum silently didn't start on login (a manual `systemctl --user restart
  checkout-audioviz` worked). Removing all inter-unit ordering fixes it.
- **Unit templates** live in `deploy/systemd/*.service` with a `__CHECKOUT_REPO__`
  placeholder — NO personal path/hostname committed. `deploy/install.sh` resolves
  the repo root from its own location, builds the UI if `ui/dist` is missing
  (warns if npm absent), `sed`-substitutes the real path into
  `~/.config/systemd/user/`, `daemon-reload`, then `enable --now` all three.
  `deploy/uninstall.sh` does `disable --now` + removes the units + reload.
- **Display choice (v1.8.0):** `install.sh --display ibm|hp [--port PATH]` writes
  `~/.config/checkout/env`, which the daemon unit reads via
  `EnvironmentFile=-%h/.config/checkout/env`. Without `--port` it takes the only
  `/dev/serial/by-id` entry, or stops if there are several. Always pin a by-id path
  when two USB-serial adapters are plugged in: `ttyUSB0`/`ttyUSB1` can swap at boot.
- **On dad and work, chezmoi owns all of this** (units, `~/.config/checkout/env` as a
  per-host template, enabling wherever `~/dev/check-out/.venv` exists, and the
  waybar panel's check-out section). **A unit change here must also land in the
  chezmoi source** (`~/.local/share/chezmoi/dot_config/systemd/user/`), or the next
  `chezmoi apply` silently reverts it. `install.sh` is for machines outside chezmoi.
- **USER services, NOT lingering/headless (the rationale):** spectrum's system-
  audio capture taps the user's **PipeWire monitor**, which only exists inside an
  active login session. `loginctl enable-linger` is deliberately NOT run — the
  services start on login so audioviz has the PipeWire graph. Logs:
  `journalctl --user -u checkout-daemon -f`; UI at `http://127.0.0.1:8000`.
- **Tests:** `tests/test_deploy.py` checks the units are well-formed INI with the
  required sections/keys + placeholder, the scripts are executable + `bash -n`
  clean (+ shellcheck when present) and the installer seds the placeholder and
  never enables lingering. Config files, so the bar is well-formed, not behavior.

## Roadmap

See `docs/roadmap.md`.

## Credits / third-party
- **Command set:** [SNMetamorph/FutabaVfdM202MD10C](https://github.com/SNMetamorph/FutabaVfdM202MD10C)
  (**MIT**) — the authoritative Futaba M202MD10C command protocol. The
  extended-mode initialization (`0x00 0x01`) that resolved the vertical-scroll
  behavior, the 9 user-glyph codes (`0x15`–`0x1E`), and the brightness /
  code-page / cursor / reset commands were all derived from this library's
  published source. The extended-mode discovery is credited to `abomin` in that
  library. (See §3 in spec.md.)
- **Preview charset:** the 5×7 glyph bitmaps in `ui/src/lib/font5x7.ts` were
  extracted from the character photos in
  [Eigenbaukombinat/vfd_kassendisplay](https://github.com/Eigenbaukombinat/vfd_kassendisplay)
  (`charsetweb/cropped_<ascii>.jpg`), released into the public domain
  (**Unlicense**). Decoded by sampling each photo's 5×7 dot grid.
- **HP command set:** the OEM "VFD LD220 User Manual V2.3" (§4.1.2, EPSON mode),
  bundled in the `ld220` Ruby gem. Bench-confirmed items are marked in `docs/hardware.md`.

This project uses these projects' **published facts** — command bytes and glyph
bitmaps — each **independently bench-confirmed on our unit**. The driver and all
other code here is original Python.

**Weather data** by [Open-Meteo.com](https://open-meteo.com/), licensed
**CC BY 4.0**, which requires crediting them (the README carries the credit).
Free non-commercial API; keep the credit if the weather source changes.

## Hardware-confirm TODOs (bench)
- [x] ~~Which character code(s) render the 9 user glyphs~~ — RESOLVED (v0.3.1):
  9 non-contiguous codes `0x15`–`0x1A`, `0x1C`–`0x1E` (`0x1B` skipped); bitmap
  columns are bits 3-7. See "User glyphs" in `docs/history.md`.
- [x] ~~Whether code pages (`0x02` + page) change the glyph set~~ — RESOLVED
  (v0.3.1): yes; 12 pages, confirmed names 0–5. See "Code pages" in `docs/history.md`.
- [x] ~~Whether extended mode exposes the library's claimed 4 brightness levels~~
  — RESOLVED (v0.6.2): yes, four levels `0x20`/`0x40`/`0x60`/`0xFF` confirmed on glass.
- [x] ~~Whether `0x10 pos 0x13` shows a cursor at a merely-positioned cell~~ —
  RESOLVED (v1.4.0 bench): yes, but it is an **underline**, not a block, and it
  stays on across later writes, so every repaint sweeps it visibly across the
  glass. Unusable as a colon tick; weather changes the colon character instead.
  Brightness (`0x04`) is display-wide — no per-cell dimming.
