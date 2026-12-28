#!/usr/bin/env python3
"""Make the Linux version: a tar.gz with the program, the needed part of Path of Building and install.sh.

  python3 tools/build_linux.py [out folder]      # default: dist/
"""
import shutil, subprocess, sys
from pathlib import Path

from build_windows import NAME, ROOT, path_of_building, program

INSTALL = r"""#!/bin/bash
# Installs Kami PoE2 Overlay for this user: its Python packages, one small module for Path of Building, a menu entry.
# Run it again after moving the folder. Nothing outside this folder is touched but the menu entry.
set -e
cd "$(dirname "$(readlink -f "$0")")"
missing=()
need() { command -v "$1" >/dev/null || missing+=("$2"); }
need gcc gcc; need luajit luajit; need tesseract "tesseract with its English data"; need qdbus6 "qdbus6 (Qt 6 tools)"; need pkg-config pkg-config
need gamescope gamescope; need fc-match fontconfig; need notify-send libnotify
[ -x /usr/bin/python3 ] && /usr/bin/python3 -c 'import tkinter' 2>/dev/null || missing+=("python3 with tkinter")
[ -x /usr/bin/python3 ] && /usr/bin/python3 -c 'import venv, ensurepip' 2>/dev/null || missing+=("python3-venv")
pkg-config --exists luajit 2>/dev/null || missing+=("the luajit headers")
pkg-config --exists libsystemd 2>/dev/null || missing+=("the libsystemd headers")
if [ ${#missing[@]} -gt 0 ]; then
  printf 'Please install these with your package manager, then run install.sh again:\n'; printf '  - %s\n' "${missing[@]}"
  echo "Arch: sudo pacman -S --needed base-devel luajit tesseract tesseract-data-eng qt6-tools gamescope tk libnotify"
  exit 1
fi
tesseract --list-langs 2>/dev/null | grep -qx eng || { echo "Please install Tesseract's English data"; exit 1; }
mkdir -p lualib
gcc -O2 -shared -fPIC $(pkg-config --cflags luajit) luautf8/lutf8lib.c -o lualib/lua-utf8.so $(pkg-config --libs luajit)
[ -x .venv/bin/python ] || /usr/bin/python3 -m venv .venv
.venv/bin/pip install -q --disable-pip-version-check numpy pillow evdev python-xlib
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$apps"
cat > "$apps/kami-poe2-overlay.desktop" <<W
[Desktop Entry]
Type=Application
Name=Kami PoE2 Overlay
Comment=Prices, vendor marks and upgrades shown inside Path of Exile 2
Exec=/usr/bin/python3 "$PWD/tools/pad_tools.py"
Icon=input-gaming
Categories=Game;
Terminal=false
StartupWMClass=poe2-pad-tools
W
[ -w /dev/uinput ] || echo "Note: /dev/uinput is not writable, so the scans can't move the mouse. Steam's udev rules allow it (package steam or steam-devices), after a new login."
case "${XDG_CURRENT_DESKTOP:-}" in *KDE*) ;; *) echo "Note: seeing the game and drawing over it needs KDE Plasma 6." ;; esac
echo "Done. Start Kami PoE2 Overlay from the menu, or: python3 $PWD/tools/pad_tools.py"
"""
README = """Kami PoE2 Overlay for Linux

Needs KDE Plasma 6 and the game from Steam running in gamescope. Launch options of Path of Exile 2 in Steam, with your screen's size:
  gamescope -W 2560 -H 1440 -- %command%

1. Unpack this folder where it can stay.
2. Run ./install.sh: it names what is missing, then sets everything up.
3. Start "Kami PoE2 Overlay" from the menu, then open your stash or inventory in the game: the buttons appear above and below them.

The game must be in English. Logs: ~/.cache/poe2-build
To remove it, delete this folder, ~/.local/share/applications/kami-poe2-overlay.desktop and poe2-grab.desktop, ~/.cache/poe2-build and
~/.config/poe2-build (your sign-in to pathofexile.com).

Contains parts of Path of Building Community (PoE2) and luautf8, under their own licences.
"""


def main():
    dist = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist").resolve()
    out = dist / "linux" / NAME
    if out.exists():
        sys.exit(f"{out} is in the way: delete it first")
    out.mkdir(parents=True)
    program(out)
    path_of_building(out / "pob", dlls=())
    (out / "luautf8").mkdir()
    for f in ("lutf8lib.c", "unidata.h", "LICENSE"):
        shutil.copy2(ROOT / "luautf8" / f, out / "luautf8" / f)
    (out / "install.sh").write_text(INSTALL)
    (out / "install.sh").chmod(0o755)
    (out / "README.txt").write_text(README)
    made = dist / "Kami-PoE2-Overlay-Linux.tar.gz"
    subprocess.run(["tar", "czf", made, "--owner=0", "--group=0", "-C", out.parent, NAME], check=True)
    print(made, f"{made.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
