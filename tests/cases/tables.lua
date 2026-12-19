local t = { 1, 2, 3, x = 1, ["y z"] = 2, [10] = "ten", { nested = { deep = true } }, (function() return 4, 5 end)() }
print(#t, t.x, t["y z"], t[10], t[4].nested.deep, t[5], t[6])
local big = { 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30,
  31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, k = "v", 56 }
print(#big, big[50], big[51], big[56], big.k)
local M = {}
M.__index = M
function M.new(n) return setmetatable({ n = n }, M) end
function M:add(k) self.n = self.n + k; return self end
function M:get() return self.n end
function M.static(a, b) return a * b end
M.sub = { deep = {} }
function M.sub.deep.f(x) return x + 1 end
function M.sub.deep:g(x) return self == M.sub.deep, x end
local o = M.new(5)
print(o:add(3):add(4):get(), M.static(3, 4), M.sub.deep.f(1), M.sub.deep:g(2))
o.n = o.n + 1
o["n"] = o["n"] * 2
print(o.n, o:get())
local V = setmetatable({}, { __call = function(_, a) return a .. "!" end, __index = function(_, k) return k .. "?" end })
print(V("hi"), V.foo, V[1])
local keys = {}
for k in pairs({ a = 1, b = 2, c = 3 }) do keys[#keys + 1] = k end
table.sort(keys) print(table.concat(keys, ","))
table.sort(keys, function(a, b) return a > b end) print(table.concat(keys, ","))
local grid = {}
for i = 1, 3 do grid[i] = {} for j = 1, 3 do grid[i][j] = i * j end end
print(grid[2][3], #grid, grid[3][3])
grid[1][1], grid[2][2] = grid[2][2], grid[1][1]
print(grid[1][1], grid[2][2])
local self_t = { 1 } self_t = { self_t, self_t[1] } print(#self_t, self_t[1][1], self_t[2])
local e = {} e.a = 1 e.b = e.a + 1 e.c = { e.a, e.b } print(e.a, e.b, #e.c)
local w = {} w[1] = 5 w[2] = w[1] print(w[1], w[2])
table.insert(w, 9) print(#w, table.remove(w), #w)
print(next({})) print(#{ n = 1 }, ({ 5, 6 })[2], ({ a = { b = 3 } }).a.b)
local cfg = { name = "n", opts = { on = true, list = { 1, 2 }, cb = function(x) return x * 2 end } }
print(cfg.opts.cb(21), cfg.opts.list[2])
