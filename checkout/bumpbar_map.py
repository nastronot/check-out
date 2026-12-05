"""The bump bar's buttons, key codes and key map (``bumpbar.json``).

Pure data + file I/O; no evdev import, so it loads on machines without a bar.
The map has two layers: ``tap`` (a plain press) and ``shift`` (while the grey
key was tapped: a one-shot shift). The grey key itself is the layer key and is
never in the map.
"""

from __future__ import annotations

import copy
import json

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


def validate_map(data) -> dict:
    """Return a complete map: ``data``'s entries over the defaults. Raises
    MapError on an unknown layer, button or action, or on remapping shift."""
    if not isinstance(data, dict):
        raise MapError("map must be an object")
    out = default_map()
    for layer, keys in data.items():
        if layer not in LAYERS:
            raise MapError(f"unknown layer {layer!r}")
        if not isinstance(keys, dict):
            raise MapError(f"layer {layer!r} must be an object")
        for button, action in keys.items():
            if button == SHIFT:
                raise MapError("the grey key is the shift key and cannot be remapped")
            if button not in BUTTONS:
                raise MapError(f"unknown button {button!r}")
            if not isinstance(action, str) or action not in ACTION_IDS:
                raise MapError(f"unknown action {action!r}")
            out[layer][button] = action
    return out


def load_map(path: str) -> dict:
    """The map on disk, completed from defaults; defaults when the file is absent."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return default_map()
    except (OSError, ValueError) as exc:
        raise MapError(f"cannot read {path}: {exc}") from None
    return validate_map(data)


def save_map(path: str, data) -> dict:
    """Validate, write atomically, return the stored map."""
    full = validate_map(data)
    atomic_write_json(path, full, prefix=".bumpbar-")
    return full
