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
```

O `Haumea.csproj` inclui `engine/**/*` como conteúdo copiado para a saída, excluindo `__pycache__` e `*.pyc`. A pasta `publish/` e as pastas `bin/`/`obj/` são ignoradas pelo Git.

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
3. cria atalhos em Desktop e Menu Iniciar (quando não usar `-NoShortcuts`);
4. detecta o Python por `HAUMEA_PYTHON`, `%LOCALAPPDATA%\Python\pythoncore-3.15-*` ou PATH;
5. cria `<DataDir>\scripts` e, por padrão, inicia o Haumea.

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

# Instalação de teste sem atalhos e sem abrir o app
powershell -ExecutionPolicy Bypass -File .\install.ps1 -NoShortcuts -NoLaunch
```

Checklist manual recomendado:

- (desenvolvimento, build Debug) abrir em modo `open` e confirmar que o workspace libera e CONFIG mostra `OPEN MODE`;
- instalar com `HaumeaSetup.exe` em pasta de teste (`--data-dir`, `--no-shortcuts`, `--no-launch`) e confirmar que o app abre bloqueado em `CREATE ACCOUNT` sem qualquer configuração de auth;
- testar `registry` com um `keys.json` v3 assinado com a chave privada do dono (sem chave privada, o app deve rejeitar com `invalid_signature`);
- testar `remote` (Debug) contra uma API que implemente `/api/validate` e `/api/redeem`;
- confirmar que `HAUMEA_PYTHON` é respeitado e que o diagnóstico em CONFIG encontra o Python;
- salvar um script no Belt, reabrir o app e confirmar a persistência em `<DataDir>`;
- se houver Roblox aberto, testar Dock, Inject e Execute em ambiente controlado.

Não há suíte de testes automatizados dentro do repositório. Os testes de engine e de UI usados durante o desenvolvimento ficam fora do pacote público.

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
