local fs = {}
for i = 1, 3 do fs[i] = function() i = i + 1; return i end end
print(fs[1](), fs[1](), fs[2](), fs[3]())
local function counter(start)
  local n = start or 0
  return { inc = function(d) n = n + (d or 1); return n end, get = function() return n end }
end
local c1, c2 = counter(), counter(10)
c1.inc(); c1.inc(5); c2.inc()
print(c1.get(), c2.get())
local function fact(n) if n <= 1 then return 1 end return n * fact(n - 1) end
print(fact(10))
local even, odd
function even(n) if n == 0 then return true end return odd(n - 1) end
function odd(n) if n == 0 then return false end return even(n - 1) end
print(even(10), odd(7), even(7))
local k = 0
while k < 3 do k = k + 1; local j = k; fs[k] = function() j = j + k; return j end end
print(fs[1](), fs[2](), fs[3](), fs[1]())
local acc = {}
for _, v in ipairs({ "a", "b" }) do acc[#acc + 1] = function() return v end end
for key, v in pairs({ z = 1 }) do acc[#acc + 1] = function() return key .. v end end
print(acc[1](), acc[2](), acc[3]())
local function deep() local a = 1; return function() local b = a + 1; return function() a = a + b; return a, b end end end
local d = deep()()
print(d()); print(d())
repeat local z = k; fs[1] = function() z = z + 1; return z end until z > 0
print(fs[1](), fs[1]())
local function args(a, b) local f = function() a = a .. "!"; return a, b end; return f end
print(args("x", "y")())
local self_ref = {}
self_ref.f = function(n) if n == 0 then return "end" end return self_ref.f(n - 1) end
print(self_ref.f(3))
local x = 1
local function setx(v) x = v end
local function show() print("x", x) end
show() setx(5) show() x = x + 1 show()
print((function(...) local a, b = ... return b, a end)(1, 2))
