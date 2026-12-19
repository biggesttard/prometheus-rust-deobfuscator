-- obfuscated by PrometheusRust leakd.fr

local function G(G)
local N,h={},{}
for G=2,G,1 do N[G]=true end
for Y=2,G,1 do
if N[Y]then
h[#h+1]=Y
for G=Y*Y,G,Y do N[G]=false end
 end
 end
 return h
 end
 print(table.concat(G(60)," "))
local function N(G,h,Y)
h,Y=h or 1,Y or#G
 if h<Y then
 local S,e=G[Y],h-1
 for N=h,Y-1,1 do
if G[N]<=S then e=e+1 G[e],G[N]=G[N],G[e]end
 end
G[e+1],G[Y]=G[Y],G[e+1]
N(G,h,e)
N(G,e+2,Y)
end
 return G
 end
 print(table.concat(N({5;3;9;1,7;2;8}),","))
local h={}
h.__index=h
 function h.new()return setmetatable({first=1;last=0,items={}},h)end
function h.push(G,N)G.last=G.last+1 G.items[G.last]=N end
function h.pop(G)
if G.first>G.last then return nil,"empty"end
local N=G.items[G.first]
G.items[G.first]=nil
G.first=G.first+1
return N
 end
 local Y=h.new()
for G=1,3,1 do Y:push(G*G)end
 while true do
 local G,N=Y:pop()
if not G then print("stop",N)break end
print(G)
end
local function S(G,N)
N=N or""
if type(G)=="table"then
local h={}
for G in pairs(G)do h[#h+1]=tostring(G)end
table.sort(h)
local Y={}
for h,e in ipairs(h)do
local s=G[e]
if s==nil then s=G[tonumber(e)]end
Y[#Y+1]=N..("  "..(e..(": "..S(s,N.."  "))))
end
 return"{\n"..(table.concat(Y,"\n")..("\n"..(N.."}")))
elseif
 type(G)=="string"
then
return"\""..(G:gsub("\"","\\\"").."\"")
end
 return tostring(G)
end
 print(S({a=1,b={true,false,"x\"y"},c={}}))
local e={}
for G in(("the quick brown fox the lazy dog the end")):gmatch("%a+")do e[G]=((e[G]or 0))+1 end
 local s={}for G in pairs(e)do s[#s+1]=G end
 table.sort(s,function(G,N)if e[G]~=e[N]then return e[G]>e[N]end return G<N end)
for G=1,3,1 do print(s[G],e[s[G]])end
 local function j(G,N)
return(G:gsub("%a",function(G)
local h=G:lower()==G and 97 or 65
 return string.char((((G:byte()-h)+N))%26+h)
end))
end
 print(j("Hello, World",3),j(j("Hello, World",3),-3))
local u=setmetatable({},{__mode="k"})
local function x(G)if G<2 then return G end local N=u[G]if N then return N end N=x(G-1)+x(G-2)u[G]=N return N end
 print(x(50))
local function T(G,...)local N={pcall(G,...)}if N[1]then return unpack(N,2)end return"failed"end
print(T(function(G,N)return G+N,G*N end,3,4),(T(function()error("x")end)))
--!prom-line-map 2:2,3:3,4:4,5:5,6:6,7:7,8:8,9:6,10:5,11:11,12:2,13:13,14:15,15:16,16:17,17:18,18:19,19:20,20:19,21:22,22:23,23:24,24:17,25:26,26:15,27:28,28:30,29:31,30:32,31:33,32:34,33:35,34:36,35:37,36:38,37:39,38:34,39:41,40:42,41:43,42:44,43:45,44:46,45:43,46:49,47:50,48:51,49:52,50:53,51:54,52:55,53:56,54:57,55:58,56:59,57:56,58:61,59:51,60:62,61:51,62:63,63:51,64:65,65:49,66:67,67:69,68:70,69:71,70:72,71:73,72:74,73:75,74:76,75:77,76:75,77:74,78:80,79:81,80:82,81:83,82:84,83:85