-- Haumea command daemon: polls workspace/daemon/seq.txt and runs cmd.luau in a
-- fresh thread, writing status to out.txt. Each command runs in its own thread so
-- a hung suite never blocks later commands.
local dir = "daemon/"
local function rd(p)
	local ok, v = pcall(readfile, p)
	if ok then return v end
	return nil
end
local function wr(p, v)
	pcall(writefile, p, v)
end

local last = rd(dir .. "seq.txt") or ""
wr(dir .. "beat.txt", "boot " .. tostring(os.clock()))
local busy = false

while true do
	task.wait(0.35)
	local seq = rd(dir .. "seq.txt")
	if seq and seq ~= last then
		last = seq
		local src = rd(dir .. "cmd.luau") or ""
		local chunk, cerr = loadstring(src, "@daemon_cmd")
		if not chunk then
			wr(dir .. "out.txt", seq .. "\nERR " .. tostring(cerr))
		else
			wr(dir .. "out.txt", seq .. "\nRUNNING")
			task.spawn(function()
				local ok, err = pcall(chunk)
				if ok then
					wr(dir .. "out.txt", seq .. "\nOK " .. tostring(err or ""))
				else
					wr(dir .. "out.txt", seq .. "\nERR " .. tostring(err))
				end
				wr(dir .. "beat.txt", "done " .. tostring(os.clock()))
			end)
		end
	end
end
