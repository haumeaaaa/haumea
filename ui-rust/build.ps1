# Build haumea-ui with the relocated D: toolchain and the rust-lld + stub-CRT link setup.
# Usage: powershell -ExecutionPolicy Bypass -File build.ps1 [extra cargo args]
$ErrorActionPreference = "Stop"
$env:CARGO_HOME = "D:\HaumeaDev\cargo-home"
$env:RUSTUP_HOME = "D:\HaumeaDev\rustup-home"
$env:TEMP = "D:\HaumeaDev\temp"
$env:TMP = "D:\HaumeaDev\temp"
$env:RUSTFLAGS = "-C link-arg=D:/HaumeaDev/genlibs/msvcrt/crt_startup.obj -C link-arg=D:/HaumeaDev/genlibs/msvcrt/rtti_stub.obj -C link-arg=D:/HaumeaDev/genlibs/msvcrt/tls_support.obj -L native=D:/HaumeaDev/genlibs/libs"
Set-Location $PSScriptRoot
& "D:\HaumeaDev\cargo-home\bin\cargo.exe" build --release @args
exit $LASTEXITCODE
