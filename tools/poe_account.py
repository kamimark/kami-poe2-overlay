"""The played character straight from pathofexile.com, saved as a Path of Building file for the upgrade marks.

  python3 tools/poe_account.py sync      what "Download" in Kami PoE2 Overlay does: sign in if needed, list, get
  python3 tools/poe_account.py sign-in   approve in the browser
  python3 tools/poe_account.py get       download the character chosen there, or the one being played (--name NAME: another)
  python3 tools/poe_account.py list      the account's characters
  python3 tools/poe_account.py forget    sign out: delete the sign-in from this PC

Sign-in and download follow Path of Building's src/Classes/PoEAPI.lua and src/LaunchServer.lua (MIT licence), with its public
client id: the approval page therefore says Path of Building. Path of Building's own code turns the answer into a build
(tools/import_char.lua). The password is only ever typed on pathofexile.com. The sign-in (never printed or logged) is in
~/.config/poe2-build/account.json, readable by this user only; it lapses when unused for about a week. Path of Building's
own sign-in is not touched.

Exit codes: 0 done, 2 sign in first, 3 failed (the last line says why).
"""
import base64, hashlib, json, os, re, secrets, socket, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import desk  # noqa: E402
STORE = desk.SETTINGS / "account.json"
CHARACTERS = ROOT / "items" / "shop" / "characters.json"
SITE, API = "https://www.pathofexile.com", "https://api.pathofexile.com"
CLIENT, SCOPES = "pob", "account:characters"
PORTS = (49082, 49083, 49084)  # the ones Path of Building's client may return to
PATIENCE = 180  # seconds to approve in the browser
UA = {"User-Agent": "kami-poe2-overlay/1.0"}
PAGE = """<!DOCTYPE html><meta charset="utf-8"><title>Kami PoE2 Overlay</title>
<body style="background:#1c1917;color:#e7e5e4;font:20px sans-serif;text-align:center;padding-top:20vh">{}</body>"""


class Failed(Exception):
    pass


class SignIn(Failed):
    """There is no valid sign-in."""


def load():
    try:
        return json.loads(STORE.read_text())
    except (OSError, ValueError):
        return {}


def save(data):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(data, f)
    desk.replace(tmp, STORE)


def signed_in():
    return bool(load().get("refresh"))


def call(url, form=None, token=None):
    head = {**UA, **({"Authorization": f"Bearer {token}"} if token else {})}
    req = urllib.request.Request(url, headers=head, data=urllib.parse.urlencode(form).encode() if form else None)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            wait = int(e.headers.get("Retry-After") or 60)
            save({**load(), "blocked": time.time() + wait})
            raise Failed(f"pathofexile.com asks to wait {wait} s") from None
        if e.code in (400, 401) and (form or token):
            raise SignIn("the sign-in is no longer valid") from None
        raise Failed(f"pathofexile.com answered {e.code}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
        raise Failed(f"pathofexile.com can't be reached ({type(e).__name__})") from None


def keep(answer):
    save({**load(), "access": answer["access_token"], "refresh": answer.get("refresh_token"),
          "until": time.time() + int(answer.get("expires_in") or 0)})


def token():
    """A valid access token, renewed when it has run out."""
    have = load()
    if have.get("access") and have.get("until", 0) > time.time() + 60:
        return have["access"]
    if not have.get("refresh"):
        raise SignIn("not signed in")
    try:
        keep(call(f"{SITE}/oauth/token", {"client_id": CLIENT, "grant_type": "refresh_token", "refresh_token": have["refresh"]}))
    except SignIn:
        forget()
        raise
    return load()["access"]


def forget():
    save({k: v for k, v in load().items() if k not in ("access", "refresh", "until")})


def listen():
    """A socket on this PC only, for the browser to come back to."""
    for port in PORTS:
        s = socket.socket(socket.AF_INET)
        try:
            s.bind(("127.0.0.1", port))
            s.listen(5)
            return s, port
        except OSError:
            s.close()
    raise Failed("the ports for the sign-in are taken: is a sign-in in Path of Building still open?")


def answer_of(server, state):
    """Wait for the browser's return and give the code it brings."""
    end = time.time() + PATIENCE
    while (left := end - time.time()) > 0:
        server.settimeout(left)
        try:
            client, _ = server.accept()
        except TimeoutError:
            break
        with client:
            client.settimeout(5)
            try:
                line = client.recv(8192).decode("latin-1").split("\r\n")[0].split(" ")
            except OSError:
                continue
            asked = urllib.parse.parse_qs(urllib.parse.urlsplit(line[1]).query) if len(line) == 3 and line[0] == "GET" else {}
            mine = secrets.compare_digest(asked.get("state", [""])[0].encode(), state.encode())
            good = mine and "code" in asked
            text = "Signed in. You can close this page." if good else "Not signed in." if mine else "Nothing here."
            body = PAGE.format(text).encode()
            try:
                client.sendall(b"HTTP/1.1 %s\r\nContent-Type: text/html\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"
                               % (b"200 OK" if mine else b"404 Not Found", len(body)) + body)
            except OSError:
                pass
            if good:
                return asked["code"][0]
            if mine:
                raise Failed("the sign-in was declined")
    raise Failed("nobody approved the sign-in in time")


def sign_in():
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(16)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    server, port = listen()
    with server:
        back = f"http://localhost:{port}"
        desk.show(f"{SITE}/oauth/authorize?" + urllib.parse.urlencode({
            "client_id": CLIENT, "response_type": "code", "scope": SCOPES, "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256", "redirect_uri": back}, quote_via=urllib.parse.quote))
        print("Approve the sign-in in your browser (the page names Path of Building)", flush=True)
        code = answer_of(server, state)
    keep(call(f"{SITE}/oauth/token", {"client_id": CLIENT, "grant_type": "authorization_code", "code": code,
                                      "redirect_uri": back, "scope": SCOPES, "code_verifier": verifier}))
    print("signed in", flush=True)


def ask(path):
    if (wait := load().get("blocked", 0) - time.time()) > 0:
        raise Failed(f"pathofexile.com asks to wait {wait:.0f} s")
    try:
        return call(API + path, token=token())
    except SignIn:
        if not signed_in():
            raise
        save({**load(), "until": 0})  # refused before its time: renew it once
        return call(API + path, token=token())


def build_of(answer):
    """Path of Building's file for a downloaded character."""
    run = desk.run_lua("import_char.lua", json.dumps(answer), timeout=90)
    if run.returncode or "<PathOfBuilding2>" not in run.stdout[:200]:
        raise Failed(f"Path of Building could not import the character: {run.stderr.strip()[-200:]}")
    return run.stdout


def class_names():
    """{the API's and the planner's "Warrior1": "Titan"}"""
    trees = sorted((ROOT / "pob/src/TreeData").glob("[0-9]*/tree.lua"))
    return dict(re.findall(r'internalId="(\w+)",\s*name="([^"]+)"', trees[-1].read_text())) if trees else {}


def characters():
    """[{name, class, level, league}] of the account, highest level first; kept for the list in Kami PoE2 Overlay."""
    import shop_price as sp
    names = class_names()
    out = [{"name": c["name"], "class": names.get(c["class"], c["class"]), "level": c["level"], "league": c.get("league") or ""}
           for c in ask("/character/poe2")["characters"]]
    out.sort(key=lambda c: -c["level"])
    sp.save(CHARACTERS, out)
    return out


def get(name=None):
    """Download a character (the chosen one, or the one being played); save it when something about it changed."""
    import game_state
    import shop_price as sp
    import upgrade
    name = name or sp.load(upgrade.CHOSEN, "") or game_state.GameState().poll()["character"]
    if not name:
        raise Failed("which character? Choose one from the list")
    char = ask("/character/poe2/" + urllib.parse.quote(name))["character"]
    parts = {k: char.get(k) for k in ("class", "level", "equipment", "skills", "jewels", "passives")}
    print_of = hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()
    target = upgrade.own_file(name)
    done = load().get("done", {})
    save({**load(), "checked": time.time()})
    if done.get(name) == print_of and target.exists():
        print(f"{name}, level {char['level']}: nothing has changed")
        return
    text = build_of({"character": char})
    target.parent.mkdir(parents=True, exist_ok=True)  # Path of Building need not be installed
    tmp = target.with_suffix(".tmp")
    tmp.write_text(text)
    desk.replace(tmp, target)
    save({**load(), "done": {**done, name: print_of}})
    print(f"{name}, level {char['level']}: gear, gems and passives are up to date")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if cmd == "sign-in":
            sign_in()
        elif cmd == "sync":
            try:
                characters()
            except SignIn:
                sign_in()
                characters()
            get()
        elif cmd == "get":
            get(sys.argv[sys.argv.index("--name") + 1] if "--name" in sys.argv else None)
        elif cmd == "list":
            for c in characters():
                print(f"{c['name']}: {c['class']}, level {c['level']}, {c['league']}")
        elif cmd == "forget":
            forget()
            CHARACTERS.unlink(missing_ok=True)
            print("signed out on this PC")
        else:
            sys.exit(__doc__)
    except SignIn as e:
        print(f"Sign in first: {e}")
        sys.exit(2)
    except Failed as e:
        print(f"Failed: {e}")
        sys.exit(3)


if __name__ == "__main__":
    main()
