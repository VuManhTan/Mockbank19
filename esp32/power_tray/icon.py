"""High-resolution StatusNotifier pixmap rendering."""

import dbus
import cairo

from .model import PowerState


# Battery-only tray icon. Increase width while keeping the same source height;
# at a 32 px panel icon height, the item renders about 52 px wide.
ICON_WIDTH = 104
ICON_HEIGHT = 64

GREEN = (43, 205, 115)
WHITE = (245, 247, 250)
RED = (239, 63, 72)
GRAY = (139, 148, 160)
CUTOUT = (20, 24, 31)
BORDER_GRAY = (112, 121, 132)


def state_color(state: PowerState):
    if not state.connected:
        return GRAY
    if state.percent <= 20:
        return RED
    if state.source == "ADAPTER":
        return GREEN
    return WHITE


def _rgb(color):
    return tuple(channel / 255.0 for channel in color)


def make_icon(state: PowerState):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, ICON_WIDTH, ICON_HEIGHT)
    context = cairo.Context(surface)
    context.set_operator(cairo.OPERATOR_CLEAR)
    context.paint()
    context.set_operator(cairo.OPERATOR_OVER)
    color = state_color(state)
    context.set_source_rgb(*_rgb(color))

    # Battery body with rounded corners and a thick terminal. At the tray's
    # configured 32 px height the battery remains about 23 px tall.
    x, y, body_w, body_h = 8, 6, 80, 52
    radius = 5
    context.new_path()
    context.arc(x + body_w - radius, y + radius, radius, -1.5708, 0)
    context.arc(x + body_w - radius, y + body_h - radius, radius, 0, 1.5708)
    context.arc(x + radius, y + body_h - radius, radius, 1.5708, 3.1416)
    context.arc(x + radius, y + radius, radius, 3.1416, 4.7124)
    context.close_path()
    context.set_line_width(4)
    context.set_source_rgb(*_rgb(BORDER_GRAY))
    context.stroke()
    context.set_source_rgb(*_rgb(color))
    context.rectangle(x + body_w + 2, y + 11, 7, 12)
    context.fill()

    if state.connected:
        percent = state.percent
        # Inset fill leaves enough outline to remain clear at tray scale.
        fill_width = round((body_w - 12) * percent / 100)
        if fill_width:
            context.rectangle(x + 6, y + 6, fill_width, body_h - 12)
            context.fill()
            # Capacity dividers sit to either side of the charging bolt's
            # center lane, so none of them crosses the bolt.
            context.set_source_rgb(*_rgb(CUTOUT))
            fill_right = x + 6 + fill_width
            for stripe_x in (x + 18, x + 31, x + 49, x + 62):
                if stripe_x + 2 <= fill_right:
                    context.rectangle(stripe_x, y + 14, 2, body_h - 28)
                    context.fill()
    if state.connected and state.source == "ADAPTER":
        # A dark cut-out keeps the bolt visible while respecting the selected
        # battery color, including the red low-battery state.
        context.set_source_rgb(*_rgb(CUTOUT))
        bolt = [(47, 22), (42, 31), (47, 31), (44, 40), (54, 29), (49, 29)]
        context.move_to(*bolt[0])
        for point in bolt[1:]:
            context.line_to(*point)
        context.close_path()
        context.fill()

    surface.flush()
    raw = surface.get_data()
    # SNI IconPixmap uses 32-bit ARGB bytes. Cairo stores native-endian
    # premultiplied ARGB; on Raspberry Pi's little-endian ARM this is BGRA.
    argb = bytearray(ICON_WIDTH * ICON_HEIGHT * 4)
    for index in range(0, len(raw), 4):
        blue, green, red, alpha = raw[index:index + 4]
        argb[index:index + 4] = bytes((alpha, red, green, blue))

    return dbus.Struct((
        dbus.Int32(ICON_WIDTH),
        dbus.Int32(ICON_HEIGHT),
        dbus.ByteArray(bytes(argb)),
    ), signature="iiay")
