"""Pad profiles: one record per supported keypad, picked by CHECKOUT_BUMPBAR."""

import importlib

import pytest

from checkout import bumpbar_map as bm
from checkout import bumpbar_pads as pads
from checkout import config
from checkout.bumpbar_actions import ACTION_IDS


def test_m4220_profile_matches_todays_tables():
    p = pads.get("m4220")
    assert p.keycodes == bm.KEYCODES
    assert p.shift == "shift"
    assert p.layers == ("tap", "shift")
    assert p.default_map == bm.default_map(p)
    assert not p.has_lights
    assert p.skip_nodes == ()
    assert tuple(b.id for b in p.buttons) == bm.BUTTONS


def test_aurora_keycodes():
    p = pads.get("aurora")
    assert p.keycodes == {183: "k1", 184: "k2", 185: "k3", 186: "k4", 187: "k5", 188: "k6"}
    assert [b.legend for b in p.buttons] == ["F13", "F14", "F15", "F16", "F17", "F18"]
    assert p.shift is None
    assert p.layers == ("tap",)
    assert p.skip_nodes == ("Consumer Control",)
    assert p.has_lights
    assert p.cols == 3


def test_aurora_default_map():
    p = pads.get("aurora")
    assert p.default_map == {"tap": {
        "k1": "mode_prev", "k2": "mode_next", "k3": "mode_cycle",
        "k4": "mode_option", "k5": "news_toggle", "k6": "open_headline"}}
    assert all(a in ACTION_IDS for a in p.default_map["tap"].values())


def test_lights_on_effect():
    assert pads.get("aurora").lights_on_effect == 2
    assert pads.get("m4220").lights_on_effect is None
    assert pads.get("aurora").has_lights and not pads.get("m4220").has_lights


def test_info_has_no_effects():
    info = pads.info(pads.get("aurora"))
    assert info["has_lights"] is True and "effects" not in info


def test_firmware_per_key_mode_matches_pad():
    """check-out turns the lights on by sending this mode number; the firmware
    asserts it at build time."""
    import re
    from pathlib import Path
    h = (Path(__file__).resolve().parents[1] / "firmware" / "aurora" / "keymaps"
         / "checkout" / "checkout_lights.h").read_text()
    assert int(re.search(r"#define CHECKOUT_PER_KEY_MODE (\d+)", h).group(1)) \
        == pads.get("aurora").lights_on_effect
    assert int(re.search(r"#define CHECKOUT_KEY_LIGHT (0x[0-9a-fA-F]+)", h).group(1), 16) \
        == __import__("checkout.via", fromlist=["via"]).KEY_LIGHT_ID


def test_unknown_pad_raises():
    with pytest.raises(pads.PadError, match="unknown pad 'x'"):
        pads.get("x")


def test_active_reads_config_at_call_time(monkeypatch):
    monkeypatch.setattr(config, "BUMPBAR_PAD", "aurora")
    assert pads.active().id == "aurora"
    monkeypatch.setattr(config, "BUMPBAR_PAD", "m4220")
    assert pads.active().id == "m4220"


@pytest.mark.parametrize("pad,path,expected", [
    ("aurora", None, "./bumpbar-aurora.json"),
    ("m4220", None, "./bumpbar.json"),
    (None, None, "./bumpbar.json"),
    ("aurora", "/tmp/x.json", "/tmp/x.json"),
])
def test_map_path_per_pad(monkeypatch, pad, path, expected):
    for var, value in (("CHECKOUT_BUMPBAR", pad), ("CHECKOUT_BUMPBAR_PATH", path)):
        if value is None:
            monkeypatch.delenv(var, raising=False)
        else:
            monkeypatch.setenv(var, value)
    try:
        assert importlib.reload(config).BUMPBAR_PATH == expected
    finally:
        monkeypatch.undo()
        importlib.reload(config)
