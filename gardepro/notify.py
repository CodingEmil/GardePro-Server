"""Push messages through our own ntfy server, see docker-compose.yml. Nothing leaves the home network."""
import time
from collections import Counter

import requests

from . import config, db, media, sync
from .config import log

SERVER = "http://localhost:8090"
TOPIC = "gardepro"  # both also in SettingsPage.tsx
RETRY_AFTER = 600


def send(title: str, message: str, image: int | None = None) -> None:
    body = {"topic": TOPIC, "title": title, "message": message}
    if site := config.load()["site_url"].rstrip("/"):
        targets = [("Galerie", f"{site}/#galerie")]
        if image is not None:
            targets.insert(0, ("Bild ansehen", f"{site}/#bild={image}"))
        body["click"] = targets[0][1]
        body["actions"] = [{"action": "view", "label": label, "url": url, "clear": True} for label, url in targets]
    requests.post(SERVER, json=body, timeout=15).raise_for_status()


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
            # the newest one with an animal or person on it, swiping leads to the others
            send(*summary(items), next((i for i in items if i["tags"]), items[0])["id"])
        except requests.RequestException as e:
            log.warning("Benachrichtigung nicht gesendet, neuer Versuch in 10 Minuten: %s", e)
            time.sleep(RETRY_AFTER)
            return
        log.info("Benachrichtigung zu %d Aufnahmen gesendet", len(items))
    db.set_state("to_notify", [])
