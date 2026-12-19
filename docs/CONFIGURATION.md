# Configuração do Haumea

## Variáveis de ambiente

Todas as variáveis lidas pelo app começam com `HAUMEA_`. O template pronto está em [`../config/haumea.env.example`](../config/haumea.env.example).

| Variável | Padrão | Descrição |
|---|---|---|
| `HAUMEA_HOME` | `%LOCALAPPDATA%\Haumea` no Windows | Diretório de dados (`settings.json`, scripts, telemetria, contas e, se aplicável, `keys.json`). Um caminho relativo é resolvido a partir do diretório atual. |
| `HAUMEA_PYTHON` | detecção automática | Caminho absoluto do interpretador Python ou comando disponível no PATH. Tem prioridade sobre o campo Python de CONFIG. |
| `HAUMEA_ENV_FILE` | — | Caminho de um `.env` adicional. Só é lido do ambiente real do processo; definir essa variável dentro de outro `.env` não tem efeito. |
| `HAUMEA_AUTH_MODE` | `open` | Modo de autenticação: `open`, `registry` ou `remote`. Qualquer outro valor gera erro de configuração. |
| `HAUMEA_AUTH_SECRET` | — | Segredo HMAC-SHA256 usado no modo `registry`. Obrigatório nesse modo. Deve ser idêntico ao segredo do emissor do registro. |
| `HAUMEA_AUTH_REGISTRY` | `keys.json` | Caminho do registro no modo `registry`. Caminhos relativos são resolvidos a partir do diretório de dados. `~/` é expandido para a pasta do usuário. |
| `HAUMEA_AUTH_URL` | — | URL absoluta `http://` ou `https://` da API no modo `remote`. Obrigatória nesse modo. Barras finais são removidas. |

### Arquivos `.env`

O app carrega, nesta ordem de prioridade crescente:

1. `<pasta do Haumea.exe>/.env` (ou `<pasta do executável>/.env` em execução pelo código-fonte);
2. `<diretório de dados>/.env`;
3. o arquivo indicado por `HAUMEA_ENV_FILE`.

Variáveis já presentes no ambiente real do processo **sempre vencem** os arquivos `.env`. Valores de arquivos `.env` não sobrescrevem variáveis de ambiente já definidas. Apenas chaves iniciadas por `HAUMEA_` são aceitas.

Formato do arquivo:

```dotenv
# comentário
HAUMEA_AUTH_MODE=registry
export HAUMEA_AUTH_SECRET="troque-por-um-segredo-forte"
HAUMEA_AUTH_REGISTRY=keys.json   # comentário após espaço + #
```

- Linhas vazias e iniciadas por `#` são ignoradas.
- O prefixo `export ` é opcional.
- Aspas simples ou duplas em volta do valor são removidas.
- Fora de aspas, ` #` inicia um comentário no fim da linha.
- O separador é o primeiro `=`; o nome da variável é normalizado para maiúsculas.

> Em uma instalação atualizada por `install.ps1`, prefira o `.env` no diretório de dados: o instalador espelha a pasta `publish\` no diretório do app. Use permissões restritas no `.env` ou defina o segredo apenas no ambiente do processo.

### Resolução do Python

Ordem aplicada por `HaumeaSettings.ResolvePython()`:

1. `HAUMEA_PYTHON`, se definido;
2. `PythonPath` salvo em `settings.json`, quando diferente de `auto`;
3. no Windows, o diretório mais recente `%LOCALAPPDATA%\Python\pythoncore-3.15-*`;
4. fallback `python.exe` (Windows) ou `python3` ( outros sistemas), resolvido pelo PATH.

O engine precisa de **Python 3.15 x64** no Windows por causa do módulo nativo `engine/vendor/blake3/blake3.cp315-win_amd64.pyd`. Um comando bare (sem separador de diretório) é aceito e resolvido pelo PATH pelo `Process.Start`.

## Modos de autenticação

### `open` (somente desenvolvimento)

```dotenv
HAUMEA_AUTH_MODE=open
```

> **Não use `open` em build público.** A distribuição oficial (instalador `HaumeaSetup.exe`) grava `HAUMEA_AUTH_MODE=registry` no `.env`; sem uma key válida e login o Haumea oficial não libera o workspace. Este modo existe apenas para desenvolvimento e testes locais.

Nenhum provedor é criado. O workspace abre imediatamente, sem gate, sem conta e sem rede. O cartão `LICENSE` em CONFIG mostra `OPEN MODE` e esconde `Sign out`. A revalidação periódica não faz nada.

### `registry` (registro local assinado)

```dotenv
HAUMEA_AUTH_MODE=registry
HAUMEA_AUTH_SECRET=seu-segredo-de-assinatura
HAUMEA_AUTH_REGISTRY=keys.json
```

Requisitos:

- `HAUMEA_AUTH_SECRET` precisa estar definido e não vazio;
- o arquivo de registro deve existir no caminho configurado (por padrão `<dados>/keys.json`);
- cada registro de chave precisa ter assinatura HMAC-SHA256 válida com esse segredo.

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
| `sig` | Hex de 64 caracteres (HMAC-SHA256). |

#### Assinatura HMAC

O payload é uma string com campos separados por `|`. O HMAC-SHA256 é calculado com `HAUMEA_AUTH_SECRET` em UTF-8 e convertido para hex minúsculo.

Para registros **v2** (com ou sem uso):

```text
v2|<id minusculo>|<key>|<createdAt canonico>|<expiresAt canonico ou vazio>|<status>|<usedAt canonico ou vazio>|<usedBy ou vazio>|<usedByName ou vazio>
```

Para registros **v1** legados (somente quando não existem os campos `usedAt`, `usedBy` e `usedByName`):

```text
v1|<id minusculo>|<key>|<createdAt>|<expiresAt ou vazio>|<status>
```

Datas canônicas usam UTC no formato `yyyy-MM-ddTHH:mm:ss.fffZ`. Registros v1 continuam válidos para leitura; ao ativar uma chave, o Haumea grava o registro com assinatura v2.

#### Validação e ativação

`RegistryLicenseProvider.Validate` verifica, nesta ordem: formato, existência do registro, JSON/estrutura, assinatura de cada registro candidato, status `revoked`, expiração, status `inactive` e uso (`usedAt`/`usedBy`). Com `accountId`:

- chave ainda não usada: válida (o app faz o auto-heal gravando o uso);
- chave já usada pela mesma conta: válida;
- chave usada por outra conta: rejeitada com estado `used`.

Sem `accountId` (fluxo de criação/renovação): qualquer chave já usada é rejeitada com `used`.

`RegistryLicenseProvider.RedeemKey` consome a chave **uma única vez**: carimba `usedAt`, `usedBy` e `usedByName`, re-assina em v2, atualiza `updatedAt`/`count` e grava atomicamente via arquivo temporário + `File.Move(..., overwrite: true)`. Se a gravação da conta local falhar depois do resgate, o app restaura o texto anterior do registro (`CaptureRegistryText`/`RestoreRegistryText`).

Estados de retorno: `valid`, `redeemed`, `invalid_format`, `no_registry`, `bad_registry`, `invalid_signature`, `unknown`, `revoked`, `expired`, `inactive`, `used`, `invalid_account`, `write_failed`.

### `remote` (API HTTP)

```dotenv
HAUMEA_AUTH_MODE=remote
HAUMEA_AUTH_URL=https://license.example.com
```

O cliente usa `HttpClient` síncrono com timeout de 8 segundos. As mensagens exibidas na UI são sempre geradas localmente a partir do campo `state`; o campo `message` do servidor é ignorado. Respostas HTTP 4xx ainda são parseadas; HTTP 5xx, JSON inválido ou falha de rede resultam em estado `unreachable`/mensagem de erro local.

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
    "usedByName": ""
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

O servidor deve aplicar as mesmas regras de formato, assinatura/autenticação, status, expiração e uso único descritas para o modo `registry`. O app não envia segredo HMAC no modo remoto; se a API precisar de autenticação própria, ela deve ficar atrás de uma camada de rede/reverse proxy.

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

`OfficialKey` e `AccountId` só são gravados nos modos `registry`/`remote`. No modo `open` eles não são usados.

## Contas locais (`accounts.json`)

Usado apenas nos modos com gate. Cada conta guarda `Id` (UUID), `Name` normalizado (2–32 caracteres), `Salt` (16 bytes aleatórios), `Hash` (PBKDF2-HMAC-SHA256, 32 bytes, 120.000 iterações), `Key`, `KeyId` e `CreatedAt`. A senha nunca é armazenada em texto puro. O nome é único sem diferenciar maiúsculas/minúsculas.

## Dados e diretórios

Diretório de dados padrão: `%LOCALAPPDATA%\Haumea` no Windows. `HAUMEA_HOME` substitui esse diretório.

| Caminho relativo aos dados | Conteúdo |
|---|---|
| `settings.json` | Configurações e sessão. |
| `accounts.json` | Contas locais do gate (somente modos com licença). |
| `keys.json` | Registro assinado padrão do modo `registry`. |
| `roblox_accounts.json` | Contas Roblox do Multi-Accounts; cookie protegido por DPAPI. |
| `scripts/*.luau` | Scripts do Belt. |
| `telemetry.jsonl` | Histórico de execuções e probes. |
| `webview2/` | Dados do WebView2 da janela de login Roblox. |
| `.env` | Configuração local opcional. |

O diretório do app instalado (`%LOCALAPPDATA%\Haumea\app` por padrão) contém o executável e o engine, não os dados do usuário.

## Erros de configuração

Quando `HAUMEA_AUTH_MODE` é inválido ou falta um requisito do modo escolhido, `AuthConfig.ConfigError` é preenchido. O app:

1. não cria provedor;
2. bloqueia o workspace no gate exibindo a mensagem de erro;
3. mantém esse estado durante a sessão.

Exemplos de mensagem:

- `Invalid HAUMEA_AUTH_MODE 'xyz'. Expected open, registry or remote.`
- `HAUMEA_AUTH_MODE=registry requires HAUMEA_AUTH_SECRET to be set.`
- `HAUMEA_AUTH_REGISTRY is not a valid path.`
- `HAUMEA_AUTH_MODE=remote requires HAUMEA_AUTH_URL with an absolute http(s) URL.`

Corrija a variável ou o `.env` e reinicie o Haumea.
