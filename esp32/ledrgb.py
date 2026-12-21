#!/usr/bin/env python3
"""ESP32 RGB status controller. Receives local UDP events and owns the UART."""

import fcntl
import json
import os
import socket
import sys
import time

try:
    import serial
except ModuleNotFoundError:
    # Debian's pyserial package is installed for the system interpreter.
    sys.path.append("/usr/lib/python3/dist-packages")
    import serial


PORT = os.getenv("ESP32_UART_PORT", "/dev/ttyAMA5")
BAUD = 115200
STATUS_HOST = "127.0.0.1"
STATUS_PORT = 45454
ENCODER_HOST = "127.0.0.1"
ENCODER_PORT = 45455
POWER_HOST = "127.0.0.1"
POWER_PORT = 45456
LOCK_PATH = "/tmp/mockbank-rgb-controller.lock"

COLORS = {
    "ready": (0, 255, 0),       # waiting for the wake word
    "transaction": (0, 0, 255), # transaction notification playback
    "chatbot": (255, 0, 128),   # chatbot conversation or speech
    "error": (255, 0, 0),       # startup, Bluetooth, or runtime error
}


def serve():
    try:
        lock_file = open(LOCK_PATH, "w")
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("[LED] RGB controller is already running.", flush=True)
        return

    uart = None
    power_publisher = None
    try:
        listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        listener.bind((STATUS_HOST, STATUS_PORT))
        listener.settimeout(0.5)
        power_publisher = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        uart = serial.Serial(PORT, BAUD, timeout=0.15, write_timeout=1)
        time.sleep(2)
        uart.reset_input_buffer()
        active = {}
        current_color = None
        error_latched = False
        bluetooth_ready = False
        wake_listening = False
        conversation_active = False

        def route_uart_line(raw_line):
            command = raw_line.decode("ascii", errors="replace").strip()
            if command.startswith("POWER,"):
                # Forward telemetry to the tray over loopback. This process
                # remains the only owner/reader of the serial device.
                power_publisher.sendto(
                    command.encode("ascii"), (POWER_HOST, POWER_PORT)
                )
            elif command in ("VOL,+", "VOL,-", "MUTE"):
                listener.sendto(command.encode("ascii"), (ENCODER_HOST, ENCODER_PORT))

        def update_led():
            nonlocal current_color
            if error_latched or not bluetooth_ready:
                color = COLORS["error"]
            elif "transaction" in active.values():
                color = COLORS["transaction"]
            elif "chatbot" in active.values():
                color = COLORS["chatbot"]
            elif conversation_active:
                color = COLORS["chatbot"]
            elif wake_listening:
                color = COLORS["ready"]
            else:
                color = COLORS["error"]
            if color == current_color:
                return
            uart.write(f"LED,{color[0]},{color[1]},{color[2]}\n".encode("ascii"))
            uart.flush()
            # Consume the acknowledgement while preserving any POWER frame
            # that may have arrived alongside it.
            response = uart.readline()
            if response:
                route_uart_line(response)
            current_color = color
            print(f"[LED] RGB={color}", flush=True)

        print(f"[LED] UART controller listening on {STATUS_PORT}.", flush=True)
        update_led()

        while True:
            while uart.in_waiting:
                route_uart_line(uart.readline())
            try:
                packet, _ = listener.recvfrom(2048)
            except socket.timeout:
                continue
            try:
                event = json.loads(packet.decode("utf-8"))
                state = event.get("state")
                source = event.get("source", "default")
                if state in ("transaction", "chatbot"):
                    # A new successful playback is a recovery signal. Clear a
                    # previously latched error so its activity color can show.
                    error_latched = False
                    active[source] = state
                elif state == "bluetooth-ready":
                    bluetooth_ready = True
                    print("[LED] Bluetooth speaker ready.", flush=True)
                elif state == "bluetooth-lost":
                    bluetooth_ready = False
                    active.clear()
                    print("[LED] Bluetooth speaker disconnected.", flush=True)
                elif state == "active":
                    error_latched = False
                    wake_listening = False
                    conversation_active = True
                elif state == "end":
                    active.pop(source, None)
                elif state == "error":
                    error_latched = True
                    active.clear()
                    print(f"[LED] Error reported by {source}", flush=True)
                elif state == "ready":
                    error_latched = False
                    wake_listening = True
                    conversation_active = False
                else:
                    continue
                update_led()
            except (UnicodeDecodeError, json.JSONDecodeError, OSError, serial.SerialException) as error:
                print(f"[LED] Event/serial error: {error}", flush=True)
                error_latched = True
                try:
                    update_led()
                except Exception:
                    pass
    except serial.SerialException as error:
        print(f"[LED] Cannot open ESP32 UART {PORT}: {error}", file=sys.stderr, flush=True)
    finally:
        if uart is not None and uart.is_open:
            uart.close()
        if power_publisher is not None:
            power_publisher.close()
        try:
            lock_file.close()
        except UnboundLocalError:
            pass


if __name__ == "__main__":
    serve()
