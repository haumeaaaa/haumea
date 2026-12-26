@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Haumea Loader - instalador standalone para Windows 10/11 x64 (duplo clique ou prompt).
rem Ex.: HaumeaLoader.cmd -NoLaunch -NoShortcuts -DataDir "C:\haumea"
rem Opcoes: -InstallDir -DataDir -PythonDir -Payload -PythonZip -WebView2Installer -NoLaunch
rem          -NoShortcuts -SkipWebView2 -Force -NoRegistry -LogFile
rem Log padrao: %LOCALAPPDATA%\Haumea\loader.log

set "HL_SELF=%~f0"
set "HL_TMP=%TEMP%\HaumeaLoader.%RANDOM%%RANDOM%.ps1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; try { $t=[IO.File]::ReadAllText($env:HL_SELF,[Text.Encoding]::UTF8); $m='#__HAUMEA'+'_LOADER_PS__'; $i=$t.IndexOf($m); if($i -lt 0){ throw 'marcador interno ausente' }; [IO.File]::WriteAllText($env:HL_TMP,$t.Substring($i+$m.Length),(New-Object Text.UTF8Encoding($true))) } catch { [Console]::Error.WriteLine('Falha ao iniciar o loader: ' + $_.Exception.Message); exit 1 }"
if errorlevel 1 exit /b 1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%HL_TMP%" %*
set "HL_RC=%ERRORLEVEL%"
del /q "%HL_TMP%" >nul 2>&1
if not "%HL_RC%"=="0" (
  echo.
  echo Falha na instalacao do Haumea ^(codigo %HL_RC%^). Veja as mensagens acima e o log indicado.
  pause
)
exit /b %HL_RC%
#__HAUMEA_LOADER_PS__
param(
    [string]$InstallDir = '',
    [string]$DataDir = '',
    [string]$PythonDir = '',
    [string]$Payload = '',
    [string]$PythonZip = '',
    [string]$WebView2Installer = '',
    [string]$LogFile = '',
    [switch]$NoLaunch,
    [switch]$NoShortcuts,
    [switch]$SkipWebView2,
    [switch]$Force,
    [switch]$NoRegistry
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }

$script:LoaderVersion = '1.0.0'
$script:PythonUrl = 'https://www.python.org/ftp/python/3.15.2/python-3.15.2-embed-amd64.zip'
$script:PayloadUrl = 'https://github.com/haumeaaaa/haumea/releases/latest/download/Haumea-app-win-x64.zip'
$script:ReleaseApi = 'https://api.github.com/repos/haumeaaaa/haumea/releases/latest'
$script:WebView2Url = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703'
$script:GetPipUrl = 'https://bootstrap.pypa.io/get-pip.py'
$script:AppAssetName = 'Haumea-app-win-x64.zip'
$script:LogLines = New-Object 'System.Collections.Generic.List[string]'
$script:LogPath = ''
$script:TempWork = ''
$script:LocalAppData = ''

Add-Type -AssemblyName System.IO.Compression.FileSystem

# ---------------------------------------------------------------------------
# Tema compartilhado (theme.json publicado pelo Haumea)
# ---------------------------------------------------------------------------

$script:ThemeId = 'default'
$script:ThemeName = 'Default'
$script:ThemeLight = $false
$script:ThemeColors = @{
    bg0 = '13,16,21'; panel = '23,27,34'; text = '232,236,241'; textSoft = '179,188,201';
    muted = '139,149,164'; accent = '142,155,255'; green = '91,214,155'; danger = '240,122,147';
    amber = '232,189,107'; violet = '167,151,255'
}
$script:UseVt = $false
$script:Esc = [char]27

function ConvertTo-RgbTriple {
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

function Enable-ConsoleVt {
    try {
        if (-not ('HaumeaConsole.Vt' -as [type])) {
            Add-Type -Namespace HaumeaConsole -Name Vt -MemberDefinition @'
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
        return [HaumeaConsole.Vt]::Enable()
    } catch { return $false }
}

function Initialize-LoaderTheme {
    param([string]$DataDir = '')
    $path = ''
    if ($DataDir) {
        $candidate = Join-Path $DataDir 'theme.json'
        if (Test-Path -LiteralPath $candidate) { $path = $candidate }
    }
    if (-not $path -and $env:LOCALAPPDATA) {
        $candidate = Join-Path $env:LOCALAPPDATA 'Haumea\theme.json'
        if (Test-Path -LiteralPath $candidate) { $path = $candidate }
    }
    if ($path) {
        try {
            $t = [IO.File]::ReadAllText($path, [Text.Encoding]::UTF8) | ConvertFrom-Json
            if ($t.id) { $script:ThemeId = [string]$t.id }
            if ($t.name) { $script:ThemeName = [string]$t.name }
            $script:ThemeLight = [bool]$t.light
            $p = $t.palette
            if ($p) {
                foreach ($key in @('bg0', 'panel', 'text', 'textSoft', 'muted', 'accent', 'green', 'danger', 'amber', 'violet')) {
                    $val = $p.$key
                    if ($val) { $script:ThemeColors[$key] = ConvertTo-RgbTriple ([string]$val) $script:ThemeColors[$key] }
                }
            }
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
            try { $raw.WindowTitle = "Haumea Loader  -  $($script:ThemeName)" } catch { }
            try { Clear-Host } catch { }
        }
    } catch { }
    $script:UseVt = Enable-ConsoleVt
}

function Get-ThemeRgb {
    param([string]$Color = 'Gray')
    switch -Regex ($Color) {
        '^(Cyan|DarkCyan|Blue|DarkBlue)$' { return $script:ThemeColors['accent'] }
        '^(Yellow|DarkYellow)$' { return $script:ThemeColors['amber'] }
        '^(Red|DarkRed)$' { return $script:ThemeColors['danger'] }
        '^(Green|DarkGreen)$' { return $script:ThemeColors['green'] }
        '^(Magenta|DarkMagenta)$' { return $script:ThemeColors['violet'] }
        '^(DarkGray)$' { return $script:ThemeColors['muted'] }
        '^(Gray)$' { return $script:ThemeColors['textSoft'] }
        '^White$' { return $script:ThemeColors['text'] }
        '^Black$' { return $script:ThemeColors['bg0'] }
        default { return $script:ThemeColors['textSoft'] }
    }
}

function Get-Ansi {
    param([string]$Color = 'Gray', [switch]$Bold)
    if (-not $script:UseVt) { return '' }
    $rgb = Get-ThemeRgb $Color
    $weight = ''
    if ($Bold) { $weight = '1;' }
    return "$($script:Esc)[$weight" + "38;2;${rgb}m"
}

function Write-Themed {
    param([string]$Text = '', [string]$Color = 'Gray', [switch]$Bold, [switch]$NoNewline)
    if ($script:UseVt) {
        $line = (Get-Ansi $Color -Bold:$Bold) + $Text + "$($script:Esc)[0m"
        if ($NoNewline) { Write-Host $line -NoNewline } else { Write-Host $line }
    } else {
        $useColor = $Color
        if ($Color -eq 'Gray') { $useColor = 'Gray' }
        if ($NoNewline) { Write-Host $Text -NoNewline -ForegroundColor $useColor } else { Write-Host $Text -ForegroundColor $useColor }
    }
}

function Write-Banner {
    if ($script:UseVt) {
        $accent = Get-Ansi 'Cyan' -Bold
        $soft = Get-Ansi 'White'
        $muted = Get-Ansi 'DarkGray'
        $reset = "$($script:Esc)[0m"
        $rule = $muted + ('=' * 64) + $reset
        Write-Host ''
        Write-Host $rule
        Write-Host ($accent + '  HAUMEA' + $reset + $soft + '   /   Kuiper Execution Suite' + $reset)
        Write-Host ($muted + '  loader ' + $script:LoaderVersion + '  ·  tema: ' + $script:ThemeName + '  ·  instalador standalone' + $reset)
        Write-Host $rule
    } else {
        Write-Host ''
        Write-Host ("  HAUMEA  /  Kuiper Execution Suite  /  loader $($script:LoaderVersion)  (tema: $($script:ThemeName))") -ForegroundColor Cyan
    }
    Write-Log ''
    Write-Log "Haumea Loader $($script:LoaderVersion) - tema: $($script:ThemeName)"
}

# ---------------------------------------------------------------------------
# Log e saida
# ---------------------------------------------------------------------------

function Write-Log {
    param([string]$Message)
    $stamp = (Get-Date).ToString('HH:mm:ss')
    $script:LogLines.Add("$stamp  $Message")
}

function Say {
    param([string]$Message = '', [string]$Color = 'Gray')
    if ($Message) { Write-Themed $Message $Color }
    Write-Log $Message
}

function Step {
    param([int]$Number, [string]$Title)
    Say ''
    $heading = "[$Number/9]  $Title"
    if ($script:UseVt) {
        $rule = (Get-Ansi 'DarkGray') + ('-' * 64) + "$($script:Esc)[0m"
        Write-Host $rule
        Write-Host ((Get-Ansi 'Cyan' -Bold) + $heading + "$($script:Esc)[0m")
        Write-Host $rule
    } else {
        Write-Themed $heading 'Cyan'
    }
    Write-Log $heading
}

function Flush-Log {
    if (-not $script:LogPath) { return }
    try {
        $dir = Split-Path -Parent $script:LogPath
        if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
        [IO.File]::WriteAllLines($script:LogPath, $script:LogLines.ToArray(), (New-Object System.Text.UTF8Encoding($false)))
    } catch { }
}

function Format-Size {
    param([long]$Bytes)
    $inv = [Globalization.CultureInfo]::InvariantCulture
    if ($Bytes -ge 1048576) { return [string]::Format($inv, '{0:0.0} MB', ($Bytes / 1048576.0)) }
    if ($Bytes -ge 1024) { return [string]::Format($inv, '{0:0} KB', ($Bytes / 1024.0)) }
    return "$Bytes B"
}

# ---------------------------------------------------------------------------
# Caminhos e validacoes
# ---------------------------------------------------------------------------

function Remove-TrailingSep {
    param([string]$Path)
    if ($Path.Length -gt 3) { return $Path.TrimEnd('\', '/') }
    return $Path
}

function Test-PathUnder {
    param([string]$Child, [string]$Parent)
    $c = Remove-TrailingSep ([IO.Path]::GetFullPath($Child))
    $p = Remove-TrailingSep ([IO.Path]::GetFullPath($Parent))
    if ($c.Equals($p, [StringComparison]::OrdinalIgnoreCase)) { return $true }
    return $c.StartsWith($p + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)
}

function Test-IsRoot {
    param([string]$Path)
    $full = [IO.Path]::GetFullPath($Path)
    $root = [IO.Path]::GetPathRoot($full)
    return (Remove-TrailingSep $full).Equals((Remove-TrailingSep $root), [StringComparison]::OrdinalIgnoreCase)
}

function Assert-Writable {
    param([string]$Path, [string]$Label)
    try {
        if (-not (Test-Path -LiteralPath $Path)) { New-Item -ItemType Directory -Path $Path -Force | Out-Null }
    } catch {
        throw "Nao foi possivel criar $Label em '$Path': $($_.Exception.Message)"
    }
    $probe = Join-Path $Path ('.haumea-loader-test-' + [Guid]::NewGuid().ToString('N') + '.tmp')
    try {
        [IO.File]::WriteAllText($probe, 'ok')
        Remove-Item -LiteralPath $probe -Force
    } catch {
        throw "Sem permissao de escrita em $Label ('$Path'). Use uma pasta com permissao de escrita (opcoes -DataDir, -InstallDir ou -PythonDir) ou execute com uma conta autorizada. Detalhe: $($_.Exception.Message)"
    }
}

function Initialize-Paths {
    $local = [Environment]::GetFolderPath('LocalApplicationData')
    if (-not $local) { $local = $env:LOCALAPPDATA }
    if (-not $local) { $local = $HOME }
    $script:LocalAppData = $local

    if (-not $DataDir) {
        if ($env:HAUMEA_HOME) { $DataDir = $env:HAUMEA_HOME } else { $DataDir = Join-Path $local 'Haumea' }
    }
    $script:DataDir = Remove-TrailingSep ([IO.Path]::GetFullPath($DataDir))

    if (-not $InstallDir) {
        if ($env:HAUMEA_INSTALL_DIR) { $InstallDir = $env:HAUMEA_INSTALL_DIR } else { $InstallDir = Join-Path $script:DataDir 'app' }
    }
    $script:InstallDir = Remove-TrailingSep ([IO.Path]::GetFullPath($InstallDir))

    if (-not $PythonDir) { $PythonDir = Join-Path $script:DataDir 'python' }
    $script:PythonDir = Remove-TrailingSep ([IO.Path]::GetFullPath($PythonDir))

    if (-not $LogFile) { $LogFile = Join-Path $script:DataDir 'loader.log' }
    $script:LogPath = [IO.Path]::GetFullPath($LogFile)

    $script:StateFile = Join-Path $script:DataDir 'loader-state.json'
    $script:AppExe = Join-Path $script:InstallDir 'Haumea.exe'
    $script:LoaderExe = Join-Path $script:DataDir 'HaumeaLoader.exe'
    $script:LoaderCmd = Join-Path $script:DataDir 'HaumeaLoader.cmd'
    $script:LoaderPath = $script:LoaderExe
    $script:PythonExe = Join-Path $script:PythonDir 'python.exe'
    $script:TempWork = Join-Path ([IO.Path]::GetTempPath()) ('HaumeaLoader-' + $PID)
}

function Get-LoaderSource {
    foreach ($c in @($env:HAUMEA_LOADER_SOURCE, $env:HL_SELF)) {
        if (-not $c) { continue }
        try {
            $full = [IO.Path]::GetFullPath($c)
            if (Test-Path -LiteralPath $full -PathType Leaf) { return $full }
        } catch { }
    }
    return ''
}

function Install-LoaderSelf {
    $source = Get-LoaderSource
    if (-not $source) {
        $script:LoaderPath = $script:AppExe
        Say '  aviso: origem do loader desconhecida - atalhos apontarao para Haumea.exe.' 'Yellow'
        return
    }
    $isExe = $source.EndsWith('.exe', [StringComparison]::OrdinalIgnoreCase)
    $dest = if ($isExe) { $script:LoaderExe } else { $script:LoaderCmd }
    $script:LoaderPath = $dest
    if ($source.Equals($dest, [StringComparison]::OrdinalIgnoreCase)) {
        Say "  loader ja esta em $dest" 'DarkGray'
        return
    }
    try {
        Copy-Item -LiteralPath $source -Destination $dest -Force
        Say "  loader instalado em $dest" 'DarkGray'
    } catch {
        if (Test-Path -LiteralPath $dest -PathType Leaf) {
            Say "  aviso: nao foi possivel atualizar o loader em $dest ($($_.Exception.Message)) - mantendo o existente." 'Yellow'
        } else {
            throw
        }
    }
}

function Test-PreserveAppFile {
    param([string]$RelativePath)
    if ($RelativePath.Contains('\') -or $RelativePath.Contains('/')) { return $false }
    return ($RelativePath.Equals('.env', [StringComparison]::OrdinalIgnoreCase) -or
            $RelativePath.StartsWith('.env.', [StringComparison]::OrdinalIgnoreCase))
}

# ---------------------------------------------------------------------------
# Processos nativos
# ---------------------------------------------------------------------------

function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments = @())
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $lines = @()
        $output = & $Exe @Arguments 2>&1
        $code = $LASTEXITCODE
        foreach ($item in @($output)) { $lines += [string]$item }
        return [pscustomobject]@{ ExitCode = $code; Output = $lines }
    } catch {
        return [pscustomobject]@{ ExitCode = 127; Output = @([string]$_.Exception.Message) }
    } finally {
        $ErrorActionPreference = $old
    }
}

# ---------------------------------------------------------------------------
# Rede
# ---------------------------------------------------------------------------

function New-HttpRequest {
    param([string]$Url, [string]$Accept = '')
    $req = [Net.HttpWebRequest]::Create($Url)
    $req.Method = 'GET'
    $req.UserAgent = 'HaumeaLoader/1.0'
    $req.AllowAutoRedirect = $true
    $req.Timeout = 30000
    $req.ReadWriteTimeout = 60000
    $req.AutomaticDecompression = [Net.DecompressionMethods]::GZip -bor [Net.DecompressionMethods]::Deflate
    if ($Accept) { $req.Accept = $Accept }
    return $req
}

function Get-ExceptionStatus {
    param($Exception)
    $e = $Exception
    while ($e) {
        if ($e -is [Net.WebException] -and $e.Response) {
            try { return [int]$e.Response.StatusCode } catch { }
        }
        $e = $e.InnerException
    }
    return 0
}

function Get-RemoteJson {
    param([string]$Url)
    $last = $null
    for ($attempt = 1; $attempt -le 2; $attempt++) {
        try {
            $req = New-HttpRequest -Url $Url -Accept 'application/vnd.github+json'
            $resp = $req.GetResponse()
            try {
                $reader = New-Object IO.StreamReader($resp.GetResponseStream(), [Text.Encoding]::UTF8)
                $text = $reader.ReadToEnd()
                $reader.Close()
            } finally { $resp.Close() }
            return ($text | ConvertFrom-Json)
        } catch {
            $last = $_
            $status = Get-ExceptionStatus $_.Exception
            if ($status -eq 404 -or $status -eq 403 -or $status -eq 429) { break }
            if ($attempt -lt 2) { Start-Sleep -Milliseconds 700 }
        }
    }
    $status = Get-ExceptionStatus $last.Exception
    if ($status -gt 0) { throw "consulta ao GitHub falhou (HTTP $status): $($last.Exception.Message)" }
    throw "consulta ao GitHub falhou: $($last.Exception.Message)"
}

function Get-RemoteFile {
    param([string]$Url, [string]$Destination, [string]$Label, [long]$MinBytes = 1024)
    $dir = Split-Path -Parent $Destination
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $lastMessage = ''
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        $part = $Destination + '.part'
        try {
            if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force }
            Write-Log "Baixando $Label <- $Url (tentativa $attempt)"
            $req = New-HttpRequest -Url $Url
            $resp = $req.GetResponse()
            $total = [long]$resp.ContentLength
            $inStream = $resp.GetResponseStream()
            $outStream = [IO.File]::Open($part, [IO.FileMode]::Create, [IO.FileAccess]::Write, [IO.FileShare]::None)
            $buffer = New-Object byte[] 131072
            [long]$read = 0
            $sw = [Diagnostics.Stopwatch]::StartNew()
            [long]$lastTick = 0
            try {
                while (($n = $inStream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                    $outStream.Write($buffer, 0, $n)
                    $read += $n
                    if (($sw.ElapsedMilliseconds - $lastTick) -ge 400) {
                        $lastTick = $sw.ElapsedMilliseconds
                        if ($total -gt 0) {
                            $pct = [int][Math]::Min(100, [Math]::Floor(($read * 100.0) / $total))
                            Write-Themed ("`r  {0}: {1}% ({2} de {3})   " -f $Label, $pct, (Format-Size $read), (Format-Size $total)) 'DarkGray' -NoNewline
                        } else {
                            Write-Themed ("`r  {0}: {1}   " -f $Label, (Format-Size $read)) 'DarkGray' -NoNewline
                        }
                    }
                }
            } finally {
                $outStream.Close()
                $inStream.Close()
                $resp.Close()
            }
            Write-Host ''
            if ($total -gt 0 -and $read -ne $total) { throw "download incompleto ($read de $total bytes)" }
            if ($read -lt $MinBytes) { throw "arquivo recebido muito pequeno ($read bytes)" }
            if (Test-Path -LiteralPath $Destination) { Remove-Item -LiteralPath $Destination -Force }
            [IO.File]::Move($part, $Destination)
            Write-Log "Download OK: $Label ($(Format-Size $read))"
            return [long]$read
        } catch {
            try { if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force } } catch { }
            $lastMessage = $_.Exception.Message
            $status = Get-ExceptionStatus $_.Exception
            if ($status -eq 404) { throw "Arquivo nao encontrado no servidor (HTTP 404) ao baixar $Label. URL: $Url" }
            if ($attempt -lt 3) {
                Say "  falha no download ($attempt/3): $lastMessage - tentando novamente..." 'Yellow' 
                Start-Sleep -Milliseconds (700 * $attempt)
            }
        }
    }
    throw "Falha ao baixar $Label apos 3 tentativas: $lastMessage (URL: $Url). Verifique a conexao com a internet, firewall ou proxy e tente novamente."
}

# ---------------------------------------------------------------------------
# Zip e sincronizacao de diretorios
# ---------------------------------------------------------------------------

function Get-ZipEntryNames {
    param([string]$ZipPath)
    try {
        $zip = [IO.Compression.ZipFile]::OpenRead($ZipPath)
    } catch {
        throw "Arquivo zip invalido ou corrompido: '$ZipPath' ($($_.Exception.Message))"
    }
    try {
        $names = New-Object 'System.Collections.Generic.List[string]'
        foreach ($e in $zip.Entries) { $names.Add($e.FullName.Replace('\', '/').TrimStart('/')) }
        return $names.ToArray()
    } finally { $zip.Dispose() }
}

function Test-ZipContains {
    param([string[]]$Entries, [string]$Name)
    foreach ($e in $Entries) { if ($e.Equals($Name, [StringComparison]::OrdinalIgnoreCase)) { return $true } }
    return $false
}

function Expand-ZipTo {
    param([string]$ZipPath, [string]$Destination)
    if (Test-Path -LiteralPath $Destination) { Remove-Item -LiteralPath $Destination -Recurse -Force }
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    try {
        [IO.Compression.ZipFile]::ExtractToDirectory($ZipPath, $Destination)
    } catch {
        throw "Nao foi possivel extrair o pacote '$ZipPath': $($_.Exception.Message)"
    }
}

function Remove-CacheFiles {
    param([string]$Root)
    Get-ChildItem -LiteralPath $Root -Recurse -Force -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -LiteralPath $Root -Recurse -Force -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Extension -ieq '.pyc' -or $_.Extension -ieq '.pdb' } |
        Remove-Item -Force -ErrorAction SilentlyContinue
}

function Test-PayloadDir {
    param([string]$Dir)
    return ((Test-Path -LiteralPath (Join-Path $Dir 'Haumea.exe') -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $Dir 'engine\hiiaka.py') -PathType Leaf))
}

function Sync-Directory {
    param([string]$Source, [string]$Destination, [scriptblock]$Preserve, [string]$Label = '')
    $srcRoot = Remove-TrailingSep ([IO.Path]::GetFullPath($Source))
    $dstRoot = Remove-TrailingSep ([IO.Path]::GetFullPath($Destination))
    if (-not (Test-Path -LiteralPath $dstRoot)) { New-Item -ItemType Directory -Path $dstRoot -Force | Out-Null }
    $files = @(Get-ChildItem -LiteralPath $srcRoot -Recurse -Force -File)
    [long]$totalBytes = 0
    foreach ($f in $files) { $totalBytes += $f.Length }
    [long]$copied = 0
    $wanted = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    $sw = [Diagnostics.Stopwatch]::StartNew()
    [long]$lastTick = 0
    $showBar = ($Label -and $totalBytes -gt 0)
    foreach ($f in $files) {
        $rel = $f.FullName.Substring($srcRoot.Length).TrimStart('\', '/')
        [void]$wanted.Add($rel)
        $dst = Join-Path $dstRoot $rel
        $d = Split-Path -Parent $dst
        if ($d -and -not (Test-Path -LiteralPath $d)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }
        Copy-Item -LiteralPath $f.FullName -Destination $dst -Force
        $copied += $f.Length
        if ($showBar -and (($sw.ElapsedMilliseconds - $lastTick) -ge 500)) {
            $lastTick = $sw.ElapsedMilliseconds
            $pct = [int][Math]::Min(100, [Math]::Floor(($copied * 100.0) / $totalBytes))
            Write-Themed ("`r  {0}: {1}%   " -f $Label, $pct) 'DarkGray' -NoNewline
        }
    }
    if ($showBar) { Write-Host '' }
    # Remove arquivos que nao existem mais no pacote (espelho), preservando os indicados.
    $old = @(Get-ChildItem -LiteralPath $dstRoot -Recurse -Force -File)
    foreach ($f in $old) {
        $rel = $f.FullName.Substring($dstRoot.Length).TrimStart('\', '/')
        if ($wanted.Contains($rel)) { continue }
        if ($Preserve) { if (& $Preserve $rel) { continue } }
        Remove-Item -LiteralPath $f.FullName -Force -ErrorAction SilentlyContinue
    }
    # Remove diretorios vazios.
    $dirs = @(Get-ChildItem -LiteralPath $dstRoot -Recurse -Force -Directory | Sort-Object { $_.FullName.Length } -Descending)
    foreach ($d in $dirs) {
        if (-not (Get-ChildItem -LiteralPath $d.FullName -Force -ErrorAction SilentlyContinue | Select-Object -First 1)) {
            Remove-Item -LiteralPath $d.FullName -Force -ErrorAction SilentlyContinue
        }
    }
    if ($Label) { Write-Log "Sincronizado: $Label ($($files.Count) arquivos, $(Format-Size $totalBytes))" }
}

function Stop-RunningHaumea {
    param([string]$Dir)
    $prefix = (Remove-TrailingSep ([IO.Path]::GetFullPath($Dir))) + [IO.Path]::DirectorySeparatorChar
    foreach ($p in @(Get-Process -Name 'Haumea' -ErrorAction SilentlyContinue)) {
        try {
            $path = $null
            try { $path = $p.Path } catch { }
            if (-not $path) { continue }
            if (-not ([IO.Path]::GetFullPath($path)).StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { continue }
            Say "  encerrando Haumea em execucao (PID $($p.Id))..." 'DarkGray' 
            [void]$p.CloseMainWindow()
            if (-not $p.WaitForExit(2500)) { $p.Kill() }
        } catch { }
    }
}

# ---------------------------------------------------------------------------
# Python / pip / dependencias
# ---------------------------------------------------------------------------

function Get-PythonInfo {
    param([string]$Exe)
    if ([string]::IsNullOrWhiteSpace($Exe)) { return $null }
    $resolved = $Exe
    if (-not (Test-Path -LiteralPath $resolved -PathType Leaf)) {
        $cmd = Get-Command $Exe -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $cmd -or -not $cmd.Source) { return $null }
        $resolved = $cmd.Source
    }
    $code = 'import sys,struct,json,urllib.request,hashlib,ctypes,ssl,winreg; print(sys.version.split()[0]); print(struct.calcsize(''P'')*8)'
    $r = Invoke-Native -Exe $resolved -Arguments @('-c', $code)
    if ($r.ExitCode -ne 0 -or $r.Output.Count -lt 1) { return $null }
    $ver = $null
    $bits = 0
    foreach ($line in $r.Output) {
        $t = $line.Trim()
        if (-not $ver -and $t -match '^\d+\.\d+\.\d+') { $ver = $t; continue }
        if ($bits -eq 0 -and $t -match '^(32|64)$') { $bits = [int]$t }
    }
    if (-not $ver) { return $null }
    return [pscustomobject]@{
        Exe     = $resolved
        Version = $ver
        Bits    = $bits
        Ok      = ($ver.StartsWith('3.15.') -and $bits -eq 64)
    }
}

function Show-PythonCandidates {
    $count = 0
    $seen = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    $candidates = New-Object 'System.Collections.Generic.List[object]'
    foreach ($level in @('Process', 'User', 'Machine')) {
        $val = [Environment]::GetEnvironmentVariable('HAUMEA_PYTHON', $level)
        if ($val) { $candidates.Add(@($val, "HAUMEA_PYTHON ($level)")) }
    }
    $pyRoot = Join-Path $script:LocalAppData 'Python'
    if (Test-Path -LiteralPath $pyRoot) {
        foreach ($d in @(Get-ChildItem -LiteralPath $pyRoot -Directory -Filter 'pythoncore-3.15-*' -ErrorAction SilentlyContinue | Sort-Object Name -Descending)) {
            $candidates.Add(@((Join-Path $d.FullName 'python.exe'), 'pasta Python do usuario'))
        }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd -and $cmd.Source -and ($cmd.Source -notmatch '\\Microsoft\\WindowsApps\\')) {
        $candidates.Add(@($cmd.Source, 'PATH'))
    }
    foreach ($c in $candidates) {
        $exe = [string]$c[0]
        $origin = [string]$c[1]
        if (-not $seen.Add($exe)) { continue }
        if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
            Say "  Python encontrado ($origin): '$exe' nao existe - ignorado." 'DarkGray'
            $count++
            continue
        }
        $info = Get-PythonInfo $exe
        if ($info -and $info.Ok) {
            Say "  Python 3.15 x64 detectado ($origin): $exe (o loader usara o Python portatil em $($script:PythonDir))" 'DarkGray'
        } elseif ($info) {
            Say "  Python encontrado ($origin): $exe e $($info.Version) ($($info.Bits) bits) - incompativel (o engine exige 3.15 x64); ignorado." 'Yellow'
        } else {
            Say "  Python encontrado ($origin): $exe nao respondeu ao teste - ignorado." 'Yellow'
        }
        $count++
        if ($count -ge 6) { break }
    }
}

function Repair-PythonEnv {
    param([string]$PythonExe)
    foreach ($level in @('User', 'Machine')) {
        $val = [Environment]::GetEnvironmentVariable('HAUMEA_PYTHON', $level)
        if (-not $val) { continue }
        $info = Get-PythonInfo $val
        if ($info -and $info.Ok) { continue }
        if ($NoRegistry) {
            Say "  aviso: HAUMEA_PYTHON ($level) aponta para '$val' (invalido) - nao alterado por causa de -NoRegistry." 'Yellow'
            continue
        }
        try {
            [Environment]::SetEnvironmentVariable('HAUMEA_PYTHON', $PythonExe, $level)
            Say "  aviso: HAUMEA_PYTHON ($level) apontava para '$val' (invalido) e foi corrigido para '$PythonExe'." 'Yellow'
        } catch {
            Say "  aviso: HAUMEA_PYTHON ($level) aponta para '$val' (invalido) e nao pode ser corrigido (requer administrador): $($_.Exception.Message)" 'Yellow'
        }
    }
    $procVal = $env:HAUMEA_PYTHON
    if ($procVal) {
        $info = Get-PythonInfo $procVal
        if (-not ($info -and $info.Ok)) {
            Say "  aviso: HAUMEA_PYTHON do ambiente atual e invalido ('$procVal'); esta sessao usara '$PythonExe'." 'Yellow'
        }
    }
}

function Get-PipVersion {
    param([string]$PythonExe)
    $r = Invoke-Native -Exe $PythonExe -Arguments @('-m', 'pip', '--version')
    if ($r.ExitCode -eq 0 -and $r.Output.Count -gt 0) { return ($r.Output[0]).Trim() }
    return $null
}

function Enable-EmbedSite {
    param([string]$Directory)
    $pths = @(Get-ChildItem -LiteralPath $Directory -Filter 'python*._pth' -File -ErrorAction SilentlyContinue)
    foreach ($pth in $pths) {
        $lines = New-Object 'System.Collections.Generic.List[string]'
        $hasSite = $false
        foreach ($line in [IO.File]::ReadAllLines($pth.FullName)) {
            $t = $line.Trim()
            if ($t -ieq '#import site') { $lines.Add('import site'); $hasSite = $true; continue }
            if ($t -ieq 'import site') { $hasSite = $true }
            $lines.Add($line)
        }
        if (-not $hasSite) { $lines.Add('import site') }
        $hasLib = $false
        foreach ($line in $lines) {
            if ($line.Trim().Replace('/', '\') -ieq 'Lib\site-packages') { $hasLib = $true }
        }
        if (-not $hasLib) { $lines.Add('Lib\site-packages') }
        $siteDir = Join-Path $Directory 'Lib\site-packages'
        if (-not (Test-Path -LiteralPath $siteDir)) { New-Item -ItemType Directory -Path $siteDir -Force | Out-Null }
        [IO.File]::WriteAllLines($pth.FullName, $lines.ToArray(), (New-Object System.Text.UTF8Encoding($false)))
    }
}

function Install-PipIfMissing {
    param([string]$PythonExe, [string]$Directory, [string]$WorkDir)
    $pipVer = Get-PipVersion $PythonExe
    if ($pipVer) { return $pipVer }
    Say '  pip ausente - instalando pip no Python portatil...' 'DarkGray'
    Enable-EmbedSite -Directory $Directory
    $getPip = Join-Path $WorkDir 'get-pip.py'
    Get-RemoteFile -Url $script:GetPipUrl -Destination $getPip -Label 'get-pip.py' -MinBytes 10000 | Out-Null
    $r = Invoke-Native -Exe $PythonExe -Arguments @($getPip, '--no-warn-script-location', '--disable-pip-version-check')
    if ($r.ExitCode -ne 0) {
        $tail = (@($r.Output) | Select-Object -Last 6) -join ' | '
        throw "Falha ao instalar o pip no Python portatil (codigo $($r.ExitCode)): $tail"
    }
    $pipVer = Get-PipVersion $PythonExe
    if (-not $pipVer) { throw 'O pip foi instalado mas nao respondeu ao teste.' }
    return $pipVer
}

function Get-RequirementFiles {
    param([string]$Root)
    $result = @()
    $cands = @((Join-Path $Root 'requirements.txt'), (Join-Path $Root 'engine\requirements.txt'))
    foreach ($cand in $cands) {
        if (-not (Test-Path -LiteralPath $cand -PathType Leaf)) { continue }
        $useful = @()
        foreach ($line in [IO.File]::ReadAllLines($cand)) {
            $t = $line.Trim()
            if ($t -and -not $t.StartsWith('#')) { $useful += $t }
        }
        if ($useful.Count -gt 0) { $result += $cand }
    }
    return $result
}

function Test-VendorBlake3 {
    param([string]$PythonExe, [string]$AppDir)
    $vendor = Join-Path $AppDir 'engine\vendor'
    if (-not (Test-Path -LiteralPath $vendor -PathType Container)) {
        return [pscustomobject]@{ Ok = $false; Output = 'pasta engine\vendor ausente' }
    }
    $env:HAUMEA_LOADER_VENDOR = $vendor
    try {
        $code = 'import os,sys; sys.path.insert(0, os.environ[''HAUMEA_LOADER_VENDOR'']); import blake3; print(''blake3 ok'')'
        $r = Invoke-Native -Exe $PythonExe -Arguments @('-c', $code)
    } finally {
        Remove-Item Env:HAUMEA_LOADER_VENDOR -ErrorAction SilentlyContinue
    }
    if ($r.ExitCode -eq 0 -and @($r.Output -match 'blake3 ok').Count -gt 0) {
        return [pscustomobject]@{ Ok = $true; Output = 'blake3 ok' }
    }
    return [pscustomobject]@{ Ok = $false; Output = ((@($r.Output) | Select-Object -Last 4) -join ' | ') }
}

# ---------------------------------------------------------------------------
# WebView2
# ---------------------------------------------------------------------------

function Test-WebView2Installed {
    $guid = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    $paths = @(
        "SOFTWARE\Microsoft\EdgeUpdate\Clients\$guid",
        "SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$guid"
    )
    foreach ($hive in @([Microsoft.Win32.Registry]::CurrentUser, [Microsoft.Win32.Registry]::LocalMachine)) {
        foreach ($p in $paths) {
            try {
                $k = $hive.OpenSubKey($p)
                if ($k) {
                    $pv = $k.GetValue('pv')
                    if ($pv -and ([string]$pv -ne '0.0.0.0')) { return $true }
                }
            } catch { }
        }
    }
    return $false
}

function Install-WebView2 {
    param([string]$InstallerPath)
    try {
        $proc = Start-Process -FilePath $InstallerPath -ArgumentList '/silent', '/install' -PassThru
        if (-not $proc.WaitForExit(240000)) {
            try { $proc.Kill() } catch { }
            return $false
        }
    } catch {
        Write-Log "WebView2 bootstrapper: $($_.Exception.Message)"
        return $false
    }
    for ($i = 0; $i -lt 12; $i++) {
        if (Test-WebView2Installed) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return (Test-WebView2Installed)
}

# ---------------------------------------------------------------------------
# Configuracao (.env, registro, atalhos, estado)
# ---------------------------------------------------------------------------

function Update-EnvFile {
    param([string]$EnvPath, [string]$PythonExe)
    $managed = @('HAUMEA_AUTH_MODE', 'HAUMEA_AUTH_SECRET', 'HAUMEA_AUTH_REGISTRY', 'HAUMEA_AUTH_URL', 'HAUMEA_PYTHON')
    $kept = New-Object 'System.Collections.Generic.List[string]'
    if (Test-Path -LiteralPath $EnvPath) {
        foreach ($line in [IO.File]::ReadAllLines($EnvPath)) {
            $t = $line.TrimStart()
            $trimmed = $t.Trim()
            $eq = $t.IndexOf('=')
            $key = if ($eq -gt 0) { $t.Substring(0, $eq).Trim() } else { '' }
            $skip = ($trimmed -ieq '# Haumea Loader - runtime (gerenciado pelo loader)' -or
                     $trimmed -ieq '# Haumea Setup - runtime (gerenciado pelo instalador)')
            if (-not $skip) {
                foreach ($m in $managed) { if ($key -ieq $m) { $skip = $true; break } }
            }
            if (-not $skip) { $kept.Add($line) }
        }
    }
    while ($kept.Count -gt 0 -and [string]::IsNullOrWhiteSpace($kept[$kept.Count - 1])) { $kept.RemoveAt($kept.Count - 1) }
    if ($kept.Count -gt 0) { $kept.Add('') }
    $kept.Add('# Haumea Loader - runtime (gerenciado pelo loader)')
    $kept.Add('HAUMEA_PYTHON="' + $PythonExe + '"')
    $newText = [string]::Join("`r`n", $kept.ToArray()) + "`r`n"
    $oldText = if (Test-Path -LiteralPath $EnvPath) { [IO.File]::ReadAllText($EnvPath) } else { $null }
    if ($null -ne $oldText -and $oldText -ceq $newText) { return $false }
    if ($null -ne $oldText) { try { [IO.File]::Copy($EnvPath, $EnvPath + '.bak', $true) } catch { } }
    [IO.File]::WriteAllText($EnvPath, $newText, (New-Object System.Text.UTF8Encoding($false)))
    return $true
}

function Write-RegistryInfo {
    param([string]$InstallDir, [string]$DataDir, [string]$PythonExe, [string]$VersionTag, [string]$LoaderPath = '')
    $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Software\Haumea')
    if (-not $key) { throw 'Nao foi possivel gravar HKCU\Software\Haumea.' }
    try {
        $key.SetValue('InstallDir', $InstallDir)
        $key.SetValue('DataDir', $DataDir)
        $key.SetValue('PythonPath', $PythonExe)
        if ($LoaderPath) { $key.SetValue('LoaderPath', $LoaderPath) }
        $verText = ''
        if ($VersionTag -and $VersionTag -ne 'local' -and $VersionTag -ne 'desconhecida') { $verText = ($VersionTag -replace '^v', '') }
        if ($verText) { $key.SetValue('Version', $verText) }
        elseif (-not $key.GetValue('Version')) { $key.SetValue('Version', 'unknown') }
        $key.SetValue('InstalledAt', [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ'))
        $key.SetValue('LoaderVersion', $script:LoaderVersion)
    } finally { $key.Close() }
}

function New-HaumeaShortcut {
    param([string]$LinkPath, [string]$TargetExe, [string]$WorkingDir, [string]$IconPath = '')
    $dir = Split-Path -Parent $LinkPath
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $shell = New-Object -ComObject WScript.Shell
    try {
        $sc = $shell.CreateShortcut($LinkPath)
        $sc.TargetPath = $TargetExe
        $sc.WorkingDirectory = $WorkingDir
        $icon = if ($IconPath) { $IconPath } else { $TargetExe }
        $sc.IconLocation = "$icon,0"
        $sc.Description = 'Haumea - Kuiper Execution Suite'
        $sc.Save()
    } finally {
        try { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell) } catch { }
    }
}

function Read-State {
    param([string]$Path)
    try {
        if (Test-Path -LiteralPath $Path) { return ([IO.File]::ReadAllText($Path) | ConvertFrom-Json) }
    } catch { }
    return $null
}

function Write-State {
    param([string]$Path, $State)
    $text = ($State | ConvertTo-Json -Depth 4) + "`r`n"
    $old = if (Test-Path -LiteralPath $Path) { [IO.File]::ReadAllText($Path) } else { $null }
    if ($null -ne $old -and $old -ceq $text) { return }
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    [IO.File]::WriteAllText($Path, $text, (New-Object System.Text.UTF8Encoding($false)))
}

# ---------------------------------------------------------------------------
# Fluxo principal
# ---------------------------------------------------------------------------

function Invoke-Main {
    Write-Banner
    # ---- 1. preparacao ----------------------------------------------------
    Step 1 'Preparando pastas e verificando permissoes'
    if (Test-IsRoot $script:DataDir) { throw "DataDir nao pode ser a raiz de uma unidade: '$($script:DataDir)'." }
    if (Test-IsRoot $script:InstallDir) { throw "InstallDir nao pode ser a raiz de uma unidade: '$($script:InstallDir)'." }
    if (Test-IsRoot $script:PythonDir) { throw "PythonDir nao pode ser a raiz de uma unidade: '$($script:PythonDir)'." }
    if (Test-PathUnder -Child $script:DataDir -Parent $script:InstallDir) { throw "InstallDir ('$($script:InstallDir)') nao pode ser igual a nem conter DataDir ('$($script:DataDir)'). Use pastas separadas (padrao: InstallDir = <DataDir>\app)." }
    if (Test-PathUnder -Child $script:PythonDir -Parent $script:InstallDir) { throw "InstallDir ('$($script:InstallDir)') nao pode conter PythonDir ('$($script:PythonDir)')." }
    if (Test-PathUnder -Child $script:DataDir -Parent $script:PythonDir) { throw "PythonDir ('$($script:PythonDir)') nao pode conter DataDir ('$($script:DataDir)')." }
    if (Test-PathUnder -Child $script:InstallDir -Parent $script:PythonDir) { throw "PythonDir ('$($script:PythonDir)') nao pode conter InstallDir ('$($script:InstallDir)')." }
    if ((Test-Path -LiteralPath $script:InstallDir -PathType Container) -and (Get-ChildItem -LiteralPath $script:InstallDir -Force -ErrorAction SilentlyContinue | Select-Object -First 1)) {
        if (-not (Test-Path -LiteralPath $script:AppExe -PathType Leaf)) {
            throw "A pasta de instalacao '$($script:InstallDir)' ja existe, nao esta vazia e nao parece uma instalacao do Haumea. Escolha outra pasta com -InstallDir."
        }
    }
    Assert-Writable -Path $script:DataDir -Label 'a pasta de dados'
    Assert-Writable -Path $script:InstallDir -Label 'a pasta de instalacao'
    Assert-Writable -Path $script:PythonDir -Label 'a pasta do Python'
    $scriptsDir = Join-Path $script:DataDir 'scripts'
    if (-not (Test-Path -LiteralPath $scriptsDir)) { New-Item -ItemType Directory -Path $scriptsDir -Force | Out-Null }
    if (-not (Test-Path -LiteralPath $script:TempWork)) { New-Item -ItemType Directory -Path $script:TempWork -Force | Out-Null }
    if (Test-Path -LiteralPath $script:AppExe -PathType Leaf) { Stop-RunningHaumea -Dir $script:InstallDir }
    Say "  versao do loader : $($script:LoaderVersion)"
    Say "  instalador       : $($script:InstallDir)"
    Say "  dados            : $($script:DataDir)"
    Say "  python           : $($script:PythonDir)"
    Say "  log              : $($script:LogPath)"

    $state = Read-State -Path $script:StateFile
    $installedOk = Test-PayloadDir -Dir $script:InstallDir

    # ---- 2. release mais recente -----------------------------------------
    Step 2 'Consultando a versao mais recente no GitHub'
    $latestTag = $null
    $latestAsset = $null
    $releaseKnown = $false
    $payloadIsLocalDir = $false
    $payloadIsLocalZip = $false
    $localPayloadPath = ''
    if ($Payload) {
        $localPayloadPath = [IO.Path]::GetFullPath($Payload)
        if (Test-Path -LiteralPath $localPayloadPath -PathType Container) {
            if (-not (Test-PayloadDir -Dir $localPayloadPath)) {
                throw "Payload local '$localPayloadPath' nao contem Haumea.exe e engine\hiiaka.py."
            }
            $payloadIsLocalDir = $true
            Say "  usando payload local (pasta): $localPayloadPath" 'DarkGray'
        } elseif (Test-Path -LiteralPath $localPayloadPath -PathType Leaf) {
            if (-not $localPayloadPath.EndsWith('.zip', [StringComparison]::OrdinalIgnoreCase)) {
                throw "Payload local '$localPayloadPath' precisa ser uma pasta ou um arquivo .zip."
            }
            $entries = @(Get-ZipEntryNames -ZipPath $localPayloadPath)
            if (-not ((Test-ZipContains -Entries $entries -Name 'Haumea.exe') -and (Test-ZipContains -Entries $entries -Name 'engine/hiiaka.py'))) {
                throw "O zip local '$localPayloadPath' nao contem um Haumea valido (Haumea.exe e engine/hiiaka.py)."
            }
            $payloadIsLocalZip = $true
            Say "  usando payload local (zip): $localPayloadPath" 'DarkGray'
        } else {
            throw "Payload local nao encontrado: '$localPayloadPath'."
        }
    } else {
        try {
            $rel = Get-RemoteJson -Url $script:ReleaseApi
            $tag = [string]$rel.tag_name
            if (-not $tag) { throw 'resposta sem tag_name' }
            $asset = $null
            foreach ($a in @($rel.assets)) { if ([string]$a.name -ieq $script:AppAssetName) { $asset = $a } }
            if ($asset) {
                $latestTag = $tag
                $latestAsset = $asset
                $releaseKnown = $true
                Say "  release mais recente: $tag (asset atualizado em $($asset.updated_at))" 'DarkGray'
            } else {
                Say "  aviso: a release $tag nao tem o asset $($script:AppAssetName) - sera tentado o download direto." 'Yellow'
            }
        } catch {
            Say "  aviso: nao foi possivel consultar o GitHub agora ($($_.Exception.Message))." 'Yellow'
        }
    }

    # ---- 3. executor ------------------------------------------------------
    Step 3 'Baixando e instalando o executor Haumea'
    $skipPayload = $false
    if (-not $Payload -and -not $Force -and $installedOk) {
        if ($releaseKnown) {
            if ($state -and ([string]$state.releaseTag -eq $latestTag) -and
                ([string]$state.assetUpdatedAt -eq [string]$latestAsset.updated_at) -and
                ([string]$state.assetDigest -eq [string]$latestAsset.digest)) {
                $skipPayload = $true
            }
        } else {
            $skipPayload = $true
            Say '  aviso: versao remota nao verificada - mantendo a instalacao existente.' 'Yellow'
        }
    }

    $newPayload = $false
    $targetTag = $null
    $assetDigest = $null
    $assetUpdatedAt = $null

    if ($skipPayload) {
        $targetTag = if ($state -and $state.releaseTag) { [string]$state.releaseTag } else { 'desconhecida' }
        if ($state) { $assetDigest = [string]$state.assetDigest; $assetUpdatedAt = [string]$state.assetUpdatedAt }
        Say "  executor ja esta atualizado ($targetTag) - download ignorado." 'DarkGray'
    } else {
        if ($payloadIsLocalDir) {
            Say '  instalando executor a partir do payload local...' 'DarkGray'
            Stop-RunningHaumea -Dir $script:InstallDir
            Sync-Directory -Source $localPayloadPath -Destination $script:InstallDir -Preserve ${function:Test-PreserveAppFile} -Label 'instalando executor'
            $newPayload = $true
            $targetTag = 'local'
        } else {
            $zipForInstall = $null
            $downloadUrl = $null
            if ($payloadIsLocalZip) {
                $zipForInstall = $localPayloadPath
                $targetTag = 'local'
            } else {
                $zipForInstall = Join-Path $script:TempWork $script:AppAssetName
                $downloadUrl = $script:PayloadUrl
                if ($latestTag) { $downloadUrl = "https://github.com/haumeaaaa/haumea/releases/download/$latestTag/$($script:AppAssetName)" }
                if ($latestAsset -and $latestAsset.browser_download_url) { $downloadUrl = [string]$latestAsset.browser_download_url }
                if ($latestTag) { $targetTag = $latestTag } else { $targetTag = 'desconhecida' }
                if ($latestAsset) {
                    $assetDigest = [string]$latestAsset.digest
                    $assetUpdatedAt = [string]$latestAsset.updated_at
                }
                $label = "Haumea $targetTag (executor)"
                $expected = $null
                if ($assetDigest) { $expected = ($assetDigest -replace '^sha256:', '').ToLowerInvariant() }
                for ($tryHash = 1; $tryHash -le 2; $tryHash++) {
                    Get-RemoteFile -Url $downloadUrl -Destination $zipForInstall -Label $label -MinBytes 1000000 | Out-Null
                    $entries = @(Get-ZipEntryNames -ZipPath $zipForInstall)
                    if (-not ((Test-ZipContains -Entries $entries -Name 'Haumea.exe') -and (Test-ZipContains -Entries $entries -Name 'engine/hiiaka.py'))) {
                        throw 'O pacote baixado do Haumea nao e valido (sem Haumea.exe ou engine/hiiaka.py).'
                    }
                    if ($expected) {
                        $actual = (Get-FileHash -LiteralPath $zipForInstall -Algorithm SHA256).Hash.ToLowerInvariant()
                        if ($actual -ne $expected) {
                            if ($tryHash -lt 2) {
                                Say '  hash do pacote nao confere - baixando novamente...' 'Yellow'
                                Remove-Item -LiteralPath $zipForInstall -Force
                                continue
                            }
                            throw "O pacote baixado esta corrompido: SHA-256 $actual difere do oficial $expected. Verifique proxy/antivirus e tente novamente."
                        }
                        Write-Log 'SHA-256 do pacote confere com o digest da release.'
                    }
                    break
                }
            }
            $stagingPayload = Join-Path $script:TempWork 'payload'
            Say '  extraindo e instalando arquivos do executor...' 'DarkGray'
            Expand-ZipTo -ZipPath $zipForInstall -Destination $stagingPayload
            Remove-CacheFiles -Root $stagingPayload
            if (-not (Test-PayloadDir -Dir $stagingPayload)) { throw 'O pacote do Haumea nao contem Haumea.exe e engine\hiiaka.py apos a extracao.' }
            Stop-RunningHaumea -Dir $script:InstallDir
            Sync-Directory -Source $stagingPayload -Destination $script:InstallDir -Preserve ${function:Test-PreserveAppFile} -Label 'instalando executor'
            $newPayload = $true
        }
        if (-not (Test-PayloadDir -Dir $script:InstallDir)) { throw 'A instalacao do executor ficou incompleta (Haumea.exe ou engine\hiiaka.py ausente).' }
        Say "  executor instalado em $($script:InstallDir) (versao: $targetTag)" 'Green'
    }

    # ---- 4. Python 3.15 ---------------------------------------------------
    Step 4 'Detectando e instalando o Python 3.15 x64'
    $pyInfo = Get-PythonInfo -Exe $script:PythonExe
    if ($pyInfo -and $pyInfo.Ok) {
        Say "  Python portatil OK: $($pyInfo.Version) x64 ($($script:PythonExe))" 'Green'
    } else {
        Show-PythonCandidates
        $pyZip = $null
        if ($PythonZip) {
            $pz = [IO.Path]::GetFullPath($PythonZip)
            if (-not (Test-Path -LiteralPath $pz -PathType Leaf)) { throw "Python zip local nao encontrado: '$pz'." }
            $pyZip = $pz
            Say "  usando Python zip local: $pyZip" 'DarkGray'
        } else {
            $pyZip = Join-Path $script:TempWork 'python-3.15.2-embed-amd64.zip'
            Get-RemoteFile -Url $script:PythonUrl -Destination $pyZip -Label 'Python 3.15.2 portatil' -MinBytes 1000000 | Out-Null
        }
        $pyEntries = @(Get-ZipEntryNames -ZipPath $pyZip)
        if (-not (Test-ZipContains -Entries $pyEntries -Name 'python.exe')) { throw "O pacote do Python nao contem python.exe: '$pyZip'." }
        $stagingPy = Join-Path $script:TempWork 'python'
        Say '  extraindo Python portatil...' 'DarkGray'
        Expand-ZipTo -ZipPath $pyZip -Destination $stagingPy
        Sync-Directory -Source $stagingPy -Destination $script:PythonDir -Preserve $null -Label 'instalando Python'
        $pyInfo = Get-PythonInfo -Exe $script:PythonExe
        if (-not ($pyInfo -and $pyInfo.Ok)) {
            $verDesc = if ($pyInfo) { "$($pyInfo.Version) / $($pyInfo.Bits) bits" } else { 'sem resposta' }
            throw "O Python portatil foi extraido em '$($script:PythonDir)' mas nao passou no teste ($verDesc). O engine exige Python 3.15 x64."
        }
        Say "  Python portatil instalado: $($pyInfo.Version) x64 em $($script:PythonDir)" 'Green'
    }
    Repair-PythonEnv -PythonExe $script:PythonExe

    # ---- 5. pip e dependencias -------------------------------------------
    Step 5 'Instalando pip e verificando dependencias Python'
    $reqFiles = @(Get-RequirementFiles -Root $script:InstallDir)
    $pipVer = $null
    try {
        $pipVer = Install-PipIfMissing -PythonExe $script:PythonExe -Directory $script:PythonDir -WorkDir $script:TempWork
    } catch {
        if ($reqFiles.Count -gt 0) { throw }
        Say "  aviso: pip nao pode ser instalado agora ($($_.Exception.Message)). O engine nao precisa de pip para rodar." 'Yellow'
    }
    if ($pipVer) { Say "  pip: $pipVer" 'DarkGray' }
    if ($reqFiles.Count -gt 0) {
        foreach ($rf in $reqFiles) {
            Say "  instalando dependencias de $rf ..." 'DarkGray'
            $r = Invoke-Native -Exe $script:PythonExe -Arguments @('-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '-r', $rf)
            if ($r.ExitCode -ne 0) {
                $tail = (@($r.Output) | Where-Object { $_.Trim() } | Select-Object -Last 8) -join ' | '
                throw "pip install falhou para '$rf' (codigo $($r.ExitCode)). Verifique conexao, proxy ou conflito de versoes no requirements. Saida: $tail"
            }
            Say "  dependencias instaladas: $(Split-Path -Leaf $rf)" 'Green'
        }
    } else {
        Say '  nenhum requirements.txt no pacote - dependencias pip nao sao necessarias (stdlib + blake3 vendorizado).' 'DarkGray'
    }
    $blake = Test-VendorBlake3 -PythonExe $script:PythonExe -AppDir $script:InstallDir
    if (-not $blake.Ok) {
        throw "A dependencia nativa 'blake3' nao carregou com o Python '$($script:PythonExe)'. O engine exige Python 3.15 x64 (o .pyd vendorizado e cp315 win_amd64). Detalhe: $($blake.Output)"
    }
    Say '  dependencia vendorizada blake3: OK' 'Green'

    # ---- 6. WebView2 ------------------------------------------------------
    Step 6 'Verificando o runtime Microsoft Edge WebView2'
    if ($SkipWebView2) {
        Say '  verificacao ignorada (-SkipWebView2).' 'DarkGray'
    } elseif (Test-WebView2Installed) {
        Say '  WebView2 ja esta instalado.' 'DarkGray'
    } else {
        Say '  WebView2 ausente - obtendo o bootstrapper oficial da Microsoft...' 'DarkGray'
        $setupExe = $null
        if ($WebView2Installer) {
            $wv = [IO.Path]::GetFullPath($WebView2Installer)
            if (-not (Test-Path -LiteralPath $wv -PathType Leaf)) { throw "WebView2 bootstrapper local nao encontrado: '$wv'." }
            $setupExe = $wv
        } else {
            $setupExe = Join-Path $script:TempWork 'MicrosoftEdgeWebview2Setup.exe'
            Get-RemoteFile -Url $script:WebView2Url -Destination $setupExe -Label 'WebView2 bootstrapper' -MinBytes 100000 | Out-Null
        }
        if (Install-WebView2 -InstallerPath $setupExe) {
            Say '  WebView2 instalado.' 'Green'
        } else {
            Say '  aviso: WebView2 nao pode ser instalado automaticamente - o Windows 11 ja inclui o runtime; se o login embutido nao abrir, instale o WebView2 Runtime manualmente.' 'Yellow'
        }
    }

    # ---- 7. configuracao --------------------------------------------------
    Step 7 'Gravando configuracao (.env, registro e estado)'
    $envPath = Join-Path $script:DataDir '.env'
    if (Update-EnvFile -EnvPath $envPath -PythonExe $script:PythonExe) {
        Say "  .env atualizado em $($script:DataDir) (backup: .env.bak)" 'DarkGray'
    } else {
        Say '  .env ja estava atualizado.' 'DarkGray'
    }
    Install-LoaderSelf
    if ($NoRegistry) {
        Say '  registro HKCU\Software\Haumea nao alterado (-NoRegistry).' 'DarkGray'
    } else {
        Write-RegistryInfo -InstallDir $script:InstallDir -DataDir $script:DataDir -PythonExe $script:PythonExe -VersionTag $targetTag -LoaderPath $script:LoaderPath
        Say '  registro HKCU\Software\Haumea atualizado.' 'DarkGray'
    }
    $installedAt = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
    if (-not $newPayload -and $state -and $state.installedAt) { $installedAt = [string]$state.installedAt }
    $stateObj = [ordered]@{
        loaderVersion  = $script:LoaderVersion
        releaseTag     = $targetTag
        assetUpdatedAt = $assetUpdatedAt
        assetDigest    = $assetDigest
        installedAt    = $installedAt
        pythonExe      = $script:PythonExe
        installDir     = $script:InstallDir
        dataDir        = $script:DataDir
        loaderPath     = $script:LoaderPath
    }
    Write-State -Path $script:StateFile -State $stateObj
    Say "  estado salvo em $($script:StateFile)" 'DarkGray'

    # ---- 8. atalhos -------------------------------------------------------
    Step 8 'Criando atalhos'
    if ($NoShortcuts) {
        Say '  atalhos ignorados (-NoShortcuts).' 'DarkGray'
    } else {
        $linkDesktop = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'Haumea.lnk'
        $linkStart = Join-Path ([Environment]::GetFolderPath('Programs')) 'Haumea.lnk'
        $shortcutWorkDir = if ($script:LoaderPath -and ($script:LoaderPath -ine $script:AppExe)) { $script:DataDir } else { $script:InstallDir }
        foreach ($lnk in @($linkDesktop, $linkStart)) {
            try {
                New-HaumeaShortcut -LinkPath $lnk -TargetExe $script:LoaderPath -WorkingDir $shortcutWorkDir -IconPath $script:AppExe
                Say "  atalho criado: $lnk -> $($script:LoaderPath)" 'DarkGray'
            } catch {
                Say "  aviso: atalho nao criado em $lnk ($($_.Exception.Message))" 'Yellow'
            }
        }
    }

    # ---- 9. verificacao final --------------------------------------------
    Step 9 'Verificando a instalacao e finalizando'
    $missing = @()
    $checks = @(
        @($script:AppExe, 'Haumea.exe'),
        @((Join-Path $script:InstallDir 'engine\hiiaka.py'), 'engine\hiiaka.py'),
        @($script:PythonExe, 'python.exe'),
        @($envPath, '.env')
    )
    if ($script:LoaderPath -and ($script:LoaderPath -ine $script:AppExe)) {
        $checks += ,@($script:LoaderPath, (Split-Path -Leaf $script:LoaderPath))
    }
    foreach ($c in $checks) {
        if (-not (Test-Path -LiteralPath $c[0] -PathType Leaf)) { $missing += $c[1] }
    }
    if ($missing.Count -gt 0) { throw "Verificacao final falhou: ausente(s) $($missing -join ', ')." }
    $r = Invoke-Native -Exe $script:PythonExe -Arguments @((Join-Path $script:InstallDir 'engine\hiiaka.py'), '--help')
    if ($r.ExitCode -ne 0) {
        $tail = (@($r.Output) | Select-Object -Last 4) -join ' | '
        throw "O engine nao respondeu ao teste (hiiaka.py --help retornou $($r.ExitCode)): $tail"
    }
    Say '  engine OK (hiiaka.py --help)' 'Green'

    if (-not $NoLaunch) {
        $env:HAUMEA_PYTHON = $script:PythonExe
        try {
            Start-Process -FilePath $script:AppExe -WorkingDirectory $script:InstallDir | Out-Null
            Say '  Haumea aberto.' 'DarkGray'
        } catch {
            Say "  aviso: nao foi possivel abrir o Haumea automaticamente: $($_.Exception.Message)" 'Yellow'
        }
    }

    Say ''
    Say "  Instalacao concluida (release: $targetTag)" 'Green'
    Say "  executor : $($script:InstallDir)" 'DarkGray'
    Say "  dados    : $($script:DataDir)" 'DarkGray'
    Say "  python   : $($script:PythonExe)" 'DarkGray'
    Say "  log      : $($script:LogPath)" 'DarkGray'
}

# ---------------------------------------------------------------------------
# Execucao
# ---------------------------------------------------------------------------

$exitCode = 1
try {
    Initialize-Paths
    Initialize-LoaderTheme -DataDir $script:DataDir
    Invoke-Main
    $exitCode = 0
} catch {
    $ex = $_.Exception
    $msg = $ex.Message
    if ($ex -is [System.UnauthorizedAccessException] -or $ex -is [System.Security.SecurityException]) {
        $msg = "Sem permissao de acesso: $msg. Use pastas com permissao de escrita (-DataDir, -InstallDir, -PythonDir) ou execute com uma conta autorizada."
    }
    try {
        Say ''
        if ($script:UseVt) { Write-Host ((Get-Ansi 'Red' -Bold) + "ERRO: $msg" + "$($script:Esc)[0m") } else { Write-Host "ERRO: $msg" -ForegroundColor Red }
        Write-Log "ERRO: $msg"
    } catch { }
    if ($script:LogPath) { Write-Themed "Log: $($script:LogPath)" 'DarkGray' }
    $exitCode = 1
} finally {
    try { Flush-Log } catch { }
    try {
        if ($script:TempWork -and (Test-Path -LiteralPath $script:TempWork)) {
            Remove-Item -LiteralPath $script:TempWork -Recurse -Force -ErrorAction SilentlyContinue
        }
    } catch { }
}
exit $exitCode
