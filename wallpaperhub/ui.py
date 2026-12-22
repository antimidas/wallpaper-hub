"""Tkinter gallery UI: browse stored wallpapers, favourite, set wallpaper."""

import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from . import applier, config, fetcher, library

THUMB_SIZE = 220
POLL_MS = 150


def _short_monitor_name(monitor_id: str) -> str:
    """Human-friendly label for a monitor device path."""
    parts = monitor_id.split("#")
    for i, part in enumerate(parts):
        if part.endswith("DISPLAY") and i + 1 < len(parts):
            return parts[i + 1].split("&")[0]
    return monitor_id[:32]


class GalleryApp:
    def __init__(self, root: tk.Tk, start_hidden: bool = False):
        self.root = root
        root.title("Wallpaper Hub")
        root.geometry("1120x720")
        root.minsize(760, 480)

        self.state = config.load_state()
        self.view = "all"                # "all" | "gallery"
        self.selected = None             # Path currently selected
        self.photo_refs = []             # keep PhotoImages alive (GC guard)
        self.cells = {}                  # Path -> (frame, button, label)
        self.fetching = False
        self._queue = queue.Queue()
        self._poll_scheduled = False
        self._last_width = 0
        self._monitor_ids = []           # list of (full_id, display label)
        self._label_to_id = {}           # display label -> full_id

        self._build_ui()
        self._populate_monitors()
        self.refresh()

        # System tray: closing the window hides it instead of quitting.
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.tray = None
        try:
            from .tray import TrayIcon
            self.tray = TrayIcon(self._tray_command)
            self.tray.start()
        except Exception:
            self.tray = None  # pystray unavailable — plain window behaviour
        if start_hidden and self.tray is not None:
            root.withdraw()
        self._ensure_poll()

    def _ensure_poll(self):
        """Start the queue-polling chain once (tray commands and fetch
        progress both depend on it)."""
        if not self._poll_scheduled:
            self._poll_scheduled = True
            self.root.after(POLL_MS, self._poll_queue)

    # ------------------------------------------------------------------ UI

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=(8, 8, 8, 0))
        top.pack(side="top", fill="x")

        self.view_all_btn = ttk.Button(
            top, text="All wallpapers",
            command=lambda: self._set_view("all"))
        self.view_all_btn.pack(side="left")
        self.view_gal_btn = ttk.Button(
            top, text="★ Gallery",
            command=lambda: self._set_view("gallery"))
        self.view_gal_btn.pack(side="left", padx=(6, 0))

        ttk.Button(top, text="⟳ Refresh", command=self.refresh).pack(
            side="left", padx=(6, 0))

        ttk.Label(top, text="Query:").pack(side="left", padx=(14, 2))
        self.subreddit_entry = ttk.Entry(top, width=28)
        self.subreddit_entry.insert(0, "nature,city,space")
        self.subreddit_entry.pack(side="left")

        self.fetch_btn = ttk.Button(
            top, text="⬇ Fetch wallpapers (up to 90 new)",
            command=self.start_fetch)
        self.fetch_btn.pack(side="left", padx=(6, 0))

        ttk.Label(top, text="Monitor:").pack(side="left", padx=(14, 2))
        self.monitor_var = tk.StringVar(value="__all__")
        self.monitor_box = ttk.Combobox(
            top, textvariable=self.monitor_var, state="readonly", width=26)
        self.monitor_box.pack(side="left")

        self.status_var = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.status_var, foreground="#555")\
            .pack(side="right")

        # --- per-desktop status strip (click a monitor chip to target it) ---
        self.monitor_bar = ttk.Frame(self.root, padding=(8, 2, 8, 2))
        self.monitor_bar.pack(side="top", fill="x")
        self.monitor_chips = {}          # monitor id -> (frame, widgets)
        self.monitor_photos = []

        # --- thumbnail grid ---
        middle = ttk.Frame(self.root, padding=8)
        middle.pack(side="top", fill="both", expand=True)
        self.canvas = tk.Canvas(middle, highlightthickness=0)
        scrollbar = ttk.Scrollbar(middle, orient="vertical",
                                  command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.grid_frame = ttk.Frame(self.canvas)
        self._grid_window = self.canvas.create_window(
            (0, 0), window=self.grid_frame, anchor="nw")
        self.grid_frame.bind(
            "<Configure>",
            lambda e: self.canvas.configure(
                scrollregion=self.canvas.bbox("all")))
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfigure(self._grid_window,
                                                width=e.width))
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

        # --- bottom action bar ---
        bottom = ttk.Frame(self.root, padding=8)
        bottom.pack(side="bottom", fill="x")
        ttk.Button(bottom, text="🖼 Set as wallpaper",
                   command=self.set_selected).pack(side="left")
        self.gallery_btn = ttk.Button(
            bottom, text="★ Add to gallery",
            command=self.toggle_gallery)
        self.gallery_btn.pack(side="left", padx=(6, 0))
        ttk.Button(bottom, text="📂 Open folder",
                   command=self.open_folder).pack(side="left", padx=(6, 0))
        ttk.Button(bottom, text="🗑 Delete",
                   command=self.delete_selected).pack(side="left", padx=(6, 0))
        ttk.Label(bottom,
                  text="Tip: right-click your desktop → Wallpaper Hub → "
                       "Next wallpaper",
                  foreground="#777").pack(side="right")

    def _populate_monitors(self):
        ids = applier.get_monitor_ids()
        self._monitor_ids = [("__all__", "All monitors")]
        for i, mid in enumerate(ids, 1):
            self._monitor_ids.append(
                (mid, f"Monitor {i}: {_short_monitor_name(mid)}"))
        self.monitor_box["values"] = [label for _, label in self._monitor_ids]
        self._label_to_id = {label: mid for mid, label in self._monitor_ids}
        self.monitor_var.set("__all__")

    def _on_mousewheel(self, event):
        self.canvas.yview_scroll(int(-event.delta / 120), "units")

    # ------------------------------------------------- per-desktop strip

    def _refresh_monitor_bar(self):
        """Rebuild the strip of monitor chips (shows each desktop's current
        wallpaper; clicking a chip makes that monitor the set-target)."""
        for child in self.monitor_bar.winfo_children():
            child.destroy()
        self.monitor_chips = {}
        self.monitor_photos = []

        ids = [mid for mid, _ in self._monitor_ids if mid != "__all__"]
        ttk.Label(self.monitor_bar, text="Desktops:",
                  foreground="#777").pack(side="left", padx=(0, 6))
        if not ids:
            ttk.Label(self.monitor_bar, text="no monitors detected",
                      foreground="#777").pack(side="left")
            return

        current = applier.get_current_wallpapers()
        for i, mid in enumerate(ids, 1):
            self._make_monitor_chip(i, mid, current.get(mid)).pack(
                side="left", padx=4)
        self._highlight_target_chips()

    def _make_monitor_chip(self, index: int, monitor_id: str, current_path):
        bg = self._chip_bg(monitor_id)
        frame = tk.Frame(self.monitor_bar, relief="solid", borderwidth=1,
                         background=bg, cursor="hand2")
        widgets = [frame]

        photo = None
        if current_path:
            photo = self._thumb_for(current_path, (150, 84))
        if photo is not None:
            img_label = tk.Label(frame, image=photo, background=bg)
            img_label.pack(pady=(4, 2))
            widgets.append(img_label)
            self.monitor_photos.append(photo)

        fname = Path(current_path).name if current_path else "—"
        if len(fname) > 24:
            fname = fname[:23] + "…"
        title = tk.Label(frame, text=f"Monitor {index}", background=bg,
                         font=("Segoe UI", 8, "bold"))
        sub = tk.Label(frame, text=fname, background=bg,
                       font=("Segoe UI", 7), foreground="#666")
        title.pack()
        sub.pack(pady=(0, 4))
        widgets += [title, sub]

        for widget in widgets:
            widget.bind("<Button-1>",
                        lambda e, m=monitor_id: self._target_monitor(m))
        self.monitor_chips[monitor_id] = (frame, widgets)
        return frame

    def _chip_bg(self, monitor_id) -> str:
        return "#dceafb" if self._is_target(monitor_id) else "#f7f7f7"

    def _is_target(self, monitor_id) -> bool:
        return self._label_to_id.get(self.monitor_var.get()) == monitor_id

    def _target_monitor(self, monitor_id):
        for mid, label in self._monitor_ids:
            if mid == monitor_id:
                self.monitor_var.set(label)
                break
        self._highlight_target_chips()

    def _highlight_target_chips(self):
        for mid, (frame, widgets) in self.monitor_chips.items():
            bg = self._chip_bg(mid)
            try:
                frame.configure(background=bg)
                for widget in widgets:
                    widget.configure(background=bg)
            except tk.TclError:
                pass

    # ------------------------------------------------------------- actions

    def _set_view(self, view: str):
        self.view = view
        self.selected = None
        self.refresh()

    def start_fetch(self):
        if self.fetching:
            return
        query = self.subreddit_entry.get().strip() or "nature"
        self.fetching = True
        self.fetch_btn.configure(state="disabled")
        self.status_var.set("Fetching wallpapers…")
        worker = threading.Thread(
            target=self._fetch_worker, args=(query,), daemon=True)
        worker.start()
        self._ensure_poll()

    def _fetch_worker(self, query: str):
        q = self._queue
        try:
            bing = fetcher.fetch_bing(
                30, progress=lambda m: q.put(("status", m)))
            q.put(("status", f"Bing: +{len(bing)} wallpapers"))
            from wallpaperhub import scrape
            extra = scrape.fetch_wallhaven(
                30, query=query,
                progress=lambda m: q.put(("status", m)))
            q.put(("status", f"Wallhaven: +{len(extra)}"))
            imgs = scrape.fetch_bing_images(
                30, query=query,
                progress=lambda m: q.put(("status", m)))
            q.put(("status", f"Bing images: +{len(imgs)}"))
            q.put(("done",
                   f"Fetch complete — {len(bing) + len(extra) + len(imgs)} new"))
        except Exception as exc:
            q.put(("error", f"Fetch failed: {exc}"))

    def _poll_queue(self):
        finished = False
        error_msg = None
        try:
            while True:
                kind, value = self._queue.get_nowait()
                if kind == "status":
                    self.status_var.set(value)
                elif kind == "done":
                    self.status_var.set(value)
                    finished = True
                elif kind == "error":
                    # Full text (including fix instructions) goes in a
                    # dialog — a one-line status label would truncate it.
                    error_msg = value
                    self.status_var.set("Fetch failed — see dialog")
                    finished = True
                elif kind == "show":
                    self._show_window()
                elif kind == "cycle":
                    self._tray_cycle(all_monitors=True)
                elif kind == "cycle_mon":
                    self._tray_cycle(all_monitors=False)
                elif kind == "quit":
                    self._quit_from_tray()
                    return
        except queue.Empty:
            pass
        if error_msg:
            messagebox.showwarning("Wallpaper Hub — fetch failed", error_msg)
        if finished:
            self.fetching = False
            self.fetch_btn.configure(state="normal")
            self.refresh()
        else:
            self.root.after(POLL_MS, self._poll_queue)

    # ----------------------------------------------------------------- tray

    def _tray_command(self, name: str):
        # Called from pystray's thread — hand the command to the main thread.
        self._queue.put((name, None))

    def _on_close(self):
        if self.tray is not None:
            self.root.withdraw()
            self.tray.notify(
                "Wallpaper Hub",
                "Still running in the tray — double-click the icon to "
                "reopen the window.")
        else:
            self.root.destroy()

    def _show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.refresh()

    def _tray_cycle(self, all_monitors: bool):
        try:
            if all_monitors:
                path = applier.cycle_all()
                self.status_var.set(f"Wallpaper cycled: {path.name}")
            else:
                applier.cycle_per_monitor()
                self.status_var.set("Each monitor advanced to its next "
                                    "wallpaper.")
        except Exception as exc:
            self.status_var.set(f"Cycle failed: {exc}")
        self.refresh()

    def _quit_from_tray(self):
        if self.tray is not None:
            self.tray.stop()
        self.root.destroy()

    def set_selected(self):
        if self.selected is None:
            self.status_var.set("Select a wallpaper first.")
            return
        # The combobox shows display labels — translate back to the real
        # monitor device path before applying.
        target = self.monitor_var.get()
        if target == "__all__":
            monitor_ids = None
        else:
            mid = self._label_to_id.get(target)
            monitor_ids = [mid] if mid else None
        try:
            applier.set_wallpaper(self.selected, monitor_ids=monitor_ids)
            label = ("all monitors" if monitor_ids is None
                     else _short_monitor_name(monitor_ids[0]))
            self.status_var.set(f"Set on {label}: {self.selected.name}")
        except Exception as exc:
            messagebox.showerror("Wallpaper Hub",
                                 f"Could not set wallpaper:\n{exc}")
        self._refresh_monitor_bar()

    def toggle_gallery(self):
        if self.selected is None:
            self.status_var.set("Select a wallpaper first.")
            return
        now_in = library.toggle_gallery(self.state, self.selected.name)
        config.save_state(self.state)
        self.gallery_btn.configure(
            text=("☆ Remove from gallery" if now_in else "★ Add to gallery"))
        self.status_var.set(
            f"{'Added to' if now_in else 'Removed from'} gallery.")
        self.refresh()

    def delete_selected(self):
        if self.selected is None:
            return
        if not messagebox.askyesno(
                "Delete wallpaper",
                f"Delete {self.selected.name} from your library?"):
            return
        library.delete_wallpaper(self.state, self.selected)
        self.selected = None
        self.refresh()

    def open_folder(self):
        config.ensure_dirs()
        subprocess.Popen(["explorer.exe", str(config.WALLPAPER_DIR)])

    # --------------------------------------------------------------- grid

    def refresh(self):
        self._refresh_monitor_bar()
        for child in self.grid_frame.winfo_children():
            child.destroy()
        self.cells = {}
        self.photo_refs = []

        files = library.list_wallpapers()
        if self.view == "gallery":
            names = set(self.state.get("gallery", []))
            files = [f for f in files if f.name in names]

        if not files:
            empty = ("No wallpapers yet — click “Fetch wallpapers” above."
                     if self.view == "all"
                     else "No favourites yet — select a wallpaper and "
                          "click “Add to gallery”.")
            ttk.Label(self.grid_frame, text=empty,
                      foreground="#777").pack(pady=40)
            self._update_gallery_btn()
            return

        width = max(self.root.winfo_width(), 400)
        columns = max(1, (width - 40) // (THUMB_SIZE + 20))
        for index, path in enumerate(files):
            row, col = divmod(index, columns)
            self._add_cell(path, row, col)
        self._update_gallery_btn()

    def _add_cell(self, path: Path, row: int, col: int):
        frame = ttk.Frame(self.grid_frame, padding=6)
        frame.grid(row=row, column=col, sticky="n")

        photo = self._make_thumb(path)
        starred = "★ " if library.in_gallery(self.state, path.name) else ""
        label_text = f"{starred}{path.name}"
        if len(label_text) > 30:
            label_text = label_text[:29] + "…"

        if photo is None:
            button = ttk.Button(frame, text="⚠", width=28)
            label = ttk.Label(frame, text=label_text)
        else:
            button = tk.Button(
                frame, image=photo, borderwidth=0, highlightthickness=0,
                command=lambda p=path: self._select(p))
            self.photo_refs.append(photo)
            label = ttk.Label(frame, text=label_text, width=28, anchor="center")

        button.bind("<Double-Button-1>", lambda e, p=path: self.set_selected())
        button.pack()
        label.pack()
        self.cells[path] = (frame, button, label)

    def _make_thumb(self, path: Path):
        return self._thumb_for(path, (THUMB_SIZE, THUMB_SIZE))

    def _thumb_for(self, path, size):
        try:
            img = Image.open(path)
            img.thumbnail(size)
            return ImageTk.PhotoImage(img)
        except Exception:
            return None

    def _select(self, path: Path):
        self.selected = path
        for p, (_frame, button, _label) in self.cells.items():
            selected = p == path
            if isinstance(button, tk.Button):
                button.configure(
                    highlightthickness=3 if selected else 0,
                    highlightbackground="#2a7ade" if selected else "")
            else:
                button.configure(style="Selected.TButton" if selected
                                 else "TButton")
        self._update_gallery_btn()

    def _update_gallery_btn(self):
        if self.selected is None:
            self.gallery_btn.configure(text="★ Add to gallery",
                                       state="normal")
            return
        in_gal = library.in_gallery(self.state, self.selected.name)
        self.gallery_btn.configure(
            text=("☆ Remove from gallery" if in_gal else "★ Add to gallery"),
            state="normal")


def main(start_hidden: bool = False):
    from . import single
    if not single.ensure_single_instance():
        print("Wallpaper Hub is already running — its window was shown.")
        return
    root = tk.Tk()
    app = GalleryApp(root, start_hidden=start_hidden)
    single.watch_for_show(lambda: app._queue.put(("show", None)))
    root.mainloop()


if __name__ == "__main__":
    main()