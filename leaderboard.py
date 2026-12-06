"""Contracts browser: leaderboard, star ratings and friends filter (opened from the launcher).

Everything is drawn on one canvas on top of the background picture, so the panels and table rows
can be see-through while the texts stay solid.
"""
import json
import os
import queue
import threading
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox

import server as srv
import ui
import wintheme

FG, GREY, RED, GOLD = "#e6e6ea", "#b4b4bc", "#d92b2f", "#ffd54a"
BTN, BTN_HOVER = "#2b2b31", "#3b3b43"
FONT = "Segoe UI"
SORTS = ["Newest", "Top rated", "Most played"]
M, RW = 16, 340  # outer margin, width of the right-hand panel
# table columns: (id, heading, minimum width, share of the width, text alignment)
LIST_COLS = [("level", "Level", 110, 0.20, "w"), ("targets", "Target(s)", 130, 0.28, "w"),
             ("by", "Made by", 110, 0.21, "w"), ("stars", "Stars", 110, 0.21, "w"),
             ("players", "Players", 64, 0.10, "center")]
RANK_COLS = [("rank", "#", 40, 0.14, "center"), ("player", "Player", 110, 0.58, "w"),
             ("score", "Score", 70, 0.28, "e")]


# Level number the game uses -> level name. Fill in the names; unknown numbers show as "Level N".
LEVELS = {}


def level_name(c):
    n = str(c.get("LevelIndex", "?"))
    return LEVELS.get(n) or "Level " + n


def parse_targets(c):
    try:
        return [t.get("Name", "?") for t in json.loads(c.get("Targets", "{}")).get("Targets", [])]
    except (ValueError, AttributeError):
        return []


def stars_text(avg, votes):
    if not votes:
        return "no votes"
    full = int(round(avg))
    return "\u2605" * full + "\u2606" * (5 - full) + "  %.1f (%d)" % (avg, votes)


def contract_rows(contracts, summary, friends, me, query="", sort="Newest", friends_only=False,
                  names=None):
    """Filter and sort contracts for the list. Pure function, no window needed."""
    names = names or {}
    rows = []
    for c in contracts:
        uid = c.get("UserId", "")
        by = c.get("UserName") or ""
        if not by or by.isdigit():  # older contracts only know the Steam ID
            by = names.get(uid) or ("Player " + uid[-4:] if uid else "?")
        targets = ", ".join(parse_targets(c)) or "-"
        sm = summary.get(c["_id"], {})
        text = " ".join([level_name(c), targets, by, c.get("Title", ""), c.get("Description", "")]).lower()
        if query and query.lower() not in text:
            continue
        if friends_only and uid not in friends:
            continue
        who = by + (" (you)" if uid == me else " (friend)" if uid in friends else "")
        rows.append({"id": c["_id"], "level": level_name(c), "targets": targets, "by": who,
                     "stars": sm.get("stars", 0),
                     "votes": sm.get("votes", 0), "players": sm.get("players", 0),
                     "ts": c.get("_ts", 0)})
    keys = {"Newest": lambda r: -r["ts"], "Top rated": lambda r: (-r["stars"], -r["votes"]),
            "Most played": lambda r: -r["players"]}
    rows.sort(key=keys.get(sort, keys["Newest"]))
    return rows


def ranking(entries, me, friends):
    """entries: (user_id, name, score) -> [(rank, label, score)], best first."""
    out = []
    for i, (uid, name, score) in enumerate(sorted(entries, key=lambda e: -e[2]), 1):
        tag = " (you)" if uid == me else " (friend)" if uid in friends else ""
        out.append((i, "%s%s" % (name, tag), score))
    return out


def distribute(total, weights, mins):
    """Split `total` pixels in proportion to `weights`, never going below `mins`."""
    out, free, remaining = [0] * len(weights), list(range(len(weights))), total
    while free:
        wsum = sum(weights[i] or 1 for i in free)
        low = [i for i in free if remaining * (weights[i] or 1) / wsum < mins[i]]
        if not low:
            for i in free:
                out[i] = int(remaining * (weights[i] or 1) / wsum)
            break
        for i in low:
            out[i] = mins[i]
            remaining -= mins[i]
            free.remove(i)
    return out


def fit_text(font, text, maxw):
    """Shorten text with ... so it fits in maxw pixels."""
    if font.measure(text) <= maxw:
        return text
    while text and font.measure(text + "\u2026") > maxw:
        text = text[:-1]
    return text + "\u2026" if text else ""


def cell_pos(x, w, anchor):
    if anchor == "e":
        return x + w - 10, "e"
    if anchor == "center":
        return x + w / 2, "center"
    return x + 10, "w"


class Btn:
    """A small rounded button drawn on the canvas."""

    def __init__(self, cv, w, h, text, command):
        self.cv, self.w, self.h = cv, w, h
        self.img = cv.create_image(0, 0, image=ui.round_img(w, h, 10, BTN), anchor="nw")
        self.txt = cv.create_text(0, 0, text=text, fill="white", font=(FONT, 10, "bold"))
        for it in (self.img, self.txt):
            cv.tag_bind(it, "<Enter>", lambda e: (cv.itemconfig(self.img, image=ui.round_img(w, h, 10, BTN_HOVER)),
                                                  cv.config(cursor="hand2")))
            cv.tag_bind(it, "<Leave>", lambda e: (cv.itemconfig(self.img, image=ui.round_img(w, h, 10, BTN)),
                                                  cv.config(cursor="")))
            cv.tag_bind(it, "<Button-1>", lambda e: command())

    def place(self, x, y):
        self.cv.coords(self.img, x, y)
        self.cv.coords(self.txt, x + self.w / 2, y + self.h / 2)

    def set_text(self, text):
        self.cv.itemconfig(self.txt, text=text)


class CanvasTable:
    """A table drawn on the canvas: see-through rows, resizable columns, mouse-wheel scrolling."""
    ROW_H, HEAD_H, SB = 32, 30, 10

    def __init__(self, cv, cols, on_select=None):
        self.cv, self.cols, self.on_select = cv, cols, on_select
        self.tag = "tbl%d" % id(self)
        self.box = (0, 0, 200, 200)
        self.rows, self.selected, self.scroll = [], None, 0
        self.widths = [c[3] for c in cols]
        self.manual, self.drag = False, None
        self.font = tkfont.Font(family=FONT, size=10)
        self.head_font = tkfont.Font(family=FONT, size=9, weight="bold")

    # ---- geometry ----
    def inner_w(self):
        return max(120, self.box[2] - self.box[0] - self.SB)

    def visible(self):
        return max(1, (self.box[3] - self.box[1] - self.HEAD_H) // self.ROW_H)

    def fit(self):
        weights = self.widths if self.manual else [c[3] for c in self.cols]
        self.widths = distribute(self.inner_w(), weights, [c[2] for c in self.cols])

    def set_box(self, x1, y1, x2, y2):
        self.box = (x1, y1, x2, y2)
        self.fit()
        self.draw()

    def set_rows(self, rows):
        self.rows = rows
        self.draw()

    def contains(self, x, y):
        x1, y1, x2, y2 = self.box
        return x1 <= x <= x2 and y1 <= y <= y2

    # ---- drawing ----
    def draw(self):
        cv = self.cv
        cv.delete(self.tag)
        x1, y1, x2, y2 = self.box
        vis = self.visible()
        self.scroll = max(0, min(self.scroll, max(0, len(self.rows) - vis)))
        wsum = sum(self.widths)
        cv.create_image(x1, y1, image=ui.shade(wsum, self.HEAD_H - 2, "#000000", 130), anchor="nw",
                        tags=self.tag)
        x = x1
        for n, ((cid, title, mn, share, anchor), w) in enumerate(zip(self.cols, self.widths)):
            px, a = cell_pos(x, w, anchor)
            cv.create_text(px, y1 + self.HEAD_H // 2 - 1, text=title, anchor=a, fill="#dcdce2",
                           font=self.head_font, tags=self.tag)
            x += w
            if n < len(self.cols) - 1:
                cv.create_line(x, y1 + 7, x, y1 + self.HEAD_H - 9, fill="#6a6a74", tags=self.tag)
        for k in range(vis):
            idx = self.scroll + k
            if idx >= len(self.rows):
                break
            r, y = self.rows[idx], y1 + self.HEAD_H + k * self.ROW_H
            if r.get("id") is not None and r["id"] == self.selected:
                color, alpha = RED, 215
            elif r.get("hl"):
                color, alpha = "#b02a30", 120
            else:
                color, alpha = "#000000", 60 if idx % 2 else 105
            cv.create_image(x1, y, image=ui.shade(wsum, self.ROW_H - 3, color, alpha), anchor="nw",
                            tags=self.tag)
            x = x1
            for (cid, title, mn, share, anchor), w, text in zip(self.cols, self.widths, r["cells"]):
                px, a = cell_pos(x, w, anchor)
                cv.create_text(px, y + self.ROW_H // 2 - 2, anchor=a, fill=r.get("fg") or FG,
                               text=fit_text(self.font, str(text), w - 18), font=self.font, tags=self.tag)
                x += w
        if len(self.rows) > vis:
            track = y2 - y1 - self.HEAD_H - 4
            th = max(28, int(track * vis / len(self.rows)))
            ty = y1 + self.HEAD_H + 2 + int((track - th) * self.scroll / (len(self.rows) - vis))
            cv.create_image(x2 - 8, ty, image=ui.shade(5, th, "#ffffff", 100, 2), anchor="nw",
                            tags=self.tag)

    # ---- mouse ----
    def hit_sep(self, x, y):
        """Index i if (x, y) is on the border between column i and column i + 1 (header only)."""
        x1, y1 = self.box[0], self.box[1]
        if not (y1 <= y <= y1 + self.HEAD_H):
            return None
        edge = x1
        for i in range(len(self.cols) - 1):
            edge += self.widths[i]
            if abs(x - edge) <= 5:
                return i
        return None

    def press(self, x, y):
        """Start a column drag or select a row. Returns True if the click was used."""
        i = self.hit_sep(x, y)
        if i is not None:
            self.drag = i
            return True
        x1, y1, x2, y2 = self.box
        if self.on_select and x1 <= x <= x2 and y1 + self.HEAD_H <= y <= y2:
            idx = self.scroll + int((y - y1 - self.HEAD_H) // self.ROW_H)
            if idx < len(self.rows) and self.rows[idx].get("id"):
                self.selected = self.rows[idx]["id"]
                self.draw()
                self.on_select(self.selected)
                return True
        return False

    def drag_to(self, x):
        """Move the border between two neighbouring columns; all other columns stay as they are."""
        i = self.drag
        if i is None:
            return
        mins = [c[2] for c in self.cols]
        pair = self.widths[i] + self.widths[i + 1]
        left = self.box[0] + sum(self.widths[:i])
        new = max(mins[i], min(int(x - left), pair - mins[i + 1]))
        self.widths[i], self.widths[i + 1] = new, pair - new
        self.manual = True
        self.draw()

    def release(self):
        self.drag = None

    def wheel(self, delta):
        step = int(delta / 120) * 2
        if step:
            self.scroll -= step
            self.draw()


class Window:
    def __init__(self, app):
        self.app = app
        self.q = queue.Queue()
        self.alive = True
        self.contracts, self.summary, self.my_ratings = [], {}, {}
        self.local_scores, self.names = {}, {}
        self.me, self.friends, self.selected = None, set(), None
        self.sort_name, self.friends_only = SORTS[0], False
        self.W, self.H = 1000, 640
        self._job, self._active, self._sep_cursor = None, None, False
        self.top = tk.Toplevel(app.root)
        self.top.title("Contracts & leaderboard")
        self.top.geometry("1000x640")
        self.top.minsize(900, 560)
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.cv = tk.Canvas(self.top, highlightthickness=0, bg="#120708")
        self.cv.pack(fill="both", expand=True)
        self.src = ui.load_source(os.path.join(srv.RES_DIR, "leaderboard_bg.jpg"))
        self.bg_item = self.cv.create_image(0, 0, anchor="nw", tags="bg")
        self._build()
        cv = self.cv
        cv.bind("<Configure>", self._on_configure)
        cv.bind("<Motion>", self.on_motion)
        cv.bind("<ButtonPress-1>", self.on_press)
        cv.bind("<B1-Motion>", self.on_drag)
        cv.bind("<ButtonRelease-1>", self.on_release)
        cv.bind("<MouseWheel>", self.on_wheel)
        self.top.after(80, self.relayout)
        self.top.after(150, lambda: wintheme.apply(self.top))
        self.refresh()
        self.poll()

    # ---- building the window ---------------------------------------------------
    def _build(self):
        cv = self.cv
        cv.create_text(M + 16, M + 26, text="Search", anchor="w", fill=GREY, font=(FONT, 10))
        self.query = tk.StringVar()
        e = tk.Entry(self.top, textvariable=self.query, bg="#1c1c20", fg=FG, insertbackground=FG,
                     relief="flat", font=(FONT, 10), highlightthickness=1,
                     highlightbackground="#3a3a42", highlightcolor=RED)
        e.bind("<KeyRelease>", lambda ev: self.render_list())
        cv.create_window(M + 76, M + 12, window=e, anchor="nw", width=190, height=28)
        cv.create_text(M + 290, M + 26, text="Sort", anchor="w", fill=GREY, font=(FONT, 10))
        self.sort_btn = Btn(cv, 140, 30, SORTS[0], self.cycle_sort)
        self.sort_btn.place(M + 328, M + 11)
        self.f_track = cv.create_image(M + 494, M + 15, image=ui.round_img(40, 22, 11, "#4a4a52"), anchor="nw")
        self.f_knob = cv.create_image(M + 497, M + 18, image=ui.round_img(16, 16, 8, "#ffffff"), anchor="nw")
        f_lbl = cv.create_text(M + 544, M + 26, text="Friends only", anchor="w", fill=FG, font=(FONT, 10))
        for it in (self.f_track, self.f_knob, f_lbl):
            cv.tag_bind(it, "<Button-1>", lambda ev: self.toggle_friends())
            cv.tag_bind(it, "<Enter>", lambda ev: cv.config(cursor="hand2"))
            cv.tag_bind(it, "<Leave>", lambda ev: cv.config(cursor=""))
        self.status_txt = cv.create_text(0, M + 26, text="", anchor="e", fill=GREY, font=(FONT, 10))
        self.refresh_btn = Btn(cv, 96, 30, "Refresh", self.refresh)

        self.list = CanvasTable(cv, LIST_COLS, on_select=self.on_pick)
        self.rank = CanvasTable(cv, RANK_COLS)
        self.title_txt = cv.create_text(0, 0, text="Select a contract", anchor="nw", fill="white",
                                        font=(FONT, 13, "bold"))
        self.by_txt = cv.create_text(0, 0, text="", anchor="w", fill=GOLD, font=(FONT, 10, "bold"))
        self.desc_txt = cv.create_text(0, 0, anchor="nw", fill=GREY, font=(FONT, 10),
                                       text="Pick a contract on the left to see how players scored.")
        self.rate_lbl = cv.create_text(0, 0, text="Your rating", anchor="w", fill=FG, font=(FONT, 10))
        self.star_items = []
        for i in range(1, 6):
            s = cv.create_text(0, 0, text="\u2606", anchor="center", fill=GOLD, font=(FONT, 20))
            cv.tag_bind(s, "<Button-1>", lambda ev, n=i: self.rate(n))
            cv.tag_bind(s, "<Enter>", lambda ev: cv.config(cursor="hand2"))
            cv.tag_bind(s, "<Leave>", lambda ev: cv.config(cursor=""))
            self.star_items.append(s)
        self.avg_txt = cv.create_text(0, 0, text="", anchor="e", fill=GREY, font=(FONT, 9))
        self.players_lbl = cv.create_text(0, 0, text="PLAYERS WHO FINISHED", anchor="w", fill=GREY,
                                          font=(FONT, 8, "bold"))
        self._paint_friends()

    def _on_configure(self, _e):
        if self._job:
            self.top.after_cancel(self._job)
        self._job = self.top.after(80, self.relayout)

    def relayout(self):
        """Redraw the picture and move everything to fit the window size."""
        self._job = None
        cv = self.cv
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 300 or H < 300:
            return
        self.W, self.H = W, H
        bar = (M, M, W - M, M + 52)
        lp = (M, M + 62, W - M - RW - 12, H - M)
        rp = (W - M - RW, M + 62, W - M, H - M)
        self.bg_img = ui.render_background(self.src, W, H, [bar, lp, rp], alpha=125)
        cv.itemconfig(self.bg_item, image=self.bg_img)
        cv.tag_lower("bg")
        self.refresh_btn.place(W - M - 12 - 96, M + 11)
        cv.coords(self.status_txt, W - M - 124, M + 26)
        self.list.set_box(lp[0] + 12, lp[1] + 12, lp[2] - 12, lp[3] - 12)
        rx1, ry1, rx2, ry2 = rp
        cv.coords(self.title_txt, rx1 + 16, ry1 + 16)
        cv.itemconfig(self.title_txt, width=RW - 32)
        cv.coords(self.by_txt, rx1 + 16, ry1 + 74)
        cv.coords(self.desc_txt, rx1 + 16, ry1 + 92)
        cv.itemconfig(self.desc_txt, width=RW - 32)
        cv.coords(self.rate_lbl, rx1 + 16, ry1 + 208)
        for i, s in enumerate(self.star_items):
            cv.coords(s, rx1 + 130 + i * 28, ry1 + 207)
        cv.coords(self.avg_txt, rx2 - 16, ry1 + 232)
        cv.coords(self.players_lbl, rx1 + 16, ry1 + 252)
        self.rank.set_box(rx1 + 12, ry1 + 266, rx2 - 12, ry2 - 12)

    # ---- mouse -----------------------------------------------------------------
    def on_motion(self, e):
        over = any(t.hit_sep(e.x, e.y) is not None for t in (self.list, self.rank))
        if over != self._sep_cursor:
            self._sep_cursor = over
            self.cv.config(cursor="sb_h_double_arrow" if over else "")

    def on_press(self, e):
        for t in (self.list, self.rank):
            if t.press(e.x, e.y):
                self._active = t
                return

    def on_drag(self, e):
        if self._active:
            self._active.drag_to(e.x)

    def on_release(self, _e):
        if self._active:
            self._active.release()
            self._active = None

    def on_wheel(self, e):
        for t in (self.list, self.rank):
            if t.contains(e.x, e.y):
                t.wheel(e.delta)
                return

    # ---- controls ----------------------------------------------------------------
    def cycle_sort(self):
        self.sort_name = SORTS[(SORTS.index(self.sort_name) + 1) % len(SORTS)]
        self.sort_btn.set_text(self.sort_name)
        self.render_list()

    def toggle_friends(self):
        self.friends_only = not self.friends_only
        self._paint_friends()
        self.render_list()

    def _paint_friends(self):
        on = self.friends_only
        self.cv.itemconfig(self.f_track, image=ui.round_img(40, 22, 11, RED if on else "#4a4a52"))
        self.cv.coords(self.f_knob, M + (518 if on else 497), M + 18)

    # ---- data --------------------------------------------------------------------
    def hub(self):
        return (self.app.cfg.get("hub_url") or srv.DEFAULT_HUB).rstrip("/")

    def refresh(self):
        store = self.app.get_store()
        with store.lock:
            self.contracts = [dict(c) for c in store.contracts]
            self.me = store.sync_state.get("me")
            self.friends = set(store.users.get(self.me, {}).get("friends", [])) if self.me else set()
            self.local_scores = {k: dict(v) for k, v in store.scores.items()}
            self.names = {u: d.get("name", u) for u, d in store.users.items()}
        self.render_list()
        self.cv.itemconfig(self.status_txt, text="Loading...")
        threading.Thread(target=self._load_summary, daemon=True).start()

    def _load_summary(self):
        s = srv.http_json("GET", self.hub() + "/summary", timeout=25)
        m = srv.http_json("GET", self.hub() + "/myratings?user=%s" % self.me, timeout=25) if self.me else None
        self.q.put(("summary", s, m))

    def _load_scores(self, cid):
        self.q.put(("scores", cid, srv.http_json("GET", self.hub() + "/scores?contract=" + cid, timeout=25)))

    def _send_rating(self, cid, n):
        status = srv.http_status("POST", self.hub() + "/rate",
                                 {"contract_id": cid, "user_id": self.me, "stars": n}, timeout=25)
        self.q.put(("rated", cid, n, status))

    def poll(self):
        try:
            while True:
                kind, *data = self.q.get_nowait()
                getattr(self, "_on_" + kind)(*data)
        except queue.Empty:
            pass
        if self.alive:
            self.top.after(150, self.poll)

    def _on_summary(self, s, m):
        if s and "summary" in s:
            self.summary = s["summary"]
            self.cv.itemconfig(self.status_txt, text="Online")
        else:
            self.cv.itemconfig(self.status_txt, text="Offline - showing what is on this PC")
        if m and "ratings" in m:
            self.my_ratings = m["ratings"]
        self.render_list()
        self._paint_stars()

    def _on_scores(self, cid, data):
        if cid != self.selected:
            return
        entries = [(x["user_id"], x["user_name"], x["score"]) for x in (data or {}).get("scores", [])]
        if not entries:  # sharing off or nobody posted yet: show the scores kept on this PC
            entries = [(u, self.names.get(u, u), sc) for u, sc in self.local_scores.get(cid, {}).items()]
        self._fill_rank(entries)

    def _on_rated(self, cid, n, status):
        if status == 200:
            self.my_ratings[cid] = n
            self._paint_stars()
            threading.Thread(target=self._load_summary, daemon=True).start()
        else:
            messagebox.showinfo("Rating", "Could not send your rating. Check your internet, and note "
                                "that you can't rate your own contract.")

    # ---- showing things ----------------------------------------------------------
    def render_list(self):
        rows = contract_rows(self.contracts, self.summary, self.friends, self.me, self.query.get(),
                             self.sort_name, self.friends_only, self.names)
        self.list.selected = self.selected
        self.list.set_rows([{"id": r["id"], "cells": [r["level"], r["targets"], r["by"],
                                                      stars_text(r["stars"], r["votes"]), str(r["players"])]}
                            for r in rows])

    def _fill_rank(self, entries):
        colors = {1: GOLD, 2: "#dcdce2", 3: "#e3a06c"}
        self.rank.scroll = 0
        self.rank.set_rows([{"cells": [str(rank), label, str(score)], "fg": colors.get(rank),
                             "hl": label.endswith("(you)")}
                            for rank, label, score in ranking(entries, self.me, self.friends)])

    def _paint_stars(self):
        mine = self.my_ratings.get(self.selected, 0)
        for i, s in enumerate(self.star_items, 1):
            self.cv.itemconfig(s, text="\u2605" if i <= mine else "\u2606")
        sm = self.summary.get(self.selected, {})
        self.cv.itemconfig(self.avg_txt, text=("Average " + stars_text(sm.get("stars", 0), sm.get("votes", 0)))
                           if self.selected else "")

    def on_pick(self, cid):
        self.selected = cid
        c = next((x for x in self.contracts if x["_id"] == cid), None)
        if not c:
            return
        row = next(iter(contract_rows([c], self.summary, self.friends, self.me, names=self.names)), None)
        desc = (c.get("Description") or "").replace("<BR>", " ")
        self.cv.itemconfig(self.title_txt, text=", ".join(parse_targets(c)) or "Contract")
        self.cv.itemconfig(self.by_txt, text="Made by " + (row["by"] if row else "?"))
        self.cv.itemconfig(self.desc_txt, text=desc[:230] + ("\u2026" if len(desc) > 230 else ""))
        self._fill_rank([(u, self.names.get(u, u), sc) for u, sc in self.local_scores.get(cid, {}).items()])
        self._paint_stars()
        threading.Thread(target=self._load_scores, args=(cid,), daemon=True).start()

    def rate(self, n):
        if not self.selected:
            return
        if not self.me:
            messagebox.showinfo("Rating", "Start the game once so the launcher knows who you are.")
            return
        if not self.app.cfg.get("share_online"):
            messagebox.showinfo("Rating", "Turn on 'Share contracts online' in the launcher to rate contracts.")
            return
        c = next((x for x in self.contracts if x["_id"] == self.selected), None)
        if c and c.get("UserId") == self.me:
            messagebox.showinfo("Rating", "You can't rate your own contract.")
            return
        threading.Thread(target=self._send_rating, args=(self.selected, n), daemon=True).start()

    def close(self):
        self.alive = False
        self.top.destroy()


def open_window(app):
    w = getattr(app, "_lb", None)
    if w and w.alive:
        w.top.lift()
        w.refresh()
        return
    app._lb = Window(app)
