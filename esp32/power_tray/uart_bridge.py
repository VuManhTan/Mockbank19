"""Receive POWER lines relayed by the existing single UART owner."""

import socket
import time

from gi.repository import GLib

from .model import PowerState, parse_power_line


POWER_UDP_HOST = "127.0.0.1"
POWER_UDP_PORT = 45456
UART_TIMEOUT_SECONDS = 6.0


class PowerUdpSource:
    """Local UDP input; this module never opens or reads a serial device."""

    def __init__(self, on_state, host=POWER_UDP_HOST, port=POWER_UDP_PORT):
        self.on_state = on_state
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind((host, port))
        self.socket.setblocking(False)
        self.last_valid_at = None
        self._invalid_reported = False
        self._watch_id = GLib.io_add_watch(
            self.socket.fileno(), GLib.IO_IN, self._readable
        )
        self._timeout_id = GLib.timeout_add(500, self._check_timeout)

    @property
    def address(self):
        return self.socket.getsockname()

    def handle_payload(self, payload):
        try:
            line = payload.decode("ascii", errors="strict")
            state = parse_power_line(line)
        except (UnicodeDecodeError, ValueError) as error:
            if not self._invalid_reported:
                print(f"[POWER] Ignoring invalid UART frame: {error}", flush=True)
                self._invalid_reported = True
            return False

        self._invalid_reported = False
        self.last_valid_at = time.monotonic()
        self.on_state(state)
        return True

    def _readable(self, _fd, condition):
        if condition & (GLib.IO_ERR | GLib.IO_HUP | GLib.IO_NVAL):
            return True
        while True:
            try:
                payload, _sender = self.socket.recvfrom(512)
            except BlockingIOError:
                break
            except OSError as error:
                print(f"[POWER] UDP receive error: {error}", flush=True)
                break
            self.handle_payload(payload)
        return True

    def _check_timeout(self):
        if self.last_valid_at is not None and (
            time.monotonic() - self.last_valid_at > UART_TIMEOUT_SECONDS
        ):
            self.last_valid_at = None
            self.on_state(PowerState(None, None, None, False))
        return True

    def close(self):
        if self._watch_id:
            GLib.source_remove(self._watch_id)
            self._watch_id = None
        if self._timeout_id:
            GLib.source_remove(self._timeout_id)
            self._timeout_id = None
        self.socket.close()
