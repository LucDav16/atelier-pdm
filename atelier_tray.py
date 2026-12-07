"""
Atelier PDM - the system-tray icon (atelier_tray.py)
====================================================
Keeps Atelier running in the background: when background mode is on, closing
the window hides it instead of quitting, and this tray icon appears. The bridge
(the SolidCraft plugin's request loop) keeps answering while the window is
hidden.

Uses pystray + Pillow when they are installed; when they are not, background
mode still works (the window is hidden, no tray icon - reopen with the Start
menu shortcut or the plugin's Atelier button). Never raises: the tray is a
convenience, not a requirement.
"""
import os
import sys


def _icon_image():
    """The app's own icon, as a Pillow image for the tray."""
    try:
        from PIL import Image
        here = sys._MEIPASS if getattr(sys, "frozen", False) else os.path.dirname(__file__)
        for ico in (os.path.join(here, "icons", "atelier.ico"), os.path.join(here, "atelier.ico")):
            if os.path.exists(ico):
                im = Image.open(ico)
                return im.convert("RGBA").resize((32, 32), Image.LANCZOS)
        return None
    except Exception:                                               # noqa: BLE001
        return None


def install(root, on_open, on_exit):
    """Show the tray icon. Returns the icon (or None when unavailable).
    on_open / on_exit run on the Tk thread via root.after."""
    try:
        import pystray
        img = _icon_image()
        if img is None:
            return None
        menu = pystray.Menu(
            pystray.MenuItem("Open Atelier", lambda: root.after(0, on_open), default=True),
            pystray.MenuItem("Exit Atelier", lambda: root.after(0, on_exit)),
        )
        icon = pystray.Icon("atelier-pdm", img, "Atelier PDM - running in the background", menu)
        icon.run_detached()
        return icon
    except Exception:                                               # noqa: BLE001
        return None


def stop(icon):
    """Remove the tray icon (best effort)."""
    try:
        if icon is not None:
            icon.stop()
    except Exception:                                               # noqa: BLE001
        pass
