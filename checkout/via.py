"""A minimal VIA client for a QMK pad's backlight, over its raw HID node.

VIA is the protocol QMK keyboards speak for live changes: 32-byte packets on
the raw HID interface (usage page 0xFF60, usage 0x61). The reply echoes the
command byte; 0xFF first means the firmware did not handle it.

**Only four commands may be sent** (``ALLOWED``), and lighting only on channel
3 (QMK RGB matrix): protocol version, get / set a lighting value, save the
lighting. The rest of VIA can rewrite the keymap, wipe the EEPROM or jump to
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
CHANNEL_RGB_MATRIX = 0x03
PACKET = 32
TIMEOUT_S = 1.0
UNHANDLED = 0xFF
# usage page 0xFF60, usage 0x61: QMK's raw HID interface, which VIA uses.
VIA_DESCRIPTOR = bytes.fromhex("0660ff0961")

# Lighting value ids on channel 3, and which light keys each carries.
_IDS = {"brightness": 1, "effect": 2, "speed": 3}
_COLOUR = 4   # hue, sat together


class ViaError(OSError):
    """The pad refused, did not answer, or the command is not allowed."""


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
        if not head or head[0] not in ALLOWED:
            raise ViaError(f"VIA command {head[:1].hex() or '?'} is not allowed")
        if head[0] in (CMD_SET, CMD_GET, CMD_SAVE) and (len(head) < 2 or head[1] != CHANNEL_RGB_MATRIX):
            raise ViaError("only the RGB-matrix lighting channel is allowed")
        self.transport.write(head + bytes(PACKET - len(head)))
        reply = self.transport.read(TIMEOUT_S)
        if not reply:
            raise ViaError("no reply from the pad")
        if reply[0] == UNHANDLED:
            raise ViaError(f"the pad left command {head[0]:#04x} unhandled")
        if reply[0] != head[0]:
            raise ViaError(f"unexpected reply {reply[:4].hex()} to {head[0]:#04x}")
        return reply

    def protocol_version(self) -> int:
        r = self._send(bytes([CMD_VERSION]))
        return r[1] << 8 | r[2]

    def _get(self, vid: int) -> bytes:
        return self._send(bytes([CMD_GET, CHANNEL_RGB_MATRIX, vid]))[3:]

    def get_lights(self) -> dict:
        colour = self._get(_COLOUR)
        out = {key: self._get(vid)[0] for key, vid in _IDS.items()}
        return {"effect": out["effect"], "brightness": out["brightness"],
                "hue": colour[0], "sat": colour[1], "speed": out["speed"]}

    def set_lights(self, changes: dict) -> None:
        """Send only the keys given. Hue and sat travel together, so a change to
        one sends the other's current value with it."""
        for key, vid in _IDS.items():
            if key in changes:
                self._send(bytes([CMD_SET, CHANNEL_RGB_MATRIX, vid, changes[key]]))
        if "hue" in changes or "sat" in changes:
            if "hue" not in changes or "sat" not in changes:
                colour = self._get(_COLOUR)
                hue = changes.get("hue", colour[0])
                sat = changes.get("sat", colour[1])
            else:
                hue, sat = changes["hue"], changes["sat"]
            self._send(bytes([CMD_SET, CHANNEL_RGB_MATRIX, _COLOUR, hue, sat]))

    def save_lights(self) -> None:
        self._send(bytes([CMD_SAVE, CHANNEL_RGB_MATRIX]))
