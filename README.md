# Kami PoE2 Overlay

A helper for Path of Exile 2 that reads your items, looks up what they are worth and shows the prices in the game. For Windows 10/11 and
for Linux (KDE Plasma with gamescope).

**[Download](https://github.com/kamimark/kami-poe2-overlay/releases/latest)**
- Windows: `Kami-PoE2-Overlay-Windows.zip`, everything is inside.
- Linux: `Kami-PoE2-Overlay-Linux.tar.gz`, with an install script.

![Prices over a tab of the shop](docs/prices.jpg)

## Start on Windows
1. Unzip the folder somewhere you may write, not into "Program Files".
2. In the game: Options > Graphics > Mode **Windowed Fullscreen**. In real fullscreen nothing can be drawn over the game.
3. Start **Kami PoE2 Overlay.bat**. Windows may warn about an unknown publisher: *More info* > *Run anyway*.

The game must be in English and must not run as administrator. The Windows version is new: it was tested on Windows 11 against recorded
pictures of the game, not yet with the game itself. Reports are welcome under *Issues*.

## Start on Linux
Needs KDE Plasma 6 and the game from Steam running in gamescope: launch options `gamescope -W 2560 -H 1440 -- %command%` with your screen's
size. Unpack the folder where it can stay and run `./install.sh`: it names missing packages, then sets everything up and adds a menu entry.

## What it does
Buttons appear over the game's own windows; press them with the mouse. While a red border says HANDS OFF, leave mouse, keyboard and gamepad
alone; **Esc** stops at once.

| Button | |
|---|---|
| **Scan inventory** | reads the inventory in seconds and marks what is only good for the vendor or the salvage bench |
| **Scan tab** | reads the open tab of the stash or of Ange's shop; its prices are then looked up while you play |
| **Scan all N tabs** | the same for the whole folder; open and unfold it first |
| **Scan rewards** | reads a Ritual's rewards (*Favours*) with their cost: value on each one, the most for the tribute in green; mouse and keyboard only |
| **Prices**, **Marks** | show or hide the results; they go off after 3 minutes |

- **Expedition:** the *Runeshape Combinations* window shows the price of each reward by itself.
- **Selling:** *2. Set prices* in the program's window types the new prices into Ange's shop and checks each one.
- **Upgrades:** *Sign in to pathofexile.com* opens the site in your browser; after you approve, the program downloads your characters and
  marks items better than what you wear in purple. You type your email and password only on pathofexile.com, never into this program. The page
  names **Path of Building**, whose sign-in this uses; the permission covers reading your characters. *Sign out* forgets it, and you can withdraw it in
  your account on pathofexile.com. Or import the character in Path of Building and save the build under a name that starts with "Imported".
- **Build trade search:** opens the trade site with the mods of a build from the game's build planner.

The trade site allows few searches, so a big stash takes a while. Prices come from the trade site and poe.ninja and are estimates. What counts
as a useful mod (`items/useful_mods.json`) was picked with a physical attack build in mind.

![Prices in the Expedition's reward window](docs/expedition.jpg)

## Please note
The scans move the mouse and press keys for you, and *Set prices* clicks and types. Grinding Gear Games' terms of use restrict automation:
decide for yourself whether you want to use it, at your own risk. The program reads the screen, the clipboard and the game's log file; it does not
touch the game's memory or files.

This is a private hobby project, not affiliated with or endorsed by Grinding Gear Games.

## From source
`setup.sh` fetches Path of Building and builds its one native module (Linux); then `python3 tools/pad_tools.py`. `tools/build_windows.py` and
`tools/build_linux.py` make the downloads. What differs between the systems is in `tools/desk/`.

The Windows zip contains [Python](https://www.python.org), [NumPy](https://numpy.org), [Pillow](https://python-pillow.org),
[Tesseract OCR](https://github.com/tesseract-ocr/tesseract) and parts of
[Path of Building Community](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2), each under its own licence (included).
