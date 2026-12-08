"""Bump bar buttons, key codes and the two-layer key map (bumpbar.json)."""

import json

import pytest

from checkout import bumpbar_map as bm


def test_buttons_grid_and_shift():
    assert bm.BUTTONS == ("decrease", "increase", "previous", "next", "print",
                          "shift", "rotate", "toggle", "recall", "serve")
    assert [b["id"] for b in bm.button_info()] == list(bm.BUTTONS)
    assert all({"id", "legend", "color"} <= set(b) for b in bm.button_info())


def test_keycodes_follow_matts_reading_rotated():
    # The bar's own positions: col 1 a-e top to bottom, col 2 f-j (evdev
    # KEY_A=30 ... KEY_J=36). Mounted rotated 180°, each button sends the code
    # of the position diagonally opposite: DECREASE (top-left) sends j.
    assert bm.ROTATED
    assert [bm.button_for(c) for c in (36, 23, 35, 34, 33)] == [   # j i h g f
        "decrease", "previous", "print", "rotate", "recall"]
    assert [bm.button_for(c) for c in (18, 32, 46, 48, 30)] == [   # e d c b a
        "increase", "next", "shift", "toggle", "serve"]
    assert bm.button_for(1) is None


def test_keycodes_upright_mount():
    up = bm._keycodes(rotated=False)
    assert [up[c] for c in (30, 48, 46, 32, 18)] == [
        "decrease", "previous", "print", "rotate", "recall"]
    assert [up[c] for c in (33, 34, 35, 23, 36)] == [
        "increase", "next", "shift", "toggle", "serve"]


def test_default_map_matches_spec():
    m = bm.default_map()
    assert m["tap"]["decrease"] == "brightness_down"
    assert m["tap"]["serve"] == "open_headline"
    assert m["shift"]["serve"] == "media_play_pause"
    assert m["tap"]["print"] == "mode_cycle" and m["tap"]["rotate"] == "mode_option"
    assert m["tap"]["recall"] == "news_toggle"
    assert m["shift"]["print"] == "screenshot"
    for layer in bm.LAYERS:
        assert set(m[layer]) == set(bm.BUTTONS) - {bm.SHIFT}
    m["tap"]["decrease"] = "none"
    assert bm.default_map()["tap"]["decrease"] == "brightness_down"  # a copy


def test_validate_fills_missing_from_defaults():
    m = bm.validate_map({"tap": {"next": "volume_up"}})
    assert m["tap"]["next"] == "volume_up"
    assert m["tap"]["previous"] == "mode_prev"
    assert m["shift"] == bm.default_map()["shift"]


@pytest.mark.parametrize("bad", [
    [], {"tap": []}, {"tap": {"next": "rm_rf"}}, {"tap": {"shift": "none"}},
    {"tap": {"nope": "none"}}, {"other": {}}])
def test_validate_rejects(bad):
    with pytest.raises(bm.MapError):
        bm.validate_map(bad)


def test_load_missing_is_defaults(tmp_path):
    assert bm.load_map(str(tmp_path / "none.json")) == bm.default_map()


def test_load_map_bad_json_raises(tmp_path):
    p = tmp_path / "m.json"
    p.write_text("{nope")
    with pytest.raises(bm.MapError):
        bm.load_map(str(p))


def test_save_then_load_roundtrip(tmp_path):
    p = str(tmp_path / "m.json")
    saved = bm.save_map(p, {"shift": {"print": "lock"}})
    assert saved["shift"]["print"] == "lock"
    assert bm.load_map(p) == saved
    assert json.loads(open(p).read()) == saved


@pytest.mark.parametrize("bad", [{"tap": {"next": []}}, {"tap": {"next": None}}])
def test_validate_rejects_non_string_actions(bad):
    # A hand-edited file must raise MapError (kept-last-good), never TypeError.
    with pytest.raises(bm.MapError):
        bm.validate_map(bad)


def test_switch_toward_rj11_sends_k_to_t_for_the_same_keys():
    # Bench 2026-09-28: with the bottom switch toward the RJ11 jack every key
    # sends the letter 10 further on (NEXT g→q, PREVIOUS b→l, INCREASE f→p).
    # Both identities map to the same buttons, so the switch position is moot.
    k_to_t = (37, 38, 50, 49, 24, 25, 16, 19, 31, 20)   # k l m n o p q r s t
    a_to_j = (30, 48, 46, 32, 18, 33, 34, 35, 23, 36)   # a b c d e f g h i j
    for second, first in zip(k_to_t, a_to_j):
        assert bm.button_for(second) == bm.button_for(first)
    # rotated mount: q, l, p sit at ROTATE PAGES, TOGGLE SCREENS, RECALL
    assert (bm.button_for(16), bm.button_for(38), bm.button_for(25)) == (
        "rotate", "toggle", "recall")


# --- per pad + lights (v1.12.0) ----------------------------------------------
from checkout import bumpbar_pads  # noqa: E402

AURORA = bumpbar_pads.get("aurora")
M4220 = bumpbar_pads.get("m4220")
WHITE = {"color": "#ffffff", "level": 255}
LIGHTS = {"on": True, "brightness": 255,
          "keys": {f"k{i}": dict(WHITE) for i in range(1, 7)}}
V112 = {"effect": 1, "brightness": 255, "hue": 0, "sat": 0, "speed": 127}   # v1.12 shape


def test_aurora_map_rejects_shift_layer():
    with pytest.raises(bm.MapError, match="unknown layer"):
        bm.validate_map({"shift": {}}, AURORA)


def test_aurora_map_rejects_m4220_button():
    with pytest.raises(bm.MapError, match="unknown button"):
        bm.validate_map({"tap": {"next": "none"}}, AURORA)


def test_lights_roundtrip(tmp_path):
    p = str(tmp_path / "m.json")
    bm.save_map(p, {"tap": {}, "lights": LIGHTS}, AURORA)
    assert bm.load_map(p, AURORA)["lights"] == LIGHTS


def test_lights_rejected_on_m4220():
    with pytest.raises(bm.MapError, match="has no lights"):
        bm.validate_map({"lights": LIGHTS}, M4220)


def _with_key(key, **patch):
    out = {**LIGHTS, "keys": {k: dict(v) for k, v in LIGHTS["keys"].items()}}
    out["keys"][key].update(patch)
    return out


@pytest.mark.parametrize("bad", [
    {**LIGHTS, "on": 1},
    {**LIGHTS, "brightness": 256},
    {**LIGHTS, "brightness": True},
    {**LIGHTS, "extra": 1},
    {k: v for k, v in LIGHTS.items() if k != "on"},
    {**LIGHTS, "keys": {k: v for k, v in LIGHTS["keys"].items() if k != "k6"}},
    {**LIGHTS, "keys": {**LIGHTS["keys"], "k7": WHITE}},
    {**LIGHTS, "keys": []},
    _with_key("k1", color="#fff"),
    _with_key("k1", color="ffffff"),
    _with_key("k1", color="#gggggg"),
    _with_key("k1", level=-1),
    _with_key("k1", level=False),
    {**LIGHTS, "keys": {**LIGHTS["keys"], "k2": {"color": "#000000"}}},
    {**LIGHTS, "keys": {**LIGHTS["keys"], "k2": {**WHITE, "x": 1}}},
    V112,
])
def test_lights_rejected(bad):
    with pytest.raises(bm.MapError):
        bm.validate_lights(bad, AURORA)


def test_lights_colour_is_lower_cased():
    out = bm.validate_lights(_with_key("k3", color="#AbCdEf"), AURORA)
    assert out["keys"]["k3"]["color"] == "#abcdef"


def test_default_lights_are_complete_and_valid():
    d = bm.default_lights(AURORA)
    assert d == LIGHTS
    assert bm.validate_lights(d, AURORA) == d


def test_missing_lights_means_untouched(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"tap": {"k1": "none"}}))
    assert "lights" not in bm.load_map(str(p), AURORA)


def test_save_lights_keeps_map(tmp_path):
    p = str(tmp_path / "m.json")
    bm.save_map(p, {"tap": {"k1": "none"}}, AURORA)
    bm.save_lights(p, LIGHTS, AURORA)
    stored = bm.load_map(p, AURORA)
    assert stored["tap"]["k1"] == "none" and stored["lights"] == LIGHTS


def test_save_map_without_lights_keeps_stored_lights(tmp_path):
    p = str(tmp_path / "m.json")
    bm.save_lights(p, LIGHTS, AURORA)
    bm.save_map(p, {"tap": {"k2": "none"}}, AURORA)
    stored = bm.load_map(p, AURORA)
    assert stored["tap"]["k2"] == "none" and stored["lights"] == LIGHTS


# --- a stale lights block must not lock the key map (final review #1) ---------
STALE = V112   # the v1.12 shape: lights an upgrade no longer reads


def _write_stale(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"tap": {"k1": "none"}, "lights": STALE}))
    return str(p)


def test_load_keeps_key_map_when_lights_are_stale(tmp_path):
    p = _write_stale(tmp_path)
    loaded, problem = bm.load_map_checked(p, AURORA)
    assert loaded["tap"]["k1"] == "none" and "lights" not in loaded
    assert problem.startswith("lights ignored:")
    assert bm.load_map(p, AURORA)["tap"]["k1"] == "none"


def test_save_map_drops_stale_lights(tmp_path):
    p = _write_stale(tmp_path)
    stored = bm.save_map(p, {"tap": {"k2": "none"}}, AURORA)
    assert stored["tap"]["k2"] == "none" and "lights" not in stored


def test_reset_with_stale_lights_works(tmp_path):
    p = _write_stale(tmp_path)
    stored = bm.save_map(p, bm.default_map(AURORA), AURORA)
    assert stored["tap"]["k1"] == "mode_prev" and "lights" not in stored


def test_save_lights_replaces_stale_lights(tmp_path):
    p = _write_stale(tmp_path)
    stored = bm.save_lights(p, LIGHTS, AURORA)
    assert stored["lights"] == LIGHTS and stored["tap"]["k1"] == "none"


def test_bad_key_map_still_an_error(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"tap": {"k1": "rm -rf"}, "lights": LIGHTS}))
    with pytest.raises(bm.MapError):
        bm.load_map(str(p), AURORA)
