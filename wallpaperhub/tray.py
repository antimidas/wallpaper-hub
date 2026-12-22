"""System tray integration (optional dependency: pystray).

The tray icon lets the app keep running in the background: closing the
window hides it, and the tray menu can reopen the window, cycle wallpapers
or quit for real.
"""

import threading

from PIL import Image, ImageDraw


def make_icon():
    """Draw the tray icon in code (no external image assets needed)."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([3, 7, 61, 57], radius=10, fill=(37, 99, 235, 255))
    d.ellipse([38, 15, 51, 28], fill=(253, 224, 71, 255))
    d.polygon([(9, 51), (25, 29), (37, 43), (45, 33), (57, 51)],
              fill=(255, 255, 255, 235))
    return img


class TrayIcon:
    """Tray icon that reports clicks via `on_command(name)`.

    Callbacks arrive on pystray's own thread, so implementations must be
    thread-safe (the gallery app marshals them through its queue).
    """

    def __init__(self, on_command):
        import pystray
        self._on_command = on_command
        menu = pystray.Menu(
            pystray.MenuItem("Open Wallpaper Hub",
                             lambda icon, item: self._cmd("show"),
                             default=True),
            pystray.MenuItem("Next wallpaper",
                             lambda icon, item: self._cmd("cycle")),
            pystray.MenuItem("Next wallpaper (each monitor)",
                             lambda icon, item: self._cmd("cycle_mon")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit",
                             lambda icon, item: self._cmd("quit")),
        )
        self._icon = pystray.Icon("WallpaperHub", make_icon(),
                                  "Wallpaper Hub", menu)

    def _cmd(self, name: str):
        self._on_command(name)

    def start(self):
        """Run the tray loop in a background daemon thread."""
        threading.Thread(target=self._icon.run, daemon=True).start()

    def stop(self):
        try:
            self._icon.stop()
        except Exception:
            pass

    def notify(self, title: str, message: str):
        try:
            self._icon.notify(message, title)
        except Exception:
            pass