"""Prices of the Expedition's runic gems from the trade site, by gem level. Looked up once and used for a week.

The reward window writes "Skill Level 20: Skyfall" for a raised gem and "Skill: Skyfall" for one of the area's level
(`base`, read from the gem's tooltip). Supports have no level. tools/rewards.py notes what was offered (SEEN), the price search
(tools/shop_price.py, the only one to ask the trade site) looks it up, then the other runic gems.
"""
import json, re, sys, time
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shop_price as sp  # noqa: E402

SEEN = sp.SHOP / "gems_seen.json"  # {"base": level, "gems": [[name, level]]}, latest last; written by tools/rewards.py
PRICES = sp.SHOP / "gems.json"     # {"league\\nname\\nlevel": {"at", "value": exalted or None, "listed"}}
KEEP = 7 * 86400
BASE, TOP = 17, 20
CHEAP = 1  # exalted: when the level 20 gem costs no more, a lower one is not looked up
SKILLS = ("Animus Exchange", "Animus Splinters", "Bitter Dead", "Conductive Runes", "Detonate Living", "Eternal March",
          "Explosive Transmutation", "Fragments Of The Past", "Frostflame Nova", "Grim Pillars", "Hollow Shell", "Leylines",
          "Powered by Verisium", "Rain of Blades", "Refutation", "Remnants of Kalguur", "Repulsion", "Runic Reprieve", "Skyfall",
          "Triskelion Cascade", "Verisium Manifestations", "Voltaic Barrier", "Wardbound Minions")
SUPPORTS = ("Concussive Runes", "Fist Of Kalguur", "Healing Runes", "Runeforged Blades", "Runic Extraction", "Runic Infusion",
            "Scouring Flame")
KNOWN = {e["type"].lower(): e["type"] for g in json.loads((sp.ts.DATA / "items.json").read_text())["result"] if g["id"] == "gem"
         for e in g["entries"]}
LINE = re.compile(r"\W*(S?kill|Support)(?:\s+Level\s+([\dO]{1,2}))?\s*[:;.]\s*(.+)", re.I)


def base():
    return sp.load(SEEN, {}).get("base", BASE)


def gem(line, base_level):
    """(name, level or None for a support) of a line of the reward window, or None."""
    m = LINE.match(line)
    if not m:
        return None
    read = m[3].lower().strip(" .|")
    name = max(KNOWN, key=lambda k: SequenceMatcher(None, read, k).ratio() if abs(len(k) - len(read)) < 4 else 0)
    if SequenceMatcher(None, read, name).ratio() < 0.85:
        return None
    return KNOWN[name], None if m[1].lower() == "support" else int(m[2].upper().replace("O", "0")) if m[2] else base_level


def key(league, name, level):
    return f"{league}\n{name}\n{level or '-'}"


def lookup(prices, league, name, level):
    """The stored answer, however old, or None. A cheap level 20 gem answers for the lower levels, too."""
    hit = prices.get(key(league, name, level))
    if not hit and level and level < TOP:
        top = prices.get(key(league, name, TOP))
        hit = top if top and top["value"] and top["value"] <= CHEAP else None
    return hit


def offered(gems, base_level):
    """Remember what the window offered, so that it is looked up first."""
    seen = sp.load(SEEN, {"gems": []})
    new = [list(g) for g in gems if list(g) not in seen["gems"]]
    if new or seen.get("base") != base_level:
        sp.save(SEEN, {"base": base_level, "gems": seen["gems"] + new})


def due(league):
    """[(name, level)] to be looked up: what was offered, then the other runic gems. Level 20 comes before the lower ones,
    which may not need a question then."""
    seen, prices = sp.load(SEEN, {"gems": []}), sp.load(PRICES, {})
    everything = sorted((tuple(g) for g in reversed(seen["gems"])), key=lambda g: -(g[1] or 0)) + [(n, l) for l in (TOP, seen.get("base", BASE)) for n in SKILLS] + [
        (n, None) for n in SUPPORTS]

    def fresh(name, level):
        hit = lookup(prices, league, name, level)
        return hit and hit["at"] > time.time() - KEEP
    return [g for g in dict.fromkeys(everything) if g[0].lower() in KNOWN and not fresh(*g)]


def price(name, level, trade, rate):
    """{"at", "value", "listed"}: the third cheapest instant buyout for the gem at this level or higher."""
    query = {"status": {"option": "securable"}, "type": KNOWN[name.lower()], "filters": {
        "trade_filters": {"filters": {"collapse": {"option": "true"}}}}}
    if level:
        query["filters"]["misc_filters"] = {"filters": {"gem_level": {"min": level}}}
    found = trade.search(query)
    asked = sorted(p["amount"] * rate[p["currency"]] for r in trade.fetch(found)
                   if (p := r["listing"].get("price")) and p.get("currency") in rate)
    return {"at": time.time(), "value": asked[min(2, len(asked) - 1)] if asked else None, "listed": found["total"]}


def next_price(league, trade, rate, say, offered_only=False):
    """Look up one gem; False when none is due."""
    todo = due(league)
    if offered_only:
        wanted = {tuple(g) for g in sp.load(SEEN, {"gems": []})["gems"]}
        todo = [g for g in todo if g in wanted]
    if not todo:
        return False
    name, level = todo[0]
    hit = price(name, level, trade, rate)
    sp.save(PRICES, {**sp.load(PRICES, {}), key(league, name, level): hit})
    say(f"runic gem {name}{f' level {level}' if level else ''}: "
        f"{'none for sale' if hit['value'] is None else format(hit['value'], '.3g') + ' ex'} ({hit['listed']} listed), {len(todo) - 1} gems left", flush=True)
    return True
