"""Hitman Absolution Contracts - launcher (Contracts mode by Dadmehr47).

Starts the contracts server, points the game's hook.ini at it, and starts the game.
"""
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
import urllib.request
import webbrowser
import zipfile
from tkinter import filedialog, messagebox

try:
    import ui
except ImportError:  # Pillow (the drawing library) is not installed
    _root = tk.Tk()
    _root.withdraw()
    messagebox.showerror("Pillow is missing", "Please install it once with:\n\npip install pillow")
    raise SystemExit

import leaderboard
import server as srv
import wintheme

SETTINGS_PATH = os.path.join(srv.APP_DIR, "launcher.json")
GUESSES = [
    r"C:\Program Files (x86)\Steam\steamapps\common\Hitman Absolution",
    r"D:\SteamLibrary\steamapps\common\Hitman Absolution",
    r"H:\SteamLibrary\steamapps\common\Hitman Absolution",
]
START_W, START_H = 1000, 620
MIN_W, MIN_H = 980, 600
RED, RED_HOVER = "#d92b2f", "#f03a3e"
GREY, DARK, DARK_HOVER = "#a0a0a8", "#2b2b31", "#3b3b43"
YELLOW = "#ffd54a"
FONT = "Segoe UI"
VERSION = "1.1.0"  # must match the release tag on GitHub (v1.1.0) for the update check
REPO = "dadmehr47/hitman-absolution-contracts-launcher"
RELEASES_API = "https://api.github.com/repos/%s/releases/latest" % REPO
RELEASES_PAGE = "https://github.com/%s/releases" % REPO
CREDIT = "Contracts mode version %s by Dadmehr47" % VERSION
BUBBLE_W, BUBBLE_H = 290, 210

# (title, text, highlighted box: (x1, y1, x2, y2) or "activity" / "help" or None)
TUTORIAL = [
    ("Welcome!", "This quick tour shows what every option does. It takes about 30 seconds.", None),
    ("Game folder", "Where Hitman Absolution is installed. The launcher usually finds it by itself. "
     "If it is empty, press Browse and pick the folder that contains HMA.exe.", (40, 110, 328, 156)),
    ("Share contracts online", "Play contracts made by other players and let them play yours. "
     "Needs internet. Your Steam name and ID are shared with each contract.", (40, 174, 328, 220)),
    ("Unlimited money", "Turn this on to never run out of money in Contracts mode. Money you earn "
     "from finished contracts is still saved.", (40, 228, 328, 274)),
    ("Skip game launcher", "Hitman shows its own small launcher window before the game starts. "
     "Turn this on to skip it and go straight into the game.", (40, 282, 328, 328)),
    ("PLAY", "Starts the contracts server and then the game. In most cases this is the only "
     "button you need.", (40, 346, 328, 408)),
    ("Contracts & leaderboard", "Browse all shared contracts, see how other players scored, give "
     "stars, and find your Steam friends' contracts.", (40, 410, 328, 452)),
    ("Server only", "Starts the local server only, without launching the game. Use it if you prefer to "
     "start Hitman from Steam yourself.", (40, 454, 328, 496)),
    ("Check for updates", "Looks on GitHub for a newer version and installs it for you. It also "
     "checks by itself when the launcher starts.", (40, 496, 328, 532)),
    ("Activity", "Shows what is happening: saved contracts, money earned, and new contracts from "
     "other players.", "activity"),
    ("Tutorial button", "This little button opens this guide again any time. Good hunting, 47!",
     "help"),
]


def load_settings():
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def parse_version(text):
    """'v1.2.3' -> (1, 2, 3)"""
    nums = [int(n) for n in re.findall(r"\d+", text or "")][:3]
    return tuple(nums + [0] * (3 - len(nums)))


def newer(tag, current):
    return parse_version(tag) > parse_version(current)


def pick_asset(rel):
    """The file to download from a GitHub release: a plain .exe if there is one, else a .zip."""
    assets = rel.get("assets") or []
    for ext in (".exe", ".zip"):
        for a in assets:
            if a.get("name", "").lower().endswith(ext) and a.get("browser_download_url"):
                return a
    return None


def find_game_dir(saved):
    for p in [saved] + GUESSES:
        if p and os.path.exists(os.path.join(p, "HMA.exe")):
            return p
    return saved or ""


def get_hook_option(game_dir, key):
    """Read a setting from the [hm5] section of hook.ini (None if it is not there)."""
    try:
        text = open(os.path.join(game_dir, "hook.ini"), "rb").read().decode("utf-8-sig")
    except OSError:
        return None
    section = ""
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("["):
            section = s.lower()
        elif section == "[hm5]" and s.lower().replace(" ", "").startswith(key + "="):
            return s.split("=", 1)[1].strip()
    return None


def set_hook_url(game_dir, url):
    set_hook_option(game_dir, "webserviceurl", url)


def set_hook_option(game_dir, key, value):
    """Set a key in the [hm5] section of hook.ini, keeping everything else."""
    path = os.path.join(game_dir, "hook.ini")
    raw = open(path, "rb").read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    nl = "\r\n" if "\r\n" in text else "\n"
    if not os.path.exists(path + ".bak"):
        open(path + ".bak", "wb").write(raw)
    out, section = [], ""
    for ln in text.split(nl):
        s = ln.strip().lower()
        if s.startswith("["):
            section = s
        if section == "[hm5]" and s.replace(" ", "").startswith(key + "="):
            ln = key + "=" + value
        out.append(ln)
    data = nl.join(out).encode("utf-8")
    open(path, "wb").write((b"\xef\xbb\xbf" if bom else b"") + data)


class Toggle:
    """One option row: icon, title, small hint and a smooth on/off switch."""

    def __init__(self, app, y, icon, title, hint, on, command):
        self.app, self.y, self.on, self.command = app, y, on, command
        cv, x = app.cv, 44
        cv.create_image(x, y, image=ui.icon_img(icon, 32), anchor="nw")
        if icon == "dollar":
            cv.create_text(x + 16, y + 16, text="$", fill="#4a3600", font=(FONT, 15, "bold"))
        t1 = cv.create_text(x + 42, y + 8, text=title, anchor="w", fill="white", font=(FONT, 11, "bold"))
        t2 = cv.create_text(x + 42, y + 27, text=hint, anchor="w", fill=GREY, font=(FONT, 9))
        self.track = cv.create_image(x + 236, y + 4, image=ui.round_img(44, 24, 12, "#4a4a52"), anchor="nw")
        self.knob = cv.create_image(x + 239, y + 7, image=ui.round_img(18, 18, 9, "#ffffff"), anchor="nw")
        app.bind_items([self.track, self.knob, t1, t2], None, None, self.click)
        self.paint()

    def paint(self):
        cv = self.app.cv
        cv.itemconfig(self.track, image=ui.round_img(44, 24, 12, RED if self.on else "#4a4a52"))
        cv.coords(self.knob, 44 + (259 if self.on else 239), self.y + 7)

    def set(self, on):
        self.on = on
        self.paint()

    def click(self):
        self.set(not self.on)
        self.command(self.on)


class App:
    def __init__(self, root):
        self.root = root
        root.attributes("-alpha", 0.0)  # invisible until fully drawn (no white flash)
        root.configure(bg="#120708")
        try:
            root.iconbitmap(os.path.join(srv.RES_DIR, "icon.ico"))
        except Exception:
            pass
        self.cfg = srv.load_config()
        if not os.path.exists(srv.CONFIG_PATH):
            srv.save_config(self.cfg)
        self.settings = load_settings()
        self.httpd = None
        self.sync_stop = None
        self.tut_active = False
        self.step = 0
        self.W, self.H = START_W, START_H
        self.rx1, self.rx2 = START_W - 24 - 260, START_W - 24
        self._job = None
        self.q = queue.Queue()

        root.title("Hitman Absolution - Contracts Launcher")
        root.geometry("%dx%d" % (START_W, START_H))
        root.minsize(MIN_W, MIN_H)
        self.cv = tk.Canvas(root, highlightthickness=0, bg="#120708")
        self.cv.pack(fill="both", expand=True)
        self.src = ui.load_source(os.path.join(srv.RES_DIR, "background.jpg"))
        cv = self.cv
        self.bg_item = cv.create_image(0, 0, anchor="nw", tags="bg")

        cv.create_text(44, 54, text="HITMAN ABSOLUTION", anchor="w", fill="white", font=(FONT, 17, "bold"))
        cv.create_text(44, 80, text="CONTRACTS LAUNCHER", anchor="w", fill=RED, font=(FONT, 9, "bold"))

        cv.create_text(44, 114, text="GAME FOLDER", anchor="w", fill=GREY, font=(FONT, 8, "bold"))
        self.game_dir = tk.StringVar(value=find_game_dir(self.settings.get("game_dir", "")))
        cv.create_window(44, 126, window=self.entry(self.game_dir), anchor="nw", width=200, height=26)
        self.button(252, 126, 324, 152, "Browse", self.browse, DARK, DARK_HOVER, (FONT, 9, "bold"))

        self.share = Toggle(self, 180, "globe", "Share contracts online",
                            "Play other players' contracts", bool(self.cfg["share_online"]),
                            self.on_share)
        self.unlimited = Toggle(self, 234, "dollar", "Unlimited money", "Your wallet never runs out",
                                bool(self.cfg["unlimited_money"]), self.on_unlimited)
        skip_now = get_hook_option(self.game_dir.get(), "skiplauncher")
        skip_on = (skip_now.lower() == "true") if skip_now is not None \
            else bool(self.settings.get("skip_launcher"))
        self.skip = Toggle(self, 288, "skip", "Skip game launcher", "Go straight into the game",
                           skip_on, self.on_skip)

        self.button(44, 350, 324, 404, "\u25B6   PLAY", self.play, RED, RED_HOVER, (FONT, 14, "bold"))
        self.button(44, 414, 324, 448, "\u2605  Contracts & leaderboard", self.open_leaderboard,
                    DARK, DARK_HOVER, (FONT, 10, "bold"))
        self.srv_btn = self.button(44, 458, 324, 492, "Start the local server only", self.toggle_server,
                                   DARK, DARK_HOVER, (FONT, 10, "bold"))

        self.upd_label = self.button(44, 500, 324, 528, "Check for updates",
                                     lambda: self.check_updates(True), DARK, DARK_HOVER, (FONT, 9, "bold"))
        self.dot = cv.create_oval(44, 530, 54, 540, fill="#666", outline="")
        self.status = cv.create_text(62, 535, text="Server stopped", anchor="w", fill=GREY, font=(FONT, 9))
        self.help_img = cv.create_image(308, 535, image=ui.icon_img("help", 30), anchor="center")
        self.help_txt = cv.create_text(308, 535, text="?", fill="white", font=(FONT, 13, "bold"))
        self.bind_items([self.help_img, self.help_txt],
                        lambda: cv.itemconfig(self.help_img, image=ui.round_img(30, 30, 15, "#5a5a64")),
                        lambda: cv.itemconfig(self.help_img, image=ui.icon_img("help", 30)),
                        self.start_tutorial)

        self.act_lbl = cv.create_text(0, 0, text="ACTIVITY", anchor="w", fill=GREY, font=(FONT, 8, "bold"))
        self.logbox = tk.Text(root, bg="#101012", fg="#d6d6db", font=("Consolas", 9), relief="flat",
                              wrap="word", state="disabled", highlightthickness=0, padx=8, pady=8,
                              cursor="arrow")
        self.log_win = cv.create_window(0, 0, window=self.logbox, anchor="nw")
        self.credit = cv.create_text(0, 0, text=CREDIT, fill=GREY, font=(FONT, 9))

        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<F11>", self.toggle_fullscreen)
        root.bind("<Escape>", lambda e: root.attributes("-fullscreen", False))
        cv.bind("<Configure>", self.on_configure)
        root.after(60, self.relayout)
        root.after(120, self.reveal)
        self.cleanup_update_files()
        self.pump()
        if not self.settings.get("tutorial_done"):
            root.after(700, self.start_tutorial)
        root.after(3000, self.auto_check)

    def reveal(self):
        """Show the window only now: drawn, with the Windows title bar colours already applied."""
        self.relayout()
        wintheme.apply(self.root)
        self.root.attributes("-alpha", 1.0)

    # ---- layout --------------------------------------------------------------
    def toggle_fullscreen(self, _e=None):
        self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))

    def on_configure(self, _e):
        if self._job:
            self.root.after_cancel(self._job)
        self._job = self.root.after(80, self.relayout)

    def relayout(self):
        """Redraw the background and move the right-hand side to fit the window size."""
        self._job = None
        W, H = self.cv.winfo_width(), self.cv.winfo_height()
        if W < 100 or H < 100:
            return
        self.W, self.H = W, H
        rw = max(260, min(460, int(W * 0.26)))
        self.rx1, self.rx2 = W - 24 - rw, W - 24
        self.bg_img = ui.render_background(self.src, W, H, [(24, 24, 344, H - 24),
                                                            (self.rx1, 24, self.rx2, H - 24)])
        cv = self.cv
        cv.itemconfig(self.bg_item, image=self.bg_img)
        cv.tag_lower("bg")
        cv.coords(self.act_lbl, self.rx1 + 20, 48)
        cv.coords(self.log_win, self.rx1 + 16, 64)
        cv.itemconfig(self.log_win, width=rw - 32, height=max(60, H - 24 - 52 - 64))
        cv.coords(self.credit, (self.rx1 + self.rx2) / 2, H - 46)
        y = H - 50
        cv.coords(self.dot, 44, y - 5, 54, y + 5)
        cv.coords(self.status, 62, y)
        cv.coords(self.help_img, 308, y)
        cv.coords(self.help_txt, 308, y)
        if self.tut_active:
            self.show_step()

    # ---- drawing helpers -----------------------------------------------------
    def entry(self, var):
        return tk.Entry(self.root, textvariable=var, bg="#1c1c20", fg="white",
                        insertbackground="white", relief="flat", highlightthickness=1,
                        highlightbackground="#3a3a42", highlightcolor=RED, font=(FONT, 9))

    def bind_items(self, items, enter, leave, command, always=False):
        cv = self.cv

        def on_enter(_e):
            if enter:
                enter()
            cv.config(cursor="hand2")

        def on_leave(_e):
            if leave:
                leave()
            cv.config(cursor="")

        def clicked(_e):
            if always or not self.tut_active:
                command()

        for it in items:
            cv.tag_bind(it, "<Enter>", on_enter)
            cv.tag_bind(it, "<Leave>", on_leave)
            cv.tag_bind(it, "<Button-1>", clicked)

    def button(self, x1, y1, x2, y2, text, command, fill, hover, font, tags="", always=False):
        cv = self.cv
        w, h = x2 - x1, y2 - y1
        r = min(12, h // 2)
        shape = cv.create_image(x1, y1, image=ui.round_img(w, h, r, fill), anchor="nw", tags=tags)
        label = cv.create_text((x1 + x2) / 2, (y1 + y2) / 2, text=text, fill="white", font=font, tags=tags)
        self.bind_items([shape, label],
                        lambda: cv.itemconfig(shape, image=ui.round_img(w, h, r, hover)),
                        lambda: cv.itemconfig(shape, image=ui.round_img(w, h, r, fill)),
                        command, always)
        return label

    # ---- tutorial ------------------------------------------------------------
    def box_for(self, key):
        if key == "activity":
            return (self.rx1 - 4, 36, self.rx2 + 4, self.H - 36)
        if key == "help":
            y = self.H - 50
            return (286, y - 22, 330, y + 22)
        return key

    def start_tutorial(self):
        self.tut_active = True
        self.step = 0
        self.show_step()

    def show_step(self):
        cv = self.cv
        cv.delete("tut")
        title, body, key = TUTORIAL[self.step]
        box = self.box_for(key)
        last = self.step == len(TUTORIAL) - 1
        bw, bh = BUBBLE_W, BUBBLE_H
        on_right = key == "activity"
        if box:
            x1, y1, x2, y2 = box
            ty = (y1 + y2) // 2
            by = max(30, min(ty - 105, self.H - 30 - bh))
            bx = x1 - 40 - bw if on_right else 372
        else:
            bx, by = (self.W - bw) // 2, (self.H - bh) // 2
        cv.create_image(bx, by, image=ui.round_img(bw, bh, 14, "#141418", outline=YELLOW, bw=2),
                        anchor="nw", tags="tut")
        cv.create_text(bx + 16, by + 22, text=title, anchor="w", fill="white",
                       font=(FONT, 13, "bold"), tags="tut")
        cv.create_text(bx + bw - 16, by + 22, text="%d / %d" % (self.step + 1, len(TUTORIAL)),
                       anchor="e", fill=GREY, font=(FONT, 8), tags="tut")
        cv.create_text(bx + 16, by + 48, text=body, anchor="nw", fill="#e6e6ea", width=bw - 32,
                       font=(FONT, 11), tags="tut")
        self.button(bx + 14, by + bh - 44, bx + 94, by + bh - 14, "Skip", self.end_tutorial,
                    DARK, DARK_HOVER, (FONT, 9, "bold"), tags="tut", always=True)
        self.button(bx + bw - 114, by + bh - 44, bx + bw - 14, by + bh - 14,
                    "Finish" if last else "Next  \u2192", self.next_step, RED, RED_HOVER,
                    (FONT, 9, "bold"), tags="tut", always=True)
        if box:
            cv.create_image(x1, y1, image=ui.round_img(x2 - x1, y2 - y1, 10, None, outline=YELLOW, bw=2),
                            anchor="nw", tags="tut")
            sx = bx + bw if on_right else bx
            ex = x1 - 4 if on_right else x2 + 4
            sy = max(by + 25, min(ty, by + bh - 25))
            cv.create_line(sx, sy, ex, ty, fill=YELLOW, width=3, arrow="last",
                           arrowshape=(14, 16, 6), tags="tut")

    def next_step(self):
        if self.step >= len(TUTORIAL) - 1:
            self.end_tutorial()
        else:
            self.step += 1
            self.show_step()

    def end_tutorial(self):
        self.cv.delete("tut")
        self.tut_active = False
        self.settings["tutorial_done"] = True
        self.save_settings()

    # ---- small things --------------------------------------------------------
    def say(self, msg):
        self.q.put(msg)

    def save_settings(self):
        try:
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(self.settings, f)
        except OSError:
            pass

    def pump(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if isinstance(msg, tuple):  # messages from the update threads
                    getattr(self, "_q_" + msg[0])(*msg[1:])
                    continue
                self.logbox.config(state="normal")
                self.logbox.insert("end", "\u2022 " + msg + "\n")
                self.logbox.see("end")
                self.logbox.config(state="disabled")
        except queue.Empty:
            pass
        self.root.after(200, self.pump)

    def browse(self):
        p = filedialog.askdirectory(title="Select the Hitman Absolution folder")
        if p:
            self.game_dir.set(os.path.normpath(p))

    def commit(self):
        self.cfg["hub_url"] = self.cfg.get("hub_url") or srv.DEFAULT_HUB
        self.cfg["share_online"] = self.share.on
        self.cfg["unlimited_money"] = self.unlimited.on
        srv.save_config(self.cfg)

    def on_unlimited(self, on):
        self.commit()
        self.say("Unlimited money: %s" % ("ON" if on else "OFF"))

    def on_share(self, on):
        self.commit()
        self.say("Online sharing: %s" % ("ON" if on else "OFF"))
        if on and self.httpd:
            threading.Thread(target=self.httpd.RequestHandlerClass.store.sync, daemon=True).start()

    def auto_check(self):
        """Look for a new version when the launcher starts (but not while the tutorial is showing)."""
        if self.tut_active:
            self.root.after(5000, self.auto_check)
        else:
            self.check_updates(False)

    def check_updates(self, manual):
        if self.updating:
            return
        if manual:
            self.say("Checking for updates...")
        threading.Thread(target=lambda: self.q.put(("update", manual, srv.http_json(
            "GET", RELEASES_API, timeout=15))), daemon=True).start()

    def handle_update(self, manual, rel):
        if not rel or "tag_name" not in rel:
            if manual:
                messagebox.showinfo("Updates", "Could not check for updates.\nCheck your internet "
                                    "connection and try again.")
            return
        tag = rel["tag_name"]
        if newer(tag, VERSION):
            self.cv.itemconfig(self.upd_label, text="Update available: " + tag)
            self.say("Update available: %s" % tag)
            self.offer_update(rel, tag)
        else:
            self.cv.itemconfig(self.upd_label, text="Check for updates")
            if manual:
                messagebox.showinfo("Updates", "You have the latest version (%s)." % VERSION)

    updating = False

    def _q_update(self, manual, rel):
        self.handle_update(manual, rel)

    def offer_update(self, rel, tag):
        asset = pick_asset(rel)
        if getattr(sys, "frozen", False) and asset:
            if messagebox.askyesno("Update available", "A new version (%s) is available. You have "
                                   "version %s.\n\nInstall it now? The launcher will restart.\n"
                                   "Please close the game first." % (tag, VERSION)):
                self.updating = True
                self.say("Downloading %s..." % tag)
                threading.Thread(target=self.download_update, args=(asset,), daemon=True).start()
        elif messagebox.askyesno("Update available", "A new version (%s) is available. You have "
                                 "version %s.\n\nOpen the download page?" % (tag, VERSION)):
            webbrowser.open(rel.get("html_url") or RELEASES_PAGE)

    def download_update(self, asset):
        """Runs in a thread: download the new version next to the current program."""
        try:
            folder = os.path.dirname(sys.executable)
            dest, part = os.path.join(folder, "update_new.exe"), os.path.join(folder, "update_new.exe.part")
            req = urllib.request.Request(asset["browser_download_url"],
                                         headers={"User-Agent": "HM5ContractsClient/1.0"})
            total, done, sha = int(asset.get("size") or 0), 0, hashlib.sha256()
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    sha.update(chunk)
                    done += len(chunk)
                    if total:
                        self.q.put(("progress", min(100, int(done * 100 / total))))
            digest = asset.get("digest") or ""
            if digest.startswith("sha256:") and digest[7:].lower() != sha.hexdigest():
                raise ValueError("The download is damaged (the checksum does not match).")
            if asset["name"].lower().endswith(".zip"):
                with zipfile.ZipFile(part) as z:
                    name = next(n for n in z.namelist() if n.lower().endswith(".exe"))
                    with z.open(name) as src, open(dest, "wb") as out:
                        shutil.copyfileobj(src, out)
                os.remove(part)
            else:
                os.replace(part, dest)
            with open(dest, "rb") as f:
                if f.read(2) != b"MZ" or os.path.getsize(dest) < 1000000:
                    raise ValueError("The downloaded file is not a valid program.")
            self.q.put(("ready", dest))
        except Exception as e:
            self.q.put(("fail", str(e) or e.__class__.__name__))

    def _q_progress(self, pct):
        self.cv.itemconfig(self.upd_label, text="Downloading update... %d%%" % pct)

    def _q_fail(self, text):
        self.updating = False
        self.cv.itemconfig(self.upd_label, text="Check for updates")
        if messagebox.askyesno("Update", "The update could not be installed automatically:\n%s\n\n"
                               "Open the download page instead?" % text):
            webbrowser.open(RELEASES_PAGE)

    def _q_ready(self, new_exe):
        messagebox.showinfo("Update", "The update was downloaded. The launcher will restart now.")
        self.install(new_exe)

    def install(self, new_exe):
        """Close this program, swap in the new file, and start it again (done by a tiny script)."""
        old = sys.executable
        bat = os.path.join(os.path.dirname(old), "update_install.bat")
        script = ("@echo off\r\nset n=0\r\n:wait\r\nping -n 2 127.0.0.1 >nul\r\n"
                  'move /y "%(new)s" "%(old)s" >nul 2>&1\r\n'
                  'if not exist "%(new)s" goto done\r\nset /a n+=1\r\nif %%n%% GEQ 30 goto done\r\n'
                  'goto wait\r\n:done\r\nstart "" "%(old)s"\r\ndel "%%~f0"\r\n') % {"new": new_exe, "old": old}
        with open(bat, "w", newline="") as f:
            f.write(script)
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        env.pop("_MEIPASS2", None)
        subprocess.Popen(["cmd", "/c", bat], creationflags=0x08000000, env=env, cwd=os.path.dirname(old))
        self.close()

    def cleanup_update_files(self):
        if getattr(sys, "frozen", False):
            for n in ("update_new.exe", "update_new.exe.part", "update_install.bat"):
                try:
                    os.remove(os.path.join(os.path.dirname(sys.executable), n))
                except OSError:
                    pass

    def get_store(self):
        """The running server's data, or the saved data when the server is stopped."""
        if self.httpd:
            return self.httpd.RequestHandlerClass.store
        return srv.Store(self.cfg)

    def open_leaderboard(self):
        leaderboard.open_window(self)

    def on_skip(self, on):
        self.settings["skip_launcher"] = on
        self.save_settings()
        gdir = self.game_dir.get().strip()
        if os.path.exists(os.path.join(gdir, "hook.ini")):
            try:
                set_hook_option(gdir, "skiplauncher", "true" if on else "false")
            except OSError as e:
                messagebox.showerror("hook.ini", "Could not update hook.ini:\n%s" % e)
                return
        self.say("Skip game launcher: %s" % ("ON" if on else "OFF"))

    def set_status(self, running):
        self.cv.itemconfig(self.dot, fill="#3ecf6e" if running else "#666")
        self.cv.itemconfig(self.status, text=("Server running  \u00B7  localhost:%s" % self.cfg["port"])
                           if running else "Server stopped")
        self.cv.itemconfig(self.srv_btn, text="Stop server" if running else "Start the local server only")

    # ---- server --------------------------------------------------------------
    def start_server(self):
        if self.httpd:
            return True
        self.commit()
        try:
            self.httpd = srv.make_server(self.cfg, self.say)
        except OSError:
            messagebox.showerror("Port busy", "Port %s is already in use.\n\nClose the old "
                                 "HM5.Server.exe (or any other copy) and try again." % self.cfg["port"])
            return False
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.sync_stop = srv.start_sync_loop(self.httpd)
        self.set_status(True)
        self.say("Server started")
        return True

    def stop_server(self):
        if self.sync_stop:
            self.sync_stop.set()
            self.sync_stop = None
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
            self.say("Server stopped")
        self.set_status(False)

    def toggle_server(self):
        self.stop_server() if self.httpd else self.start_server()

    # ---- game ----------------------------------------------------------------
    def play(self):
        gdir = self.game_dir.get().strip()
        exe = os.path.join(gdir, "HMA.exe")
        if not os.path.exists(exe):
            messagebox.showerror("Game not found", "HMA.exe was not found in:\n%s\n\nUse Browse to "
                                 "pick the Hitman Absolution folder." % gdir)
            return
        if not self.start_server():
            return
        try:
            set_hook_url(gdir, "http://localhost:%s/hm5" % self.cfg["port"])
            set_hook_option(gdir, "skiplauncher", "true" if self.skip.on else "false")
        except OSError as e:
            messagebox.showerror("hook.ini", "Could not update hook.ini:\n%s" % e)
            return
        self.settings["game_dir"] = gdir
        self.save_settings()
        self.say("Starting the game...")
        subprocess.Popen([exe], cwd=gdir)

    def close(self):
        self.stop_server()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
