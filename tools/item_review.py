#!/usr/bin/env python3
"""PoE2 item review from the gamepad, read from the screen.

Press R (right stick click: the game's Inspect, which shows each mod's range and tier) on an item: the tool takes a
silent screenshot, finds the tooltip by its blue mod text, reads it with tesseract and draws a badge beside it on
top of the game: USEFUL / MAYBE / JUNK, plus each useful mod with its tier against the best tier the item level allows. Mods are
matched by their words and their (min-max) range, which pins the tier. Data: items/useful_mods.json
(tools/useful_mods.lua).

Nothing is ever sent to the game: the pad is only read, never grabbed. (Typing a copy shortcut into the game drops
it out of controller mode.)

R toggles review mode with the game's Inspect; while it is on, D-pad / left-stick moves review each item the cursor
stops on. Six reads in a row without a tooltip turn it off.

  .venv/bin/python tools/item_review.py                  # run (trigger BTN_THUMBR = right stick click)
  .venv/bin/python tools/item_review.py --button BTN_TR  # another trigger button
  .venv/bin/python tools/item_review.py --learn          # print the name of each pad button you press
  .venv/bin/python tools/item_review.py --image shot.png # review a screenshot, print to stdout
  .venv/bin/python tools/item_review.py --file item.txt  # review item text (OCR text or Ctrl+Alt+C copy)
Needs: spectacle, tesseract, tkinter; venv with evdev, numpy, pillow.
"""
import argparse, io, json, queue, re, select, subprocess, sys, tempfile, threading, time
from datetime import datetime
from pathlib import Path

import desk

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "items" / "useful_mods.json"
LOG = ROOT / "items" / "log"

# item class as the game writes it (copy: "Item Class: Daggers"; tooltip: "DAGGER: ITEM LEVEL 33"), lower case
_FORMS = {
    "Weapon (dagger, main and off hand)": ["dagger", "daggers"],
    "Helmet": ["helmet", "helmets"], "Body armour": ["body armour", "body armours"],
    "Gloves": ["gloves", "glove"], "Boots": ["boots", "boot"], "Amulet": ["amulet", "amulets"],
    "Ring": ["ring", "rings"], "Belt": ["belt", "belts"],
    "Bow": ["bow", "bows"], "Crossbow": ["crossbow", "crossbows"], "Quarterstaff": ["quarterstaff", "quarterstaves"],
    "Spear": ["spear", "spears"], "One Hand Sword": ["one hand sword", "one hand swords"],
    "Two Hand Sword": ["two hand sword", "two hand swords"], "One Hand Axe": ["one hand axe", "one hand axes"],
    "Two Hand Axe": ["two hand axe", "two hand axes"], "One Hand Mace": ["one hand mace", "one hand maces"],
    "Two Hand Mace": ["two hand mace", "two hand maces"], "Flail": ["flail", "flails"], "Claw": ["claw", "claws"],
    "Talisman": ["talisman", "talismans"], "Trap": ["trap", "traps"], "Wand": ["wand", "wands"],
    "Staff": ["staff", "staves"], "Sceptre": ["sceptre", "sceptres"], "Shield": ["shield", "shields"],
    "Buckler": ["buckler", "bucklers"], "Focus": ["focus", "foci"], "Quiver": ["quiver", "quivers"],
}
CLASS_TO_SLOT = {form: slot for slot, forms in _FORMS.items() for form in forms}
MARK = {"core": "★", "good": "○", "sell": "$"}
RANGE = re.compile(r"\(\s*(-?\d+(?:\.\d+)?)\s*[-–—:~]\s*(-?\d+(?:\.\d+)?)\s*\)")  # OCR reads "-" as ":" at times
NUMBER = re.compile(r"\d+(?:\.\d+)?")
WORD = re.compile(r"[a-z]{2,}")


def num(s):
    return f"{float(s):g}"


def tier_parts(values):
    """'26-39 / 44-66' -> ['26-39', '44-66']; '1' -> ['1']"""
    out = []
    for p in values.split(" / "):
        m = re.fullmatch(r"(-?[\d.]+)-(-?[\d.]+)", p.strip())
        out.append(f"{num(m.group(1))}-{num(m.group(2))}" if m else num(p.strip()))
    return out


OFFBUILD = set()  # slots the build never uses: rated for selling only


def load_slots():
    slots = {}
    for s in json.loads(DATA.read_text()):
        if s.get("offbuild"):
            OFFBUILD.add(s["slot"])
        mods = []
        for m in s["mods"]:
            words = set(WORD.findall(m["text"].split(", ")[0].lower()))
            mods.append((m, words, [(t, tier_parts(t["values"])) for t in m["tiers"]]))
        slots[s["slot"]] = mods
    return slots


def tidy(line, tw):
    """Cut OCR noise around a mod line: from its first number or word to its last word."""
    low = line.lower()
    found = [w for w in tw if w in low]
    starts = [low.find(w) for w in found] + [r.start() for r in RANGE.finditer(line)][:1]
    s, e = min(starts), max(low.rfind(w) + len(w) for w in found)
    while s > 0 and line[s - 1] in "+-.0123456789":
        s -= 1
    num = re.search(r"[+-]?\d+(?:\.\d+)?%?\s+$", line[:s])  # "+2 to Level…": keep the number
    if num:
        s = num.start()
    return line[s:e]


def match_line(line, mods):
    """Best (mod, tier) for one tooltip line, or None."""
    words = set(WORD.findall(line.lower()))
    ranges = [f"{num(a)}-{num(b)}" for a, b in RANGE.findall(line)]
    fixed = [num(n) for n in NUMBER.findall(RANGE.sub(" ", line))][:1]
    best, score = None, (0.0, 0)
    for m, tw, tiers in mods:
        if not tw:
            continue
        # most words in common wins: "Evasion and Energy Shield" beats "Energy Shield"
        sc = (len(tw & words) / len(tw), len(tw & words))
        if sc[0] < 0.75 or sc <= score:
            continue
        for t, parts in tiers:
            if ranges and parts[:len(ranges)] == ranges:
                best, score = (m, t, tidy(line, tw)), sc
                break
            if not ranges and len(parts) == 1 and "-" not in parts[0] and fixed == parts:
                best, score = (m, t, tidy(line, tw)), sc
                break
    return best


def review(text, slots):
    """Return (verdict, title, body lines) for one item's text."""
    lines = [l.strip() for l in text.replace("\r", "").split("\n") if l.strip()]
    cls = ilvl = None
    for i, l in enumerate(lines):
        m = re.search(r"([A-Za-z][A-Za-z ]*?)\s*:\s*item level\s*(\d+)", l, re.I)  # screen tooltip
        if m:
            cls, ilvl = m.group(1), int(m.group(2))
            break
    else:
        for i, l in enumerate(lines):
            if l.lower().startswith("item class:"):  # Ctrl+Alt+C copy
                cls = l.split(":", 1)[1]
            m = re.match(r"item level:\s*(\d+)", l, re.I)
            if m:
                ilvl = int(m.group(1))
    if not cls or not ilvl:
        return "NONE", "No item tooltip found", []
    key = re.sub(r"\s+", " ", cls.strip().lower())
    key = next((k for k in sorted(CLASS_TO_SLOT, key=len, reverse=True) if key == k or key.endswith(" " + k)), key)
    slot = CLASS_TO_SLOT.get(key)
    if not slot:
        return "SKIP", f"{cls.strip().title()} · not reviewed", []

    found, seen = [], set()
    for l in lines:
        hit = match_line(l, slots[slot])
        if not hit or id(hit[0]) in seen:
            continue
        m, t, line = hit
        seen.add(id(m))
        allowed = [x for x in m["tiers"] if x["ilvl"] <= ilvl] or m["tiers"][-1:]
        best = allowed[0]["tier"]
        found.append((m["class"], line.capitalize(), t["tier"], best, t["tier"] <= best + 1))

    top = lambda c: sum(1 for f in found if f[0] == c and f[4])
    core, good, sell = top("core"), top("good"), top("sell")
    # craft base: few explicit mods (open slots for the buyer's own) and a top valuable one
    explicit = sum(1 for l in lines if re.match(r"\{\s*(?:[A-Za-z]+ )*(Prefix|Suffix) Modifier", l))
    rarity = next((l.split(":", 1)[1].strip().lower() for l in lines if l.lower().startswith("rarity:")), "")
    craft_base = rarity in ("magic", "rare") and 0 < explicit <= 2 and core + sell >= 1
    if rarity == "normal" and slot not in OFFBUILD:  # a white base for a build slot: keep it to craft on
        verdict = "BASE"
    elif slot in OFFBUILD:  # never USEFUL: a craft base, worth a look / a sale, or vendor it
        verdict = ("EXCELLENT" if craft_base else
                   "MAYBE" if sell >= 2 or any(f[4] and f[2] <= 2 for f in found) else "JUNK")
    elif core >= 2 or core + good >= 3:
        verdict = "USEFUL"
    elif craft_base:
        verdict = "EXCELLENT"
    elif core >= 1 or sell >= 1 or good >= 2:
        verdict = "MAYBE"  # one strong mod: look before vendoring
    else:
        verdict = "JUNK"
    body = [f"{MARK[c]} T{tier} (best T{best}){' ✓' if ok else ''}  {line}"
            for c, line, tier, best, ok in sorted(found, key=lambda f: "csg".index(f[0][0]))]
    label = {"EXCELLENT": "EXCELLENT (craft base)", "BASE": "BASE (white, craft it)"}.get(verdict, verdict)
    if explicit:
        body.append(f"{explicit} explicit mod{'s' if explicit > 1 else ''}, {rarity}")
    return verdict, f"{label} · {slot if slot in OFFBUILD else key.title()} · ilvl {ilvl}", body or ["no useful mods"]


# --- screen -------------------------------------------------------------------------------------------------------

def screenshot(path):
    """Full-screen PNG. Spectacle only where our own tool can't be built: every call ends the Spectacle the user has open,
    screenshot in progress and all. It can exit before the file is written: wait for the PNG's end marker."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    try:
        from desk import game
        game.setup()
    except Exception as e:
        print(f"fast screenshots not available ({e}): using Spectacle", flush=True)
    else:
        for left in (2, 1, 0):
            try:
                game.desktop(path)
                return path
            except Exception:  # a monitor just went or came back
                if not left:
                    raise
                time.sleep(0.5)
    subprocess.run(["spectacle", "-b", "-n", "-f", "-o", str(path)], capture_output=True)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5:
        if path.exists() and path.read_bytes()[-8:-4] == b"IEND":
            break
        time.sleep(0.03)
    return path


def find_tooltip(png):
    """Crop around the largest block of blue mod text (PoE's magic-mod colour), or None."""
    import numpy as np
    from PIL import Image
    img = Image.open(png).convert("RGB")
    a = np.asarray(img).astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mask = (b > 180) & (b - r > 60) & (b - g > 60) & (abs(r - g) < 40)
    cell = 40
    H, W = mask.shape
    grid = mask[:H // cell * cell, :W // cell * cell].reshape(H // cell, cell, W // cell, cell).sum(axis=(1, 3))
    on = grid > 30
    # connected blocks of busy cells (one empty cell of slack between them)
    seen = np.zeros_like(on)
    best, best_px = None, 0
    for y0, x0 in zip(*np.nonzero(on)):
        if seen[y0, x0]:
            continue
        stack, cells = [(y0, x0)], []
        seen[y0, x0] = True
        while stack:
            y, x = stack.pop()
            cells.append((y, x))
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < on.shape[0] and 0 <= nx < on.shape[1] and on[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        px = sum(int(grid[c]) for c in cells)
        if px > best_px:
            best, best_px = cells, px
    if not best or len(best) < 4:
        return None, None
    ys, xs = [c[0] for c in best], [c[1] for c in best]
    x0, x1 = min(xs) * cell, (max(xs) + 1) * cell
    y0, y1 = min(ys) * cell, (max(ys) + 1) * cell
    # the class / item level lines sit above the mods; widen for centred short lines
    box = (max(0, x0 - 200), max(0, y0 - 340), min(W, x1 + 200), min(H, y1 + 80))
    return img.crop(box), box


def ocr(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    out = desk.quiet([desk.tesseract(), "-", "-", "--psm", "6"], input=buf.getvalue(), capture_output=True)
    return out.stdout.decode("utf-8", "replace")


def read_screen(png):
    """(tooltip text, its box on screen); ("", None) without a tooltip."""
    crop, box = find_tooltip(png)
    return (ocr(crop), box) if crop is not None else ("", None)


COLOURS = {"USEFUL": ("#1f7a2e", "white"), "EXCELLENT": ("#7e22ce", "white"), "BASE": ("#0e7490", "white"), "MAYBE": ("#b8860b", "black"), "JUNK": ("#555555", "white"),
           "SKIP": ("#555555", "white"), "UNIQUE": ("#8a4b1f", "white"), "NONE": ("#555555", "white")}


class Overlay:
    """A badge drawn on top of the game beside the tooltip (Tk on XWayland). No blue in it: the screen reader
    looks for blue mod text."""

    def __init__(self):
        import tkinter as tk
        self.tk = tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.win = None
        self.hide_job = None

    def show(self, verdict, title, body, box):
        tk = self.tk
        self.hide()
        bg, fg = COLOURS.get(verdict, COLOURS["JUNK"])
        w = tk.Toplevel(self.root, bg=bg, padx=14, pady=10)
        w.withdraw()  # place it before it maps: a mapped override-redirect window stays at 0,0
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        tk.Label(w, text=title, bg=bg, fg=fg, font=("Sans", 20, "bold"), anchor="w").pack(fill="x")
        for line in body:
            tk.Label(w, text=line, bg=bg, fg=fg, font=("Sans", 13), anchor="w", justify="left").pack(fill="x")
        w.update_idletasks()
        ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        if box:  # left of the tooltip, else right of it; top aligned
            x = box[0] - ww - 10 if box[0] - ww - 10 >= 0 else min(box[2] + 10, sw - ww)
            y = max(0, min(box[1], sh - wh))
        else:
            x, y = (sw - ww) // 2, 40
        w.geometry(f"{ww}x{wh}+{x}+{y}")
        w.deiconify()
        w.lift()
        w.update_idletasks()
        if (w.winfo_rootx(), w.winfo_rooty()) != (x, y):
            w.geometry(f"{ww}x{wh}+{x}+{y}")
        self.win = w
        self.hide_job = self.root.after(8000, self.hide)

    def hide(self):
        if self.hide_job:
            self.root.after_cancel(self.hide_job)
            self.hide_job = None
        if self.win is not None:
            self.win.destroy()
            self.win = None


def find_pad(evdev, name):
    for path in evdev.list_devices():
        d = evdev.InputDevice(path)
        keys = d.capabilities().get(evdev.ecodes.EV_KEY, [])
        if (name and name.lower() in d.name.lower()) or (not name and evdev.ecodes.BTN_SOUTH in keys):
            return d
        d.close()  # called every few seconds while the pad is away: don't leak descriptors
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--button", default="BTN_THUMBR")
    ap.add_argument("--device", help="part of the pad's name (default: first gamepad)")
    ap.add_argument("--learn", action="store_true")
    ap.add_argument("--file")
    ap.add_argument("--image")
    a = ap.parse_args()
    slots = load_slots()

    if a.file or a.image:
        text = Path(a.file).read_text() if a.file else read_screen(a.image)[0]
        v, title, body = review(text, slots)
        print(title, *body, sep="\n")
        return

    import evdev
    from evdev import ecodes as E
    pad = None
    while pad is None:
        pad = find_pad(evdev, a.device)
        if pad is None:
            print("waiting for the gamepad…", file=sys.stderr)
            time.sleep(3)
    print(f"pad: {pad.name} ({pad.path})", file=sys.stderr)
    if a.learn:
        for ev in pad.read_loop():
            if ev.type == E.EV_KEY and ev.value == 1:
                print(E.BTN.get(ev.code) or E.KEY.get(ev.code) or ev.code, flush=True)
        return

    code = E.ecodes[a.button]
    LOG.mkdir(parents=True, exist_ok=True)
    shot = Path(tempfile.gettempdir()) / "poe2-item-review.png"
    st = {"last": None, "misses": 0}
    overlay = Overlay()
    ui = queue.Queue()  # the pad thread asks; the Tk main thread draws

    def do_review(auto):
        t0 = time.monotonic()
        text, box = read_screen(screenshot(shot))
        v, title, body = review(text, slots)
        print(f"read in {time.monotonic() - t0:.2f} s", flush=True)
        if v == "NONE":
            st["misses"] += 1
            print("no tooltip on screen", flush=True)
            if not auto:
                ui.put(("show", "NONE", "No item tooltip", ["Is Inspect on and the cursor on an item?"], None))
            return
        st["misses"] = 0
        if auto and (title, body) == st["last"]:
            return  # same item as the last review
        st["last"] = (title, body)
        (LOG / f"{datetime.now():%Y%m%d-%H%M%S}.txt").write_text(text)
        print(title, *body, sep="\n  ", flush=True)
        ui.put(("show", v, title, body, box))

    def pad_loop():
        SETTLE, MAX_MISSES, DEFLECT = 0.25, 6, 40
        nav = {E.ABS_X: 128, E.ABS_Y: 128, E.ABS_HAT0X: 0, E.ABS_HAT0Y: 0}
        centred = lambda: (abs(nav[E.ABS_X] - 128) < DEFLECT and abs(nav[E.ABS_Y] - 128) < DEFLECT
                           and nav[E.ABS_HAT0X] == 0 and nav[E.ABS_HAT0Y] == 0)
        inspect, due, manual = False, None, False
        print(f"ready: press {a.button} on an item", file=sys.stderr)
        while True:
            wait = None if due is None else max(0.0, due - time.monotonic())
            if select.select([pad.fd], [], [], wait)[0]:
                for ev in pad.read():
                    if ev.type == E.EV_KEY and ev.code == code and ev.value == 1:
                        inspect = not inspect
                        print(f"review mode {'on' if inspect else 'off'}", flush=True)
                        st["misses"], st["last"], manual = 0, None, inspect
                        due = time.monotonic() + SETTLE if inspect else None  # let the tooltip draw
                        if not inspect:
                            ui.put(("hide",))
                    elif ev.type == E.EV_ABS and ev.code in nav:
                        nav[ev.code] = ev.value
                        if inspect and not centred():
                            if due is None:
                                ui.put(("hide",))  # the cursor left the item: drop its badge
                            due = time.monotonic() + SETTLE
            elif due is not None:
                if not centred():  # still holding the stick or D-pad: wait for it to rest
                    due = time.monotonic() + SETTLE
                    continue
                due = None
                do_review(auto=not manual)
                manual = False
                if st["misses"] >= MAX_MISSES:
                    inspect = False
                    print("review mode off (no tooltips)", flush=True)

    def pump():
        try:
            while True:
                msg = ui.get_nowait()
                overlay.show(*msg[1:]) if msg[0] == "show" else overlay.hide()
        except queue.Empty:
            pass
        overlay.root.after(30, pump)

    threading.Thread(target=pad_loop, daemon=True).start()
    pump()
    overlay.root.mainloop()


if __name__ == "__main__":
    main()
