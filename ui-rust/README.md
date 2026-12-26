# ui-rust — front alternativo em Rust/GPUI (WIP)

Protótipo de HUD acelerada por GPU (GPUI 0.3, backend Direct3D 11 no Windows) para
o Haumea. **Não substitui o app WPF** (`src/`): o `main.rs` ainda não tem entrypoint
funcional (`fn main() {}`) e os módulos (`ui`, `hub`, `engine`, `accounts`, `roblox`,
`planets`, `license`, ...) estão em desenvolvimento.

`vendor/embed-resource` é um patch local de `embed-resource` para o `build.rs` do
GPUI não precisar de `cl.exe`; `Cargo.lock` acompanha o projeto.

## Build

`build.ps1` e `.cargo/config.toml` apontam para o toolchain portátil do ambiente
onde o protótipo foi compilado:

```text
D:\HaumeaDev\cargo-home\bin\cargo.exe      cargo/rustc (Rust 1.100.1)
D:\HaumeaDev\rustup-home
D:\HaumeaDev\target                         target-dir
D:\HaumeaDev\genlibs\lldwrap.exe            linker (rust-lld + stubs de CRT)
D:\HaumeaDev\genlibs\gpui-shaders           shaders D3D11 pré-compilados
D:\HaumeaDev\genlibs\msvcrt\*.obj           stubs de CRT
D:\HaumeaDev\genlibs\libs                    libs nativas
```

Esses artefatos não estão versionados aqui. Para compilar em outra máquina:

- ou instale rustup + Rust 1.100+ + Visual Studio Build Tools (linker MSVC) e
  remova os caminhos `D:/HaumeaDev/...` de `build.ps1` e `.cargo/config.toml`
  (`target-dir`, `linker`, `GPUI_SHADERS_DIR` e `RUSTFLAGS`) para usar o toolchain
  padrão;
- ou replique o layout em `D:\HaumeaDev` e rode
  `powershell -ExecutionPolicy Bypass -File .\build.ps1`.
