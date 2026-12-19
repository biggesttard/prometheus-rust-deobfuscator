local env = getfenv()
env.added = 5
print(added, rawget(env, "added"))
local f = loadstring("return 1 + ...")
print(f(2))
print(type(debug), type(debug.traceback), type(setfenv), type(load))
local function where(n) return debug.getinfo and type(debug) or n end
print(where(1))
local s = table.sort
local t = { 3, 1, 2 } s(t) print(t[1], t[2], t[3])
local ok, msg = pcall(function() local x = nil; return x.y end)
print(ok, type(msg))
print(pcall(string.rep)) -- message of a C function
_G.zz = 1 print(zz)
