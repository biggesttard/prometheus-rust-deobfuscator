local function same(...) return ... end
local function twice()
    local s = same("ab")
    print(s, s)
    local n = same(3)
    print(n * n, n == n)
    local t = same("xyx")
    return t:find(t), t .. t
end
print(twice())
local rep = same("ab")
print(rep:rep(#rep), rep)
local only = same("a")
print(only:gsub(only, only))
