# Kill any frozen Roblox, relaunch the sUNC test place without proxy env, inject the
# Haumea daemon, and confirm it answers a ping. Prints "RELAUNCH PID=<pid> OK".
param(
    [int]$LoadWait = 16,
    [long]$PlaceId = 90441122676618
)

$ErrorActionPreference = 'Stop'
$tools = $PSScriptRoot
$py = if ($env:HAUMEA_PYTHON) { $env:HAUMEA_PYTHON } else { 'python' }

Add-Type @"
using System;
using System.Runtime.InteropServices;
public class HaumeaMin {
    [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
}
"@

function Minimize-Roblox {
    Get-Process RobloxPlayerBeta -ErrorAction SilentlyContinue | ForEach-Object {
        try {
            $h = $_.MainWindowHandle
            if ($h -ne [IntPtr]::Zero -and -not [HaumeaMin]::IsIconic($h)) {
                [HaumeaMin]::ShowWindowAsync($h, 6) | Out-Null
            }
        } catch {}
    }
}

Get-Process RobloxPlayerBeta -ErrorAction SilentlyContinue | ForEach-Object {
    try { Stop-Process -Id $_.Id -Force -ErrorAction Stop } catch {}
}
Start-Sleep -Seconds 2

foreach ($n in 'HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy') {
    Remove-Item "Env:$n" -ErrorAction SilentlyContinue
}
$t0 = Get-Date
Start-Process "roblox://placeId=$PlaceId"

$proc = $null
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 500
    $proc = Get-Process RobloxPlayerBeta -ErrorAction SilentlyContinue |
        Where-Object { $_.StartTime -gt $t0.AddSeconds(-2) } |
        Sort-Object StartTime -Descending | Select-Object -First 1
    if ($proc) { break }
}
if (-not $proc) { throw 'Roblox did not start' }
$pid2 = $proc.Id

# Keep the window minimized while it loads and while the daemon is injected.
for ($i = 0; $i -lt ($LoadWait * 4); $i++) {
    Minimize-Roblox
    Start-Sleep -Milliseconds 250
}

$inj = ''
for ($attempt = 1; $attempt -le 6; $attempt++) {
    $inj = & $py "$tools\_run.py" haumea_daemon.luau --pid $pid2 --timeout 40 2>&1 | Out-String
    if ($inj -match '"started": true' -or $inj -match '"ok": true') { break }
    Start-Sleep -Seconds 2
}
Write-Output ($inj.Trim())

$ok = $false
for ($i = 0; $i -lt 20; $i++) {
    Minimize-Roblox
    $ping = & $py "$tools\hcmd.py" _ping_cmd.luau 6 2>&1 | Out-String
    if ($ping -match '-> OK') { $ok = $true; break }
    Start-Sleep -Seconds 2
}
Write-Output ("last ping: " + $ping.Trim())
Write-Output ("RELAUNCH PID=$pid2 OK=$ok")
