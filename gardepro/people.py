"""Names people by their face. Only faces somebody has named are stored, inside the tag of that picture.

A tag for a person is {"label": "Mensch" or the name, "confidence", "box", "by", "face"}. "by" says where a name comes
from: "user" (never changed by the program), "face" or "series". "face" is only there on faces named by a user.
"""
import threading
from datetime import datetime

import cv2
import numpy as np

from . import db, media
from .config import ARCHIVE_DIR, MODEL_DIR

UNKNOWN = "Mensch"
SIZE = 3840  # faces are too small in the copies the animal detection uses
MIN_FACE = 50  # pixels
SIMILAR = 0.5  # stricter than the 0.363 suggested for this model: no name is better than a wrong one
LEAD = 0.1  # over the second most similar person
SERIES_GAP = 3  # seconds between two photos of one series

_lock = threading.RLock()  # for changing tags
_model_lock = threading.Lock()
_models = None
_seen = {}  # photo id -> {tag index: face or None}. Strangers' faces are only here, never on disk.


def available() -> bool:
    return media.ai_available() and all((MODEL_DIR / f"face_{n}.onnx").exists() for n in ("detector", "recognizer"))


def is_person(tag: dict) -> bool:
    return tag["label"] == UNKNOWN or "by" in tag


# ── Faces ─────────────────────────────────────────────────────────────────

def _face(crop) -> list[float] | None:
    global _models
    if min(crop.shape[:2]) < 20:
        return None
    scale = min(1, 960 / max(crop.shape[:2]))
    small = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    with _model_lock:
        if _models is None:
            _models = (cv2.FaceDetectorYN.create(str(MODEL_DIR / "face_detector.onnx"), "", (320, 320), 0.7),
                       cv2.FaceRecognizerSF.create(str(MODEL_DIR / "face_recognizer.onnx"), ""))
        detector, recognizer = _models
        detector.setInputSize(small.shape[1::-1])
        found = detector.detect(small)[1]
        if found is None:
            return None
        face = max(found, key=lambda f: f[2]).copy()
        face[:14] /= scale  # box and landmarks; the last value is the confidence
        if face[2] < MIN_FACE:
            return None
        vector = recognizer.feature(recognizer.alignCrop(crop, face))[0]
    return [round(float(v), 4) for v in vector / np.linalg.norm(vector)]


def _faces(filename: str, tags: list[dict], image=None) -> dict:
    """{tag index: face or None} for every person in a photo."""
    persons = [n for n, t in enumerate(tags) if is_person(t) and t.get("box")]
    if image is None and persons:
        image = media._photo(ARCHIVE_DIR / filename, SIZE)
    if image is None:
        return dict.fromkeys(persons)
    h, w = image.shape[:2]
    out = {}
    for n in persons:
        x0, y0, x1, y1 = tags[n]["box"]
        out[n] = _face(image[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)])
    return out


# ── Names ─────────────────────────────────────────────────────────────────

def _rename(tag: dict, name: str = UNKNOWN, by: str | None = None) -> dict:
    tag = {k: v for k, v in tag.items() if k not in ("by", "face")} | {"label": name}
    return tag | {"by": by} if by else tag


def match(tags: list[dict], faces: dict, examples: dict[str, np.ndarray]) -> list[dict]:
    """Names everybody similar enough to exactly one person. Nobody can be in a photo twice."""
    tags = [t if t.get("by") == "user" or not is_person(t) else _rename(t) for t in tags]
    hits = []
    for n, face in faces.items():
        if face is None or tags[n].get("by") == "user":
            continue
        scores = sorted(((float((known @ np.array(face)).max()), name) for name, known in examples.items()), reverse=True)
        if scores and scores[0][0] >= SIMILAR and (len(scores) == 1 or scores[0][0] - scores[1][0] >= LEAD):
            hits.append((*scores[0], n))
    taken = {t["label"] for t in tags if t.get("by") == "user"}
    for _, name, n in sorted(hits, reverse=True):
        if name not in taken:
            taken.add(name)
            tags[n] = _rename(tags[n], name, "face")
    return tags


def spread(photos: list[dict]) -> None:
    """Gives a name to the whole series if there is never more than one person in it and only one name."""
    series, last = [], None
    for photo in sorted(photos, key=lambda p: (p["taken_at"], p["id"])):
        photo["tags"] = [_rename(t) if t.get("by") == "series" else t for t in photo["tags"]]
        taken = datetime.fromisoformat(photo["taken_at"])
        if last is None or (taken - last).total_seconds() > SERIES_GAP:
            series.append([])
        series[-1].append(photo)
        last = taken
    for group in series:
        persons = [[t for t in p["tags"] if is_person(t)] for p in group]
        names = {t["label"] for tags in persons for t in tags if "by" in t}  # "Mensch" by a user counts: a stranger
        if len(names) != 1 or any(len(tags) > 1 for tags in persons):
            continue
        name = names.pop()
        for p in group:
            p["tags"] = [_rename(t, name, "series") if is_person(t) and "by" not in t else t for t in p["tags"]]


def _examples(rows: list[dict]) -> dict[str, np.ndarray]:
    out = {}
    for row in rows:
        for t in row["tags"]:
            if t.get("face") and t["label"] != UNKNOWN:
                out.setdefault(t["label"], []).append(t["face"])
    return {name: np.array(faces) for name, faces in out.items()}


def refresh() -> None:
    """Names everybody again with what is known now. Photos not looked at yet keep their names."""
    with _lock:
        rows = db.tagged()
        before = {r["id"]: r["tags"] for r in rows}
        examples = _examples(rows)
        photos = [r for r in rows if r["type"] == "photo" and any(map(is_person, r["tags"]))]
        for r in photos:
            if r["id"] in _seen:
                r["tags"] = match(r["tags"], _seen[r["id"]], examples)
        spread(photos)
        db.write_tags({r["id"]: r["tags"] for r in photos if r["tags"] != before[r["id"]]})


def _overlap(a, b) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    shared = max(0, w) * max(0, h)
    return shared / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - shared or 1)


def keep_named(old: list[dict], new: list[dict]) -> list[dict]:
    """What a user said survives a new analysis."""
    for named in (t for t in old if t.get("by") == "user"):
        same = [n for n, t in enumerate(new) if is_person(t) and "by" not in t and t.get("box")
                and _overlap(t["box"], named["box"]) > 0.5]
        if same:
            new[same[0]] = new[same[0]] | {k: named[k] for k in ("label", "by", "face") if k in named}
        else:
            new.append(named)
    return new


def store(item: dict, tags: list[dict] | None) -> None:
    """Saves a fresh analysis."""
    with _lock:
        _seen.pop(item["id"], None)
        if tags is not None:
            tags = keep_named(db.tags(item["id"]), tags)
        db.set_tags(item["id"], tags)
    if tags and item["type"] == "photo" and available() and names():
        _look(item, tags)
        refresh()


def _look(item: dict, tags: list[dict], image=None) -> None:
    faces = _faces(item["filename"], tags, image)
    with _lock:
        if len(db.tags(item["id"])) == len(tags):  # not analyzed again in the meantime
            _seen[item["id"]] = faces


def look_at_old_photos(busy) -> None:
    """After somebody was named: looks for them in every photo. Takes minutes once, later names use the same faces."""
    if not available() or not db.get_state("people_changed"):
        return
    todo = [r for r in db.tagged() if r["type"] == "photo" and r["id"] not in _seen and not r["is_deleted"]
            and any(map(is_person, r["tags"]))]
    for n, row in enumerate(todo, 1):
        if busy():
            return
        _look(row, row["tags"])
        if n % 25 == 0:
            refresh()
    db.set_state("people_changed", False)
    refresh()


# ── Used by the website ───────────────────────────────────────────────────

def names() -> list[dict]:
    """Everybody known, with the number of pictures and of faces to compare with."""
    out = {}
    for row in db.tagged():
        for t in row["tags"]:
            if "by" in t and t["label"] != UNKNOWN:
                person = out.setdefault(t["label"], {"name": t["label"], "photos": 0, "faces": 0})
                person["photos"] += not row["is_deleted"]
                person["faces"] += "face" in t
    return sorted(out.values(), key=lambda p: p["name"].casefold())


def _open(photos: list[dict]) -> list[tuple[dict, int]]:
    return [(r, n) for r in photos if r["type"] == "photo" and not r["is_deleted"]
            for n, t in enumerate(r["tags"]) if t["label"] == UNKNOWN and "by" not in t and t.get("box")]


def todo() -> list[dict]:
    """Everybody without a name, visible faces first because they teach the most, then the newest."""
    found = _open(db.tagged())
    if any(r["id"] not in _seen for r, _ in found) and not db.get_state("people_changed"):
        db.set_state("people_changed", True)  # after a restart: find out again who shows a face
    found.sort(key=lambda f: (_seen.get(f[0]["id"], {}).get(f[1]) is not None, f[0]["taken_at"], f[0]["id"]), reverse=True)
    return [{"id": r["id"], "tag": n, "taken_at": r["taken_at"], "box": r["tags"][n]["box"]} for r, n in found]


def portrait(fid: int, index: int) -> bytes | None:
    """JPEG of one person, cut out of the original because the previews are too coarse."""
    row = next((r for r in db.tagged() if r["id"] == fid), None)
    if not row or not 0 <= index < len(row["tags"]) or not is_person(row["tags"][index]) or not row["tags"][index].get("box"):
        return None
    with media._decoding:
        image = media._photo(ARCHIVE_DIR / row["filename"], SIZE)
    if image is None:
        return None
    if fid not in _seen and available():
        _look(row, row["tags"], image)  # makes naming this person instant
    h, w = image.shape[:2]
    x0, y0, x1, y1 = row["tags"][index]["box"]
    dx, dy = (x1 - x0) * 0.15, (y1 - y0) * 0.1
    crop = image[int(max(0, y0 - dy) * h):int(min(1, y1 + dy) * h), int(max(0, x0 - dx) * w):int(min(1, x1 + dx) * w)]
    if not crop.size:
        return None
    scale = min(1, 1100 / max(crop.shape[:2]))
    crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 82])[1].tobytes()


def name(fid: int, index: int, new_name: str) -> bool:
    """Returns whether a face was found to recognize the person by. An empty name means: nobody we know."""
    row = next((r for r in db.tagged() if r["id"] == fid), None)
    if not row or not 0 <= index < len(row["tags"]) or not is_person(row["tags"][index]) or not row["tags"][index].get("box"):
        raise ValueError("Diese Person gibt es auf dem Bild nicht mehr, bitte neu laden")
    new_name = new_name.strip() or UNKNOWN
    new_name = next((p["name"] for p in names() if p["name"].casefold() == new_name.casefold()), new_name)
    if new_name.casefold() in {n.casefold() for n in media.animal_names() - {UNKNOWN}}:
        raise ValueError(f"„{new_name}“ ist schon der Name einer Tierart")
    if fid not in _seen:
        _look(row, row["tags"])
    with _lock:
        tags = db.tags(fid)
        if len(tags) != len(row["tags"]) or tags[index].get("box") != row["tags"][index]["box"]:
            raise ValueError("Das Bild wurde gerade neu analysiert, bitte noch einmal")
        face = _seen.get(fid, {}).get(index)
        tags[index] = _rename(tags[index], new_name, "user")
        if face and new_name != UNKNOWN:
            tags[index]["face"] = face
        db.write_tags({fid: tags})
        db.set_state("people_changed", True)
        refresh()
    return bool(face)


def forget(old_name: str) -> None:
    """Removes a person with all stored faces, also from deleted pictures."""
    with _lock:
        db.write_tags({r["id"]: [_rename(t) if "by" in t and t["label"] == old_name else t for t in r["tags"]]
                       for r in db.tagged() if any("by" in t and t["label"] == old_name for t in r["tags"])})
        refresh()
