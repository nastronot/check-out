"""The Aurora's check-out firmware (firmware/aurora): its keymap and wire
contract. The C is only built in the QMK container; these pin what check-out
relies on."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEYMAP = ROOT / "firmware" / "aurora" / "keymaps" / "checkout"
BUILD = ROOT / "firmware" / "build.sh"


def _source(name: str) -> str:
    return (KEYMAP / name).read_text()


def test_keymap_sends_f13_to_f18():
    layout = re.search(r"LAYOUT\((.*?)\)", _source("keymap.c"), re.S).group(1)
    keys = [k.strip() for k in layout.split(",")]
    assert keys == ["KC_MUTE", "KC_F13", "KC_F14", "KC_F15", "KC_F16", "KC_F17", "KC_F18"]


def test_knob_is_volume():
    assert "ENCODER_CCW_CW(KC_VOLD, KC_VOLU)" in _source("keymap.c")


def test_per_key_is_the_only_effect_and_default():
    cfg = _source("config.h")
    assert "#define RGB_MATRIX_DEFAULT_MODE RGB_MATRIX_CUSTOM_per_key" in cfg
    assert "RGB_MATRIX_EFFECT(per_key)" in _source("rgb_matrix_user.inc")


def test_user_datablock_holds_six_keys():
    assert re.search(r"#define EECONFIG_USER_DATA_SIZE 24\b", _source("config.h"))


def test_build_script_pins_qmk():
    assert re.search(r'^QMK_REF="261e936c14c7b732a2fd6c9bd2a5ac4f405a987f"$', BUILD.read_text(), re.M)


def test_build_script_is_executable_and_bash_clean():
    assert BUILD.stat().st_mode & 0o111
    subprocess.run(["bash", "-n", str(BUILD)], check=True)


def test_build_output_is_ignored():
    assert "firmware/build/" in (ROOT / ".gitignore").read_text()
