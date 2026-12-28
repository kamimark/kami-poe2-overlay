#!/usr/bin/env python3
"""Kami PoE2 Overlay: one window for everything. While it is open it runs tools/inv_scan.py (the pad combos:
left trigger + R3 scans the open stash folder, right trigger + R3 pastes the vendor search); closing the window stops it
(inv_scan.py also dies with this process if it is killed: PR_SET_PDEATHSIG). Below the pad status: Ange's shop
pricing (tools/shop_ui.py) and the build trade search (tools/trade_search.py). One instance at a time.
Changed files are picked up while it runs: planner files by the trade search itself, code and data by reload() below. Only a
change of this file needs a restart.
Recalibrate forgets the saved inventory grid (items/grid.json); the next scan computes it afresh.
Launcher: ~/.local/share/applications/poe2-pad-tools.desktop. Log: ~/.cache/poe2-build/inv_scan.log.
  python3 tools/pad_tools.py      # system python with Tk; inv_scan.py runs in .venv
"""
import ast, importlib, os, signal, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRID = ROOT / "items" / "grid.json"  # inv_scan.py's saved inventory grid; without it the next scan recalibrates
sys.path.insert(0, str(Path(__file__).resolve().parent))
import desk  # noqa: E402
import shop_ui  # noqa: E402
import trade_search  # noqa: E402


LOG = desk.CACHE / "inv_scan.log"
TOOLS = ROOT / "tools"
DATA = [*(ROOT / "data" / "trade").glob("*.json"), *(ROOT / "items").glob("*_*.json")]
# what each part of the window is made of; modules in the order to reload them
SHARED = ["game_state", "trade_search", "item_review", "shop_price", "poe_account", "upgrade", "advice", "gems", "shop_ui"]
PAD = ["inv_scan", "item_review", "vendor_search"]


def stamps(names):
    return {f: f.stat().st_mtime_ns for f in [*(TOOLS / f"{n}.py" for n in names), *DATA] if f.exists()}


def readable(files):
    """No half-saved file among them."""
    try:
        for f in files:
            if f.suffix == ".py":
                ast.parse(f.read_text())
        return all(time.time() - f.stat().st_mtime > 2 for f in files)
    except (OSError, SyntaxError, ValueError):
        return False


def others():
    """Running inv_scan.py processes (a second copy would act on every combo twice)."""
    if desk.WINDOWS:  # there it ends with this window for sure
        return []
    out = subprocess.run(["pgrep", "-f", "tools/inv_scan.py"], capture_output=True, text=True).stdout.split()
    def python(pid):
        try:
            return Path(f"/proc/{pid}/comm").read_text().startswith("python")
        except OSError:
            return False
    return [int(p) for p in out if python(p)]


def last_line():
    try:
        with open(LOG, "rb") as f:
            f.seek(max(0, f.seek(0, 2) - 2000))
            lines = [l for l in f.read().decode(errors="replace").splitlines() if l.strip()]
        return lines[-1] if lines else ""
    except OSError:
        return ""


def main():
    desk.CACHE.mkdir(parents=True, exist_ok=True)
    if not sys.stdout:  # started without a console on Windows
        sys.stdout = sys.stderr = open(desk.CACHE / "start.log", "w", buffering=1)
    lock = desk.alone("poe2-pad-tools")
    if not lock:
        print("Kami PoE2 Overlay is already open", file=sys.stderr)
        return

    import tkinter as tk
    from tkinter import ttk
    root = tk.Tk(className="poe2-pad-tools")
    root.title(desk.TITLE)
    root.geometry("1100x640")
    state = {"proc": None, "log": None}
    pad_v, log_v = tk.StringVar(), tk.StringVar()

    bar = ttk.Frame(root, padding=(8, 8, 8, 0))
    bar.pack(fill="x")
    ttk.Label(bar, textvariable=pad_v, font=("Sans", 10, "bold")).pack(side="left")
    ttk.Button(bar, text="Log", command=lambda: desk.show(LOG)).pack(side="right")
    ttk.Button(bar, text="Recalibrate", command=lambda: recalibrate()).pack(side="right")
    ttk.Button(bar, text="Restart pad", command=lambda: (stop(), start())).pack(side="right", padx=6)
    ttk.Label(root, textvariable=log_v, foreground="#555", padding=(8, 0)).pack(fill="x")
    ttk.Separator(root).pack(fill="x", pady=6)
    book = ttk.Notebook(root)
    book.pack(fill="both", expand=True)
    shop_tab, trade_tab = ttk.Frame(book), ttk.Frame(book)
    book.add(shop_tab, text="Ange's shop")
    book.add(trade_tab, text="Build trade search")
    ui = {"choices": trade_search.panel(trade_tab), "shop": shop_ui.Panel(root, shop_tab)}
    loaded = {"ui": stamps(SHARED), "pad": stamps(PAD)}

    def start():
        busy = others()
        if busy:
            pad_v.set(f"Pad not hooked: inv_scan.py already runs (pid {', '.join(map(str, busy))})")
            return
        LOG.parent.mkdir(parents=True, exist_ok=True)
        state["log"] = open(LOG, "a")
        state["proc"] = desk.child([desk.FULL, "-u", ROOT / "tools" / "inv_scan.py"], stdout=state["log"], stderr=subprocess.STDOUT,
                                   env={**os.environ, "POE2_PAD_TOOLS": str(os.getpid())})
        pad_v.set("In the game: press the buttons over the stash, the shop and the inventory (pad: L2 + R3 the open folder, R2 + R3 vendor search)")

    def stop():
        proc = state["proc"]
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
        state["proc"] = None
        if state["log"]:
            state["log"].close()
            state["log"] = None

    def recalibrate():
        GRID.unlink(missing_ok=True)
        with open(LOG, "a") as f:
            f.write("calibration cleared: the next scan (inventory open) finds the grid again\n")
        log_v.set(last_line()[:160])

    def watch():
        proc = state["proc"]
        if proc and proc.poll() is not None:
            code = proc.returncode
            stop()
            pad_v.set(f"Pad tools stopped (exit {code}): Restart pad, or see the log")
        log_v.set(last_line()[:160])
        root.after(1500, watch)

    def reload():
        """Changed code or data: rebuild the tabs in place, keeping the choices, and restart the pad process. Never while a
        run holds the mouse, never on a half-saved file; the window itself stays, so the game keeps the focus."""
        root.after(2000, reload)
        for part, names in (("ui", SHARED), ("pad", PAD)):
            now = stamps(names)
            changed = [f for f in now if now[f] != loaded[part].get(f)]
            if not changed or not readable(changed) or not ui["shop"].idle():
                continue
            loaded[part] = now
            if part == "pad":
                if state["proc"]:
                    stop()
                    start()
                continue
            try:
                for n in names:
                    if n in sys.modules:
                        importlib.reload(sys.modules[n])
            except Exception as e:  # the old tabs go on; the next save tries again
                print(f"reload failed: {e!r}", file=sys.stderr, flush=True)
                continue
            keep = ui["choices"]()
            ui["shop"].retire()
            for tab in (shop_tab, trade_tab):
                for w in tab.winfo_children():
                    w.destroy()
            ui["choices"] = trade_search.panel(trade_tab, keep)
            ui["shop"] = shop_ui.Panel(root, shop_tab)
            print("reloaded:", ", ".join(f.name for f in changed), flush=True)

    def close(*_):
        ui["shop"].close()
        stop()
        root.destroy()

    asked = {"at": time.time()}  # left trigger + R3: tools/inv_scan.py touches desk.ASK

    def pad_asks():
        try:
            at = desk.ASK.stat().st_mtime
        except OSError:
            at = 0
        if at > asked["at"]:
            asked["at"] = at
            ui["shop"].pad_scan()
        root.after(100, pad_asks)

    root.protocol("WM_DELETE_WINDOW", close)
    signal.signal(signal.SIGTERM, lambda *_: root.after(0, close))
    signal.signal(signal.SIGINT, lambda *_: root.after(0, close))
    start()
    watch()
    root.after(2000, reload)
    pad_asks()
    root.mainloop()
    stop()


if __name__ == "__main__":
    main()
