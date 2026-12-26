# Guia do desenvolvedor — Haumea

Ponto de partida para quem vai mexer no Haumea: ambiente, como rodar o app e o
engine, como rodar a suíte de conformidade sUNC e onde cada coisa mora.
Referência: [ARCHITECTURE.md](ARCHITECTURE.md), [BUILD.md](BUILD.md),
[CONFIGURATION.md](CONFIGURATION.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md) e
[SUNC.md](SUNC.md).

## 1. O que é o Haumea

Executor de scripts Luau para Roblox no Windows x64, dividido em:

- **HUD WPF (.NET 9, `src/`)** — janela, tema espacial, editor Orbit, Dock, Belt,
  Search, Multi-Accounts, gate de licença e telemetria.
- **Engine Python 3.15 (`src/engine/`)** — compila/assina/injeta o bytecode no
  processo do Roblox e mantém o runtime injetado (`prelude.py`), o serviço loopback
  (`bridge.py`) e a leitura de memória Luau (`kuiper.py`, `luau_heap.py`).

A HUD chama o engine por CLI (`python engine/hiiaka.py --pid <pid> --script-file ...`,
`engine/inject.py`, `engine/probe.py`) e lê JSON no stdout. O engine fala com o
bridge em `127.0.0.1:47821` (token em `%LOCALAPPDATA%\Haumea\bridge.token`) para
filesystem, clipboard, janela e compilação dinâmica (`/lsc`).

Há também um front alternativo em desenvolvimento, `ui-rust/` (Rust + GPUI), que não
substitui o app WPF e não é necessário para o resto funcionar.

## 2. Mapa do repositório

```text
src/                     app WPF (.NET 9): XAML, code-behind, Models, Services, Views, Themes
src/engine/              engine Python 3.15 + runtime Luau
  hiiaka.py              CLI de execução de script
  inject.py              CLI do Inject / Auto Inject (só bootstrap)
  probe.py               checagem de prontidão do Roblox/sessão
  compat.py, hostvm.py   resolução de APIs de executor no host (HTTP, loadstring)
  namaka.py, kuiper.py   injeção, janela/menu ESC, leitura de memória
  luau_codec.py, ringer.py  bytecode Luau + assinatura/pacote
  prelude.py             wrapper RobloxScript injetado + APIs de executor
  bridge.py              serviço loopback (filesystem/clipboard/window/lsc/runtime ops)
  luau_heap.py           decodificação de objetos GC do heap Luau (52ce)
  roblox_compat.py       gate de build do Roblox (manifesto, detecção, latest Roblox)
  roblox_compat.json     builds suportadas (version-52ce6b53b208434f, 0.751.0.7511605)
  signer/                tabelas de assinatura (sem a chave privada)
  tools/                 luau.exe, luau-compile.exe
  vendor/blake3/         extensão nativa cp315-win_amd64
installer/HaumeaSetup/   instalador desktop (WPF), embute o HaumeaLoader.exe
loader/                  fonte C# do bootstrap HaumeaLoader + build.ps1
HaumeaLoader.cmd         script PS completo do loader (embutido no exe)
ui-rust/                 front experimental GPUI (WIP, ver ui-rust/README.md)
workspace/unc/kaiddd/    suíte Kawaii-sUNC usada para validar o engine
tools/sunc/              driver do daemon no jogo e scripts da suíte (ver tools/sunc/README.md)
config/                  haumea.env.example, registry.example.json
docs/                    documentação + capturas
```

## 3. Ambiente

| Item | Versão / observação |
|---|---|
| SO | Windows 10/11 x64 (o projeto não roda em Linux; ver ARCHITECTURE.md) |
| .NET | SDK 9 ou mais novo — target `net9.0-windows` (build verificado com SDK 11.0.101) |
| Python | **3.15 x64** — o `vendor/blake3/blake3.cp315-win_amd64.pyd` só carrega nessa versão |
| Roblox Player | necessário para testar Dock/Inject/Execute e a suíte sUNC |
| WebView2 Runtime | usado pelo login embutido do Multi-Accounts |
| Rust (opcional) | só para `ui-rust/` (ver ui-rust/README.md) |

Resolução do Python pelo app e pelo engine: `HAUMEA_PYTHON` → campo Python do
CONFIG (`settings.json`) → `%LOCALAPPDATA%\Python\pythoncore-3.15-*` mais recente →
`python` do PATH.

## 4. Rodar o app em desenvolvimento

```powershell
# build Debug
dotnet build .\src\Haumea.csproj -c Debug

# rodar direto do build
dotnet run --project .\src\Haumea.csproj -c Debug
```

Em build **Debug** dá para liberar o gate sem licença:

```powershell
$env:HAUMEA_AUTH_MODE = 'open'      # ou um .env com HAUMEA_AUTH_MODE=open
dotnet run --project .\src\Haumea.csproj -c Debug
```

`HAUMEA_AUTH_*` e `HAUMEA_ENV_FILE` só existem em Debug. Builds **Release** sempre
validam `<dados>\keys.json` (ECDSA P-256) + login local. O `.env` pode ficar na
pasta do executável, em `%LOCALAPPDATA%\Haumea\.env` ou no caminho de
`HAUMEA_ENV_FILE`; variáveis já no ambiente vencem o arquivo. Detalhes em
[CONFIGURATION.md](CONFIGURATION.md).

Para publicar e instalar como o usuário final:

```powershell
dotnet publish .\src\Haumea.csproj -c Release -o .\publish
powershell -ExecutionPolicy Bypass -File .\loader\build.ps1
powershell -ExecutionPolicy Bypass -File .\install.ps1 -NoLaunch
```

O `install.ps1` copia `publish/` para `%LOCALAPPDATA%\Haumea\app` (ou `-InstallDir`),
copia o `HaumeaLoader.exe` da raiz do repo para `<DataDir>\HaumeaLoader.exe` e cria
atalhos/lançamento apontando para o loader (se o exe do loader não existir, avisa e
cai para `Haumea.exe`). Para o fluxo oficial, compile o loader **antes** do
`dotnet publish` do `HaumeaSetup` — o setup embute `..\..\HaumeaLoader.exe` como
recurso.
**Atenção:** `hiiaka.py`, `inject.py`, `_run.py` e os scripts de `tools/sunc/`
usam o engine **instalado** em `%LOCALAPPDATA%\Haumea\app\engine`. Depois de editar
`src/engine/`, sincronize para lá (publish + install, ou copie os arquivos).
Depois de editar `src/engine/prelude.py`, é obrigatório relançar o Roblox
(`tools\sunc\relaunch.ps1`): o runtime só troca de prelude em sessão nova.

### Dados de runtime (fora do git)

```text
%LOCALAPPDATA%\Haumea\          (ou HAUMEA_HOME)
  app\            binários + engine instalados (espelhados pelo loader)
  HaumeaLoader.exe  bootstrapper instalado (alvo dos atalhos)
  python\         Python portátil (se instalado pelo setup)
  .env            configuração local (opcional)
  keys.json       registro assinado de licenças
  accounts.json   contas locais (PBKDF2)
  settings.json   preferências + sessão
  loader-state.json  release instalada (tag/data/digest) + loaderPath
  loader.log      log do loader
  roblox_latest.json cache da última versão do Roblox Player (gate, TTL 600 s)
  workspace\      área do readfile/writefile e dos testes sUNC
  scripts\        Belt
  bridge.token    token do serviço loopback
  telemetry.jsonl, *.log, stack_layout.json, hub_state.json, dyn_slot.json, ...
```

Nada disso vai para o repositório (ver `.gitignore`).

## 5. Engine direto (sem a HUD)

```powershell
# executar um script .luau no Roblox já aberto (PID)
python .\src\engine\hiiaka.py --pid 1234 --script-file .\meu_script.luau --timeout 8

# só pré-processar/compilar (gera artefato) e depois injetar o artefato
python .\src\engine\hiiaka.py --pid 1234 --script-file .\meu_script.luau --prepare --artifact-out .\a.bin
python .\src\engine\hiiaka.py --pid 1234 --inject-artifact .\a.bin

# injetar só o bootstrap (sem rodar script)
python .\src\engine\inject.py --pid 1234

# checar prontidão do processo/sessão (DataModel, place, pool_left, session)
python .\src\engine\probe.py --pid 1234
```

A saída é JSON no stdout (`ok`, `status`, `error`, `elapsed`, `pool_left`, ...).
O bridge sobe sozinho na primeira chamada (`bridge.ensure_running()`); se o
processo do bridge ficar preso, mate-o e deixe subir de novo. Nos scripts do engine,
`readfile`/`writefile` enxergam apenas `%LOCALAPPDATA%\Haumea\workspace` (paths
fora dessa raiz são rejeitados).

Gate de build do Roblox (`roblox_compat.py`): todo comando que toca um PID
(`hiiaka.py`, `inject.py`, `probe.py`) checa se a build do processo está em
`roblox_compat.json` e se a versão mais recente do Roblox Player (cache de 10 min em
`roblox_latest.json`) também está. Falha fechada com `status: roblox_unsupported`,
`client_version`, `supported_versions`, `latest_roblox` e exit 1 (`probe.py` ainda
devolve `ok:false, supported:false`). Para testar outro manifesto sem editar o repo,
use `HAUMEA_ROBLOX_COMPAT=<caminho do json>`; para desligar a consulta online,
`HAUMEA_ROBLOX_ONLINE=0`. Ao suportar uma build nova, adicione a entrada em
`src/engine/roblox_compat.json` (o mesmo arquivo é lido pela HUD via
`Services/RobloxCompat.cs`), valide a suíte sUNC na build e sincronize o engine para
o app instalado.

O loader (`HaumeaLoader.cmd` / `loader/HaumeaLoader.cs`) é a porta de entrada da
instalação: consulta `releases/latest`, compara tag/`updated_at`/`digest` com
`loader-state.json`, baixa e valida o zip, espelha em `<DataDir>\app`, se copia para
`<DataDir>\HaumeaLoader.exe` e cria atalhos para si. Para testar sem tocar na
instalação real, use `-Payload` + `-DataDir` temporário:

```powershell
powershell -ExecutionPolicy Bypass -File .\loader\build.ps1
.\HaumeaLoader.exe -Payload "$env:LOCALAPPDATA\Haumea\app" -DataDir "$env:TEMP\haumea-loader-test" `
  -PythonDir "$env:LOCALAPPDATA\Python\pythoncore-3.15-64" -NoLaunch -NoShortcuts -NoRegistry -SkipWebView2
```

**Nunca** rode o loader sem `-Payload` contra o `%LOCALAPPDATA%\Haumea\app` real se
a release pública estiver atrás do repo (o loader faz downgrade para a release do
GitHub).

## 6. Rodar a suíte sUNC (Kawaii-sUNC)

A suíte fica em `workspace/unc/kaiddd/` e roda **dentro** do Roblox usando o
`readfile` do executor. O fluxo detalhado, o estado atual e as falhas estão em
[SUNC.md](SUNC.md); o resumo operacional:

```powershell
# 1. publicar a suíte no workspace de runtime
$ws = Join-Path $env:LOCALAPPDATA 'Haumea\workspace'
New-Item -ItemType Directory -Force (Join-Path $ws 'unc') | Out-Null
Copy-Item -Recurse -Force .\workspace\unc\* (Join-Path $ws 'unc')

# 2. relançar o Roblox de teste (place 90441122676618), minimizado, e injetar o daemon
powershell -ExecutionPolicy Bypass -File .\tools\sunc\relaunch.ps1

# 3. rodar a suíte pela primeira vez e nos ciclos seguintes
python .\tools\sunc\hcmd.py _sunc_cmd.luau 900

# 4. resumir o relatório (o parser aceita o caminho do run.txt)
python .\tools\sunc\parse_unc.py "$ws\unc\run.txt"
# relatório completo:  %LOCALAPPDATA%\Haumea\workspace\unc\run.txt
# link do sUNC:        %LOCALAPPDATA%\Haumea\workspace\unc\link.txt
```

Ciclo de mudança no prelude (`src/engine/prelude.py`):

1. editar o arquivo;
2. incrementar `__haumea_prelude_ver` (linha ~57) — o runtime só recarrega o prelude
   quando a versão muda;
3. `python .\tools\sunc\_check_prelude.py` — compila/empacota o `haumea_daemon.luau`
   pelo `namaka` sem tocar no Roblox (smoke test);
4. sincronizar `src/engine` → `%LOCALAPPDATA%\Haumea\app\engine`;
5. `relaunch.ps1` → `hcmd.py _sunc_cmd.luau 900` → `parse_unc.py`.

### Regras que quebram silenciosamente

- `prelude.py` é Python que **gera** Luau: o Luau gerado não pode estourar o limite
  de 200 registradores locais por função — mantenha helpers dentro de funções/blocos,
  sem `local` de topo acumulados.
- `prelude.py` em UTF-8 sem BOM e LF.
- Nada de `http_proxy`/`https_proxy`/`HTTP_PROXY`/`HTTPS_PROXY` no ambiente ao
  relançar o Roblox (o `relaunch.ps1` remove essas variáveis).
- Roblox sempre minimizado durante o relançamento/injeção (`relaunch.ps1` cuida disso).
- Cada compilação dinâmica de loadstring consome um slot fresco do bridge
  (`dyn_slot.json`) — o pool é finito e se renova ao reiniciar o Roblox.

## 7. Estado atual

- App WPF: compila em Debug (`dotnet build src\Haumea.csproj -c Debug`, 0 erros; o
  único aviso é CS8602 pré-existente em `Views/LuauEditor.xaml.cs`).
- Engine: 13 módulos (`src/engine/*.py`) passam em `python -m py_compile`, incluindo `roblox_compat.py`.
- Suíte sUNC (prelude v5.56, cliente fresh `version-52ce6b53b208434f`, 26/12/2026):
  **86/86 (100%)** — ver [SUNC.md](SUNC.md).
- Gate de compatibilidade: builds `52ce` passam; manifesto sem a build ou build
  desconhecida retornam `roblox_unsupported` em `hiiaka.py`, `inject.py` e `probe.py`.
- Loader: `HaumeaLoader.exe` compila via `loader\build.ps1`; testado com `-Payload`
  em DataDir temporário (self-install em `<DataDir>\HaumeaLoader.exe`, estado,
  atalho e caminho online com release atual).
- `HaumeaSetup`: compila com o loader embutido e roda em `--silent --no-shortcuts
  --no-launch` com payload local.
- `ui-rust/`: protótipo sem entrypoint real; build dependente do toolchain portátil
  descrito em `ui-rust/README.md`.

Para checar sintaxe do engine depois de editar:

```powershell
Get-ChildItem .\src\engine\*.py | ForEach-Object { python -m py_compile $_.FullName }
```

## 8. O que nunca commitar

`keys.json*`, `accounts.json`, `settings.json`, `.env`, `*.token`, `*.pem`,
`bridge_dbg.log`, `telemetry.jsonl`, workspace de runtime (só a suíte versionada
entra), `bin/`, `obj/`, `publish/`, `__pycache__/`, caches e dumps. Antes de
commitar, confira `git status` e `git diff --cached --stat`.

## 9. Fluxo de git

- `main` é a linha principal; use branches curtas (`fix/...`, `feat/...`).
- Commits pequenos, mensagem no imperativo ("Add...", "Fix..."), como no histórico do app.
- Antes de abrir PR: `py_compile` do engine, `dotnet build src\Haumea.csproj -c Debug`
  e — se mexeu no runtime/Luau — a suíte sUNC (seção 6) com o antes/depois anotado.
