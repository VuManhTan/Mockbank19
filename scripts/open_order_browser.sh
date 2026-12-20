#!/usr/bin/env bash
set -u

ORDER_URL="https://loathongbaochuyenkhoan-aaab1.web.app/integrated_order_chatbot/"
BROWSER="/usr/bin/chromium"
PROFILE="/home/pi/.config/chromium-mockbank-order"

while true; do
    if [[ -S "${XDG_RUNTIME_DIR:-/run/user/1000}/${WAYLAND_DISPLAY:-wayland-0}" ]]; then
        "$BROWSER" \
            --ozone-platform=wayland \
            --app="$ORDER_URL" \
            --start-maximized \
            --no-first-run \
            --no-default-browser-check \
            --disable-infobars \
            --disable-session-crashed-bubble \
            --user-data-dir="$PROFILE"
    elif [[ -S /tmp/.X11-unix/X0 ]]; then
        "$BROWSER" \
            --ozone-platform=x11 \
            --app="$ORDER_URL" \
            --start-maximized \
            --no-first-run \
            --no-default-browser-check \
            --disable-infobars \
            --disable-session-crashed-bubble \
            --user-data-dir="$PROFILE"
    else
        sleep 3
        continue
    fi

    sleep 5
done
