"""Compact GTK3 popup for the tray item."""

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk

from .icon import state_color


CSS = b"""
window#power-popup { background: #11151d; color: #f4f7fb; }
box.card { background: #191f29; border: 1px solid #303948; border-radius: 16px; }
label.title { color: #f5f7fa; font-size: 17px; font-weight: 800; letter-spacing: 1px; }
label.percent { color: #f5f7fa; font-size: 34px; font-weight: 800; }
label.detail { color: #c4ccd7; font-size: 13px; }
label.value { color: #f5f7fa; font-size: 13px; font-weight: 700; }
button.close { color: #dce2ea; background: #262e3a; border: 0; border-radius: 14px; padding: 3px 9px; }
"""


class PowerPopup(Gtk.Window):
    def __init__(self):
        # An SNI has no parent surface for a Wayland xdg_popup. Use a compact,
        # undecorated toplevel so it can open reliably from a D-Bus activation.
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_name("power-popup")
        self.set_title("MOCKBANK POWER")
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_default_size(326, 250)
        self.set_border_width(12)
        self.connect("key-press-event", self._on_key)
        # A window-manager close must hide the popup, not destroy the GTK
        # object. The tray can then show the same window on the next click.
        self.connect("delete-event", self._on_delete)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.get_style_context().add_class("card")
        card.set_border_width(16)
        self.add(card)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="MOCKBANK POWER", xalign=0)
        title.get_style_context().add_class("title")
        top.pack_start(title, True, True, 0)
        close = Gtk.Button(label="×")
        close.get_style_context().add_class("close")
        close.connect("clicked", lambda *_: self.hide())
        top.pack_end(close, False, False, 0)
        card.pack_start(top, False, False, 0)

        self.summary = Gtk.Label(xalign=0)
        self.summary.get_style_context().add_class("percent")
        card.pack_start(self.summary, False, False, 0)

        self.rows = {}
        for key, label in (
            ("voltage", "VOLTAGE"),
            ("source", "POWER SOURCE"),
            ("connection", "ESP32"),
            ("status", "SYSTEM STATUS"),
        ):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            name = Gtk.Label(label=label, xalign=0)
            name.get_style_context().add_class("detail")
            value = Gtk.Label(xalign=1)
            value.get_style_context().add_class("value")
            row.pack_start(name, True, True, 0)
            row.pack_end(value, False, False, 0)
            card.pack_start(row, False, False, 0)
            self.rows[key] = value
        self.update_state(None)

    def update_state(self, state):
        if state is None or not state.connected:
            self.summary.set_text("--")
            self.summary.set_markup('<span foreground="#8b94a0">--</span>')
            self.rows["voltage"].set_text("--")
            self.rows["source"].set_text("UNKNOWN")
            self.rows["connection"].set_text("DISCONNECTED")
            self.rows["status"].set_text("Waiting for ESP32")
            return

        color = "#%02x%02x%02x" % state_color(state)
        self.summary.set_markup(f'<span foreground="{color}">{state.percent}%</span>')
        self.rows["voltage"].set_text(f"{state.voltage:.2f} V")
        self.rows["source"].set_text(state.source)
        self.rows["connection"].set_text("CONNECTED")
        if state.percent < 5:
            status = "CRITICAL BATTERY"
        elif state.percent < 10:
            status = "VERY LOW BATTERY"
        elif state.percent < 20:
            status = "LOW BATTERY"
        else:
            status = "Power stable"
        self.rows["status"].set_text(status)

    def show_state(self, state):
        self.update_state(state)
        self.show_all()
        self.present()

    def _on_key(self, _widget, event):
        if event.keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def _on_delete(self, _widget, _event):
        self.hide()
        return True
