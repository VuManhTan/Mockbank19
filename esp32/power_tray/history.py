"""Local event history schema for later UART-backed transition recording."""

import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS power_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    event TEXT NOT NULL,
    source TEXT NOT NULL,
    voltage REAL,
    percent INTEGER
);
CREATE INDEX IF NOT EXISTS power_events_time_idx
    ON power_events (occurred_at DESC);
"""


def initialize_history(path):
    """Create the local schema. No database is opened by the mock UI yet."""
    with sqlite3.connect(path) as connection:
        connection.executescript(SCHEMA)


def record_transition(path, event, state):
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO power_events(event, source, voltage, percent) "
            "VALUES (?, ?, ?, ?)",
            (
                event,
                state.source if state.connected else "DISCONNECTED",
                state.voltage,
                state.percent,
            ),
        )
