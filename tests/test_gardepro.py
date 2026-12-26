import io
import json
import sqlite3
import zipfile
from datetime import datetime

import numpy as np
import pytest
from conftest import jpeg
from fastapi.testclient import TestClient

from gardepro import api, camera, config, db, media, notify, people, sync


@pytest.fixture
def client(database):
    return TestClient(api.app)  # without "with": no background workers


def add(fid, name=None, data=None):
    name = name or f"{fid}.jpg"
    data = data or jpeg()
    (config.ARCHIVE_DIR / name).write_bytes(data)
    db.add_media({"id": fid, "date": f"2026-04-{fid:02d} 10:00:00"}, name, len(data))


# ── Migration ─────────────────────────────────────────────────────────────

def test_v1_database_is_migrated_and_backed_up():
    con = sqlite3.connect(db.DB_PATH)
    con.execute("""CREATE TABLE media_items (id INTEGER PRIMARY KEY, filename TEXT NOT NULL, type TEXT NOT NULL,
        file_size INTEGER, downloaded_at TEXT, is_new INTEGER DEFAULT 1, is_favorite INTEGER DEFAULT 0,
        is_deleted INTEGER DEFAULT 0, camera_meta TEXT, immich_asset_id TEXT DEFAULT NULL, tags TEXT DEFAULT '[]')""")
    row = "INSERT INTO media_items VALUES (?,?,?,1,'2026-04-24T08:00:00.123',1,?,?,?,?,?)"
    con.execute(row, (1, "1.jpg", "photo", 1, 0, '{"date": "2026-04-23 17:30:44"}', "a", '[{"label": "Bello"}]'))
    con.execute(row, (2, "2.mp4", "video", 0, 0, None, None, "[]"))
    con.execute(row, (3, "3.jpg", "photo", 0, 1, "kaputt", None, None))
    con.commit()
    con.close()
    (config.DATA_DIR / "state.json").write_text(json.dumps({"last_synced_id": 3345, "last_sync_at": "2026-04-23T20:48:04"}))

    db.init()
    db.init()  # second start must be a no-op

    items = {i["id"]: i for i in db.list_media()}
    assert items[1]["taken_at"] == "2026-04-23 17:30:44" and items[1]["is_favorite"] and items[1]["tags"][0]["label"] == "Bello"
    assert items[2]["taken_at"] == "2026-04-24 08:00:00"
    assert [i["id"] for i in db.list_media(trash=True)] == [3]
    assert db.counts()["unanalyzed"] == 2  # old tags stay visible until the new models have replaced them
    assert db.get_state("last_synced_id") == 3345
    assert (config.DATA_DIR / "gardepro.v1.bak.db").exists()


def test_archive_without_database_is_imported():
    (config.ARCHIVE_DIR / "7.jpg").write_bytes(jpeg())
    (config.ARCHIVE_DIR / "notes.txt").write_text("x")
    db.init()
    assert [i["id"] for i in db.list_media()] == [7] and db.get_state("last_synced_id") == 7


# ── Sync ──────────────────────────────────────────────────────────────────

def test_sync_loads_all_pages_and_only_new_files(database, fake_camera):
    for i in range(1, 101):
        fake_camera.add(i)
    sync.run()
    assert db.counts()["total"] == 100 and db.get_state("last_error") is None
    fake_camera.add(101)
    sync.run()
    assert db.counts()["total"] == 101


def test_failed_download_is_retried_next_time(database, fake_camera):
    for i in (1, 2, 3):
        fake_camera.add(i)
    fake_camera.broken.add(2)
    sync.run()
    assert {i["id"] for i in db.list_media()} == {1, 3}
    assert "1 von 3" in db.get_state("last_error") and db.get_state("last_sync_at")
    assert not (config.ARCHIVE_DIR / "2.jpg").exists() and not list(config.ARCHIVE_DIR.glob("*.part"))

    fake_camera.broken.clear()
    sync.run()
    assert {i["id"] for i in db.list_media()} == {1, 2, 3} and db.get_state("last_error") is None


def test_sync_ends_early_when_the_pi_is_offline_too_long(database, fake_camera, monkeypatch):
    for i in range(1, 9):
        fake_camera.add(i)
    original = sync.Link.open

    def expired(self, *args):
        session = original(self, *args)
        session.camera.deadline = 1  # long over
        return session

    with monkeypatch.context() as m:
        m.setattr(sync.Link, "open", expired)
        sync.run()
    assert db.counts()["total"] == 0 and "8 von 8" in db.get_state("last_error")
    sync.run()
    assert db.counts()["total"] == 8


def test_sync_stops_when_the_camera_disappears(database, fake_camera, monkeypatch):
    for i in range(1, 61):
        fake_camera.add(i)
        fake_camera.broken.add(i)
    monkeypatch.setattr(camera.Camera, "reachable", lambda self: not db._query("SELECT 1 FROM queue WHERE attempts > 0"))
    sync.run()
    assert len(db._query("SELECT 1 FROM queue WHERE attempts > 0")) < 20


def test_purged_files_stay_away_after_full_rescan(client, fake_camera):
    fake_camera.add(1)
    sync.run()
    client.post("/api/media", json={"action": "trash", "ids": [1]})
    client.post("/api/media", json={"action": "purge"})
    client.post("/api/sync/reset")
    sync.run()
    assert db.counts()["total"] == 0 and not (config.ARCHIVE_DIR / "1.jpg").exists()


def test_purged_files_are_deleted_on_the_camera(client, fake_camera):
    for i in (1, 2, 3, 4):
        fake_camera.add(i)
    sync.run()
    db.update_media("trash", [1, 2, 4])
    db.purge([1, 4])
    sync.run()
    assert set(fake_camera.files) == {2, 3, 4}  # 2 is only in the trash, 4 is the newest and keeps the ids growing
    fake_camera.add(5)
    sync.run()
    assert set(fake_camera.files) == {2, 3, 5} and not db.to_erase()


def test_another_picture_with_the_same_id_stays_on_the_camera(database, fake_camera):
    fake_camera.add(1), fake_camera.add(2)
    sync.run()
    db.update_media("trash", [1])
    db.purge(None)
    fake_camera.date = "2026-06-01 08:00:00"
    sync.run()
    assert set(fake_camera.files) == {1, 2} and not db.to_erase()


def test_unreachable_camera_is_reported_and_frees_the_link(database):
    config.save({"camera_ip": "127.0.0.1", "camera_port": 1})
    sync.run()
    assert "Bluetooth-Adresse" in db.get_state("last_error")
    assert not sync.is_running() and not sync.link.lock.locked()


def test_is_due():
    s = {"auto_sync_enabled": True, "sync_interval_minutes": 60}
    now = datetime(2026, 5, 1, 12)
    assert sync.is_due(s, None, now)
    assert not sync.is_due(s, "2026-05-01T11:30:00", now)
    assert sync.is_due(s, "2026-05-01T11:00:00", now)
    assert sync.is_due(s, "2026-06-01T11:00:00", now)
    assert not sync.is_due({**s, "auto_sync_enabled": False}, None, now)


# ── Notifications ─────────────────────────────────────────────────────────

def test_one_message_per_sync_after_the_analysis(database, fake_camera, monkeypatch):
    sent, offline = [], True

    def send(*args):
        if offline:
            raise notify.requests.ConnectionError("offline")
        sent.append(args)

    monkeypatch.setattr(notify, "send", send)
    monkeypatch.setattr(notify.time, "sleep", lambda _: None)
    monkeypatch.setattr(media, "ai_available", lambda: True)
    for i in (1, 2, 3):
        fake_camera.add(i)
    sync.run()
    marten, person = {"label": "Marder"}, {"label": "Mensch"}
    db.set_tags(1, [marten, marten, person]), db.set_tags(2, [marten])
    offline = False
    notify.send_pending()
    assert not sent  # 3 is not analyzed yet
    db.set_tags(3, [])
    offline = True
    notify.send_pending()
    offline = False
    notify.send_pending(), notify.send_pending()
    assert sent == [("3 neue Aufnahmen", "Marder (2), Mensch (1)", 2)]  # links to the newest one with an animal

    db.reanalyze_all()
    sync.run()
    notify.send_pending()
    assert len(sent) == 1  # nothing new, nothing sent


def test_buttons_lead_to_the_picture(client, monkeypatch):
    sent = []

    class Answer:
        def raise_for_status(self):
            pass

    monkeypatch.setattr(notify.requests, "post", lambda url, json, timeout: sent.append(json) or Answer())
    client.post("/api/ntfy/test")
    assert "actions" not in sent[0]  # address unknown
    add(7)
    assert client.put("/api/settings", json={"site_url": "javascript:alert(1)"}).status_code == 422
    client.put("/api/settings", json={"site_url": "http://100.1.2.3:5000/"})
    client.post("/api/ntfy/test")
    assert sent[1]["click"] == "http://100.1.2.3:5000/#bild=7"
    assert [a["url"] for a in sent[1]["actions"]] == ["http://100.1.2.3:5000/#bild=7", "http://100.1.2.3:5000/#galerie"]


# ── Wi-Fi ─────────────────────────────────────────────────────────────────

def test_wifi_stick_is_preferred_over_home_connection():
    home, stick = {"device": "wlan0", "connection": "Zuhause"}, {"device": "wlan1", "connection": ""}
    assert camera.pick_wifi_adapter([home, stick], "") == "wlan1"
    assert camera.pick_wifi_adapter([stick | {"device": "wlan0"}, home | {"device": "wlan1"}], "") == "wlan0"
    assert camera.pick_wifi_adapter([home], "") == "wlan0"
    assert camera.pick_wifi_adapter([home, stick], "wlan0") == "wlan0"
    with pytest.raises(camera.CameraError):
        camera.pick_wifi_adapter([home], "wlan1")


def test_failed_wifi_restores_previous_connection(monkeypatch):
    calls = []

    def nmcli(*args, timeout=30):
        calls.append(args)
        failed = "up" in args and camera.WIFI_PROFILE in args
        out = "wlan0:wifi:Zuhause\n" if "-t" in args else ""
        return camera.subprocess.CompletedProcess(args, int(failed), out, "kein Netz" if failed else "")

    monkeypatch.setattr(camera, "_nmcli", nmcli)
    monkeypatch.setattr(camera.shutil, "which", lambda _: "nmcli")
    monkeypatch.setattr(camera.time, "sleep", lambda _: None)
    with pytest.raises(camera.CameraError, match="kein Netz"):
        camera.wifi_connect("CAM", "secret", "")
    assert calls[-1] == ("connection", "up", "Zuhause")


# ── API ───────────────────────────────────────────────────────────────────

def test_media_actions(client):
    add(1), add(2)
    act = lambda action, ids=None: client.post("/api/media", json={"action": action, "ids": ids})
    act("favorite", [1]), act("seen")
    first = client.get("/api/media").json()[-1]
    assert first["is_favorite"] and not first["is_new"]
    assert act("trash").status_code == 400  # never everything by accident
    assert act("purge", [1]).json()["changed"] == 0  # only from the trash
    act("trash", [1])
    assert [i["id"] for i in client.get("/api/media?trash=true").json()] == [1]
    act("restore", [1])
    assert len(client.get("/api/media").json()) == 2


def test_files_thumbnails_ranges_and_zip(client):
    add(1), add(2)
    for kind, size in (("thumbnail", 500), ("preview", 1600)):
        r = client.get(f"/{kind}/1")
        assert r.status_code == 200
        assert max(media.cv2.imread(str(config.ARCHIVE_DIR / f"{kind.replace('thumbnail', 'thumb')}s" / "1.jpg")).shape) == size
    assert client.get("/thumbnail/99").status_code == 404
    assert client.get("/media/1.jpg", headers={"Range": "bytes=0-9"}).status_code == 206
    assert client.get("/media/..%2Fgardepro.db").status_code == 404
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/media/zip?ids=1,2").content))
    assert z.testzip() is None and sorted(z.namelist()) == ["1.jpg", "2.jpg"]


def test_secrets_never_leave_the_server(client):
    config.SETTINGS_FILE.write_text('{"immich_api_key": "key123"}')  # left over from version 1
    client.put("/api/settings", json={"wifi_password": "geheim123"})
    assert "key123" not in config.SETTINGS_FILE.read_text()
    r = client.get("/api/settings")
    assert "geheim123" not in r.text and r.json()["wifi_password_saved"]
    client.put("/api/settings", json={"wifi_password": "", "wifi_ssid": "CAM"})
    assert config.load()["wifi_password"] == "geheim123"


def test_other_websites_cannot_trigger_actions(client):
    assert client.post("/api/media", json={"action": "purge"}, headers={"Origin": "http://evil"}).status_code == 403
    assert client.post("/api/media", json={"action": "purge"}, headers={"Origin": "http://testserver"}).status_code == 200


def test_camera_page_session(client, fake_camera):
    assert client.get("/api/camera").status_code == 409
    assert client.post("/api/camera/connect").json()["voltage"] == 80
    sync.run()
    assert "gerade schon benutzt" in db.get_state("last_error")
    client.post("/api/camera/disconnect")
    assert not sync.link.lock.locked()


# ── AI ────────────────────────────────────────────────────────────────────

class FakeModel:
    def __init__(self, output):
        self.output = np.array(output, np.float32)

    def run(self, _, feeds):
        self.seen = feeds["images"].shape
        return [self.output[None]]


LABELS = [[""], ["Tier", "Hund"], ["Tier", "Fuchs"], ["Vogel", "Taube"], ["Vogel", "Amsel"]]


def test_detection_maps_boxes_back_and_skips_vehicles_and_duplicates(monkeypatch):
    # 1600x900 becomes 640x360 with 140 px padding above and below
    rows = [[320, 320, 320, 360, .9, 0, 0], [322, 320, 320, 360, .8, 0, 0], [100, 200, 50, 50, 0, .7, 0],
            [500, 200, 50, 50, 0, 0, .9], [500, 300, 50, 50, .2, 0, 0]]
    detector, species = FakeModel(np.array(rows).T), FakeModel([0, 9, 0, 0, 0])
    monkeypatch.setattr(media, "_models", (detector, species, LABELS))
    hits = sorted(media.detect(np.zeros((900, 1600, 3), np.uint8)), key=lambda h: h["label"])
    assert [(h["label"], h["confidence"]) for h in hits] == [("Hund", .9), ("Mensch", .7)]
    assert hits[0]["box"] == [0.25, 0.0, 0.75, 1.0]
    assert detector.seen == (1, 3, 640, 640) and species.seen == (1, 480, 480, 3)


@pytest.mark.parametrize("logits, expected", [
    ([0, 9, 0, 0, 0], "Hund"), ([9, 0, 0, 0, 0], None), ([0, 0, 0, 5, 5], "Vogel"), ([0, 5, 5, 0, 0], "Tier")])
def test_unsure_species_falls_back_to_the_group(monkeypatch, logits, expected):
    monkeypatch.setattr(media, "_models", (None, FakeModel(logits), LABELS))
    assert media._species(np.zeros((50, 50, 3), np.uint8)) == expected


def test_german_species_names():
    from tools.convert_models import german
    assert german("x;mammalia;carnivora;canidae;canis;familiaris;domestic dog") == "Tier;Hund"
    assert german("x;mammalia;carnivora;canidae;canis;lupus;grey wolf") == "Tier;Wolf"
    assert german("x;aves;columbiformes;columbidae;columba;palumbus;common woodpigeon") == "Vogel;Taube"
    assert german("x;;;;;;blank") == ""


# ── People ────────────────────────────────────────────────────────────────

def face(*values):
    v = np.zeros(128)
    v[:len(values)] = values
    return (v / np.linalg.norm(v)).tolist()


ANNA, BEN = face(1, 0), face(0, 1)
LEFT, RIGHT = [0.0, 0.0, 0.3, 1.0], [0.6, 0.0, 0.9, 1.0]


@pytest.fixture
def album(client, monkeypatch):
    """Photos with people: {id: (time, faces)}. Returns a function that gives the names on a photo."""
    faces = {}
    monkeypatch.setattr(people, "available", lambda: True)
    monkeypatch.setattr(people, "_faces", lambda filename, tags, image=None: dict(enumerate(faces[int(filename.split(".")[0])])))
    people._seen.clear()

    def fill(photos):
        for fid, (time, found) in photos.items():
            faces[fid] = found
            db.add_media({"id": fid, "date": f"2026-04-01 {time}"}, f"{fid}.jpg", 1)
            people.store(db._query("SELECT * FROM media_items WHERE id=?", (fid,))[0],
                         [{"label": "Mensch", "confidence": .9, "box": box} for box, _ in zip((LEFT, RIGHT), found)])
    fill.names = lambda fid: [t["label"] for t in db.tags(fid)]
    fill.name = lambda fid, tag, name: client.post("/api/people", json={"media_id": fid, "tag": tag, "name": name})
    return fill


def test_named_people_are_found_in_old_and_new_photos(client, album):
    album({1: ("10:00:00", [ANNA]), 2: ("11:00:00", [face(1, .5), BEN]), 3: ("12:00:00", [face(1, 1)]), 4: ("13:00:00", [None])})
    assert album.name(1, 0, " Anna ").json() == {"face": True}
    album.name(2, 1, "Ben")
    people.look_at_old_photos(lambda: False)
    assert album.names(2) == ["Anna", "Ben"]
    assert album.names(3) == album.names(4) == ["Mensch"]  # as similar to Anna as to Ben; no face
    album({5: ("14:00:00", [BEN, BEN])})
    assert sorted(album.names(5)) == ["Ben", "Mensch"]  # nobody is there twice
    assert '"face":' not in client.get("/api/media").text
    assert client.get("/api/people").json()[0] == {"name": "Anna", "photos": 2, "faces": 1}


def test_a_series_shares_the_name_only_if_there_is_one_person(album):
    album({1: ("10:00:00", [None]), 2: ("10:00:02", [ANNA]), 3: ("10:00:04", [None]), 4: ("10:00:30", [None]),
           5: ("11:00:00", [ANNA]), 6: ("11:00:01", [None, None])})
    album.name(2, 0, "Anna")
    people.look_at_old_photos(lambda: False)
    assert [album.names(i) for i in range(1, 7)] == [["Anna"]] * 3 + [["Mensch"], ["Anna"], ["Mensch"] * 2]
    album.name(2, 0, "")  # was wrong
    assert [album.names(i) for i in range(1, 6)] == [["Mensch"]] * 5


def test_corrections_survive_a_new_analysis_and_people_can_be_forgotten(client, album):
    album({1: ("10:00:00", [ANNA]), 2: ("11:00:00", [ANNA])})
    album.name(1, 0, "Anna"), album.name(2, 0, "Ben")
    moved = [0.02, 0.0, 0.31, 1.0]
    people.store({"id": 2, "filename": "2.jpg", "type": "photo"}, [{"label": "Mensch", "confidence": .8, "box": moved}])
    assert album.names(2) == ["Ben"] and db.tags(2)[0]["box"] == moved
    client.post("/api/media", json={"action": "trash", "ids": [2]}), client.post("/api/media", json={"action": "purge"})
    client.post("/api/people/forget", json={"name": "Ben"})
    assert "face" not in db.tags(2)[0] and "Ben" not in str(db.tagged()) and album.names(1) == ["Anna"]


def test_todo_lists_everybody_without_a_name(client, album):
    album({1: ("10:00:00", [ANNA]), 2: ("11:00:00", [None]), 3: ("11:00:01", [None]), 4: ("12:00:00", [BEN, None])})
    todo = lambda: [(t["id"], t["tag"]) for t in client.get("/api/people/todo").json()]
    assert len(todo()) == 5
    people.look_at_old_photos(lambda: False)
    assert todo() == [(4, 0), (1, 0), (4, 1), (3, 0), (2, 0)]  # faces first
    album.name(4, 0, "Ben"), album.name(3, 0, "")  # a stranger, like the rest of that series
    assert todo() == [(1, 0), (4, 1)]
    client.post("/api/media", json={"action": "trash", "ids": [1]})
    assert todo() == [(4, 1)]


def test_portrait_shows_only_the_person(client, album):
    album({1: ("10:00:00", [ANNA])})
    (config.ARCHIVE_DIR / "1.jpg").write_bytes(jpeg())
    image = media.cv2.imdecode(np.frombuffer(client.get("/person/1/0").content, np.uint8), 1)
    assert image.shape[0] == 1100 and image.shape[1] < 700
    assert client.get("/person/1/3").status_code == client.get("/person/9/0").status_code == 404


def test_bad_names_are_refused(album):
    album({1: ("10:00:00", [ANNA])})
    assert album.name(1, 0, "fuchs").status_code == album.name(1, 5, "Anna").status_code == 400
    album.name(1, 0, "Anna"), album.name(1, 0, "anna")
    assert album.names(1) == ["Anna"]


@pytest.mark.skipif(not (config.MODEL_DIR / "face_recognizer.onnx").exists(), reason="models are not in the repository")
def test_face_models_run():
    assert people._face(np.full((400, 300, 3), 90, np.uint8)) is None
    assert len(people._models[1].feature(np.zeros((112, 112, 3), np.uint8))[0]) == 128
