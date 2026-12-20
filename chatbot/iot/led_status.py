"""Send RGB status events to the local ESP32 UART controller."""

import json
import os
import socket
import uuid


HOST = "127.0.0.1"
PORT = 45454


def set_status(state, source=None):
    payload = json.dumps({
        "state": state,
        "source": source or f"chatbot-{os.getpid()}-{uuid.uuid4().hex[:8]}",
    }).encode("utf-8")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.sendto(payload, (HOST, PORT))
    finally:
        sock.close()

