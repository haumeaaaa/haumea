# Haumea Setup

Instalador desktop one-click do Haumea (WPF, .NET 9, executável único `HaumeaSetup.exe`).

## O que ele faz

Com um único clique em **Instalar Haumea**, o setup:

1. Prepara `%LOCALAPPDATA%\Haumea` e `%LOCALAPPDATA%\Haumea\scripts` (e encerra uma instância do Haumea que esteja rodando a partir da pasta de instalação).
2. Baixa `Haumea-app-win-x64.zip` da última release do GitHub (`releases/latest/download/...`).
3. Valida e extrai o pacote em `%LOCALAPPDATA%\Haumea\app`.
4. Baixa o Python 3.15.2 embeddable x64 oficial (`python.org`) e instala em `%LOCALAPPDATA%\Haumea\python`, validando com um teste de import.
5. Verifica o Microsoft Edge WebView2 e, se ausente, baixa e instala o bootstrapper oficial da Microsoft em modo silencioso.
6. Grava `%LOCALAPPDATA%\Haumea\.env` com `HAUMEA_PYTHON` (removendo qualquer `HAUMEA_AUTH_*` legado), preservando outras linhas e fazendo backup `.env.bak`. Nenhum segredo é gravado: o gate Release usa o registro assinado `keys.json` + login.
7. Cria os atalhos **Haumea** na Área de Trabalho e no Menu Iniciar.
8. Confere os arquivos instalados e abre o Haumea.

O arquivo `%LOCALAPPDATA%\Haumea\setup.log` registra cada etapa. A interface mostra as 8 etapas com progresso real (download em bytes, cópia, validação do Python, etc.), botão de cancelar durante a instalação, detalhes técnicos e mensagem de erro com opção de tentar novamente.

## Build

```powershell
dotnet publish .\HaumeaSetup.csproj -c Release -r win-x64 --self-contained true `
  -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:EnableCompressionInSingleFile=true `
  -p:DebugType=none -o ..\..\installer-publish
```

O resultado é um único `HaumeaSetup.exe` (sem exigir .NET instalado). O build também funciona com `dotnet build` para desenvolvimento.

## Opções de linha de comando

| Opção | Efeito |
|---|---|
| `--silent` / `--headless` | Executa sem janela; código de saída 0 em sucesso, 1 em falha |
| `--no-launch` | Não abre o Haumea ao final |
| `--no-shortcuts` | Não cria atalhos |
| `--data-dir <pasta>` | Pasta de dados (padrão `%LOCALAPPDATA%\Haumea`); também define `app` e `python` dentro dela, salvo override |
| `--install-dir <pasta>` | Pasta do executável (padrão `<data-dir>\app`) |
| `--python-dir <pasta>` | Pasta do Python portátil (padrão `<data-dir>\python`) |
| `--payload <zip-ou-pasta>` | Usa pacote local em vez de baixar do GitHub |
| `--python-zip <zip>` | Usa zip local do Python em vez de baixar |
| `--webview2-installer <exe>` | Usa bootstrapper local do WebView2 |
| `--log <arquivo>` | Caminho do log (padrão `<data-dir>\setup.log`) |

Variáveis de ambiente `HAUMEA_HOME` e `HAUMEA_INSTALL_DIR` também definem os caminhos iniciais.

## Teste local (sem tocar na instalação de produção)

```powershell
.\HaumeaSetup.exe --silent --no-launch --no-shortcuts `
  --data-dir "$env:TEMP\haumea-setup-test\data" `
  --payload ..\..\publish `
  --python-zip "$env:TEMP\python-3.15.2-embed-amd64.zip"
```

O instalador usa `WScript.Shell` para criar atalhos `.lnk`, `HttpClient` com retry (3 tentativas) para downloads e valida tamanho/conteúdo do zip antes de instalar.

## Release

A release do GitHub precisa conter dois assets na raiz:

- `HaumeaSetup.exe` - este instalador (single-file, self-contained)
- `Haumea-app-win-x64.zip` - publish do Haumea (`Haumea.exe`, `Haumea.dll`, runtime .NET 9, `engine/` etc. na raiz do zip)

O instalador aponta para `https://github.com/haumeaaaa/haumea/releases/latest/download/Haumea-app-win-x64.zip`.
