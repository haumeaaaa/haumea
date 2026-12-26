# Suíte sUNC (Kawaii-sUNC) — estado e operação

## O que é

`workspace/unc/kaiddd/` é a suíte de conformidade Kawaii-sUNC (UNCCheckEnv) usada
para medir o suporte a APIs de executor do Haumea. Ela roda 100% offline:
`tools/sunc/_sunc_cmd.luau` lê `unc/kaiddd/main.lua` pelo `readfile` do Haumea
(raiz `%LOCALAPPDATA%\Haumea\workspace`), carrega `src/program.lua`, executa cada
teste de `src/tests/*.lua` e grava o resultado capturado em `unc/run.txt`. O link
final do sUNC fica em `unc/link.txt` (conteúdo do `link_textbox`).

`workspace/unc/UNCCheckEnv.lua` é a versão de arquivo único da suíte.

## Última execução

| Campo | Valor |
|---|---|
| Data | 26/12/2026 |
| Prelude | `haumea-prelude-v5.56` |
| Place de teste | `90441122676618` |
| Resultado | **86 / 86 (100%)** |
| Tempo | 150,1 s (run completo, sem crash; `run_done.txt` gravado) |
| Link do resultado | não submetido (suíte offline, `skipSubmit = true`) |
| Fonte | `%LOCALAPPDATA%\Haumea\workspace\unc\run.txt` |

Rodada limpa: cliente fresh (`relaunch.ps1`), sem probes na sessão, engine do repo
idêntico ao de `%LOCALAPPDATA%\Haumea\app\engine`.

Ganho sobre a rodada anterior (84/86): `replicatesignal` e `fireproximityprompt`
passaram (detalhes abaixo).

## Correção de `replicatesignal` e `fireproximityprompt` (26/12/2026)

### `replicatesignal` — `Signals::Publish` com stack real

Fluxo no prelude (`__haumea_script_env_mt.__replicatesignal`): valida `sig`,
empilha o sinal no slot seguro 220 e os argumentos em 221..232 via `rawset`,
chama `__haumea_hx("repsig", "220 221 ...")` sob `__haumea_locked` e limpa os
slots. Se o bridge recusar (ARG count/kind) cai no `firesignal` local antigo.

No bridge (`cmd == "repsig"` em `_hx_locked`):

- lê o userdata do sinal (`H.read_signal_ud` + `H.read_signal_binding`):
  `src = binding.source_ptr`, `desc = binding.descriptor`;
- parâmetros em **`desc+0x60`** (vetor `{begin,end,cap}`, stride `0x70`,
  `Type@+8`, `kind = dword[Type+0x30]`);
- monta um `Variant` (80 B: `Type`, `Operations`, `Data[64]`) por parâmetro:
  - kind 2 (i32): `_mm_cvttsd_si32` (truncado, mod 2^32), ops `base+0x92af1f0`;
  - kind 3 (i64): ops `base+0x92af7d8`;
  - kind 4 (float): `f32`, ops `base+0x92af1f0`;
  - kind 5 (double): `f64`, ops `base+0x92b0e20`;
  - kind 8 (Instance): userdata tag `0x1A` len 16 → `shared_ptr {ud+0x10, ud+0x18}`,
    ops `base+0x92af650`;
  - kind 33 (Enum): userdata → `EnumItem* = ud+0x10`, confere descriptor em
    `item+0x28 == Type`, valor em `item+0x30` (i64) → i32, ops `base+0x92af1f0`;
- publica com `Publish = *(*(src)+0x18)`, `Arguments {begin, end, cap}` em buffer
  `valloc`, `Target[3]` zerado, via `kuiper.call_native` (raft da stack real);
  `vfree` no `finally`; checa `process_alive()`.

Sinais validados na suíte: `MouseWheelForward` (2×i32), `TriggeredActionReplicated`
de `ProximityPrompt` (Instance), `MouseButton1Click` (0 args), `MouseDrag`
(`Enum.Axis.Y` + 2 floats).

### `fireproximityprompt` — `ProximityPrompt::onTriggered` (`base+0x3B5C370`)

Prelude mantém o `firesignal(prompt.Triggered, lp)` local e, sob lock, põe o
prompt no slot 220 e chama `__haumea_hx("promptfire", "220")`. Bridge
(`cmd == "promptfire"`) resolve o Instance pelo slot (`_slot_inst_addr`) e chama
`call_native(base + 0x3B5C370, rcx=prompt)`; o servidor responde ajustando
`Transparency` para `0.800` (0.4 = recusa). Watchdog `process_alive()` após a
chamada.

Notas de investigação que fecharam o caminho:

- o `TriggerEndedActionReplicated` (TEAR) do prompt é só o sinal replicado; o
  handler client `0x3B5C370` publica `TriggeredActionReplicated` (desc
  `0x7ff64e8fede0`), e o Publish de TEAR com `shared_ptr` do LocalPlayer foi o
  que o servidor aceitou para taggear o `FreakyBox` (tag `Boi so tuff rn`);
- `MouseDrag` usa Enum com `Type = Type do parâmetro (Enum.Axis)`,
  `Data = int32 valor` e ops `0x92af1f0` (não ponteiro de EnumItem);
- `firesignal` local não gera tag (a tag vem do servidor).

## Correção do `debug.setstack` (26/12/2026)

O teste hooka `beeeb` (closure do script `ReplicatedFirst.Met her at the sto'`),
chama `debug.setstack(4, 22, "Fully loaded jag")` dentro do hook e espera o
`CollisionGroup` do `Handle` virar `utf8.char(5) .. "BOY_DONT_PLAY_WITH_ME"` em
até 150 frames.

Causa: o worker do prelude colocava o argumento `value` (TString do heap da **hub
VM**) no slot 251 do hub; o `stackset` do bridge escrevia esse TValue cru no slot
22 da stack da **game VM**. A closure do jogo compara a string com a constante
dela mesma (TString interna da game VM) e por isso a escrita não surtia efeito.

Fix em `src/engine/bridge.py`:

- `_vm_find_tstring(H, gp, needle)`: percorre as páginas GCO da game VM
  (`H.iter_gco_pages`), valida cabeçalho/free mask e devolve o endereço de uma
  `TString` com os mesmos bytes no heap da game VM.
- `_stack_tv_for_vm(H, L, tv)`: se o TValue de origem é `TT_STRING`, resolve o
  `global_State` da thread alvo (`L + 0x20`, validado por `_gvm_gp_ok`), procura a
  string equivalente na game VM e devolve o TValue reescrito para lá.
- `stackset`: usa o TValue convertido quando existe; números/bools/userdata e
  strings não encontradas caem no caminho antigo (escrita crua).

Validação: probe com a closure viva da game VM hookada mudou o `CollisionGroup`
para `\5BOY_DONT_PLAY_WITH_ME`; na rodada limpa a suíte marca `✅ debug.setstack`.

Nota de diagnóstico: `hookfunction` numa closure do jogo cria um clone no heap da
hub VM com o mesmo nome de debug. Num cliente "dirty" (vários hooks em `beeeb`),
`getgc()` devolve 1 closure da game VM + N clones da hub VM (7 → 14 → 28) e o
teste passa a hookar o último (`pairs(getgc())`), que é clone morto. No cliente
fresh existe só 1 closure `beeeb` no heap da game VM (`proto 0x24b0006d7b0`,
ex.: `0x24b00165e20`), então o alvo é sempre a closure viva. Rodar a suíte sempre
em cliente fresh.

## Entre os 84 verdes

Todos exceto as 2 falhas acima, incluindo: `getgenv`, `getrenv`, `getsenv`,
`getgc`, `getinstances`, `getnilinstances`, `getscripts`, `getscripthash`,
`getthreadidentity`, `setthreadidentity`, `cloneref`, `compareinstances`,
`setrawmetatable`, `isreadonly`, `setreadonly`, `isscriptable`, `setscriptable`,
`gethiddenproperty`, `getrenderproperty`, `isrenderobj`, `isrenderobj-2`,
`getcallbackvalue`, `Drawing.new`, `identifyexecutor`, `iscclosure`, `islclosure`,
`isexecutorclosure`, `hookfunction`, `clonefunction`, `restorefunction`,
`newcclosure`, `checkcaller`, `getcallingscript`, `getconnections`,
`fireclickdetector`, `firetouchinterest`, `getscriptbytecode`,
`getscriptclosure`, `getscriptfromthread`, `getfunctionhash`, `getloadedmodules`,
`getrunningscripts`, `filtergc`, `sethiddenproperty`, `debug.getinfo`,
`debug.getupvalue(s)`, `debug.setupvalue`, `debug.getstack`, `debug.setstack`,
`debug.getconstants`, `debug.setconstant`, `debug.getproto(s)`, `getcustomasset`,
`gethui`, `request`, `cache.*`, `base64encode/decode`, `lz4compress/decompress`,
`WebSocket.connect`, `loadstring[*]`.

## Onde adoecer no engine

- `bridge.py` — bloco `_GVM` e ops `gvgcapply`, `gvmgccount`, `protodump`,
  `gvmprotos`, `stackget`/`stackset` (`_vm_find_tstring`/`_stack_tv_for_vm`),
  `regget`, `dbgconsts`/`dbgsetconst`; serviço `/lsc` (compila chunk Luau no host e
  devolve slot CoreGui para `debug.loadmodule`).
- `luau_heap.py` - leitura/escrita de objetos GC do heap Luau (52ce): strings,
  tabelas, closures, upvalues, protos (tags TValue 5=string, 6=table, 7=function,
  14=proto, 15=upval).
- `prelude.py` — wrapper RobloxScript gerado (versão em `__haumea_prelude_ver`,
  linha ~57; a suíte lê o link/retrato em `unc/run.txt`).

## Pistas da última investigação

- O script alvo (`ReplicatedFirst.Met her at the sto'`) não aparece em
  `game:GetDescendants()`, `ReplicatedFirst:GetChildren()` nem `getscripts()`;
  o caminho de análise é a closure viva (`beeeb`, proto `0x24b0006d7b0`) e a
  closure principal (proto `0x24b0006d6c0`, sizek=42, constantes S31
  `"Fully loaded jag"` e S40 `"BOY_DONT_PLAY_WITH_ME"`).
- Constantes K31/K40 do proto principal apontam para TStrings da game VM
  (`0x24b0005e620` / `0x24b0005e5f0` no cliente de teste), confirmando a
  comparação por identidade/conteúdo dentro da game VM.
- A decodificação de bytecode desta build (version-52ce6b53b208434f,
  0.751.0.7511605) tem remap de opcodes própria (`OPCODE_MULT=227` do
  `luau_codec.py` não bate); não é necessária para a suíte atual.
- `getgc` das funções do jogo já funciona via `gvgcapply`; `getnilinstances`/
  `filtergc`/`getinstances` passam na suíte.
- `replicatesignal`/`fireproximityprompt` agora usam `Signals::Publish` e
  `ProximityPrompt::onTriggered` via `call_native` (ver seção de correção acima).
  RVAs/offsets são desta build (`version-52ce6b53b208434f`): ops
  `0x92af1f0/0x92af7d8/0x92b0e20/0x92af650`, `onTriggered` `0x3B5C370`,
  descritor `+0x60`, param stride `0x70`.

## Performance do inject (menu/ESC)

Estado medido em 23/12/2026 no place `90441122676618`, sessão viva:

| Etapa | Antes | Depois |
|---|---|---|
| `hiiaka.py` script trivial (wall) | 8,53 s | **1,89 s** |
| `hiiaka.py` elapsed (inject) | 8,16 s | **1,22 s** |
| `inject.py` bootstrap (wall) | — | **2,25 s** (elapsed 1,18 s) |
| `hiiaka.py --prepare` | — | **0,42 s** (0,10 s no engine) |
| `hiiaka.py --inject-artifact` (wall) | — | **1,02–1,09 s** (elapsed 0,68–0,73 s) |
| `start_latency` / `done_latency` | 5,5 ms / 8,1 ms | **4,6 ms / 6,9 ms** |

Causa raiz da "trava" de ~8 s: `close_menu_observed` procurava mudança no
`overlay_count()` (`FoundationOverlay` >= 2), que nesta versão do Roblox não
muda com o menu aberto (fica sempre 1). Resultado: 4 ESC cegos × 1,6 s,
`menu_closed=false` e menu parado em paridade errada (aberto ou piscando).

- `menu_open()` agora usa `CoreGui.SystemScrim` (filhos > 0 = menu aberto;
  confirmado com screenshot) e cai para `FoundationOverlay >= 2` se o nó não
  existir.
- `close_menu_observed()` usa `menu_state()`, não manda ESC se o menu já está
  fechado e confirma o fechamento em ~0,3 s (poll 30 ms).
- `inject()` usa `menu_state()` no loop de gatilho (`opened` pelo flip do
  scrim); `send_esc` com sleeps reduzidos (0,09 s no total).
- `menu_trace` agora sai `[1, 0]` (abriu com o ESC do gatilho, fechou em
  seguida) e `menu_closed=true`.

## Timeout do melon (sUNC offline)

`program.lua` da suíte local (em `workspace/unc/kaiddd/src/program.lua`) tinha
`while submitted do task.wait() ... end` sem saída quando o servidor não
respondia ao `pooop:InvokeServer` (com `printcheckpoints=false` o `waitingNotices`
nunca incrementa). Adicionado timeout duro de 25 s (`environment.os.clock()`)
que marca `melonFailed = true` e sai do loop sem chamar o `InvokeServer` do
melhor (lspmpn5) — o print final do resumo roda e o `_sunc_cmd` grava o
`run.txt`. A cópia local também tem os `HttpGet` das dependências trocados por
`readfile` offline e o `crashClient` (tamper) neutralizado.

## Próximos passos sugeridos

1. Manter a rodada oficial sempre em cliente fresh e engine sincronizado com
   `%LOCALAPPDATA%\Haumea\app\engine`.
2. Ao trocar a versão do Roblox, revisar as RVAs de `repsig`/`promptfire`
   (ops tables, `0x3B5C370`, `desc+0x60`, stride `0x70`).

Cada mudança: `py_compile`, `_check_prelude.py`, `relaunch.ps1`,
`hcmd.py _sunc_cmd.luau 900`, `parse_unc.py`. Antes/depois de 86/86 anotado.
