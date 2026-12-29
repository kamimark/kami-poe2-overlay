"""What stackable rewards are worth: names as the game writes them ("3x Exalted Orb") against poe.ninja's exchange prices.

  .venv/bin/python tools/currency.py "3x Exalted Orb" "Liquid Verisium"
"""
import json, re, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shop_price as sp  # noqa: E402

STORE = sp.SHOP / "currency.json"  # {"league", "at", "divine": exalted for one, "prices": {name: exalted}}
FRESH = 3600
KINDS = ("Currency", "Fragments", "Essences", "Runes", "Expedition", "SoulCores", "Idols", "Ritual", "Delirium", "Breach",
         "Abyss", "UncutGems", "LineageSupportGems", "Verisium", "Forgemarks")  # poe.ninja's exchange pages
URL = "https://poe.ninja/poe2/api/economy/exchange/current/overview?"


def page(league, kind):
    """{name: value in poe.ninja's unit (divine)} of one page."""
    url = URL + urllib.parse.urlencode({"league": league, "type": kind})
    with urllib.request.urlopen(urllib.request.Request(url, headers=sp.ts.UA), timeout=20) as r:
        data = json.load(r)
    names = {i["id"]: i["name"] for i in data["items"]}
    return {names[l["id"]]: l["primaryValue"] for l in data["lines"] if l.get("primaryValue") and l["id"] in names}


def prices(league):
    """The stored table, fetched again when it is older than an hour. An old one is better than none."""
    old = sp.load(STORE, {})
    if old.get("league") == league and time.time() - old["at"] < FRESH:
        return old
    try:
        with ThreadPoolExecutor(4) as pool:
            pages = list(pool.map(lambda k: page(league, k), KINDS))
        ex = pages[0]["Exalted Orb"]
        new = {"league": league, "at": time.time(), "divine": pages[0]["Divine Orb"] / ex,
               "prices": {n: v / ex for p in pages for n, v in p.items()}}
    except (OSError, ValueError, KeyError) as e:
        print(f"# no new prices from poe.ninja ({e!r})", flush=True)
        return old if old.get("league") == league else None
    sp.save(STORE, new)
    return new


def plain(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def reward(line, table):
    """(count, name, exalted for all of them) of a line of text, or None when it names nothing known. The reading may have
    a letter or two wrong; numbers in the name (levels) must be right."""
    m = re.match(r"\W*(?:([\dlLIiOo]{1,3})\s*[xX×]\s+)?(.+)", line.strip())
    if not m:
        return None
    count = int(re.sub("[Oo]", "0", re.sub("[lLIi]", "1", m[1]))) if m[1] else 1
    if tail := not m[1] and re.match(r"(.+?)\s*[xX×(]\s*(\d{1,3})\)?$", m[2]):  # "Exalted Orb x3"
        if plain(tail[1]) in {plain(n) for n in table["prices"]}:
            return reward(f"{tail[2]}x {tail[1]}", table)
    read, level = plain(m[2]), re.findall(r"\b\d+\b", m[2])
    if len(read) < 5:
        return None

    def fit(name):
        return 0 if re.findall(r"\b\d+\b", name) != level else SequenceMatcher(None, read, plain(name)).ratio()
    name = max(table["prices"], key=fit)
    return (count, name, count * table["prices"][name]) if fit(name) >= 0.87 and count else None


def stack(text, table):
    """Exalted for the stack whose copied text this is, or None."""
    name = next((l.strip() for l in text.split("--------")[0].splitlines() if l.strip() and ":" not in l), "")
    size = re.search(r"^Stack Size:\s*([\d.,\s]+)/", text, re.M)
    each = table["prices"].get(name)
    return each and each * (int(re.sub(r"\D", "", size[1])) if size else 1)


def label(exalted, table):
    """"2.5 div", "14 ex", "0.3 ex", as short as it gets."""
    if exalted >= table["divine"]:
        return f"{exalted / table['divine']:.1f} div"
    return f"{exalted:.0f} ex" if exalted >= 9.5 else f"{exalted:.1f} ex" if exalted >= 0.95 else f"{exalted:.2g} ex"


if __name__ == "__main__":
    table = prices((sp.load(sp.PLAN, None) or {}).get("league") or sp.ts.leagues()[0])
    print(len(table["prices"]), "prices, 1 divine =", round(table["divine"]), "exalted")
    for text in sys.argv[1:]:
        hit = reward(text, table)
        print(f"{text!r}: " + (f"{hit[0]} x {hit[1]} = {label(hit[2], table)}" if hit else "unknown"))
