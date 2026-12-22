"""Install/remove the right-click desktop context menu entries (HKCU)."""

import sys
import winreg
from pathlib import Path

_BASE = r"Software\Classes\Directory\Background\shell\WallpaperHub"

# key name -> (menu label, CLI args)
_ITEMS = [
    ("NextAll", ("Next wallpaper", "--cycle")),
    ("NextPerMonitor", ("Next wallpaper (each monitor)", "--cycle-monitors")),
    ("OpenApp", ("Open Wallpaper Hub", "")),
]


def _command_line() -> str:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    if pythonw.exists():
        exe = pythonw
    script = Path(__file__).resolve().parent.parent / "app.py"
    return f'"{exe}" "{script}"'


def install() -> None:
    base_cmd = _command_line()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _BASE) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "Wallpaper Hub")
    for name, (label, args) in _ITEMS:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{_BASE}\{name}") as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, label)
            command = base_cmd + (f" {args}" if args else "")
            winreg.SetValueEx(key, "Command", 0, winreg.REG_SZ, command)


def uninstall() -> None:
    for name, _ in _ITEMS:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{_BASE}\{name}")
        except FileNotFoundError:
            pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _BASE)
    except FileNotFoundError:
        pass