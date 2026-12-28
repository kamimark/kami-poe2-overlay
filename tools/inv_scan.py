#!/usr/bin/env python3
"""PoE2 pad combos: stash folder scan and vendor search.

Left trigger held + R3, stash open: asks Kami PoE2 Overlay (the parent process) to scan the stash folder, "Trash", and
look its items up (tools/shop_ui.py); again while a run holds the mouse: stops it.
Right trigger held + R3, vendor open: the vendor search below. With --right inventory: the inventory scan instead.

Inventory scan: the tool screenshots the screen, finds the inventory grid and which cells
hold items, moves a virtual mouse over one cell per item (the base type's size covers the rest), sends Ctrl+Alt+C
(advanced copy, with tiers) and reads the game's clipboard. Each item is rated with the useful-mods list
(items/useful_mods.json, tools/item_review.py) and covered with semi-transparent boxes:
green USEFUL (keep / wear), purple EXCELLENT (craft base: at most 2 mods, one top valuable), cyan BASE (white item
for a build slot: craft it), gold MAYBE (one strong mod: look first), red JUNK (vendor it); uniques and non-gear
stay uncovered. B, Start or Select (closing the inventory) clear the boxes.

Vendor search: pastes the build's vendor search (tools/vendor_search.py) into the vendor's
search box; vendor items with top-tier build mods light up. Plain R3 is left to the game (Inspect).
A combo while an action runs cancels it (a scan stops before its next hover) and starts the new one. Esc stops a scan.

  .venv/bin/python tools/inv_scan.py                   # run
  .venv/bin/python tools/inv_scan.py --grid shot.png   # print the grid it finds in a screenshot
Needs what tools/desk/linux.py or tools/desk/windows.py names.
"""
import argparse, json, os, queue, sys, tempfile, threading, time

import numpy as np
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desk  # noqa: E402
import item_review as ir  # noqa: E402
from desk import game  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "items" / "log"
CONFIG = ROOT / "items" / "grid.json"
COLOURS = {"USEFUL": "#22c55e", "EXCELLENT": "#a855f7", "BASE": "#06b6d4", "MAYBE": "#eab308", "JUNK": "#ef4444"}
COLS, ROWS = 12, 5
SETTLE = 0.2  # seconds between hovering a cell and copying it: at ~10 FPS a hover can take two frames to register
NO_CHANGE = 0.6  # wait this long for the clipboard to change


# --- grid -----------------------------------------------------------------------------------------------------------

def search_grid(png):
    """Fit a COLS x ROWS lattice: coarse at 1/4 size, then refined at full size."""
    import numpy as np
    from PIL import Image
    img = Image.open(png).convert("L")
    rgb = Image.open(png).convert("RGB")
    f = 4
    small = np.asarray(img.resize((img.width // f, img.height // f), Image.BILINEAR)).astype(np.float32)
    smask = bg_mask(np.asarray(rgb.resize((img.width // f, img.height // f), Image.BOX)).astype(np.int16))
    fmask = bg_mask(np.asarray(rgb).astype(np.int16))
    cands = []  # (coarse score, x, y, cell): a cell size like 69 px is 17.25 px at 1/4 size, so keep several
    for s in range(10, 30):
        sc = lattice_scores(small, s)
        if sc is None:
            continue
        sc = np.where(inventory_only(smask, s, sc.shape, max(1, s // 8)), sc, -1e9)
        flat = np.argsort(sc, axis=None)[-3:]
        for k in flat:
            y, x = np.unravel_index(k, sc.shape)
            if sc[y, x] > 1:
                cands.append((float(sc[y, x]), int(x) * f, int(y) * f, s * f))
    cands = sorted(cands, reverse=True)[:12]
    full = np.asarray(img).astype(np.float32)
    pad = 30
    fine = (-1e9, None)
    for _, x0, y0, s0 in cands:
        X0, Y0 = max(0, x0 - pad), max(0, y0 - pad)
        for s in range(s0 - 10, s0 + 11):
            sub = full[Y0:Y0 + ROWS * s + 2 * pad + 2, X0:X0 + COLS * s + 2 * pad + 2]
            sc = lattice_scores(sub, s)
            if sc is None:
                continue
            msub = fmask[Y0:Y0 + sub.shape[0], X0:X0 + sub.shape[1]]
            # 75%: a fit shifted by a whole cell also lines up, but takes in a column of frame or a row of panel
            sc = np.where(inventory_only(msub, s, sc.shape, max(2, s // 12), need=0.75), sc, -1e9)
            y, x = np.unravel_index(np.argmax(sc), sc.shape)
            if sc[y, x] > fine[0]:
                fine = (float(sc[y, x]), (X0 + int(x), Y0 + int(y), s))
    return fine[1] if fine[0] > 5 else None


def grid_here(png, grid):
    """Does the screenshot show the inventory at this grid?"""
    import numpy as np
    from PIL import Image
    x0, y0, s = grid
    a = np.asarray(Image.open(png).convert("RGB")).astype(np.int16)
    pad = s
    sub = a[max(0, y0 - pad):y0 + ROWS * s + pad, max(0, x0 - pad):x0 + COLS * s + pad]
    if sub.shape[0] < ROWS * s + 2 or sub.shape[1] < COLS * s + 2:
        return False
    mask = bg_mask(sub)
    ox, oy = x0 - max(0, x0 - pad), y0 - max(0, y0 - pad)
    d = max(2, s // 12)
    m = mask[oy:, ox:]
    hh, ww = 1, 1
    return bool(inventory_only(m, s, (hh, ww), d)[0, 0])


# Reference calibration: the grid found in a screenshot at render 3440x1440 (window 3440x1440), in render pixels.
# PoE lays its UI out from the render height; horizontal positions scale around the centre (checked at 3440x1386).
REF_RENDER_H, REF_CENTRE_X, REF_GRID = 1440, 1720, (1977, 880, 72)


def compute_grid(identity):
    """Inventory grid (x0, y0, cell) on screen from the render size and the game window, or None."""
    if len(identity) < 5:
        return None
    _, wx, wy, ww, wh = identity
    rw, rh = game.render_size()
    k = rh / REF_RENDER_H
    gx = rw / 2 + (REF_GRID[0] - REF_CENTRE_X) * k  # render pixels
    gy = REF_GRID[1] * k
    cell = REF_GRID[2] * k
    sigma = min(ww / rw, wh / rh)  # gamescope scales the render to fit the window, centred
    ox, oy = (ww - rw * sigma) / 2, (wh - rh * sigma) / 2
    return round(wx + ox + gx * sigma), round(wy + oy + gy * sigma), round(cell * sigma)


def grid_visible(png, grid, reach=3):
    """(line score, grid nudged onto the lines) at the computed grid: ~12 with the inventory open, ~0 without."""
    from PIL import Image
    x0, y0, cell = grid
    a = np.asarray(Image.open(png).convert("L")).astype(np.float32)
    best = (-1e9, grid)
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            y, x = y0 + dy, x0 + dx
            sub = a[y - 2:y + ROWS * cell + 3, x - 2:x + COLS * cell + 3]
            sc = lattice_scores(sub, cell)
            if sc is not None and sc[2, 2] > best[0]:
                best = (float(sc[2, 2]), (x, y, cell))
    return best


INVENTORY_SCORE = 4  # line score above which the inventory is on screen


def find_grid(png, identity):
    """Inventory grid (x0, y0, cell) in screen pixels, or None. Kept in items/grid.json with the game identity it
    was found for and trusted while that identity holds (a tooltip over the grid fails any check but does not move
    it, and a fresh search can fit tooltip text); searched afresh after a game restart or a window change."""
    if CONFIG.exists():
        saved = json.loads(CONFIG.read_text())
        if isinstance(saved, dict) and saved.get("identity") == identity:
            return tuple(saved["grid"])
    try:
        g = compute_grid(identity)
    except Exception as e:
        print(f"grid from render size failed ({e}); searching the screenshot", flush=True)
        g = None
    if g:
        CONFIG.write_text(json.dumps({"identity": identity, "grid": list(g)}))
        print(f"calibrated: grid {g} for game {identity}", flush=True)
        return g
    g = search_grid(png)
    if g and grid_here(png, g):
        CONFIG.write_text(json.dumps({"identity": identity, "grid": list(g)}))
        print(f"calibrated: grid {g} for game {identity}", flush=True)
    return g


def item_background(png, grid, cell):
    """True if the cell's corners show an item background (navy: usable, red: not), not an empty cell or a
    tooltip."""
    from PIL import Image
    x0, y0, s = grid
    c, r = cell
    a = np.asarray(Image.open(png).convert("RGB")).astype(np.int16)
    d, k = max(2, s // 12), max(3, s // 8)
    x, y = x0 + c * s, y0 + r * s
    patches = [a[y + d:y + d + k, x + d:x + d + k], a[y + d:y + d + k, x + s - d - k:x + s - d],
               a[y + s - d - k:y + s - d, x + d:x + d + k], a[y + s - d - k:y + s - d, x + s - d - k:x + s - d]]
    for p in patches:
        m = p.reshape(-1, 3).mean(0)
        if (m[2] >= 18 and m[0] < 14 and m[1] < 14) or (m[0] >= 18 and m[1] < 14 and m[2] < 14):
            return True
    return False


def occupied(png, grid):
    """Cells (col, row) that hold part of an item. An empty cell matches the empty-cell look (grey corners and the
    same clover pattern as the other empty cells)."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(png).convert("RGB")).astype(np.int16)
    x0, y0, s = grid
    d, k = max(2, s // 12), max(3, s // 8)
    cells, grey_corners = {}, []
    for r in range(ROWS):
        for c in range(COLS):
            x, y = x0 + c * s, y0 + r * s
            cell = a[y + 2:y + s - 2, x + 2:x + s - 2]
            cells[(c, r)] = cell
            corners = [cell[d:d + k, d:d + k], cell[d:d + k, -d - k:-d], cell[-d - k:-d, d:d + k],
                       cell[-d - k:-d, -d - k:-d]]
            means = [p.reshape(-1, 3).mean(0) for p in corners]
            if all(m.max() < 14 and m.max() - m.min() < 5 for m in means):  # dark, neutral (not navy / red)
                grey_corners.append((c, r))
    if not grey_corners:
        return list(cells)
    template = np.median(np.stack([cells[c] for c in grey_corners]), axis=0)
    return [cr for cr, cell in cells.items() if np.abs(cell - template).mean() > EMPTY_DIFF]


EMPTY_DIFF = 6.0  # mean colour difference from the empty-cell template above which a cell holds an item


def lattice_scores(g, s):
    """score[y, x] for a COLS x ROWS lattice of cell size s with top-left corner (x, y): mean edge strength on the
    grid lines minus the same on lines shifted by half a cell."""
    H, W = g.shape
    gx = np.zeros_like(g); gx[:, 1:] = np.abs(g[:, 1:] - g[:, :-1])
    gy = np.zeros_like(g); gy[1:, :] = np.abs(g[1:, :] - g[:-1, :])
    C = np.vstack([np.zeros((1, W), g.dtype), np.cumsum(gx, 0)])   # column sums of gx
    D = np.hstack([np.zeros((H, 1), g.dtype), np.cumsum(gy, 1)])   # row sums of gy
    Lv, Lh = ROWS * s, COLS * s
    hh, ww = H - Lv - 1, W - Lh - 1
    if hh <= 0 or ww <= 0:
        return None
    def vert(off):
        acc = np.zeros((hh, ww), g.dtype)
        for k in range(COLS + (0 if off else 1)):
            xs = k * s + off
            acc += (C[Lv:Lv + hh, xs:xs + ww] - C[0:hh, xs:xs + ww])
        return acc
    def horiz(off):
        acc = np.zeros((hh, ww), g.dtype)
        for k in range(ROWS + (0 if off else 1)):
            ys = k * s + off
            acc += (D[ys:ys + hh, Lh:Lh + ww] - D[ys:ys + hh, 0:ww])
        return acc
    on = (vert(0) + horiz(0)) / ((COLS + 1) * Lv + (ROWS + 1) * Lh)
    half = s // 2
    off = (vert(half) + horiz(half)) / (COLS * Lv + ROWS * Lh)
    return on - off

def bg_mask(rgb):
    """Pixels in an inventory cell background colour: empty grey, usable navy, unusable red."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    grey = (mx < 14) & (mx - np.minimum(np.minimum(r, g), b) < 6)
    navy = (b >= 18) & (b <= 48) & (r < 14) & (g < 14)
    red = (r >= 18) & (r <= 60) & (g < 14) & (b < 14)
    return grey | navy | red

def bg_frac(mask, s, hh, ww, d):
    acc = np.zeros((hh, ww), np.float32)
    for j in range(ROWS):
        for k in range(COLS):
            acc += mask[j * s + d:j * s + d + hh, k * s + d:k * s + d + ww]
    return acc / (ROWS * COLS)

def row_frac(mask, s, hh, ww, d, j):
    """Background fraction of the cells of row j (may be -1 or ROWS: just outside the lattice)."""
    acc = np.zeros((hh, ww), np.float32)
    H, W = mask.shape
    y = j * s + d
    if y < 0 or y + hh > H:
        out = np.zeros((hh, ww), np.float32)
        lo, hi = max(0, -y), min(hh, H - y)
        if lo < hi:
            for k in range(COLS):
                out[lo:hi] += mask[y + lo:y + hi, k * s + d:k * s + d + ww]
        return out / COLS
    for k in range(COLS):
        acc += mask[y:y + hh, k * s + d:k * s + d + ww]
    return acc / COLS

def inventory_only(mask, s, shape, d, need=0.5):
    """True where the lattice is 5 rows of background (at least `need` of the cells) that does not go on above or
    below (vendor/stash grids do)."""
    hh, ww = shape
    inside = bg_frac(mask, s, hh, ww, d) >= need
    above = row_frac(mask, s, hh, ww, d, -1) < 0.5
    below = row_frac(mask, s, hh, ww, d, ROWS) < 0.5
    return inside & above & below


# --- input ----------------------------------------------------------------------------------------------------------

def vendor_search(hands):
    """Paste the build's vendor search regex into the vendor's search box: Ctrl+F, Ctrl+A, Ctrl+V."""
    import vendor_search as vs
    level = vs.last_level()
    text = vs.build(level)
    game.focus()
    game.offer(text, seconds=3)
    hands.press("ctrl", "f", hold=0.08, gap=0.03)
    time.sleep(0.25)
    hands.press("ctrl", "a", hold=0.08, gap=0.03)
    time.sleep(0.15)
    hands.press("ctrl", "v", hold=0.08, gap=0.03)
    print(f"vendor search (level {level}, {len(text)} chars): {text}", flush=True)


class Cancelled(Exception):
    """A newer pad combo replaced the running action."""


def copy_at(hands, clip, x, y, prev, settle=SETTLE, wait=NO_CHANGE, cancel=None):
    """Hover (x, y) and advanced-copy. The new clipboard text, or None if it did not change within `wait` (the same
    item as the last copy, or nothing there)."""
    hands.move(x, y)
    time.sleep(settle)
    if cancel is not None and cancel.is_set():
        raise Cancelled
    hands.copy()
    t0 = time.monotonic()
    while time.monotonic() - t0 < wait:
        if cancel is not None and cancel.is_set():
            raise Cancelled
        time.sleep(0.01)
        text = clip.read()
        if text and text != prev:
            return text
    return None


# --- scan -----------------------------------------------------------------------------------------------------------

SIZES = json.loads((ROOT / "items" / "item_sizes.json").read_text())  # tools/item_sizes.py


def item_size(text):
    """(width, height) in cells from the copied text: the base type's size, else its class's usual size, else 1x1."""
    head = text.split("--------")[0].strip().split("\n")
    cls = next((l.split(":", 1)[1].strip() for l in head if l.startswith("Item Class:")), "")
    names = [l.strip() for l in head if ":" not in l and l.strip()]
    bases = SIZES["bases"]
    for n in reversed(names):  # rare / unique: base on the last line; normal: the only line
        if n in bases:
            return tuple(bases[n])
    hits = [b for b in bases for n in names if b in n]  # magic: "Investigator's Stone Charm of the Constant"
    if hits:
        return tuple(bases[max(hits, key=len)])
    for c in (cls, cls[:-1], cls[:-2]):  # "Body Armours" -> "Body Armour", "Boots" stays
        if c in SIZES["classes"]:
            return tuple(SIZES["classes"][c])
    return 1, 1


def short_name(text):
    """The base type (e.g. "Sapphire Ring") for the box label, else the item class."""
    head = text.split("--------")[0].strip().split("\n")
    cls = next((l.split(":", 1)[1].strip() for l in head if l.startswith("Item Class:")), "?")
    names = [l.strip() for l in head if ":" not in l and l.strip()]
    bases = SIZES["bases"]
    for n in reversed(names):
        if n in bases:
            return n
    hits = [b for b in bases for n in names if b in n]
    return max(hits, key=len) if hits else cls


def scan(hands, clip, slots, shot, cancel=None):
    """[(verdict, title, body, [(col,row)...])] for every item in the inventory, plus the grid; or (None, reason)."""
    game.focus()
    identity = game.identity()
    saved = json.loads(CONFIG.read_text()) if CONFIG.exists() else None
    if isinstance(saved, dict) and saved.get("identity") == identity:
        # cursor off the grid, then wait: R3 also opens the game's Inspect tooltips over the grid
        x0, y0, s = saved["grid"]
        hands.move(x0 + 5 * s, y0 + 5.7 * s)
        time.sleep(0.05)
        hands.move(x0 + 6 * s, y0 + 5.7 * s)
    else:  # calibrating: cursor to the top of the screen, away from any inventory
        hands.move(identity[1] + identity[3] // 2 if len(identity) > 3 else 100, 5)
    time.sleep(0.5)
    ir.screenshot(shot)
    grid = find_grid(shot, identity)
    if not grid:
        return None, "no inventory grid on screen"
    score, grid = grid_visible(shot, grid)
    if score < INVENTORY_SCORE:
        return None, "Inventory not open"
    cells = occupied(shot, grid)
    x0, y0, cw = grid
    ch = cw
    occ = set(cells)
    covered = set()
    items = []  # (text, cells) per item; two identical items are two entries
    t0 = time.monotonic()
    prev = clip.read()
    hovers = 0
    def footprint(text, c, r):
        """The item's cells: of all placements of its size that contain (c, r) and fit only occupied, untaken cells,
        the one whose top-left comes first in row order (the first untaken occupied cell is always some item's
        top-left, even when that cell's own copy failed). None if it fits nowhere: the copy was late."""
        w, h = item_size(text)
        for ay in range(r - h + 1, r + 1):
            for ax in range(c - w + 1, c + 1):
                cells_ = [(ax + dx, ay + dy) for dy in range(h) for dx in range(w)]
                if all(x in occ and x not in covered for x in cells_):
                    return cells_
        return None

    for c, r in cells:  # row by row, so the first cell not yet covered is an item's top-left corner
        if cancel is not None and cancel.is_set():
            raise Cancelled
        if (c, r) in covered:
            continue
        where = None
        for attempt in range(2):  # second try slower and lower in the cell: a tooltip may cover the centre
            x, y = x0 + (c + .5) * cw, y0 + (r + (.5, .85)[attempt]) * ch
            if attempt:
                hands.move(x0 + 6 * cw, y0 + 5.7 * ch)
                time.sleep(SETTLE)
            hovers += 1
            text = copy_at(hands, clip, x, y, prev, settle=SETTLE * (1 + attempt), cancel=cancel)
            if text:
                prev = text
                where = footprint(text, c, r)
                if where:
                    break
            elif attempt and items and item_background(shot, grid, (c, r)):
                text = prev  # still nothing new on an item background: an identical copy of the last item
                where = footprint(text, c, r)
        if not where:
            if hovers >= 6 and not items:  # nothing copies: wrong grid or inventory closed
                CONFIG.unlink(missing_ok=True)  # search afresh next time
                hands.move(x0 + 6 * cw, y0 + 5.7 * ch)
                return None, "No items read: is the inventory open? (grid will be searched again)"
            continue
        covered.update(where)
        items.append((text, where))
    hands.move(x0 + 6 * cw, y0 + 5.7 * ch)  # park the cursor below the grid
    print(f"{len(cells)} cells, {hovers} hovered, {len(items)} items in {time.monotonic() - t0:.1f} s", flush=True)
    out = []
    LOG.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    (LOG / f"{stamp}-inventory.txt").write_text("\n\n=====\n\n".join(t for t, _ in items))
    for text, where in items:
        v, title, body = ir.review(text, slots)
        out.append((v, title, body, where, short_name(text)))
        print(f"{v:7} {title}  {where}", flush=True)
    return (out, grid), None


# --- overlay --------------------------------------------------------------------------------------------------------

class Boxes:
    def __init__(self):
        import tkinter as tk
        self.tk = tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.wins = []

    def _win(self, colour, alpha, x, y, w, h):
        win = self.tk.Toplevel(self.root, bg=colour)
        win.withdraw()  # place before mapping, or it stays at 0,0
        desk.WINDOWS and win.overrideredirect(True) or not desk.WINDOWS and win.attributes("-type", "dock")  # KWin blends dock windows (not override-redirect ones), no frame
        win.attributes("-topmost", True)
        win.attributes("-alpha", alpha)
        win.geometry(f"{max(1, int(w))}x{max(1, int(h))}+{int(x)}+{int(y)}")
        self.wins.append(win)
        return win

    def show(self, items, grid):
        """One rectangle per item (its footprint): translucent fill, solid border, label with what was read."""
        self.clear()
        x0, y0, cell = grid
        b = max(2, cell // 24)  # border width
        for v, title, body, where, name in items:
            colour = COLOURS.get(v)
            if not colour:
                continue
            cs, rs = [c for c, _ in where], [r for _, r in where]
            x, y = x0 + min(cs) * cell, y0 + min(rs) * cell
            w, h = (max(cs) - min(cs) + 1) * cell, (max(rs) - min(rs) + 1) * cell
            self._win(colour, 0.32, x + b, y + b, w - 2 * b, h - 2 * b)
            for bx, by, bw, bh in ((x, y, w, b), (x, y + h - b, w, b), (x, y, b, h), (x + w - b, y, b, h)):
                self._win(colour, 0.95, bx, by, bw, bh)
            label = self._win("#111111", 0.85, x + b, y + b, w - 2 * b, 1)
            lab = self.tk.Label(label, text=f"{name}\n{v}", bg="#111111", fg=colour, justify="left", anchor="w",
                                font=("Sans", max(7, cell // 9), "bold"), wraplength=w - 2 * b - 4)
            lab.pack(fill="x")
            label.update_idletasks()
            label.geometry(f"{int(w - 2 * b)}x{lab.winfo_reqheight()}+{int(x + b)}+{int(y + b)}")
        for win in self.wins:
            win.deiconify()

    def scanning(self):
        """Banner at the top centre during a sweep: touching the pad hands the game back to the controller and
        hovering stops working. Not over the grid: a window there would block the hover."""
        self.message("Scanning… don't touch the pad (Esc stops)", keep=True)

    def message(self, text, grid=None, keep=False):
        self.clear()
        win = self.tk.Toplevel(self.root, bg="#333333", padx=12, pady=8)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        self.tk.Label(win, text=text, bg="#333333", fg="white", font=("Sans", 16)).pack()
        win.update_idletasks()
        x = (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2
        win.geometry(f"+{x}+40")
        win.deiconify()
        self.wins.append(win)
        if not keep:
            self.root.after(4000, self.clear)

    def clear(self):
        for w in self.wins:
            w.destroy()
        self.wins = []


# --- main -----------------------------------------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--button", default="BTN_THUMBR")
    ap.add_argument("--device", help="part of the pad's name (default: first gamepad)")
    ap.add_argument("--right", choices=("vendor", "inventory"), default="vendor", help="what right trigger + R3 does")
    ap.add_argument("--grid", help="print the grid and occupied cells found in a screenshot")
    a = ap.parse_args()
    if a.grid:
        g = search_grid(a.grid)
        print("grid", g)
        if g:
            print("occupied", occupied(a.grid, g))
        return

    slots = ir.load_slots()
    boxes = Boxes()
    if problem := game.input_problem():
        sys.exit(problem)
    hands, clip = game.Hands(), None
    shot = Path(tempfile.gettempdir()) / "poe2-inv-scan.png"
    ui = queue.Queue()
    print(f"ready: left trigger + {a.button} scans the stash folder, right trigger + {a.button}: {a.right}", file=sys.stderr)

    job = {"thread": None, "cancel": threading.Event()}

    def run_scan(cancel):
        nonlocal clip
        clip = clip or game.Clip()
        ui.put(("clear",))  # right trigger + R3: scan the inventory
        ui.put(("scanning",))
        time.sleep(0.25)  # boxes gone before the sweep: a box over a cell blocks the game's hover
        escaped = []
        try:
            with game.EscStop(lambda: (escaped.append(1), cancel.set())):  # Esc ends the sweep like a new combo does
                result, err = scan(hands, clip, slots, shot, cancel)
        except Cancelled:
            print("scan cancelled", flush=True)
            if escaped:
                ui.put(("clear",))
                ui.put(("message", "Scan stopped"))
            return
        ui.put(("clear",))
        ui.put(("message", err) if err else ("show",) + result)

    def start(action):
        """Cancel the running action (a scan stops before its next hover) and start this one."""
        if job["thread"] and job["thread"].is_alive():
            job["cancel"].set()
            job["thread"].join(timeout=3)
        job["cancel"] = threading.Event()
        job["thread"] = threading.Thread(target=action, args=(job["cancel"],), daemon=True)
        job["thread"].start()

    def combo(trigger):
        ui.put(("clear",))
        if trigger == "right":
            start(run_scan if a.right == "inventory" else lambda cancel: vendor_search(hands))
        elif os.environ.get("POE2_PAD_TOOLS"):
            print("stash folder scan asked for", flush=True)
            desk.ASK.touch()
        else:
            ui.put(("message", "The stash scan needs Kami PoE2 Overlay"))

    def pump():
        try:
            while True:
                msg = ui.get_nowait()
                getattr(boxes, msg[0])(*msg[1:])
        except queue.Empty:
            pass
        boxes.root.after(30, pump)

    threading.Thread(target=game.watch_pad, args=(combo, lambda: ui.put(("clear",)), a.button, a.device), daemon=True).start()
    pump()
    boxes.root.mainloop()


if __name__ == "__main__":
    main()
