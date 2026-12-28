#!/usr/bin/env python3
"""Which white (normal) base items sell for real money -> data/trade/white_bases.json.

People buy white bases to use Orbs of Chance on them (Heavy Belt: Headhunter) or to craft on. Candidates: the bases of
the expensive uniques (poe.ninja), and the bases seen when looking for dear white items in each category. Then the
price of each candidate itself: instant buyout, white, median of the cheapest five as for any item (shop_price.py).
shop_price.py looks up white items on this list; all other white bases stay "base". Run it again in a new league or
when prices moved; it takes ~20 minutes because of the trade site's limits, and goes on where it was stopped.
  python3 tools/white_bases.py [--fresh]
"""
import json, sys, time, urllib.parse, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shop_price as sp  # noqa: E402

OUT = sp.ts.DATA / "white_bases.json"
MIN_UNIQUE = 1.0     # divine: a unique worth this much makes its base a candidate
MAX_CANDIDATES = 45
CATEGORIES = ["accessory.belt", "accessory.ring", "accessory.amulet", "armour", "weapon"]


def unique_bases(league):
    """{base: (value in divine, unique)} from poe.ninja."""
    out = {}
    for kind in ("UniqueAccessories", "UniqueWeapons", "UniqueArmours"):
        url = "https://poe.ninja/poe2/api/economy/stash/current/item/overview?" + urllib.parse.urlencode(
            {"league": league, "type": kind})
        with urllib.request.urlopen(urllib.request.Request(url, headers=sp.ts.UA), timeout=20) as r:
            for l in json.load(r)["lines"]:
                worth = (l.get("primaryValue") or 0, l["name"])
                if worth > out.get(l["baseType"], (0, "")):
                    out[l["baseType"]] = worth
    return out


def white(**more):
    q = {"status": {"option": "securable"}, "filters": {
        "trade_filters": {"filters": {"collapse": {"option": "true"}}},
        "type_filters": {"filters": {"rarity": {"option": "normal"}}}}}
    if "category" in more:
        q["filters"]["type_filters"]["filters"]["category"] = {"option": more["category"]}
        q["filters"]["trade_filters"]["filters"]["price"] = {"option": "exalted", "min": 8, "max": 300}
        q["filters"]["trade_filters"]["filters"]["indexed"] = {"option": "3days"}
    if "base" in more:
        q["type"] = more["base"]
    return q


def main():
    from game_state import GameState
    league = GameState().poll()["league"] or sp.ts.leagues()[0]
    data = sp.load(OUT, {})
    if "--fresh" in sys.argv or data.get("league") != league:
        data = {"league": league, "seen": {}, "bases": {}}
    say = lambda m: print(m, flush=True)  # noqa: E731
    rate, trade = sp.rates(league), sp.Trade(league, say)
    for cat in CATEGORIES:  # what do people ask real money for?
        if cat in data["seen"]:
            continue
        found = trade.search(white(category=cat))
        names = []
        for k in (0, 10, 20):
            names += [r["item"]["baseType"] for r in trade.fetch({**found, "result": found["result"][k:k + 10]})]
        data["seen"][cat] = sorted({n for n in names if names.count(n) >= 2})
        say(f"{cat}: {found['total']} dear white items, repeated among the first: {data['seen'][cat]}")
        sp.save(OUT, data)
    uniques = unique_bases(league)
    ranked = sorted((b for b, u in uniques.items() if u[0] >= MIN_UNIQUE and not b.startswith("Rune") and b in sp.TYPES),
                    key=lambda b: -uniques[b][0])
    names = list(dict.fromkeys(ranked + [b for s in data["seen"].values() for b in s]))[:MAX_CANDIDATES]
    say(f"{len(names)} candidates: {', '.join(names)}")
    for i, base in enumerate(names, 1):
        if base in data["bases"]:
            continue
        found = trade.search(white(base=base))
        prices = sp.listed_prices({"rarity": "normal"}, trade.fetch(found), rate)
        worth = sp.estimate(prices) if len(prices) >= 3 else None
        value, name = uniques.get(base, (0, ""))
        data["bases"][base] = {"exalted": worth and round(worth, 2), "listed": found["total"], "at": int(time.time()),
                               "for": f"{name} ({value:g} divine)" if value >= 0.3 else ""}
        sp.save(OUT, data)
        say(f"[{i}/{len(names)}] {base}: {data['bases'][base]} cheapest {[round(p, 2) for p in prices[:6]]}")
    data["done"] = int(time.time())
    sp.save(OUT, data)
    say("done")


if __name__ == "__main__":
    main()
