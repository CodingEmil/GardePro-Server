"""SQLite storage. Media ids are the camera's own file ids."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from .config import ARCHIVE_DIR, DATA_DIR, PREVIEW_DIR, THUMB_DIR, log

DB_PATH = DATA_DIR / "gardepro.db"
SCHEMA_VERSION = 2

# is_deleted; PURGED rows stop a re-scan from downloading the file again, ERASING ones are still on the camera too
ACTIVE, TRASHED, PURGED, ERASING = 0, 1, 2, 3

revision = 0  # bumped on every media change so open browsers know when to reload


@contextmanager
def connect():
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def _changed():
    global revision
    revision += 1


def _query(sql, args=()) -> list[dict]:
    with connect() as con:
        return [dict(r) for r in con.execute(sql, args)]


def _execute(sql, args=()) -> int:
    with connect() as con:
        count = con.execute(sql, args).rowcount
    _changed()
    return count


# ── Schema ────────────────────────────────────────────────────────────────

def init() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        if con.execute("PRAGMA user_version").fetchone()[0] >= SCHEMA_VERSION:
            return
        has_v1 = con.execute("SELECT 1 FROM sqlite_master WHERE name='media_items'").fetchone()
    if has_v1:
        _backup()

    with connect() as con:
        con.execute("PRAGMA journal_mode=WAL")
        # sqlite3 does not open a transaction for DDL by itself; without it a crash leaves half a migration
        con.execute("BEGIN IMMEDIATE")
        con.execute("""
            CREATE TABLE IF NOT EXISTS media_items (
                id INTEGER PRIMARY KEY, filename TEXT NOT NULL, type TEXT NOT NULL,
                file_size INTEGER, downloaded_at TEXT, is_new INTEGER DEFAULT 1,
                is_favorite INTEGER DEFAULT 0, is_deleted INTEGER DEFAULT 0,
                camera_meta TEXT, tags TEXT DEFAULT '[]')""")
        have = {r["name"] for r in con.execute("PRAGMA table_info(media_items)")}
        for name, ddl in {
            "is_deleted": "INTEGER DEFAULT 0", "tags": "TEXT DEFAULT '[]'",
            "taken_at": "TEXT", "analyzed": "INTEGER DEFAULT 0",
        }.items():
            if name not in have:
                con.execute(f"ALTER TABLE media_items ADD COLUMN {name} {ddl}")
        con.execute("""
            UPDATE media_items SET
                taken_at = COALESCE(
                    CASE WHEN json_valid(camera_meta) THEN json_extract(camera_meta, '$.date') END,
                    replace(substr(downloaded_at, 1, 19), 'T', ' '))""")
        con.execute("CREATE INDEX IF NOT EXISTS media_by_date ON media_items (is_deleted, taken_at DESC)")
        con.execute("CREATE TABLE IF NOT EXISTS queue (id INTEGER PRIMARY KEY, meta TEXT NOT NULL, attempts INTEGER DEFAULT 0)")
        con.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT)")
        _import_v1_state(con)
        _import_files(con)
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    log.info("Datenbank auf Version %d gebracht", SCHEMA_VERSION)


def _backup():
    target = DATA_DIR / "gardepro.v1.bak.db"
    if target.exists():
        return
    src, dst = sqlite3.connect(DB_PATH), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    log.info("Sicherung der alten Datenbank: %s", target.name)


def _import_v1_state(con):
    path = DATA_DIR / "state.json"
    if path.exists():
        old = json.loads(path.read_text("utf-8"))
        for key in ("last_synced_id", "last_sync_at"):
            if old.get(key):
                con.execute("INSERT OR IGNORE INTO state VALUES (?,?)", (key, json.dumps(old[key])))


def _import_files(con):
    """First run on an archive without a database."""
    if con.execute("SELECT 1 FROM media_items LIMIT 1").fetchone():
        return
    top = 0
    for path in ARCHIVE_DIR.iterdir():
        if not (path.stem.isdigit() and path.suffix in (".jpg", ".mp4")):
            continue
        stat = path.stat()
        when = datetime.fromtimestamp(stat.st_mtime).isoformat(" ", "seconds")
        con.execute(
            "INSERT INTO media_items (id, filename, type, file_size, downloaded_at, taken_at, is_new) VALUES (?,?,?,?,?,?,0)",
            (int(path.stem), path.name, "video" if path.suffix == ".mp4" else "photo", stat.st_size, when, when))
        top = max(top, int(path.stem))
    if top:
        con.execute("INSERT OR IGNORE INTO state VALUES ('last_synced_id', ?)", (json.dumps(top),))


# ── State ─────────────────────────────────────────────────────────────────

def get_state(key, default=None):
    rows = _query("SELECT value FROM state WHERE key=?", (key,))
    return json.loads(rows[0]["value"]) if rows else default


def set_state(key, value) -> None:
    with connect() as con:
        con.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(value)))


# ── Download queue ────────────────────────────────────────────────────────

def enqueue(items: list[dict], last_id: int) -> None:
    """Remember found files and the scan position together, so no file is forgotten if a download fails."""
    with connect() as con:
        con.executemany(
            "INSERT OR IGNORE INTO queue (id, meta) SELECT ?1, ?2 WHERE NOT EXISTS (SELECT 1 FROM media_items WHERE id=?1)",
            [(i["id"], json.dumps(i)) for i in items])
        con.execute("INSERT OR REPLACE INTO state VALUES ('last_synced_id', ?)", (json.dumps(last_id),))


def queued(max_attempts=10) -> list[dict]:
    return [json.loads(r["meta"]) for r in
            _query("SELECT meta FROM queue WHERE attempts < ? ORDER BY id DESC", (max_attempts,))]


def queue_failed(fid) -> None:
    with connect() as con:
        con.execute("UPDATE queue SET attempts = attempts + 1 WHERE id=?", (fid,))


def reset_scan() -> None:
    set_state("last_synced_id", 0)
    with connect() as con:
        con.execute("UPDATE queue SET attempts = 0")


def add_media(item: dict, filename: str, size: int) -> None:
    now = datetime.now().isoformat(" ", "seconds")
    with connect() as con:
        con.execute(
            "INSERT OR IGNORE INTO media_items (id, filename, type, file_size, downloaded_at, taken_at, is_new, camera_meta) "
            "VALUES (?,?,?,?,?,?,1,?)",
            (item["id"], filename, "photo" if filename.endswith(".jpg") else "video", size, now,
             item.get("date") or now, json.dumps(item)))
        con.execute("DELETE FROM queue WHERE id=?", (item["id"],))
    _changed()


# ── Media ─────────────────────────────────────────────────────────────────

def list_media(trash=False) -> list[dict]:
    rows = _query(
        "SELECT id, filename, type, file_size, taken_at, is_new, is_favorite, tags FROM media_items "
        "WHERE is_deleted=? ORDER BY taken_at DESC, id DESC", (TRASHED if trash else ACTIVE,))
    for r in rows:
        r["is_new"], r["is_favorite"] = bool(r["is_new"]), bool(r["is_favorite"])
        r["tags"] = [{k: v for k, v in t.items() if k != "face"} for t in json.loads(r["tags"] or "[]")]
    return rows


def counts() -> dict:
    return _query("""SELECT COALESCE(SUM(is_deleted=0),0) AS total, COALESCE(SUM(is_deleted=0 AND is_new),0) AS new,
        COALESCE(SUM(is_deleted=1),0) AS trash, COALESCE(SUM(is_deleted=0 AND NOT analyzed),0) AS unanalyzed
        FROM media_items""")[0]


def filenames(ids: list[int], deleted=ACTIVE) -> list[dict]:
    return _query("SELECT id, filename FROM media_items WHERE is_deleted=? AND id IN (SELECT value FROM json_each(?))",
                  (deleted, json.dumps(ids)))


_UPDATES = {
    "seen": "is_new=0 WHERE is_deleted=0",
    "favorite": "is_favorite=1 WHERE is_deleted=0",
    "unfavorite": "is_favorite=0 WHERE is_deleted=0",
    "trash": "is_deleted=1, is_new=0 WHERE is_deleted=0",
    "restore": "is_deleted=0 WHERE is_deleted=1",
}


def update_media(action: str, ids: list[int] | None) -> int:
    sql = f"UPDATE media_items SET {_UPDATES[action]}"
    if ids is None:
        return _execute(sql)
    return _execute(sql + " AND id IN (SELECT value FROM json_each(?))", (json.dumps(ids),))


def purge(ids: list[int] | None) -> int:
    """Delete trashed files for good (None = whole trash). The next sync deletes them on the camera."""
    if ids is None:
        ids = [r["id"] for r in _query("SELECT id FROM media_items WHERE is_deleted=1")]
    rows = filenames(ids, TRASHED)
    for r in rows:
        for path in (ARCHIVE_DIR / r["filename"], THUMB_DIR / f"{r['id']}.jpg", PREVIEW_DIR / f"{r['id']}.jpg",
                     ARCHIVE_DIR / "boxed" / r["filename"]):
            path.unlink(missing_ok=True)
    return _execute("UPDATE media_items SET is_deleted=3 WHERE is_deleted=1 AND id IN (SELECT value FROM json_each(?))",
                    (json.dumps([r["id"] for r in rows]),))


def to_erase() -> list[dict]:
    return _query("SELECT id, type, file_size, taken_at FROM media_items WHERE is_deleted=? ORDER BY id", (ERASING,))


def erased(fid: int) -> None:
    with connect() as con:
        con.execute("UPDATE media_items SET is_deleted=? WHERE id=?", (PURGED, fid))


# ── AI ────────────────────────────────────────────────────────────────────

def next_unanalyzed() -> dict | None:
    rows = _query("SELECT id, filename, type FROM media_items WHERE is_deleted=0 AND NOT analyzed ORDER BY id DESC LIMIT 1")
    return rows[0] if rows else None


def analysis(ids: list[int]) -> list[dict]:
    rows = _query("SELECT id, analyzed, tags FROM media_items WHERE is_deleted=0 AND id IN (SELECT value FROM json_each(?)) "
                  "ORDER BY taken_at DESC, id DESC", (json.dumps(ids),))
    return [{**r, "tags": json.loads(r["tags"] or "[]")} for r in rows]


def tagged() -> list[dict]:
    rows = _query("SELECT id, filename, type, taken_at, is_deleted, tags FROM media_items WHERE tags NOT IN ('', '[]')")
    return [{**r, "tags": json.loads(r["tags"])} for r in rows]


def tags(fid: int) -> list[dict]:
    rows = _query("SELECT tags FROM media_items WHERE id=?", (fid,))
    return json.loads(rows[0]["tags"] or "[]") if rows else []


def write_tags(changes: dict[int, list[dict]]) -> None:
    if changes:
        with connect() as con:
            con.executemany("UPDATE media_items SET tags=? WHERE id=?",
                            [(json.dumps(t, ensure_ascii=False), fid) for fid, t in changes.items()])
        _changed()


def set_tags(fid: int, tags: list[dict] | None) -> None:
    """tags=None: the file could not be read; keep what is there and do not try again."""
    if tags is None:
        _execute("UPDATE media_items SET analyzed=1 WHERE id=?", (fid,))
    else:
        _execute("UPDATE media_items SET analyzed=1, tags=? WHERE id=?", (json.dumps(tags, ensure_ascii=False), fid))


def reanalyze_all() -> None:
    _execute("UPDATE media_items SET analyzed=0 WHERE is_deleted=0")
