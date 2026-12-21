#!/usr/bin/env bash
set -u

ROOT_DIR="/home/pi/MockBank"
RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/1000}"

while true; do
    if [[ -S "$RUNTIME_DIR/bus" ]] && \
       busctl --user --no-pager list 2>/dev/null | grep -q 'org.kde.StatusNotifierWatcher'; then
        /usr/bin/python3 -u "$ROOT_DIR/esp32/power_tray_ui.py"
        exit_code=$?
        echo "[PowerTray] Tray app exited with code $exit_code; retrying in 5 seconds." >&2
        sleep 5
    else
        sleep 2
    fi
done
