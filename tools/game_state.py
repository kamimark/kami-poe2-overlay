#!/usr/bin/env python3
"""The active PoE2 character, from the game's own files (no login):
  - logs/Client.txt: "<name> (<class>) is now level N" lines. Party members print these too; they are told apart
    by "<name> has joined the area" and whispers (@From / @To), so the last level-up of a name never seen that
    way is the player's character.
  - logs/Client.txt: the league, from trade whispers ("... listed for 2 exalted in <League> (stash tab ...").
  - poe2_production_Config.ini: active_builds, the build planner file chosen in game per character.
Client.txt is read once, then only its new lines.
  python3 tools/game_state.py   # print the current state
"""
import json, re
from pathlib import Path

import desk

GAME, DOCS = desk.game_folder(), desk.game_documents()
LOG = GAME / "logs" / "Client.txt"
CONFIG = DOCS / "poe2_production_Config.ini"

LEVEL = re.compile(r"\] : (\S+) \(([^)]+)\) is now level (\d+)")
OTHER = re.compile(r"\] (?:: (\S+) has (?:joined|left) the area|@(?:From|To) (?:<[^>]*> )?(\S+?):)")
LEAGUE = re.compile(r"(?:@To|@From) .*? in (.+?) \((?:stash tab|stash)")


class GameState:
    def __init__(self, log=LOG, config=CONFIG):
        self.log, self.config = Path(log), Path(config)
        self.offset = 0
        self.levels = {}   # name -> (class, level, order)
        self.others = set()
        self.league = None
        self.n = 0

    def _read(self):
        try:
            size = self.log.stat().st_size
        except OSError:
            return
        if size < self.offset:  # log rotated / truncated
            self.offset = 0
        with open(self.log, "rb") as f:
            f.seek(self.offset)
            data = f.read()
        cut = data.rfind(b"\n") + 1
        self.offset += cut
        for line in data[:cut].decode("utf-8", "replace").splitlines():
            if m := LEVEL.search(line):
                self.n += 1
                self.levels[m.group(1)] = (m.group(2), int(m.group(3)), self.n)
            elif m := OTHER.search(line):
                self.others.add(m.group(1) or m.group(2))
                if lg := LEAGUE.search(line):
                    self.league = lg.group(1).strip()

    def active_builds(self):
        """{character: build planner file path} from the game config."""
        try:
            for line in self.config.read_text(errors="replace").splitlines():
                if line.startswith("active_builds="):
                    out = {}
                    for b in json.loads(line.split("=", 1)[1]):
                        out[b["character"]] = DOCS / "BuildPlanner" / Path(b["path"].replace("file:", "")).name
                    return out
        except (OSError, ValueError, KeyError):
            pass
        return {}

    def poll(self):
        """{character, class, level, league, build} (None where unknown)."""
        self._read()
        mine = {n: v for n, v in self.levels.items() if n not in self.others}
        builds = self.active_builds()
        name = max(mine, key=lambda n: mine[n][2]) if mine else next(iter(builds), None)
        cls, level, _ = mine.get(name, (None, None, 0))
        return {"character": name, "class": cls, "level": level, "league": self.league,
                "build": builds.get(name)}


if __name__ == "__main__":
    print(GameState().poll())
