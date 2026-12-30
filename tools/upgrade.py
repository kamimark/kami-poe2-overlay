"""Which scanned items beat what the character wears.

The character is the one chosen in Kami PoE2 Overlay, as tools/poe_account.py downloaded it; or the newest "Imported..." build
of Path of Building of the class now played, a download or an export from its Import tab. The marks follow a new one. No export of that class: no marks. An
export of a lower level than the character has now is out of date: its marks get a "?" and Gear.note() says so. tools/upgrade.lua lets Path of Building itself put each
item in its slot. An item is an UPGRADE when damage + toughness (effective hit points) + movement speed, in percent,
rise by at least UPGRADE_AT together and it can be worn now; BUILD when the level or a few attribute points are
missing. A unique that the active stage of the in-game build planner names stays: while it is worn, nothing is an
upgrade for its slot. When Path of Building fails, the item review's own rating decides (BUILD), for a Shadow only: its
list is the Shade Army's. Not judged: flasks, charms, jewels, the weapon
swap. Kinds of items neither the build plan uses nor the character wears (shields, other weapons) are listed with --all
but not marked.

  python3 tools/upgrade.py    list the upgrades among the scanned items
"""
import json, re, subprocess, sys, threading, time
from pathlib import Path

import desk
import game_state
import item_review as ir
import shop_price as sp
import trade_search as ts

ROOT = Path(__file__).resolve().parent.parent
BUILDS = desk.builds_folder()
STORE = sp.SHOP / "upgrades.json"
PLANS = sp.SHOP / "plans.json"  # {character: the build plan chosen for it in Kami PoE2 Overlay}; else the one active in the game
CHOSEN = sp.SHOP / "character.json"  # name of the character to compare with; "" is the one being played
UPGRADE_AT = 5
NEARLY = 10  # attribute points short that one other item or passive can bring
SHADOW = ("Shadow", "Assassin", "Infiltrator")  # who items/useful_mods.md is for
RULE = 1  # raise it when upgrade.lua measures differently


HEADS = {}  # (file, its time) -> what head() read


def head(build, at):
    """{"names": (class, ascendancy), "level", "wears": trade categories of the worn weapons} of an exported character."""
    if (build, at) not in HEADS:
        text = build.read_text(errors="replace")
        tag = re.search(r"<Build [^>]*>", text)
        attr = dict(re.findall(r'(\w+)="([^"]*)"', tag.group(0))) if tag else {}
        items = {m.group(1): m.group(2) for m in re.finditer(r'<Item id="(\d+)"[^>]*>(.*?)</Item>', text, re.S)}
        worn = {items.get(i, "") for i in re.findall(r'<Slot itemId="(\d+)"[^>]* name="Weapon [12]"/>', text)}
        wears = {sp.CATEGORY.get(sp.TYPES.get(l.strip(), ""), "") for item in worn for l in item.splitlines()[:5]} - {""}
        HEADS[build, at] = {"names": (attr.get("className"), attr.get("ascendClassName")), "level": int(attr.get("level") or 0),
                            "wears": wears}
    return HEADS[build, at]


def own_file(name):
    """Where tools/poe_account.py saves a downloaded character."""
    return BUILDS / f"Imported (pad) {name}.xml"


def character(played=None, chosen=""):
    """The download of the character chosen in Kami PoE2 Overlay; else the newest export of the class now played (of any, when
    that is not known), or None."""
    if chosen and own_file(chosen).exists():
        return own_file(chosen)
    if chosen and not played:
        return None
    files = sorted(((f.stat().st_mtime_ns, f) for f in BUILDS.glob("Imported*.xml")), reverse=True)
    return next((f for at, f in files if not played or played in head(f, at)["names"]), None)


class Plan:
    """Who is played, and the uniques in the build planner stage that is active in the game."""

    def __init__(self):
        self.game, self.at, self.names = game_state.GameState(), 0.0, ()
        self.played = self.level = None
        self.chosen, self.plan = "", None  # plan: name of the build plan, as in trade_search.builds()

    def uniques(self):
        if not self.at or time.monotonic() - self.at > 5:
            self.at = time.monotonic()
            try:
                now = self.game.poll()
                self.chosen = sp.load(CHOSEN, "")
                if self.chosen and self.chosen != now["character"]:
                    known = self.game.levels.get(self.chosen, (None, None))
                    now = {"class": known[0], "level": known[1], "build": self.game.active_builds().get(self.chosen)}
                self.played, self.level, stage = now["class"], now["level"], now["build"]
                self.plan = stage.stem.partition(" - ")[0] if stage else None
                if mine := sp.load(PLANS, {}).get(self.chosen or now.get("character")):
                    stages = [f for _, f in ts.builds().get(mine, []) if (ts.stage_level(f) or 0) <= (self.level or 100)]
                    if stages:
                        self.plan, stage = mine, stages[-1]
                slots = json.loads(stage.read_text())["inventory_slots"] if stage else []
                # planner text: <rgb(colour of the rarity)>{<b>{name, new line, base}} mods
                self.names = tuple(sorted(m.group(1).strip() for s in slots if (
                    m := re.match(r"<rgb\(175, ?96, ?37\)>\{<b>\{([^\n}]+)", s.get("additional_text", "")))))
            except (OSError, ValueError, KeyError):  # half-written: keep what was known
                pass
        return self.names


def off_plan(text, wears=()):
    """Is it a kind of item that neither the build plan uses nor the character wears?"""
    kind = re.match(r"\s*Item Class: (.+)", text)
    if wears and sp.CATEGORY.get(sp.TYPES.get(sp.parse(text)["base"], ""), "") in wears:
        return False
    slot = kind and ir.CLASS_TO_SLOT.get(kind.group(1).strip().lower())
    return not slot or slot in ir.OFFBUILD


def numbers(cells):
    row = dict(c.split("=", 1) for c in cells if "=" in c)
    return {k: v if k in ("slot", "worn", "skills") else float(v) for k, v in row.items()}


def judge(base, slots, level, keep=()):
    """The best slot for an item: {score, slot, worn, late, lacks, why}, or None when it fits no slot."""
    best = None
    for s in slots:
        if s["worn"].split(",")[0] in keep:
            continue
        damage = 100 * s["dps"]
        tough = 100 * (s["TotalEHP"] / base["TotalEHP"] - 1)
        speed = 100 * (s["EffectiveMovementSpeedMod"] - base["EffectiveMovementSpeedMod"])
        # attributes the character would be short of, for this item or for gems and gear that lose their support
        short = {a: s["Req" + a] - s[a] for a in ("Str", "Dex", "Int")
                 if s["Req" + a] - s[a] > max(0, base["Req" + a] - base[a])}
        lacks = [f"{s['Req' + a]:.0f} {a} (you would have {s[a]:.0f})" for a in short]
        parts = [f"{v:+.0f}% {name}" for v, name in ((damage, "damage"), (tough, "toughness"), (speed, "speed"))
                 if abs(v) >= 0.5]
        parts += [f"{s[k] - base[k]:+.0f} {name}" for k, name in
                  (("FireResist", "fire"), ("ColdResist", "cold"), ("LightningResist", "lightning"), ("ChaosResist", "chaos"))
                  if abs(s[k] - base[k]) >= 0.5]
        new = {"score": round(damage + tough + speed, 1), "slot": s["slot"], "worn": s["worn"].split(",")[0],
               "late": level > base["level"], "short": max(short.values(), default=0),
               "why": f"instead of {s['worn'].split(',')[0]} ({s['slot']}): " + (", ".join(parts) or "no change")
                      + (f"; needs {', '.join(lacks)}" if lacks else "") + (f"; from level {level:.0f}" if level > base["level"] else "")}
        if best is None or (new["short"] <= NEARLY, new["score"]) > (best["short"] <= NEARLY, best["score"]):
            best = new
    return best


def measure(texts, build, keep=()):
    """[judgement or None] of item texts, by Path of Building (about 3 s, plus 0.05 s per item)."""
    run = desk.run_lua("upgrade.lua", "\x1e".join(texts), timeout=180, XML=str(build))
    base, levels, slots = None, {}, {}
    for line in run.stdout.splitlines():
        kind, *cells = line.split("\t")
        if kind == "BASE":
            base = numbers(cells)
        elif kind == "ITEM":
            levels[int(cells[0]) - 1] = numbers(cells[1:])["level"]
        elif kind == "SLOT":
            slots.setdefault(int(cells[0]) - 1, []).append(numbers(cells[1:]))
    if run.returncode or not base or not base["TotalEHP"]:
        raise RuntimeError(f"Path of Building could not read {build.name}: {(run.stderr or run.stdout)[-300:]}")
    return [judge(base, slots.get(i, []), levels.get(i, 0), keep) for i in range(len(texts))]


class Gear:
    """Marks for item texts. mark() never waits: unknown items are measured in the background."""

    def __init__(self, say=lambda m: None):
        self.say, self.slots, self.known, self.stamp, self.failed = say, ir.load_slots(), {}, None, None
        self.worker, self.plan, self.keep, self.head = None, Plan(), (), None

    def look(self, texts):
        """Load what is known about these items and start measuring the rest. The character's file, or None."""
        self.keep = self.plan.uniques()
        build = character(self.plan.played, self.plan.chosen)
        self.head = head(build, build.stat().st_mtime_ns) if build else None
        stamp = build and f"{build.name} {build.stat().st_mtime_ns} {RULE} {'|'.join(self.keep)}"
        if stamp != self.stamp:
            stored = sp.load(STORE, {})
            self.known, self.stamp = stored["items"] if stored.get("stamp") == stamp else {}, stamp
        new = [t for t in dict.fromkeys(texts) if sp.key_of(t) not in self.known]
        if build and new and stamp != self.failed and not (self.worker and self.worker.is_alive()):
            self.worker = threading.Thread(target=self.work, args=(new, build, stamp, self.keep), daemon=True)
            self.worker.start()
        return build

    def state(self):
        """Changes whenever the marks may have: a new export, or a measurement that ended."""
        keep = self.plan.uniques()
        build = character(self.plan.played, self.plan.chosen)
        return (build and (build.name, build.stat().st_mtime_ns), keep, self.plan.played, self.plan.level, len(self.known),
                bool(self.worker and self.worker.is_alive()))

    def old(self):
        """Has the character levelled since the export?"""
        return bool(self.head and self.plan.level and self.head["level"] < self.plan.level)

    def note(self):
        """What the user should know about the marks, or None."""
        who = self.plan.chosen or self.plan.played
        if who and not self.head:
            return f"No upgrades shown for {who}: press Download in Kami PoE2 Overlay"
        if self.old():
            return f"Upgrades compare with your level {self.head['level']} gear (you are {self.plan.level}): press Download in Kami PoE2 Overlay"
        return None

    def work(self, texts, build, stamp, keep):
        try:
            found = {sp.key_of(t): j for t, j in zip(texts, measure(texts, build, keep))}
        except (OSError, RuntimeError, subprocess.SubprocessError, KeyError, ValueError) as err:
            self.failed = stamp
            self.say(f"upgrade check failed, using the item review instead: {err}")
            return
        if stamp == self.stamp:  # not exported again meanwhile
            stored = sp.load(STORE, {})
            self.known = {**(stored["items"] if stored.get("stamp") == stamp else {}), **self.known, **found}
            sp.save(STORE, {"stamp": stamp, "items": self.known})

    def mark(self, text):
        """(label, reason) for an item to keep for the character, or None."""
        if not self.stamp or self.stamp == self.failed:
            return ("BUILD", "useful mods for the build") if self.plan.played in SHADOW and ir.review(text, self.slots)[0] == "USEFUL" else None
        j = self.known.get(sp.key_of(text))
        if not j or j["score"] < UPGRADE_AT or j["short"] > NEARLY or off_plan(text, self.head["wears"] if self.head else ()):
            return None
        return ("BUILD" if j["late"] or j["short"] else "UPGRADE") + "?" * self.old() + f" +{j['score']:.0f}%", j["why"]


def main():
    items = (sp.load(sp.PLAN, None) or {"items": []})["items"]
    gear = Gear(print)
    print("character:", gear.look([e["text"] for e in items]))
    if gear.worker:
        gear.worker.join()
    print(gear.note() or "the export is up to date")
    rows = [(e, gear.known.get(sp.key_of(e["text"]))) for e in items]
    for e, j in sorted((r for r in rows if r[1]), key=lambda r: -r[1]["score"]):
        if "--all" in sys.argv or gear.mark(e["text"]):
            print(f"{(gear.mark(e['text']) or ('-',))[0]:13} {j['score']:+6.1f}  {e.get('label') or e.get('place', 'shop') + ' ' + str(e['tab'] + 1)}: {e['title']}: {j['why']}")


if __name__ == "__main__":
    main()
