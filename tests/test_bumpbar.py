"""The bump bar service: layer logic, map reload, status file, device loop."""

import json
import os
import time

from checkout import bumpbar as bb
from checkout import bumpbar_map as bm
from checkout.bumpbar_actions import ActionError

# the a-j code of each button, whatever way the bar is mounted
_CODE = {bm.KEYCODES[c]: c for pair in bm._WIRE_COLS[0] for c in pair}
DEC, INC, NEXT, GREY, SERVE = (_CODE[b] for b in ("decrease", "increase", "next", "shift", "serve"))


def test_keypad_tap_and_release():
    k, m = bb.Keypad(), bm.default_map()
    assert k.feed(NEXT, 1, m) == ("next", "tap", "mode_next")
    assert k.feed(NEXT, 0, m) is None
    assert k.feed(99, 1, m) is None


def test_keypad_shift_layer():
    # The bar sends every key as an instant tap (bench 2026-09-28), so the grey
    # key is a ONE-SHOT shift: tap it, and the next key within the window uses
    # the shift layer.
    now = [0.0]
    k, m = bb.Keypad(clock=lambda: now[0]), bm.default_map()
    assert k.feed(GREY, 1, m) is None          # grey alone does nothing
    assert k.feed(GREY, 0, m) is None          # its instant release keeps it armed
    assert k.layer == "shift"
    now[0] = 1.0
    assert k.feed(SERVE, 1, m) == ("serve", "shift", "media_play_pause")
    assert k.layer == "tap"                 # used up by one key
    assert k.feed(SERVE, 1, m) == ("serve", "tap", "open_headline")


def test_keypad_shift_expires():
    now = [0.0]
    k, m = bb.Keypad(clock=lambda: now[0]), bm.default_map()
    k.feed(GREY, 1, m)
    now[0] = bb.SHIFT_WINDOW_S + 0.1
    assert k.layer == "tap"
    assert k.feed(SERVE, 1, m) == ("serve", "tap", "open_headline")


def test_keypad_repeat_actions_keep_shift_armed():
    # Stepping the volume: grey, then DECREASE three times = three volume steps.
    now = [0.0]
    k, m = bb.Keypad(clock=lambda: now[0]), bm.default_map()
    k.feed(GREY, 1, m)
    for t in (1.0, 3.5, 6.0):                  # each step re-arms the window
        now[0] = t
        assert k.feed(DEC, 1, m) == ("decrease", "shift", "volume_down")
    now[0] = 6.0 + bb.SHIFT_WINDOW_S + 0.1
    assert k.feed(DEC, 1, m) == ("decrease", "tap", "brightness_down")


def test_keypad_other_shift_actions_use_it_up():
    k, m = bb.Keypad(), bm.default_map()
    k.feed(GREY, 1, m)
    assert k.feed(SERVE, 1, m)[1] == "shift"       # play/pause
    assert k.layer == "tap"


def test_keypad_grey_twice_cancels():
    k, m = bb.Keypad(), bm.default_map()
    k.feed(GREY, 1, m)
    k.feed(GREY, 1, m)
    assert k.layer == "tap"


def test_keypad_repeat_only_for_repeat_actions():
    k, m = bb.Keypad(), bm.default_map()
    assert k.feed(NEXT, 2, m) is None                                 # mode_next: once
    assert k.feed(INC, 2, m) == ("increase", "tap", "brightness_up")  # repeats


def test_map_watcher_reloads_and_keeps_last_good(tmp_path):
    p = tmp_path / "m.json"
    w = bb.MapWatcher(str(p))
    assert w.current() == bm.default_map() and w.error is None
    bm.save_map(str(p), {"tap": {"next": "lock"}})
    os.utime(p, (time.time() + 5, time.time() + 5))
    assert w.current()["tap"]["next"] == "lock"
    p.write_text("{broken")
    os.utime(p, (time.time() + 10, time.time() + 10))
    assert w.current()["tap"]["next"] == "lock"
    assert "cannot read" in w.error


def test_status_writer_writes_on_change_and_heartbeat(tmp_path):
    p = tmp_path / "s.json"
    now = [100.0]
    s = bb.StatusWriter(str(p), clock=lambda: now[0])
    s.update(connected=True)
    first = json.loads(p.read_text())
    assert first["connected"] is True and first["alive"] is True
    p.unlink()
    s.tick()                     # no change, no heartbeat yet
    assert not p.exists()
    now[0] += 2.5
    s.tick()                     # heartbeat
    assert p.exists()
    s.close()
    assert json.loads(p.read_text())["alive"] is False


def _fake_sysfs(tmp_path):
    """/sys/class/input + /dev/input for the bar (event25 kbd, 26, 27 on the same
    USB device 5-2.4) and an unrelated keyboard (event6)."""
    sysfs, devdir = tmp_path / "sys" / "class" / "input", tmp_path / "dev" / "input"
    sysfs.mkdir(parents=True)
    (devdir / "by-id").mkdir(parents=True)
    usb = tmp_path / "sys" / "devices" / "usb5" / "5-2" / "5-2.4"
    other = tmp_path / "sys" / "devices" / "usb5" / "5-1"
    for ev, parent in (("event25", usb / "5-2.4:1.0" / "0003:0F39:0101.000C" / "input" / "input32"),
                       ("event26", usb / "5-2.4:1.1" / "0003:0F39:0101.000D" / "input" / "input33"),
                       ("event27", usb / "5-2.4:1.1" / "0003:0F39:0101.000D" / "input" / "input34"),
                       ("event6", other / "5-1:1.0" / "0003:046D:C548.0001" / "input" / "input6")):
        parent.mkdir(parents=True)
        (sysfs / ev).mkdir()
        (sysfs / ev / "device").symlink_to(parent)
        (devdir / ev).write_text("")
    kbd = devdir / "by-id" / "usb-Heng_Yu_Technology_M4220-event-kbd"
    kbd.symlink_to(devdir / "event25")
    return str(kbd), str(sysfs), str(devdir)


def test_device_nodes_finds_every_node_of_the_same_usb_device(tmp_path):
    # udev makes one by-id link per interface, so "Consumer Control" (event27)
    # has none; the sysfs walk still finds it. The unrelated keyboard is left alone.
    kbd, sysfs, devdir = _fake_sysfs(tmp_path)
    nodes = bb.device_nodes(kbd, sysfs=sysfs, devdir=devdir)
    assert nodes[0] == kbd
    assert [os.path.basename(n) for n in nodes[1:]] == ["event26", "event27"]


def test_device_nodes_without_sysfs_is_just_the_keyboard(tmp_path):
    kbd = tmp_path / "kbd"
    kbd.write_text("")
    assert bb.device_nodes(str(kbd), sysfs=str(tmp_path / "nope")) == [str(kbd)]


class FakeRunner:
    def __init__(self, fail=False):
        self.done, self.fail = [], fail

    def do(self, action):
        if self.fail:
            raise ActionError("web API: down")
        self.done.append(action)


def make_service(tmp_path, runner=None):
    status = bb.StatusWriter(str(tmp_path / "s.json"))
    svc = bb.Service(runner or FakeRunner(), bb.MapWatcher(str(tmp_path / "m.json")),
                     status, opener=lambda: None, sleep=lambda s: None)
    return svc


def test_handle_press_runs_action_and_records(tmp_path):
    svc = make_service(tmp_path)
    svc.handle(NEXT, 1)
    assert svc.runner.done == ["mode_next"]
    st = json.loads((tmp_path / "s.json").read_text())
    assert st["last_press"]["button"] == "next" and st["error"] is None


def test_handle_press_api_error_sets_error(tmp_path):
    svc = make_service(tmp_path, runner=FakeRunner(fail=True))
    svc.handle(NEXT, 1)                       # must not raise
    st = json.loads((tmp_path / "s.json").read_text())
    assert "down" in st["error"]


def test_run_idles_when_device_missing(tmp_path):
    sleeps = []
    status = bb.StatusWriter(str(tmp_path / "s.json"))
    svc = bb.Service(FakeRunner(), bb.MapWatcher(str(tmp_path / "m.json")), status,
                     opener=lambda: None, sleep=sleeps.append)
    ticks = iter([False, False, False, True])
    svc.run(stop=lambda: next(ticks))
    assert sleeps == [bb.RETRY_S] * 3
    assert json.loads((tmp_path / "s.json").read_text())["connected"] is False


class FakeEvent:
    def __init__(self, code, value, type=1):
        self.type, self.code, self.value = type, code, value


class FakeDevice:
    """Stands in for an evdev InputDevice: a pipe gives select() a real fd."""

    def __init__(self, path, batches, unplug_after=False):
        self.path = path
        self._r, self._w = os.pipe()
        self.batches = list(batches)
        self.unplug_after = unplug_after
        self.closed = self.ungrabbed = False
        os.write(self._w, b"x")

    def fileno(self):
        return self._r

    def read(self):
        if self.batches:
            return self.batches.pop(0)
        if self.unplug_after:
            raise OSError(19, "No such device")
        return []

    def ungrab(self):
        self.ungrabbed = True

    def close(self):
        self.closed = True
        for fd in (self._r, self._w):
            try:
                os.close(fd)
            except OSError:
                pass


def test_run_reads_keys_from_every_node_and_ignores_foreign_codes(tmp_path):
    kbd = FakeDevice("/dev/kbd", [[FakeEvent(NEXT, 1), FakeEvent(NEXT, 0)]])
    sysctl = FakeDevice("/dev/if01", [[FakeEvent(116, 1)]])  # KEY_POWER: ignored
    runner = FakeRunner()
    status = bb.StatusWriter(str(tmp_path / "s.json"))
    svc = bb.Service(runner, bb.MapWatcher(str(tmp_path / "m.json")), status,
                     opener=lambda: [kbd, sysctl], sleep=lambda s: None)
    ticks = iter([False, False, True])
    svc.run(stop=lambda: next(ticks))
    assert runner.done == ["mode_next"]
    assert kbd.ungrabbed and kbd.closed and sysctl.closed


def test_run_survives_unplug_and_reports_disconnected(tmp_path):
    kbd = FakeDevice("/dev/kbd", [], unplug_after=True)
    opens = iter([[kbd], None])
    status = bb.StatusWriter(str(tmp_path / "s.json"))
    svc = bb.Service(FakeRunner(), bb.MapWatcher(str(tmp_path / "m.json")), status,
                     opener=lambda: next(opens), sleep=lambda s: None)
    ticks = iter([False, False, True])
    svc.run(stop=lambda: next(ticks))
    assert kbd.closed
    assert json.loads((tmp_path / "s.json").read_text())["connected"] is False


def test_run_reports_permission_error(tmp_path):
    def opener():
        raise PermissionError(13, "Permission denied")

    status = bb.StatusWriter(str(tmp_path / "s.json"))
    svc = bb.Service(FakeRunner(), bb.MapWatcher(str(tmp_path / "m.json")), status,
                     opener=opener, sleep=lambda s: None)
    ticks = iter([False, True])
    svc.run(stop=lambda: next(ticks))
    assert "Permission denied" in json.loads((tmp_path / "s.json").read_text())["error"]


def test_handle_logs_an_unmapped_key(tmp_path, capsys):
    svc = make_service(tmp_path)
    svc.handle(99, 1)
    assert "unmapped key code 99" in capsys.readouterr().out
    assert svc.runner.done == []


# --- review fixes ----------------------------------------------------------------
class ExplodingRunner:
    def do(self, action):
        raise OSError(28, "No space left on device")


def test_an_action_os_error_is_not_an_unplug(tmp_path):
    # Only select()/read() failures mean the bar went away; an action or status
    # write failing must not drop and re-grab the bar.
    kbd = FakeDevice("/dev/kbd", [[FakeEvent(NEXT, 1)]])
    opens = []
    status = bb.StatusWriter(str(tmp_path / "s.json"))
    svc = bb.Service(ExplodingRunner(), bb.MapWatcher(str(tmp_path / "m.json")), status,
                     opener=lambda: opens.append(1) or [kbd], sleep=lambda s: None)
    ticks = iter([False, False, True])
    svc.run(stop=lambda: next(ticks))
    assert opens == [1]
    st = json.loads((tmp_path / "s.json").read_text())
    assert st["connected"] is True and "No space left" in st["error"]


def test_missing_evdev_is_reported_not_fatal(tmp_path):
    def opener():
        raise ModuleNotFoundError("No module named 'evdev'")

    status = bb.StatusWriter(str(tmp_path / "s.json"))
    svc = bb.Service(FakeRunner(), bb.MapWatcher(str(tmp_path / "m.json")), status,
                     opener=opener, sleep=lambda s: None)
    ticks = iter([False, True])
    svc.run(stop=lambda: next(ticks))
    assert "evdev" in json.loads((tmp_path / "s.json").read_text())["error"]


def test_unplug_clears_the_device_and_an_absent_bar_clears_old_errors(tmp_path):
    kbd = FakeDevice("/dev/kbd", [], unplug_after=True)
    calls = iter(["perm", [kbd], None])

    def opener():
        c = next(calls)
        if c == "perm":
            raise PermissionError(13, "Permission denied")
        return c

    status = bb.StatusWriter(str(tmp_path / "s.json"))
    svc = bb.Service(FakeRunner(), bb.MapWatcher(str(tmp_path / "m.json")), status,
                     opener=opener, sleep=lambda s: None)
    ticks = iter([False, False, False, True])   # perm error, connect+unplug, absent
    svc.run(stop=lambda: next(ticks))
    st = json.loads((tmp_path / "s.json").read_text())
    assert st["connected"] is False and st["device"] is None and st["error"] is None


# --- per pad (v1.12.0) -------------------------------------------------------
from checkout import bumpbar_pads, config  # noqa: E402

AURORA = bumpbar_pads.get("aurora")
F13 = 183


def _aurora_sysfs(tmp_path):
    """The Aurora's 5 input nodes on one USB device, each with its input name."""
    sysfs, devdir = tmp_path / "sys" / "class" / "input", tmp_path / "dev" / "input"
    sysfs.mkdir(parents=True)
    (devdir / "by-id").mkdir(parents=True)
    usb = tmp_path / "sys" / "devices" / "usb5" / "5-2" / "5-2.3"
    nodes = (("event29", "1.0", "001B", "input1153", "momokai Aurora"),
             ("event30", "1.2", "001D", "input1154", "momokai Aurora Mouse"),
             ("event31", "1.2", "001D", "input1155", "momokai Aurora System Control"),
             ("event256", "1.2", "001D", "input1156", "momokai Aurora Consumer Control"),
             ("event257", "1.2", "001D", "input1157", "momokai Aurora Keyboard"))
    for ev, intf, hid, inp, name in nodes:
        parent = usb / f"5-2.3:{intf}" / f"0003:69F9:0009.{hid}" / "input" / inp
        parent.mkdir(parents=True)
        (parent / "name").write_text(name + "\n")
        (sysfs / ev).mkdir()
        (sysfs / ev / "device").symlink_to(parent)
        (devdir / ev).write_text("")
    kbd = devdir / "by-id" / "usb-momokai_Aurora-event-kbd"
    kbd.symlink_to(devdir / "event29")
    return str(kbd), str(sysfs), str(devdir)


def test_device_nodes_skips_consumer_control(tmp_path):
    kbd, sysfs, devdir = _aurora_sysfs(tmp_path)
    nodes = bb.device_nodes(kbd, sysfs=sysfs, devdir=devdir, skip=("Consumer Control",))
    assert nodes[0] == kbd
    assert [os.path.basename(n) for n in nodes[1:]] == ["event30", "event31", "event257"]
    assert len(bb.device_nodes(kbd, sysfs=sysfs, devdir=devdir)) == 5


def test_keys_read_from_every_node(tmp_path):
    boot = FakeDevice("/dev/kbd", [])
    nkro = FakeDevice("/dev/event257", [[FakeEvent(F13, 1), FakeEvent(F13, 0)]])
    runner = FakeRunner()
    status = bb.StatusWriter(str(tmp_path / "s.json"))
    svc = bb.Service(runner, bb.MapWatcher(str(tmp_path / "m.json"), AURORA), status,
                     opener=lambda: [boot, nkro], sleep=lambda s: None, pad=AURORA)
    ticks = iter([False, False, True])
    svc.run(stop=lambda: next(ticks))
    assert runner.done == ["mode_prev"]
    assert json.loads((tmp_path / "s.json").read_text())["pad"] == "aurora"


def test_shiftless_keypad():
    k, m = bb.Keypad(AURORA), bm.default_map(AURORA)
    assert k.feed(F13, 1, m) == ("k1", "tap", "mode_prev")
    assert k.layer == "tap"
    assert k.feed(F13, 2, m) is None                      # mode_prev does not repeat
    m["tap"]["k1"] = "volume_up"
    assert k.feed(F13, 2, m) == ("k1", "tap", "volume_up")
    assert k.layer == "tap"


def test_unknown_pad_idles_with_error(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BUMPBAR_PAD", "x")
    monkeypatch.setattr(config, "BUMPBAR_STATUS_PATH", str(tmp_path / "s.json"))
    sleeps = []
    ticks = iter([False, False, True])
    assert bb.idle_unknown_pad("unknown pad 'x'", stop=lambda: next(ticks),
                               sleep=sleeps.append) == 0
    st = json.loads((tmp_path / "s.json").read_text())
    assert st["error"] == "unknown pad 'x'" and st["connected"] is False
    assert sleeps == [bb.RETRY_S, bb.RETRY_S]


# --- lights (per-key colour, v1.13.0) ---------------------------------------
from checkout.via import NoKeyLights, ViaError  # noqa: E402

WHITE = (255, 255, 255, 255)


def _lights(on=True, brightness=255, **keys):
    out = {"on": on, "brightness": brightness,
           "keys": {f"k{i}": {"color": "#ffffff", "level": 255} for i in range(1, 7)}}
    for k, v in keys.items():
        out["keys"][k] = v
    return out


class FakeVia:
    """The check-out firmware as LightsSync sees it. Brightness works as in
    QMK's via.c with FASTLED_SCALE8_FIXED: a set stores v * 201 >> 8; a get returns
    stored * 255 // 200. Default ``stored`` 200 = 255 written = the EEPROM default."""

    def __init__(self, effect=2, stored=200, keys=None, fail_set=False, old_firmware=False):
        self.effect, self.stored = effect, stored
        self.keys = list(keys or [WHITE] * 6)
        self.calls = []
        self.fail_set, self.old_firmware = fail_set, old_firmware
        self.transport = self
        self.closed = False

    def get_master(self):
        self.reads = getattr(self, "reads", 0) + 1
        return {"effect": self.effect, "brightness": self.stored * 255 // 200}

    def set_master(self, effect=None, brightness=None):
        if self.fail_set:
            raise ViaError("no reply from the pad")
        self.calls.append(("master", effect, brightness))
        if effect is not None:
            self.effect = effect
        if brightness is not None:
            self.stored = (brightness * 201) >> 8     # FASTLED_SCALE8_FIXED

    def save_master(self):
        self.calls.append(("save_master",))

    def get_key(self, n):
        if self.old_firmware:
            raise NoKeyLights("the pad's firmware has no per-key colour")
        return self.keys[n]

    def set_key(self, n, r, g, b, level):
        if self.fail_set:
            raise ViaError("no reply from the pad")
        self.calls.append(("key", n, r, g, b, level))
        self.keys[n] = (r, g, b, level)

    def save_keys(self):
        self.calls.append(("save_keys",))

    def close(self):
        self.closed = True


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _sync(tmp_path, pad=AURORA, via=None, connect=None, clock=None):
    status = bb.StatusWriter(str(tmp_path / "s.json"))
    calls = []

    def _connect(path):
        calls.append(path)
        return via() if callable(via) and not isinstance(via, FakeVia) else via
    sync = bb.LightsSync(pad, status, connect=connect or _connect, clock=clock or Clock())
    return sync, status, calls


def _st(tmp_path):
    return json.loads((tmp_path / "s.json").read_text())


def test_lights_sync_noop_without_lights_pad(tmp_path):
    sync, _, calls = _sync(tmp_path, pad=bumpbar_pads.get("m4220"), via=FakeVia())
    sync.on_connect("/dev/kbd", _lights(brightness=0))
    sync.apply(_lights(brightness=0))
    assert calls == []


def test_on_connect_reads_master_and_keys_into_status(tmp_path):
    via = FakeVia(keys=[(255, 0, 0, 128)] + [WHITE] * 5)
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", None)
    st = _st(tmp_path)["lights"]
    assert st["on"] is True and st["brightness"] == 255
    assert st["keys"]["k1"] == {"color": "#ff0000", "level": 128}
    assert st["keys"]["k6"] == {"color": "#ffffff", "level": 255}
    assert via.calls == []


def test_on_means_the_per_key_mode(tmp_path):
    """After a flash the stored mode may still be 1 (solid): that is not on."""
    via = FakeVia(effect=1)
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", _lights())
    assert via.calls == [("master", 2, None), ("save_master",)]


def test_off_sends_effect_zero(tmp_path):
    via = FakeVia()
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", _lights(on=False))
    assert via.calls == [("master", 0, None), ("save_master",)]


def test_changed_keys_only_then_one_save(tmp_path):
    via = FakeVia()
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", None)
    want = _lights(k2={"color": "#00ff80", "level": 10}, k5={"color": "#ffffff", "level": 0})
    for _ in range(3):
        sync.apply(want)
    assert via.calls == [("key", 1, 0, 255, 128, 10), ("key", 4, 255, 255, 255, 0), ("save_keys",)]
    assert _st(tmp_path)["lights"]["keys"]["k2"] == {"color": "#00ff80", "level": 10}


def test_brightness_change_saves_master_once(tmp_path):
    via = FakeVia()
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", None)
    for _ in range(3):
        sync.apply(_lights(brightness=100))
    assert via.calls == [("master", None, 100), ("save_master",)]


def test_scaled_brightness_read_back_is_not_a_change(tmp_path):
    """255 is stored as 200 and reads back as 255 (bench, work 2026-12-08): a
    reconnect must not rewrite it."""
    via = FakeVia(stored=200)
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", _lights(brightness=255))
    sync.on_disconnect()
    sync.on_connect("/dev/kbd", _lights(brightness=255))
    sync.apply(_lights(brightness=255))
    assert via.calls == []


def test_mid_brightness_reported_as_what_reproduces_it(tmp_path):
    """Pad set to half (stored 100, reads 127), no lights stored: status shows a
    value that, sent back, changes nothing on the pad."""
    via = FakeVia(stored=100)
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", None)
    shown = _st(tmp_path)["lights"]["brightness"]
    assert (shown * 201) >> 8 == 100 and abs(shown - 128) <= 1
    sync.apply(_lights(brightness=shown))
    assert via.calls == []


def test_reconnect_at_mid_brightness_writes_nothing(tmp_path):
    """The bench bug: every connect re-sent the master. At any brightness the
    file's value, stored by the pad, must read back as no change."""
    for b in (0, 1, 76, 128, 254, 255):
        via = FakeVia()
        sync, _, _ = _sync(tmp_path, via=via)
        sync.on_connect("/dev/kbd", _lights(brightness=b))
        sync.on_disconnect()
        via.calls.clear()
        sync.on_connect("/dev/kbd", _lights(brightness=b))
        assert via.calls == [], b


def test_equal_lights_send_nothing(tmp_path):
    via = FakeVia()
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", _lights())
    assert via.calls == []


def test_missing_desired_touches_nothing(tmp_path):
    via = FakeVia()
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", None)
    sync.apply(None)
    assert via.calls == []


def test_old_firmware_reports_and_keys_go_on(tmp_path):
    via = FakeVia(old_firmware=True)
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", _lights(brightness=0))
    assert "firmware has no per-key colour" in _st(tmp_path)["lights_error"]
    assert via.calls == [] and via.closed
    sync.apply(_lights(brightness=0))        # nothing to send to: no crash
    assert via.calls == []


def test_lights_sync_survives_transport_error(tmp_path):
    bad = FakeVia(fail_set=True)
    sync, _, _ = _sync(tmp_path, via=bad)
    sync.on_connect("/dev/kbd", _lights(brightness=0))       # must not raise
    assert "no reply" in _st(tmp_path)["lights_error"]
    assert bad.closed
    good = FakeVia()
    sync.connect = lambda path: good
    sync.on_disconnect()
    sync.on_connect("/dev/kbd", _lights(brightness=0))
    assert good.calls == [("master", None, 0), ("save_master",)]
    assert _st(tmp_path)["lights_error"] is None


def test_lights_sync_reports_open_error(tmp_path):
    def denied(path):
        raise PermissionError(13, "Permission denied", "/dev/hidraw16")
    sync, status, _ = _sync(tmp_path, connect=denied)
    nkro = FakeDevice("/dev/event257", [[FakeEvent(F13, 1)]])
    runner = FakeRunner()
    svc = bb.Service(runner, bb.MapWatcher(str(tmp_path / "m.json"), AURORA), status,
                     opener=lambda: [nkro], sleep=lambda s: None, pad=AURORA, lights=sync)
    ticks = iter([False, False, True])
    svc.run(stop=lambda: next(ticks))
    assert "/dev/hidraw16" in _st(tmp_path)["lights_error"]
    assert runner.done == ["mode_prev"]


def test_watcher_keeps_keys_when_lights_stale(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"tap": {"k1": "none"}, "lights": {"effect": 23}}))
    w = bb.MapWatcher(str(p), AURORA)
    cur = w.current()
    assert cur["tap"]["k1"] == "none" and "lights" not in cur
    assert w.error.startswith("lights ignored:")



# --- final minors (v1.13.1) ---------------------------------------------------
def test_failed_write_retries_the_link_later(tmp_path):
    """One failed write must not leave the lights dead until a replug."""
    clock = Clock()
    vias = [FakeVia(fail_set=True), FakeVia()]
    sync, _, calls = _sync(tmp_path, via=lambda: vias.pop(0), clock=clock)
    want = _lights(brightness=0)
    sync.on_connect("/dev/kbd", want)
    assert "no reply" in _st(tmp_path)["lights_error"] and len(calls) == 1
    clock.t += bb.LINK_RETRY_S - 1
    sync.apply(want)
    assert len(calls) == 1                      # not yet
    clock.t += 2
    sync.apply(want)
    assert len(calls) == 2
    assert _st(tmp_path)["lights_error"] is None
    assert _st(tmp_path)["lights"]["brightness"] == 0


def test_unplug_stops_retrying(tmp_path):
    clock = Clock()
    sync, _, calls = _sync(tmp_path, via=FakeVia(fail_set=True), clock=clock)
    sync.on_connect("/dev/kbd", _lights(brightness=0))
    sync.on_disconnect()
    clock.t += 3 * bb.LINK_RETRY_S
    sync.apply(_lights(brightness=0))
    assert len(calls) == 1


def test_old_firmware_error_logged_once(tmp_path, capsys):
    clock = Clock()
    sync, _, calls = _sync(tmp_path, via=FakeVia(old_firmware=True), clock=clock)
    sync.on_connect("/dev/kbd", _lights())
    for _ in range(3):
        clock.t += bb.LINK_RETRY_S + 1
        sync.apply(_lights())
    assert len(calls) == 4
    assert capsys.readouterr().out.count("no per-key colour") == 1


def test_saves_at_most_once_per_gap(tmp_path):
    """A page (or any web page, CORS is open) sending changes in a loop must
    not write the pad's EEPROM on every tick: values go out at once, saves at
    most every SAVE_GAP_S, and the last value is always saved."""
    clock = Clock()
    via = FakeVia()
    sync, _, _ = _sync(tmp_path, via=via, clock=clock)
    sync.on_connect("/dev/kbd", None)
    for i, b in enumerate((10, 20, 30, 40)):
        clock.t += 1
        sync.apply(_lights(brightness=b))
    sets = [c for c in via.calls if c[0] == "master"]
    assert [c[2] for c in sets] == [10, 20, 30, 40]
    assert via.calls.count(("save_master",)) == 1
    clock.t += bb.SAVE_GAP_S
    sync.apply(_lights(brightness=40))
    assert via.calls.count(("save_master",)) == 2
    clock.t += bb.SAVE_GAP_S
    sync.apply(_lights(brightness=40))
    assert via.calls.count(("save_master",)) == 2     # nothing new to save


def test_key_saves_are_spaced_too(tmp_path):
    clock = Clock()
    via = FakeVia()
    sync, _, _ = _sync(tmp_path, via=via, clock=clock)
    sync.on_connect("/dev/kbd", None)
    sync.apply(_lights(k1={"color": "#ff0000", "level": 255}))
    clock.t += 1
    sync.apply(_lights(k1={"color": "#00ff00", "level": 255}))
    assert via.calls.count(("save_keys",)) == 1
    clock.t += bb.SAVE_GAP_S
    sync.apply(_lights(k1={"color": "#00ff00", "level": 255}))
    assert via.calls.count(("save_keys",)) == 2


def test_status_is_read_back_from_the_pad(tmp_path):
    """After a write the status shows what the pad reports, not what was sent."""
    via = FakeVia()
    sync, _, _ = _sync(tmp_path, via=via)
    sync.on_connect("/dev/kbd", None)
    via_set_key = via.set_key

    def lossy(n, r, g, b, level):       # a pad that keeps a different level
        via_set_key(n, r, g, b, min(level, 100))
    via.set_key = lossy
    want = _lights(k3={"color": "#123456", "level": 200})
    sync.apply(want)
    assert _st(tmp_path)["lights"]["keys"]["k3"] == {"color": "#123456", "level": 100}
    sent = len(via.calls)
    sync.apply(want)                    # the pad keeping 100 is not a reason to resend
    assert len(via.calls) == sent


def test_handle_uses_the_service_pad_not_config(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(config, "BUMPBAR_PAD", "m4220")
    status = bb.StatusWriter(str(tmp_path / "s.json"))
    svc = bb.Service(FakeRunner(), bb.MapWatcher(str(tmp_path / "m.json"), AURORA), status,
                     opener=lambda: None, sleep=lambda s: None, pad=AURORA,
                     lights=_sync(tmp_path, via=FakeVia())[0])
    svc.handle(F13, 1)
    assert "unmapped" not in capsys.readouterr().out
