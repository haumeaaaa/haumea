-- Kawaii-sUNC live runner: reads the offline module tree from workspace/unc/kaiddd
-- and writes the captured report to workspace/unc/{live,run}.txt.
local g = getgenv()
local started = os.clock()

g.sUNCDebug = {
	printcheckpoints = false,
	delaybetweentests = 0,
	printtesttaken = false,
	printtesttimetaken = false,
	extradebugprints = false,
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

-- Treat the captured print as a native (C-like) function so the suite's
-- closure checks classify it correctly.
local ei = rawget(g, "__haumea_env_index")
if type(g.__haumea_mark_clike) == "function" then
	pcall(g.__haumea_mark_clike, cap)
end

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

local rf = readfile
local function fetch(path)
	return rf("unc/kaiddd/" .. path)
end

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

flush()
local total = os.clock() - started
local head = string.format("ok=%s run=%.1f err=%s total=%.1f lines=%d",
	tostring(ok), run_dt, tostring(err), total, #lines)
writefile("unc/run.txt", head .. "\n" .. table.concat(lines, "\n"))
writefile("unc/run_done.txt", head)
return head
