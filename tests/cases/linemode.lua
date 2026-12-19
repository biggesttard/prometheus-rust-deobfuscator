local pattern = "script:11: "
print(pattern, #pattern)
local ok, err = pcall(function() error("boom", 0) end)
print(ok, err)
local function check(v) assert(v, "must be set") return v end
print(check(5))
print(select("#", pcall(check, 1)))
for i = 1, 2 do print(i, debug ~= nil) end
