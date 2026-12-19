# Haumea

**Kuiper Execution Suite** — um executor de scripts Luau para Roblox com visual espacial, editor multi-aba, busca integrada, execução automática e gerenciamento de múltiplas contas.

Grátis, sem cadastro e sem chave: abra o app e use.

![Haumea — Orbit](docs/haumea_orbit.png)

---

## Instalação

### Requisitos

- Windows 10 ou 11 (64 bits)
- [.NET 9 Desktop Runtime](https://dotnet.microsoft.com/download/dotnet/9.0) — ou .NET SDK 9 para compilar
- [Python 3.15 x64](https://www.python.org/downloads/) — o Haumea detecta automaticamente em `%LOCALAPPDATA%\Python` ou no PATH
- Roblox Player instalado

> O Haumea é exclusivo para Windows. Não há suporte para Linux, macOS ou Android.

### Passo a passo

1. Baixe ou clone este repositório:

   ```powershell
   git clone https://github.com/haumeaaaa/haumea.git
   cd haumea
   ```

2. Compile o aplicativo:

   ```powershell
   dotnet publish .\src\Haumea.csproj -c Release -o .\publish
   ```

3. Instale:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```

   Ou dê dois cliques em `install.cmd`.

Pronto. O instalador copia o Haumea para `%LOCALAPPDATA%\Haumea\app`, cria o atalho **Haumea** na Área de Trabalho e no Menu Iniciar e abre o aplicativo.

Se o Python 3.15 não estiver no local padrão, aponte o caminho para ele em **Config → Python** ou defina a variável `HAUMEA_PYTHON`.

---

## Como usar

1. **Abra o Roblox** e entre no jogo.
2. **Abra o Haumea** pelo atalho da Área de Trabalho. O status no topo muda para `DOCKED` quando o jogo é detectado. Se precisar, selecione o processo em **Dock** e clique em **Attach**.
3. **Clique em Inject** no Orbit — ou ligue o toggle **Auto Inject** para preparar novos alvos sozinho.
4. **Escreva ou cole seu script Luau** no editor do Orbit e pressione **F5** (ou **Ctrl+Enter**, ou clique em **Execute**).
5. O resultado aparece na aba e no histórico em **Telemetry**. Use **Belt** para guardar scripts e **Auto-Execute** para rodá-los em intervalos.

Sem nenhuma configuração extra, o Haumea inicia em **modo aberto**: não pede login, licença ou chave.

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

- **Orbit** — editor Luau com várias abas, salvamento automático de estado, renomear com duplo clique e execução individual por aba.
- **Inject e Auto Inject** — prepara a sessão no Roblox com um clique. O botão `Execute` só libera depois do Inject, garantindo que o alvo está pronto; o modo automático faz isso sozinho em cada instância encontrada.
- **Auto-Execute** — repete um script em intervalos de 1 a 120 segundos, com contadores de execuções, barra de progresso, pausa sem alvo e opção de rodar na hora em que o Roblox for anexado.
- **Search** — busca de scripts no ScriptBlox e RobloxScripts ao mesmo tempo, com filtros por jogo, tipo e ordenação. Carregue direto no editor ou salve no Belt.
- **Belt** — sua biblioteca de scripts `.luau` salvos, com abrir, executar, criar e excluir.
- **Multi-Accounts** — adicione várias contas Roblox (login embutido ou cookie `.ROBLOSECURITY`) e abra uma instância dedicada do Roblox para cada uma, com place ID configurável e execução paralela de scripts.
- **Dock** — lista apenas instâncias reais do Roblox com janela de jogo, com `Attach` e `Probe` para confirmar que o jogo está pronto e quantos alvos ainda restam.
- **Telemetry** — histórico de execuções, injeções e resultados, salvo entre sessões.
- **Config** — caminho do Python (automático ou manual), timeout, auto-dock e cartão de licença (modo aberto por padrão).

---

## Capturas

| Auto-Execute | Search |
|---|---|
| ![Auto-Execute](docs/haumea_auto.png) | ![Search](docs/haumea_search_results.png) |

| Multi-Accounts | Belt |
|---|---|
| ![Multi-Accounts](docs/haumea_multi.png) | ![Belt](docs/haumea_belt.png) |

---

## Desinstalação

Feche o Haumea, apague a pasta `%LOCALAPPDATA%\Haumea` e remova o atalho **Haumea** da Área de Trabalho e do Menu Iniciar.
