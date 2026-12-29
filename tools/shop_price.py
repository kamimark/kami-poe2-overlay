#!/usr/bin/env python3
"""Prices for the items in Ange's shop: item text -> trade searches -> a price in the plan (items/shop/plan.json).

tools/shop_drive.py reads the shop into the plan; `search` here fills in the prices, slowly (the trade site allows
30 searches per 5 minutes per IP), and shop_drive.py sets them. Panel: tools/shop_ui.py in Kami PoE2 Overlay.

Only instant-buyout listings count (status "securable"); one listing per seller; the user's own listing is left out.
Per item: the largest number of its mods (at >= VALUE_RANGE of their values) that still has MIN_COMPS listings, plus
its defences or DPS as a minimum. Magic items are crafting bases and go by mod tier instead (magic_value). The price is the median of the cheapest five, after dropping lone lowballs.
Before any search the item review of the inventory scan (tools/item_review.py) sorts the items: JUNK goes to the vendor
and white bases are only labelled, except those that sell (white_sells()); what it rates higher or does not know (uniques, charms, jewels) is
looked up (first_look).
White and magic items for the vendor, and white craft bases, that are superior or have sockets are shown as salvage
instead (salvage()): the salvage bench turns quality and sockets into currency.
Verdicts: PRICE (set it), BASE (white craft base), VENDOR (worth too little for its size: vendor_below()), CHECK (too few comparable listings: left alone).
  python3 tools/shop_price.py search             # price the plan's open items
  python3 tools/shop_price.py item file.txt      # price copied item text(s), separated by =====
"""
import json, math, re, statistics, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import desk  # noqa: E402
import item_review  # noqa: E402
import trade_search as ts  # noqa: E402

SHOP = ts.ROOT / "items" / "shop"
PLAN, CACHE, HITS, TOTALS = SHOP / "plan.json", SHOP / "cache.json", SHOP / "hits.json", SHOP / "totals.json"
VALUE_RANGE = 0.85   # a comparable's mod is at least this share of ours
TOTAL_RANGE = 0.85   # same for armour / evasion / energy shield / DPS
MIN_COMPS = 4
GOOD_TIER = 3        # magic items with a mod of this tier or better are compared on their own base type first
GOOD_WEAPON_TIER = 4  # the same for weapons: the base makes more of a difference
ESTIMATE = 2         # version of estimate()
MAGIC_RULE = "tiers-1"  # change it when magic items must be priced afresh (see magic_rule())
CACHE_HOURS = 72     # an item keeps its price that long, wherever it is moved; prices set by hand stay for good
PACE = 2.2           # times slower than the published limit; grows when the site refuses, then eases off
VENDOR_BELOW = 0.9   # exalted; a regal orb, 0.98 or so, is as good as one
HOPE = 1.5           # blue items are listed this much dearer, rounded up: the buyer pays for what crafting may make of them
PERFECT = 20         # a blue item whose only mod is perfect (tier 1): times the market value of such a mod...
EXACT = 3            # ...unless this many of the very same item are listed: then what they cost
PER_CELL = 0.5       # an item has to bring 1 exalted per 2 inventory cells, or it goes to the vendor (user, 2026-12-26)
CHARM_BELT = 3       # exalted: what a white belt with all its charm slots is listed at, at least. The user's sold at 3 and 4 while
                     # the cheapest five asked 1 (2026-12-26)
TOP_ILVL = 75        # white bases of this item level and up are always looked up: the best mods need it (a white Stellar
                     # Amulet: 1 ex at 75, 28 ex at 82; blue ones 1 ex at any level, 2026-12-26)
ANSWERS = SHOP / "answers.json"  # the trade site's answers of the last CACHE_HOURS: the same question is never asked twice
LEVELS = (65, 45, 1)  # below TOP_ILVL a white base's item level hardly matters: compared from these levels up, not from its own
DECENT = 2           # a mod within this many tiers of the best its item level allows is decent...
DECENT_MODS = 3      # ...and a rare with this many of them is looked up although none is strong
SAME_PRICE = 0.10    # leave a price that is already this close (a new price locks the item again)

CATEGORY = {**ts.CATEGORY, "Jewel": "jewel", "UtilityFlask": "flask.charm", "Charm": "flask.charm",
            "LifeFlask": "flask.life", "ManaFlask": "flask.mana", "Shield": "armour.shield"}
# mods nobody pays for: they would only crowd out the ones that matter
CHARM_SLOTS = "implicit.stat_1416292992"
WORTHLESS = re.compile(r"Attribute Requirements|Light Radius|Thorns|Stun Threshold|Life Regeneration per second|"
                       r"Damage taken from|Accuracy Rating$|reduced .* duration on you", re.I)
LOCAL_DEFENCE = re.compile(r"increased .*(Armour|Evasion|Energy Shield)|# to (maximum )?(Armour|Evasion|Energy Shield)")
LOCAL_DAMAGE = re.compile(r"^#% increased Physical Damage$|^Adds # to # \w+ Damage$|^#% increased Attack Speed$")
NOTE = re.compile(r"^Note:\s*~(?:b/o|price)\s+([\d.,\s]+?)\s+(\S+)\s*$", re.M)


# every base type the trade site knows -> item class ("" where RePoE has none: charms, flasks)
TYPES = {e["type"]: "" for g in json.loads((ts.DATA / "items.json").read_text())["result"] for e in g["entries"]}
TYPES.update(ts.BASES)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    desk.replace(tmp, path)


def load(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


# ---------- item text ----------

def note_of(text):
    """(amount, currency id) of the listing, or None. Amounts are whole; separators depend on the locale."""
    m = NOTE.search(text.replace("\r", ""))
    if not m:
        return None
    digits = re.sub(r"\D", "", m.group(1))
    return (int(digits), m.group(2)) if digits else None


def key_of(text):
    """The item without its listing price and without what changes with the character (unmet requirements)."""
    lines = [l.strip() for l in text.replace("\r", "").split("\n")]
    lines = [l.replace(" (unmet)", "") for l in lines
             if l and not l.startswith("Note:") and not l.startswith("You cannot use this item")]
    while lines and lines[-1] == "--------":  # the line above the price: an item without one does not have it
        lines.pop()
    return "\n".join(lines)


def parse(text):
    lines = [l.strip() for l in text.replace("\r", "").split("\n")]
    item = {"class": "", "rarity": "", "name": "", "base": "", "ilvl": 0, "mods": [], "affixes": [], "props": {},
            "corrupted": "Corrupted" in lines, "unidentified": "Unidentified" in lines}
    head = []
    for l in lines:
        if l.startswith("-----"):
            break
        if l.startswith("Item Class:"):
            item["class"] = l.split(":", 1)[1].strip()
        elif l.startswith("Rarity:"):
            item["rarity"] = l.split(":", 1)[1].strip().lower()
        elif l:
            head.append(l)
    base = head[-1] if head else ""
    if base not in TYPES:  # magic names wrap the base; quality adds "Superior"
        base = max((b for b in TYPES if b and b in base and re.search(rf"(?<!\w){re.escape(b)}(?!\w)", base)), key=len, default=base)
    item["base"], item["name"] = base, head[0] if head else ""
    affix = False
    if m := re.search(r"Has (\d)\(\d-(\d)\) Charm Slots?", text):  # all it can have: the first thing a belt's buyer looks for
        item["charms"] = int(m.group(1)) if m.group(1) == m.group(2) else 0
    for l in lines:
        if l.startswith("{"):
            affix = bool(re.match(r"\{.*\b(Prefix|Suffix|Unique) Modifier", l))
            if affix:
                tier = re.search(r"\(Tier: (\d+)\)", l)
                item["affixes"].append({"tier": int(tier.group(1)) if tier else None, "lows": []})
        elif l.startswith("-----") or not l:
            affix = False
        elif affix and not l.startswith("("):  # "(...)" lines are reminder text
            l = re.sub(r"\s*(\((?:fractured|crafted|desecrated)\)|— Unscalable Value)\s*", "", l)
            # "172(170-179)% increased": the tier's lowest roll for the affix, the roll itself for the mod
            item["affixes"][-1]["lows"].append(
                re.sub(r"-?[\d.]+\((-?[\d.]+)(?:-|—|–)-?[\d.]+\)", r"\1", l).strip())
            l = re.sub(r"\(-?[\d.]+(?:-|—|–)-?[\d.]+\)", "", l)
            item["mods"].append(l.strip())
        elif m := re.match(r"Item Level:\s*(\d+)", l):
            item["ilvl"] = int(m.group(1))
        elif m := re.match(r"(Armour|Evasion Rating|Energy Shield):\s*(\d+)", l):
            item["props"][{"Armour": "ar", "Evasion Rating": "ev", "Energy Shield": "es"}[m.group(1)]] = int(m.group(2))
        elif re.match(r"[A-Z]\w+(?:, \w+)* Damage: ", l):
            hits = re.findall(r"(\d+)-(\d+)", l)
            item["props"]["hit"] = item["props"].get("hit", 0) + sum(int(a) + int(b) for a, b in hits) / 2
        elif m := re.match(r"Attacks per Second:\s*([\d.]+)", l):
            item["props"]["aps"] = float(m.group(1))
    return item


def title(item):
    return item["name"] if item["name"] == item["base"] or item["base"] in item["name"] \
        else f"{item['name']} {item['base']}"


# ---------- query ----------

def low(v, share):
    v *= share
    return round(v, 1) if v < 10 else int(v)


def stat_filters(item, category):
    """Trade stat filters for the item's mods, equal stats summed; and whether defences / damage are local mods."""
    values, elemental, defence, damage = {}, 0.0, False, False
    for line in item["mods"]:
        if WORTHLESS.search(line):
            continue
        sid, value, tmpl = ts.stat_for(line, category)
        if category.startswith("armour.") and LOCAL_DEFENCE.search(tmpl) and set(item["props"]) & {"ar", "ev", "es"}:
            defence = True
        elif category.startswith("weapon.") and LOCAL_DAMAGE.search(tmpl) and "aps" in item["props"]:
            damage = True
        elif tmpl in ts.ELEMENTAL and value:
            elemental += value * ts.ELEMENTAL[tmpl]
        elif sid and sid != "implicit":
            values[sid] = None if value is None else (values.get(sid) or 0) + value
    if elemental:
        values[ts.ELEM_ID] = elemental
    filters = [{"id": s} if v is None else {"id": s, "value": {"min": low(v, VALUE_RANGE)}} for s, v in values.items()]
    return filters, defence, damage


NO_MODS = "only mods nobody pays for"


def base_query(item):
    """(query without stats, stat filters) or (None, reason why it can't be searched)."""
    if item["unidentified"]:
        return None, "unidentified"
    if item["rarity"] == "currency" or not item["rarity"]:
        return None, "stackable: use the currency exchange"
    if item["base"] not in TYPES:
        return None, f"unknown base type {item['base']!r}"
    category = CATEGORY.get(TYPES[item["base"]], "")
    q = {"status": {"option": "securable"}, "filters": {
        "trade_filters": {"filters": {"collapse": {"option": "true"}}},
        "misc_filters": {"filters": {"corrupted": {"option": "true" if item["corrupted"] else "false"}}}}}
    if item["rarity"] == "unique":
        q["name"], q["type"] = item["name"], item["base"]
        return q, []
    filters, defence, damage = stat_filters(item, category)
    types, equip = {"rarity": {"option": "nonunique"}}, {}
    if defence:
        equip = {k: {"min": low(v, TOTAL_RANGE)} for k, v in item["props"].items() if k in ("ar", "ev", "es")}
    if damage:
        equip["dps"] = {"min": low(item["props"].get("hit", 0) * item["props"]["aps"], TOTAL_RANGE)}
    if category and (filters or equip):
        types["category"] = {"option": category}
    else:
        if item["rarity"] != "normal" and not filters and not equip and item["mods"]:
            return None, NO_MODS
        q["type"] = item["base"]  # white items and anything without a category: the same base
        types["rarity"] = {"option": item["rarity"]}
        types["ilvl"] = {"min": item["ilvl"] if item["ilvl"] >= TOP_ILVL and category.startswith(("accessory.", "armour.", "weapon."))
                         else next((v for v in LEVELS if v <= item["ilvl"]), 1)}
    q["filters"]["type_filters"] = {"filters": types}
    if equip:
        q["filters"]["equipment_filters"] = {"filters": equip}
    return q, filters


# ---------- trade site ----------

class Unasked(Exception):
    """The answer would need a request, and Trade.offline forbids that."""


class Trade:
    """The trade API, paced by the limits it reports in its headers. Requests are remembered on disk, so a restart
    does not forget them; hits from the browser (same IP) are taken from the state header."""

    def __init__(self, league, say=print):
        self.league, self.say = league, say
        self.hits = load(HITS, {})
        self.offline = False  # True: answer only what was asked before
        self.answers = {k: v for k, v in load(ANSWERS, {}).items() if v["at"] > time.time() - CACHE_HOURS * 3600}
        self.rules = {"search": [(5, 10), (15, 60), (30, 300), (600, 21600)],
                      "fetch": [(12, 4), (16, 12), (50, 300), (1000, 21600)]}

    def _wait(self, kind):
        while True:
            now = time.time()
            blocked = self.hits.get("blocked", 0) - now
            if blocked > 0:
                self.say(f"trade site pause: waiting {blocked / 60:.0f} min")
                time.sleep(blocked + 1)
                continue
            hits = self.hits[kind] = sorted(h for h in self.hits.get(kind, []) if h > now - 21600)
            # evenly spaced (no bursts): the 5-minute allowance spread over its 5 minutes
            limit, period = next((r for r in self.rules[kind] if r[1] == 300), self.rules[kind][-1])
            # and slower still: a second, unpublished limit blocks for 10 minutes after ~25 requests at that rate
            pause = max(0, max(hits, default=0) + self.hits.get("pace", PACE) * period / limit - now)
            for limit, period in self.rules[kind]:
                recent = [h for h in hits if h > now - period]
                room = max(1, limit - max(1, limit // 10))  # stay under: the browser shares the limit
                if len(recent) >= room:
                    pause = max(pause, recent[len(recent) - room] + period - now + 0.5)
            if pause <= 0:
                return
            if pause > 60:
                self.say(f"trade site limit: waiting {pause:.0f} s")
            time.sleep(pause)

    def _learn(self, kind, headers):
        rules, state = headers.get("X-Rate-Limit-Ip"), headers.get("X-Rate-Limit-Ip-State")
        if not rules or not state:
            return
        self.rules[kind] = [tuple(map(int, r.split(":")[:2])) for r in rules.split(",")]
        now = time.time()
        for part in state.split(","):
            used, period = map(int, part.split(":")[:2])
            missing = used - sum(h > now - period for h in self.hits[kind])
            self.hits[kind] += [now - period * 0.5] * max(0, missing)  # when is unknown: somewhere in that window

    def _call(self, kind, url, body=None):
        for attempt in range(6):
            self._wait(kind)
            self.hits[kind].append(time.time())
            req = urllib.request.Request(url, headers=ts.UA, data=json.dumps(body).encode() if body else None)
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    data = json.load(r)
                    self._learn(kind, r.headers)
                    self.hits["pace"] = max(PACE, self.hits.get("pace", PACE) * 0.995)
                    save(HITS, self.hits)
                    return data
            except urllib.error.HTTPError as e:
                self._learn(kind, e.headers)
                save(HITS, self.hits)
                if e.code == 429:
                    self.hits["blocked"] = time.time() + int(e.headers.get("Retry-After") or 60) + 1
                    self.hits["pace"] = min(5, self.hits.get("pace", PACE) * 1.5)
                    save(HITS, self.hits)
                    self.say(f"{kind} refused: limits {e.headers.get('X-Rate-Limit-Ip')}, "
                             f"state {e.headers.get('X-Rate-Limit-Ip-State')}")
                elif e.code >= 500:
                    time.sleep(5 * (attempt + 1))
                else:
                    raise RuntimeError(f"trade site: HTTP {e.code} {e.read()[:200].decode(errors='replace')}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(5 * (attempt + 1))
        raise RuntimeError("trade site does not answer")

    def search(self, query, item=None):
        if item and item.get("charms"):
            query = {**query, "stats": query.get("stats", []) + [
                {"type": "and", "filters": [{"id": CHARM_SLOTS, "value": {"min": item["charms"]}}]}]}
        key = self.league + "\n" + json.dumps(query, sort_keys=True)
        if key not in self.answers:
            if self.offline:
                raise Unasked
            self._ask(key, query)
        return self.answers[key]

    def _ask(self, key, query):
        lg = urllib.parse.quote(self.league)
        found = self._call("search", f"{ts.SITE}/api/trade2/search/poe2/{lg}", {"query": query, "sort": {"price": "asc"}})
        self.answers[key] = {"at": time.time(), "total": found["total"], "inexact": found.get("inexact"), "id": found["id"],
                             "result": found["result"][:10], "key": key}
        save(ANSWERS, self.answers)

    def fetch(self, found):
        if not found["result"]:
            return []
        if "listed" not in found:
            if self.offline:
                raise Unasked
            if found["at"] < time.time() - 600:  # the site forgets a search: ask it again
                self._ask(found["key"], json.loads(found["key"].split("\n", 1)[1]))
                found = self.answers[found["key"]]
                if not found["result"]:
                    return []
            ids = ",".join(found["result"])
            rows = self._call("fetch", f"{ts.SITE}/api/trade2/fetch/{ids}?query={found['id']}")["result"]
            found["listed"] = [{"listing": {"price": r["listing"].get("price")},
                                "item": {k: r["item"].get(k) for k in ("name", "baseType", "typeLine", "ilvl")}} for r in rows if r]
            save(ANSWERS, self.answers)
        return found["listed"]


def rates(league):
    """{currency id: value in exalted} from poe.ninja's exchange overview."""
    url = "https://poe.ninja/poe2/api/economy/exchange/current/overview?" + urllib.parse.urlencode(
        {"league": league, "type": "Currency"})
    with urllib.request.urlopen(urllib.request.Request(url, headers=ts.UA), timeout=20) as r:
        lines = {l["id"]: l["primaryValue"] for l in json.load(r)["lines"] if l.get("primaryValue")}
    out = {k: v / lines["exalted"] for k, v in lines.items()}
    out["exalted"] = 1.0
    if "divine" not in out or not out["divine"] > 1:
        raise RuntimeError("no usable exchange rates from poe.ninja")
    return out


# ---------- value ----------

def is_ours(item, listed):
    """Is this listing the item itself? Rare names, base, item level and mod count together are close to unique."""
    return item["rarity"] in ("rare", "magic") and listed.get("ilvl") == item["ilvl"] and (
        (listed.get("name"), listed.get("baseType")) == (item["name"], item["base"]) if item["rarity"] == "rare"
        else listed.get("typeLine") == item["name"])


def estimate(prices):
    """Median of the cheapest five, after dropping one lone lowball: under half of the next price while the next two
    agree. Prices that simply spread out are all real offers."""
    prices = sorted(prices)
    if len(prices) > 3 and prices[0] < 0.5 * prices[1] and prices[2] <= 2 * prices[1]:
        prices.pop(0)
    return statistics.median(prices[:5]) if prices else None


def tier_filters(item, category):
    """One list of trade filters per affix: its exact stats at the lowest roll of its tier, so that only the same or
    a better tier matches. An affix the trade site has no stat for gives an empty list."""
    out = []
    for affix in item["affixes"]:
        filters = []
        for line in affix["lows"]:
            nums = [float(n) for n in ts.NUM.findall(line)]
            tmpl = ts.NUM.sub("#", line)
            local = (tmpl + " (Local)",) if category.startswith(ts.LOCAL) else ()
            sid = next((ts.STATS["explicit", t] for t in (*local, tmpl, line) if ("explicit", t) in ts.STATS), None)
            if category.startswith("weapon."):
                sid = ts.WEAPON_STATS.get(tmpl, sid)
            if not sid:
                filters = []
                break
            v = sum(nums) / len(nums) if "# to #" in tmpl and nums else nums[0] if nums else None
            filters.append({"id": sid} if v is None else {"id": sid, "value": {"min": round(v, 2)}})
        out.append(filters)
    return out


def good_tier(item):
    weapon = CATEGORY.get(TYPES.get(item["base"], ""), "").startswith("weapon.")
    return GOOD_WEAPON_TIER if weapon else GOOD_TIER


def perfect(item):
    """Is it a perfect base to craft on: blue, and every mod tier 1 and worth having? (Jewel mods have one tier only.)"""
    kind = CATEGORY.get(TYPES.get(item["base"], ""), "") or item["class"].lower()
    return (item["rarity"] == "magic" and bool(item["affixes"]) and not item["corrupted"]
            and not re.search("flask|charm|jewel", kind)
            and all(a["tier"] == 1 and a["lows"] and not all(WORTHLESS.search(l) for l in a["lows"]) for a in item["affixes"]))


def perfect_value(item, trade, rate):
    """One perfect mod: PERFECT times the market value, unless enough of the very same item (base, mod, nothing else on
    it) are listed to tell. Two: a divine orb, or what the very same item costs if that is more."""
    category, n = CATEGORY.get(TYPES[item["base"]], ""), len(item["affixes"])
    filters = tier_filters(item, category)
    names = " + ".join(f"T1 {ts.NUM.sub('#', a['lows'][0])}" for a in item["affixes"])
    prices, same = [], None
    if all(filters):
        found = trade.search({
            "status": {"option": "securable"}, "type": item["base"],
            "stats": [{"type": "and", "filters": [f for fs in filters for f in fs]
                       + [{"id": "pseudo.pseudo_number_of_affix_mods", "value": {"min": n, "max": n}}]}],
            "filters": {"trade_filters": {"filters": {"collapse": {"option": "true"}}},
                        "misc_filters": {"filters": {"corrupted": {"option": "false"}}},
                        "type_filters": {"filters": {"rarity": {"option": "magic"}}}}}, item)
        prices = listed_prices(item, trade.fetch(found), rate) if found["total"] else []
        same = estimate(prices) if len(prices) >= EXACT else None
    listed = f"{len(prices)} of the very same listed" + (", cheapest " + " ".join(f"{p:.3g}" for p in prices[:6]) if prices else "")
    if n > 1:
        return {"verdict": "PRICE", "value": max(rate["divine"], same or 0), "why": f"perfect base, {names}: {listed}"}
    if same is not None:
        return {"verdict": "PRICE", "value": same, "why": f"perfect base, {names}: {listed}"}
    market = magic_value(item, trade, rate, plain=True)["value"] or 0
    return {"verdict": "PRICE", "value": PERFECT * max(1, market),
            "why": f"perfect base, {names}: {PERFECT} x {max(1, market):.3g} ex, {listed}"}


def magic_rule(text):
    """The rule a magic item or a belt with all its charm slots is priced by; "" for others. Only weapons at exactly
    GOOD_WEAPON_TIER changed since tiers-1."""
    if "Rarity: Magic" not in text and "Charm Slot" not in text:
        return ""
    item = parse(text)
    charms = "charms-1" if item.get("charms") else ""
    if item["rarity"] != "magic":
        return charms
    return " ".join(filter(None, (mod_rule(item), charms)))


def mod_rule(item):
    if perfect(item):
        return "perfect-1"
    best = min((a["tier"] or 99 for a in item["affixes"]), default=99)
    return "tiers-2" if GOOD_TIER < best <= good_tier(item) else MAGIC_RULE


def magic_value(item, trade, rate, plain=False):
    """Magic items are bought to craft on: worth what other magic items with the same mod tiers (or better) cost.
    Both mods together first; too few of those: each mod alone, and the dearer one counts, so a single tier 1 mod
    carries its price whatever the other mod is. A good tier is compared on the same base type before the category."""
    if not plain and perfect(item):
        return perfect_value(item, trade, rate)
    query, why = base_query(item)
    if query is None and why != NO_MODS:
        return {"verdict": "CHECK", "value": None, "why": why}
    category = CATEGORY.get(TYPES[item["base"]], "")
    affixes = [(a, f) for a, f in zip(item["affixes"], tier_filters(item, category)) if f]
    unknown = [a for a, f in zip(item["affixes"], tier_filters(item, category)) if not f]
    if not affixes or any((a["tier"] or 99) <= GOOD_TIER for a in unknown):
        return {"verdict": "CHECK", "value": None, "why": "the trade site has no filter for its mods"}

    def name(group):
        return " + ".join(f"T{a['tier'] or '?'} {ts.NUM.sub('#', a['lows'][0])}" for a, _ in group)

    def look(group):
        """(value or None, what was found) for magic items with all affixes of the group."""
        best = min((a["tier"] or 99) for a, _ in group)
        scopes = [{"category": {"option": category}}] if category else [None]
        if best <= good_tier(item) and category:
            scopes.insert(0, None)
        seen = 0
        for scope in scopes:
            q = {"status": {"option": "securable"},
                 "stats": [{"type": "and", "filters": [f for _, fs in group for f in fs]}],
                 "filters": {
                     "trade_filters": {"filters": {"collapse": {"option": "true"}}},
                     "misc_filters": {"filters": {"corrupted": {"option": "true" if item["corrupted"] else "false"}}},
                     "type_filters": {"filters": {"rarity": {"option": "magic"}, **(scope or {})}}}}
            if scope is None:
                q["type"] = item["base"]
            found = trade.search(q, item)
            seen = max(seen, found["total"])
            if found["total"] < MIN_COMPS + 1:
                continue
            prices = listed_prices(item, trade.fetch(found), rate)
            if len(prices) >= 3:
                return estimate(prices), (f"{name(group)} on {'this base' if scope is None else 'any base'}: "
                                          f"{found['total']} listed, cheapest "
                                          + " ".join(f"{p:.3g}" for p in prices[:6]))
        return None, f"{name(group)}: only {seen} listed"

    worth, why = look(affixes)
    if worth is None and len(affixes) > 1:
        single = [look([a]) for a in affixes]
        known = [s for s in single if s[0] is not None]
        if len(known) < len(single):  # the scarce mod may be the valuable one: never vendor or underprice it
            return {"verdict": "CHECK", "value": max((s[0] for s in known), default=None),
                    "why": "scarce mod, price it by hand: " + "; ".join(s[1] for s in single)}
        worth, why = max(known)
    if worth is None:
        return {"verdict": "CHECK", "value": None, "why": "scarce mod, price it by hand: " + why}
    return {"verdict": "VENDOR" if worth < VENDOR_BELOW else "PRICE", "value": worth, "why": why}


def listed_prices(item, listings, rate):
    """Prices in exalted, cheapest first, without the user's own listing."""
    return sorted(p["amount"] * rate[p["currency"]] for r in listings
                  if (p := r["listing"].get("price")) and p.get("currency") in rate and not is_ours(item, r["item"]))


def value(item, trade, rate):
    """{"verdict", "value" (exalted), "why"} for one parsed item."""
    if item["rarity"] == "magic" and item["affixes"]:
        return magic_value(item, trade, rate)
    query, filters = base_query(item)
    if query is None:
        return {"verdict": "VENDOR" if filters == NO_MODS else "CHECK", "value": None, "why": filters}
    n = len(filters)

    def look(k):
        q = dict(query)
        if n:
            q["stats"] = [{"type": "count", "value": {"min": k}, "filters": filters}]
        return trade.search(q, item)

    floor = max(1, math.ceil(n / 2))
    lo, hi, best, k_best = floor, max(n, 1), None, 0
    k = hi  # most items settle at once with all their mods
    while lo <= hi:  # the largest k that still has enough listings
        found = look(k)
        if found["total"] >= MIN_COMPS + 1:  # one may be our own
            best, k_best, lo = found, k, k + 1
        else:
            if best is None and found["total"] and k == floor:
                best, k_best = found, k
            hi = k - 1
        k = (lo + hi + 1) // 2
    if best is None:
        return {"verdict": "CHECK", "value": None, "why": "no comparable instant-buyout listing"}
    prices = listed_prices(item, trade.fetch(best), rate)
    worth = estimate(prices)
    count = f"{k_best} of {n} mods, " if n else ""
    why = f"{count}{best['total']}{'+' if best.get('inexact') else ''} listed, cheapest " \
          + " ".join(f"{p:.3g}" for p in prices[:6])
    if worth is None or len(prices) < 3:
        return {"verdict": "CHECK", "value": worth, "why": "too few listings: " + why}
    return {"verdict": "VENDOR" if worth < VENDOR_BELOW else "PRICE", "value": worth, "why": why}


def target(worth, note, rate):
    """(amount, currency) to list at. Always exalted, unless the listing already is in another currency that shows
    the price well: a failed currency change can then never leave, say, 5 exalted on a 5 divine item."""
    if note and note[1] != "exalted" and note[1] in rate:
        units = worth / rate[note[1]]
        if units >= 0.95 and abs(max(1, round(units)) - units) <= 0.07 * units:
            return max(1, round(units)), note[1]
    return max(1, round(worth)), "exalted"


def asking(entry):
    """What to ask for an item, in exalted: its market value, for blue ones that can be crafted on with HOPE on top."""
    item = parse(entry["text"])
    kind = CATEGORY.get(TYPES.get(item["base"], ""), "") or item["class"].lower()
    if entry["why"] != "set by hand" and item["rarity"] == "normal" and item.get("charms"):
        return max(entry["value"], CHARM_BELT)
    if entry["why"] == "set by hand" or item["rarity"] != "magic" or item["corrupted"] or perfect(item) or re.search("flask|charm", kind):
        return entry["value"]
    return entry["value"] * HOPE


def vendor_below(cells):
    """The least an item of that many cells must bring, in exalted, with the same allowance at every size: 0.9 passes for 1.
    Never less than that, the smallest price we list at."""
    return VENDOR_BELOW * max(1, cells * PER_CELL)


def settle(entry, rate):
    """Decide between vendor and price for an item with a known value, by the limits above, then fill in amount / currency / todo of a plan entry from its verdict, value and present note."""
    note = tuple(entry["note"]) if entry["note"] else None
    ask = None
    if entry["verdict"] in ("PRICE", "VENDOR") and entry["value"] is not None:
        ask = asking(entry)
        if entry["why"] != "set by hand":
            entry["verdict"] = "VENDOR" if ask < vendor_below(len(entry["cells"])) else "PRICE"
            if ask > entry["value"]:
                ask = math.ceil(ask - 0.05)
    entry["amount"] = entry["currency"] = None
    entry["todo"] = False
    if entry["verdict"] == "PRICE":
        entry["amount"], entry["currency"] = target(ask, note, rate)
        now = note[0] * rate[note[1]] if note and note[1] in rate else None
        new = entry["amount"] * rate[entry["currency"]]
        entry["todo"] = entry.get("place") != "ritual" and (now is None or abs(now - new) > SAME_PRICE * new)


def salvage(entry):
    """Better broken up at the salvage bench than sold to the vendor (or kept as a white base)?"""
    text = entry["text"]
    return (entry["verdict"] in ("VENDOR", "BASE") and entry["why"] != "set by hand"
            and re.search(r"^Rarity: (Normal|Magic)\s*$", text, re.M) is not None
            and re.search(r"^(Quality: \+|Sockets: \S)", text, re.M) is not None)


def wanted_bases():
    """White bases that sold for about VENDOR_BELOW exalted or more when tools/white_bases.py looked (prices move, so half
    of it is enough to look again), and those too rarely listed to tell: looking them up ends in "check by hand"."""
    data = load(ts.DATA / "white_bases.json", {})
    return {b for b, v in data.get("bases", {}).items() if (v["exalted"] or 0) >= VENDOR_BELOW / 2
            or v["exalted"] is None and v.get("listed")}


def white_sells(item, wanted):
    """Is this white item worth a trade search, by its base or its item level?"""
    kind = CATEGORY.get(TYPES.get(item["base"], ""), "")
    return item["rarity"] == "normal" and bool(
        item["base"] in wanted or item.get("charms") or item["ilvl"] >= TOP_ILVL and kind.startswith(("accessory.", "armour.", "weapon.")))


def first_look(text, slots):
    """The inventory scan's opinion as a finished verdict, or None: worth a trade search."""
    item = parse(text)
    if item["unidentified"]:
        return {"verdict": "CHECK", "value": None, "why": "unidentified"}
    if item["rarity"] not in ("normal", "magic", "rare"):
        return None
    if perfect(item):
        return None
    if white_sells(item, wanted_bases()):
        return None  # people buy these white: Heavy Belt for Headhunter
    if item["rarity"] == "rare" and decent(text, slots) >= DECENT_MODS:
        return None
    verdict = item_review.review(text, slots)[0]
    if verdict == "JUNK":
        return {"verdict": "VENDOR", "value": None, "why": JUNK}
    if verdict == "BASE":
        return {"verdict": "BASE", "value": None, "why": "white craft base, not looked up"}
    return None


JUNK = "junk by the item review, not looked up"


def decent(text, slots):
    """How many mods worth having (items/useful_mods.md) are decent rolls?"""
    rated = re.findall(r"T(\d+) \(best T(\d+)\)", "\n".join(item_review.review(text, slots)[2]))
    return sum(int(tier) <= int(best) + DECENT for tier, best in rated)


def totals(item):
    """(what kind of total, {trade filter: total}) of a rare weapon's DPS or a rare armour's defences, else None."""
    category, props = CATEGORY.get(TYPES.get(item["base"], ""), ""), item["props"]
    if item["rarity"] != "rare" or item["corrupted"]:
        return None
    if category.startswith("weapon.") and props.get("hit") and props.get("aps"):
        return category + " dps", {"dps": int(props["hit"] * props["aps"])}
    own = {k: props[k] for k in ("ar", "ev", "es") if props.get(k)}
    return (category + " " + "+".join(own), own) if category.startswith("armour.") and own else None


def known_total(item, cells, seen):
    """Why the item's total is known to sell for too little, from what total_sells() has learnt, or None."""
    kind, own = totals(item)
    for s in seen.get(kind, []):
        if s["at"] > time.time() - CACHE_HOURS * 3600 and s["worth"] is not None and s["worth"] < vendor_below(cells) \
                and all(own[k] <= s["own"][k] for k in own):
            return s, f"junk by the item review; {' + '.join(f'{v} {k}' for k, v in own.items())} alone sells for {s['worth']:.2g} ex at most"
    return None


def at_once(entry, slots, cache, league, rate, seen):
    """Fill in what can be said about an item without asking the trade site; verdict None: it has to be looked up."""
    text = entry["text"]
    hit = league and rate and known(cache, league, text)
    if not hit:
        hit = first_look(text, slots)
        item = parse(text)
        if hit and hit["why"] == JUNK and totals(item):  # its DPS or defences may still sell
            low_ = known_total(item, len(entry["cells"]), seen)
            hit = low_ and {**hit, "why": low_[1]}
    if hit:
        entry.update({k: hit[k] for k in ("verdict", "value", "why")})
        settle(entry, rate or {"exalted": 1.0})
    return entry


def total_sells(item, cells, trade, rate, seen):
    """(is the total alone worth the inventory cells?, its value or None, why). The market says what a high total is: the cheapest items of
    the kind with at least this total, whatever their mods. `seen` keeps each answer for CACHE_HOURS: what has no more
    than a total that sold for too little is settled by it, without a search."""
    kind, own = totals(item)
    limit = vendor_below(cells)
    fresh = seen[kind] = [s for s in seen.get(kind, []) if s["at"] > time.time() - CACHE_HOURS * 3600]
    label = " + ".join(f"{v} {k}" for k, v in own.items())
    if low_ := known_total(item, cells, seen):
        return False, low_[0]["worth"], low_[1]
    found = trade.search({"status": {"option": "securable"}, "filters": {
        "trade_filters": {"filters": {"collapse": {"option": "true"}}},
        "misc_filters": {"filters": {"corrupted": {"option": "false"}}},
        "type_filters": {"filters": {"rarity": {"option": "nonunique"}, "category": {"option": kind.split()[0]}}},
        "equipment_filters": {"filters": {k: {"min": v} for k, v in own.items()}}}})
    prices = listed_prices(item, trade.fetch(found), rate) if found["total"] > MIN_COMPS else []
    worth = estimate(prices) if len(prices) >= 3 else None  # None: too rare to tell, so worth a look
    fresh.append({"own": own, "worth": worth, "at": time.time()})
    if worth is not None and worth < limit:
        return False, worth, f"junk by the item review; {label} alone sells for {worth:.2g} ex"
    return True, worth, f"for its {label}: {found['total']} listed, cheapest " + " ".join(f"{p:.3g}" for p in prices[:6])


def resettle():
    """Judge the plan's items again from the values they have, after a change of the limits. Not while a job runs."""
    plan = load(PLAN, None)
    if plan and plan.get("rates"):
        for e in plan["items"]:
            settle(e, plan["rates"])
        save(PLAN, plan)


def by_hand(cache, league, entry):
    """Remember a price (or "vendor", or "leave alone") the user has set: it belongs to the item, not to its place."""
    cache[f"{league}\nby hand\n{key_of(entry['text'])}"] = {k: entry[k] for k in ("verdict", "value", "why")}


def known(cache, league, text):
    """What is known about an item without asking the trade site, or None."""
    if hit := cache.get(f"{league}\nby hand\n{key_of(text)}"):
        return hit
    hit = cache.get(cache_key(league, text))
    return hit if hit and hit["at"] > time.time() - CACHE_HOURS * 3600 and not old_estimate(hit) else None


def cache_key(league, text):
    rule = magic_rule(text)
    return league + "\n" + (rule + "\n" if rule else "") + key_of(text)


def old_estimate(entry):
    """Priced before ESTIMATE 2, which dropped too many low prices, and from prices where that made a difference?"""
    if entry.get("estimate") == ESTIMATE or entry.get("why") == "set by hand" or entry.get("value") is None:
        return False
    shown = [float(p) for p in entry["why"].partition("cheapest ")[2].split()]
    return len(shown) > 3 and shown[0] < 0.5 * shown[2]


def run(say=print):
    plan = load(PLAN, None)
    if not plan:
        sys.exit("nothing read yet")
    if (there := ts.seen_leagues()) and plan["league"] not in there:  # its league is over: what it says about prices is worth nothing now
        plan["league"] = ts.league_played()
        for e in plan["items"]:
            if e["why"] != "set by hand":
                e.update(verdict=None, value=None, why="", todo=False, amount=None, currency=None)
    cache = load(CACHE, {})
    rate = plan["rates"] = rates(plan["league"])
    save(PLAN, plan)
    trade = Trade(plan["league"], lambda m: say(m, flush=True))
    wanted = wanted_bases()
    for e in plan["items"]:  # set aside as a white base (or junk) before its base was known to sell
        if "Rarity: Normal" in e["text"] and "not looked up" in e["why"] and white_sells(parse(e["text"]), wanted):
            e.update(verdict=None, why="")
        elif "Rarity: Rare" in e["text"] and e["why"].startswith("junk by"):  # judged again: totals and limits change
            e.update(verdict=None, why="")
    for e in plan["items"]:  # priced under an older rule: look again
        if old_estimate(e) and not e["result"] or (e.get("rule") or "") != magic_rule(e["text"]) and e["why"] != "set by hand" and e["todo"] | (
                not e["result"]):
            e.update(verdict=None, value=None, why="", todo=False, amount=None, currency=None)
        else:
            settle(e, rate)
    for e in plan["items"]:
        if e["why"] == "set by hand":
            by_hand(cache, plan["league"], e)
    save(CACHE, cache)
    # what is known comes first, all at once: a search may have to wait for minutes
    slots, sorted_out, before = item_review.load_slots(), 0, 0
    seen_totals, junk = load(TOTALS, {}), {}  # junk: id of a plan entry -> its total, still to be checked
    for e in plan["items"]:
        if (not e["verdict"] or e["verdict"] == "ERROR") and (hit := known(cache, plan["league"], e["text"])):
            e.update({k: hit[k] for k in ("verdict", "value", "why")}, estimate=hit.get("estimate"), rule=magic_rule(e["text"]))
            settle(e, rate)
            before += 1
        elif not e["verdict"] and (seen := first_look(e["text"], slots)):
            if seen["why"] == JUNK and (own := totals(parse(e["text"]))):
                junk[id(e)] = own
                continue
            e.update(seen, rule=magic_rule(e["text"]))
            settle(e, rate)
            sorted_out += 1
    save(PLAN, plan)
    say(f"{before} known from before, item review: {sorted_out} sorted out at once, {sum(not e['verdict'] for e in plan['items'])} to look up",
        flush=True)

    def look_up(e):
        """Settle one item; raises Unasked when Trade.offline is on and it needs a request."""
        rule, text = magic_rule(e["text"]), e["text"]
        hit = known(cache, plan["league"], text)
        if not hit:
            worth = None
            if id(e) in junk:
                sells, worth, why = total_sells(parse(text), len(e["cells"]), trade, rate, seen_totals)
                if not sells:
                    e.update(verdict="VENDOR", value=None, why=why, rule=rule)
                    settle(e, rate)
                    return
            hit = {**value(parse(text), trade, rate), "at": time.time(), "estimate": ESTIMATE}
            if worth is not None and worth > (hit["value"] or 0):  # its total sells for more than its mods suggest
                hit.update(verdict="PRICE", value=worth, why=why)
            cache[cache_key(plan["league"], text)] = hit
        e.update({k: hit[k] for k in ("verdict", "value", "why")}, estimate=hit.get("estimate"), rule=rule)
        settle(e, rate)

    def report(e):
        left = sum(not x["verdict"] for x in plan["items"])
        say(f"[{len(plan['items']) - left}/{len(plan['items'])}] {e['verdict']:6} {e['title']}: "
            f"{'' if e['value'] is None else format(e['value'], '.3g') + ' ex'} ({e['why']})", flush=True)

    def answered(waiting):
        """Settle all items that the answers so far are enough for: twins, and the same base or mods on another item."""
        trade.offline = True
        done = []
        for e in waiting:
            try:
                look_up(e)
                done.append(e)
            except Unasked:
                pass
            except Exception:  # its own turn will tell
                pass
        trade.offline = False
        return done

    # junk last, each kind from its highest total down: one that doesn't sell settles all below it
    # the Ritual's rewards first: the user stands in front of them
    waiting = sorted((e for e in plan["items"] if not e.get("verdict") or e["verdict"] == "ERROR"),
                     key=lambda e: (e.get("place") != "ritual",
                                    *((1, junk[id(e)][0], -sum(junk[id(e)][1].values())) if id(e) in junk else (0, "", 0))))
    import gems

    def runic(**only):
        """One runic gem of the Expedition; an error there must not end the run."""
        try:
            return gems.next_price(plan["league"], trade, rate, say, **only)
        except RuntimeError as err:
            say(f"runic gems: {err}", flush=True)
            return False
    while waiting:
        while runic(offered_only=True):  # the user stands in front of the choice
            pass
        done = answered(waiting)
        if not done:
            e = waiting[0]
            try:
                look_up(e)
            except Exception as err:  # one odd item must not end the run
                e.update(verdict="ERROR", value=None, why=str(err)[:200], rule=magic_rule(e["text"]))
                settle(e, rate)
            done = [e]
        gone = {id(e) for e in done}
        waiting = [e for e in waiting if id(e) not in gone]
        save(TOTALS, seen_totals)
        save(CACHE, cache)
        save(PLAN, plan)
        for e in done:
            report(e)
    while runic():
        pass
    plan["searched"] = time.time()
    save(PLAN, plan)
    say("search finished", flush=True)


def main():
    if sys.argv[1:2] == ["search"]:
        run()
    elif sys.argv[1:2] == ["item"]:
        league = ts.league_played()
        rate, trade = rates(league), Trade(league)
        for text in Path(sys.argv[2]).read_text().split("====="):
            item = parse(text)
            if "--dry" in sys.argv:
                print(title(item), json.dumps(base_query(item)))
            else:
                print(title(item), value(item, trade, rate), flush=True)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
