"""What differs between Linux and Windows. This part needs only the standard library: places, programs, processes.

desk.game (needs numpy and pillow) has the rest: seeing the game, drawing over it, mouse, keys, clipboard. It is made of
desk/linux.py (KDE Plasma, the game in gamescope) or desk/windows.py.
"""
import os, queue, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

WINDOWS = sys.platform == "win32"
TITLE = "Kami PoE2 Overlay"  # the program's window
ROOT = Path(__file__).resolve().parent.parent.parent
CACHE = (Path(os.environ.get("LOCALAPPDATA", Path.home())) if WINDOWS else Path.home() / ".cache") / "poe2-build"  # logs
SETTINGS = (Path(os.environ.get("APPDATA", Path.home())) if WINDOWS else Path.home() / ".config") / "poe2-build"
FULL = Path(sys.executable).with_name("python.exe") if WINDOWS else ROOT / ".venv" / "bin" / "python"  # has numpy and the rest
PLAIN = FULL if WINDOWS else Path("/usr/bin/python3")  # enough for what needs only the standard library
ASK = CACHE / "scan.ask"  # tools/inv_scan.py touches it: the pad asks Kami PoE2 Overlay for a scan
END = signal.SIGTERM  # what end() makes a run raise
STOP = signal.SIGBREAK if WINDOWS else signal.SIGUSR1  # what interrupt() raises in the main thread

if WINDOWS:
    import ctypes
    from ctypes import wintypes as W
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for f, result, args in (("CreateJobObjectW", W.HANDLE, (W.LPVOID, W.LPCWSTR)), ("AssignProcessToJobObject", W.BOOL, (W.HANDLE, W.HANDLE)),
                            ("SetInformationJobObject", W.BOOL, (W.HANDLE, ctypes.c_int, W.LPVOID, W.DWORD)),
                            ("CreateEventW", W.HANDLE, (W.LPVOID, W.BOOL, W.BOOL, W.LPCWSTR)), ("SetEvent", W.BOOL, (W.HANDLE,)),
                            ("OpenEventW", W.HANDLE, (W.DWORD, W.BOOL, W.LPCWSTR)), ("CloseHandle", W.BOOL, (W.HANDLE,)),
                            ("WaitForSingleObject", W.DWORD, (W.HANDLE, W.DWORD))):
        getattr(kernel, f).restype, getattr(kernel, f).argtypes = result, args
    try:  # real pixels, whatever the display scaling: the game's window and the screenshots are measured in them
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        pass


# ---------- the game's files ----------

def _steam_libraries():
    import re, winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = Path(winreg.QueryValueEx(k, "SteamPath")[0])
        text = (steam / "steamapps" / "libraryfolders.vdf").read_text(errors="replace")
        return [steam, *(Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', text))]
    except OSError:
        return []


def _own_client():
    """Folders the game's own installer may have used."""
    import winreg
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\GrindingGearGames\Path of Exile 2") as k:
            out.append(Path(winreg.QueryValueEx(k, "InstallLocation")[0]))
    except OSError:
        pass
    return [*out, *(Path(os.environ.get(v, "C:/")) / "Grinding Gear Games" / "Path of Exile 2" for v in ("ProgramFiles(x86)", "ProgramFiles"))]


def game_folder():
    """Where the game is installed: of several, the one played last."""
    if not WINDOWS:
        return Path.home() / ".local/share/Steam/steamapps/common/Path of Exile 2"
    found = [*(l / "steamapps" / "common" / "Path of Exile 2" for l in _steam_libraries()), *_own_client()]

    def played(folder):
        try:
            return (folder / "logs" / "Client.txt").stat().st_mtime
        except OSError:
            return 0
    return max(found, key=played)


def game_documents():
    """The game's settings and build plans."""
    if not WINDOWS:
        return Path.home() / (".local/share/Steam/steamapps/compatdata/2694490/pfx/drive_c/users/steamuser/"
                              "Documents/My Games/Path of Exile 2")
    path = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, path)  # CSIDL_PERSONAL: also when it is moved to OneDrive
    return Path(path.value or Path.home() / "Documents") / "My Games" / "Path of Exile 2"


def builds_folder():
    """Path of Building's own builds."""
    if WINDOWS:
        return game_documents().parent.parent / "Path of Building (PoE2)" / "Builds"
    return Path.home() / "Games" / "PathOfBuilding-PoE2" / "Builds"


# ---------- programs ----------

def tesseract():
    """The text recognition's program."""
    import shutil
    if WINDOWS and not (found := shutil.which("tesseract")):
        places = [ROOT / "app" / "tesseract" / "tesseract.exe", *(Path(os.environ.get(v, "C:/")) / "Tesseract-OCR" / "tesseract.exe" for v in ("ProgramFiles", "ProgramFiles(x86)"))]
        places.append(Path(os.environ.get("LOCALAPPDATA", "C:/")) / "Programs" / "Tesseract-OCR" / "tesseract.exe")
        return str(next((p for p in places if p.exists()), "tesseract"))
    return "tesseract" if not WINDOWS else found


def font_file():
    """A bold sans-serif font."""
    if WINDOWS:
        return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts" / "segoeuib.ttf")
    return subprocess.run(["fc-match", "-f", "%{file}", "sans:bold"], capture_output=True, text=True).stdout


def run_lua(script, text, timeout, **env):
    """Run tools/<script> in Path of Building's folder with `text` as its input; the finished process. Windows: with the LuaJIT
    library that comes with Path of Building, in a process of its own."""
    cmd = [str(FULL), str(ROOT / "tools" / "desk" / "lua_run.py"), f"../../tools/{script}"] if WINDOWS else ["luajit", f"../../tools/{script}"]
    env = {**os.environ, **env, "LUA_CPATH": "../runtime/?.dll;;" if WINDOWS else "../../lualib/?.so;;",
           "LUA_PATH": "../runtime/lua/?.lua;../runtime/lua/?/init.lua;;"}
    return quiet(cmd, cwd=ROOT / "pob" / "src", env=env, timeout=timeout, input=text, capture_output=True, encoding="utf-8", errors="replace")


def quiet(cmd, **options):
    """subprocess.run() without a console window flashing up on Windows."""
    return subprocess.run(cmd, creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0, **options)


def show(target):
    """Open a file or web address in its usual program."""
    if WINDOWS:
        os.startfile(str(target))
    else:
        subprocess.Popen(["xdg-open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def notify(title, text):
    """A desktop notification that stays in the history. Not on Windows: the popup has to do."""
    if not WINDOWS:
        subprocess.Popen(["notify-send", "-a", "Kami PoE2 Overlay", title, text], start_new_session=True)


# ---------- processes ----------

_job = None


def _die_with_parent():
    import ctypes
    ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


def _into_job(proc):
    """Windows ends the processes of a job when the last handle to it closes: when this process ends, however it does."""
    global _job
    if not _job:
        class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [("times", ctypes.c_int64 * 2), ("flags", W.DWORD), ("sizes", ctypes.c_size_t * 2), ("active", W.DWORD),
                        ("affinity", ctypes.c_size_t), ("classes", W.DWORD * 2), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]
        _job, limits = kernel.CreateJobObjectW(None, None), Limits(flags=0x2000)  # KILL_ON_JOB_CLOSE
        kernel.SetInformationJobObject(_job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    kernel.AssignProcessToJobObject(_job, int(proc._handle))


def child(cmd, **options):
    """Popen for a process that ends with this one."""
    cmd = [str(c) for c in cmd]
    if not WINDOWS:
        return subprocess.Popen(cmd, cwd=ROOT, preexec_fn=_die_with_parent, **options)
    options["env"] = {**(options.get("env") or os.environ), "PYTHONUTF8": "1"}
    proc = subprocess.Popen(cmd, cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW, **options)
    _into_job(proc)
    return proc


def end(proc, wait=5):
    """End a child: one that called on_end() gets to let go of keys and mouse first. wait=0: don't wait for it."""
    event = kernel.OpenEventW(2, False, f"poe2-end-{proc.pid}") if WINDOWS and proc.poll() is None else None
    if event:
        kernel.SetEvent(event)
        kernel.CloseHandle(event)
    else:
        proc.terminate()
    if not wait:
        return
    try:
        proc.wait(wait)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def interrupt(signum=STOP):
    """Run the handler of that signal in the main thread; for other threads."""
    if WINDOWS:
        import _thread
        _thread.interrupt_main(signum)
    else:
        os.kill(os.getpid(), signum)


def on_end(handler):
    """handler(*_) runs in the main thread when the parent calls end()."""
    signal.signal(END, handler)
    if WINDOWS:
        event = kernel.CreateEventW(None, True, False, f"poe2-end-{os.getpid()}")

        def wait():
            kernel.WaitForSingleObject(event, 0xFFFFFFFF)
            while True:  # an exception raised inside a callback of Windows gets lost: ask again
                interrupt(END)
                time.sleep(0.5)
        threading.Thread(target=wait, daemon=True).start()


def alone(name):
    """A lock that only one process can hold (keep the result), or None."""
    lock = open(Path(tempfile.gettempdir()) / f"{name}.lock", "w")
    try:
        if WINDOWS:
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return None
    return lock


class Lines:
    """What a child prints, line by line, without waiting for it."""

    def __init__(self, stream):
        self.queue = queue.SimpleQueue()

        def follow():
            for line in stream:
                self.queue.put(line.decode(errors="replace").rstrip("\r\n"))
            stream.close()
        threading.Thread(target=follow, daemon=True).start()

    def take(self):
        out = []
        while not self.queue.empty():
            out.append(self.queue.get())
        return out


def replace(tmp, path):
    """os.replace(); Windows refuses while another process reads the file."""
    for left in range(40, -1, -1):
        try:
            return os.replace(tmp, path)
        except PermissionError:
            if not WINDOWS or not left:
                raise
            time.sleep(0.025)
