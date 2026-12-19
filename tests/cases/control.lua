for i = 1, 3 do print(i) end
for i = 10, 1, -3 do print(i) end
for i = 1, 0 do print("never") end
for i = 1, 2, 0.5 do io.write(i, " ") end print()
local n = 0
while n < 5 do n = n + 1; if n == 3 then break end; print("w", n) end
repeat local k = n; n = n - 1; print("r", k) until k <= 1
while true do n = n + 1 if n > 3 then break end end
print(n)
for i = 1, 3 do for j = 1, 3 do if j == 2 then break end print(i, j) end end
for i = 1, 4 do
  if i == 1 then print("one") elseif i == 2 then print("two") elseif i == 3 then else print("else", i) end
end
for i = 1, 3 do i = i * 2; print(i) end
local function f(x)
  if x < 0 then return "neg" end
  if x == 0 then return "zero" else if x > 100 then return "huge" end end
  while x > 10 do x = x - 10; if x == 13 then return "thirteen" end end
  return x
end
print(f(-1), f(0), f(500), f(33), f(25), f(3))
local function first(t) for i, v in ipairs(t) do return i, v end end
print(first({ "a", "b" }), first({}))
local function find(t, w) for k, v in pairs(t) do if v == w then return k end end return "none" end
print(find({ 5, 6, 7 }, 6), find({}, 1))
for k, v in next, { 10, 20 } do print(k, v) end
for w in ("a b c"):gmatch("%a") do io.write(w, ";") end print()
local function it(s, c) if c < s then return c + 1, c * c, "x" end end
for a, b, c in it, 3, 0 do print(a, b, c) end
for a in it, 2, 0 do print(a) end
for a, b in it, 3, 0 do if a == 2 then break end print(a, b) end
for a, b, c in it, 5, 0 do if a == 3 then break end print(a, b, c) end
repeat local done = true until done
repeat if n then break end until false
do return (function() for i = 1, 3 do while true do if i == 2 then return print("out", i) end break end end end)() end
