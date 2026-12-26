# Arquitetura do Haumea

## Visão geral

O Haumea é uma suíte de execução Luau para Roblox no Windows, formada por uma HUD WPF (.NET 9) e um engine Python. A interface controla scripts, alvos Roblox, telemetria, contas e configuração; o engine compila, assina e injeta o bytecode no processo do Roblox.

O repositório público contém **apenas o Haumea**. Qualquer emissor de licenças (aplicativo web, servidor de API, painel administrativo ou chaves) é um projeto separado, privado, que se comunica com o Haumea somente pelos contratos descritos em [CONFIGURATION.md](CONFIGURATION.md).

## Estrutura do repositório

```text
haumea/
├── README.md
├── HaumeaLoader.cmd
├── install.ps1
├── install.cmd
├── .gitignore
├── loader/
│   ├── HaumeaLoader.cs
│   ├── build.ps1
│   └── app.manifest
├── installer/
│   ├── README.md
│   └── HaumeaSetup/
├── config/
│   ├── README.md
│   ├── haumea.env.example
│   └── registry.example.json
├── docs/
│   ├── ARCHITECTURE.md
│   ├── BUILD.md
│   ├── CONFIGURATION.md
│   ├── TROUBLESHOOTING.md
│   └── haumea_*.png
└── src/
    ├── Haumea.csproj
    ├── App.xaml
    ├── App.xaml.cs
    ├── MainWindow.xaml
    ├── MainWindow.xaml.cs
    ├── app.manifest
    ├── Assets/
    ├── Models/
    ├── Services/
    │   └── Auth/
    │       ├── AuthConfig.cs
    │       ├── AuthService.cs
    │       ├── LicenseModels.cs
    │       ├── RegistryLicenseProvider.cs
    │       └── RemoteLicenseProvider.cs
    ├── Themes/
    ├── Views/
    └── engine/
        ├── bridge.py
        ├── compat.py
        ├── hostvm.py
        ├── hiiaka.py
        ├── inject.py
        ├── kuiper.py
        ├── luau_codec.py
        ├── luau_heap.py
        ├── namaka.py
        ├── prelude.py
        ├── probe.py
        ├── ringer.py
        ├── roblox_compat.json
        ├── roblox_compat.py
        ├── signer/
        ├── tools/luau-compile.exe
        ├── tools/luau.exe
        └── vendor/blake3/
```

Pastas geradas (`bin/`, `obj/`, `publish/`, `__pycache__/`) e arquivos locais (`.env`, `keys.json`, `accounts.json`, `settings.json`, `telemetry.jsonl`) ficam fora do controle de versão pelo `.gitignore`.

## Componentes da aplicação

| Componente | Arquivo(s) | Responsabilidade |
|---|---|---|
| HUD | `MainWindow.xaml`, `MainWindow.xaml.cs`, `Themes/Space.xaml`, `Views/` | Janela WPF, tema espacial, navegação, editor Luau, Dock, configuração, gate de licença e toasts. |
| Núcleo de serviços | `Services/*.cs` | Configuração, caminhos, engine, varredura de processos/janelas Roblox, fila de execução, Auto-Execute, Multi-Accounts, telemetria e busca de scripts. |
| Autenticação | `Services/Auth/*.cs` | Configuração por ambiente, modos de licença, validação e ativação de chaves. |
| Engine | `engine/*.py` | Compilação Luau, assinatura, compatibilidade de executor, gate de build do Roblox, leitura de memória, injeção e probe. |
| Bootstrap | `HaumeaLoader.cmd`, `loader/HaumeaLoader.cs` | `HaumeaLoader.exe`: consulta a última release no GitHub, confere SHA-256, instala o app em `<DataDir>\app`, garante Python/WebView2, se copia para `<DataDir>\HaumeaLoader.exe`, cria atalhos para si e abre o `Haumea.exe`. |
| Setup | `installer/HaumeaSetup/*` | `HaumeaSetup.exe`: instala app + Python + WebView2 + loader embutido, grava `.env`/registro/estado, cria atalhos para o loader e o abre. |
| Recursos | `Assets/haumea.ico` | Ícone do executável, da janela e dos atalhos. |

### Engine Python

| Módulo | Papel |
|---|---|
| `hiiaka.py` | CLI de execução: recebe o script, chama `compat`, compila, assina, injeta e devolve JSON. |
| `inject.py` | CLI do Inject/Auto Inject: injeta apenas o bootstrap `__HAUMEA_SESSION` no `CoreGui`, sem executar script do usuário. |
| `probe.py` | Verifica prontidão do processo Roblox, place, pool de alvos e presença da sessão Haumea; expõe `supported`, `client_version`, `supported_versions` e `latest_roblox`. |
| `roblox_compat.py` | Gate de compatibilidade: detecta a build do processo Roblox (`version-<hash>` pelo caminho do executável), lê `roblox_compat.json`, consulta a última versão do Roblox Player (cache `roblox_latest.json`, TTL 600 s, fallback offline) e falha fechado com `roblox_unsupported` se a build não estiver listada ou se o Roblox mais novo ainda não for suportado. |
| `roblox_compat.json` | Manifesto de builds suportadas: `supported[]` com `client_version_upload`, `player_version`, `verified`, `sunc`, e `latest_checked`. `src/Services/RobloxCompat.cs` lê o mesmo arquivo na HUD. |
| `namaka.py` | Orquestra janela do Roblox, menu ESC oculto, alocação no processo e restauração de janela/foco. |
| `kuiper.py` | Leitura de memória do processo e resolução do DataModel. |
| `luau_codec.py` | Compila Luau com `tools/luau-compile.exe`, decodifica bytecode (protótipos, metadados e constantes), gera assinatura canônica de proto e o mapa de constantes `-O1` usado pelo runtime. |
| `ringer.py` | Assinatura e empacotamento do bytecode. |
| `compat.py` | Resolve chamadas de executor no host (`HttpGet`, `request`, `loadstring`, etc.) antes da compilação; quando o payload só existe em runtime, delega ao `hostvm.py`. |
| `hostvm.py` | Executa o script em um sandbox Luau no host (`tools/luau.exe`), intercepta HTTP/`loadstring` e captura o payload final autocontido para o `compat.py`, incluindo o argumento `buffer` que o payload final recebe em runtime. |
| `prelude.py` | Monta o wrapper RobloxScript que roda dentro do ModuleScript injetado: `getgenv()` persistente via `shared`, HTTP síncrono por `HttpService:RequestInternal`, filesystem/clipboard pelo bridge e APIs de executor. Inclui cache real sobre as tabelas fracas do registry (`getreg()`), `debug.getconstant(s)` com constantes `-O1` e `debug.getstack/setstack` sobre a CallInfo do thread. |
| `bridge.py` | Serviço loopback `127.0.0.1:47821` tokenizado: arquivos, clipboard, foco da janela e `/lsc` (compila chunk Luau no host e o embute em um slot de ModuleScript fresco para `debug.loadmodule`). Ops de runtime: `regget`, `dbgconsts`/`dbgsetconst`, `protograft`, `stackget`/`stackset` (layout CallInfo em `stack_layout.json`), hooks e conexões. |
| `luau_heap.py` | Decodificação de objetos GC do heap Luau do Roblox 52ce (strings, tabelas, closures, upvalues, protos) lendo a memória pelo `kuiper.py` sem executar código dentro do jogo. Base do `gvgcapply`/`gvmgccount` (GC da game VM). |

O `prelude.py` faz o loadstring dinâmico de runtime sem recompilar o script hospedeiro: envia o source ao endpoint `/lsc` do bridge, recebe o caminho do slot CoreGui, e chama `debug.loadmodule(slot)` para obter a função Luau, com cache por source. Cada compilação aloca seu próprio buffer remoto, então closures de chunks diferentes continuam independentes. O bridge reserva esse slot em `dyn_slot.json` para o `namaka.collect_candidates` não reutilizá-lo como alvo de injeção.

Estado medido na suíte Kawaii-sUNC em 26/12/2026 (cliente fresh, Roblox `0.751.0.7511605` / `version-52ce6b53b208434f`, prelude `haumea-prelude-v5.56`): **86/86 (100%)**. O detalhamento das correções e o procedimento de rodada estão em [SUNC.md](SUNC.md). `debug.getstack`/`setstack` dependem de `%LOCALAPPDATA%\Haumea\stack_layout.json` (offsets de CallInfo do build; o campo `pid` precisa ser o processo atual ou 0).

O pool de slots frescos de ModuleScript é finito e se renova ao reiniciar o Roblox.

O engine usa `ctypes.WinDLL`, `luau-compile.exe` e a extensão `vendor/blake3/blake3.cp315-win_amd64.pyd`. Por isso ele exige **Windows x64 com Python 3.15 x64** e não roda em Linux.

## Fluxos principais

### Execução de script

1. A HUD enfileira a aba ativa em `MainWindow`.
2. `EngineRunner.LaunchAsync` executa `python engine/hiiaka.py --pid <pid>` com o código do script.
3. `hiiaka.py` aplica `compat.py`, gera bytecode, assina com `ringer.py` e injeta via `namaka.py`/`kuiper.py`.
4. O engine imprime um JSON de resultado; a HUD atualiza a aba, a telemetria (`telemetry.jsonl`) e o cartão de último script.

### Inject e Auto Inject

`EngineRunner.InjectAsync` chama `engine/inject.py --pid <pid>`. O `namaka.inject(..., prepared=False)` esconde a janela do Roblox, abre e fecha o menu via ESC sem exibi-lo, confirma o fechamento e restaura a janela e o foco anteriores. A HUD cobre o retângulo do Roblox com um freeze-frame click-through (`Services/InjectVeil.cs`) durante a chamada para a janela não desaparecer da tela. O estado de injeção é mantido por PID e `probe.py` informa `session` ao reabrir o app.

### Atualização, loader e gate de compatibilidade

O ponto de entrada da instalação é o bootstrapper `HaumeaLoader.exe` (atalhos da Área de Trabalho/Menu Iniciar e `HaumeaSetup.exe` apontam para ele). O loader embute o `HaumeaLoader.cmd` e, a cada execução:

1. consulta `https://api.github.com/repos/haumeaaaa/haumea/releases/latest`, localiza o asset `Haumea-app-win-x64.zip` e compara `releaseTag`, `assetUpdatedAt` e `assetDigest` com `<DataDir>\loader-state.json`;
2. quando não há payload local (`-Payload`) e a release mudou (ou `-Force`), baixa o zip, valida a estrutura (`Haumea.exe`, `engine/hiiaka.py`) e o SHA-256 contra o `digest` do release e espelha o conteúdo em `<DataDir>\app` com `Sync-Directory` (arquivos fora do pacote são removidos; `.env*` são preservados);
3. garante Python 3.15 x64 portátil em `<DataDir>\python`, pip/dependências e WebView2;
4. se o loader que está rodando veio de outro caminho (`HAUMEA_LOADER_SOURCE` no wrapper C# ou `HL_SELF` no `.cmd`), copia a si mesmo para `<DataDir>\HaumeaLoader.exe` (`HaumeaLoader.cmd` como fallback) — fora de `InstallDir`, para o espelhamento não apagá-lo;
5. grava `<DataDir>\.env`, `HKCU\Software\Haumea` (incluindo `LoaderPath`/`LoaderVersion`), `loader-state.json` (com `loaderPath`) e atalhos apontando para o loader (ícone do `Haumea.exe`);
6. valida a instalação (`hiiaka.py --help`) e abre `<InstallDir>\Haumea.exe`.

O gate de compatibilidade fica no engine (`roblox_compat.py`) e é aplicado em `hiiaka.py` (default, `--prepare`, `--inject-artifact`), `inject.py` e `probe.py`. A build alvo é detectada pelo caminho do processo (`Versions\version-<16 hex>\RobloxPlayerBeta.exe`) e precisa estar em `roblox_compat.json`; além disso, se a consulta online à versão mais recente do Roblox Player (`clientsettingscdn.roblox.com`) indicar uma build fora do manifesto, o gate bloqueia. A checagem online usa cache de 10 min em `<DataDir>\roblox_latest.json`; `HAUMEA_ROBLOX_ONLINE=0` desliga a consulta e `HAUMEA_ROBLOX_COMPAT=<arquivo>` sobrescreve o manifesto (testes). Em falha, o status é `roblox_unsupported` com `client_version`, `supported_versions` e `latest_roblox`; na HUD (`Services/RobloxCompat.cs`, `PlanetScanner.cs`, `MainWindow.xaml.cs`), o alvo aparece como `UNSUPPORTED`/`ROBLOX UNSUPPORTED` e Inject, Auto Inject e Execute são bloqueados antes de chamar o engine.

### Multi-Accounts

A aba Multi-Accounts usa WebView2 (`Views/RobloxLoginWindow`) para login manual ou aceita o cookie `.ROBLOSECURITY` colado. O cookie é guardado apenas protegido por DPAPI no arquivo `roblox_accounts.json`. `RobloxAuthService` obtém um auth ticket e abre uma instância Roblox por conta; `Services/RobloxMultiInstanceGuard` mantém o mutex `ROBLOX_singletonEvent` durante a vida da janela.

### Busca de scripts

`Services/ScriptHubService.cs` consulta ScriptBlox e RobloxScripts em paralelo, normaliza e ordena resultados localmente, trata falha parcial/total e permite carregar o script no editor ou salvar no Belt.

## Autenticação

O gate é **fail-closed** em builds Release: sempre registro local assinado + login. A única chave criptográfica no executável é a chave **pública** ECDSA P-256 (`LicensePublicKey.SpkiBase64`); a chave privada de assinatura nunca sai da máquina do dono.

```text
Build Release                     Build DEBUG
─────────────────                 ─────────────
AuthConfig.Load()                 Variáveis .env / ambiente
  │ (ignora HAUMEA_AUTH_*)          │
  ▼                                 ▼
AuthMode.Registry              AuthConfig.Load()
  │                              ├── open (sem provedor)
  │                              ├── registry
  │                              └── remote (HTTP)
  ▼                                 ▼
RegistryLicenseProvider        AuthService
(ECDSA P-256, leitura)              │
  │                                 ▼
  └──────────────► AuthService ◄────┘
                       │
                       ▼
      MainWindow (KeyGateOverlay / License gate)
```

- **Release**: `AuthConfig` não lê `HAUMEA_AUTH_*` nem `HAUMEA_ENV_FILE`; `Mode` é `Registry` e `RegistryPath` é sempre `<dados>/keys.json`. `open` e `remote` não existem na build.
- **`registry`**: valida um registro JSON local assinado com ECDSA P-256 (SHA-256, P1363, payload `v3|...` incluindo `hwid`). O registro é somente leitura: o app nunca grava nem re-assina `keys.json`. O `RedeemKey` apenas valida e carimba uso em memória; o vínculo single-use persistente fica em `accounts.json` (uma key já usada por outra conta local é recusada).
- **`hwid`**: `HaumeaMachine.Id` (SHA-256 do `MachineGuid` do Windows) é exibido no gate e em CONFIG; quando o registro assinado traz `hwid`, a key só funciona naquela máquina.
- **`open` / `remote` (apenas DEBUG)**: modo aberto sem provedor ou validação HTTP em `HAUMEA_AUTH_URL` (`POST /api/validate` e `POST /api/redeem`).
- **Configuração inválida (DEBUG)**: o app falha fechado e mostra a mensagem de erro de configuração no gate, em vez de liberar o workspace silenciosamente.

O gate e as contas locais (`HaumeaAccounts.cs`, PBKDF2-SHA256 com 120.000 iterações) são sempre exigidos em Release. A sessão assinada é persistida em `settings.json` nos campos `OfficialKey` e `AccountId` (nomes mantidos por compatibilidade com instalações existentes). A revalidação acontece ao abrir, a cada 15 s e antes de executar scripts.

## Portabilidade

O que é portável entre máquinas Windows:

- nenhum caminho absoluto de usuário ou de workspace no código, nos scripts ou na documentação;
- diretório de dados configurável por `HAUMEA_HOME`;
- interpretador Python configurável por `HAUMEA_PYTHON` ou `CONFIG`, com fallback para o PATH;
- configuração por variáveis de ambiente ou `.env`;
- instalador com `-InstallDir`, `-DataDir` e `-SourceDir`;
- `HaumeaLoader.exe` com `-DataDir`, `-InstallDir`, `-PythonDir` e `HaumeaSetup.exe --data-dir`/`--install-dir`/`--python-dir`.

O que **não** é portável para Linux:

- a HUD WPF tem como alvo `net9.0-windows`;
- o engine depende de APIs Win32 (`ctypes.WinDLL`, `kernel32`, `user32`), de `luau-compile.exe` e de uma extensão nativa `cp315-win_amd64`;
- Multi-Accounts usa DPAPI e WebView2.

O projeto não afirma suporte de execução em Linux. Em Linux é possível apenas versionar, editar e revisar o código e a configuração; a compilação e a execução exigem Windows x64.
