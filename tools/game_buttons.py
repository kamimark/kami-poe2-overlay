#!/usr/bin/env python3
"""Buttons over the game's own windows, for the mouse. Kami PoE2 Overlay runs this and does what it prints.

  stash or Ange's shop, above the tab's name: "Scan tab", "Scan all tabs" of the open folder, "Prices"
  inventory, below its grid: "Scan inventory", "Marks"
  a Ritual's rewards, below their grid: "Scan rewards", "Prices"
  the Expedition's reward list: no button, the prices come by themselves (tools/rewards.py)

"Prices" and "Marks" are off until pressed and go off by themselves after LASTS seconds. What they show is drawn once, when
they are switched on or another tab comes up, and stays still: no redrawing while the user looks at it.

  .venv/bin/python tools/game_buttons.py [--marks | --rewards]     # the inventory or a Ritual was just scanned, show the result
Prints "tab", "inventory", "ritual" or "folder" for a pressed scan button, "window x y w h" for the game's place; everything else starts with "#".
"""
import copy, sys, time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guide  # noqa: E402
import rewards  # noqa: E402
import shop_drive as drive  # noqa: E402
import shop_price as sp  # noqa: E402
from desk import game  # noqa: E402

LASTS = 180
ROW = (-317, 85)  # first button of the stash's row, as in shop_drive.REF; Ange's shop has it SHOP_SHIFT further right
BELOW = 5.38      # the inventory's buttons, in cells below the grid's top; left and right of the gold
MOUSE_ROW = (.7, 12.85)  # the stash's row with mouse and keyboard: under the grid, in cells from its corner
MOUSE_GOLD = 2.1  # with mouse and keyboard the gold is on the left: both buttons go right of it, this many cells from the grid's left
RITUAL_ROW, RITUAL_LINE = 10.32, 12.9  # the Ritual's buttons and the line with the best reward, in cells below the grid's top
HIGH = 32
SCAN, SHOW, SHOWN = "#c8a45c", "#8a8580", "#22c55e"


def say(m):
    print("#", m, flush=True)


class Button(game.Pane):
    """A Pane that takes clicks, but never the focus."""

    def __init__(self):
        self.shown, self.width = None, 0
        super().__init__(clicks=True)

    def show(self, x, y, text, colour):
        if self.shown != (x, y, text, colour):
            img = face(text, colour)
            self.paint(x, y, img)
            self.shown, self.width = (x, y, text, colour), img.width

    def hide(self):
        if self.shown:
            self.clear()
            self.shown = None

    def pressed(self):
        return super().pressed() and bool(self.shown)


def face(text, colour):
    from PIL import Image, ImageDraw
    f = guide.font(16)
    img = Image.new("RGB", (int(f.getlength(text)) + 28, HIGH), guide.INK)
    d = ImageDraw.Draw(img)
    d.text((img.width / 2, HIGH / 2), text, fill=guide.WHITE, font=f, anchor="mm")
    d.rectangle((0, 0, img.width - 1, HIGH - 1), outline=colour, width=2)
    return img


def drawable(entries, a, grid):
    """The entries to put a frame on: in their place, or, where most others are, under a tooltip."""
    sure = {id(e) for e in drive.in_place(entries, a, grid)}
    if len(sure) < len(entries) / 2:
        return [e for e in entries if id(e) in sure]
    gone = drive.empty_cells(a, grid)
    hidden = {q for q in drive.occupied(a, grid) if not drive.item_background(a, grid, *q)} - gone
    return [e for e in entries if id(e) in sure
            or not any(tuple(c) in gone for c in e["cells"]) and any(tuple(c) in hidden for c in e["cells"])]


class Switch:
    """"Prices" or "Marks": on for a while, its frames drawn once for what is on screen."""

    def __init__(self, name):
        self.name, self.until, self.drawn = name, 0.0, None
        self.frames, self.line = drive.Frames(), game.Pane()

    @property
    def on(self):
        return time.monotonic() < self.until

    def flip(self, on=None):
        self.until = time.monotonic() + LASTS if (not self.on if on is None else on) else 0.0
        self.hide()

    def hide(self):
        if self.drawn is not None:
            self.frames.clear()
            self.line.clear()
            self.drawn = None

    def draw(self, key, grid, tags, text, at):
        self.frames.show(grid, tags)
        self.line.paint(*at, guide.chip(text)) if text else self.line.clear()
        self.drawn = key
        say(f"{self.name}: {len(tags)} frames" + (f", {text}" if text else ""))


class Tab:
    """The stash or shop tab on screen: where, which one of the plan, its folder."""

    def __init__(self):
        self.close()
        self.group, self.unseen = None, 0  # drive.open_group(), and for how many looks it was not to be seen

    def close(self):
        self.grid = self.head = self.place = self.key = None
        self.mine, self.since, self.missed = [], 0.0, 0

    def look(self, a, geo):
        found = drive.shop_grid(a, geo)
        if self.grid:
            head = drive.header(a, geo, self.grid)
            same = (np.abs(head - self.head).max(axis=2) > 40).sum() < 12
            if same or self.mine and len(drive.in_place(self.mine, a, self.grid, [e["cells"] for e in self.mine])) > 0.3 * len(self.mine):
                self.missed = 0  # still there, with a tooltip over the lines or the name
                return
            if not found:
                self.missed += 1
                if self.missed > 1:
                    self.close()
                return
        if not found:
            return
        self.grid, self.place, self.since, self.missed = found, drive.place_of(geo, found, a), time.monotonic(), 0
        self.head = drive.header(a, geo, found)
        self.find(a, geo)

    def find(self, a, geo):
        """Which tab of the plan is it?"""
        plan, n = sp.load(sp.PLAN, None) or {"items": []}, self.grid[3]
        real = {(c, r) for r in range(n) for c in range(n) if drive.item_background(a, self.grid, c, r)}
        hidden = set(drive.occupied(a, self.grid)) - real
        if drive.is_mouse(geo, self.grid):
            self.mine = drive.tab_by_items(plan["items"], a, self.grid, self.place) or []
        else:
            self.mine = drive.best_tab(plan["items"], real, hidden, self.place, drive.head_code(a, geo, self.grid), plan.get("heads", {})) or []
        self.key = (self.place, self.mine[0]["tab"]) if self.mine else None
        self.left = sum(not e["verdict"] for e in self.mine)
        drive.GEAR.look([e["text"] for e in plan["items"]])

    def folder(self, a, geo):
        """(button text, colour) for the open folder, or None."""
        if self.grid and drive.is_mouse(geo, self.grid):  # its list of tabs is another one
            self.group = None
            return None
        group = drive.open_group(a, geo)
        self.unseen = 0 if group else self.unseen + 1  # a tooltip may lie over the list for a moment
        self.group = group or (self.group if self.unseen < 4 else None)
        if not self.group:
            return None
        place, rows, _, y = self.group
        if rows:
            return f"Scan all {len(rows)} tabs", SCAN
        if group and place == "stash" and not self.grid and drive.on_folder(a, geo, y):
            return "Unfold the folder to scan all of it", SHOW
        return None


class Screen:
    """Everything this draws over the game."""

    def __init__(self, marks=False, rewards=False):
        self.buttons = {n: Button() for n in ("tab", "folder", "prices", "inventory", "marks", "ritual", "rewards")}
        self.rewards, self.altar, self.altar_since, self.altar_missed = Switch("rewards"), None, 0.0, 0
        self.gone = self.gone_seen = frozenset(), False  # drive.replaced(): for good, and at the last look
        if rewards:
            self.rewards.flip(True)
        self.prices, self.marks = Switch("prices"), Switch("marks")
        self.tab, self.bag, self.bag_missed = Tab(), None, 0
        self.bag_since, self.busy = 0.0, False
        if marks:
            self.marks.flip(True)

    def look(self, a, geo):
        """One round: what is open, and what belongs over it. True when anything is."""
        self.tab.look(a, geo)
        grid = self.tab.grid
        if grid and drive.covered_up(a, geo, grid):  # another window lies over the game
            self.tab.close()
            grid = None
        folder = self.tab.folder(a, geo)
        row = []
        if grid:
            row.append(("tab", "Scan tab", SCAN))
        if folder:
            row.append(("folder", *folder))
        if self.tab.mine:
            row.append(("prices", f"Prices: {'on' if self.prices.on else 'off'}", SHOWN if self.prices.on else SHOW))
        place = self.tab.place or (self.tab.group or ("stash",))[0]
        shift = drive.SHOP_SHIFT if place == "shop" else 0
        x, y = (int(v) for v in geo.at(ROW[0] + shift, ROW[1]))
        if grid and drive.is_mouse(geo, grid):
            x, y = (round(v + n * grid[2] * grid[3] / drive.N) for v, n in zip(grid, MOUSE_ROW))
        self.place(("tab", "folder", "prices"), row, x, y)
        self.draw_prices(a)

        bag = drive.bag_grid(a, geo)
        self.bag_missed = 0 if bag else self.bag_missed + 1
        if bag and (not self.bag or abs(bag[1] - self.bag[1]) > 9):
            self.bag, self.bag_since = bag, time.monotonic()
        elif self.bag_missed > 1:  # one look may fail: a tooltip hides the lines
            self.bag = None
        if self.bag and drive.bag_covered(a, self.bag):
            self.bag = None
        items = (sp.load(drive.BAG, None) or {"items": []})["items"] if self.bag else []
        x, y = (self.bag[0], round(self.bag[1] + BELOW * self.bag[2])) if self.bag else (0, 0)
        marks_x = x + round(8.25 * geo.cell)
        if self.bag and drive.is_mouse(geo, self.bag):
            x += round(MOUSE_GOLD * self.bag[2])
            marks_x = x + face("Scan inventory", SCAN).width + 8
        self.place(("inventory",), [("inventory", "Scan inventory", SCAN)] if self.bag else [], x, y)
        self.place(("marks",), [("marks", f"Marks: {'on' if self.marks.on else 'off'}", SHOWN if self.marks.on else SHOW)] if items else [],
                   marks_x, y)
        self.draw_marks(a, items)
        self.look_ritual(a, geo)
        return bool(grid or folder or self.bag or self.altar)

    def look_ritual(self, a, geo):
        found = None if self.tab.grid else drive.ritual_grid(a, geo)  # at 16:9 the lines of a quad tab fit, too
        self.altar_missed = 0 if found else self.altar_missed + 1
        if found and not self.altar:
            self.altar, self.altar_since = found, time.monotonic()
        elif self.altar_missed > 1:  # one look may fail: a tooltip hides the lines
            self.altar = None
        if self.altar and drive.ritual_covered(a, self.altar):
            self.altar = None
        plan = (sp.load(sp.PLAN, None) or {"items": []}) if self.altar else {"items": []}
        items = [e for e in plan["items"] if e.get("place") == "ritual"]
        x, y = (self.altar[0] + round(1.2 * self.altar[2]), round(self.altar[1] + RITUAL_ROW * self.altar[2])) if self.altar else (0, 0)
        row = [("ritual", "Scan rewards", SCAN)] if self.altar else []
        if items:
            row.append(("rewards", f"Prices: {'on' if self.rewards.on else 'off'}", SHOWN if self.rewards.on else SHOW))
        self.place(("ritual", "rewards"), row, x, y)
        self.draw_rewards(a, items)

    def draw_rewards(self, a, items):
        """Drawn again when a price has come in, unlike the others, as the user waits for it, and when rewards were bought or rerolled."""
        s = self.rewards
        if not s.on or not self.altar:
            s.hide()
            return
        if not items:
            return
        drive.GEAR.look([e["text"] for e in items])
        seen = drive.replaced(items, a, self.altar)
        if seen:
            if seen == self.gone_seen:  # twice the same: not just a tooltip on its way
                self.gone = seen
            self.gone_seen = seen
        gone, other = self.gone
        key = [(e["text"], e["cells"], e["value"], e["verdict"], bool(drive.GEAR.mark(e["text"])), i in gone) for i, e in enumerate(items)] + [other]
        if s.drawn == key or not self.ready(s, self.altar_since):
            return
        here = [e for i, e in enumerate(items) if i not in gone]
        left = sum(not e["verdict"] for e in here)
        best = max((e for e in here if drive.per_tribute(e)), key=drive.per_tribute, default=None)
        text = "; ".join(t for t in (
            best and f"Most for the tribute: {best['title']}, {drive.worth(best['value'])} for {best['tribute']:,}",
            left and f"{left} still being looked up",
            (not here or other) and "New rewards: press Scan rewards") if t)
        s.draw(key, self.altar, drive.ritual_tags(here), text, (self.altar[0], self.altar[1] + round(RITUAL_LINE * self.altar[2])))

    def place(self, names, row, x, y):
        shown = {n for n, *_ in row}
        for n in names:
            if n not in shown:
                self.buttons[n].hide()
        for n, text, colour in row:
            self.buttons[n].show(x, y, text, colour)
            x += self.buttons[n].width + 8

    def ready(self, switch, since):
        """The game loads the item pictures after the tab; the upgrades take a few seconds after a scan."""
        worker = drive.GEAR.worker
        late = LASTS - (switch.until - time.monotonic()) > 8
        return time.monotonic() - since > 0.6 and (late or not (worker and worker.is_alive()))

    def draw_prices(self, a):
        s, tab = self.prices, self.tab
        if not s.on or not tab.key or s.drawn not in (None, tab.key):
            s.hide()
        if s.on and tab.key and s.drawn is None and self.ready(s, tab.since):
            x, y, cell, n = tab.grid
            tags = [(e["cells"], *tag) for e in drawable(tab.mine, a, tab.grid) if (tag := drive.tag_of(e))]
            text = f"{tab.left} of these are still being looked up" if tab.left else None if tags else "Nothing to change in this tab"
            s.draw(tab.key, tab.grid, tags, "  ".join(t for t in (text, drive.GEAR.note()) if t), (x, y + cell * n + 14))

    def draw_marks(self, a, items):
        s = self.marks
        if not s.on or not self.bag or s.drawn not in (None, self.bag[1]):
            s.hide()
        if s.on and self.bag and items and s.drawn is None:
            drive.GEAR.look([e["text"] for e in items])
            if not self.ready(s, self.bag_since):
                return
            local = (0, 0, self.bag[2], drive.N)
            here = drawable(items, drive.bag_view(a, self.bag), local)
            tags = [(e["cells"], *tag) for e in here if (tag := drive.bag_tag(e))]
            sold = sum(t[1] != drive.BUILD for t in tags)
            text = f"{sold} to vendor or salvage: the rest goes to the Trash tabs" if sold else "Nothing for the vendor here: all to the Trash tabs"
            view, known = drive.bag_view(a, self.bag), {tuple(c) for e in here for c in e["cells"]}
            if any((c, r) not in known and drive.item_background(view, local, c, r) for c in range(drive.N) for r in range(drive.BAG_ROWS)):
                text = (f"{sold} to vendor or salvage. " if sold else "") + "Some items aren't scanned yet: press Scan inventory"
            s.draw(self.bag[1], self.bag, tags, text, (self.bag[0], self.bag[1] - 44))

    def clear(self):
        for b in self.buttons.values():
            b.hide()
        self.prices.hide()
        self.marks.hide()
        self.rewards.hide()
        self.tab.close()
        self.bag = self.altar = None

    def wait(self, seconds):
        """Wait for a press; True when there was one."""
        end = time.monotonic() + seconds
        while True:
            for name, b in self.buttons.items():
                if b.pressed():
                    self.press(name)
                    return True
            left = end - time.monotonic()
            if left <= 0:
                return False
            game.wait_press(self.buttons.values(), left)

    def press(self, name):
        if name == "prices":
            self.prices.flip()
            if self.prices.on:
                self.tab.close()  # what the plan says now
        elif name == "marks":
            self.marks.flip()
        elif name == "rewards":
            self.rewards.flip()
        elif not self.busy and self.buttons[name].shown[3] == SCAN:
            self.busy = True  # the window ends this process and starts the scan
            x, y, *_ = self.buttons[name].shown
            self.buttons[name].show(x, y, "Starting…", SHOWN)
            print(name, flush=True)


def anything(geo):
    """Is the inventory on screen? The stash and the shop never open without it, and looking at its place alone is cheap."""
    for place in ("bag", "bag_mouse"):
        x, y, cell = geo.corner(place)
        x, y = int(x) - 10, int(y) - 10
        here = copy.copy(geo)
        here.cx, here.left, here.right, here.top = geo.cx - x, geo.left - x, geo.right - x, geo.top - y
        w = min(round(drive.N * cell) + 24, geo.window[0] + geo.window[2] - x)
        a = game.area(x, y, w, round((drive.BAG_ROWS + .8) * cell) + 24).astype(np.int16)
        near = ("bag", "bag2") if place == "bag" else (place,)
        if any(drive.fit_grid(a, here, p, least=3.5, rows=drive.BAG_ROWS) for p in near):
            return True
    return False


def main():
    game.setup()
    drive.FAST = True
    screen, geo, open_ = Screen("--marks" in sys.argv, "--rewards" in sys.argv), None, True
    checked, prices = 0, rewards.Rewards()
    say("ready")
    while True:
        try:
            if not geo:
                window = drive.window_state()[1]
                if not window:
                    time.sleep(3)
                    continue
                geo = drive.Geometry(window, game.render_size())
                print("window", *window, flush=True)  # where the popups belong
            if screen.busy:
                screen.wait(3)
                screen.busy = False
            if prices.look(geo, game.area):
                screen.clear()
                screen.wait(0.15)
                continue
            open_ = (open_ or anything(geo)) and screen.look(drive.grab(geo), geo)
            checked = checked if open_ else checked + 1
            if checked % 60 == 1:
                prices.load()
            if checked > 20:  # now and then: has the window moved?
                window, checked = drive.window_state()[1], 0
                geo = geo if window == list(geo.window) else None
        except Exception as e:  # closed, resized, or only half there yet
            say(f"waiting for the game ({e!r})")
            screen.clear()
            prices.clear()
            geo = None
            time.sleep(2)
            continue
        screen.wait(0.2 if open_ else 0.5)


if __name__ == "__main__":
    main()
