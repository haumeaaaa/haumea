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

if (-not (Test-Path -LiteralPath (Join-Path $SourceDir $ExeName))) {
    Write-Host ''
    Write-Host '  Haumea package not found.' -ForegroundColor Red
    Write-Host "  Expected: $SourceDir\$ExeName" -ForegroundColor DarkGray
    Write-Host '  From the repository root run: dotnet publish src/Haumea.csproj -c Release -o publish' -ForegroundColor DarkGray
    exit 1
}

Write-Host ''
Write-Host '  HAUMEA - KUIPER EXECUTION SUITE - installer' -ForegroundColor Cyan
Write-Host "  source : $SourceDir" -ForegroundColor DarkGray
Write-Host "  target : $InstallDir" -ForegroundColor DarkGray

# Stop a previous Haumea running from the install target so files can be replaced.
try {
    $running = Get-CimInstance Win32_Process -Filter "Name = '$ExeName'" -ErrorAction SilentlyContinue | Where-Object {
        if (-not $_.ExecutablePath) { return $false }
        $exe = [IO.Path]::GetFullPath($_.ExecutablePath)
        $exe.StartsWith($InstallDir + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)
    }
    foreach ($proc in $running) {
        Stop-Process -Id $proc.ProcessId -Force -ErrorAction Stop
        Write-Host "  stopped running instance PID $($proc.ProcessId)" -ForegroundColor DarkGray
    }
} catch {
    Write-Host "  warning: could not stop running instances: $($_.Exception.Message)" -ForegroundColor Yellow
}

New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null

# Mirror the published files, skipping Python caches.
$robo = Get-Command robocopy.exe -ErrorAction SilentlyContinue
if ($robo) {
    & $robo.Source $SourceDir $InstallDir /MIR /XD '__pycache__' /XF '*.pyc' /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) {
        Write-Host "  copy failed (robocopy exit $LASTEXITCODE)" -ForegroundColor Red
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
    Write-Host '  install verification failed: Haumea.exe is missing after copy' -ForegroundColor Red
    exit 1
}

if (-not $NoShortcuts -and $env:OS -eq 'Windows_NT') {
    $shell = New-Object -ComObject WScript.Shell
    $desktop = [Environment]::GetFolderPath('Desktop')
    $startMenu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Haumea.lnk'
    $desktopLink = Join-Path $desktop 'Haumea.lnk'

    foreach ($linkPath in @($desktopLink, $startMenu)) {
        try {
            $shortcut = $shell.CreateShortcut($linkPath)
            $shortcut.TargetPath = $exePath
            $shortcut.WorkingDirectory = $InstallDir
            $shortcut.IconLocation = "$exePath,0"
            $shortcut.Description = 'Haumea - Kuiper Execution Suite'
            $shortcut.Save()
        } catch {
            Write-Host "  warning: shortcut not created at $linkPath ($($_.Exception.Message))" -ForegroundColor Yellow
        }
    }
    Write-Host '  shortcuts : Desktop + Start Menu' -ForegroundColor DarkGray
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
    Write-Host "  python   : $python" -ForegroundColor DarkGray
} else {
    Write-Host '  python   : not auto-detected (set HAUMEA_PYTHON, the CONFIG path, or put Python 3.15 x64 on PATH)' -ForegroundColor Yellow
}

New-Item -ItemType Directory -Path (Join-Path $DataDir 'scripts') -Force | Out-Null
Write-Host "  data     : $DataDir" -ForegroundColor DarkGray
if (Test-Path -LiteralPath (Join-Path $DataDir '.env')) {
    Write-Host '  config   : .env found in the data directory' -ForegroundColor DarkGray
}
Write-Host '  installed successfully.' -ForegroundColor Green

if (-not $NoLaunch) {
    Start-Process -FilePath $exePath -WorkingDirectory $InstallDir
    Write-Host '  launched Haumea.' -ForegroundColor DarkGray
}
Write-Host ''
