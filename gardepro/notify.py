"""Push messages through our own ntfy server, see docker-compose.yml. Nothing leaves the home network."""
import time
from collections import Counter

import requests

from . import db, media, sync
from .config import log

SERVER = "http://localhost:8090"
TOPIC = "gardepro"  # both also in SettingsPage.tsx
RETRY_AFTER = 600


def send(title: str, message: str) -> None:
    requests.post(SERVER, json={"topic": TOPIC, "title": title, "message": message}, timeout=15).raise_for_status()


def summary(items: list[dict]) -> tuple[str, str]:
    title = "1 neue Aufnahme" if len(items) == 1 else f"{len(items)} neue Aufnahmen"
    if not media.ai_available():
        return title, "Die Tiererkennung ist nicht eingerichtet"
    found = Counter(label for i in items for label in {t["label"] for t in i["tags"]})
    return title, ", ".join(f"{label} ({n})" for label, n in found.most_common()) or "Keine Tiere oder Personen erkannt"


def send_pending() -> None:
    """One message for everything new, once the AI has looked at all of it."""
    ids = db.get_state("to_notify")
    if not ids or sync.is_running():
        return
    items = db.analysis(ids)
    if media.ai_available() and not all(i["analyzed"] for i in items):
        return
    if items:
        try:
            send(*summary(items))
        except requests.RequestException as e:
            log.warning("Benachrichtigung nicht gesendet, neuer Versuch in 10 Minuten: %s", e)
            time.sleep(RETRY_AFTER)
            return
        log.info("Benachrichtigung zu %d Aufnahmen gesendet", len(items))
    db.set_state("to_notify", [])
