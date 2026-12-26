<p align="center"><img src="docs/banner.svg" alt="GardePro: die Bilder deiner Wildkamera, auf deinem eigenen Raspberry Pi" width="100%"></p>

**Holt die Bilder deiner GardePro-Wildkamera automatisch ab, erkennt Tiere und zeigt alles im Browser.** Läuft komplett auf dem Raspberry Pi, ohne Cloud.

## So funktioniert es

<img src="docs/ablauf.svg" alt="1. Wecken per Bluetooth, 2. Laden über WLAN, 3. Erkennen per KI, 4. Ansehen im Browser" width="100%">

- 🖼️ **Galerie** nach Tagen, mit Filtern für Neues, Favoriten, Videos und jede Tierart
- 🔍 **Großansicht** mit Zoom und eingezeichneten Funden
- 🔄 **Automatischer Sync**, abgebrochene Downloads werden nachgeholt
- 🔔 **Benachrichtigung aufs Handy** über [ntfy](https://ntfy.sh), zum Beispiel „3 neue Aufnahmen: Marder (2), Mensch (1)“
- 🗑️ **Papierkorb**: endgültig Gelöschtes verschwindet beim nächsten Sync auch von der Kamera (die neueste Aufnahme erst, wenn eine neuere da ist)
- 📦 ZIP-Download und Kamera-Status

## Installation

Du brauchst einen Raspberry Pi mit Raspberry Pi OS (64 Bit), NetworkManager und Docker Compose ab Version 2.24.

```bash
git clone https://github.com/CodingEmil/GardePro-Server.git
cd GardePro-Server
./start.sh
```

Öffne `http://<IP-des-Pi>:5000` und trage unter **Einstellungen** Bluetooth-Adresse, WLAN-Name und WLAN-Passwort der Kamera ein.

> [!TIP]
> **Nimm einen WLAN-Stick dazu.** Er verbindet sich mit der Kamera, während der Pi im Heimnetz bleibt. Ohne Stick ist die Website während eines Syncs kurz weg. Sticks mit RTL8812AU brauchen Kernel 6.14 oder neuer.

> [!WARNING]
> Die Website hat keinen Login. Betreibe sie nur im eigenen Heimnetz.

## Benachrichtigungen

Nach jedem Sync mit neuen Aufnahmen kommt eine Zusammenfassung. Dafür läuft ein eigener ntfy-Server auf dem Pi mit, kein fremder Dienst.

1. Installiere die App [ntfy](https://docs.ntfy.sh/subscribe/phone/).
2. Abonniere das Thema `gardepro` auf dem Server `http://<IP-des-Pi>:8090`.
3. Trage unter **Einstellungen → Benachrichtigungen** die Adresse der Website ein. Dann haben die Meldungen Knöpfe, die direkt das Bild oder die Galerie öffnen.

Meldungen kommen nur an, solange das Handy den Pi erreicht, also im Heimnetz oder per VPN. Verpasste werden bis zu drei Tage lang nachgeliefert. iPhones zeigen sie ohne fremden Dienst nur verzögert oder beim Öffnen der App.

## Tiererkennung

<img src="docs/erkennung.svg" alt="Aufnahme, dann MegaDetector, dann SpeciesNet, dann Ergebnis" width="100%">

| Modell | Aufgabe | Dauer auf einem Pi 5 |
|---|---|---|
| [MegaDetector v1000 „cedar“](https://github.com/agentmorris/MegaDetector) | findet Tiere und Personen | 1,6 s pro Bild |
| [SpeciesNet 4.0.3a](https://github.com/google/cameratrapai) von Google | bestimmt die Tierart | 0,9 s pro Tier |

### Personen benennen

Unter **Personen** gehst du alle noch unbekannten Menschen der Reihe nach durch und tippst den Namen an. Oder du öffnest ein Foto und tippst dort auf „Mensch“. Der Pi sucht die Person dann in allen Fotos und nennt sie auch im Filter und in den Meldungen beim Namen. Zwei bis drei Bilder pro Person mit gut sichtbarem Gesicht helfen. Ohne erkennbares Gesicht und in Videos bleibt es bei „Mensch“, außer in einer Fotoserie mit nur einer Person.

Alles läuft auf dem Pi. Gespeichert werden nur Gesichter, die du benannt hast, und unter **Einstellungen → Personen** löschst du sie wieder. Benenne nur Leute, die einverstanden sind. `start.sh` lädt die beiden Modelle ([YuNet und SFace](https://github.com/opencv/opencv_zoo), 39 MB) einmalig herunter.

### Modelle einrichten

MegaDetector und SpeciesNet sind mit 326 MB zu groß für GitHub. Erzeuge sie einmalig auf einem PC, die Schritte stehen in [`tools/convert_models.py`](tools/convert_models.py). Kopiere dann `detector.onnx` und `species.onnx` nach `models/` auf dem Pi. Ohne sie läuft alles außer der Erkennung.

<details>
<summary><b>Aufbau des Codes</b></summary>

| Datei | Aufgabe |
|---|---|
| `gardepro/api.py` | Webserver, API und Hintergrunddienste |
| `gardepro/camera.py` | Bluetooth, WLAN und HTTP-Schnittstelle der Kamera |
| `gardepro/sync.py` | Ablauf eines Syncs |
| `gardepro/media.py` | Vorschaubilder und Tiererkennung |
| `gardepro/people.py` | Personen am Gesicht wiedererkennen |
| `gardepro/notify.py` | Benachrichtigungen über den eigenen ntfy-Server |
| `gardepro/db.py` | SQLite-Datenbank |
| `gardepro/config.py` | Pfade, Einstellungen, Protokoll |
| `frontend/` | Oberfläche mit React, Vite und Tailwind |

Bilder, Datenbank und Einstellungen liegen in `data/`.

</details>

<details>
<summary><b>Entwicklung</b></summary>

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest
python -m gardepro                              # Server auf Port 5000
cd frontend && npm install && npm run dev       # Oberfläche mit Live-Reload
```

Läuft auch unter Windows. Das automatische Verbinden mit der Kamera braucht Linux mit NetworkManager.

</details>

<details>
<summary><b>Update von Version 1</b></summary>

`git pull` und `./start.sh` genügen. Die alte Datenbank wird vorher als `data/gardepro.v1.bak.db` gesichert. Bilder, Favoriten, Papierkorb und Einstellungen bleiben erhalten, die Tiererkennung läuft einmal neu.

</details>

## Lizenz

Code: MIT. Die KI-Modelle haben eigene Lizenzen: MegaDetector „cedar“ GPL, SpeciesNet und SFace Apache 2.0, YuNet MIT.
