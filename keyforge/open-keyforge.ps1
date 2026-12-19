# KeyForge launcher (desktop shortcut target).
# Ensures the official KeyForge server is running on 127.0.0.1:4174, then opens
# the generator in the default browser. If the server is already healthy it
# only opens the page; otherwise it starts node server.mjs hidden from this
# folder and waits for /api/health before opening the browser.

$ErrorActionPreference = 'Stop'
$url = 'http://127.0.0.1:4174/'
$health = 'http://127.0.0.1:4174/api/health'
$appDir = $PSScriptRoot

function Test-KeyForge {
    try {
        $res = Invoke-WebRequest -Uri $health -UseBasicParsing -TimeoutSec 2
        return ($res.StatusCode -eq 200 -and $res.Content -match '"app"\s*:\s*"keyforge"')
    } catch {
        return $false
    }
}

function Show-LaunchError([string]$message) {
    try {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show($message, 'KeyForge', [System.Windows.MessageBoxButton]::OK, [System.Windows.MessageBoxImage]::Error) | Out-Null
    } catch {
        # No interactive desktop: the non-zero exit code is the signal.
    }
}

if (-not (Test-KeyForge)) {
    $node = $null
    $bundled = Join-Path $appDir 'node\node.exe'
    if (Test-Path -LiteralPath $bundled) {
        $node = $bundled
    } else {
        $cmd = Get-Command node -ErrorAction SilentlyContinue
        if ($cmd) { $node = $cmd.Source }
    }
    if (-not $node) {
        Show-LaunchError 'Node.js was not found. Install Node.js 20+ or place node.exe in keyforge\node\node.exe and try the shortcut again.'
        exit 1
    }

    $server = Join-Path $appDir 'server.mjs'
    if (-not (Test-Path -LiteralPath $server)) {
        Show-LaunchError "server.mjs was not found in $appDir."
        exit 1
    }

    $logDir = Join-Path $env:LOCALAPPDATA 'Haumea'
    if (-not (Test-Path -LiteralPath $logDir)) {
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    }
    try {
        Start-Process -FilePath $node -ArgumentList 'server.mjs' -WorkingDirectory $appDir -WindowStyle Hidden `
            -RedirectStandardOutput (Join-Path $logDir 'keyforge-server.out.log') `
            -RedirectStandardError (Join-Path $logDir 'keyforge-server.err.log') | Out-Null
    } catch {
        Show-LaunchError "Could not start the KeyForge server: $($_.Exception.Message)"
        exit 1
    }

    $deadline = (Get-Date).AddSeconds(25)
    while ((Get-Date) -lt $deadline -and -not (Test-KeyForge)) {
        Start-Sleep -Milliseconds 300
    }
    if (-not (Test-KeyForge)) {
        Show-LaunchError "The KeyForge server did not become ready on 127.0.0.1:4174. Check $logDir\keyforge-server.err.log or run start-keyforge.cmd."
        exit 1
    }
}

Start-Process $url
exit 0
