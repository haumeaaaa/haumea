# Haumea Setup

Instalador desktop one-click do Haumea (WPF, .NET 9, executável único `HaumeaSetup.exe`).

## O que ele faz

Com um único clique em **Instalar Haumea**, o setup:

1. Prepara `%LOCALAPPDATA%\Haumea` e `%LOCALAPPDATA%\Haumea\scripts` (e encerra uma instância do Haumea que esteja rodando a partir da pasta de instalação).
2. Consulta `releases/latest` no GitHub, baixa `Haumea-app-win-x64.zip` do asset da release e valida o SHA-256 contra o `digest` publicado (quando o `--payload` local não é usado).
3. Valida e extrai o pacote em `%LOCALAPPDATA%\Haumea\app` e instala o bootstrapper embutido `HaumeaLoader.exe` em `%LOCALAPPDATA%\Haumea\HaumeaLoader.exe`.
4. Baixa o Python 3.15.2 embeddable x64 oficial (`python.org`) e instala em `%LOCALAPPDATA%\Haumea\python`, validando com um teste de import.
5. Verifica o Microsoft Edge WebView2 e, se ausente, baixa e instala o bootstrapper oficial da Microsoft em modo silencioso.
6. Grava `%LOCALAPPDATA%\Haumea\.env` com `HAUMEA_PYTHON` (removendo qualquer `HAUMEA_AUTH_*` legado), preservando outras linhas e fazendo backup `.env.bak`. Nenhum segredo é gravado: o gate Release usa o registro assinado `keys.json` + login. Grava também `HKCU\Software\Haumea` (incluindo `LoaderPath`) e, quando baixou da release, `<DataDir>\loader-state.json` para o loader pular o download redundante na primeira abertura.
7. Cria os atalhos **Haumea** na Área de Trabalho e no Menu Iniciar apontando para `HaumeaLoader.exe` (ícone do `Haumea.exe`).
8. Confere os arquivos instalados (incluindo o loader) e abre o Haumea pelo loader.

O arquivo `%LOCALAPPDATA%\Haumea\setup.log` registra cada etapa. A interface mostra as 8 etapas com progresso real (download em bytes, cópia, validação do Python, etc.), botão de cancelar durante a instalação, detalhes técnicos e mensagem de erro com opção de tentar novamente.

Em cada abertura do atalho, o `HaumeaLoader.exe` consulta a última release no GitHub, baixa o zip se a tag/data/digest mudou, valida o SHA-256, espelha em `%LOCALAPPDATA%\Haumea\app` e só então abre o `Haumea.exe`. Log em `%LOCALAPPDATA%\Haumea\loader.log`, estado em `%LOCALAPPDATA%\Haumea\loader-state.json`.

## Build

```powershell
# na raiz do repositório: gera .\HaumeaLoader.exe (embutido no setup)
powershell -ExecutionPolicy Bypass -File .\loader\build.ps1

dotnet publish .\installer\HaumeaSetup\HaumeaSetup.csproj -c Release -r win-x64 --self-contained true `
  -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:EnableCompressionInSingleFile=true `
  -p:DebugType=none -o .\installer-publish
```

O resultado é um único `HaumeaSetup.exe` (sem exigir .NET instalado) com o `HaumeaLoader.exe` embutido. O csproj referencia `..\..\HaumeaLoader.exe` como `EmbeddedResource`; sem o loader compilado o build falha. O build também funciona com `dotnet build` para desenvolvimento.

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

A release do GitHub precisa conter três assets na raiz:

- `HaumeaSetup.exe` - este instalador (single-file, self-contained, com `HaumeaLoader.exe` embutido)
- `Haumea-app-win-x64.zip` - publish do Haumea (`Haumea.exe`, `Haumea.dll`, runtime .NET 9, `engine/` etc. na raiz do zip)
- `HaumeaLoader.exe` - bootstrapper avulso (gerado por `loader\build.ps1`); ao ser executado, se copia para o DataDir e atualiza a instalação

O instalador consulta `https://api.github.com/repos/haumeaaaa/haumea/releases/latest` para obter a URL e o `digest` do asset `Haumea-app-win-x64.zip` (fallback para `https://github.com/haumeaaaa/haumea/releases/latest/download/Haumea-app-win-x64.zip`). O loader repete a mesma checagem a cada execução.
