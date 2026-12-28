"""The game's window: seeing it, drawing over it, mouse, keys and clipboard. The same names on every system:

  setup()                      get the fast screenshots going; raises where there are none
  window_state()               (active window, the game's picture area [x, y, w, h] or None, its id, cursor)
  GAME                         what window_state() calls the active window when it is the game
  window(id), area(x, y, w, h) pictures as arrays: the game alone, and the screen
  covered(id, box, picture)    does another window lie over that part of the game?
  desktop(path)                the whole desktop as a PNG file
  render_size(), identity()    the game's own picture size; what changes with a restart or another window size
  running(), focus(), input_problem()
  Hands(), Clip(), offer(text), EscStop(callback), Pane(colour, clicks), wait_press(panes, seconds), watch_pad(...)
"""
from . import WINDOWS

if WINDOWS:
    from .windows import *  # noqa: F401, F403
else:
    from .linux import *  # noqa: F401, F403
