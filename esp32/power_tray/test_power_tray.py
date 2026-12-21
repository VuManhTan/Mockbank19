"""Offline checks for the mock power states and StatusNotifier pixmaps."""

import os
import tempfile
import time
import unittest

import dbus

from power_tray.app import demo_state
from power_tray.history import initialize_history, record_transition
from power_tray.icon import (
    GRAY, GREEN, RED, WHITE, ICON_HEIGHT, ICON_WIDTH,
    make_icon, state_color,
)
from power_tray.model import AlertTransitions, PowerState, parse_power_line
from power_tray.uart_bridge import PowerUdpSource


class PowerTrayTests(unittest.TestCase):
    def test_color_priority_and_lightning_source_states(self):
        cases = (
            ("adapter-100", GREEN),
            ("adapter-85", GREEN),
            ("battery-55", WHITE),
            ("battery-30", WHITE),
            ("battery-15", RED),
            ("battery-5", RED),
            ("disconnected", GRAY),
            (PowerState(20, 10.8, "ADAPTER", True), RED),
            (PowerState(21, 10.8, "ADAPTER", True), GREEN),
        )
        for state_or_case, expected in cases:
            state = demo_state(state_or_case) if isinstance(state_or_case, str) else state_or_case
            with self.subTest(state=state):
                self.assertEqual(state_color(state), expected)
                icon = make_icon(state)
                self.assertIsInstance(icon, dbus.Struct)
                self.assertEqual((int(icon[0]), int(icon[1])), (ICON_WIDTH, ICON_HEIGHT))
                self.assertEqual(len(icon[2]), ICON_WIDTH * ICON_HEIGHT * 4)
                pixels = bytes(icon[2])
                # Battery terminal ends before x=97; rightmost columns remain
                # transparent, confirming percentage text is absent.
                for y in range(ICON_HEIGHT):
                    for x in range(97, ICON_WIDTH):
                        self.assertEqual(pixels[(y * ICON_WIDTH + x) * 4], 0)

    def test_uart_parser_contract_without_opening_uart(self):
        self.assertEqual(parse_power_line("POWER,ADAPTER,12.60,100\n"),
                         PowerState(100, 12.60, "ADAPTER", True))
        self.assertEqual(parse_power_line("POWER,BATTERY,11.40,55"),
                         PowerState(55, 11.40, "BATTERY", True))
        for bad_line in (
            "POWER,BATTERY,11.4", "POWER,UNKNOWN,11.4,20",
            "POWER,BATTERY,nope,20", "POWER,BATTERY,11.4,101",
            "POWER,BATTERY,11.4,20.5", "not power",
        ):
            with self.subTest(line=bad_line), self.assertRaises(ValueError):
                parse_power_line(bad_line)

    def test_udp_bridge_forwards_only_valid_uart_states(self):
        received = []
        # Exercise packet parsing without asking the offline test sandbox to
        # open a UDP socket or touch the real desktop/session.
        source = object.__new__(PowerUdpSource)
        source.on_state = received.append
        source.last_valid_at = None
        source._invalid_reported = False
        self.assertTrue(source.handle_payload(b"POWER,ADAPTER,12.60,100\n"))
        self.assertEqual(received, [PowerState(100, 12.60, "ADAPTER", True)])
        self.assertFalse(source.handle_payload(b"POWER,INVALID,12.6,100"))
        self.assertEqual(len(received), 1)

    def test_udp_bridge_marks_stale_data_disconnected_once(self):
        received = []
        source = object.__new__(PowerUdpSource)
        source.on_state = received.append
        source.last_valid_at = time.monotonic() - 7
        source._check_timeout()
        source._check_timeout()
        self.assertEqual(received, [PowerState(None, None, None, False)])

    def test_adapter_icon_has_a_distinct_bolt_for_normal_and_low_battery(self):
        for percent, voltage in ((85, 12.3), (15, 10.8)):
            adapter = make_icon(PowerState(percent, voltage, "ADAPTER", True))
            battery = make_icon(PowerState(percent, voltage, "BATTERY", True))
            with self.subTest(percent=percent):
                self.assertNotEqual(bytes(adapter[2]), bytes(battery[2]))

    def test_alerts_only_report_level_changes(self):
        alerts = AlertTransitions()
        self.assertIsNone(alerts.update(PowerState(25, 11.5, "BATTERY", True)))
        self.assertEqual(alerts.update(PowerState(19, 10.9, "BATTERY", True)), "low")
        self.assertIsNone(alerts.update(PowerState(18, 10.8, "BATTERY", True)))
        self.assertEqual(alerts.update(PowerState(9, 10.4, "BATTERY", True)), "very-low")
        self.assertEqual(alerts.update(PowerState(4, 10.0, "BATTERY", True)), "critical")
        self.assertIsNone(alerts.update(PowerState(30, 11.6, "BATTERY", True)))

    def test_local_history_schema_and_transition(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "power.db")
            initialize_history(path)
            record_transition(path, "adapter-disconnected", PowerState(55, 11.4, "BATTERY", True))
            import sqlite3
            with sqlite3.connect(path) as connection:
                row = connection.execute(
                    "SELECT event, source, voltage, percent FROM power_events"
                ).fetchone()
            self.assertEqual(row, ("adapter-disconnected", "BATTERY", 11.4, 55))


if __name__ == "__main__":
    unittest.main()
