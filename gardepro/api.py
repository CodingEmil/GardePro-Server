"""Web server: REST API, live status, media files and the React app."""
import asyncio
import json
import re
import shutil
import threading
import time
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import camera, config, db, media, notify, people, sync
from .config import ARCHIVE_DIR, ROOT, log

DIST = ROOT / "dist"
CAMERA_IDLE = 120  # seconds without activity before the camera page lets the camera sleep
FOREVER = {"Cache-Control": "public, max-age=31536000, immutable"}


# ── Background work ───────────────────────────────────────────────────────

def _forever(step, pause):
    def loop():
        while True:
            try:
                step()
            except Exception:
                log.exception("Fehler im Hintergrunddienst")
                time.sleep(30)
            pause()
    threading.Thread(target=loop, daemon=True).start()


def _sync_if_due():
    if sync.is_due(config.load(), db.get_state("last_attempt_at"), datetime.now()):
        sync.run()


def _analyze_all():
    worked = False
    while media.ai_available() and not sync.is_running() and (item := db.next_unanalyzed()):
        media.scaled(item["id"], item["filename"], "thumbnail")
        people.store(item, media.analyze(item["filename"]))
        worked = True
    if worked:
        media.unload()
    people.look_at_old_photos(lambda: sync.is_running() or db.next_unanalyzed())


@asynccontextmanager
async def lifespan(_):
    db.init()
    _forever(_sync_if_due, lambda: time.sleep(20))
    _forever(_analyze_all, lambda: time.sleep(5))
    _forever(notify.send_pending, lambda: time.sleep(5))
    yield
    camera_page.close()


app = FastAPI(title="GardePro", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def same_origin_only(request: Request, call_next):
    """Other websites open in the user's browser must not be able to trigger actions here."""
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD") and origin and urlsplit(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "Fremde Herkunft"}, 403)
    return await call_next(request)


@app.exception_handler(camera.CameraError)
async def camera_error(_, e):
    return JSONResponse({"detail": str(e)}, 503)


@app.exception_handler(requests.RequestException)
async def upstream_error(_, e):
    return JSONResponse({"detail": f"Keine gueltige Antwort: {e}"}, 502)


# ── Media ─────────────────────────────────────────────────────────────────

class MediaAction(BaseModel):
    action: Literal["seen", "favorite", "unfavorite", "trash", "restore", "purge"]
    ids: list[int] | None = None  # None = all, only for seen and purge


@app.get("/api/media")
def list_media(trash: bool = False):
    return db.list_media(trash)


@app.post("/api/media")
def change_media(body: MediaAction):
    if body.ids is None and body.action not in ("seen", "purge"):
        raise HTTPException(400, "ids fehlt")
    changed = db.purge(body.ids) if body.action == "purge" else db.update_media(body.action, body.ids)
    return {"changed": changed}


class _Sink:
    """Write-only file that hands its content to the HTTP response."""

    def __init__(self):
        self.data = bytearray()

    def write(self, chunk):
        self.data += chunk
        return len(chunk)

    def flush(self):
        pass

    def take(self):
        out, self.data = bytes(self.data), bytearray()
        return out


def _zip_stream(files):
    sink = _Sink()
    with zipfile.ZipFile(sink, "w") as z:  # stored: JPEG and MP4 do not compress
        for path in files:
            with path.open("rb") as src, z.open(zipfile.ZipInfo.from_file(path, path.name), "w") as dst:
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)
                    yield sink.take()
    yield sink.take()


@app.get("/api/media/zip")
def download_zip(ids: str):
    if not re.fullmatch(r"\d+(,\d+)*", ids):
        raise HTTPException(400, "ids ungueltig")
    files = [p for r in db.filenames([int(i) for i in ids.split(",")]) if (p := ARCHIVE_DIR / r["filename"]).exists()]
    if not files:
        raise HTTPException(404, "Keine Dateien gefunden")
    return StreamingResponse(_zip_stream(files), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="gardepro_{datetime.now():%Y-%m-%d}.zip"'})


@app.get("/media/{filename}")
def media_file(filename: str):
    path = ARCHIVE_DIR / filename
    if not re.fullmatch(r"\d+\.(jpg|mp4)", filename) or not path.exists():
        raise HTTPException(404)
    return FileResponse(path, headers=FOREVER)


@app.get("/thumbnail/{fid}")
def thumbnail(fid: int):
    return _scaled(fid, "thumbnail")


@app.get("/preview/{fid}")
def preview(fid: int):
    return _scaled(fid, "preview")


def _scaled(fid: int, kind: str):
    for ext in ("jpg", "mp4"):
        if (ARCHIVE_DIR / f"{fid}.{ext}").exists() and (path := media.scaled(fid, f"{fid}.{ext}", kind)):
            return FileResponse(path, headers=FOREVER)
    raise HTTPException(404)


# ── People ────────────────────────────────────────────────────────────────

class PersonName(BaseModel):
    media_id: int
    tag: int
    name: str = Field(max_length=40)  # empty = nobody we know


@app.get("/api/people")
def list_people():
    return people.names()


@app.get("/api/people/todo")
def people_todo():
    return people.todo()


@app.get("/person/{fid}/{tag}")
def person(fid: int, tag: int):
    if not (jpeg := people.portrait(fid, tag)):
        raise HTTPException(404)
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@app.post("/api/people")
def name_person(body: PersonName):
    if not people.available():
        raise HTTPException(400, "Die Modelle für Gesichter fehlen")
    try:
        return {"face": people.name(body.media_id, body.tag, body.name)}
    except ValueError as e:
        raise HTTPException(400, str(e))


class ForgetPerson(BaseModel):
    name: str


@app.post("/api/people/forget")
def forget_person(body: ForgetPerson):
    people.forget(body.name)


# ── Status ────────────────────────────────────────────────────────────────

def _status() -> dict:
    disk = shutil.disk_usage(ARCHIVE_DIR)
    settings = config.load()
    return {
        "revision": db.revision,
        "sync": {**sync.progress, "running": sync.is_running(), "last_success": db.get_state("last_sync_at"),
                 "last_error": db.get_state("last_error"),
                 "interval": settings["sync_interval_minutes"] if settings["auto_sync_enabled"] else 0},
        "counts": db.counts(),
        "ai": media.ai_available(),
        "faces": people.available(),
        "disk": {"total": disk.total, "free": disk.free},
    }


@app.get("/api/status")
def status():
    return _status()


@app.get("/api/events")
async def events():
    async def stream():
        last, idle = None, 0
        while True:
            now = json.dumps(await asyncio.to_thread(_status))
            idle += 1
            if now != last or idle > 15:  # repeat now and then so dead connections are noticed
                last, idle = now, 0
                yield f"data: {now}\n\n"
            await asyncio.sleep(1)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/logs")
def logs():
    return list(config.log_buffer.entries)


@app.post("/api/sync")
def start_sync():
    if not sync.start():
        raise HTTPException(409, "Sync laeuft bereits")


@app.post("/api/sync/reset")
def reset_sync():
    db.reset_scan()


@app.post("/api/ai/rescan")
def rescan():
    if not media.ai_available():
        raise HTTPException(400, "Die Dateien in models/ fehlen")
    db.reanalyze_all()


# ── Settings ──────────────────────────────────────────────────────────────

class Settings(BaseModel):
    camera_ip: str | None = Field(None, pattern=r"^[\w.-]+$")
    camera_port: int | None = Field(None, ge=1, le=65535)
    sync_interval_minutes: int | None = Field(None, ge=0, le=10080)
    auto_sync_enabled: bool | None = None
    bt_mac_address: str | None = Field(None, pattern=r"^([0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5})?$")
    bt_adapter: str | None = Field(None, pattern=r"^(hci\d+)?$")
    wifi_ssid: str | None = Field(None, max_length=32)
    wifi_password: str | None = Field(None, max_length=63)
    wifi_adapter: str | None = Field(None, pattern=r"^([A-Za-z0-9][\w.-]*)?$")
    site_url: str | None = Field(None, pattern=r"^\s*(https?://[\w.:-]+/?)?\s*$")


@app.get("/api/settings")
def get_settings():
    s = config.load()
    return {**{k: v for k, v in s.items() if k != "wifi_password"},
            "wifi_password_saved": bool(s["wifi_password"]),
            "wifi_adapters": camera.wifi_adapters(), "bt_adapters": camera.bluetooth_adapters()}


@app.put("/api/settings")
def put_settings(body: Settings):
    changes = {k: v.strip() if isinstance(v, str) else v for k, v in body.model_dump(exclude_none=True).items()}
    if not changes.get("wifi_password"):  # empty = keep the saved one, the UI never gets to see it
        changes.pop("wifi_password", None)
    config.save(changes)
    return get_settings()


@app.post("/api/ntfy/test")
def test_ntfy():
    try:
        newest = db.list_media()[:1]
        notify.send("Test", "Die Benachrichtigungen funktionieren", newest[0]["id"] if newest else None)
    except requests.RequestException:
        raise HTTPException(502, "Der ntfy-Server auf dem Pi antwortet nicht")


# ── Camera page ───────────────────────────────────────────────────────────

class CameraPage:
    """Keeps one camera session open while somebody looks at the camera page."""

    def __init__(self):
        self.session, self.lock, self.last_used = None, threading.Lock(), 0.0

    def open(self):
        with self.lock:
            self.last_used = time.monotonic()
            if self.session is None:
                self.session = sync.link.open(config.load())
                threading.Thread(target=self._close_when_idle, args=(self.session,), daemon=True).start()
            return self.session.camera

    def current(self):
        if self.session is None:
            raise HTTPException(409, "Nicht verbunden")
        self.last_used = time.monotonic()
        return self.session.camera

    def close(self):
        with self.lock:
            session, self.session = self.session, None
        if session:
            session.close()

    def _close_when_idle(self, session):
        while self.session is session:
            if time.monotonic() - self.last_used > CAMERA_IDLE:
                return self.close()
            time.sleep(2)


camera_page = CameraPage()


class CameraConfig(BaseModel):
    photo_or_video: Literal[0, 1, 2] | None = None
    photo_quality: Literal[25, 27] | None = None


@app.post("/api/camera/connect")
def camera_connect():
    return camera_page.open().status()


@app.get("/api/camera")
def camera_status():
    return camera_page.current().status()


@app.post("/api/camera/disconnect")
def camera_disconnect():
    camera_page.close()


@app.post("/api/camera/settings")
def camera_settings(body: CameraConfig):
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(400, "Keine Einstellung angegeben")
    camera_page.current().configure(changes)


# ── React app ─────────────────────────────────────────────────────────────

if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True))
