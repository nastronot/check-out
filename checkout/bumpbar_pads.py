"""The keypads check-out's bump bar service supports: one ``Pad`` record each.

``CHECKOUT_BUMPBAR`` (``config.BUMPBAR_PAD``) picks the machine's pad: ``m4220``
(dad's TG3 bump bar, the default) or ``aurora`` (work's momokai Aurora macro
pad). One pad per machine. Pure data: no evdev, no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from checkout import config


@dataclass(frozen=True)
class Button:
    id: str
    legend: str
    color: str


@dataclass(frozen=True)
class Effect:
    """A lighting effect: VIA's number for it on this pad, a label, and
    whether the speed setting changes it."""
    id: int
    label: str
    uses_speed: bool


@dataclass(frozen=True)
class Pad:
    id: str
    name: str
    buttons: tuple[Button, ...]
    keycodes: Mapping[int, str]          # evdev key code -> button id
    layers: tuple[str, ...]
    shift: str | None                    # the layer key's button id, or None
    device: str                          # default keyboard node
    map_file: str                        # default map path (config computes the same)
    skip_nodes: tuple[str, ...]          # input-name suffixes never grabbed
    effects: tuple[Effect, ...]          # empty = no lights
    default_map: Mapping[str, Mapping[str, str]]
    cols: int                            # columns in the page's drawing
    knob: str | None                     # the drawing's label for a knob, or None

    @property
    def has_lights(self) -> bool:
        return bool(self.effects)


class PadError(ValueError):
    """An unknown pad name."""


# --- TG3 M4220 (dad) ----------------------------------------------------------
# Grid order, row by row (col 1, col 2), with each key's legend and cap colour.
_M4220_BUTTONS = (
    Button("decrease", "DECREASE", "red"),
    Button("increase", "INCREASE", "green"),
    Button("previous", "PREVIOUS", "grey"),
    Button("next", "NEXT", "grey"),
    Button("print", "PRINT", "blue"),
    Button("shift", "", "dark"),
    Button("rotate", "ROTATE PAGES", "blue"),
    Button("toggle", "TOGGLE SCREENS", "blue"),
    Button("recall", "RECALL", "blue"),
    Button("serve", "SERVE", "green"),
)

# evdev key codes the firmware sends, by the bar's OWN key positions: column 1
# top→bottom a-e, column 2 f-j, with the ports along the bottom edge. Plain ints
# (linux input-event-codes.h) so this module needs no evdev.
# The bottom switch picks the bar's identity: toward the RJ45 it sends a-j,
# toward the RJ11 the letter 10 further on, k-t (bench: g→q, b→l, f→p) — most
# likely so two chained bars can be told apart. Both map to the same buttons.
_WIRE_COLS = (
    ((30, 48, 46, 32, 18), (33, 34, 35, 23, 36)),   # a b c d e | f g h i j
    ((37, 38, 50, 49, 24), (25, 16, 19, 31, 20)),   # k l m n o | p q r s t
)

# The bar is mounted ROTATED 180° (ports on top) with every cap moved so the
# legends read upright in the usual layout. Each position now holds the switch
# that used to sit diagonally opposite: top-left DECREASE sends j, bottom-right
# SERVE sends a. Set False for a bar mounted ports-down.
ROTATED = True


def _keycodes(rotated: bool) -> dict[int, str]:
    ids = [b.id for b in _M4220_BUTTONS]
    out: dict[int, str] = {}
    for col1, col2 in _WIRE_COLS:
        wire = [code for pair in zip(col1, col2) for code in pair]   # grid order
        if rotated:
            wire.reverse()
        out.update(zip(wire, ids))
    return out


M4220 = Pad(
    id="m4220",
    name="TG3 M4220",
    buttons=_M4220_BUTTONS,
    keycodes=_keycodes(ROTATED),
    layers=("tap", "shift"),
    shift="shift",
    device="/dev/input/by-id/usb-Heng_Yu_Technology_M4220-event-kbd",
    map_file="./bumpbar.json",
    skip_nodes=(),
    effects=(),
    default_map={
        "tap": {
            "decrease": "brightness_down", "increase": "brightness_up",
            "previous": "mode_prev", "next": "mode_next",
            "print": "mode_cycle", "rotate": "mode_option",
            "toggle": "blank_toggle", "recall": "news_toggle", "serve": "open_headline",
        },
        "shift": {
            "decrease": "volume_down", "increase": "volume_up",
            "previous": "media_prev", "next": "media_next",
            "print": "screenshot", "rotate": "audio_output_next",
            "toggle": "mic_mute", "recall": "lock", "serve": "media_play_pause",
        },
    },
    cols=2,
    knob=None,
)

# --- momokai Aurora (work) ----------------------------------------------------
# Its keymap was set to F13-F18 over VIA (2026-12-04): codes nothing on the
# desktop binds, so a press reaches nothing even while this service is down.
# The knob (volume, push = mute) stays the desktop's: it rides the "Consumer
# Control" node, which is never grabbed.
_KEY_F13 = 183

AURORA = Pad(
    id="aurora",
    name="momokai Aurora",
    buttons=tuple(Button(f"k{i + 1}", f"F{13 + i}", "dark") for i in range(6)),
    keycodes={_KEY_F13 + i: f"k{i + 1}" for i in range(6)},
    layers=("tap",),
    shift=None,
    device="/dev/input/by-id/usb-momokai_Aurora-event-kbd",
    map_file="./bumpbar-aurora.json",
    skip_nodes=("Consumer Control",),
    # VIA's effect number = QMK's RGB-matrix mode number, counting only the
    # effects compiled in. PROVISIONAL: upstream compile order; the bench
    # (plan Task 0) confirms each on the pad.
    effects=(
        Effect(0, "off", False),
        Effect(1, "solid", False),
        Effect(4, "breathing", True),
        Effect(9, "rainbow", True),
        Effect(14, "raindrops", True),
        Effect(16, "hue breathing", True),
        Effect(17, "hue wave", True),
        Effect(22, "light on press", True),
    ),
    default_map={"tap": {
        "k1": "mode_prev", "k2": "mode_next", "k3": "mode_cycle",
        "k4": "mode_option", "k5": "news_toggle", "k6": "open_headline",
    }},
    cols=3,
    knob="volume · push mute (desktop)",
)

PADS: dict[str, Pad] = {p.id: p for p in (M4220, AURORA)}


def get(pad_id: str) -> Pad:
    try:
        return PADS[pad_id]
    except KeyError:
        raise PadError(f"unknown pad {pad_id!r}") from None


def active() -> Pad:
    """The machine's pad, read from config at call time (tests patch it)."""
    return get(config.BUMPBAR_PAD)


def info(pad: Pad) -> dict:
    """The pad as JSON for the web API."""
    return {
        "id": pad.id,
        "name": pad.name,
        "layers": list(pad.layers),
        "shift": pad.shift,
        "buttons": [{"id": b.id, "legend": b.legend, "color": b.color} for b in pad.buttons],
        "cols": pad.cols,
        "knob": pad.knob,
        "has_lights": pad.has_lights,
        "effects": [{"id": e.id, "label": e.label, "uses_speed": e.uses_speed}
                    for e in pad.effects],
    }
