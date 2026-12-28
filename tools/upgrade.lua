-- What the character of an exported Path of Building file gains or loses by wearing each of some items.
-- Run by tools/upgrade.py from pob/src: XML=<build file> luajit ../../tools/upgrade.lua < items
-- stdin: item texts as copied in the game, separated by the byte 0x1e.
-- stdout, tab separated: "BASE", the character; then per item "ITEM", its number, and per slot it fits a line "SLOT".
local here = debug.getinfo(1, "S").source:sub(2):match("(.*/)")
dofile(here .. "boot.lua")
local f = assert(io.open(os.getenv("XML"))); loadBuildFromXML(f:read("*a"), "upgrade"); f:close()
runCallback("OnFrame")

local tab = build.itemsTab
local calc = build.calcsTab:GetMiscCalculator()
local ATTR = { "Str", "Dex", "Int" }
local STATS = { "TotalEHP", "Life", "EnergyShield", "Mana", "FireResist", "ColdResist", "LightningResist", "ChaosResist",
  "EffectiveMovementSpeedMod", "Str", "ReqStr", "Dex", "ReqDex", "Int", "ReqInt" }

-- the skills that deal the damage with the main weapons: not the plain weapon attack, nothing far below the best
local skills, best = {}, 0
for i, g in ipairs(build.skillsTab.socketGroupList) do
  if g.enabled and g.source ~= "Default Attack" and g.set1 ~= false then
    local dps = calc({ mainSocketGroup = i, weaponSet = 1 }, false, nil, true).CombinedDPS or 0
    skills[#skills + 1] = { i = i, dps = dps, name = g.gemList[1] and g.gemList[1].nameSpec }
    best = math.max(best, dps)
  end
end
for k = #skills, 1, -1 do if skills[k].dps < best / 4 or best == 0 then table.remove(skills, k) end end

local function measure(slotName, item)
  local out, gain = nil, 0
  for k, s in ipairs(skills) do
    local o = calc({ repSlotName = slotName, repItem = item, mainSocketGroup = s.i, weaponSet = 1 }, false, nil, k > 1)
    out = out or o
    gain = gain + ((o.CombinedDPS or 0) / s.dps - 1) / #skills
  end
  out = out or calc({ repSlotName = slotName, repItem = item, weaponSet = 1 }, false)
  local row = { string.format("dps=%.5f", gain) }
  for _, name in ipairs(STATS) do row[#row + 1] = string.format("%s=%.4f", name, out[name] or 0) end
  return table.concat(row, "\t")
end

local names = {}
for _, s in ipairs(skills) do names[#names + 1] = s.name end
print("BASE\tlevel=" .. build.characterLevel .. "\tskills=" .. table.concat(names, ", ") .. "\t" .. measure())

local n = 0
for raw in (io.read("*a") .. "\30"):gmatch("(.-)\30") do
  n = n + 1
  local ok, item = pcall(function() return new("Item"):Item(raw) end)
  if ok and item.base and not item.base.flask and not item.base.charm and item.base.type ~= "Jewel" then
    item:BuildModList()
    print("ITEM\t" .. n .. "\tlevel=" .. (item.requirements and item.requirements.level or 0))
    for slotName, slot in pairs(tab.slots) do
      if (slot.weaponSet or 1) == 1 and not slot.inactive and not slotName:find("Flask") and not slotName:find("Charm")
          and tab:IsItemValidForSlot(item, slotName) and (slot.weaponSet or slot.shown()) then
        local done, row = pcall(measure, slotName, item)
        local worn = tab.items[slot.selItemId]
        if done then print("SLOT\t" .. n .. "\tslot=" .. slotName .. "\tworn=" .. (worn and worn.name or "nothing") .. "\t" .. row)
        else io.stderr:write(n, " ", slotName, " ", row, "\n") end
      end
    end
  else
    print("NONE\t" .. n .. "\t" .. (ok and "not gear" or tostring(item)))
  end
end
