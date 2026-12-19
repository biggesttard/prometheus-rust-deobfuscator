"""Code templates emitted by Prometheus-Rust, used for matching.

Based on Prometheus by Elias Oelschner, https://github.com/prometheus-lua/Prometheus
License: third_party/PROMETHEUS-RS-LICENSE

9999 stands for the randomised table keys."""

LINE_SHIM = r'''local __leakD_line_map = {[1]=1}
local __leakD_native_debug = debug
local __leakD_native_error = error
local __leakD_native_info = __leakD_native_debug and __leakD_native_debug.info
local __leakD_native_traceback = __leakD_native_debug and __leakD_native_debug.traceback
local function __leakD_line(l)
    local v = __leakD_line_map[l]
    if v then return v end
    return l
end
local function __leakD_trace(s)
    s = s:gsub(":(%d+):", function(n)
        local v = __leakD_line_map[tonumber(n)]
        if v then return ":" .. v .. ":" end
        return ":" .. n .. ":"
    end)
    return (s:gsub(":(%d+) ", function(n)
        local v = __leakD_line_map[tonumber(n)]
        if v then return ":" .. v .. " " end
        return ":" .. n .. " "
    end))
end
local function __leakD_info(...)
    local a = {n = select("#", ...), ...}
    local first = a[1]
    if type(first) == "number" then
        if first == 0 then
            local o = a[2]
            if type(o) ~= "string" then return __leakD_native_info(...) end
            local r = {}
            for i = 1, #o do
                local c = o:sub(i, i)
                if c == "n" then r[i] = "info"
                elseif c == "s" then r[i] = "[C]"
                elseif c == "l" then r[i] = -1
                elseif c == "f" then r[i] = __leakD_info
                elseif c == "a" then r[i] = 0
                else r[i] = nil end
            end
            return unpack(r, 1, #o)
        end
        if first < 0 then
            return __leakD_native_info(unpack(a, 1, a.n))
        end
        a[1] = first + 1
    end
    local r = {n = select("#", __leakD_native_info(unpack(a, 1, a.n))), __leakD_native_info(unpack(a, 1, a.n))}
    local o = nil
    if type(a[2]) == "string" then o = a[2] elseif type(a[3]) == "string" then o = a[3] end
    if o then
        for i = 1, #o do
            if o:sub(i, i) == "l" and type(r[i]) == "number" then
                r[i] = __leakD_line(r[i])
            end
        end
        local n = #o
        if o:find("a") then n = n + 1 end
        return unpack(r, 1, n)
    end
    return unpack(r, 1, r.n)
end
local function __leakD_traceback(...)
    local a = {n = select("#", ...), ...}
    local result
    if type(a[1]) == "thread" then
        result = __leakD_native_traceback(unpack(a, 1, a.n))
    else
        local msg = a[1]
        local level = a[2]
        if level == nil then level = 2 else level = level + 1 end
        result = __leakD_native_traceback(msg, level)
    end
    return __leakD_trace(result)
end
local __leakD_debug = __leakD_native_debug and setmetatable({info = __leakD_info, traceback = __leakD_traceback}, {__index = __leakD_native_debug}) or __leakD_native_debug
local __leakD_native_pcall = pcall
local __leakD_pack = function(...) return {n = select("#", ...), ...} end
local function __leakD_trace_runtime(s)
    return (s:gsub(":(%d+):", function(n)
        local k = tonumber(n)
        local v = __leakD_line_map[k]
        if v and k > 1 then return ":" .. v .. ":" end
        return ":" .. n .. ":"
    end))
end
local function __leakD_pcall(f, ...)
    local r = __leakD_pack(__leakD_native_pcall(f, ...))
    if not r[1] and type(r[2]) == "string" then
        r[2] = __leakD_trace_runtime(r[2])
    end
    return unpack(r, 1, r.n)
end
local __leakD_native_assert = assert
local function __leakD_assert(c, ...)
    if not c then
        local n = select("#", ...)
        local m = n > 0 and ... or "assertion failed!"
        if type(m) == "string" and __leakD_native_info then
            local ln = __leakD_native_info(2, "l")
            local src = __leakD_native_info(2, "s")
            if type(ln) == "number" and type(src) == "string" then
                return __leakD_native_error(src .. ":" .. __leakD_line(ln) .. ": " .. m, 0)
            end
        end
        return __leakD_native_error(m, 0)
    end
    return __leakD_native_assert(c, ...)
end
local function __leakD_error(m, l)
    if type(m) == "string" and l ~= 0 and __leakD_native_info then
        local lv = (l or 1) + 1
        local ln = __leakD_native_info(lv, "l")
        local src = __leakD_native_info(lv, "s")
        if src == "[C]" or src == nil then
            return __leakD_native_error(m, 0)
        end
        if type(ln) == "number" and type(src) == "string" then
            m = src .. ":" .. __leakD_line(ln) .. ": " .. m
        end
        return __leakD_native_error(m, 0)
    end
    return __leakD_native_error(m, l)
end
'''

# VM opcode handlers: R registers, K constants, U upvalues, F frame, V varargs
HANDLERS = {
    "Load": r"""R[a] = K[b]""",
    "Nil": r"""R[a] = nil""",
    "Move": r"""R[a] = R[b]""",
    "Clear": r"""R[a] = nil""",
    "Cell": r"""x = R[b]
R[a] = nil
R[a] = { x }""",
    "GetCell": r"""R[a] = R[b][1]""",
    "SetCell": r"""R[a][1] = R[b]""",
    "GetUp": r"""R[a] = U[b][1]""",
    "SetUp": r"""U[a][1] = R[b]""",
    "Global": r"""if nativeGetfenv and not F[1] then F[1] = nativeGetfenv(F[2]) end
R[a] = nil
R[a] = F[1][K[b]]""",
    "GlobalV": r"""if nativeGetfenv and not F[1] then F[1] = nativeGetfenv(F[2]) end
x = F[1][K[b]]
if x == nativeGetfenv then x = S.getfenv
elseif x == nativeSetfenv then x = S.setfenv
elseif x == nativeLoadstring then x = S.loadstring
elseif x == nativeDebug then x = S.debug
elseif x == nativePcall then x = S.pcall
elseif x == nativeXpcall then x = S.xpcall
elseif x == nativeError then x = S.error
elseif x == nativeAssert then x = S.assert
end
R[a] = x""",
    "SetGlobal": r"""if nativeGetfenv and not F[1] then F[1] = nativeGetfenv(F[2]) end
F[1][K[a]] = R[b]""",
    "IterCheck": r"""x = R[a]
y = type(x)
if y == "number" or y == "string" or y == "boolean" then
    nativeError("attempt to iterate over a " .. y .. " value", 2)
end""",
    "GetTable": r"""if a ~= b and a ~= c then R[a] = nil end
R[a] = R[b][R[c]]""",
    "GetSort": r"""R[a] = S.sort""",
    "CheckMethod": r"""x = R[a]
if x == nil then
    y = R[b]
    z = R[c]
    if type(y) == "table" or type(y) == "string" or type(y) == "userdata" then
        nativeError("attempt to call missing method '" .. z .. "' of " .. type(y), 2)
    end
end""",
    "SetTable": r"""R[a][R[b]] = R[c]""",
    "Table": r"""R[a] = nil
R[a] = {}""",
    "Expand": r"""if type(c) == "table" then
    for y = 1, #c do
        R[a][b + y - 1] = R[c[y]]
    end
else
    x = R[c]
    for y = 1, x[9999] do
        R[a][b + y - 1] = x[y]
    end
end""",
    "Args": r"""x = { [9999] = 0 }
for _, y in nativeIpairs(b) do
    x[9999] = x[9999] + 1
    x[x[9999]] = R[y]
end
if c ~= 0 then
    y = R[c]
    for d = 1, y[9999] do
        x[9999] = x[9999] + 1
        x[x[9999]] = y[d]
    end
end
R[a] = x""",
    "Take": r"""R[a] = R[b][c]""",
    "Vararg": r"""R[a] = V""",
    "Return": r"""x = R[a]
F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
return nativeUnpack(x, 1, x[9999])""",
    "Closure": r"""x = (P[9999] or {})[b]
local __c = x[9999]
y = {}
if __c then
    for d = 1, #__c do
        local cap = __c[d]
        if cap < 0 then y[d] = U[-cap] else y[d] = R[cap] end
    end
end
if nativeGetfenv and not F[1] then F[1] = nativeGetfenv(F[2]) end
R[a] = make(x, y, F[1])""",
    "Jmp": r"""pc = a""",
    "JFalse": r"""x = R[a]; R[a] = nil; if not x then pc = b end""",
    "JTrue": r"""x = R[a]; R[a] = nil; if x then pc = b end""",
    "Add": r"""R[a] = R[b] + R[c]""",
    "AddSub": r"""R[a] = R[b] + R[c]
R[a] = R[a] - R[d]""",
    "Sub": r"""R[a] = R[b] - R[c]""",
    "Mul": r"""R[a] = R[b] * R[c]""",
    "Div": r"""R[a] = R[b] / R[c]""",
    "IDiv": r"""R[a] = R[b] // R[c]""",
    "Mod": r"""R[a] = R[b] % R[c]""",
    "Pow": r"""R[a] = R[b] ^ R[c]""",
    "Concat": r"""R[a] = R[b] .. R[c]""",
    "Lt": r"""R[a] = R[b] < R[c]""",
    "Le": r"""R[a] = R[b] <= R[c]""",
    "Gt": r"""R[a] = R[b] > R[c]""",
    "Ge": r"""R[a] = R[b] >= R[c]""",
    "Eq": r"""R[a] = R[b] == R[c]""",
    "Ne": r"""R[a] = R[b] ~= R[c]""",
    "Not": r"""R[a] = not R[b]""",
    "Neg": r"""R[a] = -R[b]""",
    "Len": r"""R[a] = #R[b]""",
    "ForPrep": r"""x = nativeTonumber(R[a])
if x == nil then nativeError("invalid 'for' initial value (number expected, got " .. type(R[a]) .. ")", 0) end
R[a] = x
x = nativeTonumber(R[b])
if x == nil then nativeError("invalid 'for' limit (number expected, got " .. type(R[b]) .. ")", 0) end
R[b] = x
x = nativeTonumber(R[c])
if x == nil then nativeError("invalid 'for' step (number expected, got " .. type(R[c]) .. ")", 0) end
R[c] = x""",
    "ForCheck": r"""if R[d] ~= R[d] then
    R[a] = false
elseif R[d] > 0 then
    R[a] = R[b] <= R[c]
else
    R[a] = R[b] >= R[c]
end""",
    "ForNext": r"""if c == 0 then
    x = R[a] + 1
    R[a] = x
    if x <= R[b] then pc = d end
else
    x = R[a] + R[c]
    R[a] = x
    if x ~= x then
    elseif R[c] ~= R[c] then
    elseif R[c] > 0 then
        if x <= R[b] then pc = d end
    else
        if x >= R[b] then pc = d end
    end
end""",
    "IterNext": r"""x = R[a]
y = R[b]
z = R[c]
local __v1, __v2
if nativeNext and x == nativeNext then
    __v1, __v2 = nativeNext(y, z)
elseif nativeGetfenv and x == nativeGetfenv and (y == nil or y == 1) then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    __v1, __v2 = F[1], nil
else
    local __p = fnProto[x]
    local __n = __p == nil and not vmHelpers[x]
    local __base
    if __p ~= nil then
        __base = st.argc or 0
        st.argc = __base + 2
        if st.argc > 1000000 then nativeError("too many results to unpack", 2) end
    end
    if __n then F[5] = (F[5] or 0) + 1 end
    __v1, __v2 = x(y, z)
    if __n then F[5] = F[5] - 1 end
    if __base then st.argc = __base end
end
if __v1 == nil then
    pc = d[1]
else
    R[c] = __v1
    x = d[2]
    if x < 0 then R[-x] = { __v1 } else R[x] = __v1 end
    x = d[3]
    if x < 0 then R[-x] = { __v2 } else R[x] = __v2 end
    if d[4] ~= 0 then pc = d[4] end
end""",
    "Call": r"""x, y = R[b], R[c]
if a ~= 0 then R[a] = nil end
if nativeGetfenv and x == nativeGetfenv and (y[9999] == 0 or y[1] == nil or y[1] == 1) then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    if d == -1 then
        R[a] = { [9999] = 1, F[1] }
    elseif d == 1 then
        R[a] = F[1]
    end
else
    local __n = fnProto[x] == nil and not vmHelpers[x]
    local __base, __na
    if fnProto[x] ~= nil then
        __base = st.argc or 0
        __na = y[9999]
        st.argc = __base + __na
        if st.argc > 1000000 then nativeError("too many results to unpack", 2) end
    end
    if __n then F[5] = (F[5] or 0) + 1 end
    if d == -1 then
        R[a] = pack(x(nativeUnpack(y, 1, y[9999])))
    elseif d == 1 then
        R[a] = x(nativeUnpack(y, 1, y[9999]))
    else
        x(nativeUnpack(y, 1, y[9999]))
    end
    if __n then F[5] = F[5] - 1 end
    if __base then st.argc = __base end
end""",
    "TailCall": r"""x, y = R[a], R[b]
if nativeGetfenv and x == nativeGetfenv and (y[9999] == 0 or y[1] == nil or y[1] == 1) then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    local __e = F[1]
    F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
    return __e
end
if x == F[2] then
    local nR, nV = bindParams(P, nativeUnpack(y, 1, y[9999]))
    R, V = nR, nV
    pc = 1
else
    if fnProto[x] == nil and not vmHelpers[x] then F[5] = (F[5] or 0) + 1 end
    local __r = pack(x(nativeUnpack(y, 1, y[9999])))
    F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
    return nativeUnpack(__r, 1, __r[9999])
end""",
    "ClearS": r"""for x = 1, #a do
    R[a[x]] = nil
end""",
    "Return0": r"""F[1] = nil; F[2] = nil; F[3] = nil; st.n = base; return""",
    "Return1": r"""F[1] = nil; F[2] = nil; F[3] = nil; st.n = base; return R[a]""",
    "Return2": r"""F[1] = nil; F[2] = nil; F[3] = nil; st.n = base; return R[a], R[b]""",
    "Return3": r"""F[1] = nil; F[2] = nil; F[3] = nil; st.n = base; return R[a], R[b], R[c]""",
    "Call0": r"""x = R[b]
if a ~= 0 then R[a] = nil end
if nativeGetfenv and x == nativeGetfenv then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    if d == -1 then
        R[a] = { [9999] = 1, F[1] }
    elseif d == 2 then
        R[a], R[a + 1] = F[1], nil
    elseif d == 1 then
        R[a] = F[1]
    end
else
    local __p = fnProto[x]
    local __n = __p == nil and not vmHelpers[x]
    if __n then F[5] = (F[5] or 0) + 1 end
    if d == -1 then
        R[a] = pack(x())
    elseif d == 2 then
        R[a], R[a + 1] = x()
    elseif d == 1 then
        R[a] = x()
    else
        x()
    end
    if __n then F[5] = F[5] - 1 end
end""",
    "TailCall0": r"""x = R[a]
if nativeGetfenv and x == nativeGetfenv then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    local __e = F[1]
    F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
    return __e
end
if x == F[2] then
    local nR, nV = bindParams(P)
    R, V = nR, nV
    pc = 1
else
    if fnProto[x] == nil and not vmHelpers[x] then F[5] = (F[5] or 0) + 1 end
    local __r = pack(x())
    F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
    return nativeUnpack(__r, 1, __r[9999])
end""",
    "Call1": r"""x = R[b]
if a ~= 0 then R[a] = nil end
if nativeGetfenv and x == nativeGetfenv and (R[c[1]] == nil or R[c[1]] == 1) then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    if d == -1 then
        R[a] = { [9999] = 1, F[1] }
    elseif d == 2 then
        R[a], R[a + 1] = F[1], nil
    elseif d == 1 then
        R[a] = F[1]
    end
else
    local __p = fnProto[x]
    local __n = __p == nil and not vmHelpers[x]
    if __n then F[5] = (F[5] or 0) + 1 end
    if d == -1 then
        R[a] = pack(x(R[c[1]]))
    elseif d == 2 then
        R[a], R[a + 1] = x(R[c[1]])
    elseif d == 1 then
        R[a] = x(R[c[1]])
    else
        x(R[c[1]])
    end
    if __n then F[5] = F[5] - 1 end
end""",
    "TailCall1": r"""x = R[a]
if nativeGetfenv and x == nativeGetfenv and (R[b[1]] == nil or R[b[1]] == 1) then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    local __e = F[1]
    F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
    return __e
end
if x == F[2] then
    local nR, nV = bindParams(P, R[b[1]])
    R, V = nR, nV
    pc = 1
else
    if fnProto[x] == nil and not vmHelpers[x] then F[5] = (F[5] or 0) + 1 end
    local __r = pack(x(R[b[1]]))
    F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
    return nativeUnpack(__r, 1, __r[9999])
end""",
    "Call2": r"""x = R[b]
if a ~= 0 then R[a] = nil end
if nativeGetfenv and x == nativeGetfenv and (R[c[1]] == nil or R[c[1]] == 1) then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    if d == -1 then
        R[a] = { [9999] = 1, F[1] }
    elseif d == 2 then
        R[a], R[a + 1] = F[1], nil
    elseif d == 1 then
        R[a] = F[1]
    end
else
    local __p = fnProto[x]
    local __n = __p == nil and not vmHelpers[x]
    if __n then F[5] = (F[5] or 0) + 1 end
    if d == -1 then
        R[a] = pack(x(R[c[1]], R[c[2]]))
    elseif d == 2 then
        R[a], R[a + 1] = x(R[c[1]], R[c[2]])
    elseif d == 1 then
        R[a] = x(R[c[1]], R[c[2]])
    else
        x(R[c[1]], R[c[2]])
    end
    if __n then F[5] = F[5] - 1 end
end""",
    "TailCall2": r"""x = R[a]
if nativeGetfenv and x == nativeGetfenv and (R[b[1]] == nil or R[b[1]] == 1) then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    local __e = F[1]
    F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
    return __e
end
if x == F[2] then
    local nR, nV = bindParams(P, R[b[1]], R[b[2]])
    R, V = nR, nV
    pc = 1
else
    if fnProto[x] == nil and not vmHelpers[x] then F[5] = (F[5] or 0) + 1 end
    local __r = pack(x(R[b[1]], R[b[2]]))
    F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
    return nativeUnpack(__r, 1, __r[9999])
end""",
    "Call3": r"""x = R[b]
if a ~= 0 then R[a] = nil end
if nativeGetfenv and x == nativeGetfenv and (R[c[1]] == nil or R[c[1]] == 1) then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    if d == -1 then
        R[a] = { [9999] = 1, F[1] }
    elseif d == 2 then
        R[a], R[a + 1] = F[1], nil
    elseif d == 1 then
        R[a] = F[1]
    end
else
    local __p = fnProto[x]
    local __n = __p == nil and not vmHelpers[x]
    if __n then F[5] = (F[5] or 0) + 1 end
    if d == -1 then
        R[a] = pack(x(R[c[1]], R[c[2]], R[c[3]]))
    elseif d == 2 then
        R[a], R[a + 1] = x(R[c[1]], R[c[2]], R[c[3]])
    elseif d == 1 then
        R[a] = x(R[c[1]], R[c[2]], R[c[3]])
    else
        x(R[c[1]], R[c[2]], R[c[3]])
    end
    if __n then F[5] = F[5] - 1 end
end""",
    "TailCall3": r"""x = R[a]
if nativeGetfenv and x == nativeGetfenv and (R[b[1]] == nil or R[b[1]] == 1) then
    if not F[1] then F[1] = nativeGetfenv(F[2]) end
    local __e = F[1]
    F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
    return __e
end
if x == F[2] then
    local nR, nV = bindParams(P, R[b[1]], R[b[2]], R[b[3]])
    R, V = nR, nV
    pc = 1
else
    if fnProto[x] == nil and not vmHelpers[x] then F[5] = (F[5] or 0) + 1 end
    local __r = pack(x(R[b[1]], R[b[2]], R[b[3]]))
    F[1] = nil; F[2] = nil; F[3] = nil; st.n = base
    return nativeUnpack(__r, 1, __r[9999])
end""",
    # the same handler after the interpreter itself went through a VM
    "ForNext~": r"""if c == 0 then
    x = R[a]
    x = x + 1
    R[a] = x
    if x <= R[b] then pc = d end
else
    x = R[a] + R[c]
    R[a] = x
    if x == x then
        if R[c] == R[c] then
            if R[c] > 0 then
                if x <= R[b] then pc = d end
            else
                if x >= R[b] then pc = d end
            end
        end
    end
end""",
}
