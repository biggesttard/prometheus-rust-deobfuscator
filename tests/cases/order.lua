local log = {}
local function t(n, v) log[#log + 1] = n; if v == nil then return n end return v end
local function flush() print(table.concat(log, " ")) log = {} end
local r = t(1) + t(2) * t(3) - t(4) flush()
local tb = { t("a"), k = t("b"), t("c"), [t("d")] = t("e"), t("f") } flush()
tb[t("i", 1)], tb[t("j", 2)] = t("x"), t("y") flush()
print(tb[1], tb[2])
print(t(1), t(2), t(3)) flush()
print(t(1, false) and t(2) or t(3)) flush()
print((t(1) and t(2)) and (t(3, false) or t(4))) flush()
print(t(1, false) and (t(2) or t(3)) or (t(4, false) or t(5))) flush()
if t(1) == t(2) or t(3) == 3 and not (t(4, false)) then print("yes") end flush()
local a = t("p") local b = t("q") print(b, a) flush()
local c = t("c1") t("c2") print(c) flush()
local x = 1
local function setx() x = x + 1 return x end
print(x, setx(), x) print(x + setx() * x)
local y = x setx() print(y, x)
local obj = { v = 1 } function obj:m(...) self.v = self.v + 1 return self.v, ... end
print(obj.v, obj:m(obj.v), obj.v)
print(obj:m(obj:m(obj:m())))
local u, v = x, setx() print(u, v)
u, v = v, u print(u, v)
local i = 1 local arr = { 10, 20, 30 }
i, arr[i] = 3, 99 print(i, arr[1], arr[3])
local s = "" for k = 1, 3 do s = s .. t(k) .. (k < 3 and "," or ".") end print(s) flush()
while t("w", #log < 5) do t("body") end flush()
repeat local z = t("rep") until t("u", #log > 4) and z flush()
for q = t("s", 1), t("l", 3), t("st", 1) do t(q) end flush()
for k, v2 in t("pairs", pairs)(t("arg", { 5 })) do t(k) t(v2) end flush()
local n1 = #log local m = n1 + 1 t("z") print(n1, m, #log)
local val = (t(1, nil) or { 7 }) print(type(val)) flush()
return t("ret")
