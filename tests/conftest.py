import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()  # before gardepro is imported, so tests never touch real data
os.environ.pop("ARCHIVE_DIR", None)

import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
import pytest

from gardepro import config, db


@pytest.fixture(autouse=True)
def clean_data():
    shutil.rmtree(config.DATA_DIR, ignore_errors=True)
    config.ARCHIVE_DIR.mkdir(parents=True)


@pytest.fixture
def database():
    db.init()


def jpeg(w=2400, h=1350):
    return cv2.imencode(".jpg", np.full((h, w, 3), 90, np.uint8))[1].tobytes()


class FakeCamera:
    def __init__(self):
        self.files, self.broken, self.date = {}, set(), "2026-04-23 17:30:44"

    def add(self, fid, data=None):
        self.files[fid] = data or jpeg(320, 180)


@pytest.fixture
def fake_camera():
    import json
    cam = FakeCamera()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parts = self.path.strip("/").split("/")
            if parts[0] == "list":
                ids = [i for i in sorted(cam.files, reverse=True) if i < int(parts[3])][:int(parts[4])]
                body = json.dumps({"data": [{"id": i, "type": 1, "size": len(cam.files[i]),
                                             "date": cam.date} for i in ids]}).encode()
            elif parts[0] == "file":
                body = cam.files[int(parts[1])]
                if int(parts[1]) in cam.broken:
                    body = body[:100]
            elif parts[:2] == ["cmd", "delete"]:
                gone = parts[3] == "JPG" and cam.files.pop(int(parts[2]), None)
                body = b'{"code": 0}' if gone else b'{"code": -1}'
            else:
                body = b'{"data": {"voltage": 80}}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    config.save({"camera_ip": "127.0.0.1", "camera_port": server.server_port})
    yield cam
    server.shutdown()
