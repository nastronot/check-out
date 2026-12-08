"""Bump bar web routes: the web WRITES bumpbar.json, reads the service's status."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from checkout import bumpbar_map as bm
from checkout import config
from web.app import app


@pytest.fixture
def paths(tmp_path, monkeypatch):
    m, s = tmp_path / "bumpbar.json", tmp_path / "bumpbar-status.json"
    monkeypatch.setattr(config, "BUMPBAR_PATH", str(m))
    monkeypatch.setattr(config, "BUMPBAR_STATUS_PATH", str(s))
    return m, s


@pytest.fixture
def client(paths):
    return TestClient(app)


def test_get_bumpbar_without_service(client):
    data = client.get("/api/bumpbar").json()
    assert data["installed"] is False and data["alive"] is False
    assert data["map"] == bm.default_map() and data["map_error"] is None
    assert data["shift"] == "shift" and data["layers"] == ["tap", "shift"]
    assert [b["id"] for b in data["buttons"]] == list(bm.BUTTONS)
    assert any(a["id"] == "lock" for a in data["actions"])


def test_get_bumpbar_with_fresh_status(client, paths):
    _, s = paths
    s.write_text(json.dumps({"alive": True, "connected": True,
                             "updated_at": datetime.now(timezone.utc).isoformat()}))
    data = client.get("/api/bumpbar").json()
    assert data["installed"] is True and data["alive"] is True
    assert data["status"]["connected"] is True


def test_get_bumpbar_stale_status_is_installed_but_not_alive(client, paths):
    _, s = paths
    old = datetime.now(timezone.utc) - timedelta(seconds=60)
    s.write_text(json.dumps({"alive": True, "updated_at": old.isoformat()}))
    data = client.get("/api/bumpbar").json()
    assert data["installed"] is True and data["alive"] is False


def test_get_bumpbar_corrupt_map_reports_error(client, paths):
    m, _ = paths
    m.write_text("{bad")
    data = client.get("/api/bumpbar").json()
    assert data["map"] == bm.default_map()
    assert "cannot read" in data["map_error"]


def test_put_map_saves(client, paths):
    m, _ = paths
    r = client.put("/api/bumpbar/map", json={"tap": {"next": "lock"}})
    assert r.status_code == 200 and r.json()["tap"]["next"] == "lock"
    assert json.loads(m.read_text())["tap"]["next"] == "lock"


@pytest.mark.parametrize("body", [{"tap": {"next": "rm_rf"}}, {"tap": {"shift": "lock"}}])
def test_put_map_rejects(client, body):
    assert client.put("/api/bumpbar/map", json=body).status_code == 400


def test_reset(client):
    client.put("/api/bumpbar/map", json={"tap": {"next": "lock"}})
    assert client.post("/api/bumpbar/map/reset").json() == bm.default_map()


# --- per pad + lights (v1.12.0) ----------------------------------------------
LIGHTS = {"on": True, "brightness": 200,
          "keys": {f"k{i}": {"color": "#ffffff", "level": 255} for i in range(1, 7)}}
V112 = {"effect": 1, "brightness": 255, "hue": 0, "sat": 0, "speed": 127}


@pytest.fixture
def aurora(paths, monkeypatch):
    monkeypatch.setattr(config, "BUMPBAR_PAD", "aurora")
    return TestClient(app)


def test_get_bumpbar_aurora_pad(aurora):
    data = aurora.get("/api/bumpbar").json()
    pad = data["pad"]
    assert pad["id"] == "aurora" and len(pad["buttons"]) == 6
    assert pad["shift"] is None and pad["layers"] == ["tap"] and pad["has_lights"]
    assert pad["cols"] == 3 and pad["knob"]
    assert pad["has_lights"] is True and "effects" not in pad
    assert data["lights"] is None and data["pad_error"] is None
    assert data["shift"] is None and data["layers"] == ["tap"]
    assert [b["id"] for b in data["buttons"]] == ["k1", "k2", "k3", "k4", "k5", "k6"]


def test_put_lights_then_map_keeps_both(aurora):
    assert aurora.put("/api/bumpbar/lights", json=LIGHTS).status_code == 200
    r = aurora.put("/api/bumpbar/map", json={"tap": {"k1": "none"}})
    assert r.status_code == 200
    data = aurora.get("/api/bumpbar").json()
    assert data["lights"] == LIGHTS and data["map"]["tap"]["k1"] == "none"


def test_put_map_then_lights_keeps_both(aurora):
    aurora.put("/api/bumpbar/map", json={"tap": {"k2": "none"}})
    aurora.put("/api/bumpbar/lights", json={**LIGHTS, "brightness": 10})
    data = aurora.get("/api/bumpbar").json()
    assert data["map"]["tap"]["k2"] == "none" and data["lights"]["brightness"] == 10


def test_reset_keeps_lights(aurora):
    aurora.put("/api/bumpbar/lights", json=LIGHTS)
    aurora.put("/api/bumpbar/map", json={"tap": {"k1": "none"}})
    aurora.post("/api/bumpbar/map/reset")
    data = aurora.get("/api/bumpbar").json()
    assert data["lights"] == LIGHTS and data["map"]["tap"]["k1"] == "mode_prev"


def test_put_lights_rejects_bad(aurora):
    r = aurora.put("/api/bumpbar/lights", json={**LIGHTS, "brightness": 300})
    assert r.status_code == 400


def test_put_lights_on_m4220_400(client):
    r = client.put("/api/bumpbar/lights", json=LIGHTS)
    assert r.status_code == 400 and "no lights" in r.json()["detail"]


def test_unknown_pad_get_200_with_pad_error(paths, monkeypatch):
    monkeypatch.setattr(config, "BUMPBAR_PAD", "x")
    r = TestClient(app).get("/api/bumpbar")
    assert r.status_code == 200
    data = r.json()
    assert data["pad_error"] == "unknown pad 'x'" and data["pad"] is None
    assert data["map"] == {} and data["buttons"] == []


def test_stale_lights_reported_but_map_served(aurora, paths):
    m, _ = paths
    m.write_text(json.dumps({"tap": {"k1": "none"}, "lights": V112}))
    data = aurora.get("/api/bumpbar").json()
    assert data["map"]["tap"]["k1"] == "none" and data["lights"] is None
    assert data["map_error"].startswith("lights ignored:")
    assert aurora.put("/api/bumpbar/lights", json=LIGHTS).status_code == 200
    assert aurora.get("/api/bumpbar").json()["map_error"] is None


def test_put_old_lights_shape_is_400(aurora):
    assert aurora.put("/api/bumpbar/lights", json=V112).status_code == 400


def test_put_key_colour_is_stored(aurora):
    want = {**LIGHTS, "keys": {**LIGHTS["keys"], "k4": {"color": "#FF0080", "level": 40}}}
    assert aurora.put("/api/bumpbar/lights", json=want).status_code == 200
    assert aurora.get("/api/bumpbar").json()["lights"]["keys"]["k4"] == {"color": "#ff0080", "level": 40}
