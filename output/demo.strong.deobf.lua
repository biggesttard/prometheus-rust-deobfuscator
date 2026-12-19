local function fn1(arg1)
    local tbl1, tbl2 = {}, {}
    for i = 2, arg1 do
        tbl1[i] = true
    end
    for i = 2, arg1 do
        if tbl1[i] then
            tbl2[#tbl2 + 1] = i
            for j = i * i, arg1, i do
                tbl1[j] = false
            end
        end
    end
    return tbl2
end

print(table.concat(fn1(60), " "))

local function fn2(arg1, arg2, arg3)
    arg2, arg3 = arg2 or 1, arg3 or #arg1
    if arg2 < arg3 then
        local v1, v2 = arg1[arg3], arg2 - 1
        for i = arg2, arg3 - 1 do
            if arg1[i] <= v1 then
                v2 = v2 + 1
                arg1[v2], arg1[i] = arg1[i], arg1[v2]
            end
        end
        arg1[v2 + 1], arg1[arg3] = arg1[arg3], arg1[v2 + 1]
        fn2(arg1, arg2, v2)
        fn2(arg1, v2 + 2, arg3)
    end
    return arg1
end

print(table.concat(fn2({5, 3, 9, 1, 7, 2, 8}), ","))
local class1 = {}
class1.__index = class1

function class1.new()
    return setmetatable({first = 1, last = 0, items = {}}, class1)
end

function class1:push(arg1)
    self.last = self.last + 1
    self.items[self.last] = arg1
end

function class1:pop()
    if self.first > self.last then
        return nil, "empty"
    end
    local v3 = self.items[self.first]
    self.items[self.first] = nil
    self.first = self.first + 1
    return v3
end

local v4 = class1.new()
for i = 1, 3 do
    v4:push(i * i)
end
while true do
    local v5, v6 = v4:pop()
    if not v5 then
        print("stop", v6)
        break
    end
    print(v5)
end

local function fn3(arg1, arg2)
    arg2 = arg2 or ""
    if type(arg1) == "table" then
        local tbl3 = {}
        for k in pairs(arg1) do
            tbl3[#tbl3 + 1] = tostring(k)
        end
        table.sort(tbl3)
        local tbl4 = {}
        for i, v in ipairs(tbl3) do
            local v7 = arg1[v]
            if v7 == nil then
                v7 = arg1[tonumber(v)]
            end
            tbl4[#tbl4 + 1] = arg2 .. "  " .. v .. ": " .. fn3(v7, arg2 .. "  ")
        end
        return "{\n" .. table.concat(tbl4, "\n") .. "\n" .. arg2 .. "}"
    end
    if type(arg1) == "string" then
        return '"' .. arg1:gsub('"', '\\"') .. '"'
    end
    return tostring(arg1)
end

print(fn3({a = 1, b = {true, false, 'x"y'}, c = {}}))
local tbl5 = {}
for v in ("the quick brown fox the lazy dog the end"):gmatch("%a+") do
    tbl5[v] = (tbl5[v] or 0) + 1
end
local tbl6 = {}
for k in pairs(tbl5) do
    tbl6[#tbl6 + 1] = k
end
table.sort(tbl6, function(arg1, arg2)
    if tbl5[arg1] ~= tbl5[arg2] then
        return tbl5[arg1] > tbl5[arg2]
    end
    return arg1 < arg2
end)
for i = 1, 3 do
    print(tbl6[i], tbl5[tbl6[i]])
end

local function fn4(arg1, arg2)
    return (arg1:gsub("%a", function(arg3)
        local v8 = arg3:lower() == arg3 and 97 or 65
        return string.char((arg3:byte() - v8 + arg2) % 26 + v8)
    end))
end

print(fn4("Hello, World", 3), fn4(fn4("Hello, World", 3), -3))
local obj1 = setmetatable({}, {__mode = "k"})

local function fn5(arg1)
    if arg1 < 2 then
        return arg1
    end
    local v9 = obj1[arg1]
    if v9 then
        return v9
    end
    v9 = fn5(arg1 - 1) + fn5(arg1 - 2)
    obj1[arg1] = v9
    return v9
end

print(fn5(50))

local function fn6(arg1, ...)
    local tbl7 = {pcall(arg1, ...)}
    if tbl7[1] then
        return unpack(tbl7, 2)
    end
    return "failed"
end

print(fn6(function(arg1, arg2)
    return arg1 + arg2, arg1 * arg2
end, 3, 4), (fn6(function()
    error("x")
end)))
