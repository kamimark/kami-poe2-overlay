#!/usr/bin/env python3
"""Hands and eyes for Ange's shop and the stash: reads items, sets the planned prices. What is drawn over the game: tools/game_buttons.py.

  .venv/bin/python tools/shop_drive.py read            # shop open: all tabs -> items/shop/plan.json
  .venv/bin/python tools/shop_drive.py price [--one]   # shop open: set the plan's prices (--one: a single item)
  .venv/bin/python tools/shop_drive.py stash           # stash tab open: that tab -> added to the plan
  .venv/bin/python tools/shop_drive.py folder          # stash or shop folder open and unfolded: all of its tabs
  .venv/bin/python tools/shop_drive.py inventory       # inventory open: a fast look at what is for the vendor
  .venv/bin/python tools/shop_drive.py ritual          # the Ritual's Favours open: what each reward is worth and costs
  .venv/bin/python tools/shop_drive.py look shot.png   # print what it recognises in a screenshot

Setting a price: hover, copy, right-click (the game's price dialog; locked items open none), read the dialog, set the
amount, read it again, and only if amount and currency are right press List Item, then copy the item and compare its
note. Any mismatch stops the run. Keys and clicks go out only while the game is the active window.
Esc ends every run that holds the mouse and keyboard.
"""
import base64, io, json, os, re, signal, sys, tempfile, time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desk  # noqa: E402
import guide  # noqa: E402
import inv_scan as inv  # noqa: E402
import item_review as ir  # noqa: E402
import shop_price as sp  # noqa: E402
import upgrade  # noqa: E402
from desk import game  # noqa: E402

BAG_ROWS = 5  # the inventory's grid is 12 x 5
BAG = sp.SHOP / "inventory.json"  # the items of the last inventory scan
N = 12  # cells per side; a quad stash tab has 24 in the same space
# Render height 1440, x from the centre: grid corner, cell; tab list strip; chat panel. Measured at render 3440x1366.
REF = {"grid": (-897.1, 227.7), "stash": (-971.0, 227.7), "cell": 72.0, "tabs": (-1140, -935, 230, 900), "chat": (780, 1500, 560, 1140),
       "bag": (257, 880), "bag2": (257, 935),  # corner of the inventory's grid, 12 x 5; the same on the atlas map
       "names": (-1168, -1030, 248, 1200), 
       "folder": (-680, -400, 78, 126)}  # stash: tab list text, and the title of an open tab's folder
# With mouse and keyboard the inventory hangs on the right edge of the picture and the stash on the left one: x of the grid's corner
# from there, y. The cells are a little smaller. Measured at render 3440x1440.
# A second row of tabs pushes the grid down: in Ange's shop always, in the stash inside a folder.
MOUSE = {"bag_mouse": (-864.7, 786.8), "stash_mouse": (22.5, 167.5), "low_mouse": (22.5, 215.5)}
# The rewards of a Ritual ("Favours") lie in the middle, x from the centre: known for mouse and keyboard only. Measured at render 3440x1440.
RITUAL = (-872, 355)
RITUAL_ROWS = 10
MOUSE_GRIDS = ("stash_mouse", "low_mouse")
MOUSE_TITLE = (340, 78, 550, 110)  # "Stash" or "Merchant", dark on gold, from the left edge
MOUSE_ROW = (24, 864, 204, 210)    # the second row of tabs, x and y, below the names
MOUSE_CELL = {"bag_mouse": 70.2, "stash_mouse": 70.0, "low_mouse": 70.0}
MOUSE_TABS = (0, 126, 780, 166)  # the bar with the tabs' names, from the left edge; below the open one is no gap
BAGS = ("bag", "bag2", "bag_mouse")
SHOP_SHIFT = 72  # everything in the panel of Ange's shop is one cell further right than in the stash
FOLD_ICON = (-1209, -1178)  # x of the picture left of a folder's name
ROW = {"first": 52.7, "step": 60.9, "x": (-1130, -1010), "arrow": (-996, -983), "edge": (-1232.5, -1226.5)}  # tabs under an unfolded stash folder
# The controller mode's "Set Item Price" dialog: areas to read, points to click, as they are for an item three cells
# high (title at TITLE_Y). For other heights the dialog grows or shrinks around its middle: see dialog().
TITLE_Y = 451
DIALOG = {"title": (-600, -330, 350, 600), "currency": (-585, -400, 842, 872), "amount": (-497, -431, 910, 940),
          "list": (-463.8, 977), "down": (-538.7, 924.5), "up": (-394, 924.5), "down+": (-585, 924.5),
          "up+": (-344.7, 924.5), "field": (-463.8, 924.5), "drop": (-463.8, 856), "options": (-600, -330, 872, 1420)}
TILE = {"x": -946.7, "y": 289.9, "dx": 284.3, "dy": 339.0, "side": 249}  # stash folder view: 3 x 3 tab thumbnails
CURRENCY = {"exalted": "Exalted Orb", "divine": "Divine Orb", "chaos": "Chaos Orb", "alch": "Orb of Alchemy",
            "annul": "Orb of Annulment", "regal": "Regal Orb", "vaal": "Vaal Orb", "mirror": "Mirror of Kalandra"}
LEAVING = False  # the run is ending
ESC = None  # the armed EscStop of a run that drives the game
GUIDE = None  # tells the user over the game what such a run is doing
SHOT = Path(tempfile.gettempdir()) / "poe2-shop.png"


def tell(step, detail="", part=None):
    """Show the user which step the run is at."""
    if GUIDE:
        GUIDE.step(step, detail, part)


class Stop(Exception):
    """End the run and tell the user why."""


class Gone(Stop):
    """The game's window closed or changed size."""


class Escaped(BaseException):
    """The user pressed Esc. Not an Exception: no "except Exception" on the way may swallow it."""


def on_escape(*_):
    if not LEAVING:
        raise Escaped("Stopped with Esc")


def insist():
    """Esc was pressed: ask again until the run really ends."""
    while not LEAVING:
        desk.interrupt()
        time.sleep(0.5)


# ---------- eyes ----------

class Geometry:
    """Render pixels (height 1440, x from the centre) -> screen pixels."""

    def __init__(self, window, render):
        wx, wy, ww, wh = window
        rw, rh = render
        self.window = window
        fit = min(ww / rw, wh / rh)  # gamescope scales the render to fit the window, centred
        self.k = rh / 1440 * fit
        self.cx, self.top = wx + ww / 2, wy + (wh - rh * fit) / 2
        self.left, self.right = self.cx - rw * fit / 2, self.cx + rw * fit / 2
        self.cell = REF["cell"] * self.k
        self.dialog = 0  # see dialog()

    def at(self, x, y):
        return self.cx + x * self.k, self.top + y * self.k

    def corner(self, place):
        """(x, y, cell) of the place's item grid on screen."""
        if place == "ritual":
            return *self.at(*RITUAL), MOUSE_CELL["bag_mouse"] * self.k
        if place in MOUSE:
            x, y = MOUSE[place]
            return (self.right if x < 0 else self.left) + x * self.k, self.top + y * self.k, MOUSE_CELL[place] * self.k
        return *self.at(*REF[place]), self.cell

    def box(self, name):
        return self.box_of(REF[name])

    def box_of(self, area, down=0):
        x0, x1, y0, y1 = area
        (a, b), (c, d) = self.at(x0, y0 + down), self.at(x1, y1 + down)
        return int(a), int(b), int(c), int(d)


def rgb(png):
    from PIL import Image
    return np.asarray(Image.open(png).convert("RGB")).astype(np.int16)


def keep_shot():
    """Keep the last screenshot for a look at what was not recognised; returns its path."""
    from PIL import Image
    keep = sp.SHOP / "unrecognised.png"
    keep.parent.mkdir(parents=True, exist_ok=True)
    if LAST is not None:
        Image.fromarray(LAST.astype(np.uint8)).save(keep)
    return keep


LAST = None       # the latest screenshot
FAST = False      # the fast screenshots of desk.game work; main() tries it
WINDOW_ID = None  # desk.game's id of the game window, found by window_state()
CURSOR = (0, 0)   # where the cursor was at the last window_state()


def grab(geo, right=None):
    """Picture of the game as an array in screen coordinates (up to the column `right`, if only that part matters). Straight from KWin: the game's window alone, 0.03 s.
    Only where that tool can't be built from Spectacle: the whole desktop, a second, and now and then no file or a missing
    monitor (then again)."""
    global LAST
    x, y, w, h = geo.window
    if FAST and WINDOW_ID:
        for left in (3, 2, 1, 0):
            try:
                p = game.window(WINDOW_ID)
                if p.shape[:2] == (h, w):
                    break
                why = f"window is {p.shape[1]}x{p.shape[0]}, expected {w}x{h}"
            except Exception as e:
                why = str(e)
            if left:
                time.sleep(0.3)
                if window_state()[1] not in (None, list(geo.window)):
                    raise Gone("The game's window moved or changed size: try again")
        else:
            raise Gone(f"The game's window can't be seen any more: try again ({why})")
        w = min(w, right - x) if right else w
        a = np.zeros((y + h, x + w, 3), np.int16)
        a[y:, x:] = p[:, :w]
        LAST = a
        return a
    for _ in range(5):
        try:
            a = rgb(ir.screenshot(SHOT))
        except OSError:  # no file, or half of one: Spectacle does that under load
            time.sleep(0.5)
            continue
        if a.shape[1] >= x + w and a.shape[0] >= y + h:
            LAST = a
            return a
        time.sleep(0.2)
    raise Stop("Could not take a screenshot of the game's monitor: try again")


def shop_tabs(a, geo):
    """[(x, y, brightness)] of the green tabs in the shop's tab list, top to bottom."""
    x0, y0, x1, y1 = geo.box("tabs")
    strip = a[y0:y1, x0:x1]
    r, g, b = (np.median(strip[..., i], axis=1) for i in range(3))
    green = (g > r + 3) & (g > b + 14) & (g > 35)
    for i in range(2, len(green) - 2):  # a dark seam in the cloth must not cut a tab in two; real gaps are 10 pixels and more
        green[i] |= green[i - 2:i].any() and green[i + 1:i + 3].any()
    out, start = [], None
    for i, on in enumerate(list(green) + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            if 28 * geo.k <= i - start <= 75 * geo.k:
                out.append((int((x0 + x1) / 2), y0 + (start + i) // 2, float(g[start:i].mean())))
            start = None
    return out


def active_tab(tabs):
    """Index of the open tab (clearly brighter than the others), or None (folder overview)."""
    if not tabs:
        return None
    light = [t[2] for t in tabs]
    i = int(np.argmax(light))
    return i if len(tabs) == 1 or light[i] > 1.2 * sorted(light)[-2] else None


def shop_grid(a, geo, place=None):
    """(x0, y0, cell, cells per side) of the item grid of the open shop ("grid") or stash tab ("stash"), or None
    without one. The two lie one cell apart: name the place where it is known."""
    if place and (known := fit_grid(a, geo, place)):
        return known[1]
    found = {p: g for p in ("grid", "stash") if (g := fit_grid(a, geo, p))}
    if not found:
        mouse = [f for p in MOUSE_GRIDS if place != "grid" and (f := fit_grid(a, geo, p))]
        return max(mouse)[1] if mouse else None
    # a full tab fits one cell further, too: only the true place has cells in its outer column, the other has the frame there
    outer = {p: outer_column(a, geo, p) for p in ("grid", "stash")}
    best = max(outer, key=outer.get)
    if outer[best] > 1.5 * min(outer.values()) and best not in found and (g := fit_grid(a, geo, best, least=3)):
        found[best] = g
    return found[best if best in found else next(iter(found))][1]


def outer_column(a, geo, place):
    """How clearly cell lines cross the column only this place has: the shop's last, the stash's first."""
    s = geo.cell
    x, y = geo.at(*REF[place])
    x += 11 * s if place == "grid" else 0
    e = np.median(np.abs(np.diff(a[int(y) - 5:int(y + N * s) + 8, int(x + .12 * s):int(x + .88 * s)].mean(axis=2), axis=0)), axis=1)
    at = lambda i: e[np.minimum(np.round(i).astype(int), len(e) - 1)]  # noqa: E731
    return max(float(np.median(np.maximum(at(o + np.arange(N + 1) * s), at(o - 1 + np.arange(N + 1) * s)))
                     / (at(o + (np.arange(N)[:, None] + (.25, .4, .6, .75)).ravel() * s).mean() + .5)) for o in range(10))


def is_mouse(geo, grid):
    """Is this a grid of the layout for mouse and keyboard? Its cells have a size of their own (a quad tab's are half as big)."""
    return abs(grid[2] * grid[3] / N - geo.cell) > 0.9 * geo.k


def mouse_place(geo, grid):
    """Which of MOUSE_GRIDS this grid is."""
    return min(MOUSE_GRIDS, key=lambda p: abs(geo.corner(p)[1] - grid[1]))


def mouse_title(a, geo):
    """"shop", "stash" or "" by the title of the window on the left."""
    from PIL import Image
    x0, y0, x1, y1 = (int(v * geo.k) for v in MOUSE_TITLE)
    x, y = int(geo.left), int(geo.top)
    img = Image.fromarray(a[y + y0:y + y1, x + x0:x + x1].mean(axis=2).clip(0, 255).astype(np.uint8))
    text = tesseract(img, "--psm", "7").upper()
    return "shop" if "RCHAN" in text else "stash" if "TASH" in text else ""


def mouse_tabs(a, geo):
    """shop_tabs() for mouse and keyboard, where they lie side by side."""
    x0, x1, y0, y1 = (int(v * geo.k) for v in MOUSE_ROW)
    x0, x1, y0, y1 = x0 + int(geo.left), x1 + int(geo.left), y0 + int(geo.top), y1 + int(geo.top)
    r, g, b = (np.median(a[y0:y1, x0:x1, i], axis=0) for i in range(3))
    green = (g > r + 3) & (g > b + 14) & (g > 35)
    return [(x0 + (s + e) // 2, (y0 + y1) // 2, float(np.median(g[s:e][green[s:e]]))) for s, e in runs(green, 30 * geo.k)]


def fit_grid(a, geo, place, reach=5, least=5, rows=N):
    """(quality, grid) near the place's computed corner, or None. A real grid scores 10-20, a folder view under 3.
    It lies within a pixel or so of that corner; looking farther found it 20 pixels off in a full tab."""
    gx, gy, s = geo.corner(place)
    X, Y, L = int(gx) - reach, int(gy) - reach, int(N * s) + 2 * reach + 2
    sub = a[Y:Y + int(rows * s) + 2 * reach + 2, X:X + L].mean(axis=2, dtype=np.float32)
    # edge strength per column / row; the median, because items hide much of the lines in a full tab. Every third
    # line is enough for it. Taken for the whole grid and for each quarter of it: a tooltip can cover half of the tab.
    dx, dy = np.abs(np.diff(sub[::3], axis=1)), np.abs(np.diff(sub[:, ::3], axis=0))
    ex = [np.median(part, axis=0) for part in (dx, *np.array_split(dx, 4, axis=0))]
    ey = [np.median(part, axis=1) for part in (dy, *np.array_split(dy, 4, axis=1))]
    offsets = np.arange(2 * reach)[:, None]
    every = np.round(offsets + np.arange(N + 1) * s).astype(int)
    middle = np.round(offsets + (np.arange(N)[:, None] + (.3, .4, .6, .7)).ravel() * s).astype(int)

    def fit(e, n):
        end, lines, between = len(e) - 1, every[:, :n + 1], middle[:, :4 * n]
        if place in MOUSE_GRIDS:  # the frame in the tab's colour lies on the outer lines, and is a few pixels wide
            lines = lines[:, 1:-1]
        on = (e[np.minimum(lines - 1, end)] + e[np.minimum(lines, end)]).mean(axis=1) / 2
        q = on / (e[np.minimum(between, end)].mean(axis=1) + 0.3)
        return float(q.max()), int(len(q) - 1 - q[::-1].argmax())
    (qx, ox, ex), (qy, oy, ey) = (max(((*fit(e, n), e) for e in es), key=lambda f: f[0]) for es, n in ((ex, N), (ey, rows)))
    if min(qx, qy) < least:
        return None
    if rows != N:
        return min(qx, qy), (X + ox, Y + oy, s, N)

    def halves(e, o):  # lines halfway between the cells: a quad tab
        on = np.mean([max(e[round(o + (i + .5) * s) + d] for d in (-1, 0, 1)) for i in range(N)])
        off = np.mean([e[round(o + (i + f) * s)] for i in range(N) for f in (.2, .3, .7, .8)])
        return on / (off + 0.3)
    quad = min(halves(ex, ox), halves(ey, oy)) > 2.5
    return min(qx, qy), (X + ox, Y + oy, s / 2 if quad else s, 2 * N if quad else N)


def cell_box(grid, c, r):
    x0, y0, s, _ = grid
    return round(x0 + c * s), round(y0 + r * s), round(s)


def occupied(a, grid):
    """Cells that hold part of an item: a navy or red background, or a picture unlike the empty cells."""
    s = round(grid[2])
    d, k = max(2, s // 12), max(3, s // 8)
    cells, empty = {}, []
    for r in range(grid[3]):
        for c in range(grid[3]):
            x, y, _ = cell_box(grid, c, r)
            cell = cells[(c, r)] = a[y + 3:y + s - 3, x + 3:x + s - 3]
            corners = [cell[d:d + k, d:d + k], cell[d:d + k, -d - k:-d], cell[-d - k:-d, d:d + k], cell[-d - k:-d, -d - k:-d]]
            means = [p.reshape(-1, 3).mean(0) for p in corners]
            if all(m.max() < 16 and m.max() - m.min() < 6 for m in means):
                empty.append((c, r))
    if not empty:
        return list(cells)
    template = np.median(np.stack([cells[c] for c in empty]), axis=0)
    return [cr for cr, cell in cells.items() if np.abs(cell - template).mean() > inv.EMPTY_DIFF]


def empty_cells(a, grid):
    """Cells that surely are empty: they show the same clover pattern as most empty cells. (A tooltip over a cell is
    just as dark, but plain.)"""
    s = round(grid[2])
    cells = {}
    for r in range(grid[3]):
        for c in range(grid[3]):
            x, y, _ = cell_box(grid, c, r)
            p = a[y + 4:y + s - 4, x + 4:x + s - 4]
            cell = p.mean(axis=2)
            # grey, too: thin items let the clover show through, on their navy or red ground
            if cell.max() < 45 and (p.max(axis=2) - p.min(axis=2)).mean() < 5:
                cells[c, r] = cell
    if len(cells) < 3:
        return set()
    clover = np.median(np.stack(list(cells.values())), axis=0)
    if clover.std() < 0.8:  # most dark cells are under the tooltip: no telling
        return set()
    return {cr for cr, cell in cells.items() if cell.std() > 0 and np.corrcoef(cell.ravel(), clover.ravel())[0, 1] > 0.8}


def item_background(a, grid, c, r):
    """Does a corner of the cell show an item's navy or red background? (Tooltips are black.)"""
    x, y, s = cell_box(grid, c, r)
    d, k = max(2, s // 12), max(3, s // 8)
    for px in (x + d, x + s - d - k):
        for py in (y + d, y + s - d - k):
            m = a[py:py + k, px:px + k].reshape(-1, 3).mean(0)
            if (m[2] >= 18 and m[0] < 16 and m[1] < 16) or (m[0] >= 18 and m[1] < 16 and m[2] < 16):
                return True
    return False


def chat_open(a, geo):
    x0, y0, x1, y1 = geo.box("chat")
    p = a[y0:y1, x0:x1].mean(axis=2)
    return bool(p.mean() < 6 and p.std() < 12)


# ---------- the game's window ----------

def window_state():
    """(name of the active window: game.GAME for the game, the game's picture area [x, y, w, h] or None)."""
    global WINDOW_ID, CURSOR
    active, box, ident, CURSOR = game.window_state()
    if box:
        WINDOW_ID = ident
    return active, box


# ---------- hands ----------

class Shop:
    def __init__(self, say, place="shop"):
        self.say = say
        if problem := game.input_problem():
            raise Stop(problem)
        self.place = {"shop": "grid"}.get(place, place)
        active, window = window_state()
        if active != game.GAME:  # started from Kami PoE2 Overlay, not from the button in the game
            game.focus()
            window = window_state()[1]
        if not window:
            raise Stop("Path of Exile 2 is not running")
        self.geo = Geometry(window, game.render_size())
        self.hands = game.Hands()
        self.hands.nudge()
        self.clip = game.Clip()
        self.prev = self.clip.read()
        if place == "bag":
            self.place = bag_place(grab(self.geo), self.geo) or place
        elif place == "stash" and (grid := shop_grid(grab(self.geo), self.geo)):
            self.place = mouse_place(self.geo, grid) if is_mouse(self.geo, grid) else place
        elif place == "shop" and (grid := shop_grid(grab(self.geo), self.geo)) and is_mouse(self.geo, grid):
            raise Stop("With mouse and keyboard, only Scan tab works in Ange's shop: reading all of it and setting prices need the "
                       "controller's layout")
        self.park()
        self.a = self.look()
        # an open chat box swallows everything. With mouse and keyboard the inventory lies where the controller's chat is
        if self.place not in MOUSE and place != "ritual" and chat_open(self.a, self.geo):
            self.escape()
            time.sleep(0.6)
            self.a = self.look()
            if chat_open(self.a, self.geo):
                raise Stop("Close the chat box in the game, then try again")
        if place != "ritual" and dialog(self.a, self.geo):  # left open by a run that was stopped
            close_dialog(self)
        if place != "shop":
            return
        self.tabs = shop_tabs(self.a, self.geo)
        if not self.tabs:
            raise Stop("Ange's shop is not on screen (or its Shop folder is folded up)")

    def look(self):
        a = grab(self.geo)
        self.trace(a)
        return a

    def trace(self, a):
        """A small picture of every look of the last run, in items/shop/trace: what it saw when something went wrong."""
        from PIL import Image
        folder = sp.SHOP / "trace"
        if not hasattr(self, "looks"):
            self.looks = 0
            folder.mkdir(parents=True, exist_ok=True)
            for old in folder.glob("[0-9][0-9][0-9].jpg"):
                old.unlink()
        x, y, w, h = self.geo.window
        Image.fromarray(a[y:y + h, x:x + w].astype(np.uint8)).resize((w // 2, h // 2)).save(
            folder / f"{self.looks:03}.jpg", quality=80)
        self.looks += 1

    def guard(self):
        """Never type into another window."""
        active = window_state()[0]
        if active in ("none", "unknown") or "pad-tools" in active.lower() or active == desk.TITLE:  # the click on our own button
            game.focus()
            time.sleep(0.2)
            active = window_state()[0]
        if active != game.GAME:
            raise Stop(f"Another window became active ({active}): stopped. Leave mouse and keyboard alone until the "
                       "popup, then try again")

    def escape(self):
        """Press Esc in the game: the emergency stop lets go of the key for a moment."""
        self.guard()
        if ESC:
            ESC.disarm()
        self.hands.press("esc")
        time.sleep(0.1)
        if ESC:
            ESC.arm()

    def point(self, x, y):
        """Cursor to a place that is going to be clicked: goes on only when it really is there and over the game."""
        for _ in range(6):
            self.hands.move(x - 4, y)
            time.sleep(0.05)
            self.hands.move(x, y)
            time.sleep(0.15)
            self.guard()
            if abs(CURSOR[0] - x) <= 4 and abs(CURSOR[1] - y) <= 4:
                return
            self.hands.nudge()
        raise Stop(f"The cursor does not go where it should ({CURSOR} instead of {round(x)}, {round(y)}): stopped")

    def park(self):
        """Cursor onto the wooden strip under the grid: no tooltip."""
        place = getattr(self, "place", "grid")
        x, y, s = self.geo.corner(place)
        x, y = x + 6 * s, y + (BAG_ROWS + .7 if place in BAGS else RITUAL_ROWS + .55 if place == "ritual" else 12.8) * s
        self.hands.move(x - 3, y)
        time.sleep(0.05)
        self.hands.move(x, y)
        time.sleep(0.35)

    def open_tab(self, i):
        """Open tab i; returns its grid."""
        x, y, _ = self.tabs[i]
        for _ in range(3):
            self.point(x, y)
            time.sleep(0.1)
            self.hands.click()
            time.sleep(0.8)
            self.park()
            self.a = self.look()
            tabs = shop_tabs(self.a, self.geo)
            grid = shop_grid(self.a, self.geo, "grid")
            if len(tabs) == len(self.tabs) and active_tab(tabs) == i and grid:
                return grid
        keep = keep_shot()
        raise Stop(f"Could not open shop tab {i + 1} (screenshot kept in {keep})")

    def centre(self, grid, c, r, low=False):
        x, y, s = cell_box(grid, c, r)
        return x + s * .5, y + s * (.8 if low else .5)

    def copy_new(self, grid, c, r):
        """The text of the item under cell (c, r), or None if the clipboard did not change."""
        for slow in (False, True):
            if slow:
                self.park()
            text = inv.copy_at(self.hands, self.clip, *self.centre(grid, c, r, slow), self.prev,
                               settle=inv.SETTLE * (1 + slow))
            if text:
                self.prev = text
                if "Item Class:" in text:
                    return text
        return None

    def survey(self, grid, real, empty):
        """Add what the present picture shows to `real` (cells of items) and `empty` (cells that surely are not).
        A tooltip hides cells, and its coloured header can pass for an item: a cell once seen empty stays empty."""
        n = grid[3]
        empty |= empty_cells(self.a, grid)
        real |= {(c, r) for r in range(n) for c in range(n) if item_background(self.a, grid, c, r)}
        real -= empty
        x, y, s, _ = grid
        side = round(n * s) + 2
        self.views.append(self.a[y:y + side, x:x + side].astype(np.uint8))

    def still_open(self, grid, real):
        """Is the tab being read on screen? Its grid lines, or in a full tab under a tooltip the items' backgrounds."""
        if shop_grid(self.a, self.geo):
            return True
        return len(real) >= 20 and sum(item_background(self.a, grid, c, r) for c, r in real) > 0.3 * len(real)

    def ask_again(self, grid, c, r, last, read):
        """The clipboard did not change at (c, r): another copy of the last item, or did the game miss the copy? Copies some
        other item in between, so that either shows up as a change. Returns the text at (c, r), or None."""
        other = next((q for q, text in reversed(read) if text != last), None)
        if other is None:
            return None
        self.copy_new(grid, *other)
        return self.copy_new(grid, c, r)

    def progress(self, detail, part=None):
        """The part of a run that reads a tab: the step, the words before it and the tab's place among all are set by the
        run (stage, tab_of); so is `share` when the run counts something else."""
        step, before = getattr(self, "stage", (1, ""))
        i, n = getattr(self, "tab_of", (0, 1))
        part = getattr(self, "share", (i + (part or 0)) / n)
        tell(step, ", ".join(s for s in (before, detail) if s), part)

    def items(self, i, grid):
        """Yield (text, cells) for each item of the open tab, one by one, with the cursor on it.
        In controller mode one tooltip always stays on screen, over part of the grid, and it only moves when the
        cursor goes to another item. So the tab is looked at with the cursor on the items nearest its corners before
        anything is read, and again after reading until two looks show nothing new.
        With the mouse there is no tooltip while the cursor is parked: such a look shows the whole tab, and one more after reading is
        enough. Looks with a tooltip would only make empty cells pass for items."""
        clean = getattr(self, "place", None) in MOUSE_GRIDS
        n, where_ = grid[3], f"tab {i + 1}" if i is not None else "stash"
        real, empty, covered, tries, pending, read = set(), set(), set(), {}, {}, []
        self.progress("looking it over")
        self.views = []  # the grid at every look, for the items' pictures
        self.survey(grid, real, empty)
        for corner in ((0, 0), (n - 1, n - 1), (n - 1, 0), (0, n - 1)):
            if clean or not real:
                break
            c, r = min(real, key=lambda q: abs(q[0] - corner[0]) + abs(q[1] - corner[1]))
            self.hands.move(*self.centre(grid, c, r))
            time.sleep(0.35)
            self.a = self.look()
            self.survey(grid, real, empty)
        self.say(f"reading {len(real)} filled cells")
        last, misses, first = None, 0, True
        if hasattr(self, "reading"):
            self.stage = self.reading
        self.progress("0 items", 0)
        placed = {}  # text: cells of the last item with it

        def alike(c, r):  # a twin has the last item's picture as well
            occ, was = {(x, y) for x in range(n) for y in range(n)} - empty, placed.get(self.prev)
            where = footprint(self.prev, c, r, occ, covered, real)
            return bool(where and was) and np.corrcoef(looks_of(self.a, grid, where), looks_of(self.a, grid, was))[0, 1] > 0.8
        self.alike = alike
        while misses < (1 if clean else 2):
            if not first:
                if not read:
                    break
                if clean:
                    self.park()
                elif misses:  # the last item's tooltip did not hide anything: now the item farthest from it
                    c0, r0 = read[-1][0]
                    c, r = max((q for q, _ in read), key=lambda q: abs(q[0] - c0) + abs(q[1] - r0))
                    self.hands.move(*self.centre(grid, c, r))
                    time.sleep(0.35)
                self.a = self.look()
                if not self.still_open(grid, real):
                    time.sleep(0.5)
                    self.a = self.look()
                    if not self.still_open(grid, real):
                        raise Stop(f"{where_} is no longer open in the game: stopped")
                self.survey(grid, real, empty)
            occ = {(c, r) for r in range(n) for c in range(n)} - empty
            # column by column, the way the game fills a tab: twins follow each other
            cells = sorted(q for q in real if q not in covered and tries.get(q, 0) < 2)
            if cells and not first:
                self.say(f"{where_}: {len(cells)} cells left, looking again")
            misses = 0 if cells or first else misses + 1
            first = False
            for c, r in cells:
                if (c, r) in covered:
                    continue
                tries[c, r] = tries.get((c, r), 0) + 1
                fresh = quick_copy(self, grid, c, r) if clean else self.copy_new(grid, c, r)
                if not fresh:
                    self.guard()  # nothing copied: is this still the game?
                if not fresh and not last and (c, r) not in pending:
                    # the clipboard may have held this very item from before: copy the farthest one, then this one again
                    self.copy_new(grid, *max(real, key=lambda q: abs(q[0] - c) + abs(q[1] - r)))
                    fresh = self.copy_new(grid, c, r)
                text = fresh or pending.get((c, r))
                if not text and last:
                    text = self.ask_again(grid, c, r, last, read)
                    fresh = text if text != last else None
                where = footprint(text, c, r, occ, covered, real) if text else None
                if text and not where and tries[c, r] > 1:  # one of its cells was taken for empty: go by the others
                    guess = footprint(text, c, r, {(x, y) for x in range(n) for y in range(n)}, covered, real)
                    if guess and sum(q in real for q in guess) > len(guess) / 2:
                        where = guess
                if not where:
                    if fresh:  # its other cells copy the same text: they must not pass for twins of an older item
                        pending[c, r] = last = fresh
                    continue
                covered.update(where)
                last = text
                placed[text] = where
                self.looks_now = clean_looks(self.views, grid, where)
                read.append(((c, r), text))
                self.progress(f"{len(read)} items", len(covered) / max(1, len(real | covered)))
                yield text, where
        for c, r in sorted(q for q in tries if q not in covered):
            self.say(f"{where_}: nothing read at column {c + 1}, row {r + 1}")


def footprint(text, c, r, occ, covered, real=()):
    """The item's cells, given that (c, r) is one of them; None if it fits nowhere (the copy was late, or a tooltip
    hides the rest). Of several places: the one with the most cells that surely hold an item, then (c, r) as its
    top-left corner: the first unread cell of a column is one, unless something above it is hidden."""
    w, h = inv.item_size(text)
    fits = []
    for ax in range(c - w + 1, c + 1):
        for ay in range(r - h + 1, r + 1):
            cells = [(ax + dx, ay + dy) for dy in range(h) for dx in range(w)]
            if all(x in occ and x not in covered for x in cells):
                fits.append((sum(x in real for x in cells), (ax, ay) == (c, r), cells))
    return max(fits, key=lambda f: f[:2])[2] if fits else None


# ---------- runs ----------

def read(say, shop=None, step=1):
    """Read every tab of Ange's shop. A folder scan passes its `shop` and which of its steps this is."""
    shop = shop or Shop(say)
    items, heads = [], {}
    for i in range(len(shop.tabs)):
        shop.stage, shop.tab_of = (step, f"tab {i + 1} of {len(shop.tabs)}"), (i, len(shop.tabs))
        shop.progress("opening it")
        grid = shop.open_tab(i)
        heads[f"shop:{i}"] = head_code(shop.a, shop.geo, grid)
        n = len(items)
        for text, where in shop.items(i, grid):
            items.append(entry("shop", i, where, text, shop.looks_now))
        say(f"tab {i + 1}: {len(items) - n} items")
    shop.park()
    tell(step + 1)
    if not items:
        raise Stop("No items read: is the shop empty, or did something cover it?")
    listed = {sp.key_of(e["text"]) for e in items}  # stash items that are in the shop by now
    before = sp.load(sp.PLAN, None) or {"items": []}
    heads = {**{k: v for k, v in before.get("heads", {}).items() if k.startswith("stash:")}, **heads}
    stash = [e for e in before["items"] if e.get("place") == "stash" and sp.key_of(e["text"]) not in listed]
    sp.save(sp.PLAN, {"league": league(), "read": time.time(), "heads": heads, "items": items + stash})
    say(f"read {len(items)} items in {len(shop.tabs)} shop tabs: you can close the shop")


def league():
    return sp.ts.league_played()




def entry(place, tab, cells, text, looks=None):
    return {"looks": looks, "place": place, "tab": tab, "cells": cells, "text": text, "title": sp.title(sp.parse(text)),
            "note": sp.note_of(text), "verdict": None, "value": None, "why": "", "todo": False, "amount": None,
            "currency": None, "result": ""}


def same_tab(old, keys, head, heads, folder):
    """Number of the plan's stash tab that is on screen, or None for a new one. Told by its name and the stash folder it
    is in (`folder` as read on screen), not by its items: those move about. Of several: the one with most of `keys`."""
    groups, folders = {}, {}
    for e in old:
        if e.get("place") == "stash":
            groups.setdefault(e["tab"], set()).add(sp.key_of(e["text"]))
            folders[e["tab"]] = e.get("folder") or ""

    def fits(t):
        shared, known = len(groups[t] & keys), (heads or {}).get(f"stash:{t}")
        if not head or not known:  # no name to go by: half of either's items in common
            return shared * 2 >= max(1, min(len(groups[t]), len(keys)))
        if not same_head(head, known):
            return False
        # scanned on its own, a tab has no folder in the plan; and the folder's name may not have been readable
        return same_name(folder, folders[t]) if folder and folders[t] else bool(shared) or not folder and not folders[t]
    return max((t for t in groups if fits(t)), key=lambda t: len(groups[t] & keys), default=None)


def apart(items):
    """(a Ritual's rewards, the user's own items) of the plan: a reward is not theirs yet, so it can't have moved to a tab."""
    return [e for e in items if e.get("place") == "ritual"], [e for e in items if e.get("place") != "ritual"]


def merge_stash(old, texts, head=None, heads=None, folder=""):
    """(items, tab, moved): the plan's items with a freshly read stash tab ([(text, cells, looks)]) in it. An earlier scan
    of the tab is replaced and passes on its folder and label. What is new in the tab and was in another one or the shop
    has moved here: it leaves its old place."""
    from collections import Counter
    offered, old = apart(old)
    keys = [sp.key_of(t) for t, *_ in texts]
    tab = same_tab(old, set(keys), head, heads, folder)
    mine = [e for e in old if e.get("place") == "stash" and e["tab"] == tab]
    rest = [e for e in old if not (e.get("place") == "stash" and e["tab"] == tab)]
    if tab is None:
        tab = max((e["tab"] for e in rest if e.get("place") == "stash"), default=-1) + 1
    known = {k: mine[0][k] for k in ("folder", "label") if k in mine[0]} if mine else {}
    came, gone = Counter(keys) - Counter(sp.key_of(e["text"]) for e in mine), set()
    # of items with the very same text: the one from the tab that most of the others came from
    source = lambda e: (e.get("place", "shop"), e["tab"])
    gave = Counter(source(e) for e in rest if came[sp.key_of(e["text"])] > 0)
    for e in sorted(rest, key=lambda e: -gave[source(e)]):
        if came[k := sp.key_of(e["text"])] > 0:
            came[k] -= 1
            gone.add(id(e))
    return (offered + [e for e in rest if id(e) not in gone]
            + [{**entry("stash", tab, where, text, *more), **known} for text, where, *more in texts], tab, len(gone))


def folder_name(a, geo):
    """The stash folder the open tab is in, as the title above the tab's name says, or ""."""
    return " ".join(w[0] for w in words(a, geo.box("folder"))).strip()


def shop_tab_open(a, geo):
    """Number of the tab of Ange's shop that is on screen, or None: a stash tab is, or nothing."""
    grid = shop_grid(a, geo)
    if not grid or (place := place_of(geo, grid, a)) == "stash":
        return None
    if not is_mouse(geo, grid):
        return active_tab(shop_tabs(a, geo))
    tab = active_tab(mouse_tabs(a, geo)) if place else None
    if tab is None:  # it must not pass for a stash tab
        raise Stop("Can't tell which tab this is: stopped" if place == "shop" else "Can't tell if this is the stash or Ange's shop: stopped")
    return tab


def merge_shop(old, fresh, tab):
    """The plan's items after a scan of one shop tab: it replaces what the plan had for that tab, and the items that moved
    here from elsewhere. A stash tab that was mostly these items goes too: before 2026-12-26 such a scan was filed as a stash tab."""
    from collections import Counter
    offered, old = apart(old)
    here = lambda e: e.get("place", "shop") == "shop" and e["tab"] == tab  # noqa: E731
    new, stash = Counter(sp.key_of(e["text"]) for e in fresh), {}
    for e in old:
        if e.get("place") == "stash":
            stash.setdefault(e["tab"], []).append(sp.key_of(e["text"]) in new)
    wrong = {t for t, same in stash.items() if sum(same) > len(same) / 2}
    rest = [e for e in old if not here(e) and not (e.get("place") == "stash" and e["tab"] in wrong)]
    came = new - Counter(sp.key_of(e["text"]) for e in old if here(e))  # moved here; a twin elsewhere stays where it is
    kept = []
    for e in rest:
        k = sp.key_of(e["text"])
        if came[k] > 0:
            came[k] -= 1
        else:
            kept.append(e)
    return fresh + kept + offered


def one_shop_tab(shop, tab):
    """Read the tab of Ange's shop on screen and put it in the plan."""
    if shop.place in MOUSE:
        grid = shop_grid(shop.a, shop.geo)
    else:
        shop.place = "grid"
        grid = shop_grid(shop.a, shop.geo, "grid")
    head = head_code(shop.a, shop.geo, grid)
    bare = len(empty_cells(shop.a, grid)) >= 0.95 * grid[3] ** 2
    shop.stage, shop.reading = (1, ""), (2, "")
    fresh = [entry("shop", tab, where, text, shop.looks_now) for text, where in shop.items(tab, grid)]
    shop.park()
    tell(3)
    if not fresh and not bare:
        raise Stop("No items read in this shop tab")
    plan = sp.load(sp.PLAN, None) or {"items": []}
    plan.update(league=league(), items=merge_shop(plan["items"], fresh, tab))
    plan.setdefault("heads", {})[f"shop:{tab}"] = head
    sp.save(sp.PLAN, plan)
    shop.say(f"read {len(fresh)} items in tab {tab + 1} of Ange's shop: open another one to scan it too, or play on")


def stash(say):
    """Read the tab on screen, of the stash (normal or quad) or of Ange's shop, and put it in the plan."""
    shop = Shop(say, "stash")
    if (tab := shop_tab_open(shop.a, shop.geo)) is not None:
        return one_shop_tab(shop, tab)
    grid = shop_grid(shop.a, shop.geo, "stash")
    if not grid:
        keep = keep_shot()
        raise Stop(f"No item grid on screen: open a normal or quad stash tab first (screenshot kept in {keep})")
    head = head_code(shop.a, shop.geo, grid)
    inside = "" if is_mouse(shop.geo, grid) else folder_name(shop.a, shop.geo)
    bare = len(empty_cells(shop.a, grid)) >= 0.95 * grid[3] ** 2
    shop.stage, shop.reading = (1, ""), (2, "")
    texts = [(text, where, shop.looks_now) for text, where in shop.items(None, grid)]
    shop.park()
    tell(3)
    if not texts and not bare:
        raise Stop("No items read in this stash tab")
    plan = sp.load(sp.PLAN, None) or {"items": []}
    items, tab, moved = merge_stash(plan["items"], texts, head, plan.get("heads"), inside)
    plan.update(league=league(), items=items)
    plan.setdefault("heads", {})[f"stash:{tab}"] = head
    sp.save(sp.PLAN, plan)
    say(f"read {len(texts)} items in this stash tab" + (f", {moved} of them moved here from other tabs" if moved else "")
        + ": open another one to scan it too, or play on")


def on_folder(a, geo, y):
    """Has this row of the stash's tab list a folder's picture? Light and grey, where tabs have cloth, a letter or a coloured sign."""
    x0, x1 = (int(geo.at(x, 0)[0]) for x in FOLD_ICON)
    p = a[int(y) - 10:int(y) + 11, x0:x1]
    light = p.mean(axis=2)
    return light.mean() > 75 and (light > 110).mean() > 0.3 and p[..., 1].mean() < p[..., 0].mean() + 3


def runs(on, least):
    """[(start, end)] of the stretches of True, of at least that length."""
    edges = np.flatnonzero(np.diff(np.concatenate([[0], np.asarray(on, np.int8), [0]])))
    return [(int(s), int(e)) for s, e in edges.reshape(-1, 2) if e - s >= least]


def open_group(a, geo):
    """The folder the user has open: (place, y of each of its tabs in the list, index of the open tab, y of the
    open row), or None. The index is -1 while the folder itself is on screen; without tabs the folder is folded up, or it is a tab of no folder. An
    unfolded folder lies on a backdrop: left of its tabs, which are set in, there is no dark gap as between other rows."""
    for place in ("stash", "shop"):
        shift = SHOP_SHIFT if place == "shop" else 0
        _, y0, _, y1 = geo.box_of((0, 1, 200, 1300))
        strip = lambda x: a[y0:y1, int(geo.at(x[0] + shift, 0)[0]):int(geo.at(x[1] + shift, 0)[0])].mean(axis=(1, 2))  # noqa: E731
        light, step = strip(ROW["arrow"]), ROW["step"] * geo.k
        lit = [r for r in runs(light > 1.35 * np.median(light), 0.6 * step) if r[1] - r[0] < step]
        blocks = [(s, e) for s, e in runs(np.convolve(strip(ROW["edge"]) < 7, [1, 1], "same") < 2, 0.6 * step)]
        # the list's right edge is evenly dark but for the open row: nothing else in the game looks like that
        if len(lit) != 1 or not blocks or np.percentile(np.abs(light - np.median(light)), 75) > 4:
            continue
        now = sum(lit[0]) / 2
        block = next((b for b in blocks if b[0] <= now <= b[1]), None)
        if not block or block[1] - block[0] > 20 * step:
            continue
        top = block[0] + 0.4 * step  # the middle of the folder's own row
        n = max(0, round((block[1] - top) / step - 0.55))
        rows = [y0 + top + ROW["first"] * geo.k + i * step for i in range(n)]
        return place, rows, round((now - top) / step - ROW["first"] / ROW["step"]) if n else -1, y0 + now
    return None


def folder_title(a, geo, y, known):
    """The name in the folder's own row of the tab list, spelled as one of `known` if it is among them."""
    row = min(words(a, geo.box("names")), key=lambda w: abs(w[2] - y), default=None)
    read = re.sub(r"^\W+|[ .]+$", "", row[0]).title() if row and abs(row[2] - y) < 0.5 * ROW["step"] * geo.k else ""
    return next((k for k in known if same_name(read, k)), read or "Folder")


def folder(say):
    """Read every tab of the folder the user has open and unfolded, in the stash or in Ange's shop. It clicks the folder's
    tabs in the list and nothing else. Tabs whose thumbnail shows no item are skipped."""
    shop = Shop(say, "stash")
    if shop.place in MOUSE:
        raise Stop("With mouse and keyboard, whole folders can't be scanned yet: open its tabs and press Scan tab in each")
    place, rows, now, _ = open_group(shop.a, shop.geo) or (None, [], -1, 0)
    if not rows:
        raise Stop("Open the folder first and unfold it (the little arrow left of its name), so that its tabs are in the list")
    if place == "shop":
        shop.place, shop.tabs = "grid", shop_tabs(shop.a, shop.geo)
        if not shop.tabs:
            raise Stop("Ange's shop is open, but no shop tabs are in sight: open its Shop folder")
        return read(say, shop)
    plan = sp.load(sp.PLAN, None) or {"items": []}
    plan["league"] = league()
    name = folder_title(shop.a, shop.geo, rows[0] - ROW["first"] * shop.geo.k, dict.fromkeys(e["folder"] for e in plan["items"] if e.get("folder")))
    shown = tiles(shop.a, shop.geo) if now < 0 else []
    empty = {i for i, t in enumerate(shown) if t[2] < 0.004} if len(shown) == min(9, len(rows)) else set()
    say(f"{name}: {len(rows)} tabs, {len(empty)} of them empty")
    x = sum(shop.geo.at(v, 0)[0] for v in ROW["x"]) / 2
    done, missed = [], set()  # [(tab in the folder, its name as a picture, [(text, cells, looks)])]
    for i, y in enumerate(rows):
        if i in empty:
            continue
        shop.stage, shop.tab_of = (1, f"tab {i + 1} of {len(rows)}"), (i, len(rows))
        shop.progress("opening it")
        grid = None
        for _ in range(3):
            if now != i:
                shop.point(x, y)
                shop.hands.click()
                time.sleep(0.9)
                shop.park()
                shop.a = shop.look()
                now = (open_group(shop.a, shop.geo) or (None, [], -1, 0))[2]
            if now == i and (grid := shop_grid(shop.a, shop.geo, "stash")):
                break
            now = -1
        if not grid:
            missed.add(f"{name} {i + 1}")
            say(f"{name} tab {i + 1} of {len(rows)}: not a normal or quad tab, or it did not open: skipped (screenshot kept in {keep_shot()})")
            continue
        head = head_code(shop.a, shop.geo, grid)
        done.append((i, head, [(text, where, shop.looks_now) for text, where in shop.items(None, grid)]))
        say(f"{name} tab {i + 1} of {len(rows)}: {len(done[-1][2])} items")
    shop.park()
    tell(2)
    if not any(texts for *_, texts in done) and len(empty) < len(rows):  # not read, rather than empty: keep the list
        raise Stop(f"No items read in the folder {name}")
    keep = [e for e in plan["items"] if e.get("folder") != name or e.get("label") in missed]
    base = max((e["tab"] for e in keep if e.get("place") == "stash"), default=-1) + 1
    fresh = []
    for i, head, texts in done:
        plan.setdefault("heads", {})[f"stash:{base + i}"] = head
        fresh += [{**entry("stash", base + i, where, text, looks), "folder": name, "label": f"{name} {i + 1}"} for text, where, looks in texts]
    keys = {sp.key_of(e["text"]) for e in fresh}  # the same items from an earlier scan of a single tab
    plan["items"] = [e for e in keep if e.get("place") != "stash" or sp.key_of(e["text"]) not in keys] + fresh
    sp.save(sp.PLAN, plan)
    say(f"read {len(fresh)} items in the stash folder {name}: you can close the stash" if fresh else
        f"the stash folder {name} is empty: its items are off the list")


# ---------- inventory ----------

def find_bag(a, geo):
    """(place, grid) of the open inventory, in the controller's or the mouse's layout, or None."""
    found = [(*f, p) for p in BAGS if (f := fit_grid(a, geo, p, least=3.5, rows=BAG_ROWS))]
    return max(found)[:0:-1] if found else None


def bag_grid(a, geo):
    """Grid of the open inventory, or None."""
    found = find_bag(a, geo)
    return found[1] if found else None


def bag_place(a, geo):
    """Which of BAGS the open inventory is, or None."""
    found = find_bag(a, geo)
    return found[0] if found else None


def bag_view(a, grid, rows=BAG_ROWS):
    """The inventory (or another grid with fewer than N rows) cut out of the picture as a grid of its own at (0, 0). The rows it lacks are white: neither empty nor items."""
    x, y, s, n = grid
    out = np.full((round(n * s) + 2, round(n * s) + 2, 3), 255, np.int16)
    part = a[y:y + round(rows * s) + 1, x:x + out.shape[1]]
    out[:part.shape[0], :part.shape[1]] = part
    return out


def quick_copy(shop, grid, c, r):
    """Shop.copy_new() at the speed the game allows: a short wait first, the usual one only when that missed. The game tells
    of every copy, so the last item's twin is known by a copy that changes nothing, twice."""
    same = 0
    for settle, wait in ((0.06, 0.12), (0.15, 0.25), (inv.SETTLE, inv.NO_CHANGE)):
        before = shop.clip.copies()
        text = inv.copy_at(shop.hands, shop.clip, *shop.centre(grid, c, r), shop.prev, settle=settle, wait=wait)
        if text:
            shop.prev = text
            return text if "Item Class:" in text else None
        same += shop.clip.copies() > before
        if same == 2 and "Item Class:" in shop.prev and shop.alike(c, r):
            return shop.prev
    return None


def follows(shop, grid, real):
    """Does the game's selection follow our mouse? It may not after the pad was used: then the same item is copied everywhere.
    Two items that look different are copied in turns; a nudge or a real wiggle over the game wakes it up."""
    local = (0, 0, grid[2], N)
    view = bag_view(shop.a, grid)
    looks = {q: looks_of(view, local, [q]) for q in real}
    one = min(real)
    alike = lambda p, q: np.corrcoef(looks[p], looks[q])[0, 1]  # noqa: E731
    two = max(real, key=lambda q: abs(q[0] - one[0]) + abs(q[1] - one[1]) - 20 * (alike(one, q) > 0.5))
    if one == two:
        return True
    for attempt, wake in enumerate(("as it is", "nudge", "wiggle", "wiggle and focus")):
        x, y = shop.centre(grid, *two)
        if attempt:
            shop.hands.move(x, y)
            if wake == "wiggle and focus":
                game.focus()
            for step in (3, 3, 3, -3, -3, -3) if wake == "nudge" else (25, 25, 25, 25, -25, -25, -25, -25) * 2:
                shop.hands.shift(step, step // 3)
            time.sleep(0.2)
        changes = 0
        for q in (one, two, one):
            text = inv.copy_at(shop.hands, shop.clip, *shop.centre(grid, *q), shop.prev, settle=0.12 + 0.1 * bool(attempt), wait=0.3)
            changes += bool(text)
            shop.prev = text or shop.prev
        if changes >= 2:
            if attempt:
                shop.say(f"the mouse took hold after: {wake}")
            return True
        shop.look()  # into the trace: what the game shows with the cursor on an item
        shop.guard()
        shop.say(f"the game does not follow the mouse ({wake}): {changes} of 3 copies changed, cursor at {CURSOR}, meant {round(x)}, {round(y)}")
    return False


def bag_items(shop, grid, rows=BAG_ROWS, find=bag_grid, name="inventory", seen=lambda text, cell: None):
    """[(text, cells, looks)] of the inventory. One look, one pass; a tooltip hides cells, so it looks again until nothing is new.
    The rewards of a Ritual are read the same way: `rows` and `find` are its own, and `seen` is called with the cursor on each item."""
    local, everywhere = (0, 0, grid[2], N), {(c, r) for c in range(N) for r in range(rows)}
    out, views, covered, tries, last = [], [], set(), {}, None
    for again in range(4):
        if again:
            shop.park()
            shop.a = shop.look()
            if not find(shop.a, shop.geo) and len(covered) < 20:  # a full one shows few lines
                raise Stop(f"The {name} is no longer open: stopped")
        view = bag_view(shop.a, grid, rows)
        views.append(view.astype(np.uint8))
        empty = {q for q in empty_cells(view, local) if q in everywhere}
        real = {q for q in everywhere - empty if item_background(view, local, *q)}
        cells = sorted(q for q in real - covered if tries.get(q, 0) < 2)
        if not cells:
            break
        for c, r in cells:
            if (c, r) in covered:
                continue
            tries[c, r] = tries.get((c, r), 0) + 1

            def alike(c, r):  # a twin has the last item's picture as well
                place = footprint(shop.prev, c, r, everywhere - empty, covered, real)
                was = next((w for t, w in reversed(out) if t == shop.prev), None)
                return bool(place and was) and np.corrcoef(looks_of(view, local, place), looks_of(view, local, was))[0, 1] > 0.8
            shop.alike = alike
            text = quick_copy(shop, grid, c, r)
            if not text:
                shop.guard()
                if last and any(t != last for t, _ in out):
                    text = shop.ask_again(grid, c, r, last, [(w[0], t) for t, w in out])
                else:  # nothing else read yet to tell it from: the farthest item will do
                    shop.copy_new(grid, *max(real, key=lambda q: abs(q[0] - c) + abs(q[1] - r)))
                    text = shop.copy_new(grid, c, r)
            where = footprint(text, c, r, everywhere - empty, covered, real) if text else None
            if not where:
                continue
            twin = next((w for t, w in out if t == text), None)
            if twin and np.corrcoef(looks_of(view, local, where), looks_of(view, local, twin))[0, 1] < 0.6:
                continue  # the same text under another picture: a copy that came late
            last = text
            covered.update(where)
            out.append((text, where))
            seen(text, (c, r))
            shop.progress(f"{len(out)} items", len(covered) / max(1, len(real | covered)))
    return [(text, where, clean_looks(views, local, where)) for text, where in out]


def inventory(say):
    """Read the open inventory fast and say at once what is for the vendor; the rest needs a price search (scan it in the stash)."""
    start = time.monotonic()
    shop = Shop(say, "bag")
    grid = bag_grid(shop.a, shop.geo)
    if not grid:  # it may just be opening
        time.sleep(0.4)
        shop.a = shop.look()
        grid = bag_grid(shop.a, shop.geo)
    if not grid:
        shop.guard()
        shop.hands.press("i")
        time.sleep(0.8)
        shop.place = bag_place(shop.look(), shop.geo) or shop.place
        shop.park()
        shop.a = shop.look()
        grid = bag_grid(shop.a, shop.geo)
    if not grid:
        raise Stop(f"The inventory is not open: open it and try again (screenshot kept in {keep_shot()})")
    shop.stage = (1, "")
    shop.progress("0 items", 0)
    begun = time.monotonic()
    view = bag_view(shop.a, grid)
    real = {(c, r) for c in range(N) for r in range(BAG_ROWS) if item_background(view, (0, 0, grid[2], N), c, r)}
    if real and not follows(shop, grid, real):
        raise Stop("The game does not follow the mouse here: move the mouse over the inventory until an item lights up, then "
                   "scan again")
    found = bag_items(shop, grid)
    shop.park()
    tell(2)
    plan, slots = sp.load(sp.PLAN, None) or {}, ir.load_slots()
    cache, seen = sp.load(sp.CACHE, {}), sp.load(sp.TOTALS, {})
    past = history(cache, plan.get("league"))
    items = [by_history(sp.at_once(entry("bag", 0, where, text, looks), slots, cache, plan.get("league"), plan.get("rates"), seen),
                        past, slots) for text, where, looks in found]
    sp.save(BAG, {"at": time.time(), "items": items})
    say(f"{len(items)} items in {time.monotonic() - begun:.1f} s ({time.monotonic() - start:.1f} s in all): "
        f"{sum(e['verdict'] == 'VENDOR' for e in items)} to vendor or salvage, the rest can go to the Trash tabs"
        if items else "The inventory is empty")


# ---------- the Ritual's rewards ----------

def ritual_grid(a, geo):
    """Grid of the open Favours window, or None."""
    found = fit_grid(a, geo, "ritual", rows=RITUAL_ROWS)
    return found[1] if found else None


def replaced(items, a, grid):
    """(numbers of the rewards that are no longer in their place: bought, or others after a reroll; does an item lie where none of the
    rest is?). None while one is under the cursor, which turns its ground green: tooltips let the items behind them shine through, so
    that they look like others."""
    view, local = bag_view(a, grid, RITUAL_ROWS), (0, 0, grid[2], N)
    k = max(3, round(grid[2]) // 8)
    for r in range(RITUAL_ROWS):
        for c in range(N):
            x, y, s = cell_box(local, c, r)
            corners = [view[v:v + k, u:u + k].reshape(-1, 3).mean(0) for u in (x + 5, x + s - 5 - k) for v in (y + 5, y + s - 5 - k)]
            if sum(m[1] >= 18 and m[1] > 1.5 * max(m[0], m[2]) for m in corners) >= 2:
                return None
    left = {id(e) for e in in_place(items, view, local)}
    known = {tuple(c) for e in items if id(e) in left for c in e["cells"]}
    other = any((c, r) not in known and item_background(view, local, c, r) for c in range(N) for r in range(RITUAL_ROWS))
    return frozenset(i for i, e in enumerate(items) if id(e) not in left), other


def ritual_covered(a, grid):
    """Does another window lie over the Favours? Compared above the grid, at the bar with the tribute, where nothing is drawn."""
    x, y, s, _ = grid
    y0, w, h = round(y - 1.5 * s), round(6 * s), round(1.3 * s)
    return game.covered(WINDOW_ID, (x, y0, w, h), a[y0:y0 + h, x:x + w])


def tribute(a, geo, grid, cell, name):
    """What the item under the cursor costs, from the end of its tooltip ("Cost: 1,800x Tribute"); the copied text does not
    say. None when it can't be read, or when the tooltip is not (yet) that of `name`."""
    k, x = geo.k, cell_box(grid, *cell)[0]
    box = int(max(geo.left, x - 780 * k)), int(geo.top), int(min(geo.right, x + 900 * k)), int(geo.top + 1440 * k)
    found = words(a, box)
    cost = next((w for w in found if re.match(r"\W*COST\b", w[0], re.I)), None)
    if not cost or not any(same_name(w[0], name) for w in found):
        return None
    x, y = cost[1:]
    text = line(a, (int(max(geo.left, x - 130 * k)), int(y + 16 * k), int(x + 130 * k), int(y + 48 * k)))
    m = re.match(r"\W*(\d{1,3}(?:[,.]\d{3})*)\s*[xX×]", text)  # a whole number or none: "1,1;55x" must not pass for 55
    return int(re.sub(r"\D", "", m[1])) or None if m else None


def ritual(say):
    """Read the rewards of the Ritual on screen, with their cost, into the plan. Stackable ones (omens) have their price at once,
    from poe.ninja; the others are looked up on the trade site, before everything else."""
    from concurrent.futures import ThreadPoolExecutor
    import currency
    os.environ["OMP_THREAD_LIMIT"] = "1"  # several tesseracts at once: one core each
    shop = Shop(say, "ritual")
    grid = ritual_grid(shop.a, shop.geo)
    if not grid or shop_grid(shop.a, shop.geo):  # at 16:9 the lines of a quad tab fit, too
        raise Stop(f"The Ritual's rewards (Favours) are not on screen, or in the controller's layout, which this can't read yet "
                   f"(screenshot kept in {keep_shot()})")
    played = league()
    pool = ThreadPoolExecutor(5)
    try:
        table, costs = pool.submit(currency.prices, played), {}

        def seen(text, cell, wait=0.12):
            time.sleep(wait)  # the tooltip fades in
            costs[cell] = pool.submit(tribute, grab(shop.geo), shop.geo, grid, cell, sp.parse(text)["name"])
        shop.stage = (1, "")
        shop.progress("0 items", 0)
        found = bag_items(shop, grid, RITUAL_ROWS, ritual_grid, "Ritual's window", seen)
        tell(2)
        for text, where, _ in found:  # its tooltip came late: once more, slower
            cell = next(q for q in costs if q in where)
            if not costs[cell].result():
                shop.hands.move(*shop.centre(grid, *cell))
                seen(text, cell, 0.5)
        shop.park()
        if not found:
            raise Stop("No rewards read in the Ritual's window")
        table, costs = table.result(), {cell: cost.result() for cell, cost in costs.items()}
    finally:  # after Esc, nothing that still waits is begun
        pool.shutdown(wait=False, cancel_futures=True)
    fresh = []
    for text, where, looks in found:
        e = {**entry("ritual", 0, where, text, looks), "tribute": next((v for q, v in costs.items() if q in where), None)}
        if "Rarity: Currency" in text and table and (hit := currency.stack(text, table)):
            e.update(verdict="PRICE", value=hit, why="price from poe.ninja")
        fresh.append(e)
    plan = sp.load(sp.PLAN, None) or {"items": []}
    plan.update(league=played, items=fresh + [e for e in plan["items"] if e.get("place") != "ritual"])
    sp.save(sp.PLAN, plan)
    unread = sum(not e["tribute"] for e in fresh)
    say(f"{len(fresh)} rewards of the Ritual read" + (f", the cost of {unread} could not be read" if unread else ""))


def per_tribute(e):
    """Exalted for 100 tribute, or None while the price or the cost is not known."""
    return 100 * e["value"] / e["tribute"] if e.get("tribute") and e["value"] is not None else None


def ritual_tags(items):
    """[(cells, colour, label)] for the rewards: green is the most value for the tribute."""
    best = max((v for e in items if (v := per_tribute(e))), default=None)
    out = []
    for e in items:
        if mark := GEAR.mark(e["text"]):
            out.append((e["cells"], BUILD, mark[0] + (f", {worth(e['value'])}" if e["value"] is not None else "")))
        elif e["value"] is not None:
            out.append((e["cells"], "#4ade80" if best and per_tribute(e) == best else "#fbbf24", worth(e["value"])))
        else:
            out.append((e["cells"], "#a8a29e", "…" if not e["verdict"] else "vendor" if e["verdict"] == "VENDOR" else "?"))
    return out


def worth(value):
    import currency
    rate = (sp.load(currency.STORE, None) or {}).get("divine")
    return currency.label(value, {"divine": rate or float("inf")})


HISTORY = 20     # this many rares of a class must have been priced before their history counts
HOPELESS = 0.03  # and at most this share of them was worth listing: then the next one goes to the vendor unseen...
STRONG = 3       # ...unless it has more strong mods than this


def history(cache, league):
    """{item class: (rares priced so far, how many of them were worth listing)}"""
    out = {}
    for key, hit in cache.items():
        at = key.find("Item Class:")
        if at < 0 or hit.get("value") is None or "\nby hand\n" in key[:at] or not key.startswith(f"{league}\n") \
                or "Rarity: Rare" not in key[at:at + 80]:
            continue
        w, h = inv.item_size(key[at:])
        kind = key[at:].split("\n")[0].split(":", 1)[1].strip()
        n, sold = out.get(kind, (0, 0))
        out[kind] = n + 1, sold + (hit["value"] >= sp.vendor_below(w * h))
    return out


def by_history(e, past, slots):
    """Fill in "vendor" for a rare of a class that hardly ever sells."""
    item = sp.parse(e["text"])
    n, sold = past.get(item["class"], (0, 0))
    if e["verdict"] or item["rarity"] != "rare" or item["unidentified"] or n < HISTORY or sold > HOPELESS * n:
        return e
    rated = re.findall(r"T(\d+) \(best T(\d+)\)", "\n".join(ir.review(e["text"], slots)[2]))
    if sum(int(t) <= int(best) + 1 for t, best in rated) <= STRONG:
        e.update(verdict="VENDOR", why=f"{sold} of {n} rare {item['class']} priced so far were worth listing")
    return e


def bag_tag(e):
    """(colour, label) for an inventory item, or None: keep it for the price search."""
    if mark := GEAR.mark(e["text"]):
        return BUILD, mark[0]
    if sp.salvage(e) and e["verdict"] == "VENDOR":
        return "#f97316", "salvage"
    return ("#ef4444", "vendor") if e["verdict"] == "VENDOR" else None


def bag_covered(a, grid):
    """Does another window lie over the inventory? Compared below its grid, where no frame is drawn."""
    x, y, s, n = grid
    y0, w, h = round(y + (BAG_ROWS + .1) * s), round(n * s), round(.25 * s)
    return game.covered(WINDOW_ID, (x, y0, w, h), a[y0:y0 + h, x:x + w])


def press_button(shop, name, times=1):
    x, y = shop.geo.at(DIALOG[name][0], DIALOG[name][1] + shop.geo.dialog)
    shop.point(x, y)
    for _ in range(times):
        shop.hands.click()
        time.sleep(0.06)
    time.sleep(0.3)


def close_dialog(shop):
    """Leave the price dialog without listing. Raises Stop when it stays."""
    for _ in range(2):
        shop.escape()
        time.sleep(0.6)
        shop.a = shop.look()
        if dialog(shop.a, shop.geo) is None:
            return
    raise Stop("The price dialog did not close: close it in the game (nothing was listed)")


def dial(shop, now, amount):
    """Bring the dialog's amount from `now` to `amount`; returns what it shows in the end. Near: the arrow buttons.
    Far: type it, and if the field takes no typing, the double arrows, whose step is learnt from what they do."""

    def shown():
        shop.a = shop.look()
        d = dialog(shop.a, shop.geo)
        if d is None:
            raise Stop("The price dialog closed by itself: stopped. Check the item in the shop")
        return d[0]
    if abs(amount - now) > 15:
        press_button(shop, "field")
        shop.hands.press("ctrl", "a")
        for ch in str(amount):
            shop.hands.press(ch, hold=0.03)
        time.sleep(0.2)
        now = shown()
        for _ in range(12):
            if now is None or abs(amount - now) <= 15:
                break
            before, way = now, "up+" if amount > now else "down+"
            press_button(shop, way)
            now = shown()
            if now is None or now == before:
                break
            step = abs(now - before)
            more = abs(amount - now) // step if (amount > now) == (way == "up+") else 0
            if more > 1:
                press_button(shop, way, min(more, 40))
                now = shown()
    for _ in range(4):  # a click may get lost: look, and correct
        if now is None or now == amount or abs(amount - now) > 40:
            break
        press_button(shop, "up" if amount > now else "down", abs(amount - now))
        now = shown()
    return now


def pick_currency(shop, name):
    """Choose a currency in the dialog's drop-down list by its name. True if the dialog then shows it."""
    press_button(shop, "drop")
    time.sleep(0.3)
    shop.a = shop.look()
    row = next((w for w in words(shop.a, shop.geo.box_of(DIALOG["options"], shop.geo.dialog)) if exact_name(w[0], name)), None)
    if not row:
        return False
    shop.point(row[1], row[2])
    shop.hands.click()
    time.sleep(0.5)
    shop.a = shop.look()
    d = dialog(shop.a, shop.geo)
    return bool(d and d[1] and exact_name(d[1], name))


def exact_name(read, name):
    """Stricter than same_name: "Greater Exalted Orb" is not "Exalted Orb"."""
    from difflib import SequenceMatcher
    read, name = (re.sub(r"[^a-z]", "", s.lower()) for s in (read, name))
    return abs(len(read) - len(name)) <= 2 and SequenceMatcher(None, read, name).ratio() >= 0.88


def set_price(shop, grid, cell, note, amount, currency):
    """Returns "set", or why the item was left alone. The dialog is read before anything is changed and again before
    List Item is pressed. Raises Stop when the listing does not end up as asked."""
    if currency not in CURRENCY or note[1] not in CURRENCY:
        return f"change {note[1]} to {amount} {currency} by hand"
    shop.point(*shop.centre(grid, *cell))
    before = shop.look()
    shop.hands.click("right")
    for _ in range(3):  # it fades in
        time.sleep(0.4)
        shop.a = shop.look()
        seen = dialog(shop.a, shop.geo)
        if seen and seen[0] == note[0]:
            break
    if seen is None:
        if dimmed(before, shop.a, shop.geo):  # something is open all the same: never go on over it
            kept = keep_shot()
            shop.escape()
            time.sleep(0.6)
            shop.a = shop.look()
            if dimmed(before, shop.a, shop.geo):
                raise Stop(f"A dialog is open that was not recognised: close it in the game (screenshot kept in {kept})")
            return f"dialog not recognised (screenshot kept in {kept})"
        return "locked (no price dialog)"
    if seen[0] != note[0] or not seen[1] or not exact_name(seen[1], CURRENCY[note[1]]):
        close_dialog(shop)
        return f"dialog not readable (it seems to say {seen[0]} {seen[1]})"
    if currency != note[1] and not pick_currency(shop, CURRENCY[currency]):
        close_dialog(shop)
        close_dialog(shop) if dialog(shop.a, shop.geo) else None
        return f"change the currency to {amount} {currency} by hand"
    dial(shop, note[0], amount)
    seen = dialog(shop.a, shop.geo) if shop.a is not None else None
    if not seen or seen[0] != amount or not seen[1] or not exact_name(seen[1], CURRENCY[currency]):
        close_dialog(shop)
        return f"could not dial {amount} {currency} (it showed {seen and seen[0]} {seen and seen[1]})"
    press_button(shop, "list")
    time.sleep(0.6)
    text = shop.copy_new(grid, *cell)
    now = sp.note_of(text) if text else None
    if now != (amount, currency):
        raise Stop(f"Asked for {amount} {currency}, the item now says {now}: stopped. Check it in the shop")
    return "set"


def price(say, one=False):
    plan = sp.load(sp.PLAN, None)
    if not plan or not any(e["todo"] for e in plan["items"]):
        raise Stop("Nothing to price: read the shop first")
    shop = Shop(say)
    waiting = {}
    # stash items may have been listed since: matched by text too, after the shop's own entries
    for e in sorted((e for e in plan["items"] if e.get("place") != "ritual"), key=lambda e: e.get("place") == "stash"):
        waiting.setdefault(sp.key_of(e["text"]), []).append(e)
    done = locked = in_a_row = 0
    total = sum(e["todo"] for e in plan["items"])
    # items may have moved or sold since: every tab is walked again and matched by text
    for i in range(len(shop.tabs)):
        shop.stage, shop.share = (1, f"tab {i + 1} of {len(shop.tabs)}"), (done + locked) / max(1, total)
        shop.progress("opening it")
        grid = shop.open_tab(i)
        plan.setdefault("heads", {})[f"shop:{i}"] = head_code(shop.a, shop.geo, grid)
        for text, where in shop.items(i, grid):
            twins = waiting.get(sp.key_of(text))
            if not twins:
                continue
            e = twins.pop(0)
            note = sp.note_of(text)
            e.pop("folder", None)
            e.update(place="shop", tab=i, cells=where, note=note, looks=shop.looks_now)
            if not e["todo"]:
                continue
            if not note:
                e["result"] = "no price on it yet: list it once by hand"
                continue
            if note == (e["amount"], e["currency"]):
                e.update(todo=False, result="already at this price")
                continue
            try:
                shop.share = (done + locked) / max(1, total)
                tell(1, f"{done + locked + 1} of {total}: {e['title']}", shop.share)
                # copying left the cursor on the item
                e["result"] = set_price(shop, grid, where[0], note, e["amount"], e["currency"])
            except (Stop, Escaped) as stop:
                e["result"] = "stopped here: check it" if isinstance(stop, Escaped) else "FAILED: check it"
                sp.save(sp.PLAN, plan)
                raise
            if e["result"] == "set":
                e.update(todo=False, note=[e["amount"], e["currency"]])
                done, in_a_row = done + 1, 0
                say(f"{e['title']}: {note[0]} {note[1]} -> {e['amount']} {e['currency']}")
            else:
                locked, in_a_row = locked + 1, in_a_row + 1
                say(f"{e['title']}: {e['result']}")
                shop.park()
            sp.save(sp.PLAN, plan)
            if one and done:
                say("set one price as a test")
                return
            if in_a_row >= 8 and not done:
                raise Stop("8 items in a row opened no price dialog: stopped. They may all be locked (new prices lock "
                           "an item for a while)")
    tell(2)
    sp.save(sp.PLAN, plan)
    shop.park()
    say(f"prices set: {done}, locked or skipped: {locked}")


BUILD = "#d946ef"  # items better than what the character wears: their own colour, and a thick frame
GEAR = upgrade.Gear(lambda m: print(m, flush=True))


def tag_of(e):
    """(colour, label) the overlay shows for a plan entry, or None when nothing has to change. Upgrades for
    the character are always marked, whatever the market pays, and never as "vendor"."""
    if mark := GEAR.mark(e["text"]):
        return BUILD, mark[0] + (", " + price_label(e) if e["verdict"] == "PRICE" else "")
    if e["verdict"] is None:
        return "#a8a29e", "…"
    if sp.salvage(e):
        return "#f97316", "salvage"
    if e["verdict"] == "VENDOR":
        return "#ef4444", "vendor"
    if e["verdict"] == "BASE":
        return "#06b6d4", "base"
    if e["verdict"] == "PRICE":
        return ("#22c55e", price_label(e)) if e["todo"] else None
    return None if e["why"].startswith("stackable") else ("#eab308", "?")


def tesseract(img, *options):
    """OCR of a picture at three times its size."""
    from PIL import Image
    png = io.BytesIO()
    img.resize((img.width * 3, img.height * 3), Image.LANCZOS).save(png, "PNG")
    return desk.quiet([desk.tesseract(), "stdin", "stdout", *options], input=png.getvalue(), capture_output=True).stdout.decode("utf-8", "replace")


def words(a, box):
    """[(text, x, y)] of the text lines in a screen area, by OCR."""
    from PIL import Image
    x0, y0, x1, y1 = box
    # only the bright lettering, dark on white: the leather behind it confuses the OCR
    ink = np.clip((a[y0:y1, x0:x1].mean(axis=2) - 95) / 70, 0, 1)
    img = Image.fromarray((255 * (1 - ink)).astype(np.uint8))
    out = tesseract(img, "--psm", "11", "tsv")
    lines = {}
    for row in out.splitlines()[1:]:
        c = row.split("\t")
        if len(c) == 12 and c[11].strip():
            lines.setdefault(tuple(c[1:5]), []).append((c[11].strip(), *map(int, c[6:10])))
    return [(" ".join(w[0] for w in ws), x0 + (min(w[1] for w in ws) + max(w[1] + w[3] for w in ws)) // 6,
             y0 + sum(2 * w[2] + w[4] for w in ws) // (6 * len(ws))) for ws in lines.values()]


def line(a, box, *options):
    """The text of a one-line screen area by OCR."""
    from PIL import Image
    x0, y0, x1, y1 = box
    ink = np.clip((a[y0:y1, x0:x1].mean(axis=2) - 60) / 90, 0, 1)
    ys, xs = np.where(ink > 0.4)
    if not len(xs):
        return ""
    ink = np.pad(ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1], 12)
    img = Image.fromarray((255 * (1 - ink)).astype(np.uint8))
    return tesseract(img, "--psm", "7", *options).strip()


def number(a, box):
    """The number in a small screen area, or None."""
    digits = re.sub(r"\D", "", line(a, box, "-c", "tessedit_char_whitelist=0123456789,."))
    return int(digits) if digits else None


def dialog(a, geo):
    """(amount, currency name) shown in the open price dialog (either may be None), or None without a dialog. Sets
    geo.dialog: how far its lower part (currency, amount, buttons) is from the place in DIALOG."""
    title = next((w for w in words(a, geo.box_of(DIALOG["title"])) if same_name(w[0], "Set Item Price")), None)
    if not title:
        return None
    geo.dialog = TITLE_Y - (title[2] - geo.top) / geo.k  # the title moves down by as much as the buttons move up
    return number(a, geo.box_of(DIALOG["amount"], geo.dialog)), line(a, geo.box_of(DIALOG["currency"], geo.dialog)) or None


def dimmed(before, now, geo):
    """Did the game darken the shop, as it does behind a dialog?"""
    x0, y0, x1, y1 = geo.box("tabs")
    return now[y0:y1, x0:x1].mean() < 0.75 * before[y0:y1, x0:x1].mean()


def same_name(read, name):
    from difflib import SequenceMatcher
    read, name = (re.sub(r"[^a-z0-9]", "", s.lower()) for s in (read, name))
    return bool(read) and SequenceMatcher(None, read, name).ratio() >= 0.75


def tiles(a, geo):
    """The thumbnails of the open stash folder: [(x, y, cells look filled)] with the click position."""
    out = []
    for j in range(3):
        for i in range(3):
            x, y = geo.at(TILE["x"] + i * TILE["dx"], TILE["y"] + j * TILE["dy"])
            side = TILE["side"] * geo.k
            p = a[int(y):int(y + side), int(x):int(x + side)]
            red, green, blue = p[..., 0], p[..., 1], p[..., 2]
            g = p.mean(axis=2)
            # a tab shows its cell lines; an unused place is a smooth dark panel
            if np.abs(np.diff(g, axis=1)).mean() < 1.5:
                continue
            item = ((blue >= 18) & (red < 14) & (green < 14)) | ((red >= 18) & (green < 14) & (blue < 14))
            out.append((int(x + side / 2), int(y + side / 2), float(item.mean())))
    return out


def price_label(e):
    return f"{e['amount']} " + {"exalted": "ex", "divine": "div"}.get(e["currency"], e["currency"])


def best_tab(entries, real, blocked=(), place=None, head=None, heads=None):
    """The entries of the scanned tab that is on screen, or None. Told by its name as a picture (`head` against the
    ones kept at the scan), so items may come and go; of tabs with the same name by which cells hold items. Never by the
    cells alone: full tabs look alike. Cells in `blocked` (under a tooltip) say nothing."""
    tabs = {}
    for e in entries:
        if place is None or e.get("place", "shop") == place:
            tabs.setdefault((e.get("place", "shop"), e["tab"]), []).append(e)

    def share(group):
        cells = {tuple(c) for e in group for c in e["cells"]} - set(blocked)
        return len(cells & real) / max(1, len(cells | real))
    named = [k for k in tabs if head and same_head(head, (heads or {}).get(f"{k[0]}:{k[1]}"))]
    return max((tabs[k] for k in named), key=share) if named else None


def tab_by_items(entries, a, grid, place="stash"):
    """best_tab() for mouse and keyboard, where the names lie in a bar that scrolls: the scanned tab most of whose items
    are in their places, told by their pictures."""
    tabs = {}
    for e in entries:
        if e.get("place", "shop") == place and all(max(c) < grid[3] for c in e["cells"]):
            tabs.setdefault(e["tab"], []).append(e)
    here = {t: len(in_place(g, a, grid)) for t, g in tabs.items()}
    best = max((t for t in tabs if here[t] >= 0.5 * len(tabs[t])), key=here.get, default=None)
    return tabs[best] if best is not None else None


def head_code(a, geo, grid):
    """The tab's name as a small black and white picture, in text form for the plan. "" with mouse and keyboard: see tab_by_items()."""
    if is_mouse(geo, grid):
        return ""
    return base64.b64encode(np.packbits(header(a, geo, grid).mean(axis=2) > 110).tobytes()).decode()


def same_head(one, two):
    if not one or not two or len(one) != len(two):
        return False
    x, y = (np.frombuffer(base64.b64decode(v), np.uint8) for v in (one, two))
    return int(np.unpackbits(x ^ y).sum()) < 15


def looks_of(a, grid, cells):
    """An item's picture in 6 x 6 grey values per cell, to notice when another item lies there."""
    out = []
    for c, r in sorted(tuple(q) for q in cells):
        x, y, s = cell_box(grid, c, r)
        p = a[y + 3:y + s - 3, x + 3:x + s - 3].mean(axis=2)
        k = min(p.shape) // 6
        out += [int(v) for v in p[:6 * k, :6 * k].reshape(6, k, 6, k).mean(axis=(1, 3)).ravel()]
    return out


def clean_looks(views, grid, cells):
    """looks_of() an item from several looks at its tab, or None. Each look has a tooltip somewhere over the grid, so every
    cell is taken from looks that show an item's background there and agree with the most others."""
    local, out = (0, 0, *grid[2:]), []
    for cell in sorted(tuple(q) for q in cells):
        shown = [v for v in views if item_background(v, local, *cell)]
        seen = np.array([looks_of(v, local, [cell]) for v in shown or views])
        agree = (np.abs(seen[:, None] - seen[None]).mean(axis=2) < 3).sum(axis=1)
        if not shown and agree.max() < 2:
            return None
        out += [int(v) for v in seen[agree.argmax()]]
    return out


def still_there(e, a, grid, least=0.7):
    """Is the plan's item still in its place? (Not when it is hidden by a tooltip either, but then so is its frame.) The
    item under the cursor is lit up and matches less: 0.6 to 0.8; one under a tooltip under 0.4."""
    old = e.get("looks")
    if not old:
        return True
    now = looks_of(a, grid, e["cells"])
    if len(now) != len(old) or np.std(now) < 1:
        return False
    return np.std(old) < 1 or np.corrcoef(old, now)[0, 1] > least


def place_of(geo, grid, a=None):
    """"shop" or "stash", by where the grid is. With mouse and keyboard the window's title in the picture `a` tells; "" if unreadable."""
    if is_mouse(geo, grid):
        return "stash" if mouse_place(geo, grid) == "stash_mouse" else mouse_title(a, geo)
    shop_x, stash_x = (geo.at(*REF[k])[0] for k in ("grid", "stash"))
    return "shop" if abs(grid[0] - shop_x) < abs(grid[0] - stash_x) else "stash"


def header_box(geo, grid):
    # from the panel's fixed place: the grid is found a pixel to either side, depending on the items in it
    k = geo.k
    if is_mouse(geo, grid):
        x0, y0, x1, y1 = MOUSE_TABS
        if mouse_place(geo, grid) == "low_mouse":  # both rows
            y1 = MOUSE_ROW[3] + 2
        return int(geo.left + x0 * k), int(geo.top + y0 * k), int(geo.left + x1 * k), int(geo.top + y1 * k)
    x0, y0 = geo.at(*REF["grid" if place_of(geo, grid) == "shop" else "stash"])
    return int(x0 + 170 * k), int(y0 - 95 * k), int(x0 + 650 * k), int(y0 - 38 * k)


def header(a, geo, grid):
    """The strip above the grid (tab name): changes when another tab opens or the panel closes, and the overlay never
    covers it."""
    x0, y0, x1, y1 = header_box(geo, grid)
    return a[y0:y1, x0:x1].astype(np.int16)


def covered_up(a, geo, grid):
    """Does another window lie over the game there? (The game's own picture does not show it.)"""
    if not FAST:
        return False
    x0, y0, x1, y1 = header_box(geo, grid)
    return game.covered(WINDOW_ID, (x0, y0, x1 - x0, y1 - y0), a[y0:y1, x0:x1])


class Frames(game.Pane):
    """The frames and labels over the grid: one window cut to their shape, so that the rest of the game stays visible."""

    def show(self, grid, tags):
        """tags: [(cells, colour, text)]"""
        from PIL import Image, ImageDraw
        if not tags:
            self.clear()
            return
        side = round(grid[2] * grid[3]) + 2
        img, rects = Image.new("RGB", (side, side)), []
        draw = ImageDraw.Draw(img)

        def fill(x, y, w, h, colour):
            draw.rectangle((x, y, x + w - 1, y + h - 1), fill=colour)
            rects.append((x, y, w, h))
        for cells, colour, text in tags:
            cs, rs = [c for c, _ in cells], [r for _, r in cells]
            x, y, s = cell_box(grid, min(cs), min(rs))
            x, y = x - grid[0], y - grid[1]
            w, h, b = (max(cs) - min(cs) + 1) * s, (max(rs) - min(rs) + 1) * s, max(2, s // 18)
            b *= 2 if colour == BUILD else 1
            for bx, by, bw, bh in ((x, y, w, b), (x, y + h - b, w, b), (x, y, b, h), (x + w - b, y, b, h)):
                fill(bx, by, bw, bh, colour)
            strip = max(14, s // 3)
            fill(x + b, y + h - b - strip, w - 2 * b, strip, "#111111")
            size = strip - 3
            while size > 7 and draw.textlength(text, guide.font(size)) > w - 2 * b - 2:
                size -= 1
            draw.text((x + w / 2, y + h - b - strip / 2), text, fill=colour, font=guide.font(size), anchor="mm")
        self.paint(grid[0], grid[1], img, rects)


def in_place(group, a, grid, shown=()):
    """The entries whose item is in its place and in sight. One that is `shown` already keeps its frame under the cursor."""
    gone = empty_cells(a, grid)
    return [e for e in group if not any(tuple(c) in gone for c in e["cells"])
            and still_there(e, a, grid, 0.5 if e["cells"] in shown else 0.7)]


def look(png, window):
    geo = Geometry(window, (3440, 1366))
    a = rgb(png)
    tabs, grid = shop_tabs(a, geo), shop_grid(a, geo)
    print("tabs", tabs, "active", active_tab(tabs), "chat", chat_open(a, geo))
    print("grid", grid, "occupied", occupied(a, grid) if grid else None)


def main():
    def say(m):
        print(m, flush=True)
    global ESC, FAST, GUIDE, LEAVING
    try:
        game.setup()
        FAST = True
    except Exception as e:  # Linux without compiler or libsystemd headers: slower, not broken
        print(f"fast screenshots not available ({e})", flush=True)
    cmd = sys.argv[1:2]
    try:
        if cmd and cmd[0] in ("read", "price", "stash", "folder", "inventory", "ritual"):  # they hold the mouse and keyboard: Esc ends them
            signal.signal(desk.STOP, on_escape)
            desk.on_end(lambda *_: sys.exit(143))  # so that the key is given back below
            ESC = game.EscStop(insist).arm()
            if window := window_state()[1]:
                GUIDE = guide.Guide(cmd[0], window)
        if cmd == ["read"]:
            read(say)
        elif cmd == ["price"]:
            price(say, "--one" in sys.argv)
        elif cmd == ["stash"]:
            stash(say)
        elif cmd == ["folder"]:
            folder(say)
        elif cmd == ["inventory"]:
            inventory(say)
        elif cmd == ["ritual"]:
            ritual(say)
        elif cmd == ["look"]:
            look(sys.argv[2], json.loads(sys.argv[3]) if len(sys.argv) > 3 else [1680, 0, 3440, 1440])
        else:
            sys.exit(__doc__)
    except (Stop, Escaped) as e:
        LEAVING = True
        say(f"STOP {e}")
        sys.exit(3)
    finally:
        LEAVING = True
        signal.signal(desk.END, signal.SIG_IGN)
        if ESC:
            ESC.disarm()


if __name__ == "__main__":
    main()
