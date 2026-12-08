"""check-out bump bar service: a keypad's keys drive check-out + desktop.

The pad is per machine (``CHECKOUT_BUMPBAR``, ``bumpbar_pads``): dad's TG3 M4220
(ten keys, the grey one a one-shot shift) or work's momokai Aurora (six keys
sending F13-F18, no shift, VIA-controlled lights; its volume knob is left to
the desktop).

    python -m checkout.bumpbar            # run (grabs the bar; keys stop typing)
    python -m checkout.bumpbar --capture  # bench: print key codes, run nothing

It GRABS the bar's input nodes (EVIOCGRAB: exclusive, so no key reaches
Hyprland or a focused window), maps each press through the two-layer key map
(``bumpbar.json``, written by the web; the grey key is a one-shot shift: tap
it, then a key) and runs the action. It writes
``bumpbar-status.json`` for the page. Missing bar = idle and retry every 2 s, so
the service is harmless on a machine without one — but it is only installed
where a bar lives (install.sh --bumpbar).
"""

from __future__ import annotations

import argparse
import os
import select
import signal
import sys
import time
from datetime import datetime, timezone

from checkout import bumpbar_pads, config
from checkout.bumpbar_actions import BY_ID, ActionError, ApiClient, Runner
from checkout.bumpbar_map import MapError, button_for, default_map, load_map_checked
from checkout.bumpbar_pads import Pad, PadError
from checkout.state import atomic_write_json
from checkout.usbsys import input_usb_device as _usb_device
from checkout.via import HidrawTransport, Via, ViaError, find_hidraw

RETRY_S = 2.0
HEARTBEAT_S = 2.0
# How long a tap on the grey key keeps the shift layer armed.
SHIFT_WINDOW_S = 3.0
# select() timeout: short enough that an expired shift clears on the page promptly.
POLL_S = 0.5
EV_KEY = 1  # linux input-event-codes.h


def _log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] bumpbar: {msg}", flush=True)


def device_path() -> str:
    """The keyboard node to open: CHECKOUT_BUMPBAR_DEVICE, else the pad's own."""
    return config.BUMPBAR_DEVICE or bumpbar_pads.active().device


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Keypad:
    """Layer logic. ``feed`` takes one key event (value 1 down, 2 auto-repeat,
    0 up) and returns ``(button, layer, action)`` when an action should run.

    The grey key is a ONE-SHOT shift. The M4220 sends every key as an instant
    tap — down and up within ~40 ms however long it is held (bench 2026-09-28) —
    so a held modifier can't be seen. Tap grey, then tap a key within
    SHIFT_WINDOW_S: that key uses the shift layer. Grey twice cancels. A shifted
    ``repeat`` action (volume, brightness) re-arms the window, so steps chain.
    """

    def __init__(self, pad: Pad | None = None, clock=time.monotonic) -> None:
        self.pad = pad or bumpbar_pads.active()
        self.clock = clock
        self._armed_until: float | None = None

    @property
    def layer(self) -> str:
        if self._armed_until is not None and self.clock() <= self._armed_until:
            return "shift"
        self._armed_until = None
        return "tap"

    def feed(self, code: int, value: int, keymap: dict):
        button = button_for(code, self.pad)
        if button is None or value == 0:
            return None
        if self.pad.shift is not None and button == self.pad.shift:
            if value == 1:
                self._armed_until = (None if self.layer == "shift"
                                     else self.clock() + SHIFT_WINDOW_S)
            return None
        layer = self.layer
        action = keymap[layer][button]
        if value == 2 and not BY_ID[action].repeat:
            return None
        if value == 1:
            # A shifted volume/brightness step keeps the shift armed so the next
            # step needs no grey tap; any other action uses the shift up.
            keep = layer == "shift" and BY_ID[action].repeat
            self._armed_until = self.clock() + SHIFT_WINDOW_S if keep else None
        return button, layer, action


class MapWatcher:
    """Re-reads the map only when its mtime changes; keeps the last good map."""

    def __init__(self, path: str, pad: Pad | None = None) -> None:
        self.path = path
        self.pad = pad or bumpbar_pads.active()
        self._mtime: float | None = None
        self._map = default_map(self.pad)
        self.error: str | None = None

    def current(self) -> dict:
        try:
            mtime = os.stat(self.path).st_mtime
        except FileNotFoundError:
            mtime = None
        if mtime != self._mtime:
            self._mtime = mtime
            try:
                self._map, self.error = load_map_checked(self.path, self.pad)
                if self.error:
                    _log(f"map: {self.error} (keys kept, lights left alone)")
            except MapError as exc:
                self.error = str(exc)
                _log(f"map: {exc} (keeping the last good map)")
        return self._map


class StatusWriter:
    """bumpbar-status.json: written on change, plus a heartbeat for liveness."""

    def __init__(self, path: str, clock=time.monotonic) -> None:
        self.path = path
        self.clock = clock
        self.fields = {"alive": True, "connected": False, "device": None,
                       "layer": "tap", "last_press": None, "error": None,
                       "lights": None, "lights_error": None}
        self._written: float | None = None

    def _write(self) -> None:
        atomic_write_json(self.path, {**self.fields, "updated_at": _now_iso()},
                          prefix=".bumpbar-status-")
        self._written = self.clock()

    def update(self, **fields) -> None:
        if any(self.fields.get(k) != v for k, v in fields.items()):
            self.fields.update(fields)
            self._write()

    def tick(self) -> None:
        if self._written is None or self.clock() - self._written >= HEARTBEAT_S:
            self._write()

    def close(self) -> None:
        self.fields.update(alive=False, connected=False)
        self._write()


def _connect_via(kbd_path: str) -> Via:
    path = find_hidraw(kbd_path)
    if path is None:
        raise ViaError(f"no VIA node found for {kbd_path}")
    return Via(HidrawTransport(path))


# The Aurora's firmware caps brightness at 200. QMK's via.c stores a written v
# as scale8(v, 200), which with FASTLED_SCALE8_FIXED (QMK sets it whenever
# lib8tion is in) is v * 201 >> 8, and answers a read with stored * 255 // 200:
# 255 is stored as 200 and reads back 255 (bench, work 2026-12-08). check-out
# compares on the stored scale.
MAX_BRIGHTNESS = 200


def _stored(brightness: int) -> int:
    """What the pad stores when ``brightness`` (0-255) is written."""
    return (brightness * (MAX_BRIGHTNESS + 1)) >> 8


def _from_read(read: int) -> int:
    """The stored value behind a read (the read is stored * 255 // 200)."""
    for s in range(MAX_BRIGHTNESS + 1):
        if s * 255 // MAX_BRIGHTNESS >= read:
            return s
    return MAX_BRIGHTNESS


def _label(stored: int) -> int:
    """The smallest 0-255 brightness that, written, stores ``stored``."""
    return min(255, -(-stored * 256 // (MAX_BRIGHTNESS + 1)))


def _hex(r: int, g: int, b: int) -> str:
    return f"#{r:02x}{g:02x}{b:02x}"


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


# A light write that fails drops the pad link; it is opened again this long
# after, while the pad stays plugged in (a replug also reopens it at once).
LINK_RETRY_S = 10.0
# Values go to the pad at once, but its EEPROM is written at most this often:
# the map file can change in a loop (any web page can PUT, CORS is open).
SAVE_GAP_S = 5.0


class LightsSync:
    """Keeps a pad's lights equal to the ``lights`` in its map file.

    On connect it reads what the pad has (master effect + brightness, and each
    key's colour and level); from then on any difference from the file is sent
    (only what changed), read back for the status, and saved on the pad, at most
    once per ``SAVE_GAP_S`` for the master and for the keys, so the pad keeps the
    look with check-out stopped. "On" means the pad runs the per-key effect
    (``Pad.lights_on_effect``); any other mode, such as the solid colour left
    over from before a flash, counts as off. No ``lights`` in the file = leave
    the pad alone. Any failure (including old firmware without per-key colour)
    lands in ``lights_error``, never stops the keys, and the link is retried
    every ``LINK_RETRY_S`` while the pad is plugged in. A save still pending at
    unplug is lost; the next connect sends the file's values again."""

    def __init__(self, pad: Pad, status: StatusWriter, connect=None,
                 clock=time.monotonic) -> None:
        self.pad = pad
        self.status = status
        self.connect = connect or _connect_via
        self.clock = clock
        self.via: Via | None = None
        self.kbd_path: str | None = None         # set while the pad is plugged in
        self.retry_at: float | None = None
        self.last_error: str | None = None
        # What check-out last sent (or read at connect): the diff is against this,
        # so a pad that keeps a different value is not rewritten every tick.
        self.sent_effect: int | None = None
        self.sent_stored: int | None = None
        self.sent_keys: list[tuple[int, int, int, int]] | None = None
        # What the pad reports (status).
        self.effect: int | None = None
        self.stored: int | None = None           # brightness as the pad stores it
        self.keys: list[tuple[int, int, int, int]] | None = None
        self.brightness: int | None = None       # the 0-255 value shown for it
        self.pending_master = self.pending_keys = False
        self.saved_master_at = self.saved_keys_at = float("-inf")

    def on_connect(self, kbd_path: str, desired: dict | None) -> None:
        if not self.pad.has_lights:
            return
        self.kbd_path = kbd_path
        self._open(desired)

    def _open(self, desired: dict | None) -> None:
        try:
            self.via = self.connect(self.kbd_path)
            self._read_master()
            self.keys = [self.via.get_key(i) for i in range(len(self.pad.buttons))]
        except OSError as exc:
            self._fail(exc)
            return
        self.sent_effect, self.sent_stored = self.effect, self.stored
        self.sent_keys = list(self.keys)
        self.brightness = _label(self.stored)
        self.retry_at = self.last_error = None
        self._report()
        self.apply(desired)

    def _read_master(self) -> None:
        master = self.via.get_master()
        self.effect, self.stored = master["effect"], _from_read(master["brightness"])

    def apply(self, desired: dict | None) -> None:
        if self.via is None:
            if self.kbd_path and self.retry_at is not None and self.clock() >= self.retry_at:
                self._open(desired)
            return
        if not desired:
            return
        effect = self.pad.lights_on_effect if desired["on"] else 0
        stored = _stored(desired["brightness"])
        set_effect = effect if effect != self.sent_effect else None
        set_bright = desired["brightness"] if stored != self.sent_stored else None
        wanted = [(*_rgb(desired["keys"][b.id]["color"]), desired["keys"][b.id]["level"])
                  for b in self.pad.buttons]
        changed = [i for i, k in enumerate(wanted) if k != self.sent_keys[i]]
        try:
            if set_effect is not None or set_bright is not None:
                self.via.set_master(effect=set_effect, brightness=set_bright)
                self.sent_effect, self.sent_stored = effect, stored
                self.pending_master = True
                self._read_master()
            for i in changed:
                self.via.set_key(i, *wanted[i])
                self.sent_keys[i] = wanted[i]
                self.pending_keys = True
                self.keys[i] = self.via.get_key(i)
            self._save_due()
        except OSError as exc:
            self._fail(exc)
            return
        label = desired["brightness"] if self.stored == stored else _label(self.stored)
        if set_effect is not None or set_bright is not None or changed:
            _log(f"lights → on={desired['on']} brightness={desired['brightness']} "
                 f"keys={[self.pad.buttons[i].id for i in changed]}")
        elif label == self.brightness:
            return
        self.brightness = label
        self._report()

    def _save_due(self) -> None:
        now = self.clock()
        if self.pending_master and now - self.saved_master_at >= SAVE_GAP_S:
            self.via.save_master()
            self.pending_master, self.saved_master_at = False, now
        if self.pending_keys and now - self.saved_keys_at >= SAVE_GAP_S:
            self.via.save_keys()
            self.pending_keys, self.saved_keys_at = False, now

    def _report(self) -> None:
        lights = {
            "on": self.effect == self.pad.lights_on_effect,
            "brightness": self.brightness,
            "keys": {b.id: {"color": _hex(*self.keys[i][:3]), "level": self.keys[i][3]}
                     for i, b in enumerate(self.pad.buttons)},
        }
        self.status.update(lights=lights, lights_error=None)

    def _fail(self, exc: OSError) -> None:
        message = f"lights: {exc}"
        if message != self.last_error:          # a retry failing the same way stays quiet
            _log(message)
        self.last_error = message
        self._drop()
        self.retry_at = self.clock() + LINK_RETRY_S
        self.status.update(lights_error=message)

    def _drop(self) -> None:
        if self.via is not None:
            self.via.transport.close()
        self.via = None
        self.effect = self.stored = self.keys = self.brightness = None
        self.sent_effect = self.sent_stored = self.sent_keys = None
        self.pending_master = self.pending_keys = False
        self.status.update(lights=None)

    def on_disconnect(self) -> None:
        self._drop()
        self.kbd_path = self.retry_at = self.last_error = None


def _input_name(sysfs: str, event: str) -> str:
    try:
        with open(os.path.join(sysfs, event, "device", "name"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def device_nodes(kbd_path: str, sysfs: str = "/sys/class/input",
                 devdir: str = "/dev/input", skip: tuple[str, ...] = ()) -> list[str]:
    """The keyboard node plus every other input node of the same USB device
    ("System Control", "Consumer Control"), so none of its codes reach the
    desktop. Walks sysfs: udev makes only one by-id link per USB interface, so
    by-id alone misses one. Keyboard first. A node whose input name ends in a
    ``skip`` suffix is left out (the Aurora's "Consumer Control": its knob)."""
    kbd_event = os.path.basename(os.path.realpath(kbd_path))
    usb = _usb_device(sysfs, kbd_event)
    if usb is None:
        return [kbd_path]
    try:
        events = [e for e in os.listdir(sysfs) if e.startswith("event") and e != kbd_event]
    except OSError:
        return [kbd_path]
    siblings = sorted((e for e in events if _usb_device(sysfs, e) == usb
                       and not _input_name(sysfs, e).endswith(skip)),
                      key=lambda e: int(e[5:]) if e[5:].isdigit() else 0)
    return [kbd_path, *(os.path.join(devdir, e) for e in siblings)]


def open_devices(kbd_path: str, skip: tuple[str, ...] = ()):
    """Open + grab every node of the bar; None when the bar is absent."""
    if not os.path.exists(kbd_path):
        return None
    import evdev  # only machines with a bar install it (requirements-bumpbar.txt)

    devices = []
    try:
        for path in device_nodes(kbd_path, skip=skip):
            dev = evdev.InputDevice(path)
            devices.append(dev)
            dev.grab()
    except OSError:
        for dev in devices:
            dev.close()
        raise
    return devices


def _close_all(devices, ungrab: bool = False) -> None:
    for dev in devices:
        try:
            if ungrab:
                dev.ungrab()
        except OSError:
            pass
        try:
            dev.close()
        except OSError:
            pass


class Service:
    def __init__(self, runner, watcher: MapWatcher, status: StatusWriter,
                 opener=None, sleep=time.sleep, pad: Pad | None = None,
                 lights: LightsSync | None = None) -> None:
        self.pad = pad or bumpbar_pads.active()
        self.runner = runner
        self.watcher = watcher
        self.status = status
        self.opener = opener or (lambda: open_devices(device_path(), self.pad.skip_nodes))
        self.sleep = sleep
        self.keypad = Keypad(self.pad)
        self.status.update(pad=self.pad.id)
        self.lights = lights or LightsSync(self.pad, status)

    def handle(self, code: int, value: int) -> None:
        if value == 1 and button_for(code, self.pad) is None:
            _log(f"unmapped key code {code} (not a {self.pad.name} key)")
        hit = self.keypad.feed(code, value, self.watcher.current())
        self.status.update(layer=self.keypad.layer)
        if hit is None:
            return
        button, layer, action = hit
        error = self.watcher.error
        mark = "⇧ " if layer == "shift" else ""
        try:
            self.runner.do(action)
            _log(f"{mark}{button} → {action}")
        except ActionError as exc:
            error = str(exc)
            _log(f"{mark}{button} → {action}: {exc}")
        except Exception as exc:  # an action must never take the service down
            error = f"{action}: {exc}"
            _log(f"{mark}{button} → {action}: unexpected {exc!r}")
        self.status.update(error=error, last_press={
            "button": button, "layer": layer, "action": action, "at": _now_iso()})

    def run(self, stop) -> None:
        devices = None
        while not stop():
            if devices is None:
                try:
                    devices = self.opener()
                    if devices is None:
                        self.status.update(error=None)  # simply absent
                except ImportError:
                    self.status.update(error="python-evdev is not installed "
                                             "(pip install -r requirements-bumpbar.txt)")
                    devices = None
                except OSError as exc:
                    self.status.update(error=f"cannot open the bar: {exc}")
                    devices = None
                if devices is None:
                    self.status.update(connected=False, device=None)
                    self.status.tick()
                    self.sleep(RETRY_S)
                    continue
                _log(f"grabbed {len(devices)} node(s) at {devices[0].path}")
                self.keypad = Keypad(self.pad)
                self.status.update(connected=True, device=devices[0].path,
                                   layer="tap", error=None)
                self.lights.on_connect(devices[0].path, self.watcher.current().get("lights"))
            # Only select()/read() failing means the bar went away. Events are
            # collected first and handled outside the try, so an action failing
            # can never be mistaken for an unplug.
            keys = []
            try:
                ready, _, _ = select.select(devices, [], [], POLL_S)
                for dev in ready:
                    for ev in dev.read():
                        # Keys from EVERY grabbed node: a QMK pad with NKRO sends
                        # them on its second "Keyboard" node, not the boot one.
                        # Codes no pad key uses are logged and ignored.
                        if ev.type == EV_KEY:
                            keys.append((ev.code, ev.value))
            except OSError:
                _log("bar disconnected")
                _close_all(devices)
                devices = None
                self.lights.on_disconnect()
                self.status.update(connected=False, device=None, layer="tap")
            for code, value in keys:
                self.handle(code, value)
            if devices is not None:
                self.lights.apply(self.watcher.current().get("lights"))
            self.status.update(layer=self.keypad.layer)  # an armed shift expiring
            self.status.tick()
        _close_all(devices or [], ungrab=True)
        self.lights.on_disconnect()


def capture(kbd_path: str, pad: Pad) -> int:
    """Bench mode: grab EVERY node (the knob's too) and print every key event,
    run nothing. Ctrl-C to stop."""
    import evdev

    devices = open_devices(kbd_path)
    if devices is None:
        print(f"no bar at {kbd_path}", file=sys.stderr)
        return 1
    print("press keys (Ctrl-C stops):", flush=True)
    try:
        while True:
            ready, _, _ = select.select(devices, [], [])
            for dev in ready:
                for ev in dev.read():
                    if ev.type == EV_KEY:
                        name = evdev.ecodes.KEY.get(ev.code, ev.code)
                        print(f"{os.path.basename(dev.path)}  code={ev.code} {name} "
                              f"value={ev.value} → {button_for(ev.code, pad)}", flush=True)
    except KeyboardInterrupt:
        return 0
    finally:
        _close_all(devices, ungrab=True)


def idle_unknown_pad(error: str, stop, sleep=time.sleep) -> int:
    """CHECKOUT_BUMPBAR names no known pad: say so in the status file and wait
    for SIGTERM. Exiting instead would make systemd restart it every 2 s."""
    _log(f"{error}: idle (set CHECKOUT_BUMPBAR to one of {', '.join(bumpbar_pads.PADS)})")
    status = StatusWriter(config.BUMPBAR_STATUS_PATH)
    status.update(error=error, connected=False)
    try:
        while not stop():
            status.tick()
            sleep(RETRY_S)
    finally:
        status.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m checkout.bumpbar")
    parser.add_argument("--capture", action="store_true",
                        help="print key codes instead of running actions")
    args = parser.parse_args(argv)

    stopping = False

    def _stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        pad = bumpbar_pads.active()
    except PadError as exc:
        return idle_unknown_pad(str(exc), stop=lambda: stopping)
    if args.capture:
        return capture(device_path(), pad)
    status = StatusWriter(config.BUMPBAR_STATUS_PATH)
    service = Service(Runner(ApiClient(config.API_URL)), MapWatcher(config.BUMPBAR_PATH, pad),
                      status, pad=pad)
    _log(f"watching {device_path()}")
    try:
        service.run(stop=lambda: stopping)
    finally:
        status.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
