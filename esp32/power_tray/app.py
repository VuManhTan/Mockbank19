"""Standalone D-Bus StatusNotifierItem and GTK popup."""

import argparse

import dbus
import dbus.service
import gi
gi.require_version("Gtk", "3.0")
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import Gtk

from .icon import make_icon
from .model import DEFAULT_STATE, PowerState
from .popup import PowerPopup
from .uart_bridge import POWER_UDP_HOST, POWER_UDP_PORT, PowerUdpSource


BUS_NAME = "org.mockbank.PowerTray"
OBJECT_PATH = "/StatusNotifierItem"
WATCHER_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
SNI_INTERFACE = "org.kde.StatusNotifierItem"


class PowerTrayItem(dbus.service.Object):
    def __init__(self, bus, bus_name, state, popup):
        self.state = state
        self.popup = popup
        self.bus_name = bus_name
        super().__init__(bus, OBJECT_PATH)

    def tooltip_text(self):
        if not self.state.connected:
            return "ESP32: DISCONNECTED"
        return (
            f"Battery: {self.state.percent}%\n"
            f"Voltage: {self.state.voltage:.2f}V\n"
            f"Power source: {self.state.source}\n"
            "ESP32: CONNECTED"
        )

    def get_properties(self):
        icon = make_icon(self.state)
        icon_array = dbus.Array([icon], signature="(iiay)")
        tooltip_icon = dbus.Array([icon], signature="(iiay)")
        return {
            "Category": dbus.String("Hardware"),
            "Id": dbus.String("MockBankPower"),
            "Title": dbus.String("MOCKBANK POWER"),
            "Status": dbus.String("Active"),
            "WindowId": dbus.UInt32(0),
            "IconName": dbus.String(""),
            "IconPixmap": icon_array,
            "OverlayIconName": dbus.String(""),
            "OverlayIconPixmap": dbus.Array([], signature="(iiay)"),
            "AttentionIconName": dbus.String(""),
            "AttentionIconPixmap": dbus.Array([], signature="(iiay)"),
            "AttentionMovieName": dbus.String(""),
            "ToolTip": dbus.Struct((
                dbus.String(""),
                tooltip_icon,
                dbus.String("MOCKBANK POWER"),
                dbus.String(self.tooltip_text()),
            ), signature="sa(iiay)ss"),
            "ItemIsMenu": dbus.Boolean(False),
            "Menu": dbus.ObjectPath("/"),
        }

    @dbus.service.method(
        "org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v"
    )
    def Get(self, interface, property_name):
        if interface != SNI_INTERFACE:
            raise dbus.exceptions.DBusException("Unknown interface")
        try:
            return self.get_properties()[property_name]
        except KeyError as error:
            raise dbus.exceptions.DBusException("Unknown property") from error

    @dbus.service.method(
        "org.freedesktop.DBus.Properties", in_signature="s", out_signature="a{sv}"
    )
    def GetAll(self, interface):
        if interface != SNI_INTERFACE:
            return dbus.Dictionary({}, signature="sv")
        return dbus.Dictionary(self.get_properties(), signature="sv")

    @dbus.service.method(SNI_INTERFACE, in_signature="ii", out_signature="")
    def Activate(self, _x, _y):
        self.popup.show_state(self.state)

    @dbus.service.method(SNI_INTERFACE, in_signature="ii", out_signature="")
    def SecondaryActivate(self, x, y):
        self.Activate(x, y)

    @dbus.service.method(SNI_INTERFACE, in_signature="ii", out_signature="")
    def ContextMenu(self, _x, _y):
        self.popup.show_state(self.state)

    @dbus.service.method(SNI_INTERFACE, in_signature="is", out_signature="")
    def Scroll(self, _delta, _orientation):
        pass

    @dbus.service.signal(SNI_INTERFACE, signature="")
    def NewIcon(self):
        pass

    @dbus.service.signal(SNI_INTERFACE, signature="")
    def NewToolTip(self):
        pass

    @dbus.service.signal(SNI_INTERFACE, signature="")
    def NewStatus(self, _status):
        pass

    def set_state(self, state):
        self.state = state
        self.popup.update_state(state)
        self.NewIcon()
        self.NewToolTip()
        self.NewStatus("Active")


def demo_state(name):
    values = {
        "adapter-100": PowerState(100, 12.60, "ADAPTER", True),
        "adapter-85": DEFAULT_STATE,
        "battery-55": PowerState(55, 11.40, "BATTERY", True),
        "battery-30": PowerState(30, 11.10, "BATTERY", True),
        "battery-15": PowerState(15, 10.80, "BATTERY", True),
        "battery-5": PowerState(5, 10.20, "BATTERY", True),
        "disconnected": PowerState(None, None, None, False),
    }
    return values[name]


def main():
    parser = argparse.ArgumentParser(description="MockBank power tray demo")
    parser.add_argument(
        "--demo-case",
        choices=("adapter-100", "adapter-85", "battery-55", "battery-30",
                 "battery-15", "battery-5", "disconnected"),
        default=None,
        help="select a simulated power state for visual checks",
    )
    arguments = parser.parse_args()

    DBusGMainLoop(set_as_default=True)
    Gtk.init_check()
    bus = dbus.SessionBus()
    bus_name = dbus.service.BusName(BUS_NAME, bus=bus, do_not_queue=True)
    state = demo_state(arguments.demo_case) if arguments.demo_case else PowerState(None, None, None, False)
    popup = PowerPopup()
    item = PowerTrayItem(bus, bus_name, state, popup)
    power_source = None
    if arguments.demo_case is None:
        power_source = PowerUdpSource(item.set_state)

    watcher = bus.get_object(WATCHER_NAME, WATCHER_PATH)
    dbus.Interface(watcher, "org.kde.StatusNotifierWatcher").RegisterStatusNotifierItem(
        OBJECT_PATH
    )

    print("MOCKBANK POWER tray registered", flush=True)
    if arguments.demo_case:
        print(f"Demo case: {arguments.demo_case}", flush=True)
    else:
        print(
            f"Waiting for POWER data from existing UART owner at "
            f"udp://{POWER_UDP_HOST}:{POWER_UDP_PORT}", flush=True
        )
        print("UART: not opened by this tray process", flush=True)
    print("Press Ctrl+C to stop", flush=True)
    try:
        Gtk.main()
    except KeyboardInterrupt:
        pass
    finally:
        if power_source is not None:
            power_source.close()
        popup.destroy()
        del item
        del bus_name


if __name__ == "__main__":
    main()
