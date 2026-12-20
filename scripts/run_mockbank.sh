#!/usr/bin/env bash
set -u

ROOT_DIR="/home/pi/MockBank"
CHATBOT_PID=""
WORKER_PID=""
ENCODER_PID=""
BLUETOOTH_PID=""
LED_PID=""
BROWSER_PID=""

stop_children() {
    trap - INT TERM EXIT
    for child_pid in "$CHATBOT_PID" "$WORKER_PID" "$ENCODER_PID" "$BLUETOOTH_PID" "$LED_PID" "$BROWSER_PID"; do
        if [[ -n "$child_pid" ]] && kill -0 "$child_pid" 2>/dev/null; then
            kill "$child_pid" 2>/dev/null || true
        fi
    done
    for child_pid in "$CHATBOT_PID" "$WORKER_PID" "$ENCODER_PID" "$BLUETOOTH_PID" "$LED_PID" "$BROWSER_PID"; do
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

"$ROOT_DIR/scripts/open_order_browser.sh" &
BROWSER_PID=$!

# Let the Bluetooth connector select the ESP32 before pygame initializes.
for ((attempt = 0; attempt < 60; attempt++)); do
    if wpctl status -n 2>/dev/null | grep -qi 'MockBank Speaker'; then
        echo "[Startup] ESP32 Bluetooth audio is ready."
        break
    fi
    sleep 1
done

cd "$ROOT_DIR/chatbot"
"$ROOT_DIR/.venv/bin/python" -u main.py &
CHATBOT_PID=$!

# The browser wrapper has its own restart loop. Do not let a Chromium exit
# restart every hardware and chatbot process managed by this service.
wait -n "$WORKER_PID" "$CHATBOT_PID" "$ENCODER_PID" "$BLUETOOTH_PID"
exit_code=$?
exit "$exit_code"
