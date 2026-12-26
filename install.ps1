[CmdletBinding()]
param(
    [string]$InstallDir = '',
    [string]$DataDir = '',
    [string]$SourceDir = '',
    [switch]$NoLaunch,
    [switch]$NoShortcuts
)

$ErrorActionPreference = 'Stop'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ExeName = 'Haumea.exe'

if (-not $SourceDir) {
    $SourceDir = Join-Path $ScriptDir 'publish'
}

if (-not $InstallDir) {
    $local = $env:LOCALAPPDATA
    if (-not $local) { $local = [Environment]::GetFolderPath('LocalApplicationData') }
    if (-not $local) { $local = $HOME }
    $InstallDir = Join-Path $local 'Haumea\app'
}

if (-not $DataDir) {
    if ($env:HAUMEA_HOME) {
        $DataDir = $env:HAUMEA_HOME
    } else {
        $local = $env:LOCALAPPDATA
        if (-not $local) { $local = [Environment]::GetFolderPath('LocalApplicationData') }
        if (-not $local) { $local = $HOME }
        $DataDir = Join-Path $local 'Haumea'
    }
}

$SourceDir = [IO.Path]::GetFullPath($SourceDir)
$InstallDir = [IO.Path]::GetFullPath($InstallDir)
$DataDir = [IO.Path]::GetFullPath($DataDir)

# Theme from the shared theme.json published by Haumea (app / loader / KeyForge).
$script:ThemeName = 'Default'
$script:ThemeLight = $false
$script:UseVt = $false
$script:Esc = [char]27
$script:ThemeColors = @{
    bg0 = '13,16,21'; text = '232,236,241'; textSoft = '179,188,201'; muted = '139,149,164';
    accent = '142,155,255'; green = '91,214,155'; danger = '240,122,147'; amber = '232,189,107'
}

function ConvertTo-InstallRgb {
    param([string]$Value, [string]$Fallback)
    if (-not $Value) { return $Fallback }
    $v = $Value.Trim()
    try {
        if ($v.StartsWith('#')) {
            $hex = $v.TrimStart('#')
            if ($hex.Length -eq 8) { $hex = $hex.Substring(2) }
            if ($hex.Length -eq 6) {
                return ('{0},{1},{2}' -f [Convert]::ToInt32($hex.Substring(0, 2), 16), [Convert]::ToInt32($hex.Substring(2, 2), 16), [Convert]::ToInt32($hex.Substring(4, 2), 16))
            }
        }
        $m = [regex]::Match($v, 'rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)')
        if ($m.Success) { return "$($m.Groups[1].Value),$($m.Groups[2].Value),$($m.Groups[3].Value)" }
    } catch { }
    return $Fallback
}

function Enable-InstallerVt {
    try {
        if (-not ('HaumeaInstall.Vt' -as [type])) {
            Add-Type -Namespace HaumeaInstall -Name Vt -MemberDefinition @'
[DllImport("kernel32.dll", SetLastError = true)] public static extern IntPtr GetStdHandle(int nStdHandle);
[DllImport("kernel32.dll", SetLastError = true)] public static extern bool GetConsoleMode(IntPtr hConsoleHandle, out uint lpMode);
[DllImport("kernel32.dll", SetLastError = true)] public static extern bool SetConsoleMode(IntPtr hConsoleHandle, uint dwMode);
public static bool Enable() {
    IntPtr h = GetStdHandle(-11);
    uint mode;
    if (!GetConsoleMode(h, out mode)) return false;
    if ((mode & 4) == 0) { return SetConsoleMode(h, mode | 4); }
    return true;
}
'@
        }
        return [HaumeaInstall.Vt]::Enable()
    } catch { return $false }
}

function Initialize-InstallerTheme {
    param([string]$DataDir = '')
    $candidates = @()
    if ($DataDir) { $candidates += (Join-Path $DataDir 'theme.json') }
    if ($env:LOCALAPPDATA) { $candidates += (Join-Path $env:LOCALAPPDATA 'Haumea\theme.json') }
    foreach ($candidate in $candidates) {
        if (-not (Test-Path -LiteralPath $candidate)) { continue }
        try {
            $t = [IO.File]::ReadAllText($candidate, [Text.Encoding]::UTF8) | ConvertFrom-Json
            if ($t.name) { $script:ThemeName = [string]$t.name }
            $script:ThemeLight = [bool]$t.light
            $p = $t.palette
            if ($p) {
                foreach ($key in @('bg0', 'text', 'textSoft', 'muted', 'accent', 'green', 'danger', 'amber')) {
                    $val = $p.$key
                    if ($val) { $script:ThemeColors[$key] = ConvertTo-InstallRgb ([string]$val) $script:ThemeColors[$key] }
                }
            }
            break
        } catch { }
    }
    try {
        if ($Host.Name -eq 'ConsoleHost') {
            $raw = $Host.UI.RawUI
            if ($script:ThemeLight) {
                $raw.BackgroundColor = [ConsoleColor]::White
                $raw.ForegroundColor = [ConsoleColor]::Black
            } else {
                $raw.BackgroundColor = [ConsoleColor]::Black
                $raw.ForegroundColor = [ConsoleColor]::White
            }
            try { $raw.WindowTitle = "Haumea Installer  -  $($script:ThemeName)" } catch { }
            try { Clear-Host } catch { }
        }
    } catch { }
    $script:UseVt = Enable-InstallerVt
}

function Get-InstallAnsi {
    param([string]$Color = 'Gray')
    $key = 'textSoft'
    switch -Regex ($Color) {
        '^(Cyan|Blue)$' { $key = 'accent' }
        '^(Yellow|DarkYellow)$' { $key = 'amber' }
        '^(Red|DarkRed)$' { $key = 'danger' }
        '^Green$' { $key = 'green' }
        '^DarkGray$' { $key = 'muted' }
        '^White$' { $key = 'text' }
        '^Gray$' { $key = 'textSoft' }
        default { $key = 'textSoft' }
    }
    return "$($script:Esc)[38;2;$($script:ThemeColors[$key])m"
}

function Write-Say {
    param([string]$Message = '', [string]$Color = 'Gray')
    if (-not $Message) { Write-Host ''; return }
    if ($script:UseVt) {
        Write-Host ((Get-InstallAnsi $Color) + $Message + "$($script:Esc)[0m")
    } else {
        Write-Host $Message -ForegroundColor $Color
    }
}


Initialize-InstallerTheme -DataDir $DataDir

if (-not (Test-Path -LiteralPath (Join-Path $SourceDir $ExeName))) {
    Write-Host ''
    Write-Say '  Haumea package not found.' 'Red'
    Write-Say "  Expected: $SourceDir\$ExeName" 'DarkGray'
    Write-Say '  From the repository root run: dotnet publish src/Haumea.csproj -c Release -o publish' 'DarkGray'
    exit 1
}

Write-Host ''
Write-Say '  HAUMEA - KUIPER EXECUTION SUITE - installer' 'Cyan'
Write-Say "  source : $SourceDir" 'DarkGray'
Write-Say "  target : $InstallDir" 'DarkGray'
# Stop a previous Haumea running from the install target so files can be replaced.
try {
    $running = Get-CimInstance Win32_Process -Filter "Name = '$ExeName'" -ErrorAction SilentlyContinue | Where-Object {
        if (-not $_.ExecutablePath) { return $false }
        $exe = [IO.Path]::GetFullPath($_.ExecutablePath)
        $exe.StartsWith($InstallDir + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)
    }
    foreach ($proc in $running) {
        Stop-Process -Id $proc.ProcessId -Force -ErrorAction Stop
        Write-Say "  stopped running instance PID $($proc.ProcessId)" 'DarkGray'
    }
} catch {
    Write-Say "  warning: could not stop running instances: $($_.Exception.Message)" 'Yellow'
}

New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null

# Mirror the published files, skipping Python caches.
$robo = Get-Command robocopy.exe -ErrorAction SilentlyContinue
if ($robo) {
    & $robo.Source $SourceDir $InstallDir /MIR /XD '__pycache__' /XF '*.pyc' /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) {
        Write-Say "  copy failed (robocopy exit $LASTEXITCODE)" 'Red'
        exit 1
    }
} else {
    if (Test-Path -LiteralPath $InstallDir) { Remove-Item -LiteralPath $InstallDir -Recurse -Force }
    Copy-Item -LiteralPath $SourceDir -Destination $InstallDir -Recurse -Force
    Get-ChildItem -LiteralPath $InstallDir -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -LiteralPath $InstallDir -Recurse -File -Filter '*.pyc' -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
}

$exePath = Join-Path $InstallDir $ExeName
if (-not (Test-Path -LiteralPath $exePath)) {
    Write-Say '  install verification failed: Haumea.exe is missing after copy' 'Red'
    exit 1
}

# Bootstrapper: copies the built loader outside InstallDir so mirroring the app never removes it.
$loaderSource = Join-Path $ScriptDir 'HaumeaLoader.exe'
if (-not (Test-Path -LiteralPath $loaderSource)) { $loaderSource = Join-Path $ScriptDir 'loader\HaumeaLoader.exe' }
$loaderExe = Join-Path $DataDir 'HaumeaLoader.exe'
$launchPath = $exePath
$launchDir = $InstallDir
if (Test-Path -LiteralPath $loaderSource) {
    New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
    Copy-Item -LiteralPath $loaderSource -Destination $loaderExe -Force
    $launchPath = $loaderExe
    $launchDir = $DataDir
    Write-Say "  loader   : $loaderExe" 'DarkGray'
} else {
    Write-Say "  warning: HaumeaLoader.exe not found next to install.ps1 - run loader\build.ps1 first; shortcuts will open Haumea.exe" 'Yellow'
}

if (-not $NoShortcuts -and $env:OS -eq 'Windows_NT') {
    $shell = New-Object -ComObject WScript.Shell
    $desktop = [Environment]::GetFolderPath('Desktop')
    $startMenu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Haumea.lnk'
    $desktopLink = Join-Path $desktop 'Haumea.lnk'

    foreach ($linkPath in @($desktopLink, $startMenu)) {
        try {
            $shortcut = $shell.CreateShortcut($linkPath)
            $shortcut.TargetPath = $launchPath
            $shortcut.WorkingDirectory = $launchDir
            $shortcut.IconLocation = "$exePath,0"
            $shortcut.Description = 'Haumea - Kuiper Execution Suite'
            $shortcut.Save()
        } catch {
            Write-Say "  warning: shortcut not created at $linkPath ($($_.Exception.Message))" 'Yellow'
        }
    }
    Write-Say "  shortcuts : Desktop + Start Menu -> $launchPath" 'DarkGray'
}

# Report engine dependencies without blocking the install.
$python = $null
$envPython = ($env:HAUMEA_PYTHON | Out-String).Trim()
if ($envPython) {
    if (Test-Path -LiteralPath $envPython) {
        $python = $envPython
    } else {
        $cmd = Get-Command $envPython -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cmd -and $cmd.Source) { $python = $cmd.Source }
    }
}
if (-not $python -and $env:LOCALAPPDATA) {
    $pyRoot = Join-Path $env:LOCALAPPDATA 'Python'
    if (Test-Path -LiteralPath $pyRoot) {
        $python = Get-ChildItem -LiteralPath $pyRoot -Directory -Filter 'pythoncore-3.15-*' -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName 'python.exe' } |
            Where-Object { Test-Path -LiteralPath $_ } |
            Select-Object -First 1
    }
}
if (-not $python) {
    foreach ($name in @('python', 'python3')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cmd -and $cmd.Source) { $python = $cmd.Source; break }
    }
}
if ($python) {
    Write-Say "  python   : $python" 'DarkGray'
} else {
    Write-Say '  python   : not auto-detected (set HAUMEA_PYTHON, the CONFIG path, or put Python 3.15 x64 on PATH)' 'Yellow'
}

New-Item -ItemType Directory -Path (Join-Path $DataDir 'scripts') -Force | Out-Null
Write-Say "  data     : $DataDir" 'DarkGray'
if (Test-Path -LiteralPath (Join-Path $DataDir '.env')) {
    Write-Say '  config   : .env found in the data directory' 'DarkGray'
}
Write-Say '  installed successfully.' 'Green'
if (-not $NoLaunch) {
    Start-Process -FilePath $launchPath -WorkingDirectory $launchDir
    Write-Say '  launched Haumea.' 'DarkGray'
}
Write-Host ''
