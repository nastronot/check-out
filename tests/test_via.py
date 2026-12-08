"""The VIA client: only the four lighting/version commands, 32-byte packets."""

import os

import pytest

from checkout import via

MASTER = {"effect": 2, "brightness": 200}


def _reply(*head):
    return bytes(head) + bytes(32 - len(head))


class FakeTransport:
    """Records packets; answers like the check-out firmware (``master`` and
    ``keys`` hold its state). ``old_firmware`` answers channel 0 with FF."""

    def __init__(self, master=None, keys=None, script=None, old_firmware=False):
        self.sent = []
        self.master = dict(master or MASTER)
        self.keys = [list(k) for k in (keys or [(255, 255, 255, 255)] * 6)]
        self.script = script          # optional fixed list of replies
        self.old_firmware = old_firmware
        self.closed = False

    def write(self, data):
        assert len(data) == 32
        self.sent.append(bytes(data))

    def read(self, timeout):
        if self.script is not None:
            return self.script.pop(0) if self.script else None
        pkt = self.sent[-1]
        cmd, ch = pkt[0], pkt[1]
        if cmd == 0x01:
            return _reply(0x01, 0x00, 0x0C)
        if ch == 0x00:
            if self.old_firmware:
                return _reply(0xFF, *pkt[1:4])
            key = pkt[3]
            if cmd == 0x08:
                return _reply(0x08, 0x00, 0x01, key, *self.keys[key])
            if cmd == 0x07:
                self.keys[key] = list(pkt[4:8])
            return _reply(*pkt[:8])
        if cmd == 0x08:
            vid = pkt[2]
            body = {1: self.master["brightness"], 2: self.master["effect"]}[vid]
            return _reply(0x08, 0x03, vid, body)
        return _reply(*pkt[:4])

    def close(self):
        self.closed = True


def test_packets_are_32_bytes():
    t = FakeTransport()
    via.Via(t).protocol_version()
    assert [len(p) for p in t.sent] == [32]


def test_protocol_version():
    assert via.Via(FakeTransport()).protocol_version() == 12


def test_get_master():
    assert via.Via(FakeTransport()).get_master() == MASTER


def test_set_master_sends_only_given():
    t = FakeTransport()
    via.Via(t).set_master(brightness=0)
    assert t.sent == [_reply(0x07, 0x03, 0x01, 0x00)]


def test_set_master_effect():
    t = FakeTransport()
    via.Via(t).set_master(effect=2, brightness=120)
    assert sorted(t.sent) == sorted([_reply(0x07, 0x03, 0x02, 2), _reply(0x07, 0x03, 0x01, 120)])


def test_save_master():
    t = FakeTransport()
    via.Via(t).save_master()
    assert t.sent == [_reply(0x09, 0x03)]


def test_get_key():
    t = FakeTransport(keys=[(1, 2, 3, 4)] + [(0, 0, 0, 0)] * 5)
    assert via.Via(t).get_key(0) == (1, 2, 3, 4)
    assert t.sent == [_reply(0x08, 0x00, 0x01, 0)]


def test_set_key():
    t = FakeTransport()
    via.Via(t).set_key(5, 10, 20, 30, 40)
    assert t.sent == [_reply(0x07, 0x00, 0x01, 5, 10, 20, 30, 40)]
    assert t.keys[5] == [10, 20, 30, 40]


def test_save_keys():
    t = FakeTransport()
    via.Via(t).save_keys()
    assert t.sent == [_reply(0x09, 0x00, 0x01)]


def test_get_key_on_old_firmware_names_it():
    with pytest.raises(via.NoKeyLights, match="firmware has no per-key colour"):
        via.Via(FakeTransport(old_firmware=True)).get_key(0)


@pytest.mark.parametrize("cmd", [0x0A, 0x0B, 0x05, 0x13, 0x15, 0x02])
def test_only_allowed_commands_can_be_sent(cmd):
    t = FakeTransport()
    with pytest.raises(via.ViaError):
        via.Via(t)._send(bytes([cmd]))
    assert t.sent == []


@pytest.mark.parametrize("head", [
    bytes([0x07, 0x02, 0x01, 0x00]),          # channel 2 = backlight, not ours
    bytes([0x07, 0x03, 0x03, 0x00]),          # channel 3 speed: no longer used
    bytes([0x07, 0x03, 0x04, 0x00, 0x00]),    # channel 3 colour: no longer used
    bytes([0x08, 0x03, 0x05]),
    bytes([0x07, 0x00, 0x02, 0x00]),          # channel 0, another value id
    bytes([0x09, 0x00, 0x00]),
    bytes([0x07, 0x00, 0x01, 0x06, 0, 0, 0, 0]),   # key 6 does not exist
    bytes([0x08, 0x00, 0x01, 0xFF]),
    bytes([0x07, 0x03]),                      # too short to name a value
])
def test_gate_refuses(head):
    t = FakeTransport()
    with pytest.raises(via.ViaError):
        via.Via(t)._send(head)
    assert t.sent == []


def test_unhandled_reply_raises():
    t = FakeTransport(script=[_reply(0xFF)])
    with pytest.raises(via.ViaError, match="unhandled"):
        via.Via(t).protocol_version()


def test_short_reply_raises():
    t = FakeTransport(script=[bytes([0x08, 0x03])])
    with pytest.raises(via.ViaError, match="short"):
        via.Via(t).get_master()


def test_timeout_raises():
    t = FakeTransport(script=[])
    with pytest.raises(via.ViaError, match="no reply"):
        via.Via(t).protocol_version()


def _fake_hidraw(tmp_path):
    """/sys/class/hidraw for the Aurora (hidraw15 keyboard, hidraw16 VIA, both on
    USB device 5-2.3) plus another device's VIA node (hidraw3 on 5-1); and the
    Aurora's keyboard event node in /sys/class/input."""
    root = tmp_path / "sys"
    hid = root / "class" / "hidraw"
    inp = root / "class" / "input"
    hid.mkdir(parents=True)
    inp.mkdir(parents=True)
    dev = tmp_path / "dev"
    (dev / "input" / "by-id").mkdir(parents=True)
    aurora = root / "devices" / "usb5" / "5-2" / "5-2.3"
    other = root / "devices" / "usb5" / "5-1"
    via_desc = bytes.fromhex("0660ff0961a101")
    for name, parent, desc in (
            ("hidraw15", aurora / "5-2.3:1.0" / "0003:69F9:0009.001B", bytes.fromhex("05010906a101")),
            ("hidraw16", aurora / "5-2.3:1.1" / "0003:69F9:0009.001C", via_desc),
            ("hidraw3", other / "5-1:1.1" / "0003:1234:5678.0003", via_desc)):
        parent.mkdir(parents=True)
        (parent / "report_descriptor").write_bytes(desc)
        (hid / name).mkdir()
        (hid / name / "device").symlink_to(parent)
    kbd_parent = aurora / "5-2.3:1.0" / "0003:69F9:0009.001B" / "input" / "input1153"
    kbd_parent.mkdir(parents=True)
    (inp / "event29").mkdir()
    (inp / "event29" / "device").symlink_to(kbd_parent)
    (dev / "input" / "event29").write_text("")
    kbd = dev / "input" / "by-id" / "usb-momokai_Aurora-event-kbd"
    kbd.symlink_to(dev / "input" / "event29")
    return str(kbd), str(hid), str(inp), str(dev)


def test_find_hidraw_by_descriptor(tmp_path):
    kbd, hid, inp, dev = _fake_hidraw(tmp_path)
    assert via.find_hidraw(kbd, sysfs=hid, input_sysfs=inp, devdir=dev) == os.path.join(dev, "hidraw16")


def test_find_hidraw_none(tmp_path):
    kbd, hid, inp, dev = _fake_hidraw(tmp_path)
    os.remove(os.path.join(hid, "hidraw16", "device"))
    assert via.find_hidraw(kbd, sysfs=hid, input_sysfs=inp, devdir=dev) is None


def test_hidraw_transport_prefixes_report_id(tmp_path, monkeypatch):
    r, w = os.pipe()
    t = via.HidrawTransport.__new__(via.HidrawTransport)
    t.fd = w
    t.write(_reply(0x01))
    assert os.read(r, 64) == b"\x00" + _reply(0x01)
    os.close(r)
    os.close(w)
