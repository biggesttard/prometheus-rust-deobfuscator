local t = {n = 1, list = {1, 2, 3}}
t.n += 5
t.n *= 2
t.list[2] -= 10
t["s"] = "a"
t.s ..= "b" .. t.n
print(t.n, t.list[2], t.s)
local x = 10
x += 1 x -= 2 x *= 3 x /= 9 x ^= 2 x %= 7
print(x)
local up = 1
local function bump() up += 1 return up end
print(bump(), bump(), up)
glob = 5 glob += 1 print(glob)
for i = 1, 10 do
  if i % 2 == 0 then continue end
  if i > 7 then break end
  print(i)
end
local n = 0
while n < 6 do
  n += 1
  if n == 2 then continue elseif n == 3 then print("three") continue end
  for k, v in pairs({n}) do if v == 4 then continue end print(k, v) end
end
repeat n -= 1 if n == 3 then continue end print("r", n) until n <= 1
local y = if n > 5 then "big" elseif n > 0 then "small" else "zero"
print(y, if n == 1 then "one" else "other")
local function pick(a) return if a then a else "none" end
print(pick(1), pick(nil), pick(false))
print((if true then 1 else 2) + 3)
local z = {a = if n then 1 else 2, if nil then 3 else 4}
print(z.a, z[1])
t.list[#t.list + 1] = 0 t.list[#t.list] += 7
print(t.list[4])
local s = `n is {n} and {x > 1}`
print(s)
