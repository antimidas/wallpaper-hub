#!/usr/bin/env python3
"""Wallpaper Hub entry point.

No arguments        → open the gallery app
--fetch             → download 15 wallpapers from Bing + 15 from Reddit
--cycle             → next wallpaper on all monitors
--cycle-monitors    → next wallpaper on each monitor independently
--install-menu      → add right-click desktop menu entries
--uninstall-menu    → remove them
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from wallpaperhub import config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="wallpaper-hub",
        description="Download wallpapers by scraping Bing and Wallhaven "
                    "(website scraping, no rate-limited APIs) and set them "
                    "on your desktop(s).")
    parser.add_argument("--fetch", action="store_true",
                        help="download wallpapers now (15 from Bing, "
                             "15 scraped from Wallhaven)")
    parser.add_argument("--count", type=int, default=30,
                        help="how many NEW wallpapers to fetch from each "
                             "source (default: 30)")
    parser.add_argument("--query", default="nature,city,space",
                        help="comma-separated search topics used when "
                             "scraping Wallhaven (default: nature,city,space)")
    parser.add_argument("--reddit", action="store_true",
                        help="also fetch from Reddit (only works on networks "
                             "where Reddit isn't bot-blocked, or with free "
                             "API credentials in reddit_auth.json)")
    parser.add_argument("--subreddit",
                        default="wallpapers,EarthPorn,ImaginaryLandscapes",
                        help="comma-separated subreddits for --reddit "
                             "(default: wallpapers,EarthPorn,"
                             "ImaginaryLandscapes)")
    parser.add_argument("--cycle", action="store_true",
                        help="set the next wallpaper on all monitors")
    parser.add_argument("--cycle-monitors", action="store_true",
                        help="set the next wallpaper on each monitor "
                             "independently")
    parser.add_argument("--install-menu", action="store_true",
                        help="add right-click desktop menu entries")
    parser.add_argument("--uninstall-menu", action="store_true",
                        help="remove the right-click desktop menu entries")
    parser.add_argument("--background", action="store_true",
                        help="start hidden in the system tray (no window)")
    args = parser.parse_args()

    if args.install_menu:
        from wallpaperhub import menu
        menu.install()
        print("Context menu installed. Right-click your desktop "
              "(on Windows 11: “Show more options”) to see “Wallpaper Hub”.")
        return 0

    if args.uninstall_menu:
        from wallpaperhub import menu
        menu.uninstall()
        print("Context menu removed.")
        return 0

    if args.fetch:
        from wallpaperhub import fetcher
        config.ensure_dirs()
        try:
            print(f"Fetching {args.count} wallpapers from Bing…")
            bing = fetcher.fetch_bing(args.count)
            print(f"  Bing: saved {len(bing)}")
            if args.reddit:
                print(f"Fetching {args.count} wallpapers from Reddit "
                      f"({args.subreddit})…")
                extra = fetcher.fetch_reddit(args.count,
                                             subreddits=args.subreddit)
                print(f"  Reddit: saved {len(extra)}")
            else:
                from wallpaperhub import scrape
                print(f"Scraping {args.count} wallpapers from Wallhaven "
                      f"(query: {args.query})…")
                extra = scrape.fetch_wallhaven(args.count, query=args.query)
                print(f"  Wallhaven: saved {len(extra)}")
                print(f"Scraping {args.count} wallpapers from Bing image "
                      f"search…")
                imgs = scrape.fetch_bing_images(args.count, query=args.query)
                print(f"  Bing images: saved {len(imgs)}")
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        total = len(list(config.WALLPAPER_DIR.glob("*")))
        print(f"Library now holds {total} files. "
              f"Open the app (python app.py) to browse them.")
        return 0

    if args.cycle:
        from wallpaperhub import applier
        try:
            path = applier.cycle_all()
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(f"Wallpaper set on all monitors: {path.name}")
        return 0

    if args.cycle_monitors:
        from wallpaperhub import applier
        try:
            results = applier.cycle_per_monitor()
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        for index, (monitor_id, path) in enumerate(results.items(), 1):
            if monitor_id == "__all__":
                label = "all monitors"
            else:
                parts = monitor_id.split("#")
                label = parts[1] if len(parts) > 1 and parts[0].endswith("DISPLAY") \
                    else monitor_id
            print(f"Monitor {index} ({label}): {path.name}")
        return 0

    # Default: open the gallery app (single instance; launching again
    # reveals a tray-hidden window instead of opening a duplicate).
    from wallpaperhub import ui
    ui.main(start_hidden=args.background)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())