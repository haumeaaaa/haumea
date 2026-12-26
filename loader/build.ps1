[CmdletBinding()]
param(
    [string]$Output = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $Output) { $Output = Join-Path $root 'HaumeaLoader.exe' }
$Output = [IO.Path]::GetFullPath($Output)

$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $csc -PathType Leaf)) {
    throw "Compilador C# nao encontrado em '$csc'."
}

foreach ($required in @(
    (Join-Path $PSScriptRoot 'HaumeaLoader.cs'),
    (Join-Path $PSScriptRoot 'app.manifest'),
    (Join-Path $root 'HaumeaLoader.cmd'),
    (Join-Path $root 'src\Assets\haumea.ico')
)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Arquivo obrigatorio ausente: '$required'."
    }
}

$tmpOutput = Join-Path $PSScriptRoot 'HaumeaLoader.exe'
if (Test-Path -LiteralPath $tmpOutput) { Remove-Item -LiteralPath $tmpOutput -Force }
$outDir = Split-Path -Parent $Output
if ($outDir -and -not (Test-Path -LiteralPath $outDir)) {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
}

Push-Location $PSScriptRoot
try {
    & $csc /nologo /target:exe /platform:anycpu /optimize+ /reference:System.dll `
        /win32icon:..\src\Assets\haumea.ico `
        /win32manifest:app.manifest `
        /resource:..\HaumeaLoader.cmd,HaumeaLoader.cmd `
        /out:HaumeaLoader.exe HaumeaLoader.cs
    if ($LASTEXITCODE -ne 0) {
        throw "Falha na compilacao (csc exit $LASTEXITCODE)."
    }
    Move-Item -LiteralPath $tmpOutput -Destination $Output -Force
    Write-Host "EXE gerado: $Output"
    Write-Host "Icone: $(Join-Path $root 'src\Assets\haumea.ico')"
    Write-Host "Payload embutido: $(Join-Path $root 'HaumeaLoader.cmd')"
} finally {
    Pop-Location
    if (Test-Path -LiteralPath $tmpOutput) { Remove-Item -LiteralPath $tmpOutput -Force -ErrorAction SilentlyContinue }
}
