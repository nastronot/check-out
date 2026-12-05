"""Which USB device a /dev node belongs to, read from sysfs. No evdev, no I/O
beyond resolving links, so the service and the VIA client can share it."""

from __future__ import annotations

import os


def _up(path: str, levels: int) -> str:
    for _ in range(levels):
        path = os.path.dirname(path)
    return path


def input_usb_device(sysfs: str, event: str) -> str | None:
    """The USB device directory of an input node (``eventN``): its parents are
    input/ → the HID device → the USB interface → the USB device."""
    try:
        real = os.path.realpath(os.path.join(sysfs, event, "device"), strict=True)
    except OSError:
        return None
    return _up(real, 4)


def hidraw_usb_device(sysfs: str, name: str) -> str | None:
    """The USB device directory of a ``hidrawN`` node: its ``device`` link is
    the HID device, whose parents are the USB interface, then the USB device."""
    try:
        real = os.path.realpath(os.path.join(sysfs, name, "device"), strict=True)
    except OSError:
        return None
    return _up(real, 2)


def hidraw_descriptor(sysfs: str, name: str) -> bytes:
    """The HID report descriptor behind a ``hidrawN`` node (b"" if unreadable)."""
    try:
        with open(os.path.join(sysfs, name, "device", "report_descriptor"), "rb") as fh:
            return fh.read()
    except OSError:
        return b""
