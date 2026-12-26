# GardePro

Lokale Website für die Bilder einer **GardePro-Wildkamera**, gedacht für einen Raspberry Pi. Der Pi weckt die Kamera per Bluetooth, verbindet sich mit ihrem WLAN, lädt neue Fotos und Videos und zeigt sie im Browser.

- **Galerie** nach Tagen, mit Filtern für Neues, Favoriten, Videos und erkannte Tiere
- **Großansicht** mit Zoom, Markierungen der Tiererkennung und Download
- **Automatischer Sync**, fehlgeschlagene Downloads werden beim nächsten Mal wiederholt
- **Tiererkennung** direkt auf dem Pi, läuft nach dem Sync im Hintergrund
- **Papierkorb**, ZIP-Download und Kamera-Status

## Installation auf dem Pi

Benötigt Raspberry Pi OS (64 Bit) mit NetworkManager und Docker Compose ab 2.24.

```bash
git clone https://github.com/CodingEmil/GardePro.git
cd GardePro
./start.sh
```

Die beiden KI-Modelle (zusammen 326 MB) sind zu groß für GitHub. Baue sie einmalig auf einem PC mit `tools/convert_models.py` und kopiere `detector.onnx` und `species.onnx` nach `models/` auf dem Pi. Ohne sie läuft alles außer der Tiererkennung.

Danach `http://<IP-des-Pi>:5000` öffnen und unter **Einstellungen** Bluetooth-Adresse, WLAN-Name und WLAN-Passwort der Kamera eintragen.

**WLAN-Stick empfohlen:** (Sticks mit RTL8812AU brauchen Kernel 6.14 oder neuer.) Der Stick verbindet sich dann mit der Kamera, während das eingebaute WLAN im Heimnetz bleibt. Mit nur einem Adapter ist die Website während des Syncs nicht erreichbar; danach stellt der Server die vorherige Verbindung wieder her.

Die Website hat keinen Login und gehört nur ins eigene Heimnetz.

## Update von Version 1

`./start.sh` genügt. Beim ersten Start wird die Datenbank gesichert (`data/gardepro.v1.bak.db`) und umgestellt. Bilder, Favoriten, Papierkorb und Einstellungen bleiben erhalten. Die Tiererkennung läuft einmal neu über alle Aufnahmen.

## Aufbau

| Datei | Aufgabe |
|---|---|
| `gardepro/api.py` | Webserver, API und Hintergrunddienste |
| `gardepro/camera.py` | Bluetooth, WLAN und HTTP-Schnittstelle der Kamera |
| `gardepro/sync.py` | Ablauf eines Syncs |
| `gardepro/media.py` | Vorschaubilder und Tiererkennung |
| `tools/convert_models.py` | Baut die KI-Modelle |
| `gardepro/db.py` | SQLite-Datenbank |
| `gardepro/config.py` | Pfade, Einstellungen, Protokoll |
| `frontend/` | Oberfläche (React, Vite, Tailwind) |

Alle Daten liegen in `data/`.

## Tiererkennung

[MegaDetector v1000 „cedar“](https://github.com/agentmorris/MegaDetector) findet Tiere und Personen, [SpeciesNet](https://github.com/google/cameratrapai) von Google bestimmt die Tierart. Auf einem Pi 5 dauert das rund 1,6 Sekunden pro Bild und 0,9 Sekunden je Tier. Die deutschen Namen stehen in `models/species.txt`.

## Entwicklung

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest
python -m gardepro               # Server auf Port 5000
cd frontend && npm install && npm run dev
```

Das läuft auch unter Windows; Bluetooth-Weckruf und WLAN-Wechsel als Ganzes funktionieren nur unter Linux mit NetworkManager.

## Lizenz

MIT
