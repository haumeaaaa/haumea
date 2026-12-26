# Haumea

**Kuiper Execution Suite** - um executor de scripts Luau para Roblox com visual espacial, editor multi-aba, busca integrada, execução automática e gerenciamento de múltiplas contas.

O Haumea **não é gratuito e não funciona sem cadastro**: para usar é obrigatório ter uma **key oficial** e **fazer login** com nome e senha. As keys não são públicas nem geradas dentro do app - elas são emitidas pelo dono do Haumea e entregues a você.

![Haumea - Orbit](docs/haumea_orbit.png)

> **Novo dev?** Comece por [docs/DEV_GUIDE.md](docs/DEV_GUIDE.md): setup do ambiente, mapa do código, como rodar o app e a suíte sUNC, e o estado atual do engine. O status detalhado da conformidade sUNC fica em [docs/SUNC.md](docs/SUNC.md).

---

## Instalação (um clique)

1. Baixe o instalador oficial **[HaumeaSetup.exe](https://github.com/haumeaaaa/haumea/releases/latest/download/HaumeaSetup.exe)** na página de [Releases](https://github.com/haumeaaaa/haumea/releases/latest).
2. Dê dois cliques em `HaumeaSetup.exe`.
3. Clique uma única vez em **Instalar Haumea**.

O próprio aplicativo Haumea Setup faz tudo sozinho, sem administrador e sem comandos:

- consulta a última release no GitHub e baixa o pacote oficial do executor conferindo o SHA-256 publicado no release;
- instala o executor em `%LOCALAPPDATA%\Haumea\app`;
- instala o bootstrapper **`HaumeaLoader.exe`** em `%LOCALAPPDATA%\Haumea\HaumeaLoader.exe`;
- baixa e instala o Python 3.15 portátil em `%LOCALAPPDATA%\Haumea\python`;
- instala o Microsoft Edge WebView2 se estiver ausente;
- grava a configuração de runtime (caminho do Python) em `%LOCALAPPDATA%\Haumea\.env` — o gate de licença é sempre o registro assinado `keys.json` + login;
- cria as pastas de dados e scripts;
- cria o atalho **Haumea** na Área de Trabalho e no Menu Iniciar apontando para o loader;
- abre o Haumea pelo loader, pronto para receber a key e o login.

O instalador mostra o progresso em tempo real, pode ser executado novamente para atualizar/reparar a instalação (idempotente, preserva `keys.json`, `accounts.json`, `settings.json`, scripts e linhas pessoais do `.env`) e gera log em `%LOCALAPPDATA%\Haumea\setup.log`.

### Atualizações e compatibilidade com Roblox

O atalho **Haumea** abre o `HaumeaLoader.exe` (o loader original). A cada execução ele:

1. consulta `releases/latest` no GitHub e compara tag, data e digest do asset `Haumea-app-win-x64.zip`;
2. baixa o zip quando há versão nova, confere o SHA-256 do digest e espelha o conteúdo em `%LOCALAPPDATA%\Haumea\app` (preservando `.env*`);
3. garante Python 3.15 + dependências e abre o `Haumea.exe`.

Se você baixar um `HaumeaLoader.exe` mais novo (asset da release ou enviado pelo dono) e executá-lo de qualquer pasta, ele se copia para `%LOCALAPPDATA%\Haumea\HaumeaLoader.exe` e atualiza a instalação.

O engine só injeta em builds do Roblox listadas em `src/engine/roblox_compat.json` (atualmente `version-52ce6b53b208434f`, Roblox Player `0.751.0.7511605`). Se o Roblox instalado/aberto for outra build — ou se o Roblox mais recente publicado ainda não estiver no manifesto — `hiiaka.py`, `inject.py` e `probe.py` retornam `roblox_unsupported`, o Dock mostra `UNSUPPORTED` / `ROBLOX UNSUPPORTED` e os botões **Inject**, **Auto Inject** e **Execute** ficam bloqueados. Para atualizar, abra o Haumea pelo loader quando o dono publicar a release compatível.

### Requisitos

- Windows 10 ou 11 (64 bits)
- Conexão com a internet durante a instalação (download do executor, Python 3.15 e, se preciso, WebView2)
- Roblox Player instalado
- Uma key oficial válida fornecida pelo dono do Haumea

> O Haumea é exclusivo para Windows. Não há suporte para Linux, macOS ou Android.

### Instalação manual / build local

Para compilar e empacotar o Haumea a partir do código-fonte:

```powershell
dotnet publish .\src\Haumea.csproj -c Release -r win-x64 --self-contained true -p:DebugType=none -o .\publish
```

Para compilar o bootstrap (obrigatório antes do setup, que embute o `HaumeaLoader.exe`):

```powershell
powershell -ExecutionPolicy Bypass -File .\loader\build.ps1
```

Para gerar o instalador desktop:

```powershell
dotnet publish .\installer\HaumeaSetup\HaumeaSetup.csproj -c Release -r win-x64 --self-contained true `
  -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:EnableCompressionInSingleFile=true `
  -p:DebugType=none -o .\installer-publish
```

O pacote `Haumea-app-win-x64.zip` publicado nas Releases é o conteúdo de `publish/` compactado (com `Haumea.exe` e `engine/` na raiz do zip). A release publica também `HaumeaSetup.exe` e `HaumeaLoader.exe`.

Também é possível usar o instalador em modo silencioso/automação:

```powershell
.\HaumeaSetup.exe --silent --no-launch --no-shortcuts --data-dir C:\HaumeaLocal
```

Opções: `--silent`, `--no-launch`, `--no-shortcuts`, `--data-dir <pasta>`, `--install-dir <pasta>`, `--python-dir <pasta>`, `--payload <zip-ou-pasta>`, `--python-zip <zip>`, `--webview2-installer <exe>`, `--log <arquivo>`.

O modo antigo `install.ps1` / `install.cmd` continua no repositório como alternativa para desenvolvimento; a distribuição oficial é o `HaumeaSetup.exe`.

---

## Licença: key + login

O Haumea **não é gratuito, não funciona sem cadastro e não abre em modo aberto** na instalação oficial. O fluxo é:

1. **Você recebe uma key oficial** no formato `KF-XXXX-XXXX-XXXX-XXXX` do dono do Haumea. Cada key é de uso único: cria uma conta e fica vinculada a ela.
2. Abra o Haumea pelo atalho **Haumea**. Na primeira vez o app abre bloqueado (`LOCKED`) na tela **CREATE ACCOUNT**. Preencha **nome**, **senha** e a **license key** e clique em **CREATE ACCOUNT**.
3. A key é validada contra o registro oficial assinado (`%LOCALAPPDATA%\Haumea\keys.json`, assinatura ECDSA P-256 conferida com a chave pública embutida no app) e a conta é criada em `%LOCALAPPDATA%\Haumea\accounts.json` (senha com PBKDF2-SHA256). O registro é somente leitura para o app.
4. Nas próximas vezes o app abre na tela **Login**: entre com **nome + senha**. A sessão fica salva em `settings.json` e a key é revalidada no início, a cada 15 segundos e antes de executar qualquer script.
5. Se a key for desativada, revogada, expirar ou for excluída, o workspace bloqueia automaticamente e abre **Use new key**. Solicite ao dono do Haumea uma key nova ativa e não usada e ative nessa tela para continuar com a mesma conta.
6. Para trocar de conta, use **Sign out** em **CONFIG > OFFICIAL LICENSE**.

Sem uma key válida presente no registro oficial e sem login, o editor, o Inject e a execução ficam bloqueados.

### Emissão de keys

As keys são geradas e gerenciadas exclusivamente pelo dono do Haumea, fora deste repositório. O cliente final não gera keys dentro do Haumea: ele apenas recebe a key e cria a conta.

O registro oficial assinado (`keys.json`) é distribuído pelo dono do Haumea e precisa estar em `%LOCALAPPDATA%\Haumea\keys.json` na máquina do cliente (ou em `$HAUMEA_HOME/keys.json`). A assinatura é ECDSA P-256 feita com uma chave privada que nunca sai da máquina do dono; editar `keys.json` no cliente invalida a assinatura e bloqueia a key. O Machine ID de cada máquina aparece no gate e em **CONFIG > OFFICIAL LICENSE** para o dono vincular uma key a ela quando quiser. Para gerar uma key nova, renovar, desativar ou revogar uma key, fale com o dono do Haumea.

---

## Como usar

1. **Abra o Roblox** e entre no jogo.
2. **Abra o Haumea** pelo atalho da Área de Trabalho (o loader confere e aplica a atualização antes de abrir o app), faça login com sua conta (nome + senha) e aguarde o status `DOCKED` quando o jogo for detectado. Se precisar, selecione o processo em **Dock** e clique em **Attach**. Se o Dock mostrar `ROBLOX UNSUPPORTED`, a build do Roblox ainda não é suportada por este Haumea: abra o loader para atualizar.
3. **Clique em Inject** no Orbit - ou ligue o toggle **Auto Inject** para preparar novos alvos sozinho.
4. **Escreva ou cole seu script Luau** no editor do Orbit e pressione **F5** (ou **Ctrl+Enter**, ou clique em **Execute**).
5. O resultado aparece na aba e no histórico em **Telemetry**. Use **Belt** para guardar scripts e **Auto-Execute** para rodá-los em intervalos.

### Atalhos do editor

| Atalho | Ação |
|---|---|
| `Ctrl + S` | Salvar script no Belt |
| `F5` / `Ctrl + Enter` | Executar a aba ativa |
| `Ctrl + T` | Nova aba |
| `Ctrl + W` | Fechar aba |
| `Ctrl + Tab` | Alternar entre abas |

---

## Funções

- **Orbit** - editor Luau com várias abas, salvamento automático de estado, renomear com duplo clique e execução individual por aba.
- **Inject e Auto Inject** - prepara a sessão no Roblox com um clique. O botão `Execute` só libera depois do Inject, garantindo que o alvo está pronto; o modo automático faz isso sozinho em cada instância encontrada.
- **Auto-Execute** - repete um script em intervalos de 1 a 120 segundos, com contadores de execuções, barra de progresso, pausa sem alvo e opção de rodar na hora em que o Roblox for anexado.
- **Search** - busca de scripts no ScriptBlox e RobloxScripts ao mesmo tempo, com filtros por jogo, tipo e ordenação. Carregue direto no editor ou salve no Belt.
- **Belt** - sua biblioteca de scripts `.luau` salvos, com abrir, executar, criar e excluir.
- **Multi-Accounts** - adicione várias contas Roblox (login embutido ou cookie `.ROBLOSECURITY`) e abra uma instância dedicada do Roblox para cada uma, com place ID configurável e execução paralela de scripts.
- **Dock** - lista apenas instâncias reais do Roblox com janela de jogo, com `Attach` e `Probe` para confirmar que o jogo está pronto e quantos alvos ainda restam.
- **Telemetry** - histórico de execuções, injeções e resultados, salvo entre sessões.
- **Config** - caminho do Python (automático ou manual), timeout, auto-dock e cartão **OFFICIAL LICENSE** com a key, conta, expiração e `Sign out`.

---

## Estrutura do repositório

| Caminho | Conteúdo |
|---|---|
| `src/` | Aplicativo Haumea (WPF, .NET 9) e engine Python em `src/engine/` |
| `installer/HaumeaSetup/` | Instalador desktop one-click (`HaumeaSetup.exe`) |
| `loader/` | Fonte C# do bootstrap `HaumeaLoader.exe` (que embute `HaumeaLoader.cmd`) e `build.ps1` |
| `ui-rust/` | Front alternativo experimental em Rust/GPUI (WIP, ver `ui-rust/README.md`) |
| `workspace/unc/kaiddd/` | Suíte de conformidade Kawaii-sUNC usada para validar o engine |
| `tools/sunc/` | Driver do daemon no jogo e scripts para rodar a suíte sUNC |
| `docs/` | Documentação técnica e capturas de tela |
| `config/` | Exemplo de configuração (`haumea.env.example`) |
| `install.ps1`, `install.cmd` | Instalador alternativo via PowerShell (desenvolvimento) |

### Dados e configurações

- `%LOCALAPPDATA%\Haumea\app` - executável e engine do Haumea
- `%LOCALAPPDATA%\Haumea\HaumeaLoader.exe` - bootstrapper instalado pelo setup (alvo dos atalhos)
- `%LOCALAPPDATA%\Haumea\python` - Python 3.15 portátil instalado pelo setup
- `%LOCALAPPDATA%\Haumea\.env` - configuração de licença e runtime gravada pelo setup
- `%LOCALAPPDATA%\Haumea\loader-state.json` - release instalada (tag, data, digest) e caminho do loader
- `%LOCALAPPDATA%\Haumea\loader.log` - log do loader
- `%LOCALAPPDATA%\Haumea\roblox_latest.json` - cache (10 min) da última versão do Roblox Player consultada pelo gate
- `%LOCALAPPDATA%\Haumea\keys.json` - registro oficial assinado de keys
- `%LOCALAPPDATA%\Haumea\accounts.json` - contas locais (nome, hash de senha, key vinculada)
- `%LOCALAPPDATA%\Haumea\settings.json` - preferências e sessão salva
- `%LOCALAPPDATA%\Haumea\scripts` - biblioteca Belt
- `%LOCALAPPDATA%\Haumea\telemetry.jsonl` - histórico de execuções
- `%LOCALAPPDATA%\Haumea\setup.log` - log do instalador

Builds Release ignoram `HAUMEA_AUTH_*`: o gate é sempre `keys.json` assinado + login. O modo `open` só existe em builds DEBUG para desenvolvimento. Nunca commite `.env`, `keys.json`, `accounts.json`, `settings.json` ou `telemetry.jsonl`.

---

## Capturas

| Auto-Execute | Search |
|---|---|
| ![Auto-Execute](docs/haumea_auto.png) | ![Search](docs/haumea_search_results.png) |

| Multi-Accounts | Belt |
|---|---|
| ![Multi-Accounts](docs/haumea_multi.png) | ![Belt](docs/haumea_belt.png) |

| License gate - CREATE ACCOUNT | License gate - Login |
|---|---|
| ![Create account](docs/haumea_gate_locked.png) | ![Login](docs/haumea_gate_login.png) |

---

## Desinstalação

Feche o Haumea, apague a pasta `%LOCALAPPDATA%\Haumea` e remova o atalho **Haumea** da Área de Trabalho e do Menu Iniciar. Se quiser limpar o registro de instalação, apague a chave `HKCU\Software\Haumea`.
