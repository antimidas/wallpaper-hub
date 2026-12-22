"""Paths and persistent state for Wallpaper Hub."""

import json
import os
from pathlib import Path

APP_NAME = "Wallpaper Hub"


def app_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or str(Path.home()))
    return base / "WallpaperHub"


WALLPAPER_DIR = app_dir() / "wallpapers"
STATE_FILE = app_dir() / "state.json"

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp"}


def ensure_dirs() -> None:
    WALLPAPER_DIR.mkdir(parents=True, exist_ok=True)


def load_state() -> dict:
    """Load state.json, filling in defaults for missing keys."""
    data = {}
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, ValueError):
        pass
    data.setdefault("gallery", [])
    data.setdefault("current", None)          # filename shown on all monitors
    data.setdefault("monitor_current", {})    # monitor id -> filename
    return data


def save_state(state: dict) -> None:
    ensure_dirs()
    tmp = STATE_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, STATE_FILE)