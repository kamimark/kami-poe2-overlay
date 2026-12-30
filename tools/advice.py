"""What to do next to get a character closer to one of the local build plans, best gain first.

The plans are the game's build planner files (tools/export_planner.lua writes them), one per level stage. The character is
the one tools/upgrade.py compares with. Path of Building works out what every missing piece would bring to that very
character: tools/advice.lua for passives and support gems, tools/upgrade.lua for the plan's gear.

  python3 tools/advice.py [plan]     print the suggestions
"""
import json, subprocess, sys, time
from pathlib import Path

import desk
import poe_account
import shop_price as sp
import trade_search as ts
import upgrade

ROOT = Path(__file__).resolve().parent.parent
ANSWER = sp.SHOP / "advice.json"
WORTH = 0.5  # percent: less counts as no gain


def plans(played=None):
    """[(plan, its class)], those of the played class first."""
    names, out = poe_account.class_names(), []
    for name, stages in ts.builds().items():
        try:
            kind = json.loads(stages[-1][1].read_text()).get("ascendancy", "")
        except (OSError, ValueError):
            continue
        out.append((name, names.get(kind, kind)))
    return sorted(out, key=lambda p: (p[1] != played, p[0]))


def stages_for(name, level):
    """The plan's stage for this level and the one after it: [(label, content)]"""
    stages = ts.builds().get(name) or []
    now = max((i for i, (_, f) in enumerate(stages) if (ts.stage_level(f) or 0) <= (level or 0)), default=0)
    return [(label, json.loads(f.read_text())) for label, f in stages[now:now + 2]]


def item_text(item):
    """A planned item as the game would copy it."""
    names = [n for n in (item["name"], item["base"]) if n]
    return "\n".join([f"Rarity: {item['rarity'].capitalize()}", *names, "--------", "Item Level: 80", "--------", *item["mods"]])


def ask(build, stages):
    """tools/advice.lua's answer for these stages."""
    asked = [{"passives": [p["id"] for p in s["passives"]],
              "skills": [{"id": g["id"], "supports": g.get("support_skills", [])} for g in s["skills"]]} for _, s in stages]
    run = desk.run_lua("advice.lua", json.dumps(asked), timeout=120, XML=str(build))
    if run.returncode or not run.stdout.startswith("{"):
        raise RuntimeError(f"Path of Building gave no answer: {run.stderr.strip()[-200:]}")
    return json.loads(run.stdout)["stages"]


def in_words(gain):
    return ", ".join(f"{v:+.0f}% {k}" for v, k in ((gain["damage"], "damage"), (gain["tough"], "toughness"), (gain["speed"], "speed"))
                     if abs(v) >= WORTH)


def passive_rows(answer, stages):
    rows, done = [], set()
    for (label, _), stage in zip(stages, answer):
        for n in stage["passives"]["list"]:
            if n["name"] in done:
                continue
            done.add(n["name"])
            points = f"{n['points']} {'ascendancy ' if n.get('ascendancy') else ''}point{'s' * (n['points'] > 1)}"
            rows.append({"kind": "Passive", "what": f"Take {n['name']} ({points})", "score": sum(n["gain"].values()) / n["points"],
                         "gain": in_words(n["gain"]), "why": "; ".join(n.get("stats") or [])})
    return rows


def gem_rows(answer):
    rows, done = [], set()
    for stage in answer:
        for s in stage["skills"]:
            if not s["have"]:
                if s["skill"] not in done:
                    done.add(s["skill"])
                    rows.append({"kind": "Gem", "what": f"Get {s['skill']}", "score": 0, "gain": "", "why": "a skill of the plan you don't have"})
                continue
            for a in s["add"]:
                key = s["skill"], a["name"]
                if key in done:
                    continue
                done.add(key)
                swap = a.get("instead") or ""
                why = f"in place of {swap}" if swap else (
                    f"in a free socket, or in place of {' or '.join(s['extra'])} (not in the plan)" if s["extra"] else
                    f"needs a free socket: {s['supports']} supports now")
                rows.append({"kind": "Gem", "what": f"{s['skill']}: {'upgrade to' if swap else 'add'} {a['name']}", "score": a["gain"],
                             "gain": f"{a['gain']:+.0f}% {s['skill']} damage" if abs(a["gain"]) >= WORTH else "", "why": why})
    return rows


def gear_rows(build, stage, found):
    """The plan's item for every slot, and the best scanned one there."""
    label, content = stage
    slots = [(ts_label, item) for sid, ts_label, item in
             ((sid, lab, ts.parse_item(s["additional_text"])) for s in content["inventory_slots"]
              for sid, lab in ts.SLOTS if sid == s["inventory_id"]) if ts_label != "Weapon swap"]
    rows = []
    for (slot, item), j in zip(slots, upgrade.measure([item_text(i) for _, i in slots], build)):
        if not j or j["score"] < 1:
            continue
        name = item["name"] if item["rarity"] == "unique" else item["base"]
        have = max((f for f in found if f[1]["slot"] == j["slot"]), key=lambda f: f[1]["score"], default=None)
        note = f"  You own one that gives {have[1]['score']:+.0f}%: {have[0]}." if have else ""
        parts = j["why"].partition("): ")[2]
        rows.append({"kind": "Gear", "what": f"{slot}: {name} like the plan's, for {j['worn']}", "score": j["score"], "gain": parts,
                     "why": "Look for " + ", ".join(item["mods"][:6]) + "." + note})
    return rows


def advise(name=None):
    """{character, plan, stage, rows, notes} for the character and plan chosen in Kami PoE2 Overlay."""
    who = upgrade.Plan()
    who.uniques()
    build = upgrade.character(who.played, who.chosen)
    if not build:
        raise RuntimeError(f"No download of {who.chosen or who.played or 'your character'} yet: press Download first")
    head = upgrade.head(build, build.stat().st_mtime_ns)
    kind = next((n for n in reversed(head["names"]) if n and n != "None"), None)
    name = name or who.plan or next((p for p, c in plans(kind) if c == kind), None)
    if not name or name not in ts.builds():
        raise RuntimeError(f"There is no local build plan for a {kind}")
    stages = stages_for(name, head["level"])
    answer = ask(build, stages)
    marks = upgrade.Gear()
    items = (sp.load(sp.PLAN, None) or {"items": []})["items"]
    marks.look([])
    owned = [(f"{e['title']} ({e.get('label') or e.get('place', 'shop') + ' ' + str(e['tab'] + 1)})", marks.known[k]) for e in items
             if e.get("place") != "ritual" and marks.mark(e["text"]) and (k := sp.key_of(e["text"])) in marks.known]
    rows = passive_rows(answer, stages) + gem_rows(answer) + gear_rows(build, stages[0], owned)
    rows.sort(key=lambda r: -r["score"])
    first, notes = answer[0]["passives"], []
    last = answer[-1]["passives"]
    notes.append(f"{last['missing']} passives of stage \"{stages[-1][0]}\" are missing" if last["missing"] else "All passives of the plan are taken")
    if last["outsideCount"]:
        notes.append(f"{last['outsideCount']} of your points are not in it" + (f" ({', '.join(last['outside'])})" if last["outside"] else ""))
    if marks.note():
        notes.append(marks.note())
    return {"character": build.stem, "class": kind, "level": head["level"], "plan": name, "stage": stages[0][0], "rows": rows,
            "notes": notes, "at": time.time(), "missing_now": first["missing"]}


def main():
    try:
        said = advise(sys.argv[1] if len(sys.argv) > 1 else None)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
        sp.save(ANSWER, {"error": str(e)})
        sys.exit(str(e))
    sp.save(ANSWER, said)
    print(f"{said['class']} {said['level']}, {said['plan']}, {said['stage']}\n" + "\n".join(said["notes"]))
    for r in said["rows"]:
        print(f"{r['kind']:8} {r['what']:62} {r['gain'] or '-':42} {r['why'][:150]}")


if __name__ == "__main__":
    main()
