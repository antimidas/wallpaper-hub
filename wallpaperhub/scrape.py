"""Scrape wallpaper websites directly.

Instead of calling rate-limited/blocked JSON APIs, pages are rendered with
the real Edge browser installed on the machine (headless, via Edge's
--dump-dom), and image URLs are parsed out of the rendered HTML. This is
plain website scraping: no API keys, no API rate limits.

Note: sites behind aggressive bot walls (e.g. Cloudflare "Just a moment..."
challenges or Reddit's "Prove your humanity") cannot be scraped even with a
real browser; those are simply not usable as sources.
"""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

import urllib.request

from . import config
from .fetcher import _fetch_bytes, _save_image

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# wallhaven search results render thumbnails like:
#   <img data-src="https://th.wallhaven.cc/small/zx/zxqkdy.jpg" ...>
# which map to full-size files at:
#   https://w.wallhaven.cc/full/zx/wallhaven-zxqkdy.jpg
_WALLHAVEN_THUMB_RE = re.compile(
    r'data-src="https://th\.wallhaven\.cc/(\w+)/([a-z0-9]{2})/([a-z0-9]+)\.(jpg|png)"',
    re.IGNORECASE)

# Bing image-search results embed direct image URLs in escaped JSON:
#   ...&quot;murl&quot;:&quot;https://example.com/pic.jpg&quot;...
_BING_IMG_MURL_RE = re.compile(r'murl&quot;:\s*&quot;(https?://[^&]+?)&quot;')

_MAX_IMAGE_BYTES = 25 * 1024 * 1024


def _fetch_html(url: str) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": _UA,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=45) as r:
        return r.read().decode("utf-8", "ignore")


def _fetch_image_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        length = r.headers.get("Content-Length")
        if length and length.isdigit() and int(length) > _MAX_IMAGE_BYTES:
            raise ValueError(f"image too large ({length} bytes)")
        return r.read(_MAX_IMAGE_BYTES + 1)


def edge_path() -> str:
    """Locate the installed Edge browser."""
    override = os.environ.get("EDGE_PATH")
    if override and Path(override).exists():
        return override
    for cand in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ):
        if Path(cand).exists():
            return cand
    return shutil.which("msedge")


def render_dom(url: str, timeout: int = 120) -> str:
    """Render `url` with headless Edge and return the finished HTML."""
    edge = edge_path()
    if not edge:
        raise RuntimeError(
            "No Edge browser found on this machine — website scraping "
            "needs Edge (or set the EDGE_PATH environment variable).")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    with tempfile.TemporaryDirectory(prefix="wallpaperhub_edge_") as profile:
        cmd = [
            edge, "--headless", "--disable-gpu", "--no-first-run",
            "--no-default-browser-check", "--disable-extensions",
            f"--user-data-dir={profile}",
            "--virtual-time-budget=15000", "--dump-dom", url,
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, timeout=timeout,
                creationflags=flags)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Page render timed out: {url}") from exc
        html = proc.stdout.decode("utf-8", "ignore")
        if not html.strip():
            raise RuntimeError(f"Browser returned nothing for {url}")
        return html


def fetch_wallhaven(count: int = 15, query: str = "nature",
                    progress=None) -> list:
    """Scrape wallhaven.cc and download up to `count` NEW wallpapers.

    `query` may be a comma-separated list of topics; the scrape rotates
    through them and through result pages until `count` new wallpapers are
    stored. Already-stored wallpapers are skipped and do NOT count toward
    the target, so every fetch actually adds new ones.
    Returns the list of saved file names.
    """
    config.ensure_dirs()
    queries = [q.strip() for q in str(query).split(",") if q.strip()]
    queries = queries or ["nature"]

    saved = []
    seen = set()
    for page in range(1, 5):
        for query_one in queries:
            if len(saved) >= count:
                break
            url = ("https://wallhaven.cc/search?q=" + quote(query_one) +
                   f"&purity=100&sorting=random&page={page}")
            if progress:
                progress(f"Wallhaven '{query_one}' p{page}: rendering…")
            try:
                html = render_dom(url)
            except Exception as exc:
                if progress:
                    progress(f"Wallhaven: render failed ({exc})")
                continue
            for _size, folder, wid, _ext in _WALLHAVEN_THUMB_RE.findall(html):
                if len(saved) >= count:
                    break
                if wid in seen:
                    continue
                seen.add(wid)
                name = f"wallhaven_{wid}.jpg"
                if (config.WALLPAPER_DIR / name).exists():
                    continue  # already stored — skip without counting
                full = f"https://w.wallhaven.cc/full/{folder}/wallhaven-{wid}.jpg"
                if progress:
                    progress(f"Wallhaven {wid}: downloading…")
                try:
                    data = _fetch_bytes(full)
                except Exception:
                    continue  # image gone from CDN — skip
                if _save_image(data, name):
                    saved.append(name)
    return saved


def fetch_bing_images(count: int = 30, query: str = "wallpaper",
                      progress=None) -> list:
    """Scrape Bing image search and download up to `count` NEW wallpapers.

    `query` may be a comma-separated list of topics; each topic is searched
    as "<topic> wallpaper". Direct image URLs are parsed out of the search
    page HTML (plain website scraping — no API). Results from hosts that
    refuse or time out are skipped.
    Returns the list of saved file names.
    """
    import hashlib
    config.ensure_dirs()
    topics = [q.strip() for q in str(query).split(",") if q.strip()]
    topics = topics or ["wallpaper"]

    saved = []
    seen_urls = set()
    for topic in topics:
        if len(saved) >= count:
            break
        url = ("https://www.bing.com/images/search?q=" +
               quote(f"{topic} wallpaper") + "&form=HDRSC2")
        if progress:
            progress(f"Bing images '{topic}': scraping…")
        try:
            body = _fetch_html(url)
        except Exception as exc:
            if progress:
                progress(f"Bing images: scrape failed ({exc})")
            continue
        for raw in _BING_IMG_MURL_RE.findall(body):
            if len(saved) >= count:
                break
            if raw in seen_urls:
                continue
            seen_urls.add(raw)
            name = ("bingimg_" +
                    hashlib.md5(raw.encode("utf-8")).hexdigest()[:12] +
                    ".jpg")
            if (config.WALLPAPER_DIR / name).exists():
                continue  # already stored — skip without counting
            if progress:
                progress(f"Bing images {len(saved) + 1}: downloading…")
            try:
                data = _fetch_image_bytes(raw)
            except Exception:
                continue  # host refuses / slow / too big — skip
            if _save_image(data, name):
                saved.append(name)
    return saved