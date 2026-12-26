"""Fetches new files from the camera."""
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import config, db
from .camera import CameraError, Link
from .config import ARCHIVE_DIR, log

WORKERS = 5  # as many parallel downloads as the camera handles reliably
MIN_FREE = 500 * 1024**2

link = Link()
_running = threading.Lock()
progress = {"phase": "idle", "done": 0, "total": 0}


def _phase(phase, total=0):
    progress.update(phase=phase, done=0, total=total)


def is_running() -> bool:
    return _running.locked()


def start() -> bool:
    if is_running():
        return False
    threading.Thread(target=run, daemon=True).start()
    return True


def run() -> None:
    if not _running.acquire(blocking=False):
        return
    error = None
    _phase("connecting")
    db.set_state("last_attempt_at", datetime.now().isoformat())
    try:
        settings = config.load()
        with link.open(settings, _phase) as camera:
            _fetch(camera)
    except CameraError as e:
        error = str(e)
    except Exception as e:
        log.exception("Unerwarteter Fehler beim Sync")
        error = f"Unerwarteter Fehler: {e}"
    finally:
        if error:
            log.error("Sync fehlgeschlagen: %s", error)
        db.set_state("last_error", error)
        _phase("idle")
        _running.release()


def _fetch(camera) -> None:
    _phase("scanning")
    last_id = db.get_state("last_synced_id", 0)
    found = camera.files_after(last_id)
    db.enqueue(found, max([last_id, *(i["id"] for i in found)]))

    todo = db.queued()
    _phase("downloading", len(todo))
    log.info("%d Dateien zu laden", len(todo))

    failures = 0  # in a row
    stopped = threading.Event()

    def fetch(item):
        nonlocal failures
        if camera.deadline and time.monotonic() > camera.deadline:
            stopped.set()
        if stopped.is_set():
            return None
        fid = item["id"]
        ext = "jpg" if item.get("type") == 1 else "mp4"
        path = ARCHIVE_DIR / f"{fid}.{ext}"
        try:
            if shutil.disk_usage(ARCHIVE_DIR).free < MIN_FREE:
                raise OSError("Speicher fast voll")
            db.add_media(item, path.name, camera.download(fid, ext, path, item.get("size")))
            failures = 0
            return True
        except Exception as e:
            log.warning("%s nicht geladen, wird beim naechsten Sync wiederholt: %s", path.name, e)
            db.queue_failed(fid)
            failures += 1
            if failures >= WORKERS and not camera.reachable():
                stopped.set()
            return False
        finally:
            progress["done"] += 1

    with ThreadPoolExecutor(WORKERS) as pool:
        loaded = [item["id"] for item, done in zip(todo, pool.map(fetch, todo)) if done]
    ok = len(loaded)
    if loaded:
        db.set_state("to_notify", [*db.get_state("to_notify", []), *loaded])
    log.info("%d von %d Dateien geladen", ok, len(todo))
    if ok or not todo:
        db.set_state("last_sync_at", datetime.now().isoformat())
    if ok < len(todo):
        raise CameraError(f"{len(todo) - ok} von {len(todo)} Dateien fehlen noch, weiter beim naechsten Sync")


def is_due(settings: dict, last_attempt: str | None, now: datetime) -> bool:
    if not settings["auto_sync_enabled"] or settings["sync_interval_minutes"] <= 0:
        return False
    if not last_attempt:
        return True
    elapsed = (now - datetime.fromisoformat(last_attempt)).total_seconds()
    # negative: the Pi has no clock battery, so its time can jump
    return elapsed < 0 or elapsed >= settings["sync_interval_minutes"] * 60
