-- sieve
local function sieve(n)
  local is, out = {}, {}
  for i = 2, n do is[i] = true end
  for i = 2, n do
    if is[i] then
      out[#out + 1] = i
      for j = i * i, n, i do is[j] = false end
    end
  end
  return out
end
print(table.concat(sieve(60), " "))
-- quicksort
local function qsort(a, lo, hi)
  lo, hi = lo or 1, hi or #a
  if lo < hi then
    local p, i = a[hi], lo - 1
    for j = lo, hi - 1 do
      if a[j] <= p then i = i + 1; a[i], a[j] = a[j], a[i] end
    end
    a[i + 1], a[hi] = a[hi], a[i + 1]
    qsort(a, lo, i)
    qsort(a, i + 2, hi)
  end
  return a
end
print(table.concat(qsort({ 5, 3, 9, 1, 7, 2, 8 }), ","))
-- queue class
local Queue = {}
Queue.__index = Queue
function Queue.new() return setmetatable({ first = 1, last = 0, items = {} }, Queue) end
function Queue:push(v) self.last = self.last + 1; self.items[self.last] = v end
function Queue:pop()
  if self.first > self.last then return nil, "empty" end
  local v = self.items[self.first]
  self.items[self.first] = nil
  self.first = self.first + 1
  return v
end
local q = Queue.new()
for i = 1, 3 do q:push(i * i) end
while true do
  local v, err = q:pop()
  if not v then print("stop", err) break end
  print(v)
end
-- json-ish dump
local function dump(v, ind)
  ind = ind or ""
  if type(v) == "table" then
    local ks = {}
    for k in pairs(v) do ks[#ks + 1] = tostring(k) end
    table.sort(ks)
    local parts = {}
    for _, k in ipairs(ks) do
      local val = v[k]
      if val == nil then val = v[tonumber(k)] end
      parts[#parts + 1] = ind .. "  " .. k .. ": " .. dump(val, ind .. "  ")
    end
    return "{\n" .. table.concat(parts, "\n") .. "\n" .. ind .. "}"
  elseif type(v) == "string" then
    return '"' .. v:gsub('"', '\\"') .. '"'
  end
  return tostring(v)
end
print(dump({ a = 1, b = { true, false, "x\"y" }, c = {} }))
-- string work
local words = {}
for w in ("the quick brown fox the lazy dog the end"):gmatch("%a+") do words[w] = (words[w] or 0) + 1 end
local ks = {} for k in pairs(words) do ks[#ks + 1] = k end
table.sort(ks, function(a, b) if words[a] ~= words[b] then return words[a] > words[b] end return a < b end)
for i = 1, 3 do print(ks[i], words[ks[i]]) end
local function caesar(s, n)
  return (s:gsub("%a", function(c)
    local base = c:lower() == c and 97 or 65
    return string.char((c:byte() - base + n) % 26 + base)
  end))
end
print(caesar("Hello, World", 3), caesar(caesar("Hello, World", 3), -3))
local memo = setmetatable({}, { __mode = "k" })
local function fib(n) if n < 2 then return n end local m = memo[n] if m then return m end m = fib(n - 1) + fib(n - 2) memo[n] = m return m end
print(fib(50))
local function try(f, ...) local r = { pcall(f, ...) } if r[1] then return unpack(r, 2) end return "failed" end
print(try(function(a, b) return a + b, a * b end, 3, 4), (try(function() error("x") end)))
