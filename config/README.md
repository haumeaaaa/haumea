# config/

Templates de configuração do Haumea. Nenhum arquivo desta pasta contém segredo real.

| Arquivo | Uso |
|---|---|
| `haumea.env.example` | Modelo de `.env` com as variáveis `HAUMEA_*` de runtime (e os switches de desenvolvimento `HAUMEA_AUTH_*`, só ativos em build DEBUG). |
| `registry.example.json` | Exemplo apenas estrutural de um registro de licenças v3. As assinaturas ECDSA P-256 (`sig`) precisam ser geradas pelo emissor com a chave privada que ele mantém fora do repositório. |

## Onde colocar o `.env`

Copie `haumea.env.example` para um destes locais (do menor para o maior prioridade):

1. pasta que contém `Haumea.exe` (ex.: `%LOCALAPPDATA%\Haumea\app\.env`);
2. diretório de dados (`%LOCALAPPDATA%\Haumea\.env`, ou `$HAUMEA_HOME/.env`);
3. caminho explícito em `HAUMEA_ENV_FILE`.

Variáveis já definidas no ambiente do processo sempre vencem os arquivos `.env`. Apenas nomes que começam com `HAUMEA_` são aceitos nos arquivos. O formato aceito é `CHAVE=valor`, com `#` para comentários, `export CHAVE=valor` opcional e aspas simples ou duplas em volta do valor.

> Para o instalador, prefira o `.env` no diretório de dados: a atualização de `publish\` espelha a pasta do app e pode remover arquivos que não existam no pacote.

A referência completa de modos, precedência, formato do registro e contrato HTTP está em [`../docs/CONFIGURATION.md`](../docs/CONFIGURATION.md).
