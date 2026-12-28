"""Windows: run a Lua script with the LuaJIT library that comes with Path of Building. desk.run_lua() starts it."""
import ctypes, os, sys
from pathlib import Path

RUNTIME = Path(__file__).resolve().parent.parent.parent / "pob" / "runtime"


def main():
    os.add_dll_directory(str(RUNTIME))
    lua = ctypes.CDLL(str(RUNTIME / "lua51.dll"))
    lua.luaL_newstate.restype = ctypes.c_void_p
    lua.lua_tolstring.restype = ctypes.c_char_p
    state = ctypes.c_void_p(lua.luaL_newstate())
    lua.luaL_openlibs(state)

    def fail():
        print((lua.lua_tolstring(state, -1, None) or b"?").decode(errors="replace"), file=sys.stderr, flush=True)
        sys.stderr.flush()
        os._exit(1)
    if lua.luaL_loadstring(state, f"arg = {{[0] = [[{sys.argv[1]}]]}}".encode()) or lua.lua_pcall(state, 0, 0, 0):  # as luajit.exe does
        fail()
    if lua.luaL_loadfile(state, sys.argv[1].encode()) or lua.lua_pcall(state, 0, 0, 0):
        fail()
    if lua.luaL_loadstring(state, b"io.stdout:flush()") or lua.lua_pcall(state, 0, 0, 0):
        fail()
    os._exit(0)


if __name__ == "__main__":
    main()
