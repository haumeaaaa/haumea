# Haumea — Kuiper Execution Suite

HUD autoral com tema de espaço para executar scripts Luau no Roblox, com editor multi-aba, busca de scripts, execução agendada, multi-contas e engine próprio de compilação, assinatura e injeção.

Este repositório contém **somente o Haumea**. O emissor de licenças (painel, API ou gerador de chaves) é um projeto privado separado e não é necessário para usar o app no modo padrão.

---

## Requisitos e portabilidade

| Item | Requisito |
|---|---|
| Sistema | **Windows 10/11 x64** |
| App | .NET 9 Desktop Runtime (ou .NET SDK 9 para compilar) |
| Engine | Python 3.15 x64 (extensão `blake3.cp315-win_amd64.pyd`) |
| Jogo | Roblox Player instalado, para Dock/Inject/Execute |
| Multi-Accounts | WebView2 Runtime (fallback por cookie disponível) |

**Limitação importante:** a HUD é WPF (`net9.0-windows`) e o engine usa APIs Win32, `luau-compile.exe` e uma extensão nativa Windows. O Haumea **não executa em Linux**. O que é portável: o layout do projeto, os scripts de instalação, a resolução de caminhos (`HAUMEA_HOME`, `HAUMEA_PYTHON`), a configuração por `.env`/ambiente e esta documentação. Não há suporte fictício a Linux.

---

## Estrutura do repositório

```text
haumea/
├── README.md
├── install.ps1 / install.cmd
├── .gitignore
├── config/
│   ├── README.md
│   ├── haumea.env.example
│   └── registry.example.json
├── docs/
│   ├── ARCHITECTURE.md
│   ├── CONFIGURATION.md
│   ├── BUILD.md
│   ├── TROUBLESHOOTING.md
│   └── haumea_*.png
└── src/
    ├── Haumea.csproj
    ├── App.xaml, App.xaml.cs, MainWindow.xaml, MainWindow.xaml.cs
    ├── Assets/, Models/, Themes/, Views/
    ├── Services/
    │   └── Auth/  (AuthConfig, AuthService, RegistryLicenseProvider, RemoteLicenseProvider)
    └── engine/    (hiiaka.py, inject.py, namaka.py, kuiper.py, probe.py, signer/, ...)
```

`bin/`, `obj/`, `publish/`, `__pycache__/`, `.env`, `keys.json`, `accounts.json`, `settings.json` e `telemetry.jsonl` não são versionados.

---

## Instalação para terceiros

### 1. Obter o código

```powershell
git clone <url-do-repositorio> haumea
cd haumea
```

### 2. Instalar o Python 3.15 x64

O engine exige Python 3.15 x64 no Windows. O app procura nesta ordem:

1. `HAUMEA_PYTHON`;
2. caminho salvo em CONFIG (quando não é `auto`);
3. `%LOCALAPPDATA%\Python\pythoncore-3.15-*`;
4. `python.exe` no PATH.

Se o Python estiver em outro local, defina `HAUMEA_PYTHON` ou ajuste em CONFIG.

### 3. Compilar

```powershell
dotnet publish .\src\Haumea.csproj -c Release -o .\publish
```

Para rodar direto do código-fonte, sem publicar:

```powershell
dotnet run --project .\src\Haumea.csproj -c Debug
```

### 4. Instalar

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Ou execute `install.cmd`. O instalador copia `publish/` para `%LOCALAPPDATA%\Haumea\app`, cria atalhos no Desktop e no Menu Iniciar, prepara `%LOCALAPPDATA%\Haumea\scripts` e inicia o Haumea.

Opções:

| Parâmetro | Efeito |
|---|---|
| `-InstallDir <pasta>` | Muda o destino dos binários. |
| `-DataDir <pasta>` | Muda o diretório de dados criado pelo instalador. |
| `-SourceDir <pasta>` | Usa outro pacote publicado como origem. |
| `-NoShortcuts` | Não cria atalhos. |
| `-NoLaunch` | Não abre o app ao final. |

### 5. Configurar (opcional)

Sem nenhum arquivo de configuração, o Haumea inicia em **modo aberto** (`open`): o workspace libera sem licença, sem conta e sem rede.

Para configurar outro modo ou o Python:

```powershell
Copy-Item .\config\haumea.env.example "$env:LOCALAPPDATA\Haumea\.env"
notepad "$env:LOCALAPPDATA\Haumea\.env"
```

O `.env` pode ficar:

- na pasta do `Haumea.exe` (ex.: `%LOCALAPPDATA%\Haumea\app\.env`);
- no diretório de dados (`%LOCALAPPDATA%\Haumea\.env` ou `$HAUMEA_HOME\.env`) — **recomendado** para sobreviver a atualizações;
- em qualquer caminho apontado por `HAUMEA_ENV_FILE`.

Variáveis já definidas no ambiente do processo têm prioridade sobre `.env`. Apenas variáveis `HAUMEA_*` são carregadas de arquivos.

---

## Configuração de ambiente

| Variável | Padrão | Função |
|---|---|---|
| `HAUMEA_HOME` | `%LOCALAPPDATA%\Haumea` | Diretório de dados. |
| `HAUMEA_PYTHON` | detecção automática | Caminho ou comando do Python 3.15 x64. |
| `HAUMEA_ENV_FILE` | — | Caminho de um `.env` adicional. |
| `HAUMEA_AUTH_MODE` | `open` | `open`, `registry` ou `remote`. |
| `HAUMEA_AUTH_SECRET` | — | Segredo HMAC-SHA256 do modo `registry`. |
| `HAUMEA_AUTH_REGISTRY` | `keys.json` | Registro assinado do modo `registry`. |
| `HAUMEA_AUTH_URL` | — | URL base da API no modo `remote`. |

### Modo `open` (padrão)

Não exige licença, conta ou serviço externo. O cartão `LICENSE` em CONFIG mostra `OPEN MODE`.

### Modo `registry`

Valida chaves offline contra um registro JSON local assinado com HMAC-SHA256:

```dotenv
HAUMEA_AUTH_MODE=registry
HAUMEA_AUTH_SECRET=seu-segredo-de-assinatura
HAUMEA_AUTH_REGISTRY=keys.json
```

O segredo precisa ser o mesmo usado pelo emissor do registro. O Haumea não traz nenhum segredo ou identificador de serviço embutido no código. O formato do registro e a fórmula exata da assinatura (v1 legado e v2 com uso único) estão em [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) e o exemplo estrutural em [`config/registry.example.json`](config/registry.example.json).

### Modo `remote`

Valida e ativa chaves por HTTP em um serviço externo:

```dotenv
HAUMEA_AUTH_MODE=remote
HAUMEA_AUTH_URL=https://license.example.com
```

Endpoints usados: `POST /api/validate` e `POST /api/redeem`, com timeout de 8 segundos. O contrato JSON está em [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md).

### Erros de configuração

Se o modo for inválido ou faltar um requisito (`HAUMEA_AUTH_SECRET` no `registry`, `HAUMEA_AUTH_URL` no `remote`), o app **não libera silenciosamente**: mostra a mensagem de erro no gate. Corrija a configuração e reinicie.

---

## Funcionalidades

### HUD e tema

Interface escura com tema espacial, tipografia Segoe UI Variable/Segoe UI, editor Cascadia Mono, ícone próprio (`Assets/haumea.ico`), barra de título com marca `HAUMEA`, status (`DOCKED` / `NO TARGET` / `EXECUTING` / `LOCKED`) e sidebar com:

- **WORKSPACE**: Orbit, Search, Belt, Auto-Execute;
- **SYSTEM**: Multi-Accounts, Dock, Telemetry, Config.

### Orbit (editor)

- Abas independentes com nome, estado de salvamento, caret próprio e estado de execução (`IDLE`, `QUEUED`, `RUNNING`, `OK`, `ERR`).
- Execuções enfileiradas por aba; fechar uma aba em execução deixa o engine terminar e registra o resultado.
- Renomear por duplo clique, com normalização `.luau` e renomeação do arquivo salvo.
- Salvar em `<dados>/scripts`, abrir `.luau`/`.lua`, perguntar antes de descartar alterações não salvas.
- Atalhos: `Ctrl+S` salvar, `F5`/`Ctrl+Enter` executar, `Ctrl+T` nova aba, `Ctrl+W` fechar, `Ctrl+Tab`/`Ctrl+Shift+Tab` alternar, `Ctrl+PageDown`/`Ctrl+PageUp` alternar, roda do mouse sobre as abas.

### Inject e Auto Inject

- `Inject` injeta apenas o bootstrap de sessão (`Folder __HAUMEA_SESSION` no `CoreGui`), sem executar script do usuário.
- `Execute` só habilita para o PID que passou pelo Inject; trocar de alvo exige novo Inject.
- `Auto Inject` (persistente em `settings.json`, padrão `false`) repete a injeção automaticamente em novos alvos.
- Durante a operação o engine oculta a janela do Roblox, alterna o menu via ESC sem exibi-lo e restaura janela/foco ao final; a HUD usa um freeze-frame click-through (`InjectVeil`) para a janela não sumir da tela.
- Cada injeção bem-sucedida consome 1 alvo do pool de ModuleScripts da sessão; o pool restante aparece no Dock e na telemetria.

### Auto-Execute

- Página própria com status ao vivo, contadores (`RUNS`, `SUCCEEDED`, `FAILED`), barra de progresso e último resultado.
- Script alvo: aba ativa (padrão) ou script salvo do Belt.
- Cadência de 1 a 120 segundos, com atalhos `3s`, `5s`, `10s`, `30s`, `60s`.
- `Run once immediately when a Roblox target is attached` (padrão ligado).
- Pausa sem alvo ou com sessão bloqueada; não sobrepõe execuções; respeita o gate de Inject.

### Multi-Accounts

- Mantém várias contas Roblox e abre uma instância dedicada do Roblox por conta.
- `Add account` usa login embutido (WebView2) com fallback para colar `.ROBLOSECURITY`.
- Cookie guardado apenas protegido por DPAPI em `roblox_accounts.json`.
- `RobloxMultiInstanceGuard` mantém o mutex `ROBLOX_singletonEvent` durante a vida da janela.
- Place ID configurável (padrão `920587237`), script por conta, `Run script` em paralelo por PID, `Close` e `Remove`.

### Search

- Consulta paralela a ScriptBlox e RobloxScripts, sem chave de API.
- Ranking local por correspondência exata, prefixo, contém e visualizações.
- Filtros por tipo, jogo e ordenação; banner de falha parcial e painel de erro com `Retry`.
- `Load To Editor` e `Save` para o Belt.

### Belt, Dock, Telemetry e Config

- **Belt**: scripts `.luau` salvos, com abrir, executar, criar e deletar.
- **Dock**: processos Roblox com janela de jogo; helpers/tray (`--launch-to-tray`) e processos sem janela são filtrados; `Attach` e `Probe`.
- **Telemetry**: histórico persistido em `telemetry.jsonl`.
- **Config**: Python (auto/manual/teste), timeout, auto-dock, cartão `LICENSE` (`OPEN MODE` ou chave/conta/expiração + `Sign out`) e caminhos de dados/engine.

---

## Licença e contas (modos opcionais)

O gate de licença só é ativado em `registry` ou `remote`. Quando ativo:

- **Create account**: nome (2–32 caracteres), senha (6–128, hash PBKDF2-HMAC-SHA256 com salt e 120.000 iterações) e chave `KF-XXXX-XXXX-XXXX-XXXX` single-use.
- **Login**: nome + senha; a chave vinculada à conta é revalidada.
- **Use new key**: aparece quando a chave da conta expira, é revogada, desativada ou removida; a chave nova é consumida para a mesma conta e substitui a anterior.
- **Revalidação**: a cada 15 segundos e antes de executar/injetar. Se a chave deixar de valer, o workspace bloqueia.
- **Open mode**: ignora todo esse fluxo; não há conta nem chave.

A UI e as mensagens do Haumea não citam o emissor de licenças nem exibem detalhes internos do backend; nos modos remotos, as mensagens são geradas localmente a partir do código de estado.

---

## Engine e compatibilidade de executor

O engine fica em `src/engine/` e é copiado para `engine/` no build:

| Módulo | Papel |
|---|---|
| `hiiaka.py` | Executa script: compat, compilação, assinatura, injeção e JSON de resultado. |
| `inject.py` | Injeta apenas o bootstrap de sessão e devolve JSON de status. |
| `probe.py` | Verifica prontidão, place, pool e sessão. |
| `namaka.py` | Controle da janela do Roblox, menu ESC oculto, injeção e restauração. |
| `kuiper.py` | Leitura de memória e resolução do DataModel. |
| `luau_codec.py` / `ringer.py` | Compilação Luau e assinatura do bytecode. |
| `compat.py` | Resolve `HttpGet`, `request`, `loadstring` e stubs no host antes de compilar. |

O `compat.py` embute respostas de `game:HttpGet`/`HttpGetAsync`/`HttpGet`/`HttpPost` com URL estática, converte `request`/`http_request`/`syn.request`/`http.request` com tabela estática para `{StatusCode, StatusMessage, Success, Headers, Body}` e resolve `loadstring(game:HttpGet(url))` recursivamente até 4 níveis. URLs dinâmicas não são resolvidas e geram `Haumea: HttpGet needs a static URL`. Também fornece `getgenv`, `getrenv`, `identifyexecutor` e `setclipboard`.

Status do `hiiaka.py`: `ok`, `running`, `script_error`, `compile_error`, `compat_error`, `not_started`, `no_target`, `roblox_not_ready`, `executor_error`.

Status do `inject.py`: `injected`; falhas: `attach_failed`, `roblox_not_ready`, `no_target`, `compile_error`, `restore_failed`, `script_error`, `timeout`, `not_started`, `executor_error`.

---

## Dados

O diretório de dados é `%LOCALAPPDATA%\Haumea`, ou o valor de `HAUMEA_HOME`.

| Caminho | Conteúdo |
|---|---|
| `settings.json` | Configurações, último alvo, sessão (`OfficialKey` + `AccountId`, nomes legados), Auto Inject e Auto-Execute. |
| `accounts.json` | Contas locais do gate: nome, salt, hash PBKDF2, iterações, chave vinculada, `keyId`, `createdAt`. |
| `keys.json` | Registro assinado padrão do modo `registry`; o Haumea carimba uso e re-assina em v2 ao ativar. |
| `roblox_accounts.json` | Contas Roblox do Multi-Accounts; cookie protegido por DPAPI. |
| `webview2/` | Dados do WebView2 da janela de login Roblox. |
| `scripts/*.luau` | Scripts do Belt. |
| `telemetry.jsonl` | Histórico de resultados. |
| `.env` | Configuração local opcional. |

O diretório do app instalado (`%LOCALAPPDATA%\Haumea\app`) contém apenas binários e engine.

---

## Capturas

Todas em `docs/`, geradas com chaves e dados sintéticos:

- `haumea_orbit.png` — workspace Orbit com `Inject`, `Execute` e o toggle `Auto Inject`;
- `haumea_search.png`, `haumea_search_results.png` — busca inicial e resultados;
- `haumea_auto.png` — página Auto-Execute;
- `haumea_belt.png` — scripts salvos;
- `haumea_multi.png` — Multi-Accounts;
- `haumea_dock.png` — Dock com places que têm janela;
- `haumea_config.png` — Config no modo `registry` com licença ativa e sessão assinada;
- `haumea_gate_locked.png`, `haumea_gate_rejected.png`, `haumea_gate_unlocked.png`, `haumea_gate_used.png`, `haumea_gate_login.png`, `haumea_gate_renew.png`, `haumea_gate_config.png` — fluxo do gate no modo `registry`.

---

## Solução de problemas

Guia completo em [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md). Resumo:

- **Python não encontrado**: defina `HAUMEA_PYTHON` ou ajuste CONFIG; precisa ser Python 3.15 x64.
- **Gate bloqueado por configuração**: verifique `HAUMEA_AUTH_MODE`, `HAUMEA_AUTH_SECRET` e `HAUMEA_AUTH_URL`.
- **`No license registry yet`**: o `keys.json` do modo `registry` não existe no caminho configurado.
- **`This key is not valid`**: segredo HMAC diferente do emissor ou registro editado.
- **`Execute` bloqueado**: rode `Inject` no alvo ativo ou ligue `Auto Inject`.
- **`no_target`**: pool de alvos da sessão esgotado; reinicie o Roblox.
- **`roblox_not_ready`**: aguarde o jogo carregar e use `Probe`.
- **Multi-Accounts em `FAULT`**: veja o motivo na linha; sessão expirada pede novo login.

---

## Documentação

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — componentes, fluxos, autenticação e portabilidade.
- [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) — variáveis, `.env`, registro HMAC, API remota e dados.
- [`docs/BUILD.md`](docs/BUILD.md) — build, publicação, instalação e checklist de release.
- [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) — diagnóstico detalhado.
- [`config/README.md`](config/README.md) — como usar os templates de configuração.

---

## Desinstalação

1. Feche o Haumea.
2. Apague `%LOCALAPPDATA%\Haumea` (ou o diretório apontado por `HAUMEA_HOME`).
3. Remova os atalhos `Haumea.lnk` do Desktop e do Menu Iniciar.
