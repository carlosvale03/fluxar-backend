# Planejamento das partes Validation

**Verdict: PASS**
**Result**: PASS

**Date**: 2026-11-01
**Spec**: `.specs/features/planejamento-das-partes/spec.md`
**Verifier**: independente (autor ≠ verificador), sensor leve
**Iteração**: 4 (autorizada pelo usuário além do limite de 3)

## Iteração 4

O veredito é PASS. O commit `946ef87` do frontend troca o teste da iteração 3 por dois testes que exigem a lista completa de categorias que o `PlanoDoMes` passa ao formulário de gasto planejado e ao painel de padrões. Os mutantes F4, F8 e F9 agora morrem pelos dois testes, e as três mutações novas de comportamento da spec (só leitura, plano aplicado, recurso travado pela API) também morrem. Sobreviveu só F10, que tira a ordenação alfabética das opções; a spec não define ordem, então não é falha de AC (registrado como Minor).

### Diff ranges

| Repo | Range | HEAD | Commits |
| ---- | ----- | ---- | ------- |
| fluxar-backend | `docs/spec-planejamento-das-partes..feat/planejamento-das-partes` | `f6e9ac5` | 20 (depois de `54f5266` só `f6e9ac5`, que muda apenas este `validation.md`) |
| fluxar-frontend | `development..feat/planejamento-das-partes` | `946ef87` | 11 (novo: `946ef87`, só `tests/salario/plano-do-mes.test.tsx`) |

### Testes novos (gap F8/F9 da iteração 3)

Fixture em `tests/salario/plano-do-mes.test.tsx:149` a `:159` (frontend): "Mercado" numa parte (`categoriaDoMes` com `part: "p-nec"`, `:68`), "Pet" em `unassigned.categories` com padrão e previsto de R$ 150,00 (`:150`) e "Presentes" em `unassigned.without_forecast` com `part: null`, `pattern: null` e `forecast: "0.00"` (`:151`). Os padrões de gasto vêm vazios (`:157`), então nenhuma categoria sai do painel por já ter padrão.

- `tests/salario/plano-do-mes.test.tsx:164`: abre "Novo gasto planejado" pela seção, clica em "Categoria" e espera `expect(await opcoes()).toEqual(TODAS)` (`:171`), com `TODAS = ["Mercado", "Pet", "Presentes"]` (`:147`). Resultado da spec PLANO-35: o usuário inclui um gasto planejado em qualquer categoria do mês.
- `tests/salario/plano-do-mes.test.tsx:174`: abre "Padrões de gasto", clica em "Categoria do novo padrão" e espera a mesma lista exata (`:180`). Resultado da spec PLANO-09: criar um padrão para outra categoria.

Os dois asserem o que o usuário vê (as opções do combobox pelo papel `option`), não a forma do array montado no componente. Com `toEqual` na lista exata, uma categoria a mais (duplicada, por exemplo) ou faltando também quebra o teste. Fecha o Minor da iteração 3: o título fala dos padrões, e agora o painel de padrões é aberto.

### Revisão adversarial do restante de `PlanoDoMes.tsx`

| Caminho | AC | Teste que discrimina |
| ------- | -- | -------------------- |
| total, valor da parte e livre | PLANO-14 | `plano-do-mes.test.tsx:105`, `:107`, `:108` |
| "Estimativa pela média dos últimos meses" | PLANO-16 | `plano-do-mes.test.tsx:188` |
| valor esperado enviado e usado como total | PLANO-17 | `plano-do-mes.test.tsx:202`, `:204` |
| próximo mês para no seguinte; anterior só leitura | PLANO-25 | `plano-do-mes.test.tsx:219`, `:238` a `:243` (F3 da iteração 1 e F11 mortos) |
| "Aplicar nas Rotas" chama a API e mostra o aplicado | PLANO-26 | `plano-do-mes.test.tsx:253` a `:256` (F12 morto) |
| trava pelo acesso e pelo 403 com o recurso certo | PLANO-31 | `plano-do-mes.test.tsx:264`, `:280` (F13 morto) |
| sem plano de divisão | Edge Case | `plano-do-mes.test.tsx:114` a `:117`, `:126`, `:141` |
| opções de categoria do padrão e do gasto planejado | PLANO-09, PLANO-35 | `plano-do-mes.test.tsx:171`, `:180` (F4, F8, F9 mortos) |

Sem AC correspondente e sem teste que discrimine: a ordem alfabética das opções (`src/components/salario/PlanoDoMes.tsx:180`), o rótulo "Valor que você informou" (`:35`) e a guarda que descarta a resposta de um mês pedido antes (`:109`). Nenhum é resultado exigido pela spec; não bloqueiam.

### Sensor da iteração 4

Scratch: `git worktree add --detach` no scratchpad da sessão em `946ef87`, junção de `node_modules` para o frontend, cada mutação aplicada por script e o arquivo restaurado entre elas (`git checkout --` no fim). Base no scratch: 175 de 175 em `tests/salario`. Limpeza: `cmd /c rmdir` na junção (o `node_modules` real continua lá) e `git worktree remove --force`; `git worktree list` mostra só a árvore principal. `git status --porcelain`: frontend `?? AGENTS.md` antes e depois; backend vazio antes e depois.

| # | File:line | Mutação | Resultado |
| - | --------- | ------- | --------- |
| F4 | `src/components/salario/PlanoDoMes.tsx:177` | remove `...(plano?.unassigned?.without_forecast ?? [])` | ✅ Morto: `plano-do-mes.test.tsx:171`, `:180` (173 de 175 passam) |
| F8 | `src/components/salario/PlanoDoMes.tsx:176` | remove `...(plano?.unassigned?.categories ?? [])` | ✅ Morto: `plano-do-mes.test.tsx:171`, `:180` |
| F9 | `src/components/salario/PlanoDoMes.tsx:175` | remove `...partes.flatMap((p) => p.categories)` | ✅ Morto: `plano-do-mes.test.tsx:171`, `:180` |
| F11 | `src/components/salario/PlanoDoMes.tsx:172` | `editavel = comPlano` (mês passado editável, PLANO-25) | ✅ Morto: `plano-do-mes.test.tsx:226` |
| F12 | `src/components/salario/PlanoDoMes.tsx:287` | `plano.applied ?` → `false ?` (o aplicado não aparece, PLANO-26) | ✅ Morto: `plano-do-mes.test.tsx:246` |
| F13 | `src/components/salario/PlanoDoMes.tsx:57` | 403 de trava sempre como `gestao_do_salario` (PLANO-31) | ✅ Morto: `plano-do-mes.test.tsx:271` |
| F10 | `src/components/salario/PlanoDoMes.tsx:180` | remove a ordenação alfabética das opções | ⚪ Sobreviveu (175 de 175): a ordem de entrada da fixture já é a alfabética; a spec não define ordem, então não é falha de AC |

**Sensor depth**: leve (7 mutações: 3 reaplicadas, 3 novas de comportamento da spec, 1 sonda fora da spec)
**Resultado do sensor**: 6 de 6 mutações de comportamento da spec mortas; F10 fora da spec

### Gates na árvore real

- Frontend: `npx tsc --noEmit -p . --incremental false` sem erros (exit 0); `npm test` 114 arquivos, 677 testes, OK (base 676, +1: o teste da iteração 3 virou dois); `npm run lint` 108 erros (193 problemas, 85 avisos), igual à base de 108; `npm run build` OK.
- Backend: sem commit de código desde `54f5266` (`git log 54f5266..HEAD` só traz `f6e9ac5`, que muda apenas `validation.md`); vale o gate da iteração 2 (1728 testes OK, `makemigrations --check` limpo).

### Minors sem bloqueio

1. A ordem alfabética das opções de categoria não tem teste que a discrimine (F10). Se a ordem passar a importar, registrar na spec e usar uma fixture cuja ordem de entrada seja diferente da ordenada.
2. Segue da iteração 2: a Rota editada para zero na tela de Rotas fica até a próxima aplicação, sem registro na spec.

### Requirement Traceability Update (iteração 4)

| Requirement | Previous Status | New Status |
| ----------- | --------------- | ---------- |
| PLANO-09, PLANO-35 | ❌ Needs Fix (F8, F9) | ✅ Verified (`plano-do-mes.test.tsx:171`, `:180`) |
| PLANO-01 a PLANO-08, PLANO-10 a PLANO-34, PLANO-36, PLANO-37 | ✅ Verified | ✅ Verified |

### Summary

**Overall**: ✅ Ready

**Spec-anchored check**: 37 de 37 ACs com evidência e valores da spec; as lacunas de precisão da iteração 1 estão registradas na spec e no design.
**Sensor**: 6 de 6 mutações de comportamento da spec mortas (F10, fora da spec, sobreviveu).
**Gate**: frontend 677 OK, tsc limpo, lint 108 erros (base 108), build OK; backend 1728 OK (iteração 2).

---

## Iteração 3 (histórico)

Veredito da iteração 3: FAIL (limite de 3 iterações atingido; escalado ao usuário).

O veredito segue FAIL. O F4 agora morre, mas duas mutações vizinhas na mesma lista sobrevivem: tirar de `PlanoDoMes` as categorias das partes (`src/components/salario/PlanoDoMes.tsx:175`) ou as categorias "Sem parte" com previsto (`:176`) deixa os 174 testes de `tests/salario` passando. O único teste que olha as opções de categoria vindas do `PlanoDoMes` usa um plano em que a categoria esperada está só em `without_forecast`. Como esta é a terceira e última iteração permitida, o loop de correção para aqui e a decisão volta ao usuário.

### Diff ranges

| Repo | Range | HEAD | Commits |
| ---- | ----- | ---- | ------- |
| fluxar-backend | `docs/spec-planejamento-das-partes..feat/planejamento-das-partes` | `54f5266` | 19 (nenhum commit depois de `54f5266`; `git diff 54f5266 HEAD` vazio) |
| fluxar-frontend | `development..feat/planejamento-das-partes` | `6126170` | 10 (novo: `6126170`, só `tests/salario/plano-do-mes.test.tsx`) |

### Teste novo (gap F4 da iteração 2)

`tests/salario/plano-do-mes.test.tsx:146` monta um plano com "Presentes" só em `unassigned.without_forecast` (`part: null`, `forecast: "0.00"`, `:147`), abre "Novo gasto planejado", clica em "Categoria" e espera `findByRole("option", { name: "Presentes" })` (`:159`). Assere o resultado da spec (PLANO-35: a categoria sem parte e sem previsto pode receber um gasto planejado), não a implementação. A fixture passou a `excess: "0.00"` (`:65`), fechando o Minor da iteração 2.

Ressalva: o título fala em "nos padrões", mas o teste só abre o formulário de gasto planejado. Como o `PadroesDeGasto` recebe a mesma lista `categorias` (`PlanoDoMes.tsx:308` e `:315`), a mutação F4 é morta pelos dois caminhos; o painel de padrões em si não é aberto. Minor.

### Sensor da iteração 3

Scratch: `git worktree add --detach` no scratchpad da sessão em `6126170`, junção de `node_modules` para o frontend, arquivo restaurado com `git checkout --` entre mutações, junção removida com `rmdir` e worktree com `git worktree remove --force`. `git status --porcelain`: frontend `?? AGENTS.md` antes e depois; backend vazio antes e depois. `git worktree list` mostra só a árvore principal no fim.

| # | File:line | Mutação | Resultado |
| - | --------- | ------- | --------- |
| F4 | `src/components/salario/PlanoDoMes.tsx:177` | remove `...(plano?.unassigned?.without_forecast ?? [])` | ✅ Morto: `plano-do-mes.test.tsx:159` (173 de 174 passam) |
| F8 | `src/components/salario/PlanoDoMes.tsx:176` | remove `...(plano?.unassigned?.categories ?? [])` (fica só `without_forecast`) | ❌ Sobreviveu (174 de 174 passam) |
| F9 | `src/components/salario/PlanoDoMes.tsx:175` | remove `...partes.flatMap((p) => p.categories)` | ❌ Sobreviveu (174 de 174 passam) |

**Sensor depth**: leve (3 mutações)
**Resultado do sensor**: 1 de 3 mortos - FAIL ❌

`tests/salario/gasto-planejado.test.tsx` e `tests/salario/padroes.test.tsx` testam os dois componentes recebendo `categorias` direto por prop; nada confere quais categorias o `PlanoDoMes` monta e repassa, salvo o caso de `without_forecast`.

### Gates na árvore real

- Frontend: `npx tsc --noEmit -p . --incremental false` sem erros (exit 0); `npm test` 114 arquivos, 676 testes, OK (base 675, +1 do teste novo).
- Backend: sem commit novo desde `54f5266` (`git log 54f5266..HEAD` vazio); vale o gate da iteração 2 (1728 testes OK, `makemigrations --check` limpo).

### Gap aberto

1. **Major - mutantes F8 e F9 sobreviventes (PLANO-09, PLANO-35).** Se o `PlanoDoMes` deixar de oferecer as categorias das partes ou as "Sem parte" com previsto, o usuário não consegue criar padrão nem gasto planejado para elas e nenhum teste acusa. Correção: em `tests/salario/plano-do-mes.test.tsx`, um plano com uma categoria numa parte (ex.: "Mercado" em `p-nec`), uma em `unassigned.categories` com previsto (ex.: "Diversos") e uma em `without_forecast` ("Presentes"); abrir "Novo gasto planejado" e esperar as três opções; repetir no painel de padrões para cobrir o título do teste.

### Requirement Traceability Update (iteração 3)

| Requirement | Previous Status | New Status |
| ----------- | --------------- | ---------- |
| PLANO-09, PLANO-35 | ❌ Needs Fix (F4) | ❌ Needs Fix (F8, F9; F4 fechado) |

**Next steps**: limite de 3 iterações atingido. O usuário decide entre aceitar o teste da lista de categorias do `PlanoDoMes` como dívida registrada ou autorizar uma quarta rodada (teste acima + novo Verifier).

---

## Iteração 2 (histórico)

O veredito segue FAIL por um único motivo: o mutante F4 sobreviveu. O `PlanoDoMes` passou a incluir `unassigned.without_forecast` na lista de categorias do painel de padrões e do formulário de gasto planejado (`src/components/salario/PlanoDoMes.tsx:177`), e nenhum teste confere isso; tirar a linha deixa os 173 testes de `tests/salario` passando. É justamente o caminho da interface que o gap 3 pedia para PLANO-09 e PLANO-35. As demais lacunas da iteração 1 estão fechadas ou registradas, e os mutantes B2, F1 e F2 agora morrem.

### Diff ranges

| Repo | Range | HEAD | Commits |
| ---- | ----- | ---- | ------- |
| fluxar-backend | `docs/spec-planejamento-das-partes..feat/planejamento-das-partes` | `1b81595` | 18 (novos desde a iteração 1: `26360bf` validação, `6082c8b`, `7d1614e`, `1b81595`) |
| fluxar-frontend | `development..feat/planejamento-das-partes` | `a228fa6` | 9 (novos: `e42956f`, `a228fa6`) |

### Lacunas da iteração 1

| Gap | Situação | Evidência |
| --- | -------- | --------- |
| 1. F1, excesso de R$ 0,00 (PLANO-22) | ✅ Fechado | fixture `excess: "0.00"` em `tests/salario/parte-do-mes.test.tsx:33` (frontend) e `expect(parte).not.toHaveTextContent("O previsto passa desta parte")` em `:58`; F1 morto |
| 2. F2, desvio com `deviation` nulo (PLANO-34) | ✅ Fechado | `tests/salario/categoria-do-plano.test.tsx:149` (frontend): `forecast "0.00"`, `spent "80.00"`, `deviation: null` → "Realizado" R$ 80,00 e `not.toHaveTextContent("Desvio de")`; F2 morto |
| 3. Categorias "Sem parte" sem previsto somem (PLANO-04, PLANO-09, PLANO-35) | ⚠️ Corrigido no código, sem teste no `PlanoDoMes` | backend `salario/planejamento.py:359` (`without_forecast`), teste `tests/salario/test_montar.py:169` (Diversos e Mercado com `('0.00', None)`, Saúde fora, `categories` vazio e total `'0.00'`); frontend `SemParte` usa a lista (`src/components/salario/ParteDoMes.tsx:127`), testes `tests/salario/parte-do-mes.test.tsx:112`, `:126`; `PlanoDoMes.tsx:177` sem teste (mutante F4 sobreviveu) |
| 4. Fixtures fora do contrato | ✅ Fechado no essencial | `parte-do-mes.test.tsx:33` com `excess: "0.00"`; "Viagem" movida para `without_forecast` (`:107`); `plano-do-mes.test.tsx:71` com `without_forecast: []`. Resta `excess: null` em `plano-do-mes.test.tsx:65` numa parte com total, que o backend não devolve (Minor, sem efeito nas asserções) |
| 5. AD-058 promete aviso inexistente | ✅ Fechado | `src/components/salario/CategoriaDoPlano.tsx:156` mostra "Os gastos certos passam do previsto em R$ X." quando `certain_total > forecast`; testes `categoria-do-plano.test.tsx:158` (R$ 600 × R$ 400 → "R$ 200,00") e `:166` (iguais, sem aviso); F5 morto. A ressalva da Rota editada para zero na tela de Rotas segue sem registro na spec (Minor, não bloqueia) |
| 6. B2, 1 mês de histórico (PLANO-13) | ✅ Fechado | `tests/salario/test_padroes.py:127`: `months_used` 1 (`:133`), Mercado sugerido com `'120.00'` e `months_with_spending` 1; B2 morto |
| 7. "Sem histórico" (PLANO-17) | ✅ Registrado | `spec.md:47`: média de salário dos últimos meses igual a zero, mesmo com despesas |
| 8. Compra no cartão avulsa (PLANO-20) | ✅ Registrado | `spec.md:46`: avulsa efetivada não é certo; pendente entra como "Cartão ou parcela" |
| 9. Decisões de API | ✅ Registrado | `design.md:121` (escritas devolvem o corpo), `:122` (DELETE idempotente), `:123` (`without_forecast`), `:217` (aplicar sem plano → 400) |

### Revisão do diff novo

- **Realizado do grupo "Sem parte"** (`salario/planejamento.py:356`): soma só as categorias com previsto. A PLANO-33 fala das partes, e a PLANO-23 define o grupo como as "Sem parte" com previsto maior que zero; o realizado do grupo segue a mesma definição, então não fere nenhuma das duas. O gasto de uma categoria sem previsto aparece na linha dela (`_categoria_em_json` também monta `without_forecast`). Aceito.
- **`without_forecast` no `PlanoDoMes`**: o código está certo (`PlanoDoMes.tsx:174` a `:181`), mas nenhum teste abre o painel de padrões ou o formulário de gasto planejado com uma categoria só em `without_forecast`. Ver F4.
- **`SemParte`** deixa de filtrar por previsto e confia no contrato (`ParteDoMes.tsx:126`, `:127`); coerente com o backend.

### Sensor da iteração 2

Scratch isolado: backend copiado para `/tmp/sensor` no container (sem `venv` e `.git`), com o arquivo restaurado a partir de `/app` entre mutações e a pasta apagada no fim; frontend num `git worktree` destacado no scratchpad com junção de `node_modules` (removida com `rmdir` antes do `git worktree remove --force`). `git status --porcelain`: backend vazio antes e depois; frontend `?? AGENTS.md` antes e depois.

| # | File:line | Mutação | Resultado |
| - | --------- | ------- | --------- |
| B2 | `salario/padroes.py:103` | mínimo fixo em 2 (PLANO-13) | ✅ Morto: `test_padroes.py:127` |
| B6 | `salario/planejamento.py:360` | filtro `previsto <= 0` → `< 0` (lista vazia) | ✅ Morto: `test_montar.py:169` |
| B7 | `salario/planejamento.py:360` | sem `parte is None` (entram categorias das partes) | ✅ Morto: `test_montar.py:169` |
| B8 | `salario/planejamento.py:358` a `:361` | sem a chave `without_forecast` | ✅ Morto: `test_montar.py:169` |
| F1 | `src/components/salario/ParteDoMes.tsx:86` | excesso `> 0` → `>= 0` (PLANO-22) | ✅ Morto: `parte-do-mes.test.tsx:58` |
| F2 | `src/components/salario/CategoriaDoPlano.tsx:169` | desvio também com `deviation` nulo e realizado (PLANO-34) | ✅ Morto: `categoria-do-plano.test.tsx:149` |
| F4 | `src/components/salario/PlanoDoMes.tsx:177` | `PlanoDoMes` ignora `without_forecast` na lista de categorias | ❌ Sobreviveu (173 de 173 passam) |
| F5 | `src/components/salario/CategoriaDoPlano.tsx:156` | aviso da AD-058 com `>= 0` | ✅ Morto: `categoria-do-plano.test.tsx:166` |
| F6 | `src/components/salario/ParteDoMes.tsx:127` | `SemParte` ignora `without_forecast` | ✅ Morto: `parte-do-mes.test.tsx:112`, `:126` |
| F7 | `src/components/salario/ParteDoMes.tsx:129` | grupo some quando só há categorias sem previsto | ✅ Morto: `parte-do-mes.test.tsx:126` |

**Sensor depth**: leve (10 mutações)
**Resultado do sensor**: 9 de 10 mortos; sobreviveu F4 - FAIL ❌

### Gates na árvore real

- Backend: `python -m compileall -q -x venv .` sem erros; `makemigrations --check --dry-run` "No changes detected"; `python manage.py test --noinput` 1728 testes, OK (`tests.salario` 310, +2 sobre a iteração 1). A primeira rodada, em paralelo com o build e os testes do frontend, falhou só em `tests.importacao.test_desempenho` (limite de 30 s, arquivo fora do diff da feature); o módulo sozinho passou (3 OK) e a suíte completa rodada de novo, sem carga paralela, deu 1728 OK.
- Frontend: `npx tsc --noEmit -p . --incremental false` sem erros; `npm test` 114 arquivos, 675 testes, OK; `npm run lint` 108 erros (193 problemas, 85 avisos), igual à base de 108; `npm run build` OK.

### Gap aberto

1. **Major - mutante F4 sobrevivente (PLANO-09, PLANO-35, resto do gap 3).** Nenhum teste confere que uma categoria só em `unassigned.without_forecast` aparece como opção no painel de padrões (`PadroesDeGasto`) e no formulário de gasto planejado (`GastoPlanejadoForm`) abertos pelo `PlanoDoMes`. Correção: em `tests/salario/plano-do-mes.test.tsx`, plano com `without_forecast` contendo uma categoria (ex.: Presentes), abrir "Incluir gasto planejado" e o painel de padrões e esperar a opção "Presentes" na lista de categorias.

Minors sem bloqueio: `excess: null` em `plano-do-mes.test.tsx:65`; a Rota editada para zero na tela de Rotas fica até a próxima aplicação, sem registro na spec.

### Requirement Traceability Update (iteração 2)

| Requirement | Previous Status | New Status |
| ----------- | --------------- | ---------- |
| PLANO-13, PLANO-22, PLANO-34 | ❌ Needs Fix | ✅ Verified |
| PLANO-04 | ❌ Needs Fix | ✅ Verified (o grupo "Sem parte" mostra as sem previsto para receberem parte: `parte-do-mes.test.tsx:126`; backend `test_montar.py:169`) |
| PLANO-09, PLANO-35 | ❌ Needs Fix | ❌ Needs Fix (F4) |

**Next steps**: teste de F4 em `plano-do-mes.test.tsx` e iteração 3 do Verifier.

---

## Iteração 1 (histórico)

### Diff ranges (iteração 1)

| Repo | Branch | Range | Commits |
| ---- | ------ | ----- | ------- |
| fluxar-backend | `feat/planejamento-das-partes` | `docs/spec-planejamento-das-partes..feat/planejamento-das-partes` (HEAD `1b8b2c5`) | 14 (`6efdd9a` a `1b8b2c5`; código em `6efdd9a`, `f252f5d`, `00bc7ec`, `fdabb37`, `cb16cd1`, `2a5691d`, `f445452`, `64bafa5`, `d510157`, `2c12881`, `5b43ff7`, `6b4da6c`) |
| fluxar-frontend | `feat/planejamento-das-partes` | `development..feat/planejamento-das-partes` (HEAD `7bb9699`) | 7 (`ca2624a`, `17270e1`, `8bbdb93`, `93ebcb9`, `b9396cd`, `b337ddd`, `7bb9699`) |

### Gate

- Backend: `docker compose exec -T backend python manage.py test tests.salario --noinput` → 308 testes, OK.
- Frontend: `npx vitest run tests/salario` → 19 arquivos, 169 testes, OK.
- Nenhum teste pulado; nenhuma asserção antiga enfraquecida (T2 manteve os testes de `tests/salario` sem mudança de asserção).

### Task Completion

| Task | Status | Notes |
| ---- | ------ | ----- |
| T1 a T12 (backend) | ✅ Done | commits `6efdd9a` a `6b4da6c` |
| T13 a T19 (frontend) | ✅ Done | commits `ca2624a` a `7bb9699` |

### Evidência por AC

Backend em `tests/salario/` do `fluxar-backend`; frontend em `tests/salario/` do `fluxar-frontend` (marcado "FE").

### P1: Categorias nas partes

| AC | Saída definida pela spec | Evidência | Resultado |
| -- | ------------------------ | --------- | --------- |
| PLANO-01 | no máximo uma parte por categoria principal de despesa ativa | `test_planejamento_modelos.py:45` (unicidade no banco); `test_mapa.py:100` (só principais de despesa ativas, nada do outro usuário) | ✅ |
| PLANO-02 | classe Essencial → parte Essencial, Dispensável → Dispensável, nome normalizado vale sobre a classe | `test_mapa.py:36`, `:47` (Educação pelo nome sobre a classe), `:57` ("DOACOES" → Doações), `:63`, `:78` | ✅ |
| PLANO-03 | a primeira parte na ordem do plano | `test_mapa.py:89` | ✅ |
| PLANO-04 | grava o mapa e recalcula o previsto das duas partes | `test_mapa.py:128`, `:143`, `:148`; `test_api_plano_do_mes.py:107` (forecast_total das duas partes), `:123`; FE `categoria-do-plano.test.tsx:59`, `:69`. Ver gap 3 | ✅ |
| PLANO-05 | trocar o modelo volta à sugestão inicial e mantém os padrões | `test_ids_das_partes.py:72`; FE `ids-das-partes.test.tsx:63`, `:77`, `:96` | ✅ |
| PLANO-06 | parte excluída manda as categorias para "Sem parte" | `test_planejamento_modelos.py:58`; `test_ids_das_partes.py:87` | ✅ |

### P1: Padrões de gasto

| AC | Saída definida pela spec | Evidência | Resultado |
| -- | ------------------------ | --------- | --------- |
| PLANO-07 | sugere com gasto em ≥ 2 dos 3 meses, só sem padrão salvo | `test_padroes.py:93` (1 de 3 não sugere, 2 de 3 sugere), `:103`, `:170`; `test_api_padroes.py:50`; FE `padroes.test.tsx:63` | ✅ |
| PLANO-08 | média de 3 meses, mês sem gasto = 0, para cima no real inteiro | `test_padroes.py:38` (300, 0, 401 → `'234.00'`, média `'233.67'`), `:51`, `:58` (200,33 → 201), `:65` (subcategoria) | ✅ |
| PLANO-09 | aceitar, editar ou criar grava categoria e valor | `test_padroes.py:142`, `:151`; `test_api_padroes.py:84`, `:98`, `:107`; FE `padroes.test.tsx:63`, `:75`, `:129`. Ver gap 3 | ✅ |
| PLANO-10 | "Informe um valor entre zero e R$ 9.999.999.999,99." no campo | `test_api_padroes.py:115` (`{'value': [VALOR_FORA]}` para -1 e 10 bi); `test_api_plano_do_mes.py:178`; `test_api_aplicar_e_planejados.py:140`; FE `padroes.test.tsx:88` | ✅ |
| PLANO-11 | média ao lado do padrão salvo, sem mudar o valor | `test_padroes.py:170` (`('500.00', '333.67')` depois de um gasto novo); FE `padroes.test.tsx:121` | ✅ |
| PLANO-12 | recusa vale até a média mudar mais de 20% | `test_padroes.py:197`, `:201` (exatos +20%: segue recusada), `:212` (−20%), `:218` (+25% volta), `:226` (−25% volta); `test_api_padroes.py:137`; FE `padroes.test.tsx:110` | ✅ |
| PLANO-13 | com menos de 3 meses, usa os que existem e exige gasto em todos | `test_padroes.py:113` (2 meses: média `'150.50'`, Lazer com 1 de 2 fora), `:127`. Ver gap 6 | ⚠️ mutante B2 sobreviveu |

### P1: Plano do mês

| AC | Saída definida pela spec | Evidência | Resultado |
| -- | ------------------------ | --------- | --------- |
| PLANO-14 | total, valor de cada parte, previsto por categoria, soma e livre | `test_montar.py:58` (R$ 4.000 nos seis potes: Necessidades `'2200.00'`, Mercado `'400.00'`, livre `'1800.00'`); `test_api_plano_do_mes.py:61`; FE `plano-do-mes.test.tsx:100`, `parte-do-mes.test.tsx:47` | ✅ |
| PLANO-15 | soma do salário efetivado e pendente com `report_date` no mês | `test_total_e_certos.py:32` (`(Decimal('4500.00'), 'salario')`, fora outro mês, outra categoria e outro usuário), `:45` | ✅ |
| PLANO-16 | média do histórico e "Estimativa pela média dos últimos meses" | `test_total_e_certos.py:53` (`(3200, 'estimativa')`), `:62`; FE `plano-do-mes.test.tsx:144` (texto exato) | ✅ |
| PLANO-17 | sem salário nem histórico, pede o valor esperado e usa como total | `test_total_e_certos.py:70`, `:78`, `:87`; `test_montar.py:205`, `:218`; `test_api_plano_do_mes.py:164`; FE `plano-do-mes.test.tsx:152`. Ver gap 7 | ✅ |
| PLANO-18 | fixos primeiro, percentuais sobre o resto | `test_montar.py:188` (Aluguel 1000 fixo; 50% e 50% de 2000 → 1000 e 1000) | ✅ |
| PLANO-19 | max(padrão, certos) + planejados | `test_montar.py:102` (400 vs 450 → `'450.00'`; 400 vs 100 → `'400.00'`), `:116`; `test_ajuste_e_planejados.py:123` (400 + 100 = `'500.00'`) | ✅ |
| PLANO-20 | recorrente, parcela ou pendente, efetivado ou pendente, com `report_date` no mês | `test_total_e_certos.py:123` (avulsa efetivada, outro mês e ajuste de saldo fora), `:143`, `:151`, `:159`. Ver gap 8 | ✅ |
| PLANO-21 | certos com descrição, data e valor por origem | `test_total_e_certos.py:123` (tuplas com `'recurring'`, `'card_or_installment'`, `'pending'`); `test_montar.py:80`; FE `categoria-do-plano.test.tsx:109` | ✅ |
| PLANO-22 | excesso em reais e "O previsto passa desta parte em R$ X. Mova categorias ou reduza previstos.", salvar permitido | `test_montar.py:136` (`excess` `'120.00'`); FE `parte-do-mes.test.tsx:59` (texto exato). Ver gap 1 | ⚠️ mutante F1 sobreviveu |
| PLANO-23 | "Sem parte" com previsto > 0 num grupo próprio, com total, fora do livre | `test_montar.py:149` (`'550.00'`, só Mercado e Pets, livre `'2200.00'`); FE `parte-do-mes.test.tsx:108`. Ver gap 3 | ✅ |
| PLANO-24 | ajuste vale só no mês, sem mudar o padrão | `test_ajuste_e_planejados.py:53` (nov `'380.00'`, dez `'400.00'`, padrão 400), `:65`, `:72`; `test_api_aplicar_e_planejados.py:116`; FE `categoria-do-plano.test.tsx:78`, `:92` | ✅ |
| PLANO-25 | atual e seguinte planejáveis, anteriores só leitura | `test_total_e_certos.py:170`, `:174`, `:178`; `test_montar.py:244`; `test_api_plano_do_mes.py:82`, `:188`; FE `plano-do-mes.test.tsx:167`, `:186`, `categoria-do-plano.test.tsx:156` | ✅ |

### P1: O plano vira as Rotas

| AC | Saída definida pela spec | Evidência | Resultado |
| -- | ------------------------ | --------- | --------- |
| PLANO-26 | Rota de cada categoria com previsto > 0, limite = previsto | `test_aplicar.py:54` (`{'Mercado': Decimal('400.00')}`, nada em dez nem do outro usuário), `:66`; `test_api_aplicar_e_planejados.py:81`; FE `plano-do-mes.test.tsx:206` | ✅ |
| PLANO-27 | Rotas de categorias fora do plano sem mudança | `test_aplicar.py:82` (Lazer manual segue `200.00`; Rota de dezembro intacta). Ver gap 5 | ✅ |
| PLANO-28 | aplicar duas vezes deixa as Rotas iguais, sem repetida | `test_aplicar.py:98` (mesmos pk e limites, uma Rota); `test_api_aplicar_e_planejados.py:92` | ✅ |
| PLANO-29 | editar a Rota muda o previsto do mês | `test_aplicar.py:111` (PATCH `/api/budgets/` para 450 → previsto `'450.00'`, livre `'1750.00'`, padrão intacto) | ✅ |
| PLANO-30 | previsto que vai a zero num plano aplicado exclui a Rota | `test_ajuste_e_planejados.py:81` (ajuste a zero no aplicado), `:152` (planejado excluído leva a zero); `test_aplicar.py:136`, `:145`; `test_api_aplicar_e_planejados.py:209`. Ver gap 5 | ✅ |
| PLANO-31 | travado mostra o recurso que falta; API 403 | `test_api_padroes.py:179`, `test_api_plano_do_mes.py:203`, `test_api_aplicar_e_planejados.py:268` (403 com `bloqueado(recurso)` para os dois recursos); FE `plano-do-mes.test.tsx:219`, `:231` | ✅ |

### P2: Previsto e realizado no mês

| AC | Saída definida pela spec | Evidência | Resultado |
| -- | ------------------------ | --------- | --------- |
| PLANO-32 | realizado = gasto da Rota; desvio % sobre o previsto | `test_realizado.py:54` (400 e 460 → `15.0`), `:61` (`-8.0`), `:68` (igual a `BudgetService.get_budget_usage`), `:78`; FE `categoria-do-plano.test.tsx:141` | ✅ |
| PLANO-33 | parte soma o realizado e calcula o desvio sobre a soma dos previstos | `test_realizado.py:90` (600 e 500 → `-16.67`); FE `parte-do-mes.test.tsx:74` | ✅ |
| PLANO-34 | parte com previsto zero: realizado sem percentual | `test_realizado.py:103` (parte e categoria com `deviation` nulo); FE `parte-do-mes.test.tsx:82`. Ver gap 2 | ⚠️ mutante F2 sobreviveu |

### P2: Gastos planejados do mês

| AC | Saída definida pela spec | Evidência | Resultado |
| -- | ------------------------ | --------- | --------- |
| PLANO-35 | soma ao previsto da categoria só naquele mês | `test_ajuste_e_planejados.py:94` (nov `'100.00'`, dez `'0.00'`), `:104`, `:112`; `test_api_aplicar_e_planejados.py:169`; FE `gasto-planejado.test.tsx:63`. Ver gap 3 | ✅ |
| PLANO-36 | sem descrição, sem categoria ou valor ≤ 0: recusa no campo | `test_api_aplicar_e_planejados.py:181` (`{campo: [mensagem]}` para os cinco casos); FE `gasto-planejado.test.tsx:84`, `:96`, `:110` | ✅ |
| PLANO-37 | excluir tira do previsto e, aplicado, atualiza a Rota | `test_ajuste_e_planejados.py:123`, `:132`, `:140`; `test_api_aplicar_e_planejados.py:199`, `:209`; FE `gasto-planejado.test.tsx:126` | ✅ |

**Status**: 37 de 37 ACs com evidência; 3 com mutante sobrevivente (PLANO-13, PLANO-22, PLANO-34); um defeito de interface fora das asserções (gap 3).

### Edge Cases

- [x] Categoria desativada ou excluída sai do mapa, dos padrões e dos planos: `test_planejamento_modelos.py:68` (exclusão apaga padrão, mapa, ajuste e planejado), `test_montar.py:171` (desativada fora do plano), `test_padroes.py:103`.
- [x] Subcategoria conta na principal: `test_padroes.py:65`, `test_realizado.py:68` (Feira em Mercado), `test_total_e_certos.py:123` (Aluguel em Casa).
- [x] Sem plano de divisão: "Salve um plano de divisão para planejar as partes." com atalho: FE `plano-do-mes.test.tsx:111`, `:120`, `:129`; `test_montar.py:233`; `test_api_aplicar_e_planejados.py:102`.
- [x] Salário novo depois de aplicar muda total e partes, não previstos nem Rotas: `test_aplicar.py:171`.
- [x] "Nenhum padrão no histórico. Crie um padrão para cada categoria que você quer acompanhar.": FE `padroes.test.tsx:154`.
- [x] Ajuste de saldo fora dos padrões, certos e realizado: `test_padroes.py:77`, `test_total_e_certos.py:45`, `:123`, `test_realizado.py:78`.
- [x] Mês fora do atual e do seguinte: 400 "Só o mês atual e o seguinte podem ser planejados.": `test_api_plano_do_mes.py:188`, `test_api_aplicar_e_planejados.py:238` (previsto, aplicar, incluir e excluir planejado).
- [x] Objeto de outro usuário responde como inexistente: `test_api_padroes.py:151` (404), `test_api_plano_do_mes.py:134`, `:147` (400 "Parte/Categoria não encontrada."), `test_api_aplicar_e_planejados.py:151`, `:221` (404), `test_ids_das_partes.py:99`.

### Discrimination Sensor

Scratch isolado: backend copiado para `/tmp/sensor` no container (sem `venv` e `.git`), banco de teste do test runner; frontend num `git worktree` temporário no scratchpad com junção de `node_modules`. `git status --porcelain` dos dois repositórios igual antes e depois (backend vazio; frontend só `?? AGENTS.md`).

| # | File:line | Mutação | Resultado |
| - | --------- | ------- | --------- |
| B1 | `salario/padroes.py:90` | arredondamento `ROUND_CEILING` → `ROUND_HALF_UP` (PLANO-08) | ✅ Morto: `test_padroes.py:58` (200,33 → `'201.00'`). A primeira tentativa usou a constante sem importar e caiu por `NameError`; foi descartada e refeita com `rounding='ROUND_HALF_UP'` |
| B2 | `salario/padroes.py:103` | mínimo de meses sempre 2, sem cair para a quantidade de meses do histórico (PLANO-13) | ❌ Sobreviveu (308 de 308 passam): nenhum teste com 1 mês de histórico |
| B3 | `salario/planejamento.py:247` | `max(padrão, certos) + planejados` → `max(padrão, certos + planejados)` (PLANO-19) | ✅ Morto: `test_ajuste_e_planejados.py:123`, `:140` |
| B4 | `salario/planejamento.py:380` | aplicar sem excluir a Rota que foi a zero no plano aplicado (PLANO-30) | ✅ Morto: `test_aplicar.py:136` |
| B5 | `salario/padroes.py:95` | variação da recusa sem `abs`: queda de mais de 20% não volta a sugerir (PLANO-12) | ✅ Morto: `test_padroes.py:226` |
| F1 | `src/components/salario/ParteDoMes.tsx:86` | aviso de excesso com `>= 0`: aparece com excesso de R$ 0,00 (PLANO-22) | ❌ Sobreviveu (169 de 169 passam) |
| F2 | `src/components/salario/CategoriaDoPlano.tsx:161` | desvio da categoria mostrado também quando `deviation` é nulo e há realizado (PLANO-34) | ❌ Sobreviveu (169 de 169 passam) |
| F3 | `src/components/salario/PlanoDoMes.tsx:177` | navegação libera até dois meses à frente (PLANO-25) | ✅ Morto: `plano-do-mes.test.tsx:167` |

**Sensor depth**: leve (8 mutações)
**Resultado do sensor**: 5 de 8 mortos; sobreviveram B2, F1 e F2 - FAIL ❌

### Code Quality

| Principle | Status |
| --------- | ------ |
| Minimum code / surgical changes | ✅ |
| No scope creep | ✅ |
| Matches patterns (serviços em `salario/`, `OwnedPrimaryKeyRelatedField`, `ParametrosConhecidosMixin`, logs só com ids) | ✅ |
| Spec-anchored outcome check (asserted values match spec) | ✅ no backend; ⚠️ no frontend, fixtures fora do contrato (gap 4) |
| Per-layer coverage (domínio 1:1; rotas com caminho feliz, borda e erro) | ✅ |
| Every test maps to a spec requirement | ✅ |
| Documented guidelines followed: `.specs/STATE.md` (AD-010, AD-019, AD-022, AD-041, AD-056, AD-058, AD-059) | ⚠️ AD-058 promete um aviso que não existe (gap 5) |

### Gaps ranqueados

1. **Major - mutante F1 sobrevivente (PLANO-22).** `ParteDoMes.tsx:86` decide o aviso por `excess > 0`, mas o teste `parte-do-mes.test.tsx:47` usa `excess: null` (fixture em `parte-do-mes.test.tsx:31`), enquanto o backend devolve `'0.00'` quando não há excesso (`salario/planejamento.py:339`). Com `>= 0`, toda parte sem excesso mostraria "O previsto passa desta parte em R$ 0,00." e nenhum teste quebra. Correção: fixture com `excess: "0.00"` e um teste "parte sem excesso não mostra o aviso" com o valor que a API devolve.
2. **Major - mutante F2 sobrevivente (PLANO-34).** Nenhum teste do frontend renderiza uma categoria com realizado e `deviation: null`; `parte-do-mes.test.tsx:82` usa `categories: []`. Correção: em `categoria-do-plano.test.tsx`, categoria com `forecast: "0.00"`, `spent: "80.00"`, `deviation: null` mostra "Realizado" e nenhum "Desvio de".
3. **Major - categorias "Sem parte" sem previsto somem da interface (PLANO-04, PLANO-09, PLANO-35).** O backend só manda em `unassigned.categories` as com previsto > 0 (`salario/planejamento.py:343`), e o `PlanoDoMes.tsx:174` monta a lista de categorias do painel de padrões e do formulário de gasto planejado a partir do plano. Uma categoria sem classe correspondente e sem padrão (ex.: Presentes no 50/30/20) não aparece para criar padrão, para incluir gasto planejado nem para ganhar uma parte; o botão "Mostrar as categorias sem previsto" (`ParteDoMes.tsx:147`) nunca recebe dados reais. Correção: o backend manda todas as "Sem parte" em `unassigned.categories` e soma no total só as com previsto (ou um campo à parte para elas), ou a interface busca as categorias de despesa pelo serviço de categorias; teste de API e de tela com uma categoria "Sem parte" e previsto zero.
4. **Minor - fixtures do frontend fora do contrato da API.** Além do gap 1, `parte-do-mes.test.tsx:97` alimenta "Viagem" com previsto zero em `unassigned`, o que o backend não envia hoje. Correção: alinhar as fixtures ao que `montar` devolve (ou o contrato ao gap 3) e manter um teste de contrato entre `src/types/salario.ts` e `planejamento.montar`.
5. **Minor - AD-058 promete um aviso que não existe.** O trade-off da AD-058 diz que "a interface avisa quando os certos passam do previsto"; a spec não exige isso em nenhuma AC, e o teste `test_aplicar.py:125` confirma que, aplicado, um certo de R$ 600 deixa o previsto em R$ 400. Sem o aviso, PLANO-19 (os certos são o piso) deixa de valer em silêncio depois de aplicar. Correção: implementar o aviso na `CategoriaDoPlano` quando `certain_total > forecast` (com teste) ou corrigir o texto da AD-058. Relacionado: com a Rota editada para zero na tela de Rotas, a Rota com limite zero fica até a próxima aplicação (`test_aplicar.py:136`); a spec fala em excluir quando o previsto vai a zero, e o caminho pela tela de Rotas não exclui na hora.
6. **Major - mutante B2 sobrevivente (PLANO-13).** `test_padroes.py:113` usa 2 meses, valor em que o mínimo fixo (2) e o mínimo pela quantidade coincidem. O mutante B2 (mínimo fixo em 2) sobreviveu: com 1 mês completo de histórico, uma categoria com gasto nesse mês deveria ser sugerida e não é. Correção: teste com a primeira transação em outubro (1 mês na janela) que sugere a categoria com gasto em outubro.
7. **Spec-precision - "sem histórico" (PLANO-17).** A implementação trata como "sem histórico" a média de salário zero (`salario/planejamento.py:171`), inclusive com despesas no histórico (`test_total_e_certos.py:78`). Coerente com SALARIO-53, mas a spec não define; registrar na spec.
8. **Spec-precision - compra no cartão avulsa (PLANO-20).** O Problem Statement lista "compras no cartão" entre os certos; a PLANO-20 exige recorrente, parcela ou pendente. A implementação deixa fora a compra avulsa efetivada (`salario/planejamento.py:196`); como as compras ficam pendentes até a fatura ser paga (`accounts/faturas.py:248`), a compra avulsa conta até o pagamento e sai depois, o que muda o previsto de um mês passado. Registrar a regra na spec.
9. **Spec-precision - decisões de API não escritas na spec.** Aplicar sem plano de divisão responde 400 com `detail` (`test_api_aplicar_e_planejados.py:102`); `DELETE` de padrão inexistente responde 200; as escritas devolvem o plano do mês em vez de 204. São coerentes com o resto da API, mas só estão no código; registrar no design.

### Interpretações dos autores avaliadas

- **PLANO-30/27 (Rota que vai a zero):** aceita. No rascunho só a categoria com ajuste zero perde a Rota, o que protege as Rotas manuais (PLANO-27); no aplicado, a Rota é o previsto (AD-058), então limite zero exclui na reaplicação. A Rota manual de categoria sem previsto vira previsto depois de aplicar e aparece em "Sem parte"; isso decorre da AD-058 e não contraria a PLANO-27, porque a Rota não muda. Ver a ressalva da tela de Rotas no gap 5.
- **PLANO-20/21 (cartão):** aceita como leitura literal da PLANO-20, com a imprecisão do gap 8.
- **PLANO-17 ("sem histórico" = média zero):** aceita, com o gap 7.
- **API (400 sem plano, DELETE 200, escritas devolvem o plano):** aceitas, com o gap 9.
- **Aviso de certos acima do previsto (AD-058):** a spec não exige; o desencontro é entre a AD-058 e o código (gap 5).

### Requirement Traceability Update

| Requirement | Previous Status | New Status |
| ----------- | --------------- | ---------- |
| PLANO-01 a PLANO-03, PLANO-05 a PLANO-08, PLANO-10 a PLANO-12, PLANO-14 a PLANO-21, PLANO-24 a PLANO-33, PLANO-36, PLANO-37 | Implementing | ✅ Verified |
| PLANO-13, PLANO-22, PLANO-34 | Implementing | ❌ Needs Fix (mutantes B2, F1, F2) |
| PLANO-04, PLANO-09, PLANO-35 | Implementing | ❌ Needs Fix (gap 3) |

### Summary

**Overall**: ❌ Not Ready

**Spec-anchored check**: 37 de 37 ACs com evidência e valores da spec; 3 lacunas de precisão da spec (gaps 7, 8, 9).
**Sensor**: 5 de 8 mortos; sobreviveram B2, F1 e F2
**Gate**: backend 308 OK; frontend 169 OK.

**Next steps**: corrigir os gaps 1, 2, 3 e 6 (testes do frontend, lista de categorias "Sem parte" e teste de 1 mês de histórico), decidir o gap 5 e reverificar.
