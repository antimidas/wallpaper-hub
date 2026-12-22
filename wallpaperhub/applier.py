"""Set wallpapers on Windows monitors, including per-monitor wallpapers.

Uses the IDesktopWallpaper COM API (Windows 8+), which allows a different
wallpaper per monitor. Falls back to the classic SystemParametersInfo call
(one wallpaper across all monitors) if COM is unavailable.
"""

import ctypes
from ctypes import POINTER, HRESULT
from ctypes.wintypes import LPCWSTR, UINT, LPWSTR

import comtypes
from comtypes import COMMETHOD, GUID, IUnknown

from . import config, library


class IDesktopWallpaper(IUnknown):
    # Interface + class IDs from shobjidl_core.h / CLSID_DesktopWallpaper.
    _iid_ = GUID("{B92B56A9-8B55-4E14-9A89-0199BBB6F93B}")
    _clsid_ = GUID("{C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD}")
    _methods_ = [
        COMMETHOD([], HRESULT, "SetWallpaper",
                  (["in"], LPCWSTR, "monitorID"),
                  (["in"], LPCWSTR, "wallpaper")),
        COMMETHOD([], HRESULT, "GetWallpaper",
                  (["in"], LPCWSTR, "monitorID"),
                  (["out"], POINTER(LPWSTR), "wallpaper")),
        COMMETHOD([], HRESULT, "GetMonitorDevicePathAt",
                  (["in"], UINT, "monitorIndex"),
                  (["out"], POINTER(LPWSTR), "monitorID")),
        COMMETHOD([], HRESULT, "GetMonitorDevicePathCount",
                  (["out"], POINTER(UINT), "count")),
    ]


def _com_instance():
    return comtypes.CoCreateInstance(IDesktopWallpaper._clsid_,
                                     interface=IDesktopWallpaper)


def get_monitor_ids() -> list:
    """Device paths of every connected monitor (empty list on failure)."""
    try:
        wall = _com_instance()
        count = wall.GetMonitorDevicePathCount()
        return [wall.GetMonitorDevicePathAt(i) for i in range(count)]
    except Exception:
        return []


def get_current_wallpapers() -> dict:
    """Map each monitor's device path to its current wallpaper path (or None)."""
    result = {}
    try:
        wall = _com_instance()
        for i in range(wall.GetMonitorDevicePathCount()):
            mid = wall.GetMonitorDevicePathAt(i)
            try:
                current = wall.GetWallpaper(mid)
            except Exception:
                current = None
            result[mid] = current or None
    except Exception:
        pass
    return result


def _spi_set(path: str) -> None:
    """Classic fallback: one wallpaper stretched across all monitors."""
    user32 = ctypes.windll.user32
    SPI_SETDESKWALLPAPER = 20
    SPIF_UPDATEINIFILE = 0x01
    SPIF_SENDCHANGE = 0x02
    user32.SystemParametersInfoW(
        SPI_SETDESKWALLPAPER, 0, path, SPIF_UPDATEINIFILE | SPIF_SENDCHANGE)


def set_wallpaper(path, monitor_ids=None) -> None:
    """Set `path` as wallpaper.

    monitor_ids: list of monitor device paths, or None for "all monitors".
    When explicit monitors are requested and the COM API fails, the error is
    re-raised instead of silently falling back — a wrong-target fallback
    would look like "it set the wallpaper on every screen".
    """
    path = str(path)
    ids = get_monitor_ids() if monitor_ids is None else list(monitor_ids)
    try:
        wall = _com_instance()
        if ids:
            for mid in ids:
                wall.SetWallpaper(mid, path)
        else:
            _spi_set(path)
    except Exception as exc:
        if ids:
            raise RuntimeError(
                f"Could not apply wallpaper to the selected monitor: {exc}"
            ) from exc
        # COM unavailable — fall back to the classic all-monitors method.
        _spi_set(path)


def _advance(pool: list, current_name):
    """Next wallpaper after `current_name` in the pool (wraps around)."""
    if not pool:
        return None
    names = [p.name for p in pool]
    try:
        idx = names.index(current_name)
    except ValueError:
        idx = -1  # unknown/removed/first-time → start from the newest
    return pool[(idx + 1) % len(pool)]


def cycle_all() -> object:
    """Advance the shared wallpaper and apply it to every monitor."""
    state = config.load_state()
    pool = library.list_wallpapers()
    if not pool:
        raise RuntimeError("No wallpapers stored yet — fetch some first.")
    nxt = _advance(pool, state.get("current"))
    state["current"] = nxt.name
    config.save_state(state)
    set_wallpaper(nxt)
    return nxt


def cycle_per_monitor() -> dict:
    """Advance each monitor independently and apply its own next wallpaper."""
    state = config.load_state()
    pool = library.list_wallpapers()
    if not pool:
        raise RuntimeError("No wallpapers stored yet — fetch some first.")
    ids = get_monitor_ids()
    if not ids:
        ids = ["__all__"]
    current = state.setdefault("monitor_current", {})
    results = {}
    for mid in ids:
        nxt = _advance(pool, current.get(mid))
        current[mid] = nxt.name
        set_wallpaper(nxt, monitor_ids=None if mid == "__all__" else [mid])
        results[mid] = nxt
    state["monitor_current"] = current
    config.save_state(state)
    return results