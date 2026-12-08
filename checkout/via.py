"""A minimal VIA client for a QMK pad's backlight, over its raw HID node.

VIA is the protocol QMK keyboards speak for live changes: 32-byte packets on
the raw HID interface (usage page 0xFF60, usage 0x61). The reply echoes the
command byte; 0xFF first means the firmware did not handle it.

**Only four commands may be sent** (``ALLOWED``), narrowed further by
``_allowed``: protocol version; brightness and effect on channel 3 (QMK RGB
matrix); and the key-light value on channel 0, which only check-out's own
firmware (``firmware/aurora``) answers. The rest of VIA can rewrite the keymap, wipe the EEPROM or jump to
the bootloader, so ``_send`` refuses anything else, like the display drivers
that may emit only confirmed bytes.
"""

from __future__ import annotations

import os
import select
from typing import Protocol

from checkout.usbsys import hidraw_descriptor, hidraw_usb_device, input_usb_device

ALLOWED = frozenset({0x01, 0x07, 0x08, 0x09})
CMD_VERSION, CMD_SET, CMD_GET, CMD_SAVE = 0x01, 0x07, 0x08, 0x09
CHANNEL_CUSTOM = 0x00        # check-out's firmware: per-key colour
CHANNEL_RGB_MATRIX = 0x03    # QMK RGB matrix: brightness, effect
PACKET = 32
TIMEOUT_S = 1.0
UNHANDLED = 0xFF
# usage page 0xFF60, usage 0x61: QMK's raw HID interface, which VIA uses.
VIA_DESCRIPTOR = bytes.fromhex("0660ff0961")

# Channel 3 value ids check-out uses.
BRIGHTNESS_ID, EFFECT_ID = 0x01, 0x02
# Channel 0 value id of check-out's firmware (firmware/aurora/.../checkout_lights.h
# CHECKOUT_KEY_LIGHT; a test compares them).
KEY_LIGHT_ID = 0x01
KEYS = 6


class ViaError(OSError):
    """The pad refused, did not answer, or the command is not allowed."""


class Unhandled(ViaError):
    """The pad's firmware does not know the command (reply 0xFF)."""


class NoKeyLights(ViaError):
    """The pad runs firmware without check-out's per-key colour."""


def _allowed(head: bytes) -> str | None:
    """Why ``head`` may not be sent, or None. The whole allow-list: version;
    get/set channel 3 brightness or effect; save channel 3; get/set/save
    channel 0 key light for keys 0-5."""
    cmd = head[0]
    if cmd not in ALLOWED:
        return f"VIA command {cmd:02x} is not allowed"
    if cmd == CMD_VERSION:
        return None
    if len(head) < 2:
        return "a lighting command needs a channel"
    channel = head[1]
    if channel == CHANNEL_RGB_MATRIX:
        if cmd == CMD_SAVE:
            return None
        if len(head) >= 3 and head[2] in (BRIGHTNESS_ID, EFFECT_ID):
            return None
        return "only brightness and effect on the RGB-matrix channel"
    if channel == CHANNEL_CUSTOM:
        if len(head) < 3 or head[2] != KEY_LIGHT_ID:
            return "only the key-light value on the custom channel"
        if cmd != CMD_SAVE and (len(head) < 4 or head[3] >= KEYS):
            return "no such key"
        return None
    return "only the RGB-matrix and custom channels are allowed"


class Transport(Protocol):
    def write(self, data: bytes) -> None: ...
    def read(self, timeout: float) -> bytes | None: ...
    def close(self) -> None: ...


class HidrawTransport:
    """A /dev/hidrawN node. Writes carry a leading report id 0 (the interface
    uses no report ids), so one packet is 33 bytes on the wire."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.fd = os.open(path, os.O_RDWR)

    def write(self, data: bytes) -> None:
        os.write(self.fd, b"\x00" + data)

    def read(self, timeout: float) -> bytes | None:
        ready, _, _ = select.select([self.fd], [], [], timeout)
        return os.read(self.fd, 64) if ready else None

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass


def find_hidraw(kbd_path: str, sysfs: str = "/sys/class/hidraw",
                input_sysfs: str = "/sys/class/input", devdir: str = "/dev") -> str | None:
    """The VIA hidraw node of the pad whose keyboard node is ``kbd_path``: the
    ``hidraw*`` on the same USB device whose descriptor starts like VIA's.
    Never by number: hidraw numbers move between plugs."""
    usb = input_usb_device(input_sysfs, os.path.basename(os.path.realpath(kbd_path)))
    if usb is None:
        return None
    try:
        names = sorted(os.listdir(sysfs))
    except OSError:
        return None
    for name in names:
        if (name.startswith("hidraw") and hidraw_usb_device(sysfs, name) == usb
                and hidraw_descriptor(sysfs, name).startswith(VIA_DESCRIPTOR)):
            return os.path.join(devdir, name)
    return None


class Via:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport

    def _send(self, head: bytes) -> bytes:
        if not head:
            raise ViaError("empty VIA command")
        refused = _allowed(head)
        if refused:
            raise ViaError(refused)
        self.transport.write(head + bytes(PACKET - len(head)))
        reply = self.transport.read(TIMEOUT_S)
        if not reply:
            raise ViaError("no reply from the pad")
        if reply[0] == UNHANDLED:
            raise Unhandled(f"the pad left command {head[0]:#04x} unhandled")
        if reply[0] != head[0]:
            raise ViaError(f"unexpected reply {reply[:4].hex()} to {head[0]:#04x}")
        if len(reply) < 8:
            raise ViaError(f"short reply {reply.hex()} to {head[0]:#04x}")
        return reply

    def protocol_version(self) -> int:
        r = self._send(bytes([CMD_VERSION]))
        return r[1] << 8 | r[2]

    # --- channel 3: the pad-wide master ------------------------------------
    def get_master(self) -> dict:
        get = lambda vid: self._send(bytes([CMD_GET, CHANNEL_RGB_MATRIX, vid]))[3]
        return {"effect": get(EFFECT_ID), "brightness": get(BRIGHTNESS_ID)}

    def set_master(self, effect: int | None = None, brightness: int | None = None) -> None:
        if effect is not None:
            self._send(bytes([CMD_SET, CHANNEL_RGB_MATRIX, EFFECT_ID, effect]))
        if brightness is not None:
            self._send(bytes([CMD_SET, CHANNEL_RGB_MATRIX, BRIGHTNESS_ID, brightness]))

    def save_master(self) -> None:
        self._send(bytes([CMD_SAVE, CHANNEL_RGB_MATRIX]))

    # --- channel 0: check-out's per-key colour -----------------------------
    def get_key(self, key: int) -> tuple[int, int, int, int]:
        """(r, g, b, level) of key 0-5."""
        try:
            r = self._send(bytes([CMD_GET, CHANNEL_CUSTOM, KEY_LIGHT_ID, key]))
        except Unhandled:
            raise NoKeyLights("the pad's firmware has no per-key colour "
                              "(flash check-out's: firmware/README.md)") from None
        return r[4], r[5], r[6], r[7]

    def set_key(self, key: int, r: int, g: int, b: int, level: int) -> None:
        self._send(bytes([CMD_SET, CHANNEL_CUSTOM, KEY_LIGHT_ID, key, r, g, b, level]))

    def save_keys(self) -> None:
        self._send(bytes([CMD_SAVE, CHANNEL_CUSTOM, KEY_LIGHT_ID]))
