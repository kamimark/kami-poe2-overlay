#!/usr/bin/env python3
"""Inventory size (width, height) of every PoE2 base item, from RePoE's base_items.json, into items/item_sizes.json.

  curl -sfLo /tmp/base_items.json https://repoe-fork.github.io/poe2/base_items.json
  python3 tools/item_sizes.py /tmp/base_items.json

Output: {"bases": {name: [w, h]}, "classes": {item_class: [w, h]}} (a class's most common size, as a fallback).
"""
import json, sys
from collections import Counter
from pathlib import Path

src = json.loads(Path(sys.argv[1]).read_text())
bases, by_class = {}, {}
for b in src.values():
    name, cls = b.get("name"), b.get("item_class")
    w, h = b.get("inventory_width"), b.get("inventory_height")
    if not name or not w or not h:
        continue
    bases.setdefault(name, [w, h])
    by_class.setdefault(cls, Counter())[(w, h)] += 1
classes = {c: list(n.most_common(1)[0][0]) for c, n in by_class.items()}
out = Path(__file__).resolve().parent.parent / "items" / "item_sizes.json"
out.write_text(json.dumps({"bases": dict(sorted(bases.items())), "classes": dict(sorted(classes.items()))},
                          separators=(",", ":")) + "\n")
print(f"{len(bases)} bases, {len(classes)} classes -> {out}")
