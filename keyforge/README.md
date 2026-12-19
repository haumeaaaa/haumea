# KeyForge · License Control Deck

Aplicativo web (React 19 + TypeScript + Vite) para gerar e gerenciar keys de licença no formato
`KF-XXXX-XXXX-XXXX-XXXX` e **registro oficial compartilhado com o Haumea**. O KeyForge é a única
fonte de keys oficiais: o Haumea só abre e só executa scripts quando a key digitada existe no
registro assinado gravado pelo servidor do KeyForge, está ativa, não expirou e não foi revogada.

O projeto tem duas partes no mesmo processo:

| Parte | Arquivo | Papel |
|---|---|---|
| App web | `src/` + `dist/` | Interface para criar, ativar, desativar, renovar, revogar, excluir, buscar, filtrar, exportar/importar keys |
| Servidor oficial | `server.mjs` | Serve o app em `http://127.0.0.1:4174`, grava o registro assinado em `keys.json` e expõe a API `/api/*` |

O Haumea lê o mesmo `keys.json` (por padrão `%LOCALAPPDATA%\Haumea\keys.json`) e valida a
assinatura HMAC-SHA256 de cada key antes de liberar o workspace.

## Requisitos

- Node.js 20+ (nesta máquina: Node v26.13.0, npm 11.20.0)
- Navegador moderno (o app usa `crypto.getRandomValues`, `crypto.randomUUID` e `fetch`)

## Como rodar

```powershell
cd keyforge
npm install            # apenas na primeira vez
npm run build          # gera dist/ (tsc --noEmit && vite build)
npm start              # servidor oficial em http://127.0.0.1:4174
```

No Windows também dá para iniciar com duplo clique em `start-keyforge.cmd`
(roda `node server.mjs` na pasta do projeto). Abra `http://127.0.0.1:4174` no navegador.

O atalho **KeyForge** no Desktop aponta para `open-keyforge.ps1` (janela oculta): ele testa
`http://127.0.0.1:4174/api/health`, sobe o servidor em segundo plano se estiver parado (usando
`node.exe` em `keyforge\node\` ou o `node` do PATH, logs em `%LOCALAPPDATA%\Haumea\keyforge-server.*.log`),
espera o health responder e abre o gerador no navegador padrão. Se o servidor já estiver no ar,
apenas abre a página — clicar duas vezes não duplica processo nem porta.

Scripts:

| Script | O que faz |
|---|---|
| `npm start` / `npm run server` | Sobe o servidor oficial (`server.mjs`) em `127.0.0.1:4174` servindo `dist/` + API |
| `npm run dev` | Vite dev server em `127.0.0.1:5173` com proxy `/api` → `127.0.0.1:4174` |
| `npm run build` | Typecheck (`tsc --noEmit`) + build de produção em `dist/` |
| `npm run preview` | Preview do build em `127.0.0.1:4173` com proxy `/api` → `127.0.0.1:4174` |
| `npm run typecheck` | Só o typecheck |

> `npm start` exige `dist/` atualizado (`npm run build`). Sem build, o servidor responde 503 com
> a mensagem pedindo o build.

### Fluxo rápido com o Haumea

1. Abra o KeyForge pelo atalho **KeyForge** do Desktop (ou `npm start` / `start-keyforge.cmd`).
2. Abra `http://127.0.0.1:4174`, gere uma key (ex.: preset **Permanente** ou **1 mês**) e copie.
3. Abra o Haumea. Sem contas cadastradas ele abre a aba **CREATE ACCOUNT**: nome, senha e a key.
   Clique **CREATE ACCOUNT** — a key é **consumida** (status **Usada**, vinculada à conta) e o
   workspace libera.
4. Depois disso o Haumea abre na aba **Login**: nome + senha. A mesma key não cria outra conta
   (single-use); para outra conta é preciso gerar uma key nova e não usada no KeyForge.
5. Se a key da conta for desativada, revogada, expirar ou for excluída no KeyForge, o Haumea
   bloqueia sozinho na próxima revalidação (a cada 15 s ou antes de executar um script) e abre a
   aba **Use new key** para a conta, com o aviso da key antiga. Para voltar a usar, gere uma key
   nova ativa e não usada no KeyForge e ative em **Use new key**: a mesma conta é vinculada à key
   nova (a key antiga continua inválida). O mesmo vale ao abrir o app com uma sessão salva cuja key
   não vale mais.

## Funcionalidades do app

- **Gerar key** — preset (1 dia, 1 semana, 1 mês, 1 ano, Permanente) ou duração personalizada
  (número inteiro + unidade: minutos, horas, dias, meses ou anos). Validação: inteiro positivo,
  anos ≤ 100, limites de data; meses/anos fazem clamp do dia (ex.: 31/01 + 1 mês = 28/02).
- **Formato** — `KF-XXXX-XXXX-XXXX-XXXX` com alfabeto de 32 caracteres
  `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` (sem `I`, `O`, `0`, `1`) gerado com `crypto.getRandomValues`.
  UUID v4 via `crypto.randomUUID` (com fallback).
- **Status** — armazenado `active | inactive | revoked`; o status exibido é derivado ao vivo:
  `revoked` > `expired` (quando `expiresAt <= agora`) > `inactive` > `usada` (quando `usedAt`
  está preenchido) > `active`. O relógio atualiza a cada segundo, então uma key expira na tela
  sem recarregar.
- **Single-use** — cada key só pode criar **uma** conta no Haumea. Quando a conta é criada, o
  Haumea carimba `usedAt`, `usedBy` e `usedByName` no registro assinado (v2) e a key aparece
  como **Usada**, com o nome da conta e a data de uso (tabela e card). Uma key usada não pode ser
  usada de novo; no KeyForge ela ainda pode ser revogada (bloqueia a conta na hora), mas não
  volta a ficar disponível para cadastro. Na recuperação (**Use new key**), a conta existente pode
  ser vinculada a uma key nova ativa e não usada; a key antiga continua marcada como usada e
  inválida no registro, e a nova passa a **Usada** pela mesma conta.
- **Ações por key** — copiar (com feedback visual e toast), ativar, desativar, revogar
  (com confirmação; permanente), renovar (só expiradas, com nova validade via modal), excluir
  (com confirmação). Keys revogadas ou usadas só podem ser copiadas ou excluídas (usada também
  pode ser revogada).
- **Dashboard** — total, ativas, usadas, inativas, expiradas e revogadas, com percentuais.
- **Cofre** — busca por key, UUID, rótulo, nome da conta ou data; filtro por status (incluindo
  **Usada**); ordenação (mais recentes, mais antigas, expiram primeiro); intervalo de datas de
  criação (`de`/`até`); paginação com seletor de 10/25/50/100 por página; tabela no desktop e
  cards em telas ≤ 940 px.
- **Backup** — exportar `.json` e importar backup com mesclagem (duplicatas por UUID ou key são
  ignoradas); importação inválida é rejeitada com erro claro.
- **Aparência** — tema espacial escuro, CSS escrito à mão (sem framework), animação de criação,
  toasts, acessibilidade por rótulos ARIA.
- **Persistência local** — `localStorage` (`keyforge.v1.keys`) como cache offline. Dados
  corrompidos são copiados para `keyforge.v1.keys.corrupt` e o cofre é reiniciado com 6 keys de
  exemplo. Um cofre vazio salvo explicitamente é respeitado.

## Registro oficial e sincronização

O servidor oficial mantém o arquivo `keys.json`:

- Padrão: `%LOCALAPPDATA%\Haumea\keys.json`
- Sobrescrito por `HAUMEA_HOME` (ex.: `HAUMEA_HOME=C:\temp\home` → `C:\temp\home\keys.json`)

Formato do arquivo:

```json
{
  "version": 1,
  "app": "keyforge",
  "updatedAt": "2026-12-19T06:00:00.000Z",
  "count": 2,
  "keys": [
    {
      "id": "2914e9f2-f6cb-42ef-86bc-9b143ce5b58d",
      "key": "KF-6M37-3ZGT-UJ2T-9PBS",
      "label": "Cliente VIP",
      "createdAt": "2026-12-19T06:00:23.174Z",
      "expiresAt": "2027-12-19T06:00:23.174Z",
      "status": "active",
      "revokedAt": null,
      "usedAt": "2026-12-19T06:20:00.000Z",
      "usedBy": "4f0c2d2e-6a1b-4c3d-8e9f-0a1b2c3d4e5f",
      "usedByName": "Maria",
      "sig": "<64 hex chars>"
    }
  ]
}
```

`expiresAt: null` significa **Permanente**. `usedAt`/`usedBy`/`usedByName` ficam `null`/`null`/`""`
enquanto a key não foi usada; `usedAt` é o instante UTC do cadastro, `usedBy` o UUID da conta e
`usedByName` o nome da conta (até 60 caracteres). A gravação é atômica (arquivo temporário + rename).

### Assinatura

Cada registro é assinado com HMAC-SHA256 usando o segredo oficial (variável
`KEYFORGE_OFFICIAL_SECRET` ou o segredo padrão embutido no servidor e no Haumea). O payload atual
é a string **v2**:

```
v2|<id minusculo>|<KEY MAIUSCULA>|<createdAt>|<expiresAt ou vazio>|<status>|<usedAt ou vazio>|<usedBy ou vazio>|<usedByName>
```

com as datas em ISO exatamente como gravadas no JSON. O `sig` é o hex minúsculo do HMAC. Alterar
qualquer campo assinado (validade, status, key, id, datas, campos de uso) invalida a assinatura; o
servidor e o Haumea rejeitam o registro. Campos fora da assinatura: `label`, `revokedAt` e o próprio
`sig`.

Registros legados **v1** (`v1|<id>|<key>|<createdAt>|<expiresAt>|<status>`, sem os campos de uso)
continuam aceitos somente quando o JSON gravado não tem `usedAt`/`usedBy`/`usedByName`. Qualquer
gravação nova (inclusive o `PUT` do app) re-assina tudo em v2. Um registro v1 com campos de uso
injetados é rejeitado.

> **Modelo de confiança (local):** o segredo fica embutido no `server.mjs` e no instalador (`HaumeaSetup.exe`, que grava `HAUMEA_AUTH_SECRET` no `.env`). Isso
> impede edição casual do `keys.json` e qualquer key inventada fora do KeyForge, mas não protege
> contra alguém que extraia o segredo do binário/fonte nesta máquina. É um registro oficial local
> para uso pessoal, não um serviço de licenciamento pela internet.

### Variáveis de ambiente do servidor

| Variável | Padrão | Efeito |
|---|---|---|
| `KEYFORGE_HOST` | `127.0.0.1` | Interface de escuta (mantém só local por padrão) |
| `KEYFORGE_PORT` | `4174` | Porta HTTP |
| `HAUMEA_HOME` | `%LOCALAPPDATA%\Haumea` | Pasta do `keys.json` |
| `KEYFORGE_OFFICIAL_SECRET` | segredo padrão | Segredo HMAC (se mudar no servidor, o Haumea precisa do mesmo segredo) |

### API HTTP

| Método | Rota | Descrição |
|---|---|---|
| GET | `/api/health` | `{ ok, app: "keyforge", version, registryPath, count, updatedAt }` |
| GET | `/api/keys` | Lista as keys **válidas pela assinatura**, sem o campo `sig` (inclui `usedAt`, `usedBy`, `usedByName`) |
| PUT | `/api/keys` | Corpo `{ "keys": [...] }`; valida/normaliza, rejeita UUID/key duplicados, re-assina tudo em v2 e grava. Preserva os campos de uso já gravados para a mesma key (um cofre local desatualizado não "desfaz" o consumo). Limite de 8 MB e 20.000 keys. Resposta `{ ok, count, updatedAt }` |
| POST | `/api/validate` | Corpo `{ "key": "KF-...", "accountId"?: "uuid" }`; resposta `{ valid, state, message, key? }` com `state` em `invalid_format`, `no_registry`, `unknown`, `revoked`, `expired`, `inactive`, `used`, `valid`. Com `accountId` igual ao dono, a key usada continua válida para aquela conta; sem `accountId` (ou de outra conta) retorna `used` |
| POST | `/api/redeem` | Corpo `{ "key": "KF-...", "accountId": "uuid", "accountName": "Maria" }`. Consome uma key não usada: carimba `usedAt`/`usedBy`/`usedByName`, re-assina em v2 e grava preservando os demais registros. `200 { ok: true, state: "redeemed", key }`; `409 { ok: false, state: "used" \| "revoked" \| "expired" \| "inactive" \| "unknown" \| "no_registry", message }`; `400` para conta inválida |

O registro só é criado no primeiro `PUT` (a primeira sincronização do app). Antes disso,
`/api/validate` devolve `no_registry` e `/api/redeem` devolve `no_registry`.

O Haumea faz o redeem **localmente**: ele grava `keys.json` direto (validação + carimbo + v2 +
gravação atômica), então o cadastro funciona mesmo com o servidor do KeyForge fechado; o KeyForge
lê o arquivo a cada requisição e mostra a key como **Usada** na próxima sincronização.

### Como o app sincroniza

1. Ao abrir, o app faz `GET /api/health`. Se o registro remoto tiver keys, ele **puxa** (`GET /api/keys`
   + validação local) e substitui o cache local. Se o registro estiver vazio/ausente, ele **empurra**
   (`PUT /api/keys`) o cofre local (na primeira execução, as 6 keys de exemplo: 2 ativas, 1
   inativa, 1 expirada, 1 revogada e 1 usada por "maria").
2. Toda mutação local (criar, ativar, desativar, renovar, revogar, excluir, importar, limpar) é
   gravada no `localStorage` e enviada ao servidor. Envios são serializados; se outra mutação
   acontecer durante um envio, o cofre inteiro é reenviado em seguida.
3. Se o servidor estiver fora, o app entra em **Modo local** (pílula no topo + banner) e marca o
   cofre como *dirty*. A cada 4 s ele tenta reconectar; ao voltar, reenvia o cofre local (as
   alterações locais vencem) e o banner some. O botão **Tentar agora** força a tentativa.
4. Cabeçalho: pílula `Registro oficial` (online), `Verificando registro…`, `Sync pendente`
   (falha de envio) ou `Modo local` (servidor offline). O rodapé mostra o caminho do registro
   quando online.

## Backup

Exportar gera `keyforge-backup-AAAAMMDD-HHMM.json`:

```json
{
  "app": "keyforge",
  "version": 1,
  "exportedAt": "2026-12-19T06:02:41.222Z",
  "count": 1,
  "keys": [ { "id": "...", "key": "KF-...", "label": "...", "createdAt": "...", "expiresAt": null, "status": "active", "revokedAt": null, "usedAt": null, "usedBy": null, "usedByName": "" } ]
}
```

Importar aceita esse formato ou um array direto de keys (até 2 MB). Qualquer item inválido,
UUID duplicado ou key duplicada dentro do arquivo rejeita o arquivo inteiro. Keys já existentes
no cofre (mesmo UUID ou mesma key) são ignoradas e contadas como duplicadas. A importação também
é enviada ao registro oficial — e o servidor preserva os campos de uso já gravados para keys
usadas, então um backup antigo não "desusa" uma key.

## Regras de status e duração

- `expiresAt` precisa ser posterior a `createdAt`; `createdAt`/`expiresAt`/`revokedAt` são
  normalizados para ISO UTC.
- Key **expirada** não pode ser ativada: só **renovar** (escolhendo nova validade, contada a
  partir de agora) ou revogar/excluir.
- Key **revogada** é terminal: não ativa, não renova; só copiar ou excluir.
- Key **usada** é terminal para cadastro: não ativa, não renova e não volta a ficar disponível;
  pode ser copiada, revogada (bloqueia a conta dona) ou excluída.
- Renovar uma key revogada é rejeitado; renovar uma key expirada a deixa `active` com a nova
  validade (ou `expiresAt: null` para permanente). Renovar uma key usada é rejeitado (o uso não
  é apagado).
- Limite de duração personalizada: anos ≤ 100; número inteiro ≥ 1. Meses/anos usam clamp de dia.

## Integração com o Haumea

O Haumea implementa o gate em `src/Services/Auth/` (`AuthConfig.cs`, `RegistryLicenseProvider.cs`, `AuthService.cs`):

- Lê `keys.json` de `HaumeaPaths.DataDir` (`%LOCALAPPDATA%\Haumea` ou `HAUMEA_HOME`).
- Normaliza a key digitada (maiúsculas, aceita sem hífen ou com espaços), valida o formato,
  procura no registro, confere a assinatura HMAC-SHA256 (v2 com campos de uso, ou v1 legado sem
  eles) com `CryptographicOperations.FixedTimeEquals` e verifica status/expiração com o relógio
  local.
- **Contas, single-use e recuperação** — o cadastro no gate exige nome, senha e uma key oficial
  não usada. O Haumea cria a conta em `accounts.json` (senha com PBKDF2-SHA256, salt por conta,
  120.000 iterações), carimba a key como usada no `keys.json` (v2 assinado) e guarda a sessão
  (`OfficialKey` + `AccountId`) em `settings.json`. A key usada não cria outra conta; o login
  confere nome + senha e só libera com a key daquela conta ainda válida (ativa, não expirada,
  não revogada, não desativada).
- **Recuperação (`Use new key`)** — se a conta existe e a key dela expirou, foi desativada,
  revogada ou removida, o gate abre a aba `Use new key` com o aviso (`Your old key has expired.
  Enter a new key to continue.` ou variante), o nome da conta e o campo de nova key. A nova key é
  validada (não usada, ativa, não expirada/revogada/desativada) antes de qualquer alteração; se
  rejeitada, mostra a mensagem genérica `This key is not valid. Check the key and try again.` sem
  detalhes do backend. Se aceita, é consumida no registro para a mesma conta (`usedAt`/`usedBy`/
  `usedByName`, v2), `accounts.json` é atualizado atomicamente (`Key`/`KeyId`, mantendo id, nome,
  senha e `createdAt`; rollback do registro se a gravação falhar), `settings.json` recebe a nova
  key e o workspace desbloqueia. A key antiga continua inválida. Conta inexistente ou fluxo de
  cadastro com key expirada não entram em recuperação.
- Mensagens em inglês (sem citar o nome do serviço/gerador na UI do Haumea): formato inválido,
  registro ausente (`No official registry yet. Try again later.`), key não encontrada, assinatura
  inválida, `This key was revoked.`, `This key has expired.`, `This key is deactivated.` e
  `This key was already used to create an account. Each key works only once.`
- Sem conta/sessão válida: overlay bloqueando o workspace (barra de título continua acessível),
  status `LOCKED`, botão `Execute` desabilitado como `Locked`, atalhos ignorados e fila de execução
  limpa. Sem contas o gate abre em **CREATE ACCOUNT**; com contas abre em **Login** (nome
  preenchido, senha vazia). Conta existente com key inválida (no login, ao retomar sessão ou na
  revalidação ao vivo) abre **USE NEW KEY**.
- A sessão fica em `settings.json` (`OfficialKey` + `AccountId`) e é revalidada no início, a cada
  15 s e antes de qualquer execução (botão, F5 ou Ctrl+Enter).
- **CONFIG → OFFICIAL LICENSE** mostra key, rótulo, expiração, nome da conta e botão `Sign out`
  (limpa a sessão e volta ao gate no Login com o nome preenchido). O botão `Open KeyForge` foi
  removido da UI do Haumea para não expor o nome do serviço.

Para mudar o segredo oficial, ajuste `OFFICIAL_SECRET` em `server.mjs` e `OfficialSecret` em
`installer/HaumeaSetup/InstallerConfig.cs` (gravado no `.env` pelo instalador) ou `HAUMEA_AUTH_SECRET`
no `.env` do Haumea; gere um novo build dos dois.

## Estrutura

```
keyforge/
├─ server.mjs              # servidor oficial + API + registro assinado
├─ start-keyforge.cmd      # atalho Windows para rodar node server.mjs
├─ open-keyforge.ps1       # launcher do atalho do Desktop: health → servidor oculto → navegador
├─ keyforge.ico            # ícone do atalho (derivado do favicon)
├─ vite.config.ts          # portas 5173/4173 e proxy /api → 4174
├─ index.html
├─ public/favicon.svg
├─ src/
│  ├─ main.tsx / App.tsx
│  ├─ types.ts
│  ├─ hooks/               # useLicenseVault (cofre + sync), useNow, useMediaQuery
│  ├─ lib/                 # keygen, duration, license, storage, filter, seed, clipboard, api
│  ├─ components/          # Header, StatsGrid, CreateKeyPanel, DurationSelector, FilterBar,
│  │                       # KeyTable, KeyCard, StatusBadge, ActionButtons, Pagination,
│  │                       # Modal, ConfirmDialog, RenewDialog, ToastStack, Icons
│  └─ styles/global.css
├─ docs/                   # capturas de tela (desktop e mobile)
└─ dist/                   # build servido por server.mjs
```

## Verificação

- `npm run build` — `tsc --noEmit` + bundle Vite.
- Testes de lógica pura em Node (keygen, duração/data, licença/status incluindo precedência de
  `usada`, storage/backup, filtro por dono/`usada`/data/UUID, seed com 6 keys — 1 usada): 33/33.
- Testes HTTP da API oficial (health, PUT/GET, validação de todos os estados, assinatura v2,
  registro v1 legado aceito e v1 com campos de uso injetados rejeitado, `/api/redeem` sucesso/409/
  400/key inválida/desconhecida/inativa/revogada/expirada/já usada, checagem de dono
  case-insensitive, `PUT` preservando campos de uso de um cofre desatualizado, adulteração,
  revogação vencendo o dono, reset, app estático): 68/68.
- E2E no navegador contra `http://127.0.0.1:4174` (registro de produção): página, 7 keys, 0
  usadas; e contra servidor demo na 4175 com 6 keys e 1 usada: 6 cards de estatística (total 6,
  ativas 2, usadas 1, inativas 1, expiradas 1, revogadas 1), badge **Usada**, linha "usada por
  Maria", card mobile com "CONTA Maria", sem overflow horizontal.
- Gate do Haumea: autoteste WPF com 337 verificações (primeiro uso em CREATE ACCOUNT, validação
  de conta/senha/PBKDF2, single-use, login/logout, duplicidade, registro v1/v2, adulteração,
  revogação ao vivo, recuperação `Use new key` com key nova/inválida/reusada, rollback e
  retomada de sessão ao reabrir com key válida ou expirada) e render offscreen com 48 verificações
  (incluindo key já usada, login, recuperação com screenshot e cartão CONFIG com a conta) +
  captura `haumea_gate_renew.png` em `docs/`.

## Limitações conhecidas

- O registro é local e o segredo HMAC é embutido nos dois lados (ver modelo de confiança acima).
- O servidor não tem autenticação: quem alcançar `127.0.0.1:4174` pode chamar a API. Por padrão
  ele só escuta em loopback.
- `localStorage` é específico de cada navegador/origem; use Exportar/Importar backup para levar
  o cofre a outro navegador. Quando o servidor está online, o registro remoto é a fonte da verdade
  para um navegador sem cache. Campos de uso (`usedAt`/`usedBy`/`usedByName`) são preservados pelo
  servidor no `PUT`, então um cache antigo não ressuscita uma key consumida.
- O cadastro/login acontece no Haumea (local). O KeyForge não tem tela de conta nem autenticação;
  quem tem acesso ao arquivo `keys.json` local pode revogar/excluir keys (como antes).
