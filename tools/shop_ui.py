"""The "Ange's shop" tab of Kami PoE2 Overlay.

  Scan the open folder: every tab of the folder that is open and unfolded in the stash (or in Ange's shop) is read and priced.
  Scan only the open tab: the same for just the tab on screen, of the stash or of Ange's shop, also to bring one tab of the folder up to date.
    After moving items to other tabs: scan the tabs they went to; every item keeps what is known about it.
  Inventory: a few seconds, no price search: what is surely for the vendor or the salvage bench gets a mark. The rest goes to
    the Trash tabs, to be priced by the next folder scan.
  1. Read shop: every item of every shop tab. Both need the game only for the reading (tools/shop_drive.py); the trade
     searches (tools/shop_price.py) then run in the background and a popup over the game says when they are done.
  Buttons in the game (tools/game_buttons.py): the scans can be started there, too, on the stash, the shop and the inventory.
    "Prices" draws the new prices over the open tab, "Marks" what an inventory scan found; both go off after 3 minutes.
  Upgrades for: the character the purple marks compare with. Download gets it from pathofexile.com (tools/poe_account.py).
    Build plan: the local plan it follows; Suggestions lists what brings it closer, best gain first (tools/advice.py).
  2. Set prices: walks the open shop again and types the prices in.
The table shows every item; double-click a row to change its price: a number (exalted), "v" for vendor, or nothing to
leave the item alone.
"""
import importlib, subprocess, time
from pathlib import Path

import shop_price as sp
import advice
import desk
import game_state
import gems
importlib.reload(gems)  # a window that was open before 2026-12-28 13:00 does not do it
import poe_account
import upgrade

ROOT = Path(__file__).resolve().parent.parent
PY = desk.FULL
LOG = desk.CACHE / "shop.log"
COLOURS = {"PRICE": "#15803d", "VENDOR": "#b91c1c", "CHECK": "#a16207", "ERROR": "#a16207", "BASE": "#0e7490", "SALVAGE": "#c2410c", "BUILD": "#a21caf"}
PLAYED = "The one I play"  # first in the list of characters
ACTIVE = "The plan active in the game"  # first in the list of build plans
AUTO_GET = 300  # seconds between two downloads of the character that nobody asked for
NO_BUTTONS = sp.SHOP / "no_buttons.json"  # true: none in the game
PRESSED = {"tab": "stash", "inventory": "inventory", "folder": "folder", "ritual": "ritual"}  # what tools/game_buttons.py prints: job
JOBS = {  # job: (command, status line)
    "folder": ([PY, "-u", ROOT / "tools/shop_drive.py", "folder"], "Reading the open folder"),
    "stash": ([PY, "-u", ROOT / "tools/shop_drive.py", "stash"], "Reading the stash tab"),
    "inventory": ([PY, "-u", ROOT / "tools/shop_drive.py", "inventory"], "Reading the inventory"),
    "ritual": ([PY, "-u", ROOT / "tools/shop_drive.py", "ritual"], "Reading the Ritual's rewards"),
    "read": ([PY, "-u", ROOT / "tools/shop_drive.py", "read"], "Reading the shop"),
    "price": ([PY, "-u", ROOT / "tools/shop_drive.py", "price"], "Setting prices"),
    "one": ([PY, "-u", ROOT / "tools/shop_drive.py", "price", "--one"], "Setting one price"),
    "search": ([desk.PLAIN, "-u", ROOT / "tools/shop_price.py", "search"], "Looking up prices: you can play"),
}


def plan_items():
    return (sp.load(sp.PLAN, None) or {"items": []})["items"]


def playing():
    """Did the game write to its log in the last few minutes?"""
    try:
        return time.time() - game_state.LOG.stat().st_mtime < AUTO_GET
    except OSError:
        return False


class Panel:
    def __init__(self, root, parent):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.root = tk, root
        self.proc = self.job = self.game = self.log = None
        self.gear = upgrade.Gear(lambda m: print(m, flush=True))
        self.halted, self.asked_gems = False, 0.0  # the user stopped the search, or it failed; last look for gems without a price
        self.place = None  # the game's x, y, width, height
        self.marks = []  # the inventory or a Ritual was just scanned: the option for the buttons that shows the result
        self.line, self.stamp, self.offset = "", None, 0
        self.status = tk.StringVar(value="Open a stash tab or Ange's shop in the game, then press the matching button.")
        self.counts = tk.StringVar()

        bar = ttk.Frame(parent, padding=8)
        bar.pack(fill="x")

        low = ttk.Frame(parent, padding=(8, 0, 8, 8))
        low.pack(fill="x")

        def button(text, command, bar=bar):
            b = ttk.Button(bar, text=text, command=command)
            b.pack(side="left", padx=(0, 6))
            return b
        self.b_folder = button("Scan the open folder", lambda: self.start("folder"))
        self.b_stash = button("Scan only the open tab", lambda: self.start("stash"))
        self.b_bag = button("Inventory", lambda: self.start("inventory"))
        self.b_read = button("1. Read shop", lambda: self.start("read"), low)
        self.b_game = button("Buttons in the game: on", self.toggle_game)
        self.b_price = button("2. Set prices", lambda: self.start("price"), low)
        self.b_one = button("Test: set one price", lambda: self.start("one"), low)
        self.b_stop = button("Stop", self.stop, low)
        ttk.Button(low, text="Log", command=lambda: desk.show(LOG)).pack(side="right")
        row = ttk.Frame(parent, padding=(8, 0, 8, 6))
        row.pack(fill="x")
        ttk.Label(row, text="Upgrades for:").pack(side="left", padx=(0, 6))
        self.who = tk.StringVar()
        self.people = ttk.Combobox(row, textvariable=self.who, width=34, state="readonly", postcommand=self.show_people)
        self.people.pack(side="left", padx=(0, 6))
        self.people.bind("<<ComboboxSelected>>", self.choose_person)
        self.b_get = ttk.Button(row, text="Download", command=lambda: self.download("sync"))
        self.b_get.pack(side="left", padx=(0, 6))
        self.b_out = ttk.Button(row, text="Sign out", command=lambda: self.download("forget"))
        self.b_out.pack(side="left", padx=(0, 6))
        ttk.Label(row, text="Build plan:").pack(side="left", padx=(6, 6))
        self.which = tk.StringVar()
        self.plans = ttk.Combobox(row, textvariable=self.which, width=26, state="readonly", postcommand=self.show_plans)
        self.plans.pack(side="left", padx=(0, 6))
        self.plans.bind("<<ComboboxSelected>>", self.choose_plan)
        ttk.Button(row, text="Suggestions", command=self.suggest).pack(side="left", padx=(0, 6))
        self.adviser = self.sheet = None
        self.told = tk.StringVar()
        ttk.Label(parent, textvariable=self.told, padding=(8, 0)).pack(fill="x")
        self.getter, self.asked_for = None, 0.0
        self.show_people()
        self.show_plans()
        ttk.Label(parent, textvariable=self.status, padding=(8, 0), wraplength=1060).pack(fill="x")
        ttk.Label(parent, textvariable=self.counts, padding=(8, 2), font=("Sans", 10, "bold"), wraplength=1060).pack(fill="x")

        box = ttk.Frame(parent, padding=8)
        box.pack(fill="both", expand=True)
        cols = {"tab": ("Tab", 70), "item": ("Item", 290), "now": ("Listed at", 100), "new": ("New price", 130),
                "result": ("Result", 150), "why": ("Based on", 330)}
        self.tree = ttk.Treeview(box, columns=list(cols), show="headings")
        for c, (text, width) in cols.items():
            self.tree.heading(c, text=text)
            self.tree.column(c, width=width, stretch=c == "why")
        for v, colour in COLOURS.items():
            self.tree.tag_configure(v, foreground=colour)
        scroll = ttk.Scrollbar(box, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", self.edit)
        sp.resettle()
        self.refresh()
        self.search_on()  # the window was closed in the middle of the searches
        self.game_on()
        self.watch()

    # ---------- character ----------

    def show_people(self):
        self.persons = {PLAYED: "", **{f"{c['name']}, {c['class']} {c['level']}, {c['league']}": c["name"]
                                       for c in sp.load(poe_account.CHARACTERS, [])}}
        chosen = sp.load(upgrade.CHOSEN, "")
        self.people["values"] = list(self.persons)
        self.who.set(next((k for k, v in self.persons.items() if v == chosen), chosen or PLAYED))
        signed = poe_account.signed_in()
        self.b_get.configure(text="Download" if signed else "Sign in to pathofexile.com")
        self.b_out.state(["!disabled" if signed else "disabled"])

    def choose_person(self, _=None):
        sp.save(upgrade.CHOSEN, self.persons.get(self.who.get(), ""))
        self.people.selection_clear()
        self.show_plans()
        if self.sheet:
            self.suggest()
        if poe_account.signed_in():
            self.download("get")

    def person(self):
        """(name, class) of the character the list stands on."""
        name = sp.load(upgrade.CHOSEN, "") or self.gear.plan.game.poll()["character"]
        known = next((c["class"] for c in sp.load(poe_account.CHARACTERS, []) if c["name"] == name), None)
        return name, known or self.gear.plan.game.levels.get(name, (None,))[0]

    def show_plans(self):
        """The local build plans, those of the character's class first."""
        name, kind = self.person()
        self.sorts = {ACTIVE: "", **{p if c == kind else f"{p} ({c})": p for p, c in advice.plans(kind)}}
        self.plans["values"] = list(self.sorts)
        mine = sp.load(upgrade.PLANS, {}).get(name, "")
        self.which.set(next((k for k, v in self.sorts.items() if v == mine), ACTIVE))

    def choose_plan(self, _=None):
        name, plan = self.person()[0], self.sorts.get(self.which.get(), "")
        if name:
            sp.save(upgrade.PLANS, {**{k: v for k, v in sp.load(upgrade.PLANS, {}).items() if k != name}, **({name: plan} if plan else {})})
        self.plans.selection_clear()
        self.suggest()

    def suggest(self):
        """The window with what to do next for the character and plan (tools/advice.py), best gain first."""
        tk = self.tk
        from tkinter import ttk
        if not self.sheet:
            self.sheet = tk.Toplevel(self.root)
            self.sheet.title("Suggestions")
            self.sheet.geometry("1240x620")
            self.sheet.protocol("WM_DELETE_WINDOW", self.close_sheet)
            self.sheet_head = tk.StringVar()
            ttk.Label(self.sheet, textvariable=self.sheet_head, padding=10, wraplength=1200, font=("Sans", 11, "bold")).pack(fill="x")
            box = ttk.Frame(self.sheet, padding=(8, 0, 8, 8))
            box.pack(fill="both", expand=True)
            cols = {"kind": ("", 70), "what": ("Do this", 430), "gain": ("What it brings", 270), "why": ("Details", 440)}
            self.rows = ttk.Treeview(box, columns=list(cols), show="headings")
            for c, (text, width) in cols.items():
                self.rows.heading(c, text=text)
                self.rows.column(c, width=width, stretch=c == "why")
            scroll = ttk.Scrollbar(box, command=self.rows.yview)
            self.rows.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            self.rows.pack(side="left", fill="both", expand=True)
            self.sheet_why = tk.StringVar()
            ttk.Label(self.sheet, textvariable=self.sheet_why, padding=10, wraplength=1200).pack(fill="x")
            self.rows.bind("<<TreeviewSelect>>", lambda _: self.sheet_why.set(
                "".join(str(self.rows.item(i, "values")[3]) for i in self.rows.selection()[:1])))
        if self.adviser and self.adviser.poll() is None:
            self.adviser.terminate()
        self.sheet_head.set("Path of Building is working it out…")
        self.rows.delete(*self.rows.get_children())
        self.sheet_why.set("Click a line to read all of its details.")
        self.adviser = desk.child([desk.PLAIN, ROOT / "tools/advice.py"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def close_sheet(self):
        if self.sheet:
            self.sheet.destroy()
        self.sheet = None

    def watch_advice(self):
        if not self.adviser or self.adviser.poll() is None:
            return
        self.adviser = None
        said = sp.load(advice.ANSWER, {"error": "No answer"})
        if not self.sheet:
            return
        if said.get("error"):
            self.sheet_head.set(said["error"])
            return
        self.sheet_head.set(f"{said['class']}, level {said['level']}, against {said['plan']}, {said['stage']}\n" + ".  ".join(said["notes"]))
        for r in said["rows"]:
            self.rows.insert("", "end", values=(r["kind"], r["what"], r["gain"] or "-", r["why"]))

    def download(self, what):
        """tools/poe_account.py: "sync" may open the browser for the sign-in, "get" never does."""
        if self.getter and self.getter.poll() is None:
            if what != "get":
                return
            self.getter.terminate()  # another character was chosen meanwhile
        self.asked_for = time.time()
        self.told.set({"sync": "Asking pathofexile.com…", "get": "Downloading the character…"}.get(what, ""))
        self.getter = desk.child([desk.PLAIN, "-u", ROOT / "tools/poe_account.py", what], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.heard = desk.Lines(self.getter.stdout)

    def watch_download(self):
        """Show what the download says. By itself it runs again after a level-up, and every few minutes while the game is on."""
        if self.getter:
            ended = self.getter.poll() is not None
            lines = [l for l in self.heard.take() if l.strip()]
            if lines:
                self.told.set(lines[-1][:120])
            if ended:
                self.getter = None
                self.show_people()
                self.show_plans()
                if self.sheet and any("up to date" in l for l in lines):
                    self.suggest()
        elif time.time() - max(self.asked_for, poe_account.load().get("checked", 0)) > AUTO_GET and (
                playing() or self.gear.old()) and poe_account.signed_in():
            self.download("get")

    # ---------- jobs ----------

    def start(self, job):
        if self.proc and self.job == "search" and job != "search":
            self.end(self.proc)  # goes on after the reading or pricing
            self.proc = None
            self.log.close()
        if self.proc:
            return
        self.halted = False
        if job != "search":
            self.game_off()  # its buttons would be in the way
        LOG.parent.mkdir(parents=True, exist_ok=True)
        self.line = ""
        self.log = open(LOG, "a")
        self.log.write(f"\n== {time.strftime('%F %T')} {job}\n")
        self.log.flush()
        self.offset = self.log.tell()
        cmd, text = JOBS[job]
        self.proc = desk.child(cmd, stdout=self.log, stderr=subprocess.STDOUT)
        self.job = job
        self.status.set(text + (" meanwhile." if job == "search" else ": hands off mouse, keyboard and pad… (Esc stops it)"))
        self.buttons()

    def shortcut(self, key):
        """Nothing: a window opened before 2026-12-28 still sends the old Ctrl shortcuts."""

    def pad_scan(self, job="folder"):
        """Left trigger + R3 or a button in the game: scan; stops a run that holds the mouse."""
        if self.job not in (None, "search"):
            self.stop()
        else:
            self.start(job)

    # ---------- buttons in the game ----------

    def game_on(self):
        """tools/game_buttons.py draws them and prints which one was pressed."""
        if self.game or sp.load(NO_BUTTONS, False):
            return
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG.with_name("buttons.log"), "a") as log:
            self.game = desk.child([PY, "-u", ROOT / "tools/game_buttons.py", *self.marks], stdout=subprocess.PIPE, stderr=log)
        self.marks, self.started = [], time.time()
        self.presses = desk.Lines(self.game.stdout)
        self.listen()

    def listen(self):
        """Look for a press twenty times a second, as long as the process runs."""
        self.pressed()
        if self.game:
            self.ear = self.root.after(50, self.listen)

    def game_off(self):
        if self.game:
            self.root.after_cancel(self.ear)
            self.end(self.game)
            self.game = None

    def toggle_game(self):
        sp.save(NO_BUTTONS, bool(self.game))
        self.game_off() if self.game else self.game_on()
        self.buttons()

    def pressed(self):
        lines = self.presses.take()
        if not lines:
            return
        with open(LOG.with_name("buttons.log"), "a") as log:
            log.writelines(f"{time.strftime('%F %T')} {l}\n" for l in lines)
        for l in lines:
            if l.startswith("window "):
                self.place = [int(v) for v in l.split()[1:]]
            if l in PRESSED and self.job in (None, "search"):
                self.start(PRESSED[l])
                return  # the process with the buttons is gone now

    end = staticmethod(desk.end)

    def search_on(self):
        """Look up what has no price yet, items and runic gems."""
        plan = sp.load(sp.PLAN, None)
        if self.proc or not plan:
            return
        self.for_items = any(not e["verdict"] for e in plan["items"])
        if self.for_items or gems.due(plan["league"]):
            self.start("search")

    def stop(self):
        """Stop the running job; with nothing running, go on with the searches."""
        if self.proc and self.proc.poll() is None:
            self.job = "stopped"
            desk.end(self.proc, wait=0)
        else:
            self.search_on()

    def buttons(self):
        items = plan_items()

        def on(b, yes):
            b.state(["!disabled"] if yes else ["disabled"])
        free = self.job in (None, "search")  # no job that uses the mouse
        todo = any(e["todo"] for e in items)
        left = any(not e["verdict"] for e in items)
        on(self.b_folder, free)
        on(self.b_bag, free)
        on(self.b_stash, free)
        on(self.b_read, free)
        on(self.b_price, free and todo)
        on(self.b_one, free and todo)
        self.b_game.configure(text=f"Buttons in the game: {'off' if sp.load(NO_BUTTONS, False) else 'on'}")
        on(self.b_game, free)
        self.b_stop.configure(text="Stop" if self.proc or not left else "Continue search")
        on(self.b_stop, bool(self.proc) or left)

    def watch(self):
        if self.proc:
            with open(LOG, errors="replace") as f:
                f.seek(self.offset)
                lines = [l.strip() for l in f if l.strip()]
            if lines:
                self.line = lines[-1]
                self.status.set(self.line[:220])
            if self.proc.poll() is not None:
                self.finished(self.proc.returncode)
        changed = max((ROOT / "tools" / f"{n}.py").stat().st_mtime for n in ("game_buttons", "shop_drive", "guide", "rewards", "currency", "gems"))
        if self.game and (self.game.poll() is not None and time.time() - self.started > 10 or self.started < changed < time.time() - 3):
            self.game_off()
            self.game_on()
        if not self.proc and not self.halted and time.time() - self.asked_gems > 5:  # the Expedition offered a new gem
            self.asked_gems = time.time()
            self.search_on()
        self.refresh()
        self.watch_download()
        self.watch_advice()
        self.timer = self.root.after(1000, self.watch)

    def finished(self, code):
        job, self.proc, self.job = self.job, None, None
        self.log.close()
        self.refresh(force=True)
        self.marks = [] if code else {"inventory": ["--marks"], "ritual": ["--rewards"]}.get(job, [])
        self.game_on()
        self.halted = job == "stopped" or bool(code)
        if job == "stopped":
            self.status.set("Stopped.")
            return
        if code:
            text = self.line.removeprefix("STOP ") if self.line.startswith("STOP ") else f"Failed, see the log: {self.line}"
            self.status.set(text)
            self.popup("Stopped: you can play again", text, bad="Stopped with Esc" not in text)
        elif job in ("inventory", "ritual"):
            self.status.set(self.line)  # the marks say it all: no popup over the game
        elif job in ("read", "stash", "folder"):
            self.popup("Done: you can play again", f"{self.line}\nPrices are being looked up; press Prices above the tab to see them.",
                       seconds=8)
        elif job == "search" and not self.for_items:
            self.status.set("The prices of the runic gems are up to date.")
        elif job == "search":
            self.popup("Prices are ready", f"{self.counts.get()}\nPress Prices above a stash tab to see them in the game, or open "
                                           "Ange's shop and press 2. Set prices.")
        else:
            self.popup("Done: you can play again", self.line)
        if job != "search":
            self.search_on()

    def popup(self, title, text, bad=False, seconds=20):
        """Over the game, without taking focus; click to close. Also a desktop notification, which stays in history."""
        desk.notify(title, text)
        tk = self.tk
        win = tk.Toplevel(self.root, bg="#b91c1c" if bad else "#15803d", padx=3, pady=3)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        body = tk.Frame(win, bg="#1c1917", padx=24, pady=14)
        body.pack()
        tk.Label(body, text=title, bg="#1c1917", fg="white", font=("Sans", 18, "bold")).pack()
        tk.Label(body, text=text, bg="#1c1917", fg="#e7e5e4", font=("Sans", 12), wraplength=700).pack()
        win.update_idletasks()
        # top centre of the game
        x, y, w, _ = self.place or (0, 0, win.winfo_screenwidth(), 0)
        win.geometry(f"+{x + w // 2 - win.winfo_reqwidth() // 2}+{y + 60}")
        for w in (win, body, *body.winfo_children()):
            w.bind("<Button-1>", lambda _: win.destroy())
        win.deiconify()
        win.after(seconds * 1000, win.destroy)

    # ---------- table ----------

    def refresh(self, force=False):
        try:
            stamp = sp.PLAN.stat().st_mtime_ns, self.gear.state()
        except OSError:
            stamp = 0, self.gear.state()
        if stamp == self.stamp and not force:
            return
        items = plan_items()
        self.gear.look([e["text"] for e in items])
        self.stamp = stamp[0], self.gear.state()
        marks = {e["text"]: self.gear.mark(e["text"]) for e in items}
        top = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        for i, e in enumerate(items):
            in_stash = e.get("place") == "stash"
            note = f"{e['note'][0]} {e['note'][1]}" if e["note"] else f"{e['tribute']} tribute" if e.get("tribute") else (
                "-" if in_stash or e.get("place") == "ritual" else "not priced")
            build = marks[e["text"]]
            fate = "SALVAGE" if sp.salvage(e) else e["verdict"]
            new = {"PRICE": f"{e['amount']} {e['currency']}" + ("" if e["todo"] or e["result"] else " (keep)"),
                   "VENDOR": "vendor", "CHECK": "check by hand", "BASE": "white base", "ERROR": "search failed",
                   "SALVAGE": "salvage"}.get(fate, "…")
            if e.get("place") == "ritual" and e["value"] is not None:  # not the user's yet: what it is worth, whatever that is
                new = f"{e['value']:.3g} exalted"
            self.tree.insert("", "end", iid=str(i), tags=("BUILD" if build else fate or "",),
                             values=(e.get("label") if in_stash and e.get("label") else
                                     "ritual" if e.get("place") == "ritual" else f"{'stash' if in_stash else 'shop'} {e['tab'] + 1}", (build[0] + "  " if build else "") + e["title"], note, new,
                                     e["result"], build[1] if build else e["why"]))
        self.tree.yview_moveto(top)

        def n(place, test):
            return sum(e.get("place", "shop") == place and bool(test(e)) for e in items)

        def vendor(e):
            return e["verdict"] == "VENDOR" and not sp.salvage(e)
        parts = []
        if n("shop", lambda e: True):
            parts.append(f"Shop: {n('shop', lambda e: e['todo'])} new prices, "
                         f"{n('shop', vendor)} for the vendor, {n('shop', sp.salvage)} to salvage")
        if n("stash", lambda e: True):
            parts.append(f"Stash: {n('stash', lambda e: e['verdict'] == 'PRICE')} worth listing, "
                         f"{n('stash', vendor)} for the vendor, {n('stash', sp.salvage)} to salvage")
        own = [e for e in items if e.get("place") != "ritual"]
        if n_build := sum(bool(marks[e["text"]]) for e in own):
            parts.append(f"{n_build} for your character")
        if items and (note := self.gear.note()):
            parts.append(note)
        if items:
            parts.append(f"{sum(e['verdict'] in ('CHECK', 'ERROR') for e in own)} to check by hand")
        if left := sum(not e["verdict"] for e in items):
            parts.append(f"{left} still to look up")
        self.counts.set("   |   ".join(parts))
        self.buttons()

    def edit(self, event):
        from tkinter import simpledialog
        row = self.tree.identify_row(event.y)
        if not row or self.proc:  # a running job writes the plan
            return
        plan = sp.load(sp.PLAN, None)
        e = plan["items"][int(row)]
        now = str(e["amount"] or "") if e["verdict"] == "PRICE" else "v" if e["verdict"] == "VENDOR" else ""
        text = simpledialog.askstring("Price", f"{e['title']}\n\nPrice in exalted, v = vendor, empty = leave it alone",
                                      initialvalue=now, parent=self.root)
        if text is None or self.proc:
            return
        text = text.strip().lower()
        if text.isdigit() and int(text) > 0:
            e.update(verdict="PRICE", value=float(text), why="set by hand", result="", amount=int(text),
                     currency="exalted", todo=e.get("place") != "ritual" and e["note"] != [int(text), "exalted"])
        elif text in ("v", ""):
            e.update(verdict="VENDOR" if text else "CHECK", why="set by hand", result="", amount=None, currency=None,
                     todo=False)
        else:
            return
        sp.save(sp.PLAN, plan)
        cache = sp.load(sp.CACHE, {})
        sp.by_hand(cache, plan["league"], e)
        sp.save(sp.CACHE, cache)
        self.refresh(force=True)

    def idle(self):
        """Nothing runs that a new panel would cut off (searches go on where they stopped)."""
        return self.job in (None, "search")

    def retire(self):
        """Make way for a new panel after a code change."""
        self.root.after_cancel(self.timer)
        self.close_sheet()
        self.game_off()
        for proc in (self.proc, self.getter, self.adviser):
            if proc and proc.poll() is None:
                self.end(proc)

    def close(self):
        for proc in (self.proc, self.game):
            if proc and proc.poll() is None:
                desk.end(proc)
