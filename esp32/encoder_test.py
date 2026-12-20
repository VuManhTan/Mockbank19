#!/usr/bin/env python3
"""Apply ESP32 encoder volume/mute events to the Raspberry Pi audio sink."""

import re
import socket
import subprocess
import time


HOST = "127.0.0.1"
PORT = 45455
VOLUME_STEP = 0.05


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, check=False)


def get_volume():
    result = run("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@")
    match = re.search(r"Volume:\s*([0-9.]+)", result.stdout)
    return float(match.group(1)) if result.returncode == 0 and match else None


def change_volume(delta):
    current = get_volume()
    if current is None:
        print("[ENCODER] Không đọc được âm lượng từ wpctl.", flush=True)
        return
    value = max(0.0, min(1.0, current + delta))
    result = run("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{value:.2f}")
    if result.returncode == 0:
        print(f"[ENCODER] Âm lượng: {round(value * 100)}%", flush=True)
    else:
        print(f"[ENCODER] Lỗi chỉnh âm lượng: {result.stderr.strip()}", flush=True)


def toggle_mute():
    result = run("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle")
    if result.returncode == 0:
        print("[ENCODER] Đã đổi trạng thái mute.", flush=True)
    else:
        print(f"[ENCODER] Lỗi mute: {result.stderr.strip()}", flush=True)


def main():
    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listener.bind((HOST, PORT))
    listener.settimeout(1)
    print(f"[ENCODER] Đang chờ sự kiện encoder trên UDP {PORT}.", flush=True)
    try:
        while True:
            try:
                command, _ = listener.recvfrom(128)
            except socket.timeout:
                continue
            command = command.decode("ascii", errors="ignore").strip()
            if command == "VOL,+":
                change_volume(VOLUME_STEP)
            elif command == "VOL,-":
                change_volume(-VOLUME_STEP)
            elif command == "MUTE":
                toggle_mute()
    except KeyboardInterrupt:
        pass
    finally:
        listener.close()


if __name__ == "__main__":
    main()
