# tools/sunc — driver da suíte sUNC

Scripts que operam o Roblox de teste e o daemon que roda dentro dele. O workspace
de runtime é `%LOCALAPPDATA%\Haumea\workspace` (ou `HAUMEA_HOME\workspace`), a
mesma raiz do `readfile`/`writefile` do Haumea.

| Arquivo | O que faz |
|---|---|
| `relaunch.ps1` | Encerra o Roblox, limpa variáveis de proxy, abre `roblox://placeId=<PlaceId>` (default `90441122676618`) já minimizado, injeta `haumea_daemon.luau` via `_run.py` e espera o daemon responder ao ping. Parâmetros: `-LoadWait <s>`, `-PlaceId <id>`. |
| `haumea_daemon.luau` | Daemon no jogo: observa `workspace/daemon/seq.txt`, executa `cmd.luau` em thread própria e grava `OK ...` / `ERR ...` em `out.txt`. |
| `hcmd.py` | Envia um `.luau` como comando ao daemon e espera a resposta. `python hcmd.py _sunc_cmd.luau 900`. |
| `_sunc_cmd.luau` | Runner da suíte: captura `print`/`warn` em `unc/run.txt`, grava `unc/link.txt` (link do sUNC) e `unc/run_done.txt`. |
| `sunc_live.luau` | Variante do runner que grava incremental em `unc/live.txt`. |
| `_check_prelude.py` | Smoke test: compila/empacota `haumea_daemon.luau` pelo `namaka` (`preprocess_source` → `wrap_source` → `build_container`) sem tocar no Roblox. |
| `parse_unc.py` | Resume um `unc/run.txt` (cabeçalho, `passed/total/pct`, lista de falhas). Aceita o caminho do arquivo como argumento. |
| `_run.py` | Injeta um `.luau` avulso no Roblox via `hiiaka.py` (`--pid`, `--wait FILE`, `--timeout`). |

O `relaunch.ps1`, `hcmd.py`, `_run.py` e `_check_prelude.py` usam o engine
instalado em `%LOCALAPPDATA%\Haumea\app\engine` e o Python resolvido por
`HAUMEA_PYTHON` ou `python` do PATH.
