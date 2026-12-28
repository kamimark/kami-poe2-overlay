#!/usr/bin/env python3
"""Vendor search text: one quoted regex that lights up vendor items with the build's key mods at a top tier
(best or one below) for the vendor's item level. The game's search box takes regex: | . * \\d [5-9] {3} and quoted
phrases (tested in game); 248 characters went in whole, so the text is kept within 250.

  python3 tools/vendor_search.py            # level = highest item level in the last inventory scan
  python3 tools/vendor_search.py --level 45
"""
import argparse, glob, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "items" / "useful_mods.json"
LIMIT = 250

# (groups, text after the number in the item's display text, any value?) in priority order
TARGETS = [
    (["IncreasedLife"], " to maximum l", False),
    (["MovementVelocity"], "% increased mov", False),
    (["FireResistance", "ColdResistance", "LightningResistance"], "% to [cfl]\\w+ r", False),
    (["AllResistances"], "% to all e", False),
    (["LocalPhysicalDamagePercent"], "% increased ph", False),
    (["LocalIncreasedAttackSpeed", "IncreasedAttackSpeed"], "% increased att", False),
    (["GlobalIncreaseMeleeSkillGemLevel"], "melee sk", True),
    (["BaseSpirit"], " to spirit", False),
    (["AdditionalShadeLimit"], "shade l", True),
]


def at_least(n):
    """Regex for an integer >= n, matched anywhere in the text (a match inside a longer number is still >= n)."""
    n = max(1, int(n))
    s = str(n)
    if len(s) == 1:
        return f"([{s}-9]|\\d\\d)" if s != "9" else "(9|\\d\\d)"
    alts = []
    for i, ch in enumerate(s):
        rest = s[i + 1:]
        exact = not rest.strip("0")  # 80 -> [89]\d covers 80-99: no alternatives for later digits
        d = int(ch) + (0 if exact else 1)
        if d <= 9:
            cls = "\\d" if d == 0 else str(d) if d == 9 else f"[{d}-9]"
            alts.append(s[:i] + cls + "\\d" * len(rest))
        if exact:
            break
    alts.append(f"\\d{{{len(s) + 1}}}")
    return "(" + "|".join(alts) + ")"


def threshold(slots, groups, level):
    """Lowest value of a top tier (best for the level, or one below) for these groups across the build slots."""
    lows = []
    for s in slots:
        if s.get("offbuild"):
            continue
        for m in s["mods"]:
            if m["group"] not in groups:
                continue
            allowed = [t for t in m["tiers"] if t["ilvl"] <= level] or m["tiers"][-1:]
            best = allowed[0]["tier"]
            top = [t for t in m["tiers"] if best <= t["tier"] <= best + 1]
            for t in top:
                first = t["values"].split(" / ")[0]
                lows.append(float(first.split("-")[0]))
    return min(lows) if lows else None


def last_level():
    logs = sorted(glob.glob(str(ROOT / "items" / "log" / "*-inventory.txt")))
    if not logs:
        return 1
    levels = [int(x) for x in re.findall(r"Item Level: (\d+)", Path(logs[-1]).read_text())]
    return max(levels) if levels else 1


def build(level):
    slots = json.loads(DATA.read_text())
    parts = []
    for groups, tail, anyvalue in TARGETS:
        if anyvalue:
            frag = tail
        else:
            low = threshold(slots, groups, level)
            if low is None:
                continue
            frag = at_least(low) + tail
        if len('"' + "|".join(parts + [frag]) + '"') > LIMIT:
            break
        parts.append(frag)
    return '"' + "|".join(parts) + '"'


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--level", type=int)
    a = ap.parse_args()
    lvl = a.level or last_level()
    text = build(lvl)
    print(f"level {lvl}, {len(text)} chars\n{text}")
