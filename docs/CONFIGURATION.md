# Configuração do Haumea

## Variáveis de ambiente

Todas as variáveis lidas pelo app começam com `HAUMEA_`. O template pronto está em [`../config/haumea.env.example`](../config/haumea.env.example).

| Variável | Padrão | Descrição |
|---|---|---|
| `HAUMEA_HOME` | `%LOCALAPPDATA%\Haumea` no Windows | Diretório de dados (`settings.json`, scripts, telemetria, contas e `keys.json`). Um caminho relativo é resolvido a partir do diretório atual. |
| `HAUMEA_PYTHON` | detecção automática | Caminho absoluto do interpretador Python ou comando disponível no PATH. Tem prioridade sobre o campo Python de CONFIG. |
| `HAUMEA_ENV_FILE` | — | Caminho de um `.env` adicional. Só é lido do ambiente real do processo; definir essa variável dentro de outro `.env` não tem efeito. |
| `HAUMEA_AUTH_MODE` | `registry` | **Somente build DEBUG.** Modos de desenvolvimento: `open`, `registry` (padrão) ou `remote`. Ignorada em builds Release. |
| `HAUMEA_AUTH_REGISTRY` | `keys.json` | **Somente build DEBUG.** Caminho alternativo do registro no modo `registry`. Em Release o caminho é sempre `<dados>/keys.json`. |
| `HAUMEA_AUTH_URL` | — | **Somente build DEBUG.** URL absoluta `http://` ou `https://` da API no modo `remote`. |
| `HAUMEA_AUTH_SECRET` | — | OBSOLETO. Ignorado em todas as builds; o segredo HMAC simétrico foi removido. |

> **Builds Release (distribuição oficial) ignoram completamente `HAUMEA_AUTH_*` e `HAUMEA_ENV_FILE`**, tanto do processo quanto de arquivos `.env`. O gate é sempre o registro local assinado em `<dados>/keys.json` verificado com a chave pública ECDSA P-256 compilada no executável. Não existe configuração de cliente capaz de ativar modo `open`, apontar para outro registro ou para um servidor falso.

### Arquivos `.env`

O app carrega, nesta ordem de prioridade crescente:

1. `<pasta do Haumea.exe>/.env` (ou `<pasta do executável>/.env` em execução pelo código-fonte);
2. `<diretório de dados>/.env`;
3. o arquivo indicado por `HAUMEA_ENV_FILE`.

Variáveis já presentes no ambiente real do processo **sempre vencem** os arquivos `.env`. Apenas chaves iniciadas por `HAUMEA_` são aceitas. Em Release, variáveis de autenticação (`HAUMEA_AUTH_*`, `HAUMEA_ENV_FILE`) são descartadas na leitura.

Formato do arquivo:

```dotenv
# comentário
HAUMEA_PYTHON="C:\Users\you\AppData\Local\Haumea\python\python.exe"
export HAUMEA_HOME=C:\HaumeaData   # comentário após espaço + #
```

- Linhas vazias e iniciadas por `#` são ignoradas.
- O prefixo `export ` é opcional.
- Aspas simples ou duplas em volta do valor são removidas.
- Fora de aspas, ` #` inicia um comentário no fim da linha.
- O separador é o primeiro `=`; o nome da variável é normalizado para maiúsculas.

> Em uma instalação atualizada por `install.ps1`, prefira o `.env` no diretório de dados: o instalador espelha a pasta `publish\` no diretório do app.

### Resolução do Python

Ordem aplicada por `HaumeaSettings.ResolvePython()`:

1. `HAUMEA_PYTHON`, se definido;
2. `PythonPath` salvo em `settings.json`, quando diferente de `auto`;
3. no Windows, o diretório mais recente `%LOCALAPPDATA%\Python\pythoncore-3.15-*`;
4. fallback `python.exe` (Windows) ou `python3` ( outros sistemas), resolvido pelo PATH.

O engine precisa de **Python 3.15 x64** no Windows por causa do módulo nativo `engine/vendor/blake3/blake3.cp315-win_amd64.pyd`. Um comando bare (sem separador de diretório) é aceito e resolvido pelo PATH pelo `Process.Start`.

## Modos de autenticação

### Release (distribuição oficial): sempre `registry`

Em builds `Release`, `AuthConfig` não lê variáveis nem `.env` de autenticação: `Mode` é sempre `registry`, `ConfigError` é sempre vazio e o registro é sempre `<dados>/keys.json`. Não há como desbloquear o workspace sem uma chave assinada válida e login de conta local.

### `registry` (registro local assinado)

Requisitos:

- o arquivo `<dados>/keys.json` deve existir;
- cada registro de chave precisa ter assinatura **ECDSA P-256** (SHA-256, IEEE P1363) válida com a chave pública embutida em `LicensePublicKey.SpkiBase64`;
- a chave privada de assinatura fica exclusivamente com o dono do Haumea e nunca é distribuída com o app.

O formato do arquivo é mostrado em [`../config/registry.example.json`](../config/registry.example.json). Campos do topo: `version`, `updatedAt`, `count`, `keys` (array). O parser ignora campos extras, como `app`.

Campos de cada item de `keys`:

| Campo | Regra |
|---|---|
| `id` | UUID válido (comparado em minúsculas). |
| `key` | Formato `KF-XXXX-XXXX-XXXX-XXXX` (`A-Z`, `0-9`). A entrada aceita minúsculas, espaços, ausência de hífens e é normalizada. |
| `label` | Texto livre exibido no cartão de licença. |
| `createdAt` | Data/hora ISO-8601 válida. |
| `expiresAt` | `null` (não expira) ou data/hora ISO-8601 válida. |
| `status` | `active`, `inactive` ou `revoked`. |
| `revokedAt` | Opcional, texto. |
| `usedAt` | `null` ou data/hora ISO-8601. |
| `usedBy` | Obrigatório quando `usedAt` não é nulo: UUID da conta. |
| `usedByName` | Nome da conta (opcional, normalizado em até 60 caracteres). |
| `hwid` | Opcional: Machine ID de 64 hex minúsculos ao qual a key está vinculada. Vazio/ausente = qualquer máquina. |
| `sig` | Hex de 128 caracteres (ECDSA P-256, formato IEEE P1363). |

#### Assinatura (v3)

O payload é uma string com campos separados por `|`:

```text
v3|<id minusculo>|<key>|<createdAt canonico>|<expiresAt canonico ou vazio>|<status>|<usedAt canonico ou vazio>|<usedBy ou vazio>|<usedByName ou vazio>|<hwid ou vazio>
```

Datas canônicas usam UTC no formato `yyyy-MM-ddTHH:mm:ss.fffZ`. A assinatura é `ECDSA(SHA-256, payload)` sobre a chave privada do dono, serializada como 64 bytes `r||s` (IEEE P1363) em hex minúsculo. Registros v1/v2 (HMAC) são inválidos no app atual e precisam ser re-assinados pelo emissor (`cli.mjs migrate`).

#### Machine ID (HWID)

O app calcula `HaumeaMachine.Id` = SHA-256 de `haumea-hwid-v1|<MachineGuid>` (minúsculo, `HKLM\SOFTWARE\Microsoft\Cryptography\MachineGuid`, visão 64 bits), em hex minúsculo de 64 caracteres. O Machine ID aparece no rodapé da tela de licença e em **CONFIG > OFFICIAL LICENSE** para o dono vincular uma key à máquina (`cli.mjs bind <KEY> <HWID>`). Quando o registro assinado carrega `hwid`, a key só funciona naquela máquina; qualquer outra recebe o estado `hwid`.

#### Validação e ativação

`RegistryLicenseProvider.Validate` verifica, nesta ordem: formato, existência do registro, JSON/estrutura, assinatura de cada registro candidato, status `revoked`, expiração, status `inactive`, `hwid` e uso. O registro assinado é **somente leitura** para o app: o Haumea nunca grava, re-assina ou modifica `keys.json`.

Com `accountId` (login/revalidação):

- chave ainda não usada no registro: válida, desde que não esteja vinculada a outra conta local em `accounts.json` (single-use local);
- chave já usada pela mesma conta (campo `usedBy` assinado pelo dono): válida;
- chave usada por outra conta: rejeitada com estado `used`.

Sem `accountId` (criação/renovação): qualquer chave já usada no registro é rejeitada com `used`.

`RegistryLicenseProvider.RedeemKey` não escreve no registro: ele valida a key, confere que nenhuma outra conta local já usa a mesma key e devolve a key com `usedAt`/`usedBy`/`usedByName` preenchidos apenas em memória para a sessão. O vínculo persistente fica em `accounts.json` (campo `Key` da conta). Ao trocar de conta, use uma key nova.

Estados de retorno: `valid`, `redeemed`, `invalid_format`, `no_registry`, `bad_registry`, `invalid_signature`, `unknown`, `revoked`, `expired`, `inactive`, `used`, `hwid`, `invalid_account`.

### `open` (somente build DEBUG)

```dotenv
HAUMEA_AUTH_MODE=open
```

> Disponível apenas em compilações `Debug`. Builds Release ignoram essa variável e continuam exigindo registro assinado + login.

Nenhum provedor é criado. O workspace abre imediatamente, sem gate, sem conta e sem rede. O cartão `LICENSE` em CONFIG mostra `OPEN MODE` e esconde `Sign out`.

### `remote` (API HTTP, somente build DEBUG)

```dotenv
HAUMEA_AUTH_MODE=remote
HAUMEA_AUTH_URL=https://license.example.com
```

Disponível apenas em compilações `Debug`; builds Release não possuem esse caminho. O cliente usa `HttpClient` síncrono com timeout de 8 segundos. As mensagens exibidas na UI são geradas localmente a partir do campo `state`; o campo `message` do servidor é ignorado. Respostas HTTP 4xx ainda são parseadas; HTTP 5xx, JSON inválido ou falha de rede resultam em estado `unreachable`/mensagem de erro local.

Contrato esperado:

```http
POST {HAUMEA_AUTH_URL}/api/validate
Content-Type: application/json

{"key":"KF-XXXX-XXXX-XXXX-XXXX","accountId":"uuid-opcional"}
```

Resposta de sucesso:

```json
{
  "valid": true,
  "state": "valid",
  "key": {
    "id": "uuid",
    "key": "KF-XXXX-XXXX-XXXX-XXXX",
    "label": "Plano principal",
    "createdAt": "2026-01-01T00:00:00.000Z",
    "expiresAt": null,
    "status": "active",
    "revokedAt": null,
    "usedAt": null,
    "usedBy": null,
    "usedByName": "",
    "hwid": ""
  }
}
```

Resposta de rejeição (HTTP 200 ou 4xx):

```json
{"valid": false, "state": "revoked"}
```

Ativação:

```http
POST {HAUMEA_AUTH_URL}/api/redeem
Content-Type: application/json

{"key":"KF-XXXX-XXXX-XXXX-XXXX","accountId":"uuid","accountName":"Maria"}
```

Resposta de sucesso:

```json
{"ok": true, "state": "redeemed", "key": { "...": "..." }}
```

Resposta de rejeição:

```json
{"ok": false, "state": "used"}
```

## Configuração persistente (`settings.json`)

Arquivo em `<diretório de dados>/settings.json`, gravado pelo app. Valores ausentes usam o padrão.

| Campo | Padrão | Descrição |
|---|---|---|
| `PythonPath` | `"auto"` | Caminho personalizado do Python ou `auto`. |
| `TimeoutSeconds` | `8.0` | Timeout padrão das operações do engine. |
| `ActivePid` | `null` | Último alvo Roblox dockado. |
| `AutoDock` | `true` | Revarre processos ao abrir. |
| `AutoInject` | `false` | Injeta o bootstrap automaticamente em novos alvos. |
| `OfficialKey` | `""` | Chave da sessão assinada (nome legado mantido por compatibilidade). |
| `AccountId` | `""` | UUID da conta Haumea da sessão (nome legado). |
| `AutoExecuteEnabled` | `false` | Liga o Auto-Execute. |
| `AutoExecuteIntervalSeconds` | `3.0` | Intervalo do Auto-Execute, limitado a 1–120 s. |
| `AutoExecuteOnAttach` | `true` | Dispara um ciclo ao anexar um alvo. |
| `AutoExecuteScript` | `""` | Caminho de script salvo do Belt ou vazio para a aba ativa. |
| `MultiPlaceId` | `"920587237"` | Place usado no lançamento Multi-Accounts. |

`OfficialKey` e `AccountId` só são gravados no modo `registry` (e `remote` em DEBUG).

## Contas locais (`accounts.json`)

Cada conta guarda `Id` (UUID), `Name` normalizado (2–32 caracteres), `Salt` (16 bytes aleatórios), `Hash` (PBKDF2-HMAC-SHA256, 32 bytes, 120.000 iterações), `Key`, `KeyId` e `CreatedAt`. A senha nunca é armazenada em texto puro. O nome é único sem diferenciar maiúsculas/minúsculas. O campo `Key` é o vínculo single-use local: uma key presente na conta de outro `Id` é recusada no resgate/validação.

## Dados e diretórios

Diretório de dados padrão: `%LOCALAPPDATA%\Haumea` no Windows. `HAUMEA_HOME` substitui esse diretório.

| Caminho relativo aos dados | Conteúdo |
|---|---|
| `settings.json` | Configurações e sessão. |
| `accounts.json` | Contas locais do gate. |
| `keys.json` | Registro assinado (somente leitura para o app). |
| `roblox_accounts.json` | Contas Roblox do Multi-Accounts; cookie protegido por DPAPI. |
| `scripts/*.luau` | Scripts do Belt. |
| `telemetry.jsonl` | Histórico de execuções e probes. |
| `webview2/` | Dados do WebView2 da janela de login Roblox. |
| `.env` | Configuração local opcional (runtime). |

O diretório do app instalado (`%LOCALAPPDATA%\Haumea\app` por padrão) contém o executável e o engine, não os dados do usuário.

## Erros de configuração

Em Release, `AuthConfig.ConfigError` é sempre vazio (não há configuração de auth). Em build DEBUG, quando `HAUMEA_AUTH_MODE` é inválido ou falta um requisito do modo escolhido, `AuthConfig.ConfigError` é preenchido. O app:

1. não cria provedor;
2. bloqueia o workspace no gate exibindo a mensagem de erro;
3. mantém esse estado durante a sessão.

Exemplos de mensagem (DEBUG):

- `Invalid HAUMEA_AUTH_MODE 'xyz'. Expected open, registry or remote.`
- `HAUMEA_AUTH_REGISTRY is not a valid path.`
- `HAUMEA_AUTH_MODE=remote requires HAUMEA_AUTH_URL with an absolute http(s) URL.`

Corrija a variável ou o `.env` e reinicie o Haumea.
