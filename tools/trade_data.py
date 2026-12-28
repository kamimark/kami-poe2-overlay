#!/usr/bin/env python3
"""Refresh the PoE2 trade site's static data into data/trade/: stat ids, filters, leagues, item types, and
base type -> item class (RePoE) for picking the trade category. Run after a patch or league start:
  python3 tools/trade_data.py
"""
import json, urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "trade"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) poe2-trade-tool"}


def get(url):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60))


OUT.mkdir(parents=True, exist_ok=True)
for name in ("stats", "filters", "leagues", "items"):
    (OUT / f"{name}.json").write_text(json.dumps(get(f"https://www.pathofexile.com/api/trade2/data/{name}")))
bases = get("https://repoe-fork.github.io/poe2/base_items.json")
classes = {b["name"]: b["item_class"] for b in bases.values()
           if b.get("domain") == "item" and b.get("release_state") != "unreleased"}
(OUT / "base_class.json").write_text(json.dumps(dict(sorted(classes.items())), indent=0))
print(f"wrote {OUT}: {len(classes)} bases")
