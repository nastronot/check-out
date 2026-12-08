"""Bump bar key maps: one file per pad (``bumpbar.json`` for the M4220,
``bumpbar-aurora.json`` for the Aurora), validated against the active pad.

Pure data + file I/O; no evdev import, so it loads on machines without a bar.
The map has the pad's layers: the M4220 has ``tap`` and ``shift`` (after the
grey key was tapped: a one-shot shift; the grey key is never in the map), the
Aurora only ``tap``. A pad with lights may also carry ``lights`` (``validate_lights``):
on, master brightness and each key's colour and level, which the service sends.
"""

from __future__ import annotations

import copy
import json
import re

from checkout import bumpbar_pads
from checkout.bumpbar_actions import ACTION_IDS
from checkout.bumpbar_pads import _WIRE_COLS, ROTATED, Pad, _keycodes  # noqa: F401 (M4220 aliases)
from checkout.state import atomic_write_json

# The M4220's tables, kept under their old names (tests and callers use them).
SHIFT = "shift"
LAYERS = ("tap", "shift")
BUTTONS: tuple[str, ...] = tuple(b.id for b in bumpbar_pads.M4220.buttons)
KEYCODES: dict[int, str] = dict(bumpbar_pads.M4220.keycodes)


def _pad(pad: Pad | None) -> Pad:
    return pad if pad is not None else bumpbar_pads.active()


class MapError(ValueError):
    """The map is malformed; the message says why."""


def button_info(pad: Pad | None = None) -> list[dict]:
    return [{"id": b.id, "legend": b.legend, "color": b.color} for b in _pad(pad).buttons]


def button_for(code: int, pad: Pad | None = None) -> str | None:
    return _pad(pad).keycodes.get(code)


def default_map(pad: Pad | None = None) -> dict:
    return copy.deepcopy({k: dict(v) for k, v in _pad(pad).default_map.items()})


LIGHTS = "lights"
LIGHT_KEYS = ("on", "brightness", "keys")
KEY_LIGHT_KEYS = ("color", "level")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


def _byte(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 255:
        raise MapError(f"{what} must be a whole number 0-255")
    return value


def validate_lights(data, pad: Pad) -> dict:
    """The pad's lights: ``on`` (bool), ``brightness`` (the pad-wide master,
    0-255) and ``keys``: every button's ``color`` ("#rrggbb") and ``level``
    (0-255). Exact keys everywhere. Raises MapError."""
    if not pad.has_lights:
        raise MapError(f"{pad.name} has no lights")
    if not isinstance(data, dict) or set(data) != set(LIGHT_KEYS):
        raise MapError(f"lights must have exactly {', '.join(LIGHT_KEYS)}")
    if not isinstance(data["on"], bool):
        raise MapError("lights on must be true or false")
    keys = data["keys"]
    ids = [b.id for b in pad.buttons]
    if not isinstance(keys, dict) or set(keys) != set(ids):
        raise MapError(f"lights keys must be exactly {', '.join(ids)}")
    out_keys = {}
    for bid in ids:
        k = keys[bid]
        if not isinstance(k, dict) or set(k) != set(KEY_LIGHT_KEYS):
            raise MapError(f"lights {bid} must have exactly color, level")
        if not isinstance(k["color"], str) or not _HEX.fullmatch(k["color"]):
            raise MapError(f"lights {bid} color must be #rrggbb")
        out_keys[bid] = {"color": k["color"].lower(),
                         "level": _byte(k["level"], f"lights {bid} level")}
    return {"on": data["on"], "brightness": _byte(data["brightness"], "lights brightness"),
            "keys": out_keys}


def default_lights(pad: Pad | None = None) -> dict:
    """Lights on, full brightness (the pad caps it at 200 itself), every key white."""
    pad = _pad(pad)
    return {"on": True, "brightness": 255,
            "keys": {b.id: {"color": "#ffffff", "level": 255} for b in pad.buttons}}


def validate_map(data, pad: Pad | None = None) -> dict:
    """Return a complete map: ``data``'s entries over the pad's defaults, plus
    its ``lights`` when given. Raises MapError on an unknown layer, button or
    action, on remapping the shift key, or on bad lights."""
    pad = _pad(pad)
    if not isinstance(data, dict):
        raise MapError("map must be an object")
    out = default_map(pad)
    buttons = {b.id for b in pad.buttons}
    for layer, keys in data.items():
        if layer == LIGHTS:
            out[LIGHTS] = validate_lights(keys, pad)
            continue
        if layer not in pad.layers:
            raise MapError(f"unknown layer {layer!r}")
        if not isinstance(keys, dict):
            raise MapError(f"layer {layer!r} must be an object")
        for button, action in keys.items():
            if pad.shift is not None and button == pad.shift:
                raise MapError("the grey key is the shift key and cannot be remapped")
            if button not in buttons:
                raise MapError(f"unknown button {button!r}")
            if not isinstance(action, str) or action not in ACTION_IDS:
                raise MapError(f"unknown action {action!r}")
            out[layer][button] = action
    return out


def _read(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise MapError(f"cannot read {path}: {exc}") from None


def load_map_checked(path: str, pad: Pad | None = None) -> tuple[dict, str | None]:
    """The map on disk, completed from defaults (defaults when the file is
    absent), plus a problem to report or None. ``lights`` is present only when
    the file has valid ones (absent = leave the pad be).

    Lights that no longer validate (say an effect number the pad stopped
    listing) are SET ASIDE, not fatal: the key map still loads, and the problem
    is reported. Otherwise one stale field would lock the whole file, every
    save from the page would fail, and a restart would fall back to the
    default keys. A bad key map still raises MapError."""
    pad = _pad(pad)
    data = _read(path)
    if data is None:
        return default_map(pad), None
    try:
        return validate_map(data, pad), None
    except MapError as exc:
        if not (isinstance(data, dict) and LIGHTS in data):
            raise
        keys_only = {k: v for k, v in data.items() if k != LIGHTS}
        return validate_map(keys_only, pad), f"lights ignored: {exc}"


def load_map(path: str, pad: Pad | None = None) -> dict:
    """``load_map_checked`` without the problem."""
    return load_map_checked(path, pad)[0]


def _stored_lights(path: str, pad: Pad):
    """The VALID lights already on disk, or None (also when the file is
    unreadable or its lights no longer validate)."""
    try:
        data = _read(path)
        lights = data.get(LIGHTS) if isinstance(data, dict) else None
        return None if lights is None else validate_lights(lights, pad)
    except MapError:
        return None


def save_map(path: str, data, pad: Pad | None = None) -> dict:
    """Validate, write atomically, return the stored map. A map without
    ``lights`` keeps the lights already stored."""
    pad = _pad(pad)
    if isinstance(data, dict) and LIGHTS not in data:
        kept = _stored_lights(path, pad)
        if kept is not None and pad.has_lights:
            data = {**data, LIGHTS: kept}
    full = validate_map(data, pad)
    atomic_write_json(path, full, prefix=".bumpbar-")
    return full


def save_lights(path: str, lights, pad: Pad | None = None) -> dict:
    """Store new lights, keeping the key map. Returns the stored map."""
    pad = _pad(pad)
    current = load_map(path, pad)
    return save_map(path, {**current, LIGHTS: validate_lights(lights, pad)}, pad)
