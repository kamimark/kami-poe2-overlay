local function readsrc(p)
  local f, err = io.open(p, "rb"); if not f then return nil, err end
  local s = f:read("*a"); f:close()
  return (s:gsub("^#[^\n]*", ""))
end
local _loadfile = loadfile
function loadfile(p, ...)
  if not p then return _loadfile() end
  local s, err = readsrc(p); if not s then return nil, err end
  return loadstring(s, "@"..p)
end
function dofile(p)
  local fn = assert(loadfile(p)); return fn()
end
-- make require use the stripping loader too
table.insert(package.loaders, 2, function(name)
  local p = package.searchpath and package.searchpath(name, package.path)
  if not p then
    for tmpl in package.path:gmatch("[^;]+") do
      local c = tmpl:gsub("%?", (name:gsub("%.", "/")))
      local f = io.open(c); if f then f:close(); p = c; break end
    end
  end
  if p then return assert(loadfile(p)) end
end)
dofile("HeadlessWrapper.lua")
