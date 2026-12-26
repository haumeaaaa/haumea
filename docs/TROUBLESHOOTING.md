# Solução de problemas

## Python e engine

- **`python_missing` / Python não encontrado**: o app não achou o interpretador. Defina `HAUMEA_PYTHON` com o caminho do `python.exe` 3.15 x64, ajuste o campo Python em CONFIG ou coloque o Python no PATH. O botão de diagnóstico em CONFIG usa a mesma resolução do engine.
- **Erro ao importar `blake3` / módulo incompatível**: o engine precisa de **Python 3.15 x64** no Windows por causa de `engine/vendor/blake3/blake3.cp315-win_amd64.pyd`. Python 32 bits ou outra versão (3.12, 3.13, 3.14) não carrega essa extensão.
- **Engine não encontrado após copiar o app manualmente**: copie a pasta `publish/` inteira, incluindo `engine/`. Não copie apenas o `Haumea.exe`.
- **`compat_error`**: o download de uma URL estática do script falhou no host. A mensagem JSON traz a URL e o motivo (HTTP, DNS, timeout). URLs dinâmicas não são resolvidas estaticamente e geram `Haumea: HttpGet needs a static URL`.

## Configuração e autenticação

- **Release ignora `HAUMEA_AUTH_*` / `HAUMEA_ENV_FILE`**: comportamento esperado. Builds Release sempre validam `<dados>/keys.json` com a chave pública embutida; `open` e `remote` só existem em builds DEBUG.
- **Workspace bloqueado com mensagem de configuração (DEBUG)**: `HAUMEA_AUTH_MODE` inválido ou requisito ausente do modo escolhido. Confira:
  - modo `remote`: `HAUMEA_AUTH_URL` com URL `http(s)` absoluta;
  - nome do modo exatamente `open`, `registry` ou `remote`.
  Corrija o `.env`/ambiente e reinicie o Haumea.
- **`.env` ignorado**: confirme o local (pasta do executável, diretório de dados ou `HAUMEA_ENV_FILE`) e use apenas variáveis `HAUMEA_*`. O formato é `CHAVE=valor`; o primeiro `=` separa nome e valor. Variáveis já exportadas no processo têm prioridade sobre o arquivo. Em Release, variáveis `HAUMEA_AUTH_*` são descartadas.
- **`No license registry yet`**: o arquivo `<dados>/keys.json` não existe. Peça o registro assinado ao dono do Haumea e coloque no diretório de dados.
- **`The license registry is unreadable` / `invalid`**: JSON corrompido ou estrutura fora do esperado (`keys` precisa ser um array). Substitua por um registro válido emitido pelo dono.
- **`This key is not valid` / `invalid_signature`**: a assinatura ECDSA P-256 não confere. O registro foi editado manualmente, corrompido ou é um registro antigo (HMAC v1/v2). Peça ao dono do Haumea o registro re-assinado em v3.
- **`This key was not found`**: chave inexistente no registro. Confira o formato `KF-XXXX-XXXX-XXXX-XXXX`.
- **`This key was revoked` / `expired` / `deactivated`**: a chave não está mais ativa. Gere ou ative uma chave nova e use a aba `USE NEW KEY` quando o gate oferecer recuperação para a conta.
- **`This key is bound to another machine` (`hwid`)**: a key está vinculada a outro Machine ID. Use uma key sem vínculo ou peça ao dono do Haumea para vincular a key ao Machine ID mostrado no gate/CONFIG.
- **`This key was already used to create an account...` / `This key is linked to another account`**: cada chave é de uso único. Gere uma chave nova.
- **`Could not reach the license server` (modo `remote`, DEBUG)**: URL inacessível, DNS/porta bloqueados, timeout de 8 s ou certificado inválido. Teste `POST {URL}/api/validate` manualmente e confira `HAUMEA_AUTH_URL`.
- **`The license server returned an unexpected response`**: a API respondeu HTTP 5xx, JSON inválido ou fora do contrato. Verifique os endpoints `/api/validate` e `/api/redeem`.
- **Esqueci a senha da conta local**: não há recuperação de senha local. Com o app fechado, remova a conta de `accounts.json` e crie outra com uma chave nova; ou remova `accounts.json` inteiro para recomeçar. Não apague `keys.json` se quiser preservar chaves já emitidas.

## Gate de licença

- **`CREATE ACCOUNT` / `LOGIN` / `USE NEW KEY` / `LOCKED`**: o gate aparece sempre em Release (registro assinado + login). Em DEBUG, aparece nos modos `registry`/`remote`; `open` libera sem gate.
- **Conta existente com chave expirada/revogada/vinculada a outra máquina**: o gate abre `USE NEW KEY`, valida a chave nova, vincula à mesma conta e preserva nome e senha. O registro `keys.json` não é alterado (é somente leitura).
- **Sessão não retomada**: `settings.json` guarda `OfficialKey` + `AccountId`. Se a conta não existir mais em `accounts.json` ou a chave não validar, o gate volta a pedir login/recuperação.
- **Muitas tentativas erradas**: feche e reabra o app; o gate não mantém bloqueio por tentativas, mas a validação de senha usa PBKDF2 com 120.000 iterações.

## Roblox, Inject e Execute

- **Execute bloqueado / `NOT INJECTED`**: execute `Inject` no alvo ativo ou ligue `Auto Inject` no cartão `INJECTION` do Orbit. Trocar de PID no Dock exige novo Inject. O tooltip do botão `Execute` informa o motivo (sem alvo, injetando, PID não injetado).
- **`roblox_unsupported` / `ROBLOX UNSUPPORTED` / `UNSUPPORTED` no Dock**: a build do Roblox aberta não está em `engine/roblox_compat.json`, ou a versão mais recente publicada do Roblox Player ainda não foi adicionada ao manifesto desta versão do Haumea. Inject, Auto Inject e Execute ficam bloqueados de propósito. Abra o Haumea pelo loader (`HaumeaLoader.exe`) para baixar a release compatível; se não houver release nova, aguarde o dono publicar. Para diagnóstico, rode `python engine\probe.py --pid <pid>` e confira `client_version`, `supported_versions` e `latest_roblox` (cache em `<DataDir>\roblox_latest.json`, 10 min; `HAUMEA_ROBLOX_ONLINE=0` desliga a consulta online).
- **`no_target` / `No fresh injection targets left`**: o pool de alvos da sessão do Roblox acabou. Reinicie o Roblox para renovar.
- **`roblox_not_ready`**: aguarde o jogo carregar e use `Probe` ou tente novamente.
- **`attach_failed`**: o processo foi fechado, não pertence ao usuário atual ou está protegido. Reabra o Roblox e verifique no Dock.
- **`timeout` / `not_started`**: o menu do Roblox não confirmou a execução do bootstrap a tempo. Tente novamente; se o menu ficar aberto, feche-o manualmente. Verifique `menu_closed`, `close_err` e `window_err` na telemetria.
- **A janela do Roblox pisca/mostra o menu ESC durante Inject/Execute**: a janela do Roblox nunca é escondida (`SW_HIDE` removido); ela permanece no desktop e na barra de tarefas. A HUD cobre o retângulo com o freeze-frame `InjectVeil` em modo topmost durante a sequência de ESC, e o menu é fechado ao final do comando. Se a captura BitBlt do véu falhar, o menu ESC pode aparecer por alguns instantes até o fechamento automático.
- **Menu ESC aparece ou fica aberto**: o `namaka.py` alterna o menu com a janela visível (coberta pelo véu topmost da HUD) e confirma o estado do `FoundationOverlay` antes de encerrar. Se o `CoreGui` estiver ilegível no momento, o fechamento é repetido com polling. Verifique a versão do Roblox e os logs do engine.
- **`Dock` sem alvos (`PLACE 0`)**: processos tray/helper (`--launch-to-tray`) e processos sem janela são filtrados por `PlanetScanner`/`RobloxWindow`. Abra o Roblox Player normal e use `Refresh`.
- **`Auto Inject` não repetiu**: com o toggle ligado, uma falha automática naquele PID não é repetida a cada tick. Use `Inject` manualmente ou desligue/ligue o toggle para tentar de novo.
- **Auto-Execute em `PAUSED`**: o detalhe mostra o motivo (`Dock a Roblox instance to resume.` ou sessão bloqueada). Sem alvo, o cronômetro congela; ao dockar, o ciclo on-attach dispara. Se o alvo não estiver injetado, o ciclo falha pedindo `Run Inject first`.

## Multi-Accounts

- **`FAULT` em uma conta**: a linha mostra o motivo. Sessão inválida/expirada pede `Add account` novamente; rate limit do Roblox pede aguardar; protocolo `roblox-player` indisponível indica problema no launcher/instalação do Roblox; timeout de 45 s significa que nenhum processo novo apareceu.
- **`MULTI-INSTANCE GUARD OFF`**: o mutex `ROBLOX_singletonEvent` não pôde ser aberto. Feche outros launchers/instâncias e use `Scan`.
- **Login embutido não abre**: use `Paste .ROBLOSECURITY cookie instead`. O cookie é validado em `https://users.roblox.com/v1/users/authenticated` e gravado protegido por DPAPI.
- **`roblox_accounts.json` corrompido**: o app trata como lista vazia sem sobrescrever o arquivo. Faça backup e remova/renomeie o arquivo para recomeçar.

## Search, Belt e telemetria

- **`Rate limited by ScriptBlox/RobloxScripts` (HTTP 429)**: aguarde e use `Retry`. Quando só uma fonte falha, a outra continua visível com banner explicativo.
- **`Could not reach ...` / `timed out`**: rede, DNS ou bloqueio local. Verifique conexão HTTPS.
- **Script sumiu do Belt**: confira `<DataDir>/scripts`. O Belt lista apenas `.luau` nessa pasta; arquivos removidos fora do app somem na atualização da lista.
- **Telemetria**: fica em `<DataDir>/telemetry.jsonl` (uma linha JSON por evento). É seguro apagar com o app fechado para zerar o histórico.

## Instalação e inicialização

- **`Haumea.exe` não encontrado pelo instalador**: rode `dotnet publish .\src\Haumea.csproj -c Release -o .\publish` na raiz do repositório antes de `install.ps1`.
- **Loader não instalado pelo `install.ps1`**: rode `powershell -ExecutionPolicy Bypass -File .\loader\build.ps1` para gerar `HaumeaLoader.exe` na raiz antes do install; sem ele o `install.ps1` avisa e cria atalhos diretos para `Haumea.exe`.
- **Loader não atualiza / atualização falha**: veja `<DataDir>\loader.log` e `<DataDir>\loader-state.json`. O download só é aplicado se o SHA-256 conferir com o `digest` do asset `Haumea-app-win-x64.zip` no release; falha de rede mantém a instalação existente e avisa. `-Force` força o download mesmo com a mesma tag/digest.
- **Atalho abre o `Haumea.exe` direto ou some**: os atalhos devem apontar para `<DataDir>\HaumeaLoader.exe`. Rode o loader uma vez (ele se copia para `<DataDir>` e recria os atalhos) ou execute o `HaumeaSetup.exe` novamente.
- **Arquivos em uso durante a atualização**: feche o Haumea ou deixe o instalador encerrar a instância que está rodando dentro do diretório de destino. Instâncias rodando de outra pasta não são encerradas.
- **Atalhos não criados**: o instalador avisa e continua. Use `-NoShortcuts` para pular explicitamente ou crie o atalho manualmente apontando para `<DataDir>\HaumeaLoader.exe` (ícone pode ser o `app\Haumea.exe`).
- **`.env` sumiu depois de atualizar**: o instalador espelha `publish/` no diretório do app. Mantenha o `.env` no diretório de dados (`<DataDir>/.env`) ou aponte `HAUMEA_ENV_FILE` para um caminho externo.
- **Redefinir dados**: com o app fechado, apague `<DataDir>` (ou os arquivos específicos) e recrie os atalhos/scripts. Sem `keys.json` + conta local o gate permanece bloqueado (`CREATE ACCOUNT`).
