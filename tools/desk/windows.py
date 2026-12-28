"""desk.game on Windows 10 (2004) and 11: the game in a window or "windowed fullscreen", through the Windows API alone."""
import ctypes, threading, time
from ctypes import wintypes as W

import numpy as np

from . import WINDOWS

GAME = "game"
TITLE, CLASS = "Path of Exile 2", "POEWindowClass"
assert WINDOWS

user, gdi, kernel = (ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "gdi32", "kernel32"))
LRESULT, PTR = ctypes.c_ssize_t, ctypes.c_size_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, W.WPARAM, W.LPARAM)


class MouseInput(ctypes.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("data", W.DWORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", PTR)]


class KeyInput(ctypes.Structure):
    _fields_ = [("key", W.WORD), ("scan", W.WORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", PTR)]


class Input(ctypes.Structure):
    class Either(ctypes.Union):
        _fields_ = [("mouse", MouseInput), ("key", KeyInput)]
    _anonymous_ = ("either",)
    _fields_ = [("kind", W.DWORD), ("either", Either)]


class WindowClass(ctypes.Structure):
    _fields_ = [("style", W.UINT), ("proc", WNDPROC), ("extra", ctypes.c_int), ("window_extra", ctypes.c_int), ("instance", W.HINSTANCE),
                ("icon", W.HANDLE), ("cursor", W.HANDLE), ("brush", W.HANDLE), ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]


class BitmapInfo(ctypes.Structure):
    _fields_ = [("size", W.DWORD), ("width", W.LONG), ("height", W.LONG), ("planes", W.WORD), ("bits", W.WORD), ("compression", W.DWORD),
                ("bytes", W.DWORD), ("xppm", W.LONG), ("yppm", W.LONG), ("used", W.DWORD), ("important", W.DWORD), ("colours", W.DWORD * 3)]


class Blend(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]


def _declare(lib, **functions):
    for name, (result, *args) in functions.items():
        f = getattr(lib, name)
        f.restype, f.argtypes = result, args


_declare(user, GetForegroundWindow=(W.HWND,), GetClassNameW=(ctypes.c_int, W.HWND, W.LPWSTR, ctypes.c_int),
         GetWindowTextW=(ctypes.c_int, W.HWND, W.LPWSTR, ctypes.c_int), FindWindowExW=(W.HWND, W.HWND, W.HWND, W.LPCWSTR, W.LPCWSTR),
         IsWindowVisible=(W.BOOL, W.HWND), IsIconic=(W.BOOL, W.HWND), GetClientRect=(W.BOOL, W.HWND, W.LPRECT),
         ClientToScreen=(W.BOOL, W.HWND, W.LPPOINT), GetCursorPos=(W.BOOL, W.LPPOINT), SetCursorPos=(W.BOOL, ctypes.c_int, ctypes.c_int),
         GetDC=(W.HDC, W.HWND), ReleaseDC=(ctypes.c_int, W.HWND, W.HDC), WindowFromPoint=(W.HWND, W.POINT),
         GetAncestor=(W.HWND, W.HWND, W.UINT), SetForegroundWindow=(W.BOOL, W.HWND), ShowWindow=(W.BOOL, W.HWND, ctypes.c_int),
         GetWindowThreadProcessId=(W.DWORD, W.HWND, W.LPDWORD), AttachThreadInput=(W.BOOL, W.DWORD, W.DWORD, W.BOOL),
         SendInput=(W.UINT, W.UINT, ctypes.POINTER(Input), ctypes.c_int), GetSystemMetrics=(ctypes.c_int, ctypes.c_int),
         MapVirtualKeyW=(W.UINT, W.UINT, W.UINT), OpenClipboard=(W.BOOL, W.HWND), CloseClipboard=(W.BOOL,), EmptyClipboard=(W.BOOL,),
         GetClipboardData=(W.HANDLE, W.UINT), SetClipboardData=(W.HANDLE, W.UINT, W.HANDLE), GetClipboardSequenceNumber=(W.DWORD,),
         IsClipboardFormatAvailable=(W.BOOL, W.UINT), SetWindowsHookExW=(W.HANDLE, ctypes.c_int, HOOKPROC, W.HINSTANCE, W.DWORD),
         UnhookWindowsHookEx=(W.BOOL, W.HANDLE), CallNextHookEx=(LRESULT, W.HANDLE, ctypes.c_int, W.WPARAM, W.LPARAM), GetMessageW=(W.BOOL, W.LPMSG, W.HWND, W.UINT, W.UINT),
         PeekMessageW=(W.BOOL, W.LPMSG, W.HWND, W.UINT, W.UINT, W.UINT), DispatchMessageW=(LRESULT, W.LPMSG),
         PostThreadMessageW=(W.BOOL, W.DWORD, W.UINT, W.WPARAM, W.LPARAM), DefWindowProcW=(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM),
         RegisterClassW=(W.ATOM, ctypes.POINTER(WindowClass)), LoadCursorW=(W.HANDLE, W.HINSTANCE, PTR),
         CreateWindowExW=(W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, *(ctypes.c_int,) * 4, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID),
         UpdateLayeredWindow=(W.BOOL, W.HWND, W.HDC, W.LPPOINT, W.LPSIZE, W.HDC, W.LPPOINT, W.DWORD, ctypes.POINTER(Blend), W.DWORD),
         SetWindowDisplayAffinity=(W.BOOL, W.HWND, W.DWORD), SetWindowPos=(W.BOOL, W.HWND, W.HWND, *(ctypes.c_int,) * 4, W.UINT),
         MsgWaitForMultipleObjects=(W.DWORD, W.DWORD, W.LPVOID, W.BOOL, W.DWORD, W.DWORD))
_declare(gdi, CreateCompatibleDC=(W.HDC, W.HDC), DeleteDC=(W.BOOL, W.HDC), SelectObject=(W.HGDIOBJ, W.HDC, W.HGDIOBJ), DeleteObject=(W.BOOL, W.HGDIOBJ),
         CreateDIBSection=(W.HBITMAP, W.HDC, ctypes.POINTER(BitmapInfo), W.UINT, ctypes.POINTER(ctypes.c_void_p), W.HANDLE, W.DWORD),
         BitBlt=(W.BOOL, W.HDC, *(ctypes.c_int,) * 4, W.HDC, ctypes.c_int, ctypes.c_int, W.DWORD))
_declare(kernel, GetCurrentThreadId=(W.DWORD,), GetModuleHandleW=(W.HMODULE, W.LPCWSTR), GlobalAlloc=(W.HGLOBAL, W.UINT, PTR),
         GlobalLock=(W.LPVOID, W.HGLOBAL), GlobalUnlock=(W.BOOL, W.HGLOBAL), GlobalSize=(PTR, W.HGLOBAL))


# ---------- the game's window ----------

def _name(hwnd, ask):
    text = ctypes.create_unicode_buffer(256)
    ask(hwnd, text, 256)
    return text.value


def _game():
    """Handle of the game's window, or None."""
    hwnd = None
    while hwnd := user.FindWindowExW(None, hwnd, CLASS, None):
        if user.IsWindowVisible(hwnd) and TITLE in _name(hwnd, user.GetWindowTextW):
            return hwnd
    return None


def _client(hwnd):
    r, p = W.RECT(), W.POINT(0, 0)
    if not user.GetClientRect(hwnd, ctypes.byref(r)) or not user.ClientToScreen(hwnd, ctypes.byref(p)) or user.IsIconic(hwnd):
        return None
    return [p.x, p.y, r.right, r.bottom] if r.right > 200 and r.bottom > 200 else None


def window_state():
    """(name of the active window, the game's picture area [x, y, w, h] or None, its handle, cursor)."""
    hwnd, top, p = _game(), user.GetForegroundWindow(), W.POINT()
    user.GetCursorPos(ctypes.byref(p))
    active = "none" if not top else GAME if top == hwnd else _name(top, user.GetWindowTextW) or _name(top, user.GetClassNameW)
    return active, _client(hwnd) if hwnd else None, hwnd, (float(p.x), float(p.y))


def running():
    return _game() is not None


def identity():
    hwnd = _game()
    pid = W.DWORD()
    user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return [pid.value] + (hwnd and _client(hwnd) or [])


def render_size():
    """The game draws at the size of its window."""
    hwnd = _game()
    box = hwnd and _client(hwnd)
    if not box:
        raise OSError("Path of Exile 2 is not running, or minimised")
    return box[2], box[3]


def focus():
    """Give the game the keyboard. Windows allows that only to the program in front: join its input for a moment."""
    hwnd = _game()
    if not hwnd or user.GetForegroundWindow() == hwnd:
        return
    if user.IsIconic(hwnd):
        user.ShowWindow(hwnd, 9)  # SW_RESTORE
    me, front = kernel.GetCurrentThreadId(), user.GetWindowThreadProcessId(user.GetForegroundWindow(), None)
    joined = front and user.AttachThreadInput(me, front, True)
    user.SetForegroundWindow(hwnd)
    if joined:
        user.AttachThreadInput(me, front, False)
    time.sleep(0.1)


# ---------- pictures ----------

def setup():
    """Nothing to prepare."""


def _bitmap(w, h):
    """(device context, bitmap, its memory as an array of BGRA rows from the top)"""
    dc, bits = gdi.CreateCompatibleDC(None), ctypes.c_void_p()
    info = BitmapInfo(size=40, width=w, height=-h, planes=1, bits=32)
    bitmap = gdi.CreateDIBSection(dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
    if not bitmap:
        gdi.DeleteDC(dc)
        raise OSError("no memory for a picture")
    gdi.SelectObject(dc, bitmap)
    return dc, bitmap, np.ctypeslib.as_array(ctypes.cast(bits, ctypes.POINTER(ctypes.c_ubyte)), (h, w, 4))


def area(x, y, w, h):
    """RGB array of a part of the screen. Our own panes are not in it (see Pane)."""
    screen = user.GetDC(None)
    dc, bitmap, pixels = _bitmap(w, h)
    try:
        if not gdi.BitBlt(dc, 0, 0, w, h, screen, int(x), int(y), 0x00CC0020):  # SRCCOPY
            raise OSError("the screen can't be read right now")
        return pixels[..., 2::-1].copy()
    finally:
        gdi.DeleteDC(dc)
        gdi.DeleteObject(bitmap)
        user.ReleaseDC(None, screen)


def window(ident):
    """RGB array of the game's picture as it is on screen."""
    box = _client(ident)
    if not box:
        raise OSError("the game's window is closed or minimised")
    return area(*box)


def covered(ident, box, picture):
    """Does another window lie over the game there? Clicks tell: they would go to that one."""
    x, y, w, h = box
    for fx, fy in ((.1, .5), (.5, .5), (.9, .5)):
        there = user.WindowFromPoint(W.POINT(int(x + fx * w), int(y + fy * h)))
        if user.GetAncestor(there, 2) != ident:  # GA_ROOT
            return True
    return False


def _desktop():
    """x, y, width, height of all monitors together."""
    return [user.GetSystemMetrics(i) for i in (76, 77, 78, 79)]


def desktop(path):
    from PIL import Image
    Image.fromarray(area(*_desktop())).save(path, compress_level=1)


# ---------- mouse and keys ----------

def input_problem():
    return ""


KEYS = {"ctrl": 0x11, "alt": 0x12, "tab": 0x09, "enter": 0x0D, "esc": 0x1B, "up": 0x26, "down": 0x28,
        **{c: ord(c.upper()) for c in "acfiv0123456789"}}


class Hands:
    """Mouse and keyboard through SendInput."""

    def _mouse(self, flags, dx=0, dy=0):
        event = Input(kind=0)
        event.mouse = MouseInput(dx, dy, 0, flags, 0, 0)
        if not user.SendInput(1, ctypes.byref(event), ctypes.sizeof(Input)):
            raise OSError("Windows does not let us move the mouse: if the game runs as administrator, start it without")

    def shift(self, dx, dy):
        self._mouse(0x0001, dx, dy)
        time.sleep(0.02)

    def nudge(self):
        """A little plain mouse movement: in controller mode the game may have hidden and locked the pointer."""
        for step in (3, 3, 3, -3, -3, -3):
            self.shift(step, 0)
        time.sleep(0.3)

    def move(self, x, y):
        x0, y0, w, h = _desktop()
        self._mouse(0x8000 | 0x4000 | 0x0001, round((x - x0 + 0.5) * 65536 / w), round((y - y0 + 0.5) * 65536 / h))  # of the whole desktop

    def click(self, button="left"):
        down, up = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010)}[button]
        try:
            self._mouse(down)
            time.sleep(0.06)
        finally:  # a run may be stopped at any moment, and Windows keeps what a program has pressed
            self._mouse(up)
        time.sleep(0.06)

    def _key(self, name, up):
        code = KEYS[name]
        event = Input(kind=1)
        event.key = KeyInput(code, user.MapVirtualKeyW(code, 0), 2 * up | (name in ("up", "down")), 0, 0)
        user.SendInput(1, ctypes.byref(event), ctypes.sizeof(Input))

    def press(self, *keys, hold=0.05, gap=0.02):
        """Press keys together, by name. They are let go in any case."""
        try:
            for k in keys:
                self._key(k, False)
                time.sleep(gap)
            time.sleep(hold)
        except BaseException:
            for k in reversed(keys):
                self._key(k, True)
            raise
        try:
            for k in reversed(keys):
                self._key(k, True)
                time.sleep(gap)
        except BaseException:
            for k in keys:
                self._key(k, True)
            raise

    def copy(self):
        self.press("ctrl", "alt", "c", hold=0.015, gap=0.005)


# ---------- clipboard ----------

TEXT = 13  # CF_UNICODETEXT


def _open_clipboard():
    for _ in range(40):  # another program may be at it
        if user.OpenClipboard(None):
            return True
        time.sleep(0.005)
    return False


class Clip:
    """Reads the clipboard."""
    tells = True

    def __init__(self):
        self.start = user.GetClipboardSequenceNumber()

    def copies(self):
        """Grows with every copy."""
        return user.GetClipboardSequenceNumber() - self.start

    def read(self, timeout=0.5):
        if not user.IsClipboardFormatAvailable(TEXT) or not _open_clipboard():
            return ""
        try:
            handle = user.GetClipboardData(TEXT)
            place = handle and kernel.GlobalLock(handle)
            if not place:
                return ""
            try:
                return ctypes.wstring_at(place, kernel.GlobalSize(handle) // 2).split("\0", 1)[0].replace("\r\n", "\n")
            finally:
                kernel.GlobalUnlock(handle)
        finally:
            user.CloseClipboard()


def offer(text, seconds=3.0):
    """Put text on the clipboard."""
    data = text.encode("utf-16-le") + b"\0\0"
    if not _open_clipboard():
        raise OSError("the clipboard is in use")
    try:
        user.EmptyClipboard()
        handle = kernel.GlobalAlloc(2, len(data))  # GMEM_MOVEABLE
        ctypes.memmove(kernel.GlobalLock(handle), data, len(data))
        kernel.GlobalUnlock(handle)
        user.SetClipboardData(TEXT, handle)
    finally:
        user.CloseClipboard()


class EscStop:
    """Esc as an emergency stop while a tool drives the mouse and keyboard: taken from every program between arm() and disarm().
    A keyboard hook, not a hotkey: that one misses Esc while the tool itself holds Ctrl and Alt.
    with EscStop(callback): ...   callback runs once, in another thread."""

    def __init__(self, callback):
        self.callback, self.thread, self.ident = callback, None, 0

    def arm(self):
        if self.thread:
            return self
        ready, pressed = threading.Event(), threading.Event()

        def key(code, wparam, lparam):
            if code == 0 and ctypes.cast(lparam, W.LPDWORD)[0] == KEYS["esc"]:
                if not pressed.is_set():
                    pressed.set()
                    threading.Thread(target=self.callback, daemon=True).start()  # the hook itself must answer at once
                return 1
            return user.CallNextHookEx(None, code, wparam, lparam)
        hook = HOOKPROC(key)

        def listen():
            self.ident = kernel.GetCurrentThreadId()
            message = W.MSG()
            user.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # makes the thread's message queue
            handle = user.SetWindowsHookExW(13, hook, kernel.GetModuleHandleW(None), 0)  # WH_KEYBOARD_LL
            if not handle:
                print("Esc can't be watched: use Stop in Kami PoE2 Overlay", flush=True)
            ready.set()
            while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                pass
            if handle:
                user.UnhookWindowsHookEx(handle)
        self.thread = threading.Thread(target=listen, daemon=True)
        self.thread.start()
        ready.wait(2)
        return self

    def disarm(self):
        """Give the key back."""
        if self.thread:
            user.PostThreadMessageW(self.ident, 0x0012, 0, 0)  # WM_QUIT
            self.thread.join(2)
            self.thread = None

    __enter__ = arm

    def __exit__(self, *_):
        self.disarm()


# ---------- drawing over the game ----------

_clicked = set()  # handles of the panes that were clicked


def _proc(hwnd, message, wparam, lparam):
    if message == 0x0021:  # WM_MOUSEACTIVATE: the game keeps the keyboard
        return 3  # MA_NOACTIVATE
    if message == 0x0201:  # WM_LBUTTONDOWN
        _clicked.add(hwnd)
        return 0
    return user.DefWindowProcW(hwnd, message, wparam, lparam)


_PROC = WNDPROC(_proc)  # must outlive the windows
_class = None


def _pump():
    message = W.MSG()
    while user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
        user.DispatchMessageW(ctypes.byref(message))


class Pane:
    """A window over the game without frame or focus. It shows a picture where it was painted and is not there elsewhere: clicks
    go through, on the painted parts too unless `clicks`. Screenshots leave it out."""

    def __init__(self, colour=0, clicks=False):
        global _class
        self.colour, module = colour, kernel.GetModuleHandleW(None)
        if not _class:
            _class = WindowClass(proc=_PROC, instance=module, cursor=user.LoadCursorW(None, 32512), name="PoE2PadToolsPane")
            user.RegisterClassW(ctypes.byref(_class))
        # topmost, layered, no activation, not in the task bar; transparent for the mouse
        style = 0x00000008 | 0x00080000 | 0x08000000 | 0x00000080 | (0 if clicks else 0x00000020)
        self.win = user.CreateWindowExW(style, _class.name, "", 0x80000000, 0, 0, 8, 8, None, None, module, None)  # WS_POPUP
        if not self.win:
            raise OSError(f"no window: error {ctypes.get_last_error()}")
        user.SetWindowDisplayAffinity(self.win, 0x11)  # WDA_EXCLUDEFROMCAPTURE
        self.clear()

    def paint(self, x, y, img=None, rects=None, size=None):
        """Show a picture (or the plain colour) at x, y; only the given rectangles (x, y, w, h) of it."""
        w, h = img.size if img else size
        dc, bitmap, pixels = _bitmap(w, h)
        try:
            whole = np.asarray(img.convert("RGB"))[..., ::-1] if img else np.full((h, w, 3), [self.colour >> s & 255 for s in (0, 8, 16)], np.uint8)
            pixels[...] = 0
            for rx, ry, rw, rh in rects or [(0, 0, w, h)]:
                rx, ry, x1, y1 = max(0, int(rx)), max(0, int(ry)), int(rx + rw), int(ry + rh)
                pixels[ry:y1, rx:x1, :3] = whole[ry:y1, rx:x1]
                pixels[ry:y1, rx:x1, 3] = 255
            at, extent, origin, blend = W.POINT(int(x), int(y)), W.SIZE(w, h), W.POINT(0, 0), Blend(0, 0, 255, 1)  # AC_SRC_ALPHA
            if not user.UpdateLayeredWindow(self.win, None, ctypes.byref(at), ctypes.byref(extent), dc, ctypes.byref(origin), 0, ctypes.byref(blend), 2):
                raise OSError(f"can't draw over the game: error {ctypes.get_last_error()}")
        finally:
            gdi.DeleteDC(dc)
            gdi.DeleteObject(bitmap)
        user.SetWindowPos(self.win, W.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)  # on top, shown, not activated
        _pump()

    def clear(self):
        user.ShowWindow(self.win, 0)
        _pump()

    def pressed(self):
        """Was it clicked since the last call?"""
        _pump()
        hit = self.win in _clicked
        _clicked.discard(self.win)
        return hit


def wait_press(panes, seconds):
    """Wait that long, or until something happens to one of the panes."""
    user.MsgWaitForMultipleObjects(0, None, False, max(0, int(seconds * 1000)), 0x04FF)  # QS_ALLINPUT


# ---------- gamepad ----------

class PadState(ctypes.Structure):
    _fields_ = [("packet", W.DWORD), ("buttons", W.WORD), ("left", ctypes.c_ubyte), ("right", ctypes.c_ubyte), ("sticks", ctypes.c_short * 4)]


def watch_pad(combo, clear, button="BTN_THUMBR", name=None, held=128):
    """Read the first XInput pad for good: combo("left" or "right") when the right stick is pressed with that trigger past
    half-way, clear() for the buttons that close the inventory."""
    xinput = next((lib for n in ("xinput1_4", "xinput1_3", "xinput9_1_0") if (lib := _library(n))), None)
    if not xinput:
        print("no XInput: the pad combos are off", flush=True)
        return
    state, before, here = PadState(), 0, None
    while True:
        found = here if here is not None and not xinput.XInputGetState(here, ctypes.byref(state)) else next(
            (i for i in range(4) if not xinput.XInputGetState(i, ctypes.byref(state))), None)
        if found != here:
            print("waiting for the gamepad…" if found is None else f"pad: number {found + 1}", flush=True)
            here, before = found, 0
        if here is None:
            time.sleep(2)
            continue
        new, before = state.buttons & ~before, state.buttons
        if new & 0x2030:  # B, Back, Start
            clear()
        if new & 0x0080 and max(state.left, state.right) > held:
            combo("left" if state.left > held else "right")
        time.sleep(0.016)


def _library(name):
    try:
        return ctypes.WinDLL(name)
    except OSError:
        return None
