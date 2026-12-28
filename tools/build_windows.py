#!/usr/bin/env python3
"""Make the Windows version: a zip with everything in it (Python, Tesseract, what is needed of Path of Building). Unzip it
anywhere, start "Kami PoE2 Overlay.bat". Nothing personal goes in: only FILES, as committed to git.

  python3 tools/build_windows.py [out folder]      # default: dist/
The parts are downloaded once into ~/.cache/poe2-build/windows. Tesseract comes as an installer that only Windows can unpack:
run it there ("<installer> /S /D=C:\\\\tesseract") and put the folder into that cache as "tesseract".
"""
import shutil, subprocess, sys, tarfile, urllib.parse, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PARTS = Path.home() / ".cache" / "poe2-build" / "windows"
PYTHON = ("https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
          "cpython-3.13.18%2B20261215-x86_64-pc-windows-msvc-install_only_stripped.tar.gz")
TESSERACT = "https://github.com/tesseract-ocr/tesseract/releases/download/5.5.6/tesseract-ocr-w64-setup-5.5.6.20261219.exe"
WHEELS = ["numpy==2.5.5", "pillow==13.0.0"]
NAME = "Kami PoE2 Overlay"
FILES = [*(f"tools/{n}.py" for n in (
    "advice build_linux build_windows currency game_buttons game_state gems guide inv_scan item_review item_sizes pad_tools poe_account rewards "
    "shop_drive shop_price shop_ui trade_data trade_search upgrade vendor_search white_bases").split()),
    *(f"tools/{n}.lua" for n in ("boot", "upgrade", "advice", "import_char")), "tools/desk", "data/trade", "items/useful_mods.json",
    "items/item_sizes.json"]  # the program; tools/publish.py makes these public
START = """@echo off
rem If nothing opens, look into %LOCALAPPDATA%\\poe2-build\\start.log
cd /d "%~dp0"
start "" "app\\python\\pythonw.exe" -X utf8 tools\\pad_tools.py
"""
README = """Kami PoE2 Overlay for Windows 10 (2004 or later) and 11

1. Unzip the whole folder somewhere you may write, not into "Program Files".
2. In Path of Exile 2: Options > Graphics > Mode "Windowed Fullscreen". In real fullscreen nothing can be drawn over the game.
3. Start "Kami PoE2 Overlay.bat". Windows may warn about an unknown publisher: More info > Run anyway.
4. Open your stash, the inventory or Ange's shop: the buttons appear above and below them.

The game must be in English and must not run as administrator. "Sign in to pathofexile.com" opens the site in
your browser and gets your characters, so that better items are marked; the program never sees your email or password. Logs: %LOCALAPPDATA%\\poe2-build
To remove it, delete the folder, %LOCALAPPDATA%\\poe2-build and %APPDATA%\\poe2-build (your sign-in to pathofexile.com).

Contains Python, NumPy, Pillow, Tesseract OCR and parts of Path of Building Community (PoE2), under their own licences.
"""


def program(out):
    """The program's own files."""
    tar = subprocess.run(["git", "archive", "--format=tar", "HEAD", *FILES], cwd=ROOT, stdout=subprocess.PIPE, check=True).stdout
    subprocess.run(["tar", "xf", "-", "-C", out], input=tar, check=True)


def fetch(url):
    path = PARTS / urllib.parse.unquote(url.rsplit("/", 1)[1])
    if not path.exists():
        PARTS.mkdir(parents=True, exist_ok=True)
        print("downloading", path.name)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.rename(path)
    return path


DLLS = ("lua51.dll", "lua-utf8.dll", "msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll", "msvcr100.dll")


def path_of_building(out, dlls=DLLS):
    """What the headless Path of Building reads: no pictures, no exporter."""
    src = ROOT / "pob" / "src"
    for f in src.rglob("*"):
        part = f.relative_to(src)
        if f.is_file() and part.parts[0] not in ("Export", "Assets", "Builds") and f.suffix in (".lua", ".json", ".txt", ".jsonl"):
            (out / "src" / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out / "src" / part)
    (out / "runtime").mkdir(parents=True, exist_ok=True)
    for f in dlls:
        shutil.copy2(ROOT / "pob" / "runtime" / f, out / "runtime" / f)
    shutil.copytree(ROOT / "pob" / "runtime" / "lua", out / "runtime" / "lua")
    for f in ("LICENSE.md", "manifest.xml"):
        shutil.copy2(ROOT / "pob" / f, out / f)


def main():
    dist = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist").resolve()
    tesseract = PARTS / "tesseract"
    if not (tesseract / "tesseract.exe").exists():
        sys.exit(f"Tesseract is missing: unpack {fetch(TESSERACT)} on Windows into {tesseract} (see the top of this file)")
    out = dist / NAME
    if out.exists():
        sys.exit(f"{out} is in the way: delete it first")
    out.mkdir(parents=True)
    program(out)
    with tarfile.open(fetch(PYTHON)) as t:
        t.extractall(out / "app", filter="data")  # its folder is called python
    wheels = PARTS / "wheels"
    subprocess.run([ROOT / ".venv/bin/python", "-m", "pip", "download", "-q", "--disable-pip-version-check", "--only-binary=:all:", "--platform",
                    "win_amd64", "--python-version", "3.13", "--no-deps", "-d", wheels, *WHEELS], check=True)
    for w in WHEELS:
        for f in wheels.glob(w.replace("==", "-") + "-*.whl"):
            with zipfile.ZipFile(f) as z:
                z.extractall(out / "app" / "python" / "Lib" / "site-packages")
    keep = lambda f: f.suffix == ".dll" or f.name in ("tesseract.exe", "eng.traineddata") or "configs" in f.parts or "doc" in f.parts  # noqa: E731
    for f in tesseract.rglob("*"):
        if f.is_file() and keep(f):
            to = out / "app" / "tesseract" / f.relative_to(tesseract)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, to)
    path_of_building(out / "pob")
    (out / f"{NAME}.bat").write_text(START.replace("\n", "\r\n"))
    (out / "README.txt").write_text(README.replace("\n", "\r\n"))
    made = shutil.make_archive(str(dist / "Kami-PoE2-Overlay-Windows"), "zip", dist, NAME)
    print(made, f"{Path(made).stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
