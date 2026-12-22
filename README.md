# Wallpaper Hub

A small Windows program that downloads wallpapers by **scraping websites**
(Bing + Wallhaven), lets you browse them in an app, save favourites to a
**gallery**, and set them as your desktop wallpaper — including a **different
wallpaper per monitor**.

## Features

- **Fetch up to 90 new wallpapers per run** (30 from each of three
  scrapeable sources, change with `--count`): the Bing homepage archive,
  Wallhaven (rotating through comma-separated topics, default
  `nature,city,space`) and Bing image search. Already-stored wallpapers
  don't count toward the target, so **every fetch adds new ones** — fetch
  as often as you like. (The Bing archive only holds ~15 unique images at
  a time; once you have them all it contributes nothing until new ones are
  published.)
- **Website scraping, not rate-limited APIs**: Wallhaven pages are rendered
  with the real Edge browser installed on your machine (headless) and image
  URLs are parsed from the finished page. No API keys, no API rate limits.
- **Gallery app** (`python app.py`): grid of thumbnails, star your favourites,
  set any wallpaper as desktop background, delete ones you don't want.
- **Multi-monitor support**: set the same wallpaper on every monitor, or a
  different one on each. Uses the Windows `IDesktopWallpaper` API (Windows 8+).
- **Per-desktop control in the app**: a strip under the toolbar shows each
  monitor's current wallpaper. Click a monitor chip (or use the *Monitor*
  dropdown) to make it the target, pick a wallpaper, and hit
  **🖼 Set as wallpaper** — repeat with another wallpaper for the next
  desktop. The *Next wallpaper (each monitor)* context-menu entry keeps
  advancing every desktop independently.
- **Right-click context menu** on your desktop:
  - *Next wallpaper* — advances the wallpaper on all monitors
  - *Next wallpaper (each monitor)* — each monitor moves to its own next image
  - *Open Wallpaper Hub* — launches the gallery app

## Background & system tray

- `python app.py --background` starts straight into the **system tray**
  with no window.
- Closing the window **hides Wallpaper Hub to the tray** instead of
  quitting; double-click the tray icon (or choose *Open Wallpaper Hub*)
  to bring the window back, and use **Exit** in the tray menu to really
  quit. A balloon notification confirms when it hides.
- The tray menu also offers *Next wallpaper* and *Next wallpaper (each
  monitor)* — the same actions as the desktop right-click menu.
- Only **one instance** runs at a time: launching the app again reveals
  the tray-hidden window instead of opening a second copy.
- Tray support needs the `pystray` package (installed via
  `requirements.txt`). Without it the app still works, closing the window
  quits as before.

## Requirements

- Windows 10/11, Python 3.10+ (tested on 3.15)
- `pip install -r requirements.txt` (installs **Pillow** and **comtypes**)

## Usage

```powershell
# browse, favourite and set wallpapers (the main app)
python app.py

# download up to 90 new wallpapers now (Bing archive + Wallhaven +
# Bing image search)
python app.py --fetch

# different search topics / different counts
python app.py --fetch --query "city,space,abstract" --count 40

# also try Reddit across several subreddits (works only where Reddit
# isn't bot-blocked, or with free API credentials — see "Reddit" below)
python app.py --fetch --reddit --subreddit EarthPorn,NaturePorn

# add / remove the right-click desktop menu entries
python app.py --install-menu
python app.py --uninstall-menu

# CLI wallpaper cycling (what the context menu runs)
python app.py --cycle
python app.py --cycle-monitors
```

> **Windows 11 note:** the new desktop context menu hides custom entries.
> Right-click the desktop and choose **"Show more options"** (or press
> `Shift+F10`) to see the *Wallpaper Hub* submenu.

## Where things are stored

```
%LOCALAPPDATA%\WallpaperHub\
├── wallpapers\        all downloaded wallpapers (JPG)
├── state.json         gallery favourites + cycle positions
└── reddit_auth.json   optional Reddit API credentials (see below)
```

You can also open the folder from the app with the **📂 Open folder** button.

## How fetching works

Wallpaper sites differ in how hostile they are to automation:

- **Bing** — public homepage-archive feed; works everywhere, no key needed.
- **Wallhaven** — the app renders the search page with headless Edge
  (`msedge --headless --dump-dom`) and parses the image URLs out of the
  rendered HTML. This is true website scraping: no API, no key, no rate
  limit. Edge must be installed (it ships with Windows); set `EDGE_PATH`
  if it lives somewhere unusual.
- **Sites behind hard bot walls** (Cloudflare "Just a moment…", Reddit's
  "Prove your humanity" captcha) cannot be scraped even with a real browser
  from a blocked network — the app simply doesn't use them as default
  sources.

## Reddit (optional)

Reddit bot-blocks most networks at the IP level (every route — JSON, HTML,
RSS, even a real browser — gets a captcha/block page), so it is **not** a
default source. If your network allows Reddit, or you add free official API
credentials, `python app.py --fetch --reddit` will use it:

1. Go to <https://www.reddit.com/prefs/apps> and create an app of type
   **script** (no redirect URI needed).
2. Save the credentials to `%LOCALAPPDATA%\WallpaperHub\reddit_auth.json`:

   ```json
   {"client_id": "your_client_id", "client_secret": "your_secret"}
   ```

   (or set the `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET` environment
   variables instead).

## Notes

- **1080p / 4K only**: every source rejects images below 1920×1080 at save
  time (Bing's archive tops out at 1080p; Wallhaven and Bing image-search
  originals are often 4K). Low-res results are skipped, not stored.
- Downloaded images are converted/stored as JPEG (quality 90).
- Cycling remembers where each monitor left off, so repeated right-clicks
  keep advancing through the library in order.
- Fetching downloads respect a small delay between requests; scraping waits
  for Edge to finish rendering each page before parsing.