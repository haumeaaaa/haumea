# Build e instalação

## Requisitos

- **Windows 10/11 x64** (obrigatório para compilar e executar a HUD WPF e o engine).
- **.NET SDK 9** (para compilar) ou **.NET 9 Desktop Runtime** (para executar o pacote publicado).
- **Python 3.15 x64** no Windows para o engine. O módulo `blake3.cp315-win_amd64.pyd` é específico dessa versão/arquitetura.
- **Roblox Player** para testar Dock, Inject e execução.
- WebView2 Runtime para o login embutido do Multi-Accounts (Windows 11 normalmente já possui; o app mantém o fallback de colar cookie).

O projeto não compila nem executa em Linux: o alvo é `net9.0-windows` com WPF, e o engine usa Win32, `luau-compile.exe` e uma extensão nativa Windows. Scripts de instalação, variáveis de ambiente e documentação são portáveis, mas a execução é exclusivamente Windows.

## Compilar e publicar

A partir da raiz do repositório `haumea/`:

```powershell
# Restaurar e compilar em Debug
dotnet build .\src\Haumea.csproj -c Debug

# Executar direto do código-fonte (engine é copiado para a saída)
dotnet run --project .\src\Haumea.csproj -c Debug

# Gerar pacote de distribuição em .\publish
dotnet publish .\src\Haumea.csproj -c Release -o .\publish

# Gerar o bootstrap (obrigatório antes de publicar o HaumeaSetup)
powershell -ExecutionPolicy Bypass -File .\loader\build.ps1

# Gerar o instalador desktop (embute .\HaumeaLoader.exe)
dotnet publish .\installer\HaumeaSetup\HaumeaSetup.csproj -c Release -r win-x64 --self-contained true `
  -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:EnableCompressionInSingleFile=true `
  -p:DebugType=none -o .\installer-publish
```

O `Haumea.csproj` inclui `engine/**/*` como conteúdo copiado para a saída, excluindo `__pycache__` e `*.pyc`. A pasta `publish/` e as pastas `bin/`/`obj/` são ignoradas pelo Git. O `HaumeaLoader.exe` gerado na raiz também é ignorado pelo Git; o `HaumeaSetup.csproj` o referencia como `EmbeddedResource` (`..\..\HaumeaLoader.exe`), então o build do setup falha se o loader ainda não foi compilado.

Conteúdo esperado de `publish/`:

```text
publish/
├── Haumea.exe
├── Haumea.dll
├── Haumea.runtimeconfig.json
├── ... (dependências .NET e WebView2)
└── engine/
    ├── *.py
    ├── signer/
    ├── tools/luau-compile.exe
    └── vendor/blake3/...
```

## Instalar

Com `publish/` gerado:

```powershell
# Instalação padrão: %LOCALAPPDATA%\Haumea\app
powershell -ExecutionPolicy Bypass -File .\install.ps1

# Ou clique duas vezes em install.cmd
```

O instalador:

1. encerra uma instância do Haumea que esteja rodando dentro do diretório de instalação de destino;
2. espelha `publish/` para o destino, ignorando caches Python;
3. copia `HaumeaLoader.exe` da raiz do repositório para `<DataDir>\HaumeaLoader.exe` (fora de `app\`, para o espelhamento do loader não removê-lo);
4. cria atalhos em Desktop e Menu Iniciar apontando para o loader (quando não usar `-NoShortcuts`; se o loader não existir, avisa e aponta para `Haumea.exe`);
5. detecta o Python por `HAUMEA_PYTHON`, `%LOCALAPPDATA%\Python\pythoncore-3.15-*` ou PATH;
6. cria `<DataDir>\scripts` e, por padrão, inicia o loader.

O fluxo oficial (`HaumeaSetup.exe`) faz o mesmo com o loader embutido: consulta a última release, valida o SHA-256 do zip, instala `app\`, `python\` e `<DataDir>\HaumeaLoader.exe`, grava `.env`/registro/`loader-state.json` e cria atalhos para o loader.

Parâmetros:

| Parâmetro | Padrão | Descrição |
|---|---|---|
| `-InstallDir <pasta>` | `%LOCALAPPDATA%\Haumea\app` | Destino dos binários. |
| `-DataDir <pasta>` | `HAUMEA_HOME` ou `%LOCALAPPDATA%\Haumea` | Diretório de dados criado/verificado pelo instalador. |
| `-SourceDir <pasta>` | `<raiz>\publish` | Pacote publicado de origem. |
| `-NoShortcuts` | — | Não cria atalhos. |
| `-NoLaunch` | — | Não inicia o app ao final. |

Exemplo de instalação isolada:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 `
  -InstallDir "$env:TEMP\haumea-test\app" `
  -DataDir "$env:TEMP\haumea-test\data" `
  -NoShortcuts -NoLaunch
```

## Configuração pós-instalação

1. Copie `config\haumea.env.example` para `<DataDir>\.env` (ou para a pasta do executável) e ajuste.
2. Builds **Release** sempre exigem o registro assinado em `<DataDir>\keys.json` + login; `HAUMEA_AUTH_*` e `HAUMEA_ENV_FILE` são ignorados. A distribuição oficial usa o instalador desktop (`installer/HaumeaSetup`), que baixa o pacote da release, instala Python 3.15 + WebView2, grava o `.env` de runtime (sem segredos) e cria os atalhos.
3. Somente em build **Debug**, `HAUMEA_AUTH_MODE=open` (sem `.env` → padrão `registry`) libera o workspace para desenvolvimento; `HAUMEA_AUTH_MODE=remote` + `HAUMEA_AUTH_URL` aponta para uma API HTTP de desenvolvimento.
4. Defina `HAUMEA_PYTHON` se o Python 3.15 x64 não estiver em `%LOCALAPPDATA%\Python` nem no PATH.

Detalhes em [CONFIGURATION.md](CONFIGURATION.md).

## Verificações antes de publicar

```powershell
# Sintaxe do engine
python -m py_compile .\src\engine\*.py

# Build limpo
dotnet build .\src\Haumea.csproj -c Debug

# Publicação
dotnet publish .\src\Haumea.csproj -c Release -o .\publish

# Loader + setup (setup embute o HaumeaLoader.exe)
powershell -ExecutionPolicy Bypass -File .\loader\build.ps1
dotnet build .\installer\HaumeaSetup\HaumeaSetup.csproj -c Debug

# Instalação de teste sem atalhos e sem abrir o app
powershell -ExecutionPolicy Bypass -File .\install.ps1 -NoShortcuts -NoLaunch

# Gate de compatibilidade (espera exit 0 com Roblox 52ce suportado)
python .\src\engine\probe.py --pid <pid>
```

Checklist manual recomendado:

- abrir o app pelo loader (ou testar o loader com `-Payload` e `-DataDir` temporário):
  confirmar que `HaumeaLoader.exe` é copiado para `<DataDir>`, que
  `loader-state.json` registra release/`loaderPath` e que os atalhos apontam para o
  loader;
- com Roblox de uma build fora de `src/engine/roblox_compat.json` (ou manifesto
  antigo via `HAUMEA_ROBLOX_COMPAT`), confirmar `roblox_unsupported` no engine e
  `UNSUPPORTED`/`ROBLOX UNSUPPORTED` na HUD com Inject/Execute bloqueados;

- (desenvolvimento, build Debug) abrir em modo `open` e confirmar que o workspace libera e CONFIG mostra `OPEN MODE`;
- instalar com `HaumeaSetup.exe` em pasta de teste (`--data-dir`, `--no-shortcuts`, `--no-launch`) e confirmar que o app abre bloqueado em `CREATE ACCOUNT` sem qualquer configuração de auth;
- testar `registry` com um `keys.json` v3 assinado com a chave privada do dono (sem chave privada, o app deve rejeitar com `invalid_signature`);
- testar `remote` (Debug) contra uma API que implemente `/api/validate` e `/api/redeem`;
- confirmar que `HAUMEA_PYTHON` é respeitado e que o diagnóstico em CONFIG encontra o Python;
- salvar um script no Belt, reabrir o app e confirmar a persistência em `<DataDir>`;
- se houver Roblox aberto, testar Dock, Inject e Execute em ambiente controlado.

A suíte de conformidade sUNC fica em `workspace/unc/kaiddd/` e é operada pelos scripts de `tools/sunc/` — passo a passo em [DEV_GUIDE.md](DEV_GUIDE.md) (seção 6) e estado atual em [SUNC.md](SUNC.md).

## Limpeza

```powershell
# Artefatos de build
Remove-Item -Recurse -Force .\publish, .\src\bin, .\src\obj -ErrorAction SilentlyContinue
Get-ChildItem .\src\engine -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
```

## Notas de release

- Nunca commitar `.env`, `keys.json`, `accounts.json`, `settings.json`, `telemetry.jsonl`, `bin/`, `obj/`, `publish/` ou `__pycache__/`.
- Não incluir segredos em `config/` nem em capturas de tela.
- Gerar novamente as capturas de `docs/` com dados sintéticos, nunca com chaves de produção.
- Confirmar que `publish/` foi gerado a partir do commit atual antes de anexar artefatos a uma release.
