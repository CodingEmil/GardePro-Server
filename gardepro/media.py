"""Smaller copies and animal detection."""
import os
import threading
from collections import Counter

import cv2
import numpy as np

from .config import ARCHIVE_DIR, MODEL_DIR, PREVIEW_DIR, THUMB_DIR

SCALED = {"thumbnail": (THUMB_DIR, 500), "preview": (PREVIEW_DIR, 1600)}
INPUT = 640  # size the detector was trained with
MIN_CONFIDENCE = 0.35
VIDEO_FRAMES = 5

_decoding = threading.Semaphore(2)  # keeps the Pi responsive when a whole page of thumbnails is missing
_models = None


# ── Smaller copies ────────────────────────────────────────────────────────────

def _frames(path, count):
    video = cv2.VideoCapture(str(path))
    try:
        total = int(video.get(cv2.CAP_PROP_FRAME_COUNT))
        for n in range(count):
            video.set(cv2.CAP_PROP_POS_FRAMES, int(total * (n + 0.5) / count))
            ok, frame = video.read()
            if ok:
                yield frame
    finally:
        video.release()


def _photo(path, size):
    # JPEGs can be decoded at 1/4 or 1/2 size, which is much faster than reading them in full
    for flag in (cv2.IMREAD_REDUCED_COLOR_4, cv2.IMREAD_REDUCED_COLOR_2, cv2.IMREAD_COLOR):
        image = cv2.imread(str(path), flag)
        if image is None or max(image.shape[:2]) >= size:
            break
    return image


def scaled(fid: int, filename: str, kind: str):
    """Path of a smaller copy, created on first use. None if the file is unreadable."""
    folder, size = SCALED[kind]
    target = folder / f"{fid}.jpg"
    if target.exists():
        return target
    source = ARCHIVE_DIR / filename
    with _decoding:
        if target.exists():
            return target
        image = next(_frames(source, 1), None) if filename.endswith(".mp4") else _photo(source, size)
        if image is None:
            return None
        scale = min(1, size / max(image.shape[:2]))
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        folder.mkdir(exist_ok=True)
        part = folder / f"{fid}.{threading.get_ident()}.part.jpg"
        cv2.imwrite(str(part), image, [cv2.IMWRITE_JPEG_QUALITY, 75])
        part.replace(target)
    return target


# ── Detection ─────────────────────────────────────────────────────────────
# MegaDetector finds animals and people, SpeciesNet names the animals. Both are built by tools/convert_models.py.

def ai_available() -> bool:
    return all((MODEL_DIR / f).exists() for f in ("detector.onnx", "species.onnx", "species.txt"))


def animal_names() -> set[str]:
    path = MODEL_DIR / "species.txt"
    return {n for line in path.read_text("utf-8").split("\n") for n in line.split(";") if n} if path.exists() else set()


def _load():
    global _models
    if _models is None:
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, (os.cpu_count() or 2) - 1)  # leave a core for the website
        detector, species = (ort.InferenceSession(str(MODEL_DIR / f), options, providers=["CPUExecutionProvider"])
                             for f in ("detector.onnx", "species.onnx"))
        labels = [line.split(";") for line in (MODEL_DIR / "species.txt").read_text("utf-8").split("\n")]
        _models = detector, species, labels
    return _models


def unload() -> None:
    """Gives about 700 MB back while there is nothing to analyze."""
    global _models
    _models = None


def _find(image) -> list[tuple[int, float, list[float]]]:
    """(class, confidence, box as fractions of the image) for every animal and person."""
    h, w = image.shape[:2]
    scale = INPUT / max(h, w)
    new_w, new_h = round(w * scale), round(h * scale)
    left, top = (INPUT - new_w) // 2, (INPUT - new_h) // 2
    canvas = np.full((INPUT, INPUT, 3), 114, np.uint8)
    canvas[top:top + new_h, left:left + new_w] = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)
    blob = canvas[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255
    rows = _load()[0].run(None, {"images": blob})[0][0].T  # cx, cy, w, h, animal, person, vehicle
    rows = rows[rows[:, 4:6].max(1) >= MIN_CONFIDENCE]  # vehicles are ignored, garden furniture triggers them
    if not len(rows):
        return []
    scores, classes = rows[:, 4:6].max(1), rows[:, 4:6].argmax(1)
    corners = np.column_stack((rows[:, 0] - rows[:, 2] / 2, rows[:, 1] - rows[:, 3] / 2, rows[:, 2], rows[:, 3]))
    found = []
    for n in cv2.dnn.NMSBoxesBatched(corners.tolist(), scores.tolist(), classes.tolist(), MIN_CONFIDENCE, 0.45):
        x, y, bw, bh = corners[n]
        box = ((x - left) / new_w, (y - top) / new_h, (x + bw - left) / new_w, (y + bh - top) / new_h)
        found.append((int(classes[n]), float(scores[n]), [round(min(1.0, max(0.0, float(v))), 4) for v in box]))
    return found


def _species(crop) -> str | None:
    """German name, or "Vogel"/"Tier" when unsure. None if there is no animal in the crop after all."""
    _, model, labels = _load()
    blob = cv2.resize(crop, (480, 480), interpolation=cv2.INTER_LINEAR)[:, :, ::-1][None].astype(np.float32) / 255
    logits = model.run(None, {"images": blob})[0][0]
    share = np.exp(logits - logits.max())
    share /= share.sum()
    names, groups = Counter(), Counter()
    for (group, *name), p in zip(labels, share):
        groups[group] += p
        if name:
            names[name[0]] += p
    name, p = names.most_common(1)[0]
    if groups[""] > 0.5:
        return None
    if p >= 0.5:
        return name
    return "Vogel" if groups["Vogel"] >= 0.5 else "Tier"


def detect(image) -> list[dict]:
    h, w = image.shape[:2]
    found = []
    for cls, confidence, box in _find(image):
        label = "Mensch"
        if cls == 0:
            crop = image[int(box[1] * h):int(box[3] * h), int(box[0] * w):int(box[2] * w)]
            label = _species(crop) if crop.size else None
        if label:
            found.append({"label": label, "confidence": round(confidence, 3), "box": box})
    return found


def analyze(filename: str) -> list[dict] | None:
    """Detections of a photo, or the best one per label over several frames of a video. None if unreadable."""
    path = ARCHIVE_DIR / filename
    if not filename.endswith(".mp4"):
        image = _photo(path, 1600)  # photos have up to 48 megapixels, far more than the models can use
        return None if image is None else detect(image)
    best, readable = {}, False
    for frame in _frames(path, VIDEO_FRAMES):
        readable = True
        for hit in detect(frame):
            if hit["label"] not in best or hit["confidence"] > best[hit["label"]]["confidence"]:
                best[hit["label"]] = {"label": hit["label"], "confidence": hit["confidence"]}
    return list(best.values()) if readable else None
