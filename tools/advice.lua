-- What a character lacks compared with a stage of a build plan, and what each piece would bring, by Path of Building.
-- Run by tools/advice.py from pob/src: XML=<build file> luajit ../../tools/advice.lua < stages.json > answer.json
-- stdin: [{passives: [ids], skills: [{id, supports: [ids]}]}], ids as in the game's .build files.
local here = debug.getinfo(1, "S").source:sub(2):match("(.*/)")
local out = io.stdout
print = function(...) io.stderr:write(table.concat({ ... }, " "), "\n") end -- stdout is for the answer
dofile(here .. "boot.lua")
ConPrintf = function() end
local json = require("dkjson")
local f = assert(io.open(os.getenv("XML"))); loadBuildFromXML(f:read("*a"), "advice"); f:close()
runCallback("OnFrame")
local stages = assert(json.decode(io.read("*a")))
local groups, spec = build.skillsTab.socketGroupList, build.spec
local calc = build.calcsTab:GetMiscCalculator()

local gems, nodes = {}, {}
for _, g in pairs(data.gems) do if g.gameId then gems[g.gameId] = gems[g.gameId] or g end end
for _, n in pairs(spec.nodes) do if n.stringId then nodes[n.stringId] = n end end

-- the skills that deal the damage: as in upgrade.lua
local skills, best = {}, 0
for i, g in ipairs(groups) do
  if g.enabled and g.source ~= "Default Attack" and g.set1 ~= false then
    local o = calc({ mainSocketGroup = i, weaponSet = 1 }, false, nil, true)
    skills[#skills + 1] = { i = i, dps = o.CombinedDPS or 0 }
    best = math.max(best, o.CombinedDPS or 0)
  end
end
for k = #skills, 1, -1 do if skills[k].dps < best / 4 or best == 0 then table.remove(skills, k) end end
local base = calc({ mainSocketGroup = skills[1] and skills[1].i, weaponSet = 1 }, false)

-- percent of damage, toughness and speed gained with an override
local function gain(override)
  local dmg, first = 0, nil
  for k, s in ipairs(skills) do
    local o = { mainSocketGroup = s.i, weaponSet = 1 }
    for key, v in pairs(override) do o[key] = v end
    o = calc(o, false, nil, k > 1)
    first = first or o
    dmg = dmg + 100 * ((o.CombinedDPS or 0) / s.dps - 1) / #skills
  end
  first = first or calc(override, false)
  return { damage = dmg, tough = 100 * (first.TotalEHP / base.TotalEHP - 1),
    speed = 100 * (first.EffectiveMovementSpeedMod - base.EffectiveMovementSpeedMod) }
end

local function passives(stage)
  local plan, missing, unknown = {}, 0, 0
  for _, id in ipairs(stage.passives) do
    local n = nodes[id]
    if n then plan[n.id] = n; if not spec.allocNodes[n.id] then missing = missing + 1 end else unknown = unknown + 1 end
  end
  -- shortest ways from what is allocated through the plan's own nodes
  local queue, from = {}, {}
  for id, n in pairs(spec.allocNodes) do queue[#queue + 1] = n; from[id] = false end
  local at = 1
  while queue[at] do
    for _, o in ipairs(queue[at].linked or {}) do
      if plan[o.id] and from[o.id] == nil then from[o.id] = queue[at]; queue[#queue + 1] = o end
    end
    at = at + 1
  end
  local list = {}
  for id, n in pairs(plan) do
    if not spec.allocNodes[id] and from[id] and (n.type == "Notable" or n.type == "Keystone") then
      local way, points, m = {}, 0, n
      while m do way[m] = true; points = points + 1; m = from[m.id]; if m and spec.allocNodes[m.id] then m = nil end end
      list[#list + 1] = { name = n.dn, points = points, stats = n.sd, ascendancy = n.ascendancyName, gain = gain({ addNodes = way }) }
    end
  end
  local outside, count = {}, 0
  for id, n in pairs(spec.allocNodes) do
    if not plan[id] and n.type ~= "ClassStart" and n.type ~= "AscendClassStart" then
      count = count + 1
      if n.type == "Notable" or n.type == "Keystone" then outside[#outside + 1] = n.dn end
    end
  end
  return { missing = missing, unknown = unknown, list = list, outside = outside, outsideCount = count }
end

local function family(name) return (name:gsub("%s+[IVX]+$", "")) end

local function skillsOf(stage)
  local list = {}
  for _, want in ipairs(stage.skills) do
    local g = gems[want.id]
    if g and not want.id:find("PlayerDefault") then
      local group, index
      for i, s in ipairs(groups) do
        local first = s.gemList[1]
        if first and first.gemData and first.gemData.gameId == want.id and not s.removed then group, index = s, i break end
      end
      local row = { skill = g.name, have = group ~= nil, add = {}, extra = {} }
      if group then
        local worn, planned = {}, {}
        for k = 2, #group.gemList do
          local x = group.gemList[k]
          if x.gemData then worn[x.gemData.gameId] = true end
        end
        local function dps() return calc({ mainSocketGroup = index, weaponSet = 1 }, false, nil, true).CombinedDPS or 0 end
        local before = dps()
        for _, id in ipairs(want.supports or {}) do
          planned[id] = true
          local s = gems[id]
          if s and not worn[id] then
            local old
            for k = 2, #group.gemList do
              local x = group.gemList[k]
              if x.gemData and family(x.gemData.name) == family(s.name) then old = k end
            end
            local new = { level = s.naturalMaxLevel or 1, quality = 0, count = 1, enabled = true, enableGlobal1 = true,
              enableGlobal2 = true, gemId = s.id, nameSpec = s.name, skillId = s.grantedEffectId, gemData = s }
            local at = old or #group.gemList + 1
            local was = group.gemList[at]
            group.gemList[at] = new
            local ok, after = pcall(dps)
            group.gemList[at] = was
            row.add[#row.add + 1] = { name = s.name, instead = was and was.gemData.name,
              gain = ok and before > 0 and 100 * (after / before - 1) or 0 }
            if was then planned[was.gemData.gameId] = true end
          end
        end
        for k = 2, #group.gemList do
          local x = group.gemList[k]
          if x.gemData and not planned[x.gemData.gameId] then row.extra[#row.extra + 1] = x.gemData.name end
        end
        row.supports = #group.gemList - 1
      end
      list[#list + 1] = row
    end
  end
  return list
end

local answer = { level = build.characterLevel, stages = {} }
for i, stage in ipairs(stages) do answer.stages[i] = { passives = passives(stage), skills = skillsOf(stage) } end
out:write(json.encode(answer))
