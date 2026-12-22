"""The local wallpaper library: listing, gallery favourites, deletion."""

from . import config


def list_wallpapers() -> list:
    """All stored wallpapers, newest first."""
    config.ensure_dirs()
    files = [
        p for p in config.WALLPAPER_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in config.IMAGE_EXTS
    ]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files


def in_gallery(state: dict, name: str) -> bool:
    return name in state.get("gallery", [])


def toggle_gallery(state: dict, name: str) -> bool:
    """Add/remove a wallpaper to the gallery. Returns True if now in gallery."""
    gallery = state.setdefault("gallery", [])
    if name in gallery:
        gallery.remove(name)
        return False
    gallery.append(name)
    return True


def delete_wallpaper(state: dict, path) -> None:
    path.unlink(missing_ok=True)
    gallery = state.get("gallery", [])
    if path.name in gallery:
        gallery.remove(path.name)
    config.save_state(state)