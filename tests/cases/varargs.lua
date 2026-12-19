local function cnt(...) return select("#", ...), ... end
print(cnt()) print(cnt(nil)) print(cnt(1, nil, 3, nil))
local function wrap(...) return (...) end
print(wrap(1, 2, 3), wrap())
local function tbl(...) local t = { ... } return #t, t[1] end
print(tbl("a", "b"))
local function mid(...) return { 0, ..., 9 }, { 0, ... } end
local a, b = mid(5, 6)
print(#a, a[2], a[3], #b, b[3])
local function pass(...) return cnt("p", ...) end
print(pass(1, 2, 3, 4, 5))
local function va(...) local x, y, z = ... ; return z, y, x end
print(va(1, 2, 3))
local function va2(a, ...) local n = ...; if a then return ..., a end return n end
print(va2(true, 7, 8)) print(va2(false, 7, 8))
local function sum(...) local s = 0 for _, v in ipairs({ ... }) do s = s + v end return s end
print(sum(1, 2, 3, 4), sum())
print(pcall(function(...) return ... end, 1, 2, 3))
local ok, e = pcall(function() error({ code = 5 }) end) print(ok, e.code)
local ok2, e2 = pcall(error, "msg", 0) print(ok2, e2)
print(select(2, "a", "b", "c"))
print((select(2, "a", "b", "c")))
print(unpack({ 1, 2, 3 }))
print(unpack({ 1, 2, 3 }), 10)
print(xpcall(function() return "fine", 2 end, print))
local co = coroutine.wrap(function(a) local b = coroutine.yield(a + 1) local c, d = coroutine.yield(b * 2) return c + d end)
print(co(1), co(10), co(3, 4))
print(string.format("%s %s", "x", tostring((cnt(1, 2)))), #{ cnt(1, 2) }, #{ (cnt(1, 2)) })
