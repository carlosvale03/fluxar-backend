# Plano do mês intuitivo Tasks

## Execution Protocol (MANDATORY -- do not skip)

Implement these tasks with the `tlc-spec-driven` skill: **activate it by name and follow its Execute flow and Critical Rules.** Do not search for skill files by filesystem path. The skill is the source of truth for the full flow (per-task cycle, sub-agent delegation, adequacy review, Verifier, discrimination sensor).

**If the skill cannot be activated, STOP and tell the user - do not proceed without it.**

---

**Design**: `.specs/features/plano-do-mes-intuitivo/design.md`
**Status**: Approved

**Branches**: commits `tipo: descrição`, sem co-autoria e sem push.

- **Backend**: `feat/plano-do-mes-intuitivo`, criada a partir de `docs/spec-plano-do-mes-intuitivo`, que leva a spec, o design e estas tarefas.
- **Frontend**: `feat/plano-do-mes-intuitivo`, criada a partir da `feat/planejamento-das-partes` do frontend.

As duas dependem do `planejamento-das-partes`, que ainda não está na `development`.

---

## Test Coverage Matrix

> Generated from codebase, project guidelines, and spec - confirm before Execute. Guidelines found: AD-033 (backend: `TestCase`/`APITestCase` em `tests/<feature>/`, Postgres 15), AD-034 (frontend: Vitest, Testing Library e jsdom em `tests/<feature>/`, API simulada), `.github/workflows/ci-backend.yml` e `ci-frontend.yml`, e o `tasks.md` do `planejamento-das-partes` como piso de estilo.

| Code Layer | Required Test Type | Coverage Expectation | Location Pattern | Run Command |
| ---------- | ------------------ | -------------------- | ---------------- | ----------- |
| Modelos e migrações (backend) | integration | Unicidade do `OneToOne`, cascatas usadas pela spec (PMES-09), limpeza dos dados (AD-050), `created_at` nulo nas categorias antigas | `tests/salario/test_*_modelos.py` | `docker compose exec -T backend python manage.py test tests.salario --noinput` |
| Serviços (`entradas.py`, `planejamento.py`, `padroes.py`, `referencias.py`) | integration | Cada AC 1:1 com valores exatos; cada Edge Case da spec; datas pelo patch de `timezone.now` (AD-008) | `tests/salario/test_*.py` | `docker compose exec -T backend python manage.py test tests.salario --noinput` |
| Rotas da API (`views.py`, `urls.py`, `serializers.py`) | integration | Toda rota nova: caminho feliz, validação com status e mensagem exatos, isolamento (AD-010), travas, mês passado | `tests/salario/test_api_*.py` | `docker compose exec -T backend python manage.py test tests.salario --noinput` |
| Serviços e tipos (frontend) | none | build gate (`tsc`); o comportamento é coberto pelos testes dos componentes que os usam | - | build gate only |
| Componentes da Partilha (frontend) | unit (frontend) | Cada comportamento de interface da spec com a API simulada: textos exatos, estados vazio, sugerido, só leitura, travado e erro, teclado no PMES-24 | `fluxar-frontend/tests/salario/*.test.tsx` | `npx vitest run tests/salario` |

## Gate Check Commands

> Generated from codebase - confirm before Execute. Comandos do backend rodam em `fluxar-backend`, com o container `backend` no ar; os do frontend, em `fluxar-frontend`. O lint do frontend tem erros antigos: o gate confere que não aparecem erros novos.

| Gate Level | When to Use | Command |
| ---------- | ----------- | ------- |
| Quick | Tarefas de backend | `docker compose exec -T backend python manage.py test tests.salario --noinput` |
| Full | Tarefas que mexem em `transactions` ou nas referências | `docker compose exec -T backend python manage.py test --noinput` |
| Build | Fim das fases de backend | `docker compose exec -T backend sh -c "python -m compileall -q -x venv . && python manage.py makemigrations --check --dry-run && python manage.py test --noinput"` |
| Quick (frontend) | Tarefas de frontend | `npx vitest run tests/salario` |
| Build (frontend) | Fim das fases de frontend | `npx tsc --noEmit -p . --incremental false && npm test`, `npm run lint` sem erros novos e `npm run build` |

---

## Execution Plan

Phases are ordered and run sequentially - each phase completes before the next begins, and tasks within a phase execute in order.

### Phase 1: Entradas do mês no backend

```
T1 → T3 → T4
T2
```

### Phase 2: Mapa, previsto e referências

```
T5 → T6
T7 → T6
T8
```

### Phase 3: Rotas da API

```
T9
T10
```

### Phase 4: Blocos da interface

```
T11 → T12
T11 → T13
T11 → T14 → T15
T11 → T16
T14 → T16
```

### Phase 5: Potes e container

```
T17 → T20
T18 → T20
T19 → T20
T25 → T20
T26 → T20
```

### Phase 6: Assistente e Partilha

```
T21 → T24
T22 → T24
T23 → T24
```

---

## Task Breakdown

### Phase 1: Entradas do mês no backend

### T1: Criar os modelos e campos das entradas e do assistente

**What**: Criar `EntradaDoMes` (`OneToOne` na transação) e os campos `PlanoDoMes.entradas_confirmadas_em`, `GestaoDoSalario.assistente_concluido_em` e `CategoriaNaParte.gravada_em`, com a migração e a inclusão em `MODELOS_DO_USUARIO`.
**Where**: `salario/models.py`
**Depends on**: None
**Reuses**: padrão de `PlanoDoMes` e `GastoPlanejado`; lista de limpeza da AD-050
**Requirement**: PMES-03, PMES-04, PMES-09

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Migração gerada; `makemigrations --check` limpo
- [x] Testes cobrem quatro comportamentos:
  - a mesma transação não entra em dois `PlanoDoMes`;
  - excluir a transação apaga a `EntradaDoMes`;
  - excluir o `PlanoDoMes` apaga as entradas sem tocar nas transações;
  - a limpeza dos dados apaga as entradas.
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: cria as entradas do mês e os campos do assistente do plano`

---

### T2: Guardar a data de criação das categorias

**What**: Adicionar `Category.created_at`, nulo nas categorias existentes e preenchido ao criar, com a migração em duas operações.
**Where**: `transactions/models.py`
**Depends on**: None
**Reuses**: padrão de `created_at` da `Transaction`
**Requirement**: PMES-23

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Migração gerada; uma categoria existente antes da migração fica com `created_at` nulo e uma nova recebe a data
- [x] Gate check passes: `docker compose exec -T backend python manage.py test --noinput`

**Dispensada na execução**: `Category.created_at` já existe desde a `0001_initial` de `transactions`, com `auto_now_add`, e toda categoria tem a data. A marca "Nova" (PMES-23) compara essa data com o primeiro `gravada_em` do mapa; as linhas existentes do mapa recebem a data da migração da T1, então nenhuma categoria antiga aparece como nova. Nenhuma migração nem código foi preciso.

**Tests**: integration
**Gate**: full
**Commit**: `feat: guarda a data de criação das categorias`

---

### T3: Criar as regras das entradas do mês

**What**: Criar `salario/entradas.py` com `janela`, `elegiveis`, `escolhidas`, `sugeridas`, `confirmar`, `total` e `listagem`, conforme o design.
**Where**: `salario/entradas.py`
**Depends on**: T1
**Reuses**: `plano.categorias_de_salario`, `regras.limites_do_mes`, `_plano_do_mes_travado`
**Requirement**: PMES-01, PMES-03, PMES-04, PMES-05, PMES-06, PMES-07, PMES-09, PMES-10, PMES-12

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes 1:1 com os ACs, com valores exatos:
  - **Janela:** do dia 1 do mês anterior ao fim do mês; receitas pendentes entram; ajustes de saldo e despesas ficam fora.
  - **Primeira sugestão:** pega as receitas de 30/10 e deixa de fora a de 06/10.
  - **Sugestão pelo mês anterior:** mesma categoria e mesma conta, até 10 dias de diferença; com duas candidatas, fica a mais próxima; no dia 31, usa o último dia do mês.
  - **Uso em outro mês:** a entrada já usada não é sugerida, e confirmar com ela recusa com "Esta entrada já conta em outubro de 2026.".
  - **Fora da janela:** recusa com "A entrada não está na janela do mês.".
  - **Escolha vazia:** confirmar sem nenhuma entrada apaga a escolha.
  - **Total:** soma os valores atuais (editar a transação muda o total; excluir tira); o valor esperado só vale sem entradas.
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: escolhe as entradas que formam o salário do mês`

---

### T4: Usar as entradas no total do plano do mês

**What**: `total_do_mes` delega para `entradas.total`; `montar` ganha `total_origin` (`entradas`, `sugestao`, `informado`), `incomes`, `incomes_confirmed`, `salary_average` e `expected_ignored`.
**Where**: `salario/planejamento.py`
**Depends on**: T3
**Reuses**: `referencias.historico` para a média
**Requirement**: PMES-07, PMES-08, PMES-11, PMES-12, PMES-13

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes do corpo, um para cada situação:
  - entradas confirmadas: origem `entradas` com as entradas listadas;
  - só sugestão: origem `sugestao`;
  - sem entradas e com valor esperado: origem `informado`;
  - sem nada: total nulo;
  - a média vem em `salary_average` e nunca vira o total;
  - `expected_ignored` é verdadeiro com valor esperado e entradas.
- [x] Os testes de `test_total_e_certos.py` que cobriam PLANO-15 e PLANO-16 passam a cobrir a regra nova, com o motivo no commit; nenhum outro teste é removido
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: usa as entradas escolhidas no total do plano do mês`

---

### Phase 2: Mapa, padrões e referências

### T5: Separar categorias a distribuir e fora dos potes

**What**: Mudanças no mapa de categorias:
- `mapa` devolve pote, `FORA` ou `None`;
- novas `sugestoes_de_parte` e `aceitar_sugestoes`;
- `mover` com `part` nulo grava "Fora dos potes";
- `montar` traz `to_distribute` com `suggested_part` e `is_new`, e `unassigned` só com as categorias "Fora dos potes".
**Where**: `salario/planejamento.py`
**Depends on**: None
**Reuses**: `sugestao_inicial`, `mapa_de_classes`
**Requirement**: PMES-15, PMES-16, PMES-17, PMES-18, PMES-20, PMES-23, PMES-32

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes:
  - categoria sem linha fica fora do previsto de todos os potes e aparece em `to_distribute` com "Necessidades" como sugestão (Casa, classe Essencial);
  - `aceitar_sugestoes` grava só as que têm sugestão;
  - a linha com parte nula vai para `unassigned` e não para `to_distribute`;
  - `is_new` é verdadeiro só para categoria criada depois do primeiro `gravada_em`;
  - trocar o modelo devolve as categorias para `to_distribute`;
  - aplicar o plano continua gravando a Rota das categorias a distribuir com previsto.
- [x] Os testes de `test_mapa.py` e `test_montar.py` que tratavam a sugestão como mapa passam a cobrir a regra nova (AD-061), com o motivo no commit
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: separa as categorias a distribuir das que ficam fora dos potes`

---

### T6: Completar o corpo do plano para a nova tela

**What**: Em `planejamento.py`:
- o previsto do rascunho passa a usar `padroes.medias` no lugar do padrão salvo;
- cada categoria ganha `average`, `average_months`, `forecast_origin`, `last_month`, `category_icon` e `category_color`, e perde `pattern`;
- o corpo ganha `apply_preview` e `first_time`;
- `concluir_assistente`.
**Where**: `salario/planejamento.py`
**Depends on**: T5, T7
**Reuses**: `padroes.medias`, `ajustar`, `budgets.Budget`
**Requirement**: PMES-36, PMES-37, PMES-38, PMES-39, PMES-40, PMES-44, PMES-48, PMES-53

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - com gastos de R$ 300, R$ 0 e R$ 401 em agosto, setembro e outubro, o previsto de novembro é R$ 234 e `forecast_origin` é `media`;
  - certos maiores que a média dão `certos`; ajuste do mês dá `ajuste`; gasto em 1 dos 3 meses dá `sem_media` e previsto zero;
  - dezembro recalcula pela janela dele, sem herdar o ajuste de novembro;
  - `last_month` traz o limite da Rota de outubro quando ela existe e é diferente do previsto, e vem nulo sem Rota ou com o mesmo valor;
  - `ajustar` com o valor do `last_month` grava só no mês planejado;
  - `apply_preview` conta 2 a criar e 1 a atualizar num cenário com uma Rota existente;
  - `first_time` é verdadeiro sem assistente concluído, sem entradas confirmadas e sem mapa, e falso depois de qualquer um dos três;
  - `category_icon` e `category_color` vêm da categoria.
- [ ] Testes antigos que liam `pattern` ou o padrão salvo passam a cobrir a média, com o motivo no commit (AD-063); nenhum outro teste é removido
- [ ] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: recalcula o previsto pela média do mês e oferece o valor do mês passado`

---

### T7: Trocar os padrões salvos pela média do mês

**What**: Reescrever `salario/padroes.py` só de leitura (`janela`, `medias`, `consulta`) e tirar `PadraoDeGasto` e `SugestaoRecusada` do `salario/models.py`, com a migração que apaga as tabelas e a saída deles do `MODELOS_DO_USUARIO`.
**Where**: `salario/padroes.py`
**Depends on**: None
**Reuses**: `regras.despesas`, `referencias.meses_do_historico`, `regras.mes_atual`
**Requirement**: PMES-35, PMES-54, PMES-55

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - a janela de novembro e de dezembro planejados em novembro é agosto a outubro;
  - média com subcategorias somadas, mês sem gasto contando zero, arredondada para cima no real inteiro;
  - gasto em 2 dos 3 meses dá média, em 1 dá zero;
  - com menos de 3 meses de histórico, exige gasto em todos;
  - `consulta` traz a média, os 3 meses com o gasto e o pote;
  - as tabelas antigas não existem depois da migração.
- [ ] `test_padroes.py` passa a cobrir a média; os testes de gravar, recusar e sugerir padrão saem junto com o código, com o motivo no commit (AD-063, PMES-55)
- [ ] `makemigrations --check` limpo
- [ ] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `refactor: troca os padrões salvos pela média recalculada a cada mês`

---

### T8: Informar o salário do mês nas referências

**What**: `referencias(usuario)` ganha `month_salary` com ano, mês e total quando o mês atual tem entradas confirmadas; senão, nulo.
**Where**: `salario/referencias.py`
**Depends on**: None
**Reuses**: `entradas.total`
**Requirement**: PMES-50, PMES-51

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes:
  - com as entradas de novembro confirmadas em R$ 4.437,00, `month_salary` traz `amount` "4437.00";
  - só com sugestão, vem nulo.
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: informa o salário do mês nas referências da Partilha`

---

### Phase 3: Rotas da API

### T9: Criar as rotas das entradas do mês

**What**: `GET` e `PUT /salary/month-plan/incomes/`, com o serializer das transações do próprio usuário e as travas.
**Where**: `salario/views.py`
**Depends on**: None
**Reuses**: `ParametrosConhecidosMixin`, `OwnedPrimaryKeyRelatedField`, `RecursoLiberado`
**Requirement**: PMES-01, PMES-03, PMES-04, PMES-14

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes de API:
  - o `GET` lista a janela com `selected`, `suggested` e `used_in`;
  - o `PUT` responde 200 com o plano;
  - entrada de outro mês responde 400 com a mensagem exata;
  - transação de outro usuário responde 400 como inexistente;
  - mês passado responde 400 com "Só o mês atual e o seguinte podem ser planejados.";
  - recurso travado responde 403;
  - parâmetro desconhecido responde 400.
- [ ] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: cria as rotas das entradas do mês`

---

### T10: Ajustar as rotas de padrões, sugestões e assistente

**What**: Mudanças nas rotas:
- criar `POST /salary/category-parts/accept-suggestions/` e `POST /salary/month-plan/wizard/`;
- `GET /salary/spending-patterns/` passa a devolver a consulta das médias, com `year` e `month`;
- tirar as rotas de gravar, excluir e recusar padrão;
- corrigir as docstrings antigas de `salario/plano.py:81` e `salario/views.py:288`.
**Where**: `salario/views.py`
**Depends on**: None
**Reuses**: views do `planejamento-das-partes`
**Requirement**: PMES-18, PMES-44, PMES-54, PMES-55

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes de API:
  - aceitar sugestões e concluir o assistente respondem 200 com o corpo do design, e chamar de novo não muda nada;
  - `GET /salary/spending-patterns/?year=2026&month=11` traz as médias, os meses e o pote;
  - `PUT`, `DELETE` e `dismiss` de padrão respondem 404;
  - recurso travado responde 403;
  - sem autenticação responde 401.
- [ ] `test_api_padroes.py` passa a cobrir a consulta, com o motivo no commit
- [ ] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`
- [ ] Build gate do backend no fim da fase

**Tests**: integration
**Gate**: build
**Commit**: `feat: ajusta as rotas de padrões, sugestões de pote e assistente do plano`

---

### Phase 4: Blocos da interface

### T11: Atualizar os tipos e serviços do plano do mês

**What**: Tipos do corpo novo do plano e as chamadas novas em `salarioService`, e saem as chamadas de gravar, excluir e recusar padrão:
- **Plano:** `incomes`, `to_distribute`, `average`, `average_months`, `forecast_origin`, `last_month`, `category_icon`, `category_color`, `apply_preview` e `first_time`.
- **Referências:** `month_salary`.
- **Padrões:** a consulta.
**Where**: `src/services/salario.ts`
**Depends on**: None
**Reuses**: `apiClient`, tipos em `src/types/salario.ts`
**Requirement**: PMES-01, PMES-03, PMES-18, PMES-44, PMES-54

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] `npx tsc --noEmit -p . --incremental false` sem erros
- [ ] Fixtures de `tests/salario/dados.ts` atualizadas para o corpo novo, com a suíte existente passando

**Tests**: none
**Gate**: quick (frontend)
**Commit**: `feat: tipa o corpo novo do plano do mês e as chamadas da API`

---

### T12: Criar a lista de entradas do mês

**What**: `EntradasDoMes.tsx`, um `Sheet` com:
- as entradas em `Checkbox` e a soma ao vivo;
- "Conta em {mês de ano}" desabilitado;
- "Confirmar entradas";
- só leitura em mês passado.
**Where**: `src/components/salario/EntradasDoMes.tsx`
**Depends on**: T11
**Reuses**: `Sheet`, `Checkbox`, `dinheiro.ts`, `erros.ts`
**Requirement**: PMES-01, PMES-02, PMES-03, PMES-04, PMES-14

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - lista em ordem de data decrescente com data, descrição, conta, categoria e valor;
  - marcar e desmarcar muda a soma na hora;
  - confirmar envia os ids marcados;
  - a entrada de outro mês aparece desabilitada com "Conta em outubro de 2026";
  - o 400 da corrida aparece no Sonner e a lista é relida;
  - mês passado sem caixas habilitadas.
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: mostra a lista para escolher as entradas do mês`

---

### T13: Criar o bloco do total do mês

**What**: `TotalDoMes.tsx` mostra:
- o total, as entradas que o formam e o aviso "Sugestão: confirme as entradas";
- a dica "Média dos últimos meses: R$ X";
- o estado vazio com "Escolher entradas" e "Ainda não recebi: informar valor esperado";
- o aviso de valor esperado ignorado.
**Where**: `src/components/salario/TotalDoMes.tsx`
**Depends on**: T11
**Reuses**: `MoneyInput`, `formatarMoeda`
**Requirement**: PMES-07, PMES-08, PMES-11, PMES-12, PMES-13

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes, um para cada origem:
  - **`sugestao`:** R$ 4.437,00 com o aviso;
  - **`entradas`:** a lista de entradas;
  - **`informado`:** o valor;
  - **total nulo:** "Escolha as entradas que pagam novembro.".

  Mais dois:
  - a dica da média aparece e o total não é a média;
  - "O valor esperado deixou de contar porque o mês já tem entradas." aparece com `expected_ignored`.
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: mostra o total do mês com as entradas que o formam`

---

### T14: Criar a escolha do pote

**What**: `EscolhaDoPote.tsx`, um `Popover` com:
- os potes na ordem e "Fora dos potes", com o atual marcado;
- teclado (setas, Enter, Esc) e rótulos para leitor de tela;
- gravação pelo `PUT /salary/category-parts/` e o toast "Salvo para os próximos meses.".
**Where**: `src/components/salario/EscolhaDoPote.tsx`
**Depends on**: T11
**Reuses**: `Popover`, `Button`, `tratarErro`
**Requirement**: PMES-19, PMES-20, PMES-24

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - abre com os potes na ordem e o atual marcado;
  - clicar em Diversão envia `{category, part}`;
  - "Fora dos potes" envia `part: null`;
  - o toast aparece;
  - escolher pelo teclado com setas e Enter funciona;
  - o erro mantém o pote anterior marcado.
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: escolhe o pote da categoria numa lista`

---

### T15: Criar o grupo A distribuir

**What**: `ADistribuir.tsx` com:
- "A distribuir (N)", as categorias com previsto primeiro e "Mais N sem previsto" recolhidas;
- "Sugerido: {pote}" com "Aceitar", "Sem sugestão" e "Nova";
- o botão "Aceitar sugestões".
**Where**: `src/components/salario/ADistribuir.tsx`
**Depends on**: T14
**Reuses**: `EscolhaDoPote`, `Badge`
**Requirement**: PMES-16, PMES-17, PMES-18, PMES-23

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - título com a quantidade;
  - ordem com previsto primeiro;
  - "Sugerido: Necessidades" e "Aceitar" gravam o pote;
  - "Sem sugestão" sem botão de aceitar;
  - marca "Nova";
  - "Aceitar sugestões" chama a rota e relê o plano;
  - clicar no nome abre a `EscolhaDoPote`;
  - sem categorias, o grupo não aparece.
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: mostra as categorias a distribuir com as sugestões de pote`

---

### T16: Reescrever a linha da categoria no plano

**What**: `CategoriaDoPlano.tsx` com:
- o quadrado da categoria (ícone e cor; sem eles, cor neutra e inicial) e o nome em 15px e peso 600;
- a origem do previsto embaixo do nome;
- o botão "Usar R$ X de {mês}", o previsto editável e "Mudar de pote";
- realizado e desvio só com gasto;
- o nome abre os certos e os planejados.
**Where**: `src/components/salario/CategoriaDoPlano.tsx`
**Depends on**: T11, T14
**Reuses**: `MoneyInput`, `EscolhaDoPote`, regras atuais do ajuste e do aviso de certos acima do previsto; seção 7.1 e "Quadrado de categoria" do `DESIGN.md`
**Requirement**: PMES-28, PMES-29, PMES-33, PMES-38, PMES-39, PMES-53, PMES-59

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - o quadrado usa a cor e o ícone da categoria, e a inicial sem ícone;
  - cada origem mostra o texto exato ("Média de ago a out", "Certos do mês", "Ajustado neste mês", "Sem média: gasto em menos de 2 dos 3 meses");
  - "Usar R$ 250,00 de outubro" aparece com `last_month` e chama o ajuste com 250.00, e não aparece sem ele;
  - sem gasto, a linha não tem "Realizado", "Desvio" nem barra;
  - com gasto, mostra realizado e "Desvio de 15%";
  - "Mudar de pote" abre a escolha;
  - os certos por origem e o aviso de certos acima do previsto continuam;
  - mês passado sem campos editáveis.
- [ ] `categoria-do-plano.test.tsx` atualizado para o layout novo, sem perder os casos de PLANO-21, PLANO-24 e PLANO-32
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: destaca a categoria no plano com ícone, cor e origem do previsto`

---

### Phase 5: Potes e container

### T17: Criar o pote do mês

**What**: `PoteDoMes.tsx`, que substitui `ParteDoMes.tsx`, um cartão com:
- o pote (medição): borda e líquido na cor do pote no "Seu plano", nível do previsto sobre o valor limitado a 100%, onda no topo e cor de alerta acima do valor;
- nome, regra, barra do previsto, valor e livre, ou "Passa R$ X";
- barra de realizado só com gasto;
- abre e fecha, e vem aberto com excesso;
- "Nenhuma categoria neste pote." com "Adicionar categorias".

A medição segue o `DESIGN.md`.
**Where**: `src/components/salario/PoteDoMes.tsx`
**Depends on**: None
**Reuses**: `CategoriaDoPlano`, `EscolhaDoPote`, `corDaParte`, `BarraDeRota`
**Requirement**: PMES-21, PMES-25, PMES-26, PMES-27, PMES-30, PMES-31, PMES-34, PMES-60

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - cartão com valor, previsto e livre;
  - o nível do pote tem a altura da razão previsto sobre valor e a cor do pote;
  - Diversão com previsto de R$ 633,90 e valor de R$ 470,36 vem aberta com "Passa R$ 163,54" e o nível em cor de alerta;
  - clicar abre e fecha;
  - sem gasto, nada de realizado;
  - pote vazio com "Adicionar categorias" move a categoria escolhida;
  - o aviso de excesso não usa borda lateral.
- [ ] `parte-do-mes.test.tsx` substituído por `pote-do-mes.test.tsx`, mantendo os casos de PLANO-14, PLANO-22 e PLANO-33 adaptados
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: mostra cada pote do mês com o nível do previsto`

---

### T18: Criar o grupo fora dos potes

**What**: `ForaDosPotes.tsx`, um grupo recolhido depois dos potes, com o total e as categorias "Fora dos potes" com previsto.
**Where**: `src/components/salario/ForaDosPotes.tsx`
**Depends on**: None
**Reuses**: `CategoriaDoPlano`
**Requirement**: PMES-32

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - recolhido por padrão, com o total;
  - abrir mostra as categorias;
  - sem categorias com previsto, o grupo não aparece.
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: agrupa as categorias que ficam fora dos potes`

---

### T19: Criar as etapas do mês

**What**: `EtapasDoMes.tsx` com as etapas "Entradas", "Potes" e "Aplicar" no topo:
- cada etapa com o estado (concluída, a da vez, pendente);
- o que falta em cada uma ("Confirme as entradas", "{N} categorias a distribuir", "{pote} passa R$ X"), levando ao lugar dela.
**Where**: `src/components/salario/EtapasDoMes.tsx`
**Depends on**: None
**Reuses**: tokens e medidas do `DESIGN.md`
**Requirement**: PMES-46, PMES-56

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - com entradas sugeridas, "Entradas" é a da vez com "Confirme as entradas";
  - com entradas confirmadas e 3 categorias a distribuir, "Entradas" está concluída e "Potes" mostra "3 categorias a distribuir";
  - com um pote estourado, aparece "Diversão passa R$ 163,54";
  - cada item leva ao bloco certo;
  - plano aplicado deixa as três concluídas.
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: mostra as etapas do mês com o que falta em cada uma`

---

### T25: Criar o fluxo do salário

**What**: `FluxoDoSalario.tsx` liga as entradas do total, à esquerda, a cada pote, à direita:
- faixas SVG de largura proporcional ao valor, na cor de cada pote, com o nome e o valor do pote;
- rótulo para leitor de tela;
- desenho da esquerda para a direita (`motion-draw`) e nada animado com movimento reduzido;
- abaixo de 768px, a `BarraDaDivisao`.
**Where**: `src/components/salario/FluxoDoSalario.tsx`
**Depends on**: None
**Reuses**: `corDaParte`, `BarraDaDivisao`, `dinheiro.ts`
**Requirement**: PMES-57, PMES-58, PMES-62

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - com Bolsa IC (R$ 4.000) e Vale (R$ 437) e seis potes, o rótulo de leitor de tela lista as duas entradas e os seis potes em reais;
  - cada pote aparece com nome e valor;
  - a faixa maior é a do pote de maior valor;
  - com `matchMedia` de largura menor que 768px, aparece a barra de 100% com os mesmos potes;
  - com `prefers-reduced-motion`, nenhuma classe de animação é aplicada.
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: desenha o fluxo do salário das entradas para os potes`

---

### T26: Criar a barra de ação do mês

**What**: `BarraDeAcaoDoMes.tsx`, fixa no rodapé da seção, com:
- previsto total, livre total e a quantidade de potes que passam do valor;
- "Pronto para aplicar" quando nada falta;
- "Aplicar nas Rotas" com a prévia "Vai criar N Rotas e atualizar M", e "Confirmar" e "Cancelar";
- depois de aplicar, o selo "Aplicado nas Rotas em {data}. As mudanças vão direto para as Rotas." (`motion-done`).
**Where**: `src/components/salario/BarraDeAcaoDoMes.tsx`
**Depends on**: None
**Reuses**: `salarioService.aplicarPlano`, `Popover`
**Requirement**: PMES-47, PMES-48, PMES-49, PMES-61

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - a barra mostra previsto, livre e "1 pote passa do valor";
  - sem pendências, "Pronto para aplicar" e "Aplicar nas Rotas" é o único botão dourado da seção;
  - aplicar mostra "Vai criar 2 Rotas e atualizar 1", e "Cancelar" não chama a API;
  - confirmar chama a API e mostra "Aplicado nas Rotas em 01/11/2026. As mudanças vão direto para as Rotas.".
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: fixa a barra de ação do mês com a prévia da aplicação`

---

### T20: Reescrever o container do plano do mês

**What**: `PlanoDoMes.tsx` passa a montar, numa coluna e entrando em sequência (`motion-enter`):
- o mês, `EtapasDoMes`, `TotalDoMes` com o `FluxoDoSalario` e `ADistribuir`;
- os potes, `ForaDosPotes` e `BarraDeAcaoDoMes`.

Uma categoria que muda de pote usa transição de layout do `framer-motion`. Mantém as travas, o só leitura e o gasto planejado, e remove `ParteDoMes.tsx`.
**Where**: `src/components/salario/PlanoDoMes.tsx`
**Depends on**: T17, T18, T19, T25, T26
**Reuses**: `EntradasDoMes`, `TotalDoMes`, `ADistribuir`, `GastoPlanejadoForm`
**Requirement**: PMES-25, PMES-14, PMES-62

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - ordem dos blocos (etapas, total com fluxo, a distribuir, potes, fora dos potes, barra de ação) numa coluna;
  - com `prefers-reduced-motion`, nenhuma animação de entrada;
  - "Escolher entradas" abre a lista;
  - mês passado só para leitura;
  - plano travado com o nome do recurso;
  - sem plano salvo, "Salve um plano de divisão para planejar as partes.".
- [ ] `plano-do-mes.test.tsx` atualizado sem perder os casos de PLANO-25 e PLANO-31
- [ ] Build gate do frontend no fim da fase

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: reorganiza o plano do mês numa coluna`

---

### Phase 6: Assistente e Partilha

### T21: Criar o assistente da primeira vez

**What**: `AssistenteDoPlano.tsx`, dentro da seção, com:
- os passos "Entradas", "Categorias nos potes" e "Previstos", com "Passo N de 3";
- o passo 1 só avança com entradas confirmadas ou valor esperado;
- "Fazer depois" e a mensagem final, os dois chamando a rota do assistente;
- abre quando `first_time` é verdadeiro.
**Where**: `src/components/salario/AssistenteDoPlano.tsx`
**Depends on**: None
**Reuses**: `EntradasDoMes`, `ADistribuir`, `CategoriaDoPlano`
**Requirement**: PMES-40, PMES-41, PMES-42, PMES-43, PMES-44, PMES-45

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - abre no passo 1 com `first_time`;
  - não avança sem confirmar;
  - o passo 2 mostra "Aceitar sugestões";
  - o passo 3 mostra os previstos;
  - "Fazer depois" fecha e chama a rota;
  - concluir mostra "Configuração salva. Nos próximos meses é só conferir e aplicar.";
  - com `first_time` falso, não abre.
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: guia a primeira configuração do plano do mês`

---

### T22: Tornar o painel de padrões só de consulta

**What**: `PadroesDeGasto.tsx` passa a só mostrar, para cada categoria, a média do mês, o gasto de cada um dos 3 meses e o pote (ou "A distribuir" ou "Fora dos potes"), sem campos nem botões de gravar.
**Where**: `src/components/salario/PadroesDeGasto.tsx`
**Depends on**: None
**Reuses**: a consulta de `GET /salary/spending-patterns/`
**Requirement**: PMES-54

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - Mercado aparece com a média de R$ 234,00, os gastos de agosto, setembro e outubro e "Necessidades";
  - uma categoria sem linha aparece com "A distribuir";
  - o painel não tem campo de valor nem botões de aceitar, editar ou recusar.
- [ ] `padroes.test.tsx` passa a cobrir a consulta, com o motivo no commit
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `refactor: deixa o painel de padrões só para consulta das médias`

---

### T23: Usar o salário do mês na prévia do Seu plano

**What**: `GestaoDoSalario.tsx` passa `month_salary` como base da prévia do "Seu plano", com "Com o salário de {mês} (R$ X)". Sem ele, mantém o salário recebido mais recente.
**Where**: `src/components/salario/GestaoDoSalario.tsx`
**Depends on**: None
**Reuses**: `ResumoDoPlano`, `getReferencias`
**Requirement**: PMES-50, PMES-51

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes:
  - com `month_salary` de R$ 4.437,00, "Com o salário de novembro (R$ 4.437,00)" e Necessidades (55%) com R$ 2.440,35;
  - sem ele, o texto e o valor de hoje.
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick (frontend)
**Commit**: `feat: usa o salário do mês na prévia do seu plano`

---

### T24: Chamar as partes de potes na Partilha

**What**: Trocar "parte" por "pote" nos textos visíveis dos componentes da Partilha, sem mudar nomes de código nem a API.
**Where**: `src/components/salario/` (textos)
**Depends on**: T21, T22, T23
**Reuses**: nenhum
**Requirement**: PMES-52

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes que procuram textos atualizados; um teste confere que a página da Partilha não mostra a palavra "parte" em nenhum texto visível
- [ ] Build gate do frontend: `npx tsc --noEmit -p . --incremental false && npm test`, `npm run lint` sem erros novos e `npm run build`

**Tests**: unit
**Gate**: build (frontend)
**Commit**: `refactor: chama as partes de potes nos textos da Partilha`

---

## Phase Execution Map

```
Phase 1 → Phase 2 → Phase 3 → Phase 4 → Phase 5 → Phase 6
```

As ligações de cada fase são as dos blocos da seção Execution Plan.

Batches (até ~7 tarefas, fases inteiras): o lote 1 (Fases 1 e 2, menos T6 e T7) já rodou. Os próximos são:
- **Lote 2:** T7, T6, T9 e T10, o backend que falta.
- **Lote 3:** Fase 4, os blocos da interface.
- **Lote 4:** Fase 5, os potes e o container.
- **Lote 5:** Fase 6, o assistente e a Partilha.

---

## Task Granularity Check

| Task | Scope | Status |
| ---- | ----- | ------ |
| T1 | Modelos de um app | ✅ Granular |
| T2 | Dispensada | ✅ Granular |
| T3 | 1 módulo novo | ✅ Granular |
| T4 | 1 função e o corpo | ✅ Granular |
| T5 | Mapa e o corpo dele | ⚠️ Coeso, mesmo arquivo |
| T6 | Previsto e campos do corpo | ⚠️ Coeso, mesmo arquivo |
| T7 | 1 módulo e a saída de 2 modelos | ⚠️ Coeso, mesma regra |
| T8 | 1 campo | ✅ Granular |
| T9 | 1 rota | ✅ Granular |
| T10 | Rotas de um arquivo | ⚠️ Coeso, mesmo arquivo |
| T11 | Tipos e serviços | ✅ Granular |
| T12 a T19 | 1 componente cada | ✅ Granular |
| T20 | 1 container | ✅ Granular |
| T21 a T23 | 1 componente cada | ✅ Granular |
| T24 | Textos de uma pasta | ⚠️ Coeso, só texto |
| T25, T26 | 1 componente cada | ✅ Granular |

---

## Diagram-Definition Cross-Check

| Task | Depends On (task body) | Diagram Shows | Status |
| ---- | ---------------------- | ------------- | ------ |
| T1 | None | - | ✅ Match |
| T2 | None | - | ✅ Match |
| T3 | T1 | T1 → T3 | ✅ Match |
| T4 | T3 | T3 → T4 | ✅ Match |
| T5 | None | - | ✅ Match |
| T6 | T5, T7 | T5 → T6, T7 → T6 | ✅ Match |
| T7 | None | - | ✅ Match |
| T8 | None | - | ✅ Match |
| T9 | None | - | ✅ Match |
| T10 | None | - | ✅ Match |
| T11 | None | - | ✅ Match |
| T12 | T11 | T11 → T12 | ✅ Match |
| T13 | T11 | T11 → T13 | ✅ Match |
| T14 | T11 | T11 → T14 | ✅ Match |
| T15 | T14 | T14 → T15 | ✅ Match |
| T16 | T11, T14 | T11 → T16, T14 → T16 | ✅ Match |
| T17 | None | - | ✅ Match |
| T18 | None | - | ✅ Match |
| T19 | None | - | ✅ Match |
| T25 | None | - | ✅ Match |
| T26 | None | - | ✅ Match |
| T20 | T17, T18, T19, T25, T26 | T17/T18/T19/T25/T26 → T20 | ✅ Match |
| T21 | None | - | ✅ Match |
| T22 | None | - | ✅ Match |
| T23 | None | - | ✅ Match |
| T24 | T21, T22, T23 | T21/T22/T23 → T24 | ✅ Match |

As dependências entre fases vêm da ordem delas. Exemplos: T6 usa T3, T4 e o `created_at` das categorias; T9 usa T3 e T4; T11 usa as rotas da Fase 3; T17 usa T14 e T16; T21 usa T12, T15 e T16; T23 usa T8.

---

## Test Co-location Validation

| Task | Code Layer Created/Modified | Matrix Requires | Task Says | Status |
| ---- | --------------------------- | --------------- | --------- | ------ |
| T1 | Modelos e migrações | integration | integration | ✅ OK |
| T2 | Modelos e migrações | integration | integration | ✅ OK |
| T3 a T8 | Serviços do backend | integration | integration | ✅ OK |
| T9, T10 | Rotas da API | integration | integration | ✅ OK |
| T11 | Serviços e tipos (frontend) | none | none | ✅ OK |
| T12 a T26 | Componentes da Partilha | unit (frontend) | unit | ✅ OK |
