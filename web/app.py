"""FastAPI control surface for check-out.

Two-process design (the daemon is NOT touched):

    web (this app)            daemon
    -------------             ------
    writes state.json   -->   reads state.json  --> drives the VFD
    reads  status.json  <--   writes status.json (what's on the glass + health)

Single-writer-per-file is preserved: the web app only ever WRITES state.json and
only ever READS status.json. It never opens the serial port. All state handling
reuses ``checkout.state`` (schema, defaults, atomic writes, deep-merge) so the
two processes agree on the format byte-for-byte.

Run (prod): build the UI (``ui/dist``) then ``uvicorn web.app:app``.
Run (dev):  ``uvicorn web.app:app --reload`` + ``npm run dev`` in ui/ (proxy).
Paths come from the same env the daemon uses: CHECKOUT_STATE_PATH /
CHECKOUT_STATUS_PATH (via ``checkout.config``).
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from checkout import bumpbar_map, bumpbar_pads
from checkout.bumpbar_actions import catalogue as bumpbar_catalogue
from checkout.state import (
    load_state,
    load_status,
    merge_patch,
    save_state,
    status_defaults,
)
from web import library

# A status.json older than this (or missing) means the daemon isn't running.
STALE_SECONDS = 5.0

# Where the built Svelte app lands (ui/dist). Overridable for deployment layouts.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI_DIST = os.environ.get("CHECKOUT_UI_DIST", os.path.join(_REPO_ROOT, "ui", "dist"))

app = FastAPI(title="check-out control surface")

# Open CORS for local dev (vite dev server on a different port).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _daemon_alive(status: dict) -> bool:
    """True if status.json is present, marked alive, and fresh (< STALE_SECONDS)."""
    if not status or not status.get("alive"):
        return False
    stamp = status.get("updated_at")
    if not stamp:
        return False
    try:
        updated = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return False
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - updated).total_seconds()
    return age < STALE_SECONDS


# --- API -------------------------------------------------------------------
@app.get("/api/status")
def get_status() -> dict:
    """The daemon's mirror of the glass. Empty/absent -> a not-alive placeholder."""
    status = load_status()
    if not status:
        return {**status_defaults(), "alive": False, "updated_at": None}
    return status


@app.get("/api/state")
def get_state() -> dict:
    """The desired state the daemon reads each tick (backfilled to full schema)."""
    return load_state()


class StatePatch(BaseModel):
    # A free-form partial; validated/normalized by the state schema on merge.
    model_config = {"extra": "allow"}


@app.put("/api/state")
async def put_state(patch: dict) -> dict:
    """Merge-patch a partial into state.json (deep-merge + atomic write)."""
    current = load_state()
    merged = merge_patch(current, patch or {})
    save_state(merged)
    return load_state()


class CommandBody(BaseModel):
    action: str
    args: dict = {}


@app.post("/api/command")
def post_command(body: CommandBody) -> dict:
    """Queue a one-shot daemon command by stamping a fresh nonce into state.command."""
    command = {"id": uuid.uuid4().hex, "action": body.action, "args": body.args or {}}
    current = load_state()
    merged = merge_patch(current, {"command": command})
    save_state(merged)
    return {"command": command}


@app.get("/api/health")
def get_health() -> dict:
    """Liveness derived from status.json freshness."""
    return {"ok": True, "daemon_alive": _daemon_alive(load_status())}


@app.get("/api/news")
def get_news() -> dict:
    """Each news topic's feeds (key + outlet), for the UI's feed list. Static:
    the headlines themselves come from status.json."""
    from checkout import news

    return {"topics": news.catalogue()}


@app.get("/api/devices")
def get_devices() -> dict:
    """The audio input devices the audioviz process enumerated (for the spectrum
    SOURCE selector). Read-only mirror of devices.json; ``{"devices": []}`` if the
    audio process hasn't run (so the UI degrades to source mic/system only)."""
    from checkout import config as _config

    try:
        with open(_config.DEVICES_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError, ValueError, OSError):
        return {"devices": []}
    return data if isinstance(data, dict) else {"devices": []}


# --- library (web-owned; daemon never reads it) ----------------------------
@app.get("/api/library")
def get_library() -> dict:
    """The full saved library of messages + glyphs."""
    return library.load_library()


@app.post("/api/library/messages")
def save_message(payload: dict) -> dict:
    """Save the current composable state (message/mode/align/brightness/glyphs)."""
    try:
        return library.add_message(payload or {})
    except library.LibraryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.delete("/api/library/messages/{item_id}")
def remove_message(item_id: str) -> dict:
    try:
        library.delete_message(item_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="message not found") from None
    return {"ok": True}


@app.post("/api/library/messages/{item_id}/recall")
def recall_message(item_id: str) -> dict:
    """Apply a saved message to the live state (fields + its glyphs)."""
    try:
        item = library.get_message(item_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="message not found") from None
    merged = merge_patch(load_state(), library.message_to_state_patch(item))
    save_state(merged)
    return load_state()


@app.post("/api/library/glyphs")
def save_glyph(payload: dict) -> dict:
    """Save a glyph bitmap (name + 7 low-5-bit rows) to the library."""
    try:
        return library.add_glyph(payload or {})
    except library.LibraryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.post("/api/library/glyphs/order")
def reorder_glyphs(body: dict) -> dict:
    """Persist a new order for the saved glyphs (drag-to-reorder)."""
    try:
        glyphs = library.reorder_glyphs((body or {}).get("ids"))
    except library.LibraryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"glyphs": glyphs}


@app.delete("/api/library/glyphs/{item_id}")
def remove_glyph(item_id: str) -> dict:
    try:
        library.delete_glyph(item_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="glyph not found") from None
    return {"ok": True}


# --- bump bar (v1.9.0): the web WRITES bumpbar.json, the service writes its status
def _read_json(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (FileNotFoundError, OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _active_pad():
    """(pad, error): the machine's pad, or None and why (an unknown CHECKOUT_BUMPBAR)."""
    try:
        return bumpbar_pads.active(), None
    except bumpbar_pads.PadError as exc:
        return None, str(exc)


@app.get("/api/bumpbar")
def get_bumpbar() -> dict:
    """The active pad, its map + lights, the action catalogue and the service's
    status. ``installed`` is False when the service has never run here (a
    machine with no pad): the UI hides its link."""
    from checkout import config as _config

    status = _read_json(_config.BUMPBAR_STATUS_PATH)
    pad, pad_error = _active_pad()
    map_error = None
    current: dict = {}
    if pad is not None:
        try:
            current, map_error = bumpbar_map.load_map_checked(_config.BUMPBAR_PATH, pad)
        except bumpbar_map.MapError as exc:
            current, map_error = bumpbar_map.default_map(pad), str(exc)
    lights = current.pop(bumpbar_map.LIGHTS, None)
    return {
        "installed": status is not None,
        "alive": _daemon_alive(status or {}),
        "status": status,
        "pad": bumpbar_pads.info(pad) if pad else None,
        "pad_error": pad_error,
        "map": current,
        "lights": lights,
        "map_error": map_error,
        "defaults": bumpbar_map.default_map(pad) if pad else {},
        "actions": bumpbar_catalogue(),
        "buttons": bumpbar_map.button_info(pad) if pad else [],
        "shift": pad.shift if pad else None,
        "layers": list(pad.layers) if pad else [],
    }


def _pad_or_400():
    pad, error = _active_pad()
    if pad is None:
        raise HTTPException(status_code=400, detail=error)
    return pad


def _without_lights(stored: dict) -> dict:
    return {k: v for k, v in stored.items() if k != bumpbar_map.LIGHTS}


@app.put("/api/bumpbar/map")
def put_bumpbar_map(body: dict) -> dict:
    """Validate + store the key map (stored lights are kept); the service picks
    it up on the next press."""
    from checkout import config as _config

    pad = _pad_or_400()
    try:
        return _without_lights(bumpbar_map.save_map(_config.BUMPBAR_PATH, body or {}, pad))
    except bumpbar_map.MapError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@app.post("/api/bumpbar/map/reset")
def reset_bumpbar_map() -> dict:
    from checkout import config as _config

    pad = _pad_or_400()
    return _without_lights(
        bumpbar_map.save_map(_config.BUMPBAR_PATH, bumpbar_map.default_map(pad), pad))


@app.put("/api/bumpbar/lights")
def put_bumpbar_lights(body: dict) -> dict:
    """Store the pad's backlight (the key map is kept); the service sends it to
    the pad within a loop tick. Returns the stored lights."""
    from checkout import config as _config

    pad = _pad_or_400()
    try:
        return bumpbar_map.save_lights(_config.BUMPBAR_PATH, body, pad)[bumpbar_map.LIGHTS]
    except bumpbar_map.MapError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


# --- static UI (mounted last so /api/* wins) -------------------------------
class _UIFiles(StaticFiles):
    """The built UI with explicit caching.

    index.html (and anything else unhashed) is ``no-cache``: the browser must
    revalidate it every load. Without a header it may heuristically reuse an old
    page after a rebuild and keep running a stale bundle — that sent an old
    state key twice during v1.4.0. Vite's ``assets/`` files carry a content hash
    in their name, so a new build is a new URL and they can be cached for good.
    """

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if path.startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache"
        return response


if os.path.isdir(UI_DIST):
    app.mount("/", _UIFiles(directory=UI_DIST, html=True), name="ui")
else:
    @app.get("/")
    def _no_ui() -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={
                "detail": "UI not built. Run `npm run build` in ui/ "
                f"(expected at {UI_DIST}). The /api endpoints are live.",
            },
        )
