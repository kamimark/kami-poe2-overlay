-- A character as the PoE2 API sends it -> a Path of Building file, by Path of Building's own import.
-- Run by tools/poe_account.py from pob/src: luajit ../../tools/import_char.lua < character.json > build.xml
local here = debug.getinfo(1, "S").source:sub(2):match("(.*/)")
local out, say = io.stdout, print
print = function(...) io.stderr:write(table.concat({ ... }, " "), "\n") end -- stdout is for the build
dofile(here .. "boot.lua")
ConPrintf = function() end
local json = require("dkjson")
local char = assert(json.decode(io.read("*a")), "no character").character
newBuild()
build.importTab:ImportPassiveTreeAndJewels(char)
build.importTab:ImportItemsAndSkills(char)
runCallback("OnFrame")
assert(build.spec.curAscendClassName or build.spec.curClassName, "no class")
out:write(build:SaveDB("export"))
