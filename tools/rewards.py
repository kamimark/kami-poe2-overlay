"""Prices in the "Runeshape Combinations" window of the Expedition (Kalguuran remnants): what each reward in sight is worth.

Drawn once in the empty upper right part of each row; again only when the list was scrolled. tools/game_buttons.py runs it.
"""
import re, threading, time

import numpy as np

import currency
import gems
import guide
import shop_drive as drive
import shop_price as sp

# areas as in shop_drive.REF, measured with the controller layout
TITLE = (-1184.4, -1059.7, 310.7, 341.8)
LOOK, SPREAD = (96.5, 90, 77), 13.5  # mean colour of the parchment there with the lettering, and how much it varies
LIST = (-1213, -559, 350, 1069)
EDGE = -571        # the names end here
LIFT = 48          # a label's middle is this much above its name
PILE = 100         # the window does not say how much a "Verisium Pile" holds: the price is for this many
TIP = (-520, 291, 283, 1353)  # where a gem's tooltip comes up
ROWS = 108         # from one row to the next
BEST, GOOD, NONE = "#4ade80", "#fbbf24", "#a8a29e"


def is_open(patch):
    p = patch.reshape(-1, 3)
    return np.abs(p.mean(axis=0) - LOOK).max() < 8 and abs(p.mean(axis=1).std() - SPREAD) < 4


def lines(pic):
    """[(text, right edge, y)] of the dark lettering in a picture of the list, by OCR."""
    from PIL import Image
    light = pic.mean(axis=2)
    out, found = drive.tesseract(Image.fromarray((255 * np.clip((light - 50) / 80, 0, 1)).astype(np.uint8)), "--psm", "11", "tsv"), {}
    for row in out.splitlines()[1:]:
        c = row.split("\t")
        if len(c) == 12 and c[11].strip(" |.\n"):
            found.setdefault(tuple(c[1:5]), []).append((c[11].strip(), *map(int, c[6:10])))
    return [(" ".join(w[0] for w in ws), max(w[1] + w[3] for w in ws) // 3, sum(2 * w[2] + w[4] for w in ws) // (6 * len(ws)))
            for ws in found.values()]


def values(found, table, edge, level=gems.BASE, step=0):
    """[(y, exalted or None, text)] of the rewards among the lines: they end at the right edge and, `step` pixels apart, in
    rows. None: no price known. False: a gem still to be looked up."""
    league, known = table["league"], sp.load(gems.PRICES, {})
    out = []
    for text, right, y in found:
        text = re.sub(r"^\W+", "", text).strip(" |")
        if abs(right - edge) > 16 or sum(map(str.isalpha, text)) < max(5, 0.65 * len(text)):
            continue
        if is_pile(text):
            each = table["prices"].get("Verisium")
            out.append((y, each and PILE * each, text))
            continue
        hit = currency.reward(re.sub(r"^Support\W+", "", text), table) if not re.match(r"S?kill\b", text) else None
        if not hit and (g := gems.gem(text, level)):
            seen = gems.lookup(known, league, *g)
            out.append((y, seen["value"] if seen else False, f"{'Support' if g[1] is None else f'Skill Level {g[1]}'}: {g[0]}"))
            continue
        out.append((y, hit and hit[2], text))
    if step and len(out) > 2:  # noise from between the rows
        sure = [y for y, v, t in out if v or gems.LINE.match(t)] or [y for y, *_ in out]
        off = lambda y: min(abs((y - s + step / 2) % step - step / 2) for s in sure)  # noqa: E731
        out = [r for r in out if off(r[0]) < 0.12 * step]
    return out


def is_pile(text):
    return drive.same_name(text, "Verisium Pile")


class Rewards:
    def __init__(self):
        from desk.game import Pane
        self.pane, self.drawn, self.last, self.table = Pane(), None, None, None
        self.loader = self.reader = None
        self.level, self.level_known, self.tried = gems.base(), False, 0.0  # of the gems without a level in their row
        self.found, self.stamp = [], None  # the lines read, and the state of the gem prices they were drawn with
        self.load()

    def load(self):
        """The prices, in the background: they come from poe.ninja, at most once an hour."""
        def work():
            self.table = currency.prices((sp.load(sp.PLAN, None) or {}).get("league") or drive.league()) or self.table
        if not (self.loader and self.loader.is_alive()) and time.time() - (self.table or {"at": 0})["at"] > currency.FRESH:
            self.loader = threading.Thread(target=work, daemon=True)
            self.loader.start()

    def clear(self):
        self.last = None
        if self.drawn is not None:
            self.pane.clear()
            self.drawn = None

    def look(self, geo, area):
        """One round; True while the window is open. area(x, y, w, h): that part of the screen."""
        x0, y0, x1, y1 = geo.box_of(TITLE)
        if not is_open(area(x0, y0, x1 - x0, y1 - y0)):
            self.clear()
            self.level_known = False
            return False
        x0, y0, x1, y1 = geo.box_of(LIST)
        pic = area(x0, y0, x1 - x0, y1 - y0)
        ink = pic.mean(axis=2) < 75  # the lettering: the gold frame around the chosen row is not in it
        ink[:, :int(0.3 * ink.shape[1])] = False  # the runes
        for x, y, w, h in self.drawn or ():
            ink[max(0, y - 2):y + h + 2, x - 2:x + w + 2] = False
            if self.last is not None:
                self.last[max(0, y - 2):y + h + 2, x - 2:x + w + 2] = False
        still = self.last is not None and (ink ^ self.last).sum() < 0.12 * max(400, self.last.sum())
        if not still:
            self.clear()
            self.last = ink
        elif self.table:
            if self.drawn is None:
                self.found = lines(pic)
            stamp = gems.PRICES.stat().st_mtime_ns if gems.PRICES.exists() else 0, self.level
            if self.drawn is None or stamp != self.stamp:
                self.stamp = stamp
                self.draw(values(self.found, self.table, geo.at(EDGE, 0)[0] - x0, self.level, ROWS * geo.k), pic.shape, geo, x0, y0)
            self.read_level(geo, area)
        return True

    def read_level(self, geo, area):
        """The level of a gem whose row names none, from its tooltip: now and then until one was up."""
        plain = [g for t, *_ in self.found if (m := gems.LINE.match(t)) and not m[2] and (g := gems.gem(t, 0)) and g[1] is not None]
        if self.level_known or not plain or time.monotonic() - self.tried < 2 or self.reader and self.reader.is_alive():
            return
        self.tried = time.monotonic()
        x0, y0, x1, y1 = geo.box_of(TIP)
        pic = area(x0, y0, x1 - x0, y1 - y0)

        def work():
            said = [w[0] for w in drive.words(pic, (0, 0, pic.shape[1], pic.shape[0]))]
            level = next((int(m[1]) for w in said if (m := re.match(r"\W*LEVEL[:;.]\s*(\d{1,2})\b", w, re.I))), None)
            if level and any(drive.same_name(re.sub(r"^\W+", "", w), name) for w in said for name, _ in plain):
                self.level, self.level_known = level, True
                print(f"# gems of this area: level {level}", flush=True)
        self.reader = threading.Thread(target=work, daemon=True)
        self.reader.start()

    def draw(self, rows, shape, geo, x0, y0):
        from PIL import Image, ImageDraw
        img, rects, font = Image.new("RGB", (shape[1], shape[0]), guide.INK), [], guide.font(19)
        d, best = ImageDraw.Draw(img), max((v for _, v, t in rows if v and not is_pile(t)), default=0)
        right = round(geo.at(EDGE, 0)[0] - x0)
        for y, worth, text in rows:
            label = (f"{PILE} = " if is_pile(text) else "") + currency.label(worth, self.table) if worth else "…" if worth is False else "?"
            w, h, y = round(d.textlength(label, font)) + 20, 28, round(y - LIFT * geo.k - 14)
            if y < 0:
                continue
            d.text((right - w / 2, y + h / 2), label, fill=NONE if not worth else BEST if worth == best else GOOD, font=font, anchor="mm")
            rects.append((right - w, y, w, h))
        if rects:
            self.pane.paint(x0, y0, img, rects)
        elif self.drawn:
            self.pane.clear()
        self.drawn = rects
        gems.offered([g for *_, t in rows if (g := gems.gem(t, self.level))], self.level)
        print("# rewards:", "; ".join(f"{t} = {currency.label(v, self.table) if v else '-'}" for _, v, t in rows), flush=True)
