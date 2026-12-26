-- Runs Kawaii-sUNC fully offline from workspace/unc/kaiddd, capturing print/warn
-- into live.txt (incremental) and run.txt (full report at the end).
local g = getgenv()
local started = os.clock()

g.sUNCDebug = {
	printcheckpoints = true,
	delaybetweentests = 0,
	printtesttaken = false,
	printtesttimetaken = false,
	extradebugprints = false,
	skipSubmit = true,
}
g["000PPP000"] = nil

local lines = {}
local function flush()
	pcall(writefile, "unc/live.txt", table.concat(lines, "\n"))
end

local function cap(...)
	local n = select("#", ...)
	local parts = {}
	for i = 1, n do
		parts[i] = tostring((select(i, ...)))
	end
	lines[#lines + 1] = string.format("%.2f ", os.clock() - started) .. table.concat(parts, " ")
	flush()
end

local oldp, oldw = rawget(g, "print"), rawget(g, "warn")
if type(g.__haumea_mark_clike) == "function" then
	pcall(g.__haumea_mark_clike, cap)
end

local ei = rawget(g, "__haumea_env_index")
local smt = rawget(g, "__haumea_script_env_mt")
local senv = getfenv()
if type(ei) == "table" and type(smt) == "table" then
	smt.__index = ei
	senv = setmetatable({}, smt)
end
rawset(senv, "print", cap)
rawset(senv, "warn", cap)
rawset(g, "print", cap)
rawset(g, "warn", cap)

local function grab_link()
	local ok, txt = pcall(function()
		local cg = game:GetService("CoreGui")
		local sg = cg:FindFirstChild("sUNC_melon_result", true)
		if not sg then return "" end
		local tb = sg:FindFirstChild("link_textbox", true)
		if not tb then return "" end
		return tostring(tb.Text)
	end)
	if ok then return txt end
	return "ERR " .. tostring(txt)
end

pcall(writefile, "unc/link.txt", "")
pcall(writefile, "unc/tamper.txt", "")

local rf = readfile
local function fetch(path)
	return rf("unc/kaiddd/" .. path)
end


local suite_done = false

local t_run = os.clock()
local ok, err = pcall(function()
	local src = fetch("main.lua")
	local chunk, cerr = loadstring(src, "@unc/kaiddd/main.lua")
	if not chunk then
		error("loadstring main.lua: " .. tostring(cerr), 0)
	end
	pcall(setfenv, chunk, senv)
	return chunk(fetch)
end)
local run_dt = os.clock() - t_run

pcall(writefile, "unc/link.txt", grab_link())

rawset(g, "print", oldp)
rawset(g, "warn", oldw)
flush()
local total = os.clock() - started
local head = string.format("ok=%s run=%.1f err=%s total=%.1f lines=%d",
	tostring(ok), run_dt, tostring(err), total, #lines)
writefile("unc/run.txt", head .. "\n" .. table.concat(lines, "\n"))
writefile("unc/run_done.txt", head)

suite_done = true
return head
