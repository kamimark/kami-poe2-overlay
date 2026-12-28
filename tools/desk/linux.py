"""desk.game on Linux: KDE Plasma (KWin's screenshots and scripts, uinput) with the game in gamescope."""
import os, select, subprocess, tempfile, threading, time
from pathlib import Path

import numpy as np

GAME = "gamescope"


# ---------- pictures ----------

SOURCE = Path(__file__).resolve().with_name("grab.c")
BINARY = Path.home() / ".cache" / "poe2-build" / "poe2-grab"
DESKTOP = Path.home() / ".local/share/applications/poe2-grab.desktop"  # KWin's permission for the screenshot interface


def setup():
    if not BINARY.exists() or BINARY.stat().st_mtime < SOURCE.stat().st_mtime:
        BINARY.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["gcc", "-O2", "-o", str(BINARY), str(SOURCE), "-lsystemd"], check=True)
    text = (f"[Desktop Entry]\nType=Application\nName=Kami PoE2 Overlay screenshots\nExec={BINARY}\nNoDisplay=true\n"
            "X-KDE-DBUS-Restricted-Interfaces=org.kde.KWin.ScreenShot2\n")
    if not DESKTOP.exists() or DESKTOP.read_text() != text:
        DESKTOP.write_text(text)
        subprocess.run(["kbuildsycoca6"], capture_output=True)


def window(ident):
    """RGB array (h, w, 3) of the window with this KWin internalId, without what lies over it. Raises on any failure."""
    return _run(ident)


def area(x, y, w, h):
    """RGB array of a part of the screen as it is seen, overlays and all."""
    return _run(x, y, w, h)


def desktop(path):
    """The whole desktop as a PNG file."""
    from PIL import Image
    from Xlib import display
    d = display.Display()
    size = d.screen().root.get_geometry()  # Xwayland's root follows the desktop size
    d.close()
    Image.fromarray(np.ascontiguousarray(area(0, 0, size.width, size.height))).save(path, compress_level=1)


def _run(*args):
    out = subprocess.run([str(BINARY), *map(str, args)], capture_output=True, timeout=5)
    if out.returncode:
        raise RuntimeError(f"poe2-grab: {out.returncode} {out.stderr.decode(errors='replace').strip()}")
    head, _, data = out.stdout.partition(b"\n")
    width, height, stride, form = map(int, head.split())
    bgr, rgb = slice(2, None, -1), slice(0, 3)  # slices: no copy of the whole picture
    channels = {4: bgr, 5: bgr, 6: bgr,                   # QImage RGB32, ARGB32: BGRA in memory
                16: rgb, 17: rgb, 18: rgb}.get(form)      # RGBX8888, RGBA8888
    if not channels:
        raise RuntimeError(f"poe2-grab: unexpected pixel format {form}")
    return np.frombuffer(data, np.uint8).reshape(height, stride)[:, :width * 4].reshape(height, width, 4)[..., channels]


def covered(ident, box, picture):
    """Does another window lie over the game there? (The game's own picture does not show it.)"""
    try:
        seen = area(*box).astype(np.int16)
    except Exception:
        return False
    return np.abs(seen - picture).mean() > 12


# ---------- the game's window ----------

ACTIVE_JS = ("const a = workspace.activeWindow; print('%s|' + (a ? a.resourceClass : '')"
             " + '|' + workspace.cursorPos.x + ',' + workspace.cursorPos.y);"
             "for (const w of workspace.windowList()) if (w.resourceClass == 'gamescope') {"
             " const g = w.clientGeometry; print('%s|' + [g.x, g.y, g.width, g.height] + '|' + w.internalId); }")


def kwin(js, name="poe2shop"):
    f = Path(tempfile.gettempdir()) / f"{name}.js"
    f.write_text(js)
    q = ["qdbus6", "org.kde.KWin", "/Scripting"]
    subprocess.run(q + ["org.kde.kwin.Scripting.unloadScript", name], capture_output=True)
    sid = subprocess.run(q + ["org.kde.kwin.Scripting.loadScript", str(f), name], capture_output=True,
                         text=True).stdout.strip()
    subprocess.run(["qdbus6", "org.kde.KWin", f"/Scripting/Script{sid}", "org.kde.kwin.Script.run"],
                   capture_output=True)
    subprocess.run(q + ["org.kde.kwin.Scripting.unloadScript", name], capture_output=True)


def window_state():
    """(class of the active window, the game's picture area [x, y, w, h] or None, KWin's id of its window, cursor)."""
    tag = f"POE2SHOP{time.monotonic_ns()}"
    kwin(ACTIVE_JS % (tag + "A", tag + "G"))
    for _ in range(20):
        out = subprocess.run(["journalctl", "--user", "--since", "-10s", "-o", "cat"], capture_output=True,
                             text=True).stdout.splitlines()
        active = [l.split("|", 1)[1] for l in out if l.startswith(tag + "A|")]
        geom = [l.split("|", 1)[1] for l in out if l.startswith(tag + "G|")]
        if active:
            box, ident = None, None
            if geom:
                box, ident = geom[-1].split("|")
                box = [round(float(v)) for v in box.split(",")]
            name, pos = active[0].split("|")
            cursor = tuple(float(v) for v in pos.split(","))
            return name or "none", box, ident, cursor
        time.sleep(0.05)
    return "unknown", None, None, (0, 0)


FOCUS_JS = """
for (const w of workspace.windowList()) {
    if (w.resourceClass == 'gamescope') { workspace.activeWindow = w; break; }
}
"""


def focus():
    """Give the game keyboard focus through a KWin script (a click could pick up an item). The pad works without
    focus, but the copy keys go to the focused window."""
    kwin(FOCUS_JS, "poe2focus")
    time.sleep(0.1)


def game_display():
    """The X display the game draws on: gamescope runs it on its own nested X server, whose clipboard it does not
    pass to the desktop. Other programs may run in a gamescope of their own: only the game's processes count."""
    host = os.environ.get("DISPLAY", ":0")
    found = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().lower()
            if b"pathofexile" not in cmd:
                continue
            env = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        except OSError:
            continue
        for e in env:
            if e.startswith(b"DISPLAY="):
                found.append(e[8:].decode())
    return next((d for d in found if d != host), host)


def running():
    """Is the game itself up, not just its window?"""
    return game_display() != os.environ.get("DISPLAY", ":0")


def identity():
    """(game process id, window x, y, width, height): the grid is recalibrated when any of these changes (game
    restart, window moved or resized). A resolution change inside the game needs the restart or a failed scan."""
    pid = 0
    for p in os.listdir("/proc"):
        if p.isdigit():
            try:
                if b"pathofexile" in Path(f"/proc/{p}/cmdline").read_bytes().lower():
                    pid = int(p) if not pid else min(pid, int(p))
            except OSError:
                pass
    return [pid] + (window_state()[1] or [])


def render_size():
    """The game's render resolution: the size of gamescope's nested X screen."""
    from Xlib import display as xdisplay
    d = xdisplay.Display(game_display())
    scr = d.screen()
    w, h = scr.width_in_pixels, scr.height_in_pixels
    d.close()
    return w, h


# ---------- mouse and keys ----------

def input_problem():
    """Why no virtual mouse and keyboard can be made right now, in words for the user, or "". """
    try:
        os.close(os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK))
        return ""
    except OSError as e:
        if not Path("/usr/lib/modules", os.uname().release).exists():
            return ("The system was updated and is waiting for a restart: until then the virtual mouse driver (uinput) "
                    "can't load. Restart the PC")
        return f"No virtual mouse: /dev/uinput can't be opened ({e.strerror}). Try: sudo modprobe uinput"


def virtual(events, name):
    """A virtual input device, at once. evdev waits 2 s for each one to become readable, which it never does here (no
    input permission) and nobody needs."""
    import evdev

    class Device(evdev.UInput):
        def _find_device(self, fd):
            return None
    return Device(events, name=name)


def settle(*devices, timeout=2.0):
    """Wait until KWin listens to the new devices: what is sent earlier is lost."""
    from evdev import _uinput
    try:
        want = {n for d in devices for n in os.listdir(f"/sys/devices/virtual/input/{_uinput.get_sysname(d.fd)}")
                if n.startswith("event")}
    except OSError:
        want = {"?"}
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        seen = subprocess.run(["qdbus6", "org.kde.KWin", "/org/kde/KWin/InputDevice",
                               "org.kde.KWin.InputDeviceManager.devicesSysNames"], capture_output=True, text=True).stdout
        if want <= set(seen.split()):
            break
        time.sleep(0.02)
    time.sleep(0.1)


class Hands:
    """A virtual absolute mouse and a keyboard (uinput). KWin maps the absolute mouse onto the whole screen."""

    def __init__(self):
        from Xlib import display as xdisplay
        from evdev import ecodes as E, AbsInfo
        self.root = xdisplay.Display().screen().root  # Xwayland's root follows the desktop size
        size = self.root.get_geometry()
        self.E, self.width = E, size.width
        self.buttons = {"left": E.BTN_LEFT, "right": E.BTN_RIGHT}
        self.codes = {"ctrl": E.KEY_LEFTCTRL, "alt": E.KEY_LEFTALT, **{k: getattr(E, f"KEY_{k.upper()}") for k in (
            "a", "c", "f", "i", "v", "tab", "up", "down", "enter", "esc", *map(str, range(10)))}}
        self.mouse = virtual({
            E.EV_KEY: [E.BTN_LEFT, E.BTN_RIGHT, E.BTN_MIDDLE],
            E.EV_ABS: [(E.ABS_X, AbsInfo(0, 0, size.width - 1, 0, 0, 0)), (E.ABS_Y, AbsInfo(0, 0, size.height - 1, 0, 0, 0))],
        }, name="poe2-inv-scan-mouse")
        self.kbd = virtual({E.EV_KEY: list(self.codes.values())}, name="poe2-inv-scan-keys")
        self.rel = virtual({E.EV_KEY: [E.BTN_LEFT], E.EV_REL: [E.REL_X, E.REL_Y]}, name="poe2-inv-scan-nudge")
        settle(self.mouse, self.kbd, self.rel)

    def nudge(self):
        """Free the pointer. In controller mode the game hides and locks it when it gets the focus with the pointer over it
        (a click on our own button there); move() then does nothing. A little plain mouse movement ends that."""
        for step in (3, 3, 3, -3, -3, -3):
            self.shift(step, 0)
        time.sleep(0.3)

    def shift(self, dx, dy):
        """Move the mouse by that much, as a hand does."""
        E = self.E
        self.rel.write(E.EV_REL, E.REL_X, dx)
        if dy:
            self.rel.write(E.EV_REL, E.REL_Y, dy)
        self.rel.syn()
        time.sleep(0.02)

    def move(self, x, y):
        """The device spans the whole desktop, whose width changes when a monitor drops out (this PC's HDMI one does,
        for a second at a time): scale to what it is right now. Holds for screens left of the one that goes."""
        E = self.E
        x = min(self.width - 1, x * self.width / self.root.get_geometry().width)
        self.mouse.write(E.EV_ABS, E.ABS_X, int(round(x)))
        self.mouse.write(E.EV_ABS, E.ABS_Y, int(y))
        self.mouse.syn()

    def click(self, button="left"):
        for v in (1, 0):
            self.mouse.write(self.E.EV_KEY, self.buttons[button], v)
            self.mouse.syn()
            time.sleep(0.06)

    def press(self, *keys, hold=0.05, gap=0.02):
        """Press keys together, by name."""
        for order, v in ((keys, 1), (reversed(keys), 0)):
            for k in order:
                self.kbd.write(self.E.EV_KEY, self.codes[k], v)
                self.kbd.syn()
                time.sleep(gap)
            if v:
                time.sleep(hold)

    def copy(self):
        self.press("ctrl", "alt", "c", hold=0.015, gap=0.005)


# ---------- clipboard ----------

class Clip:
    """Reads the game display's CLIPBOARD. (Taking ownership to spot a fresh copy made Wine miss every second copy:
    the scan compares the text instead.)"""

    def __init__(self, display=None):
        self.connect(display)

    def connect(self, display=None):
        """(Re)connect to the game's display: a game restart brings a new gamescope and closes the old one."""
        from Xlib import X, display as xdisplay
        self.X = X
        self.d = xdisplay.Display(display or game_display())
        root = self.d.screen().root
        self.w = root.create_window(0, 0, 1, 1, 0, self.d.screen().root_depth)
        self.CLIP = self.d.intern_atom("CLIPBOARD")
        self.UTF8 = self.d.intern_atom("UTF8_STRING")
        self.PROP = self.d.intern_atom("POE2_INV_SCAN")
        self.sets, self.tells = 0, False
        try:  # only listens: be told of every copy, also of one with the same text as the last
            from Xlib.ext import xfixes
            self.d.xfixes_query_version()
            self.d.xfixes_select_selection_input(self.w, self.CLIP, xfixes.XFixesSetSelectionOwnerNotifyMask)
            self.d.sync()
            self.event = self.d.extension_event.SetSelectionOwnerNotify
        except Exception as e:
            print(f"no news of copies ({type(e).__name__})", flush=True)
            self.event = None

    def copies(self):
        """How many copies the game has made since this began (as far as it tells: see `tells`)."""
        while self.d.pending_events():
            self.count(self.d.next_event())
        return self.sets

    def count(self, ev):
        if self.event is not None and (ev.type, getattr(ev, "sub_code", None)) == tuple(self.event):
            self.sets += 1
            self.tells = True

    def read(self, timeout=0.5):
        try:
            return self._read(timeout)
        except Exception as e:  # connection closed (game restarted) or display gone
            print(f"game display lost ({type(e).__name__}), reconnecting", flush=True)
            self.connect()
            return self._read(timeout)

    def _read(self, timeout):
        X = self.X
        self.w.convert_selection(self.CLIP, self.UTF8, self.PROP, X.CurrentTime)
        self.d.flush()
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            while self.d.pending_events():
                ev = self.d.next_event()
                self.count(ev)
                if ev.type == X.SelectionNotify:
                    if ev.property == X.NONE:
                        return ""
                    p = self.w.get_full_property(self.PROP, X.AnyPropertyType)
                    return bytes(p.value).decode("utf-8", "replace") if p else ""
            time.sleep(0.005)
        return ""


def offer(text, seconds=3.0):
    """Serve `text` as the CLIPBOARD of the game's display (gamescope's nested server) and answer Wine's paste request, for
    `seconds` in a thread; returns the thread."""
    from Xlib import X, Xatom, display as xdisplay
    from Xlib.protocol import event

    d = xdisplay.Display(game_display())
    w = d.screen().root.create_window(0, 0, 1, 1, 0, d.screen().root_depth)
    CLIP, TARGETS, UTF8, TEXT = (d.intern_atom(n) for n in ("CLIPBOARD", "TARGETS", "UTF8_STRING", "TEXT"))
    data = text.encode("utf-8")
    w.set_selection_owner(CLIP, X.CurrentTime)
    d.sync()

    def serve():
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            while d.pending_events():
                ev = d.next_event()
                if ev.type == X.SelectionClear:
                    return
                if ev.type != X.SelectionRequest:
                    continue
                prop = ev.property or ev.target
                if ev.target == TARGETS:
                    ev.requestor.change_property(prop, Xatom.ATOM, 32, [TARGETS, UTF8, Xatom.STRING, TEXT])
                elif ev.target in (UTF8, Xatom.STRING, TEXT):
                    ev.requestor.change_property(prop, ev.target, 8, data)
                else:
                    prop = X.NONE
                ev.requestor.send_event(event.SelectionNotify(time=ev.time, requestor=ev.requestor,
                                                              selection=ev.selection, target=ev.target,
                                                              property=prop), event_mask=0)
                d.flush()
            time.sleep(0.005)
        d.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    return t


# ---------- Esc ----------

# KDE remembers a shortcut's key after its script is gone: unregister it too, or the key could stay taken
FORGET = ["qdbus6", "org.kde.kglobalaccel", "/kglobalaccel", "org.kde.KGlobalAccel.unregister", "kwin"]
KWIN = ["qdbus6", "org.kde.KWin", "/Scripting"]


class EscStop:
    """Esc as an emergency stop while a tool drives the mouse and keyboard. The keyboard itself is not readable (no input
    permission), so KWin grabs the key: a small KWin script holds a global shortcut and prints to the journal, which a thread
    follows. The key is taken from every program meanwhile, so it is held only between arm() and disarm(); a guard process gives
    it back even if this one is killed.
    with EscStop(callback): ...   callback runs once, in another thread, when Esc is pressed."""

    def __init__(self, callback, key="Esc"):
        self.callback, self.key = callback, key
        self.name = f"poe2-esc-{os.getpid()}-{id(self):x}"
        self.follow = self.guard = None
        self.armed = False

    def arm(self):
        if self.armed:
            return self
        js = Path(tempfile.gettempdir()) / f"{self.name}.js"
        js.write_text(f"registerShortcut('{self.name}', 'Kami PoE2 Overlay: stop', '{self.key}', "
                      f"function() {{ print('{self.name}|stop'); }});")
        self.follow = subprocess.Popen(["journalctl", "--user", "-f", "-n", "0", "-o", "cat"], text=True,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        threading.Thread(target=self._listen, args=(self.follow,), daemon=True).start()
        unload = " ".join([*KWIN, "org.kde.kwin.Scripting.unloadScript", self.name]) + "; " + " ".join([*FORGET, self.name])
        self.guard = subprocess.Popen(
            ["sh", "-c", f"while kill -0 {os.getpid()} 2>/dev/null; do sleep 0.5; done; {unload}; "
                         f"kill {self.follow.pid}"],
            start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sid = subprocess.run([*KWIN, "org.kde.kwin.Scripting.loadScript", str(js), self.name], capture_output=True,
                             text=True).stdout.strip()
        subprocess.run([KWIN[0], KWIN[1], f"/Scripting/Script{sid}", "org.kde.kwin.Script.run"], capture_output=True)
        js.unlink(missing_ok=True)
        self.armed = True
        return self

    def _listen(self, follow):
        for line in follow.stdout:
            if line.strip() == f"{self.name}|stop":
                self.callback()
                return

    def disarm(self):
        """Give the key back."""
        if not self.armed:
            return
        self.armed = False
        subprocess.run([*KWIN, "org.kde.kwin.Scripting.unloadScript", self.name], capture_output=True)
        subprocess.run([*FORGET, self.name], capture_output=True)
        for proc in (self.guard, self.follow):
            proc.terminate()
            proc.wait()

    __enter__ = arm

    def __exit__(self, *_):
        self.disarm()


# ---------- drawing over the game ----------

class Pane:
    """An unmanaged X window that clicks go through. It stays for good and only changes shape and picture: KWin fades
    every window that opens or closes. clicks: it takes them, but never the focus (KWin leaves unmanaged windows alone)."""

    def __init__(self, colour=0, clicks=False):
        from Xlib import X, display
        from Xlib.ext import shape
        self.X, self.shape, self.d = X, shape, display.Display()
        screen = self.d.screen()
        self.depth = screen.root_depth
        self.win = screen.root.create_window(0, 0, 8, 8, 0, self.depth, X.InputOutput, X.CopyFromParent,
                                             override_redirect=True, background_pixel=colour)
        self.gc = self.win.create_gc()
        self.win.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted, 0, 0, [(0, 0, 2000, 200)] if clicks else [])
        if clicks:
            font = self.d.open_font("cursor")
            self.win.change_attributes(event_mask=X.ButtonPressMask,
                                       cursor=font.create_glyph_cursor(font, 68, 69, (65535,) * 3, (0, 0, 0)))
        self.clear()
        self.win.map()
        self.d.sync()

    def paint(self, x, y, img=None, rects=None, size=None):
        """Show a picture (or the plain colour) at x, y; only the given rectangles (x, y, w, h) of it."""
        w, h = img.size if img else size
        if img:
            pix = self.win.create_pixmap(w, h, self.depth)
            pix.put_pil_image(self.gc, 0, 0, img)
            self.win.change_attributes(background_pixmap=pix)  # the server repaints it by itself
            pix.free()
        self.win.configure(x=int(x), y=int(y), width=w, height=h, stack_mode=self.X.Above)
        self.win.clear_area()
        self.win.shape_rectangles(self.shape.SO.Set, self.shape.SK.Bounding, self.X.Unsorted, 0, 0, rects or [(0, 0, w, h)])
        self.d.sync()

    def clear(self):
        self.win.shape_rectangles(self.shape.SO.Set, self.shape.SK.Bounding, self.X.Unsorted, 0, 0, [])
        self.d.sync()

    def pressed(self):
        """Was it clicked since the last call?"""
        hit = False
        while self.d.pending_events():
            e = self.d.next_event()
            hit |= e.type == self.X.ButtonPress and e.detail == 1
        return hit


def wait_press(panes, seconds):
    """Wait that long, or until something happens to one of the panes."""
    select.select([p.d for p in panes], [], [], seconds)


# ---------- gamepad ----------

def watch_pad(combo, clear, button="BTN_THUMBR", name=None, held=128):
    """Read the pad for good, across disconnects (sleep, Bluetooth drop, battery): combo("left" or "right") when the button is
    pressed with that trigger past half-way, clear() for the buttons that close the inventory."""
    import evdev
    from evdev import ecodes as E
    import item_review as ir
    code, closing, waiting = E.ecodes[button], {E.BTN_EAST, E.BTN_START, E.BTN_SELECT}, False

    def read(pad):
        triggers = {E.ABS_BRAKE: 0, E.ABS_GAS: 0}  # left, right: 0-255
        for ev in pad.read_loop():
            if ev.type == E.EV_ABS and ev.code in triggers:
                triggers[ev.code] = ev.value
            elif ev.type == E.EV_KEY and ev.value == 1:
                if ev.code in closing:
                    clear()
                if ev.code == code and max(triggers.values()) > held:  # alone it is the game's Inspect
                    combo("left" if triggers[E.ABS_BRAKE] > held else "right")
    while True:
        pad = ir.find_pad(evdev, name)
        if pad is None:
            if not waiting:
                print("waiting for the gamepad…", flush=True)
                waiting = True
            time.sleep(2)
            continue
        waiting = False
        print(f"pad: {pad.name} ({pad.path})", flush=True)
        try:
            read(pad)
        except OSError as e:
            print(f"pad lost ({e}); looking for it again", flush=True)
        try:
            pad.close()
        except OSError:
            pass
        time.sleep(1)
