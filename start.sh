#!/bin/bash
set -e
cd "$(dirname "$0")"

# Nach längerer Pause sind Bluetooth und WLAN auf dem Pi oft gesperrt
sudo rfkill unblock bluetooth wifi
sudo nmcli radio wifi on

sudo docker compose up -d --build
echo "Fertig: http://$(hostname -I | awk '{print $1}'):5000"
