local a, b = 1, 2
a, b = b, a
print(a, b)
local x, y, z = (function() return 1, 2, 3 end)()
print(x, y, z)
local p, q, r = 9, (function() return 1, 2, 3 end)()
print(p, q, r)
local only = (function() return 1, 2 end)()
print(only, (select("#", (function() return 1, 2 end)())), select("#", ((function() return 1, 2 end)())))
local u
print(u)
u = 5
print(u)
local n = nil
print(n == nil, not n, -a, #"abc", 2 ^ 3 ^ 2, (2 ^ 3) ^ 2, -2 ^ 2, (-2) ^ 2)
print(1 + 2 * 3 - 4 / 2, (1 + 2) * 3, 7 % 3, -7 % 3, 10 - (4 - 3), 10 - 4 - 3, 1 - -1)
print("a" .. "b" .. 1 .. 2, ("x"):rep(3), ("%d-%s"):format(5, "z"))
print(1 < 2, 2 <= 2, 3 > 4, 4 >= 5, "a" == "b", "a" ~= "b", not (1 == 2))
print(0.1, 1e100, 123456789012, 0xff, 1e-5, -0.5, 3.0, 2 ^ 53)
g1, g2 = 10, 20
g1, g2 = g2, g1
print(g1, g2)
do local a = 100; print(a, b) end
print(a)
local s = "line\nbreak\ttab \"quoted\" \\ back \0 nul \200\255"
print(#s, s:byte(1, -1))
local t = {}
t.x, t.y, t[1] = 1, 2, 3
t.x, t.y = t.y, t.x
print(t.x, t.y, t[1])
local i = 1
i, t[i] = i + 1, 20
print(i, t[1], t[2])
print(math.max(1, 5, 3), tostring(nil), type(print))
print(a and b, a or b, nil and 1, false or "d", a and false or "e", nil or false)
local and1 = a > 1 and "big" or "small"
print(and1, (a and b) and (nil or 7), not a and 1 or 2)
