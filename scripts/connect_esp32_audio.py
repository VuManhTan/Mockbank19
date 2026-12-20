#!/usr/bin/env python3
"""Reconnect to the ESP32 A2DP speaker and select it as the default sink."""

import re
import subprocess
import time


DEVICE_NAME = "MockBank Speaker"
RETRY_SECONDS = 10


def run(*args, timeout=20):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        return result.returncode, result.stdout.strip(), result.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, "", str(error)


def find_device():
    _, devices, _ = run("bluetoothctl", "devices")
    for line in devices.splitlines():
        match = re.match(r"Device\s+([0-9A-Fa-f:]{17})\s+(.+)$", line)
        if match and match.group(2).strip().lower() == DEVICE_NAME.lower():
            return match.group(1)

    # The ESP32 may be unpaired on first boot, so scan before retrying.
    run("bluetoothctl", "--timeout", "10", "scan", "on", timeout=15)
    _, devices, _ = run("bluetoothctl", "devices")
    for line in devices.splitlines():
        match = re.match(r"Device\s+([0-9A-Fa-f:]{17})\s+(.+)$", line)
        if match and match.group(2).strip().lower() == DEVICE_NAME.lower():
            return match.group(1)
    return None


def set_default_sink():
    _, status, _ = run("wpctl", "status", "-n")
    in_sinks = False
    for line in status.splitlines():
        if "Sinks:" in line:
            in_sinks = True
            continue
        if in_sinks and "Sources:" in line:
            break
        if not in_sinks:
            continue
        match = re.match(r"\s*\*?\s*(\d+)\.\s+(.+)$", line)
        if match and (
            DEVICE_NAME.lower() in match.group(2).lower()
            or "bluez_output" in match.group(2).lower()
        ):
            code, _, error = run("wpctl", "set-default", match.group(1))
            if code == 0:
                print(f"[Bluetooth] Đã chọn {DEVICE_NAME} làm đầu ra âm thanh.", flush=True)
                return True
            print(f"[Bluetooth] Không chọn được loa: {error}", flush=True)
            return False
    return False


def is_connected(address):
    _, info, _ = run("bluetoothctl", "info", address)
    return bool(re.search(r"Connected:\s+yes", info, re.IGNORECASE))


def main():
    print(f"[Bluetooth] Đang tự kết nối loa {DEVICE_NAME}.", flush=True)
    run("bluetoothctl", "power", "on")
    run("bluetoothctl", "agent", "NoInputNoOutput")
    run("bluetoothctl", "default-agent")
    last_message = None

    while True:
        address = find_device()
        if address:
            if not is_connected(address):
                run("bluetoothctl", "pair", address, timeout=30)
                run("bluetoothctl", "trust", address)
                run("bluetoothctl", "connect", address, timeout=30)
            if is_connected(address) and set_default_sink():
                last_message = None
                time.sleep(RETRY_SECONDS)
                continue
            message = "chưa kết nối được loa hoặc đầu ra chưa xuất hiện trong wpctl"
        else:
            message = f"chưa tìm thấy {DEVICE_NAME}; sẽ quét và thử lại"

        if message != last_message:
            print(f"[Bluetooth] {message}", flush=True)
            last_message = message
        time.sleep(RETRY_SECONDS)


if __name__ == "__main__":
    main()
