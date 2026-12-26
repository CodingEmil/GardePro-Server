"""Talks to the camera: Bluetooth wake-up, Wi-Fi link and its HTTP API."""
import asyncio
import shutil
import subprocess
import threading
import time
from pathlib import Path

import requests

from .config import log

WAKE_UUID = "6e400004-b5a3-f393-e0a9-e50e24dcca9e"
WAKE_PAYLOAD = b"AT+WAKEPULSE=10\r\n"
WIFI_PROFILE = "gardepro-camera"
MAX_OFFLINE = 5 * 60
NEWEST = 9999  # a list offset past the end makes the camera answer with its newest files


class CameraError(Exception):
    """Message is shown to the user as is."""


# ── HTTP API ──────────────────────────────────────────────────────────────

class Camera:
    def __init__(self, settings: dict):
        self.base = f"http://{settings['camera_ip']}:{settings['camera_port']}"
        self.http = requests.Session()
        self.http.trust_env = False
        self.http.headers["User-Agent"] = "Dalvik/2.1.0 (Linux; U; Android 13)"

    def keepalive(self) -> None:
        """The camera switches its Wi-Fi off after about 10 s without this."""
        try:
            self.http.get(f"{self.base}/cmd/standby/reset", timeout=2)
        except requests.RequestException:
            pass

    def _json(self, path: str, timeout=5) -> dict:
        self.keepalive()
        r = self.http.get(self.base + path, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def reachable(self) -> bool:
        # Must be JSON: 192.168.8.1 is also the default address of common travel routers
        try:
            return isinstance(self._json("/cmd/info/1", timeout=2), dict)
        except (requests.RequestException, ValueError):
            return False

    def _page(self, offset: int) -> list[dict]:
        error = None
        for _ in range(3):
            self.keepalive()
            try:
                r = self.http.get(f"{self.base}/list/detail/backward/{offset}/40", timeout=5)
                return (r.json().get("data") or []) if r.status_code == 200 else []
            except (requests.RequestException, ValueError) as e:  # firmware sometimes sends broken JSON
                error = e
                time.sleep(0.5)
        raise CameraError(f"Dateiliste nicht lesbar: {error}")

    def files_after(self, last_id: int) -> list[dict]:
        found, offset, newest = {}, NEWEST, 0
        while offset > 0:
            items = [i for i in self._page(offset) if i.get("id")]
            if not items:
                offset -= 40
                continue
            newest = max(newest, *(i["id"] for i in items))
            fresh = [i for i in items if i["id"] > last_id]
            found.update((i["id"], i) for i in fresh)
            if not fresh:
                break
            lowest = min(i["id"] for i in items)
            if lowest >= offset:
                break
            offset = lowest  # the camera lists files below the offset, without the offset itself
        # shortcut: files are keyed by camera id, add a card generation to the key if the camera ever restarts at 1
        if 0 < newest < last_id:
            log.warning("Neueste Kamera-Datei (%d) ist aelter als der letzte Sync (%d). Wurde die SD-Karte formatiert?",
                        newest, last_id)
        return list(found.values())

    def download(self, fid: int, ext: str, target: Path, expected: int | None) -> int:
        part = target.with_name(target.name + ".part")
        try:
            with self.http.get(f"{self.base}/file/{fid}/{ext.upper()}", timeout=45, stream=True) as r:
                r.raise_for_status()
                with part.open("wb") as f:
                    for chunk in r.iter_content(256 * 1024):
                        f.write(chunk)
            size = part.stat().st_size
            if not size or (expected and size != expected):
                raise CameraError(f"unvollstaendig ({size} von {expected} Bytes)")
            part.replace(target)
            return size
        finally:
            part.unlink(missing_ok=True)

    def newest_id(self) -> int:
        return max((i["id"] for i in self._page(NEWEST) if i.get("id")), default=0)

    def find(self, fid: int) -> dict | None:
        answer = self._json(f"/list/detail/backward/{fid + 1}/2")
        if answer.get("code", 0) != 0:
            raise CameraError(f"Dateiliste: {answer}")
        return next((i for i in answer.get("data") or [] if i.get("id") == fid), None)

    def delete(self, fid: int, ext: str) -> None:
        answer = self._json(f"/cmd/delete/{fid}/{ext.upper()}", timeout=15)
        if answer.get("code") not in (0, -2):  # -2: file does not exist
            raise CameraError(f"Loeschen abgelehnt: {answer}")

    def status(self) -> dict:
        data = {}
        for path in ("/cmd/info/1", "/cmd/info/2", "/cmd/info/4", "/media/getIrStatus"):
            try:
                answer = self._json(path)
                data.update(answer.get("data") or {})
            except (requests.RequestException, ValueError) as e:
                log.warning("Kamera-Abfrage %s fehlgeschlagen: %s", path, e)
        if not data:
            raise CameraError("Die Kamera antwortet nicht")
        return data

    def configure(self, data: dict) -> None:
        self.keepalive()
        self.http.post(f"{self.base}/cmd/setSetting", json={"data": data}, timeout=5).raise_for_status()


# ── Bluetooth ─────────────────────────────────────────────────────────────

async def _wake(mac: str, adapter: str) -> None:
    from bleak import BleakClient, BleakScanner
    from bleak.exc import BleakError

    options = {"bluez": {"adapter": adapter}} if adapter else {}
    device = await BleakScanner.find_device_by_address(mac, timeout=20, **options)
    if device is None:
        raise CameraError("Kamera per Bluetooth nicht gefunden. Ist sie an und in Reichweite?")
    log.info("Bluetooth: Kamera gefunden (%s)", device.name or mac)
    written = False
    try:
        async with BleakClient(device, timeout=20, **options) as client:
            for _ in range(3):
                await client.write_gatt_char(WAKE_UUID, WAKE_PAYLOAD, response=False)
                written = True
                await asyncio.sleep(0.5)
            await asyncio.sleep(2)
    except (BleakError, EOFError, OSError):
        if not written:  # after the first write the camera hangs up by itself and starts its Wi-Fi
            raise


def bluetooth_wake(mac: str, adapter: str = "") -> None:
    for attempt in range(1, 4):
        try:
            return asyncio.run(_wake(mac, adapter))
        except Exception as e:
            reason = str(e) or type(e).__name__
            log.warning("Bluetooth-Versuch %d/3: %s", attempt, reason)
            if attempt == 3:
                raise CameraError(f"Bluetooth: {reason}") from e
            time.sleep(2)


def bluetooth_adapters() -> list[str]:
    root = Path("/sys/class/bluetooth")
    return sorted(p.name for p in root.iterdir() if ":" not in p.name) if root.exists() else []


# ── Wi-Fi (NetworkManager) ────────────────────────────────────────────────

def _nmcli(*args: str, timeout=30) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, "", "Zeitueberschreitung")


def wifi_adapters() -> list[dict]:
    if not shutil.which("nmcli"):
        return []
    out = []
    for line in _nmcli("-t", "-f", "DEVICE,TYPE,CONNECTION", "device").stdout.splitlines():
        device, kind, connection = (line.split(":", 2) + ["", ""])[:3]
        if kind == "wifi":
            out.append({"device": device, "connection": connection})
    return out


def pick_wifi_adapter(adapters: list[dict], wanted: str) -> str:
    """Prefer an idle adapter so the Pi stays reachable in the home network during a sync."""
    names = [a["device"] for a in adapters]
    if wanted:
        if wanted not in names:
            raise CameraError(f"WLAN-Adapter {wanted} nicht gefunden. Steckt der Stick?")
        return wanted
    if not names:
        raise CameraError("Kein WLAN-Adapter gefunden")
    idle = [a["device"] for a in adapters if a["connection"] in ("", WIFI_PROFILE)]
    return (idle or names)[-1]


def wifi_connect(ssid: str, password: str, wanted: str) -> str | None:
    """Join the camera's Wi-Fi. Returns the connection it replaced, if any."""
    if not shutil.which("nmcli"):
        raise CameraError("NetworkManager (nmcli) fehlt, WLAN kann nicht umgeschaltet werden")
    adapters = wifi_adapters()
    device = pick_wifi_adapter(adapters, wanted)
    previous = next(a["connection"] for a in adapters if a["device"] == device)
    log.info("WLAN: verbinde %s mit %s", device, ssid)

    _nmcli("connection", "delete", WIFI_PROFILE)
    security = ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password] if password else []
    # never-default: the camera has no internet, the default route must stay in the home network
    added = _nmcli("connection", "add", "type", "wifi", "con-name", WIFI_PROFILE, "ifname", device, "ssid", ssid,
                   "connection.autoconnect", "no", "ipv4.never-default", "yes", "ipv6.method", "disabled", *security)
    if added.returncode:
        raise CameraError(f"WLAN-Profil: {added.stderr.strip()[:200]}")
    error = ""
    for _ in range(4):
        _nmcli("device", "wifi", "rescan", "ifname", device)
        time.sleep(4)
        up = _nmcli("--wait", "25", "connection", "up", WIFI_PROFILE, timeout=40)
        if up.returncode == 0:
            return previous if previous != WIFI_PROFILE else None
        error = up.stderr.strip()[:200]
    wifi_release(previous)
    raise CameraError(f"WLAN {ssid}: {error}")


def wifi_release(previous: str | None) -> None:
    _nmcli("connection", "down", WIFI_PROFILE)
    if previous and previous != WIFI_PROFILE:
        for _ in range(5):
            if _nmcli("connection", "up", previous, timeout=60).returncode == 0:
                return
            time.sleep(5)
        log.error("Heimnetz %s nicht wiederhergestellt, NetworkManager versucht es weiter", previous)


# ── Link ──────────────────────────────────────────────────────────────────

class Link:
    """Lets only one Session use the camera at a time."""

    def __init__(self):
        self.lock = threading.Lock()

    def open(self, settings: dict, progress=lambda phase: None) -> "Session":
        if not self.lock.acquire(blocking=False):
            raise CameraError("Die Kamera wird gerade schon benutzt")
        try:
            return Session(self.lock, settings, progress)
        except BaseException:
            self.lock.release()
            raise


class Session:
    """An open connection to the camera, kept awake until close()."""

    def __init__(self, lock, settings, progress):
        self._lock, self._joined, self._previous = lock, False, None
        self._stop = threading.Event()
        self.camera = Camera(settings)
        # Without a spare adapter the Pi is cut off from the home network for as long as this session lasts
        self.camera.deadline = None
        if not self.camera.reachable():
            self._connect(settings, progress)
        # own HTTP session, so downloads cannot block the heartbeat
        threading.Thread(target=self._keep_awake, args=(Camera(settings),), daemon=True).start()

    def _connect(self, s, progress):
        if not s["bt_mac_address"] or not s["wifi_ssid"]:
            raise CameraError("Kamera nicht erreichbar. Bitte Bluetooth-Adresse und WLAN-Name in den Einstellungen eintragen")
        progress("bluetooth")
        bluetooth_wake(s["bt_mac_address"], s["bt_adapter"])
        progress("wifi")
        self._previous = wifi_connect(s["wifi_ssid"], s["wifi_password"], s["wifi_adapter"])
        self._joined = True
        if self._previous:
            self.camera.deadline = time.monotonic() + MAX_OFFLINE
        for _ in range(20):
            if self.camera.reachable():
                return
            time.sleep(1)
        wifi_release(self._previous)
        raise CameraError("Mit dem Kamera-WLAN verbunden, aber die Kamera antwortet nicht")

    def _keep_awake(self, camera):
        while not self._stop.wait(5):
            camera.keepalive()

    def close(self):
        if self._stop.is_set():
            return
        self._stop.set()
        try:
            if self._joined:
                wifi_release(self._previous)
        finally:
            self._lock.release()

    def __enter__(self):
        return self.camera

    def __exit__(self, *_):
        self.close()
