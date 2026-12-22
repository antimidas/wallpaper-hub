"""Download wallpapers from Bing (Bing Homepage Archive) and Reddit.

Reddit access uses a strategy chain, because Reddit blocks anonymous
requests from some networks:
  1. OAuth client-credentials (recommended; free "script" app credentials)
  2. Anonymous JSON from www.reddit.com
  3. Anonymous JSON from old.reddit.com
  4. RSS feed parsing
If all fail, the error message explains how to add credentials.
"""

import base64
import io
import json
import os
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import quote

from PIL import Image

from . import config

_UA = "WallpaperHub/1.0 (desktop wallpaper app for personal use)"
_IMG_EXT_RE = re.compile(r"\.(jpe?g|png|webp)(\?|#|$)", re.IGNORECASE)
_RSS_SRC_RE = re.compile(
    r'src="(https?://[^"]+?\.(?:jpg|jpeg|png|webp)[^"]*)"', re.IGNORECASE)


def _fetch_bytes(url: str, timeout: int = 45, headers: dict = None) -> bytes:
    hdrs = {"User-Agent": _UA, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


# Resolution floor: only 1080p and 4K (i.e. >= 1920x1080) wallpapers are
# kept; anything smaller is rejected at save time by every source.
MIN_WIDTH = 1920
MIN_HEIGHT = 1080


def _save_image(data: bytes, name: str) -> bool:
    """Validate and store image bytes as JPEG under the wallpapers dir.

    Returns False (and stores nothing) when the image is corrupt or below
    the 1080p resolution floor.
    """
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        if img.size[0] < MIN_WIDTH or img.size[1] < MIN_HEIGHT:
            return False  # low resolution — not wanted
        if img.mode != "RGB":
            img = img.convert("RGB")
        dest = config.WALLPAPER_DIR / name
        img.save(dest, "JPEG", quality=90)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------- Bing

def fetch_bing(count: int = 15, progress=None) -> list:
    """Grab up to `count` wallpapers from the Bing homepage archive.

    The archive API returns at most 8 images per request, so we page
    through it (idx = day offset) and de-duplicate by date.
    Returns the list of saved file names.
    """
    config.ensure_dirs()
    saved = []
    seen_dates = set()
    page = 0
    # Archive pages overlap (idx = day offset); scan deep enough that
    # older, not-yet-stored dates get a chance even on repeat fetches.
    while len(saved) < count and page < 40:
        url = (f"https://www.bing.com/HPImageArchive.aspx"
               f"?format=js&idx={page}&n=8")
        try:
            payload = json.loads(_fetch_bytes(url))
        except Exception as exc:
            if progress:
                progress(f"Bing: archive request failed ({exc})")
            break
        images = payload.get("images", [])
        if not images:
            break
        for item in images:
            if len(saved) >= count:
                break
            rel = item.get("url") or ""
            end_date = item.get("enddate") or ""
            if not rel or (end_date and end_date in seen_dates):
                continue
            seen_dates.add(end_date)
            full = "https://www.bing.com" + rel
            name = f"bing_{end_date or len(saved)}.jpg"
            if (config.WALLPAPER_DIR / name).exists():
                continue  # already stored — skip without counting
            if progress:
                progress(f"Bing {len(saved) + 1}: downloading…")
            try:
                data = _fetch_bytes(full)
            except Exception as exc:
                if progress:
                    progress(f"Bing: skipped one image ({exc})")
                continue
            if _save_image(data, name):
                saved.append(name)
            time.sleep(0.3)
        page += 1
    return saved


# ------------------------------------------------------------------- Reddit

def _load_reddit_credentials():
    """(client_id, client_secret) from env vars or reddit_auth.json, else None."""
    cid = os.environ.get("REDDIT_CLIENT_ID")
    csec = os.environ.get("REDDIT_CLIENT_SECRET")
    if cid and csec:
        return cid, csec
    try:
        with open(config.app_dir() / "reddit_auth.json", encoding="utf-8") as f:
            data = json.load(f)
        cid, csec = data.get("client_id"), data.get("client_secret")
        if cid and csec:
            return cid, csec
    except (OSError, ValueError):
        pass
    return None


def _json_posts(children) -> list:
    """Turn reddit JSON children into [(post_id, image_url), …]."""
    out = []
    seen = set()
    for child in children:
        post = child.get("data", {})
        if post.get("post_hint") != "image":
            continue
        img_url = post.get("url_overridden_by_dest") or ""
        if not img_url or not _IMG_EXT_RE.search(img_url) or img_url in seen:
            continue
        seen.add(img_url)
        out.append((post.get("id", "x"), img_url))
    return out


def _fetch_reddit_json(url: str) -> list:
    payload = json.loads(_fetch_bytes(url, headers={"Accept": "application/json"}))
    return _json_posts(payload.get("data", {}).get("children", []))


def _fetch_reddit_oauth(subreddit: str, cid: str, csec: str) -> list:
    basic = base64.b64encode(f"{cid}:{csec}".encode()).decode()
    req = urllib.request.Request(
        "https://www.reddit.com/api/v1/access_token",
        data=b"grant_type=client_credentials",
        headers={
            "User-Agent": _UA,
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        })
    with urllib.request.urlopen(req, timeout=30) as resp:
        token = json.loads(resp.read())["access_token"]
    req = urllib.request.Request(
        f"https://oauth.reddit.com/r/{quote(subreddit)}"
        f"/top?t=week&limit=100&raw_json=1",
        headers={"User-Agent": _UA, "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read())
    return _json_posts(payload.get("data", {}).get("children", []))


def _fetch_reddit_rss(subreddit: str) -> list:
    """Last-resort fallback: pull image URLs out of the subreddit RSS feed."""
    url = f"https://www.reddit.com/r/{quote(subreddit)}/top/.rss?t=week&limit=100"
    root = ET.fromstring(_fetch_bytes(url, headers={"Accept": "application/atom+xml"}))
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    candidates = []
    seen = set()
    for entry in root.findall("atom:entry", ns):
        post_id = (entry.findtext("atom:id", "", ns) or "x").rsplit("/", 1)[-1] or "x"
        content = entry.find("atom:content", ns)
        html = (content.text or "") if content is not None else ""
        match = _RSS_SRC_RE.search(html)
        if match and match.group(1) not in seen:
            seen.add(match.group(1))
            candidates.append((post_id, match.group(1)))
    return candidates


def fetch_reddit(count: int = 15, subreddits: str = "wallpapers",
                 progress=None) -> list:
    """Grab up to `count` image posts across several subreddits.

    `subreddits` may be a comma-separated list, e.g.
    "wallpapers,EarthPorn,ImaginaryLandscapes".
    Returns the list of saved file names.
    """
    subs = [s.strip() for s in str(subreddits).split(",") if s.strip()]
    subs = subs or ["wallpapers"]
    saved = []
    for sub in subs:
        if len(saved) >= count:
            break
        if progress:
            progress(f"Reddit: trying r/{sub}…")
        try:
            saved.extend(_fetch_reddit_from_sub(
                count - len(saved), sub, progress))
        except Exception as exc:
            if progress:
                progress(f"Reddit r/{sub}: failed ({exc})")
    return saved


def _fetch_reddit_from_sub(count: int, subreddit: str,
                           progress=None) -> list:
    """Fetch up to `count` new images from one subreddit."""
    config.ensure_dirs()
    candidates = []
    errors = []

    creds = _load_reddit_credentials()
    if creds:
        try:
            candidates = _fetch_reddit_oauth(subreddit, *creds)
        except Exception as exc:
            errors.append(f"oauth: {exc}")

    if not candidates:
        for name, url in (
            ("www", f"https://www.reddit.com/r/{quote(subreddit)}/top.json"
                    f"?t=week&limit=100&raw_json=1"),
            ("old", f"https://old.reddit.com/r/{quote(subreddit)}/top.json"
                    f"?t=week&limit=100&raw_json=1"),
        ):
            try:
                candidates = _fetch_reddit_json(url)
                break
            except Exception as exc:
                errors.append(f"{name}: {exc}")

    if not candidates:
        try:
            candidates = _fetch_reddit_rss(subreddit)
        except Exception as exc:
            errors.append(f"rss: {exc}")

    if not candidates:
        hint = (
            "Reddit is refusing requests from this network.\n"
            "Fix options:\n"
            "  • Create free 'script' app credentials at "
            "https://www.reddit.com/prefs/apps and save them to\n"
            f"    {config.app_dir() / 'reddit_auth.json'}\n"
            '    as {"client_id": "...", "client_secret": "..."}\n'
            "    (or set REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET env vars)\n"
            "  • Or try again later — Reddit blocks are often temporary."
        )
        raise RuntimeError(
            "Could not fetch from Reddit (" + "; ".join(errors) + ")\n" + hint)

    saved = []
    for post_id, img_url in candidates:
        if len(saved) >= count:
            break
        name = f"reddit_{post_id}.jpg"
        if (config.WALLPAPER_DIR / name).exists():
            saved.append(name)
            continue
        if progress:
            progress(f"Reddit {post_id}: downloading…")
        try:
            data = _fetch_bytes(img_url)
        except Exception:
            continue  # CDN blocked or image gone — skip silently
        if _save_image(data, name):
            saved.append(name)
        time.sleep(0.3)
    return saved