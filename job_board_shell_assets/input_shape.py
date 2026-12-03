"""Standalone X11 input region. Never change the visible/bounding shape."""
import sys


def open_shape(platform):
    if platform != 'xcb' or not sys.platform.startswith('linux'):
        return None
    try:
        from Xlib import display, error
    except ImportError:
        return None
    try:
        d = display.Display()
        if d.has_extension('SHAPE') and not d.has_extension('XWAYLAND'):
            version = d.shape_query_version()
            if (version.major_version, version.minor_version) >= (1, 1):
                return d
        d.close()
    except (OSError, error.DisplayError, error.XError):
        pass
    return None


def set_header(display, xid, height):
    """None restores normal input; zero leaves no interactive header."""
    # Mutter may destroy/recreate its frame between query_tree and Shape.
    # Keep the parent check and both writes atomic on our X connection.
    display.grab_server()
    try:
        _set_header_locked(display, xid, height)
    finally:
        display.ungrab_server()
        display.sync()


def _set_header_locked(display, xid, height):
    from Xlib import X
    from Xlib.ext import shape
    window = display.create_resource_object('window', xid)
    # Reparenting WMs (notably Mutter) otherwise catch events in their
    # rectangular decoration frame even when the client's input has a hole.
    # Only touch the direct, dedicated frame of this client, never the root
    # or a window shared with another client.
    tree = window.query_tree()
    frame = tree.parent
    if frame != tree.root and frame.query_tree().children == [window]:
        if height is not None:
            frame.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted, 0, 0,
                                   [(0, 0, 32767, min(65535, window.get_geometry().y + height))] if height else [])
        else:
            frame.shape_mask(shape.SO.Set, shape.SK.Input, 0, 0, X.NONE)
    if height is not None:
        # Oversize width is clipped by X to the current native window width.
        window.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted,
                                0, 0, [(0, 0, 65535, height)] if height else [])
    else:
        window.shape_mask(shape.SO.Set, shape.SK.Input, 0, 0, X.NONE)
