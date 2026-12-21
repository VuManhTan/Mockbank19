#!/usr/bin/env bash
set -u

ROOT_DIR="/home/pi/MockBank"
CHATBOT_PID=""
WORKER_PID=""
ENCODER_PID=""
BLUETOOTH_PID=""
LED_PID=""
BROWSER_PID=""
POWER_TRAY_PID=""
AUDIO_WAIT_SECONDS="${MOCKBANK_AUDIO_WAIT_SECONDS:-20}"

stop_children() {
    trap - INT TERM EXIT
    for child_pid in "$CHATBOT_PID" "$WORKER_PID" "$ENCODER_PID" "$BLUETOOTH_PID" "$LED_PID" "$BROWSER_PID" "$POWER_TRAY_PID"; do
        if [[ -n "$child_pid" ]] && kill -0 "$child_pid" 2>/dev/null; then
            kill "$child_pid" 2>/dev/null || true
        fi
    done
    for child_pid in "$CHATBOT_PID" "$WORKER_PID" "$ENCODER_PID" "$BLUETOOTH_PID" "$LED_PID" "$BROWSER_PID" "$POWER_TRAY_PID"; do
        if [[ -n "$child_pid" ]]; then
            wait "$child_pid" 2>/dev/null || true
        fi
    done
}

trap stop_children INT TERM EXIT

cd "$ROOT_DIR"
"$ROOT_DIR/.venv/bin/python" -u "$ROOT_DIR/esp32/ledrgb.py" &
LED_PID=$!

npm run speaker:worker &
WORKER_PID=$!

"$ROOT_DIR/.venv/bin/python" -u "$ROOT_DIR/esp32/encoder_test.py" &
ENCODER_PID=$!

"$ROOT_DIR/.venv/bin/python" -u "$ROOT_DIR/scripts/connect_esp32_audio.py" &
BLUETOOTH_PID=$!

# Show Web Order as soon as the graphical session is ready while Bluetooth connects.
nice -n 5 "$ROOT_DIR/scripts/open_order_browser.sh" &
BROWSER_PID=$!

# Wait for the desktop panel's StatusNotifier watcher, then show battery/adapter status.
"$ROOT_DIR/scripts/run_power_tray.sh" &
POWER_TRAY_PID=$!

# Give Bluetooth time to select the ESP32 without delaying chatbot startup for a full minute.
for ((attempt = 0; attempt < AUDIO_WAIT_SECONDS; attempt++)); do
    if wpctl status -n 2>/dev/null | grep -qi 'MockBank Speaker'; then
        echo "[Startup] ESP32 Bluetooth audio is ready."
        break
    fi
    sleep 1
done
if ! wpctl status -n 2>/dev/null | grep -qi 'MockBank Speaker'; then
    echo "[Startup] Bluetooth speaker is not ready after ${AUDIO_WAIT_SECONDS}s; starting chatbot with the current audio output."
fi

cd "$ROOT_DIR/chatbot"
"$ROOT_DIR/.venv/bin/python" -u main.py &
CHATBOT_PID=$!

wait -n "$WORKER_PID" "$CHATBOT_PID" "$ENCODER_PID" "$BLUETOOTH_PID" "$BROWSER_PID" "$POWER_TRAY_PID"
exit_code=$?
exit "$exit_code"
