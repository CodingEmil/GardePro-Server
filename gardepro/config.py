"""Paths, settings and the in-memory log shown in the UI."""
import json
import logging
import os
import threading
from collections import deque
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data")).resolve()
ARCHIVE_DIR = Path(os.environ.get("ARCHIVE_DIR", DATA_DIR / "archive")).resolve()
THUMB_DIR = ARCHIVE_DIR / "thumbs"
PREVIEW_DIR = ARCHIVE_DIR / "previews"
MODEL_DIR = ROOT / "models"
SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULTS = {
    "camera_ip": "192.168.8.1",
    "camera_port": 8080,
    "sync_interval_minutes": 30,
    "auto_sync_enabled": True,
    "bt_mac_address": "",
    "bt_adapter": "",
    "wifi_ssid": "",
    "wifi_password": "",
    "wifi_adapter": "",
    "site_url": "",  # how phones reach this website, for the buttons in push messages
}

_lock = threading.Lock()


def _from_env() -> dict:
    out = {}
    for key, default in DEFAULTS.items():
        raw = os.environ.get(key.upper())
        if raw is None:
            continue
        if isinstance(default, bool):
            out[key] = raw.lower() in ("1", "true", "yes")
        elif isinstance(default, int):
            out[key] = int(raw)
        else:
            out[key] = raw
    return out


def load() -> dict:
    """Defaults < environment < settings.json (written by the UI)."""
    saved = json.loads(SETTINGS_FILE.read_text("utf-8")) if SETTINGS_FILE.exists() else {}
    return {**DEFAULTS, **_from_env(), **{k: v for k, v in saved.items() if k in DEFAULTS}}


def save(changes: dict) -> None:
    with _lock:
        saved = json.loads(SETTINGS_FILE.read_text("utf-8")) if SETTINGS_FILE.exists() else {}
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.touch(mode=0o600)
        tmp.write_text(json.dumps({k: v for k, v in {**saved, **changes}.items() if k in DEFAULTS}, indent=2), "utf-8")
        os.replace(tmp, SETTINGS_FILE)


class _Buffer(logging.Handler):
    def __init__(self):
        super().__init__()
        self.entries = deque(maxlen=300)

    def emit(self, record):
        self.entries.append({
            "ts": datetime.now().strftime("%d.%m. %H:%M:%S"),
            "level": record.levelname,
            "msg": record.getMessage(),
        })


log_buffer = _Buffer()
log = logging.getLogger("gardepro")
log.setLevel(logging.INFO)
log.addHandler(log_buffer)
