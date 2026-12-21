"""Power state and future UART decoding, kept separate from the UI."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PowerState:
    percent: int | None
    voltage: float | None
    source: str | None
    connected: bool

    def __post_init__(self):
        if not self.connected:
            return
        if self.percent is None or not 0 <= self.percent <= 100:
            raise ValueError("connected power state needs a percentage from 0 to 100")
        if self.voltage is None or self.voltage < 0:
            raise ValueError("connected power state needs a non-negative voltage")
        if self.source not in ("ADAPTER", "BATTERY"):
            raise ValueError("source must be ADAPTER or BATTERY")


DEFAULT_STATE = PowerState(85, 12.30, "ADAPTER", True)


def parse_power_line(line: str) -> PowerState:
    """Validate an ESP32 POWER line without opening or claiming a UART."""
    fields = line.strip().split(",")
    if len(fields) != 4 or fields[0] != "POWER":
        raise ValueError("expected POWER,<source>,<voltage>,<percent>")
    source = fields[1]
    if source not in ("ADAPTER", "BATTERY"):
        raise ValueError("source must be ADAPTER or BATTERY")
    try:
        voltage = float(fields[2])
        percent_value = float(fields[3])
    except ValueError as error:
        raise ValueError("voltage and percentage must be numeric") from error
    if not voltage >= 0:
        raise ValueError("voltage must be non-negative")
    if not percent_value.is_integer() or not 0 <= percent_value <= 100:
        raise ValueError("percentage must be an integer from 0 to 100")
    return PowerState(int(percent_value), voltage, source, True)


def alert_level(state: PowerState) -> str:
    if not state.connected:
        return "disconnected"
    if state.percent < 5:
        return "critical"
    if state.percent < 10:
        return "very-low"
    if state.percent < 20:
        return "low"
    return "normal"


class AlertTransitions:
    """Reports only alert-level transitions, preventing repeat spam."""

    def __init__(self):
        self._last_level = None

    def update(self, state: PowerState):
        current = alert_level(state)
        changed = current != self._last_level
        self._last_level = current
        return current if changed and current != "normal" else None
