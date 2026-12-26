#!/bin/bash
set -e
cd "$(dirname "$0")"

# Nach längerer Pause sind Bluetooth und WLAN auf dem Pi oft gesperrt
sudo rfkill unblock bluetooth wifi
sudo nmcli radio wifi on

# Modelle zum Erkennen von Gesichtern, einmalig. Die Erkennung selbst läuft nur auf dem Pi.
zoo=https://github.com/opencv/opencv_zoo/raw/48b10fa505aeb51fbd127fc60a5c660040e823b7/models
load() { [ -f "models/$1" ] || { curl -fL -o "models/$1.part" "$zoo/$2" && mv "models/$1.part" "models/$1"; } || echo "$1 fehlt, Personen bekommen keine Namen"; }
load face_detector.onnx face_detection_yunet/face_detection_yunet_2023mar.onnx
load face_recognizer.onnx face_recognition_sface/face_recognition_sface_2021dec.onnx

sudo docker compose up -d --build
echo "Fertig: http://$(hostname -I | awk '{print $1}'):5000"
