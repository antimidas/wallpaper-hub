"""Single-instance guard.

Only one Wallpaper Hub process may run. A second launch does not start a
duplicate: it signals the running instance (which may be hidden in the
system tray) to show its window, then exits.
"""

import ctypes
import threading

_MUTEX_NAME = "WallpaperHub_SingleInstance"
_EVENT_NAME = "WallpaperHub_Show"

# Named kernel handles must stay alive for the process lifetime.
_keepalive = []


def _kernel32():
    """WinAPI declarations with explicit types (64-bit handle safe)."""
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool,
                                 ctypes.c_wchar_p]
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_bool,
                                 ctypes.c_bool, ctypes.c_wchar_p]
    k32.CreateEventW.restype = ctypes.c_void_p
    k32.SetEvent.argtypes = [ctypes.c_void_p]
    k32.ResetEvent.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    return k32


def ensure_single_instance() -> bool:
    """Return True when this process is the first (and only) instance.

    A second instance asks the running one to reveal its window and
    returns False so the caller can exit quietly.
    """
    kernel32 = _kernel32()
    mutex = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    _keepalive.append(mutex)
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        # CreateEventW on an existing name returns a handle to that event,
        # so signalling works even across processes.
        evt = kernel32.CreateEventW(None, True, False, _EVENT_NAME)
        if evt:
            kernel32.SetEvent(evt)
            kernel32.CloseHandle(evt)
        return False
    return True


def watch_for_show(callback) -> None:
    """Call `callback` (from a worker thread) whenever a second instance
    asks this one to show its window."""
    kernel32 = _kernel32()
    evt = kernel32.CreateEventW(None, True, False, _EVENT_NAME)
    if not evt:
        return

    def _loop():
        while True:
            if kernel32.WaitForSingleObject(evt, 500) == 0:
                kernel32.ResetEvent(evt)
                callback()

    threading.Thread(target=_loop, daemon=True).start()