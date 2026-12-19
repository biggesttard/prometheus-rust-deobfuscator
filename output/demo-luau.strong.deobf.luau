local tbl1 = {n = 1, list = {1, 2, 3}}
tbl1.n += 5
tbl1.n *= 2
tbl1.list[2] -= 10
tbl1.s = "a"
tbl1.s ..= "b" .. tbl1.n
print(tbl1.n, tbl1.list[2], tbl1.s)
local v1 = (9 * 3 / 9) ^ 2 % 7
print(v1)
local num1 = 1

local function fn1()
    num1 = num1 + 1
    return num1
end

print(fn1(), fn1(), num1)
glob = 5
glob = glob + 1
print(glob)
for i = 1, 10 do
    if i % 2 ~= 0 then
        if i > 7 then
            break
        end
        print(i)
    end
end
local num2 = 0
while num2 < 6 do
    num2 = num2 + 1
    if num2 ~= 2 then
        if num2 == 3 then
            print("three")
        else
            for k, v in pairs({num2}) do
                if v ~= 4 then
                    print(k, v)
                end
            end
        end
    end
end
repeat
    num2 = num2 - 1
    if num2 ~= 3 then
        print("r", num2)
    end
until num2 <= 1
local v2 = if num2 > 5 then "big" elseif num2 > 0 then "small" else "zero"
print(v2, if num2 == 1 then "one" else "other")

local function fn2(arg1)
    return if arg1 then arg1 else "none"
end

print(fn2(1), fn2(nil), fn2(false))
print((if true then 1 else 2) + 3)
local tbl2 = {a = if num2 then 1 else 2, if nil then 3 else 4}
print(tbl2.a, tbl2[1])
tbl1.list[#tbl1.list + 1] = 0
tbl1.list[#tbl1.list] += 7
print(tbl1.list[4])
local str1 = ("n is %* and %*"):format(num2, v1 > 1)
print(str1)
