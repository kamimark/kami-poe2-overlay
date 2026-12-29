#!/usr/bin/env python3
"""Trade search from the in-game build planner: pick a build and stage, click a gear slot, and the PoE2 trade site
opens with a search for that slot's recommended item, loosened to an acceptable range.

Builds: the game's BuildPlanner folder (*.build JSON, one file per stage; "<Build> - <stage> [x].build").
Search per slot (instant buyout, price <= 20 exalted by default):
  - unique: its name and base;
  - magic/rare: the slot's category, non-unique, and the item's mods at >= RANGE% of the build's values
    (life, attributes and movement speed as pseudo totals; the elemental resistances summed into one
    "total elemental resistance" filter). The 3 most important stats (WEAPON_RANK / GEAR_RANK) form an AND group,
    the rest a second AND group to switch off on the site when prices are too high.
    Weapons: one group, any 3 of the mods;
  - the link cannot carry a sort order: click the DPS or stat on the site to sort;
  - level requirement <= the "Wearable at level" value: the active character's level (tools/game_state.py),
    else the stage's level.
"Follow the active character" fills build, stage (the in-game active build), league and level from the game.
The browser opens /trade2/search/poe2/<league>/<id>; the id is the packed query, made here (search_url).
While the site's request limit is used up (mostly by the shop pricing) the search waits and opens by itself.
Data: data/trade/ (refresh with tools/trade_data.py).
  .venv/bin/python tools/trade_search.py        # window
  .venv/bin/python tools/trade_search.py --dry  # print every query, no window
"""
import base64, gzip, json, re, sys, time, urllib.parse, urllib.request, webbrowser
from pathlib import Path

import desk

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "trade"
PRICING = ROOT / "items" / "shop" / "hits.json"    # shop_price.py's requests and refusals
PLANNER = desk.game_documents() / "BuildPlanner"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) poe2-trade-tool", "Content-Type": "application/json"}
SITE = "https://www.pathofexile.com"
LEAGUES = ROOT / "items" / "shop" / "leagues.json"  # the last answer to seen_leagues()

SLOTS = [("Weapon1", "Weapon"), ("Offhand1", "Off-hand"), ("Weapon2", "Weapon swap"), ("Helm1", "Helmet"),
         ("BodyArmour1", "Body armour"), ("Gloves1", "Gloves"), ("Boots1", "Boots"), ("Amulet1", "Amulet"),
         ("Ring1", "Ring 1"), ("Ring2", "Ring 2"), ("Belt1", "Belt")]
RARITY = {"136, 136, 255": "magic", "255, 255, 119": "rare", "175, 96, 37": "unique"}
CATEGORY = {"Dagger": "weapon.dagger", "Claw": "weapon.claw", "One Hand Sword": "weapon.onesword",
            "One Hand Axe": "weapon.oneaxe", "One Hand Mace": "weapon.onemace", "Spear": "weapon.spear",
            "Flail": "weapon.flail", "Two Hand Sword": "weapon.twosword", "Two Hand Axe": "weapon.twoaxe",
            "Two Hand Mace": "weapon.twomace", "Warstaff": "weapon.warstaff", "Talisman": "weapon.talisman",
            "Bow": "weapon.bow", "Crossbow": "weapon.crossbow", "Wand": "weapon.wand", "Sceptre": "weapon.sceptre",
            "Staff": "weapon.staff", "TrapTool": "weapon.trap", "Helmet": "armour.helmet",
            "Body Armour": "armour.chest", "Gloves": "armour.gloves", "Boots": "armour.boots",
            "Quiver": "armour.quiver", "TowerShield": "armour.towershield", "Targe": "armour.targe",
            "CrestShield": "armour.crestshield", "Focus": "armour.focus", "Buckler": "armour.buckler",
            "Amulet": "accessory.amulet", "Belt": "accessory.belt", "Ring": "accessory.ring"}
LOCAL = ("weapon.", "armour.")  # categories whose defence/attack mods are local
PSEUDO = {"# to maximum Life": "pseudo.pseudo_total_life", "# to maximum Mana": "pseudo.pseudo_total_mana",
          "# to Strength": "pseudo.pseudo_total_strength", "# to Dexterity": "pseudo.pseudo_total_dexterity",
          "# to Intelligence": "pseudo.pseudo_total_intelligence",
          "#% to Chaos Resistance": "pseudo.pseudo_total_chaos_resistance",
          "#% increased Movement Speed": "pseudo.pseudo_increased_movement_speed"}
ELEMENTAL = {"#% to Fire Resistance": 1, "#% to Cold Resistance": 1, "#% to Lightning Resistance": 1,
             "#% to all Elemental Resistances": 3}
ELEM_ID = "pseudo.pseudo_total_elemental_resistance"
# Stat importance, most important first: the top ones form the AND group, the rest an optional group.
WEAPON_RANK = ["#% increased Physical Damage", "Adds # to # Physical Damage", "#% increased Attack Speed",
               "#% increased Critical Hit Chance", "# to Level of all Melee Skills"]
GEAR_RANK = ["#% increased Movement Speed", "# to maximum Life", "elemental", "# to Level of all Melee Skills",
             "#% increased Attack Speed", "Adds # to # Physical Damage to Attacks", "#% increased Critical Damage Bonus",
             "#% to Chaos Resistance"]
IMPORTANT = 3  # stats in the AND group (at least 2 when the item has 2)
NUM = re.compile(r"[+-]?\d+(?:\.\d+)?")


def load_stats():
    out = {}
    for group in json.loads((DATA / "stats.json").read_text())["result"]:
        if group["id"] in ("explicit", "implicit"):
            for e in group["entries"]:
                out.setdefault((group["id"], e["text"]), e["id"])
    return out


STATS = load_stats()
# The site lists this text twice: load_stats keeps the global one (gloves, helmets, amulets); weapons roll their own.
WEAPON_STATS = {"#% increased Critical Hit Chance": "explicit.stat_2375316951"}
BASES = json.loads((DATA / "base_class.json").read_text())


def seen_leagues():
    """The leagues the trade site has, or had when it last answered: it often refuses for minutes after many searches. [] if it never did."""
    try:
        req = urllib.request.Request(SITE + "/api/trade2/data/leagues", headers=UA)
        res = [l["id"] for l in json.load(urllib.request.urlopen(req, timeout=10))["result"]]
        LEAGUES.parent.mkdir(parents=True, exist_ok=True)
        LEAGUES.write_text(json.dumps(res))
        return res
    except Exception:
        pass
    try:
        return json.loads(LEAGUES.read_text())
    except (OSError, ValueError):
        return []


def leagues():
    return seen_leagues() or [l["id"] for l in json.loads((DATA / "leagues.json").read_text())["result"]]


def league_played():
    """The league of the last trade whisper, if it still runs: the whisper may be from a league long over. Else the current one."""
    from game_state import GameState
    said, known = GameState().poll()["league"], leagues()
    return said if said in known else known[0]


# ---------- build planner files ----------

def builds():
    """{build name: [(stage label, path), ...]} from the BuildPlanner folder."""
    out = {}
    for f in sorted(PLANNER.glob("*.build")):
        name, _, stage = f.stem.partition(" - ")
        out.setdefault(name, []).append((re.sub(r"\s*\[[^\]]*\]$", "", stage) or f.stem, f))
    for stages in out.values():
        stages.sort(key=lambda s: (int(m.group(1)) if (m := re.search(r"Level (\d+)", s[0])) else 0, s[0]))
    return out


def parse_item(text):
    """additional_text of a planner slot -> {rarity, name, base, mods}."""
    colour = re.match(r"<rgb\(([^)]*)\)>", text)
    rarity = RARITY.get(colour.group(1), "rare") if colour else "normal"
    head = re.search(r"<b>\{([^}]*)\}", text)
    title = head.group(1).split("\n") if head else [""]
    body = text[head.end():] if head else text
    mods = [m for m in re.findall(r"\{([^{}<]*)\}", body) if m.strip()]
    base = title[-1]
    if base not in BASES:  # magic names wrap the base: "Heavy Simple Dagger of Ire"
        base = max((b for b in BASES if b in base), key=len, default=base)
    return {"rarity": rarity, "name": title[0] if len(title) > 1 else "", "base": base, "mods": mods}


def stage_level(path):
    m = re.search(r"Level (\d+)", path.stem)
    return int(m.group(1)) if m else None


def load_stage(path):
    data = json.loads(path.read_text())
    slots = {s["inventory_id"]: parse_item(s["additional_text"]) for s in data["inventory_slots"]}
    return [(sid, label, slots[sid]) for sid, label in SLOTS if sid in slots]


# ---------- query ----------

def stat_for(line, category):
    """Mod line -> (stat id or None, value, template)."""
    nums = [float(n) for n in NUM.findall(line)]
    tmpl = NUM.sub("#", line).replace("+#", "#")
    if not nums:
        if ("explicit", line) in STATS:
            return STATS[("explicit", line)], None, tmpl
        return ("implicit" if ("implicit", line) in STATS else None), None, tmpl
    value = sum(nums) / len(nums) if tmpl.startswith("Adds # to #") else nums[0]
    if tmpl in PSEUDO:
        return PSEUDO[tmpl], value, tmpl
    if category.startswith("weapon.") and tmpl in WEAPON_STATS:
        return WEAPON_STATS[tmpl], value, tmpl
    for t in (tmpl, tmpl.replace("Evasion Rating and", "Evasion and")):
        if category.startswith(LOCAL) and ("explicit", t + " (Local)") in STATS:
            return STATS[("explicit", t + " (Local)")], value, tmpl
        if ("explicit", t) in STATS:
            return STATS[("explicit", t)], value, tmpl
    if ("implicit", tmpl) in STATS:
        return "implicit", None, tmpl  # comes with the base
    return None, value, tmpl


def build_query(item, level, rng, wearable, max_price=20):
    """Trade query for one planner item; also returns the lines that found no trade stat.
    Instant buyout only, price <= max_price exalted. Stats: an AND group with the most important ones, and a
    second group with the rest (disable it on the site when prices are too high). Weapons sort by physical DPS,
    other gear by their most important stat."""
    category = CATEGORY.get(BASES.get(item["base"], ""), "")
    q = {"status": {"option": "securable"}, "filters": {}}
    if max_price:
        q["filters"]["trade_filters"] = {"filters": {"price": {"option": "exalted", "max": max_price}}}
    sort = {"price": "asc"}
    skipped = []
    if item["rarity"] == "unique" and item["name"]:
        q["name"], q["type"] = item["name"], item["base"]
    else:
        filters, elemental, ranks = [], 0.0, []
        rank = WEAPON_RANK if category.startswith("weapon.") else GEAR_RANK
        for line in item["mods"]:
            sid, value, tmpl = stat_for(line, category)
            if sid == "implicit":
                continue
            if tmpl in ELEMENTAL and value:
                elemental += value * ELEMENTAL[tmpl]
            elif sid and value is None:
                filters.append({"id": sid})
                ranks.append(rank.index(tmpl) if tmpl in rank else 99)
            elif sid:
                lo = value * rng
                filters.append({"id": sid, "value": {"min": round(lo, 1) if lo < 10 else int(lo)}})
                ranks.append(rank.index(tmpl) if tmpl in rank else 99)
            else:
                skipped.append(line)
        if elemental:
            filters.append({"id": ELEM_ID, "value": {"min": int(elemental * rng)}})
            ranks.append(rank.index("elemental") if "elemental" in rank else 99)
        order = [f for _, _, f in sorted(zip(ranks, range(len(filters)), filters), key=lambda t: t[:2])]
        must, extra = order[:IMPORTANT], order[IMPORTANT:]
        q["stats"] = [{"type": "and", "filters": must}] + ([{"type": "and", "filters": extra}] if extra else [])
        if category.startswith("weapon."):
            # all of them at once finds nothing at a normal price: any 3 (one less than all when there are fewer)
            q["stats"] = [{"type": "count", "value": {"min": max(1, min(3, len(order) - 1))}, "filters": order}]
            sort = {"pdps": "desc"}
        elif must:
            sort = {f"stat.{must[0]['id']}": "desc"}
        type_f = {"rarity": {"option": "nonunique"}}
        if category:
            type_f["category"] = {"option": category}
        q["filters"]["type_filters"] = {"filters": type_f}
    if wearable and level:
        q["filters"]["req_filters"] = {"filters": {"lvl": {"max": level}}}
    return {"query": q, "sort": sort}, skipped


def blocked_until():
    """When the trade site takes searches from this PC again (epoch seconds), as the shop pricing learned it."""
    try:
        return json.loads(PRICING.read_text()).get("blocked", 0)
    except (OSError, ValueError):
        return 0


def search_url(query, league):
    """The result page of a query. The site's search id is the query itself, gzipped, in unpadded base64url, so no request
    is needed. It has no room for the sort order."""
    packed = gzip.compress(json.dumps(query["query"], separators=(",", ":")).encode(), mtime=0)
    sid = base64.urlsafe_b64encode(packed).decode().rstrip("=")
    return f"{SITE}/trade2/search/poe2/{urllib.parse.quote(league)}/{sid}"


def open_search(query, league):
    url = search_url(query, league)
    try:   # a tab in the running Firefox, where the trade site is logged in
        webbrowser.get("firefox").open_new_tab(url)
    except webbrowser.Error:
        webbrowser.open_new_tab(url)
    return url


def describe(item):
    title = f"{item['name']} {item['base']}".strip()
    return f"{title} ({item['rarity']})", "; ".join(item["mods"])


# ---------- window ----------

def window():
    import tkinter as tk
    root = tk.Tk()
    root.title("PoE2 build trade search")
    panel(root)
    root.mainloop()


def planner_stamp():
    """Changes when a planner file is added, removed or rewritten."""
    return sorted((f.name, f.stat().st_mtime_ns) for f in PLANNER.glob("*.build"))


def panel(root, keep=None):
    """The trade search widgets, packed into root (a Tk or Frame); pad_tools.py hosts them in its window.
    Returns a function that gives the present choices: keep, for the panel that replaces this one after a code change."""
    import tkinter as tk
    from tkinter import ttk

    from game_state import GameState

    all_builds = builds()
    game = GameState()
    char_v, follow_v = tk.StringVar(value="Character: not found in the game log"), tk.BooleanVar(value=True)
    level_v = tk.IntVar(value=1)
    seen = {}
    who = ttk.Frame(root, padding=(8, 8, 8, 0))
    who.pack(fill="x")
    ttk.Label(who, textvariable=char_v).pack(side="left")
    ttk.Checkbutton(who, text="Follow the active character", variable=follow_v,
                    command=lambda: (seen.clear(), follow())).pack(side="left", padx=16)
    top = ttk.Frame(root, padding=8)
    top.pack(fill="x")
    build_v, stage_v, league_v = tk.StringVar(), tk.StringVar(), tk.StringVar()
    range_v, wear_v = tk.IntVar(value=75), tk.BooleanVar(value=True)
    price_v = tk.IntVar(value=20)
    status = tk.StringVar(value=f"{sum(map(len, all_builds.values()))} stages in {PLANNER.name}")

    ttk.Label(top, text="Build").pack(side="left")
    build_cb = ttk.Combobox(top, textvariable=build_v, values=list(all_builds), state="readonly", width=24)
    build_cb.pack(side="left", padx=(4, 12))
    ttk.Label(top, text="Stage").pack(side="left")
    stage_cb = ttk.Combobox(top, textvariable=stage_v, state="readonly", width=44)
    stage_cb.pack(side="left", padx=(4, 12))
    ttk.Label(top, text="League").pack(side="left")
    lg = leagues()
    league_cb = ttk.Combobox(top, textvariable=league_v, values=lg, state="readonly", width=24)
    league_cb.pack(side="left", padx=(4, 12))
    league_v.set(lg[0] if lg else "Standard")
    opts = ttk.Frame(root, padding=(8, 0))
    opts.pack(fill="x")
    ttk.Label(opts, text="Mod values at least").pack(side="left")
    ttk.Spinbox(opts, from_=30, to=100, increment=5, textvariable=range_v, width=5).pack(side="left", padx=4)
    ttk.Label(opts, text="% of the build's").pack(side="left")
    ttk.Checkbutton(opts, text="Wearable at level", variable=wear_v).pack(side="left", padx=(16, 4))
    ttk.Spinbox(opts, from_=1, to=100, textvariable=level_v, width=4).pack(side="left", padx=(0, 16))
    ttk.Label(opts, text="Max price").pack(side="left")
    ttk.Spinbox(opts, from_=0, to=10000, increment=5, textvariable=price_v, width=6).pack(side="left", padx=4)
    ttk.Label(opts, text="exalted (0: no limit), instant buyout").pack(side="left")

    rows = ttk.Frame(root, padding=8)
    rows.pack(fill="both", expand=True)
    ttk.Label(root, textvariable=status, padding=8, foreground="#555").pack(fill="x")

    def stage_path():
        for label, path in all_builds.get(build_v.get(), []):
            if label == stage_v.get():
                return path

    waiting = []  # the timer of a search that waits for the trade site

    def search(item):
        query, skipped = build_query(item, level_v.get(), range_v.get() / 100, wear_v.get(), price_v.get())
        if waiting:
            root.after_cancel(waiting.pop())  # the last click wins
        attempt(item, query, skipped, league_v.get())

    def attempt(item, query, skipped, league):
        waiting.clear()
        left = int(blocked_until() - time.time() + 1)
        if left > 0:
            status.set(f"{item['base']}: the trade site's request limit is used up (shop pricing shares it); "
                       f"opens by itself in {left // 60}:{left % 60:02d}")
            waiting.append(root.after(1000, lambda: attempt(item, query, skipped, league)))
            return
        url = open_search(query, league)
        status.set(f"Opened {item['base']}" + (f"; not searchable: {', '.join(skipped)}" if skipped else "")
                   + f"   {url}")

    def show_stage(*_):
        for w in rows.winfo_children():
            w.destroy()
        path = stage_path()
        if not path:
            return
        if not (follow_v.get() and seen.get("level")):
            level_v.set(stage_level(path) or level_v.get())
        for r, (sid, label, item) in enumerate(load_stage(path)):
            title, mods = describe(item)
            ttk.Button(rows, text=label, width=13, command=lambda it=item: search(it)).grid(
                row=r, column=0, sticky="w", pady=2)
            ttk.Label(rows, text=title, width=36).grid(row=r, column=1, sticky="w", padx=8)
            ttk.Label(rows, text=mods, foreground="#446", wraplength=640).grid(row=r, column=2, sticky="w")

    def pick_build(*_):
        stages = [s for s, _ in all_builds.get(build_v.get(), [])]
        stage_cb["values"] = stages
        stage_v.set(stages[-1] if stages else "")
        show_stage()

    def select(path):
        """Select a planner file in the Build and Stage boxes."""
        for name, stages in all_builds.items():
            for label, p in stages:
                if p.name == path.name:
                    build_v.set(name)
                    stage_cb["values"] = [s for s, _ in stages]
                    stage_v.set(label)
                    show_stage()
                    return True
        return False

    def follow():
        """Fill character, level, league and the in-game active build; only fields that changed are touched,
        so a manual pick stays until the game changes it."""
        st = game.poll()
        if st["character"]:
            char_v.set(f"Character: {st['character']}" + (f" ({st['class']})" if st["class"] else "")
                       + (f", level {st['level']}" if st["level"] else "")
                       + (f", {st['league']}" if st["league"] else ""))
        if follow_v.get():
            for key in ("character", "level", "league", "build"):
                if st[key] is None or seen.get(key) == st[key]:
                    continue
                if key == "level":
                    level_v.set(st["level"])
                elif key == "league" and st["league"] in league_cb["values"]:
                    league_v.set(st["league"])
                elif key == "build" and st["build"]:
                    nonlocal all_builds
                    all_builds = builds()
                    build_cb["values"] = list(all_builds)
                    select(st["build"])
                seen[key] = st[key]

    files = [planner_stamp()]
    timer = []

    def reread():
        """Planner files changed on disk: list them again and redraw the stage shown."""
        nonlocal all_builds
        try:
            now = planner_stamp()
            if now == files[0]:
                return
            all_builds = builds()
            build_cb["values"] = list(all_builds)
            stages = [s for s, _ in all_builds.get(build_v.get(), [])]
            if stage_v.get() in stages:
                stage_cb["values"] = stages
                show_stage()
            elif all_builds:
                build_v.set(build_v.get() if stages else next(iter(all_builds)))
                pick_build()
            files[0] = now
        except (OSError, ValueError, KeyError) as e:  # half written: again at the next tick
            print("planner files:", e, file=sys.stderr)

    def tick():
        timer[:] = [root.after(3000, tick)]
        reread()
        follow()

    def gone(event):
        if event.widget is who:
            for t in timer + waiting:
                root.after_cancel(t)

    build_cb.bind("<<ComboboxSelected>>", pick_build)
    stage_cb.bind("<<ComboboxSelected>>", show_stage)
    if all_builds:
        build_v.set(next(iter(all_builds)))
        pick_build()
    who.bind("<Destroy>", gone)
    choices = {"build": build_v, "stage": stage_v, "league": league_v, "follow": follow_v, "level": level_v,
               "range": range_v, "wear": wear_v, "price": price_v}
    if keep:
        seen.update(keep["seen"])
        for k, v in choices.items():
            v.set(keep[k])
        build_cb["values"] = list(all_builds)
        stage_cb["values"] = [s for s, _ in all_builds.get(build_v.get(), [])]
        show_stage()
        level_v.set(keep["level"])
    tick()
    return lambda: {"seen": dict(seen), **{k: v.get() for k, v in choices.items()}}


def dry():
    for name, stages in builds().items():
        for label, path in stages:
            print(f"== {name} / {label}")
            for sid, slot, item in load_stage(path):
                query, skipped = build_query(item, stage_level(path), 0.75, True)
                print(f"  {slot}: {describe(item)[0]}  skipped={skipped}")
                print("   ", json.dumps(query["query"]))


if __name__ == "__main__":
    dry() if "--dry" in sys.argv else window()
