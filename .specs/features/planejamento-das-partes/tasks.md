# Planejamento das partes Tasks

## Execution Protocol (MANDATORY -- do not skip)

Implement these tasks with the `tlc-spec-driven` skill: **activate it by name and follow its Execute flow and Critical Rules.** Do not search for skill files by filesystem path. The skill is the source of truth for the full flow (per-task cycle, sub-agent delegation, adequacy review, Verifier, discrimination sensor).

**If the skill cannot be activated, STOP and tell the user - do not proceed without it.**

---

**Design**: `.specs/features/planejamento-das-partes/design.md`
**Status**: Approved

**Branches**: backend em `feat/planejamento-das-partes`, criada a partir de `docs/spec-planejamento-das-partes` (leva a spec, o design e estas tarefas); frontend em `feat/planejamento-das-partes`, criada a partir da `development` atualizada. Commits `tipo: descrição`, sem co-autoria, sem push.

---

## Test Coverage Matrix

> Generated from codebase, project guidelines, and spec - confirm before Execute. Guidelines found: AD-033 (backend: `TestCase`/`APITestCase` em `tests/<feature>/`, Postgres 15), AD-034 (frontend: Vitest, Testing Library e jsdom em `tests/<feature>/`, API simulada), `.github/workflows/ci-backend.yml` e `ci-frontend.yml`, e o `tasks.md` da `gestao-do-salario` como piso de estilo.

| Code Layer | Required Test Type | Coverage Expectation | Location Pattern | Run Command |
| ---------- | ------------------ | -------------------- | ---------------- | ----------- |
| Modelos e migração (backend) | integration | Restrições únicas e cascatas que a spec usa (PLANO-01, exclusão de categoria, limpeza dos dados) | `tests/salario/test_planejamento_modelos.py` | `docker compose exec -T backend python manage.py test tests.salario --noinput` |
| Serviços do plano (`plano.py`, `padroes.py`, `planejamento.py`) | integration | Cada AC 1:1 com valores exatos; cada Edge Case da spec; datas pelo patch de `timezone.now` (AD-008) | `tests/salario/test_*.py` | `docker compose exec -T backend python manage.py test tests.salario --noinput` |
| Rotas da API (`views.py`, `urls.py`, `serializers.py`) | integration | Toda rota nova: caminho feliz, validação com status e mensagem exatos, isolamento (AD-010), travas (PLANO-31), meses fora do atual e do seguinte | `tests/salario/test_api_*.py` | `docker compose exec -T backend python manage.py test tests.salario --noinput` |
| Serviços e tipos (frontend) | none | build gate (`tsc`); o comportamento é coberto pelos testes dos componentes que os usam, na mesma tarefa que os consome | - | build gate only |
| Componentes da Partilha (frontend) | unit (frontend) | Cada comportamento de interface da spec, com a API simulada: textos exatos, estados vazio, travado, só leitura e erro | `fluxar-frontend/tests/salario/*.test.tsx` | `npx vitest run tests/salario` |

## Gate Check Commands

> Generated from codebase - confirm before Execute. Comandos do backend rodam em `fluxar-backend`, com o container `backend` no ar; os do frontend, em `fluxar-frontend`. O lint do frontend tem erros antigos: o gate confere que não aparecem erros novos.

| Gate Level | When to Use | Command |
| ---------- | ----------- | ------- |
| Quick | Tarefas de backend | `docker compose exec -T backend python manage.py test tests.salario --noinput` |
| Full | Tarefas que mexem no plano de divisão ou nas Rotas | `docker compose exec -T backend python manage.py test --noinput` |
| Build | Fim das fases de backend | `docker compose exec -T backend sh -c "python -m compileall -q -x venv . && python manage.py makemigrations --check --dry-run && python manage.py test --noinput"` |
| Quick (frontend) | Tarefas de frontend | `npx vitest run tests/salario` |
| Build (frontend) | Fim da fase de frontend | `npx tsc --noEmit -p . --incremental false && npm test`, `npm run lint` sem erros novos e `npm run build` |

---

## Execution Plan

Phases are ordered and run sequentially - each phase completes before the next begins, and tasks within a phase execute in order.

### Phase 1: Fundação no backend

```
T1 → T2
```

### Phase 2: Regras do planejamento

```
T3 → T6
T4 → T6
T5 → T6 → T7 → T8
T7 → T9
```

### Phase 3: Rotas da API

```
T10
T11 → T12
```

### Phase 4: Interface da Partilha

```
T13 → T14 → T19
T13 → T15 → T19
T13 → T16 → T17 → T19
T13 → T18 → T19
```

---

## Task Breakdown

### Phase 1: Fundação no backend

### T1: Criar os modelos do planejamento

**What**: Criar `PadraoDeGasto`, `SugestaoRecusada`, `CategoriaNaParte`, `PlanoDoMes`, `PrevistoAjustado` e `GastoPlanejado` com as restrições do design, a migração e a inclusão em `MODELOS_DO_USUARIO`.
**Where**: `salario/models.py`
**Depends on**: None
**Reuses**: padrão de `GestaoDoSalario` e `ParteDoPlano`; lista de limpeza da AD-050
**Requirement**: PLANO-01, PLANO-06

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Migração gerada; `makemigrations --check` limpo
- [x] Testes: a mesma categoria não entra duas vezes no mapa da mesma gestão; excluir uma parte deixa a linha do mapa com `parte` nula; excluir a categoria apaga padrão, linha do mapa, ajuste e gasto planejado; a limpeza dos dados apaga os modelos novos
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: cria os modelos do planejamento das partes`

---

### T2: Manter os ids das partes ao salvar o plano

**What**: `salvar_plano` atualiza no lugar as partes com `id`, cria as sem `id`, exclui as que sumiram e apaga o mapa quando nenhuma parte antiga continua (AD-059); `PlanPartSerializer` aceita `id` opcional, só das partes do próprio plano.
**Where**: `salario/plano.py`
**Depends on**: T1
**Reuses**: `salvar_plano`, `OwnedPrimaryKeyRelatedField`
**Requirement**: PLANO-05, PLANO-06

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: salvar com os mesmos ids mantém os ids e o mapa; salvar sem nenhum id antigo apaga o mapa (PLANO-05); salvar sem uma das partes deixa as categorias dela "Sem parte" (PLANO-06); `id` de parte de outro usuário responde 400 igual a inexistente
- [x] Os testes existentes de `tests/salario` continuam passando sem mudança de asserção
- [x] Gate check passes: `docker compose exec -T backend python manage.py test --noinput`

**Tests**: integration
**Gate**: full
**Commit**: `fix: mantém os ids das partes ao salvar o plano de divisão`

---

### Phase 2: Regras do planejamento

### T3: Calcular padrões de gasto e sugestões

**What**: Criar `salario/padroes.py` com médias por categoria principal, meses com gasto, sugestões, salvar, excluir, recusar e o JSON dos padrões.
**Where**: `salario/padroes.py`
**Depends on**: T1
**Reuses**: `referencias.meses_do_historico`, `regras.despesas`, `regras.limites_do_mes`
**Requirement**: PLANO-07, PLANO-08, PLANO-09, PLANO-11, PLANO-12, PLANO-13

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes 1:1: gastos de R$ 300, R$ 0 e R$ 401 sugerem R$ 234 (PLANO-08); gasto em 1 de 3 meses não sugere (PLANO-07); subcategoria soma na principal; categoria com padrão salvo não é sugerida e mostra a média ao lado (PLANO-11); recusa some até a média mudar mais de 20% (PLANO-12); com 2 meses de histórico, só sugere com gasto nos 2 (PLANO-13); ajuste de saldo fica fora
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: sugere padrões de gasto pelo histórico das categorias`

---

### T4: Montar o mapa de categorias nas partes

**What**: Em `salario/planejamento.py`, `mapa` com a sugestão inicial e `mover` para gravar a parte de uma categoria.
**Where**: `salario/planejamento.py`
**Depends on**: T2
**Reuses**: `mapa_de_classes` (AD-052), `referencia_da_classe`, `normalizar`
**Requirement**: PLANO-01, PLANO-02, PLANO-03, PLANO-04

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: no 50/30/20, Mercado (Essencial) vai para Essenciais e Lazer (Dispensável) para Dispensáveis; nos seis potes, Educação vai para a parte Educação pelo nome, acima da classe; classe sem parte correspondente fica "Sem parte"; classe com duas partes vai para a primeira (PLANO-03); `mover` grava e o `mapa` devolve a escolha, inclusive "Sem parte"; categoria inativa e categoria de receita ficam fora
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: monta o mapa de categorias nas partes do plano`

---

### T5: Calcular o total do mês e os certos

**What**: Em `salario/planejamento.py`, `meses_planejaveis`, `total_do_mes` com a origem e `certos` agrupados pela categoria principal, com a origem de cada um.
**Where**: `salario/planejamento.py`
**Depends on**: T1
**Reuses**: `plano.categorias_de_salario`, `referencias.historico`, `regras.limites_do_mes`, `regras.mes_atual`
**Requirement**: PLANO-15, PLANO-16, PLANO-17, PLANO-20, PLANO-21, PLANO-25

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: salário efetivado e pendente no mês somam (PLANO-15); sem salário, média do histórico com origem `estimativa` (PLANO-16); sem histórico, o `valor_esperado` com origem `informado`, e sem ele `None` (PLANO-17); recorrente, parcela de compra no cartão no mês dela e despesa pendente entram como certos com a origem certa, e despesa avulsa efetivada não (PLANO-20, PLANO-21); ajuste de saldo fica fora; `meses_planejaveis` em 31/12 devolve dezembro e janeiro do ano seguinte
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: calcula o total do mês e os gastos certos por categoria`

---

### T6: Montar o plano do mês no rascunho

**What**: Em `salario/planejamento.py`, `montar` com o valor das partes por `dividir`, o previsto de cada categoria, o livre, o excesso e o grupo "Sem parte".
**Where**: `salario/planejamento.py`
**Depends on**: T3, T4, T5
**Reuses**: `calculo.dividir`, `plano.partes_do_plano`
**Requirement**: PLANO-14, PLANO-18, PLANO-19, PLANO-22, PLANO-23

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes 1:1: R$ 4.000 nos seis potes dá Necessidades R$ 2.200 e, com Mercado a R$ 400, livre de R$ 1.800 (PLANO-14, PLANO-18); previsto = maior entre padrão e certos (padrão R$ 400 e certos R$ 450 dá R$ 450), mais os planejados (PLANO-19); parte com previsto acima do valor devolve o excesso (PLANO-22); categorias "Sem parte" com previsto vêm no grupo próprio, fora do livre (PLANO-23); fixos saem antes dos percentuais (AD-056); sem plano de divisão, `has_plan` falso; categoria desativada fica fora
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: monta o plano do mês com o previsto de cada parte`

---

### T7: Aplicar o plano nas Rotas

**What**: Em `salario/planejamento.py`, `aplicar` grava as Rotas do mês sob trava do `PlanoDoMes`, e `montar` passa a ler o previsto da Rota no mês aplicado (AD-058).
**Where**: `salario/planejamento.py`
**Depends on**: T6
**Reuses**: `budgets.Budget`, `unique_budget_per_category_month`
**Requirement**: PLANO-26, PLANO-27, PLANO-28, PLANO-29, PLANO-30

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: aplicar cria a Rota de Mercado com limite R$ 400 (PLANO-26); Rota manual de categoria sem previsto fica igual (PLANO-27); aplicar duas vezes não cria Rota repetida e deixa os limites iguais (PLANO-28); mudar o limite da Rota para R$ 450 faz `montar` mostrar R$ 450 (PLANO-29); categoria planejada que vai a zero tem a Rota excluída na próxima aplicação (PLANO-30); os ajustes do rascunho são apagados ao aplicar; nova receita de salário depois de aplicar muda o valor das partes sem mudar as Rotas (Edge Cases)
- [x] Gate check passes: `docker compose exec -T backend python manage.py test --noinput`

**Tests**: integration
**Gate**: full
**Commit**: `feat: aplica o plano do mês nas Rotas`

---

### T8: Ajustar o previsto e incluir gastos planejados

**What**: Em `salario/planejamento.py`, `ajustar`, `incluir_planejado` e `excluir_planejado` no rascunho e no aplicado.
**Where**: `salario/planejamento.py`
**Depends on**: T7
**Reuses**: `aplicar` (T7) para manter a Rota
**Requirement**: PLANO-24, PLANO-35, PLANO-37

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: ajuste no rascunho vale só naquele mês e não muda o padrão (PLANO-24); ajuste no aplicado grava a Rota; planejado de R$ 100 em novembro soma ao previsto de novembro e não de dezembro (PLANO-35); excluir o planejado tira do previsto e, no aplicado, da Rota, excluindo a Rota que chega a zero (PLANO-37, PLANO-30); com ajuste no rascunho, incluir um planejado soma no ajuste
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: ajusta o previsto e inclui gastos planejados no mês`

---

### T9: Mostrar o realizado e o desvio no mês atual

**What**: Em `salario/planejamento.py`, `montar` acrescenta no mês atual o realizado e o desvio por categoria e por parte.
**Where**: `salario/planejamento.py`
**Depends on**: T7
**Reuses**: `BudgetService.get_budget_usage`, `regras.despesas`
**Requirement**: PLANO-32, PLANO-33, PLANO-34

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: Mercado previsto R$ 400 com R$ 460 gastos mostra desvio de 15% (PLANO-32); a parte soma o realizado das categorias e calcula o desvio sobre a soma dos previstos (PLANO-33); parte com previsto zero devolve desvio nulo (PLANO-34); despesa pendente não entra no realizado; mês seguinte vem sem realizado
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: mostra o realizado e o desvio de cada parte no mês`

---

### Phase 3: Rotas da API

### T10: Expor as rotas dos padrões de gasto

**What**: `GET /salary/spending-patterns/`, `PUT` e `DELETE /salary/spending-patterns/<category_id>/` e `POST .../dismiss/`, com serializers e travas.
**Where**: `salario/views.py`
**Depends on**: T3
**Reuses**: `validar`, `PERMISSOES`, `get_owned_or_400`, `RecursoLiberado`
**Requirement**: PLANO-07, PLANO-09, PLANO-10, PLANO-12, PLANO-31

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes de API: lista com salvos e sugestões; `PUT` com R$ -1 e com R$ 10.000.000.000,00 responde 400 com "Informe um valor entre zero e R$ 9.999.999.999,99." no campo `value` (PLANO-10); categoria de outro usuário responde 404; `orcamentos` travado responde 403 (PLANO-31); recusar some da lista
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: expõe as rotas dos padrões de gasto`

---

### T11: Expor o mapa de categorias e a leitura do plano do mês

**What**: `PUT /salary/category-parts/`, `GET /salary/month-plan/` e `PUT /salary/month-plan/` (valor esperado), com a validação dos meses.
**Where**: `salario/views.py`
**Depends on**: T9
**Reuses**: `ParametrosConhecidosMixin`, `OwnedPrimaryKeyRelatedField`
**Requirement**: PLANO-04, PLANO-14, PLANO-17, PLANO-25, PLANO-31

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes de API: mover categoria grava e o `GET` reflete; parte ou categoria de outro usuário responde 400 igual a inexistente; `GET` de um mês passado responde 200; `PUT` em mês passado responde 400 com "Só o mês atual e o seguinte podem ser planejados."; parâmetro desconhecido responde 400 (AD-022); `gestao_do_salario` travado responde 403
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: expõe o mapa de categorias e o plano do mês`

---

### Phase 4: Interface da Partilha

```
T13 → T14 → T19
T13 → T15 → T19
T13 → T16 → T17 → T19
T13 → T18 → T19
```

---

## Task Breakdown

### Phase 1: Fundação no backend

### T1: Criar os modelos do planejamento

**What**: Criar `PadraoDeGasto`, `SugestaoRecusada`, `CategoriaNaParte`, `PlanoDoMes`, `PrevistoAjustado` e `GastoPlanejado` com as restrições do design, a migração e a inclusão em `MODELOS_DO_USUARIO`.
**Where**: `salario/models.py`
**Depends on**: None
**Reuses**: padrão de `GestaoDoSalario` e `ParteDoPlano`; lista de limpeza da AD-050
**Requirement**: PLANO-01, PLANO-06

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Migração gerada; `makemigrations --check` limpo
- [x] Testes: a mesma categoria não entra duas vezes no mapa da mesma gestão; excluir uma parte deixa a linha do mapa com `parte` nula; excluir a categoria apaga padrão, linha do mapa, ajuste e gasto planejado; a limpeza dos dados apaga os modelos novos
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: cria os modelos do planejamento das partes`

---

### T2: Manter os ids das partes ao salvar o plano

**What**: `salvar_plano` atualiza no lugar as partes com `id`, cria as sem `id`, exclui as que sumiram e apaga o mapa quando nenhuma parte antiga continua (AD-059); `PlanPartSerializer` aceita `id` opcional, só das partes do próprio plano.
**Where**: `salario/plano.py`
**Depends on**: T1
**Reuses**: `salvar_plano`, `OwnedPrimaryKeyRelatedField`
**Requirement**: PLANO-05, PLANO-06

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: salvar com os mesmos ids mantém os ids e o mapa; salvar sem nenhum id antigo apaga o mapa (PLANO-05); salvar sem uma das partes deixa as categorias dela "Sem parte" (PLANO-06); `id` de parte de outro usuário responde 400 igual a inexistente
- [x] Os testes existentes de `tests/salario` continuam passando sem mudança de asserção
- [x] Gate check passes: `docker compose exec -T backend python manage.py test --noinput`

**Tests**: integration
**Gate**: full
**Commit**: `fix: mantém os ids das partes ao salvar o plano de divisão`

---

### Phase 2: Regras do planejamento

### T3: Calcular padrões de gasto e sugestões

**What**: Criar `salario/padroes.py` com médias por categoria principal, meses com gasto, sugestões, salvar, excluir, recusar e o JSON dos padrões.
**Where**: `salario/padroes.py`
**Depends on**: T1
**Reuses**: `referencias.meses_do_historico`, `regras.despesas`, `regras.limites_do_mes`
**Requirement**: PLANO-07, PLANO-08, PLANO-09, PLANO-11, PLANO-12, PLANO-13

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes 1:1: gastos de R$ 300, R$ 0 e R$ 401 sugerem R$ 234 (PLANO-08); gasto em 1 de 3 meses não sugere (PLANO-07); subcategoria soma na principal; categoria com padrão salvo não é sugerida e mostra a média ao lado (PLANO-11); recusa some até a média mudar mais de 20% (PLANO-12); com 2 meses de histórico, só sugere com gasto nos 2 (PLANO-13); ajuste de saldo fica fora
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: sugere padrões de gasto pelo histórico das categorias`

---

### T4: Montar o mapa de categorias nas partes

**What**: Em `salario/planejamento.py`, `mapa` com a sugestão inicial e `mover` para gravar a parte de uma categoria.
**Where**: `salario/planejamento.py`
**Depends on**: T2
**Reuses**: `mapa_de_classes` (AD-052), `referencia_da_classe`, `normalizar`
**Requirement**: PLANO-01, PLANO-02, PLANO-03, PLANO-04

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: no 50/30/20, Mercado (Essencial) vai para Essenciais e Lazer (Dispensável) para Dispensáveis; nos seis potes, Educação vai para a parte Educação pelo nome, acima da classe; classe sem parte correspondente fica "Sem parte"; classe com duas partes vai para a primeira (PLANO-03); `mover` grava e o `mapa` devolve a escolha, inclusive "Sem parte"; categoria inativa e categoria de receita ficam fora
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: monta o mapa de categorias nas partes do plano`

---

### T5: Calcular o total do mês e os certos

**What**: Em `salario/planejamento.py`, `meses_planejaveis`, `total_do_mes` com a origem e `certos` agrupados pela categoria principal, com a origem de cada um.
**Where**: `salario/planejamento.py`
**Depends on**: T1
**Reuses**: `plano.categorias_de_salario`, `referencias.historico`, `regras.limites_do_mes`, `regras.mes_atual`
**Requirement**: PLANO-15, PLANO-16, PLANO-17, PLANO-20, PLANO-21, PLANO-25

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: salário efetivado e pendente no mês somam (PLANO-15); sem salário, média do histórico com origem `estimativa` (PLANO-16); sem histórico, o `valor_esperado` com origem `informado`, e sem ele `None` (PLANO-17); recorrente, parcela de compra no cartão no mês dela e despesa pendente entram como certos com a origem certa, e despesa avulsa efetivada não (PLANO-20, PLANO-21); ajuste de saldo fica fora; `meses_planejaveis` em 31/12 devolve dezembro e janeiro do ano seguinte
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: calcula o total do mês e os gastos certos por categoria`

---

### T6: Montar o plano do mês no rascunho

**What**: Em `salario/planejamento.py`, `montar` com o valor das partes por `dividir`, o previsto de cada categoria, o livre, o excesso e o grupo "Sem parte".
**Where**: `salario/planejamento.py`
**Depends on**: T3, T4, T5
**Reuses**: `calculo.dividir`, `plano.partes_do_plano`
**Requirement**: PLANO-14, PLANO-18, PLANO-19, PLANO-22, PLANO-23

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes 1:1: R$ 4.000 nos seis potes dá Necessidades R$ 2.200 e, com Mercado a R$ 400, livre de R$ 1.800 (PLANO-14, PLANO-18); previsto = maior entre padrão e certos (padrão R$ 400 e certos R$ 450 dá R$ 450), mais os planejados (PLANO-19); parte com previsto acima do valor devolve o excesso (PLANO-22); categorias "Sem parte" com previsto vêm no grupo próprio, fora do livre (PLANO-23); fixos saem antes dos percentuais (AD-056); sem plano de divisão, `has_plan` falso; categoria desativada fica fora
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: monta o plano do mês com o previsto de cada parte`

---

### T7: Aplicar o plano nas Rotas

**What**: Em `salario/planejamento.py`, `aplicar` grava as Rotas do mês sob trava do `PlanoDoMes`, e `montar` passa a ler o previsto da Rota no mês aplicado (AD-058).
**Where**: `salario/planejamento.py`
**Depends on**: T6
**Reuses**: `budgets.Budget`, `unique_budget_per_category_month`
**Requirement**: PLANO-26, PLANO-27, PLANO-28, PLANO-29, PLANO-30

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: aplicar cria a Rota de Mercado com limite R$ 400 (PLANO-26); Rota manual de categoria sem previsto fica igual (PLANO-27); aplicar duas vezes não cria Rota repetida e deixa os limites iguais (PLANO-28); mudar o limite da Rota para R$ 450 faz `montar` mostrar R$ 450 (PLANO-29); categoria planejada que vai a zero tem a Rota excluída na próxima aplicação (PLANO-30); os ajustes do rascunho são apagados ao aplicar; nova receita de salário depois de aplicar muda o valor das partes sem mudar as Rotas (Edge Cases)
- [x] Gate check passes: `docker compose exec -T backend python manage.py test --noinput`

**Tests**: integration
**Gate**: full
**Commit**: `feat: aplica o plano do mês nas Rotas`

---

### T8: Ajustar o previsto e incluir gastos planejados

**What**: Em `salario/planejamento.py`, `ajustar`, `incluir_planejado` e `excluir_planejado` no rascunho e no aplicado.
**Where**: `salario/planejamento.py`
**Depends on**: T7
**Reuses**: `aplicar` (T7) para manter a Rota
**Requirement**: PLANO-24, PLANO-35, PLANO-37

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: ajuste no rascunho vale só naquele mês e não muda o padrão (PLANO-24); ajuste no aplicado grava a Rota; planejado de R$ 100 em novembro soma ao previsto de novembro e não de dezembro (PLANO-35); excluir o planejado tira do previsto e, no aplicado, da Rota, excluindo a Rota que chega a zero (PLANO-37, PLANO-30); com ajuste no rascunho, incluir um planejado soma no ajuste
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: ajusta o previsto e inclui gastos planejados no mês`

---

### T9: Mostrar o realizado e o desvio no mês atual

**What**: Em `salario/planejamento.py`, `montar` acrescenta no mês atual o realizado e o desvio por categoria e por parte.
**Where**: `salario/planejamento.py`
**Depends on**: T7
**Reuses**: `BudgetService.get_budget_usage`, `regras.despesas`
**Requirement**: PLANO-32, PLANO-33, PLANO-34

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes: Mercado previsto R$ 400 com R$ 460 gastos mostra desvio de 15% (PLANO-32); a parte soma o realizado das categorias e calcula o desvio sobre a soma dos previstos (PLANO-33); parte com previsto zero devolve desvio nulo (PLANO-34); despesa pendente não entra no realizado; mês seguinte vem sem realizado
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: mostra o realizado e o desvio de cada parte no mês`

---

### Phase 3: Rotas da API

### T10: Expor as rotas dos padrões de gasto

**What**: `GET /salary/spending-patterns/`, `PUT` e `DELETE /salary/spending-patterns/<category_id>/` e `POST .../dismiss/`, com serializers e travas.
**Where**: `salario/views.py`
**Depends on**: T3
**Reuses**: `validar`, `PERMISSOES`, `get_owned_or_400`, `RecursoLiberado`
**Requirement**: PLANO-07, PLANO-09, PLANO-10, PLANO-12, PLANO-31

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes de API: lista com salvos e sugestões; `PUT` com R$ -1 e com R$ 10.000.000.000,00 responde 400 com "Informe um valor entre zero e R$ 9.999.999.999,99." no campo `value` (PLANO-10); categoria de outro usuário responde 404; `orcamentos` travado responde 403 (PLANO-31); recusar some da lista
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: expõe as rotas dos padrões de gasto`

---

### T11: Expor o mapa de categorias e a leitura do plano do mês

**What**: `PUT /salary/category-parts/`, `GET /salary/month-plan/` e `PUT /salary/month-plan/` (valor esperado), com a validação dos meses.
**Where**: `salario/views.py`
**Depends on**: T9
**Reuses**: `ParametrosConhecidosMixin`, `OwnedPrimaryKeyRelatedField`
**Requirement**: PLANO-04, PLANO-14, PLANO-17, PLANO-25, PLANO-31

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [x] Testes de API: mover categoria grava e o `GET` reflete; parte ou categoria de outro usuário responde 400 igual a inexistente; `GET` de um mês passado responde 200; `PUT` em mês passado responde 400 com "Só o mês atual e o seguinte podem ser planejados."; parâmetro desconhecido responde 400 (AD-022); `gestao_do_salario` travado responde 403
- [x] Gate check passes: `docker compose exec -T backend python manage.py test tests.salario --noinput`

**Tests**: integration
**Gate**: quick
**Commit**: `feat: expõe o mapa de categorias e o plano do mês`

---

### T12: Expor o ajuste, a aplicação e os gastos planejados

**What**: `PUT /salary/month-plan/forecast/`, `POST /salary/month-plan/apply/`, `POST /salary/month-plan/planned/` e `DELETE /salary/month-plan/planned/<id>/`.
**Where**: `salario/views.py`
**Depends on**: T11, T8
**Reuses**: `validar`, `get_owned_or_400`
**Requirement**: PLANO-24, PLANO-26, PLANO-28, PLANO-35, PLANO-36, PLANO-37

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes de API: aplicar responde com o plano aplicado e as Rotas existem; aplicar duas vezes responde igual; planejado sem descrição, sem categoria ou com valor zero responde 400 em cada campo (PLANO-36); excluir planejado de outro usuário responde 404; escrita em mês passado responde 400
- [ ] Gate check passes: `docker compose exec -T backend sh -c "python -m compileall -q -x venv . && python manage.py makemigrations --check --dry-run && python manage.py test --noinput"`

**Tests**: integration
**Gate**: build
**Commit**: `feat: expõe o ajuste do previsto, a aplicação e os gastos planejados`

---

### Phase 4: Interface da Partilha

### T13: Criar os serviços e tipos do planejamento no frontend

**What**: Chamadas novas em `src/services/salario.ts` e os tipos do plano do mês, dos padrões e do mapa.
**Where**: `src/services/salario.ts`
**Depends on**: T10, T12
**Reuses**: `apiClient` (AD-036), tipos existentes da gestão do salário
**Requirement**: PLANO-14

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Tipos com dinheiro em texto (AD-041) e datas `AAAA-MM-DD`
- [ ] Gate check passes: `npx tsc --noEmit -p . --incremental false`

**Tests**: none
**Gate**: build
**Commit**: `feat: cria os serviços do planejamento das partes`

---

### T14: Enviar o id das partes ao salvar o plano

**What**: `EditorDoPlano` guarda o `id` das partes vindas do plano salvo e o envia; partes de um modelo vão sem `id`.
**Where**: `src/components/salario/EditorDoPlano.tsx`
**Depends on**: T13
**Reuses**: `ParteInicial`
**Requirement**: PLANO-05

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes: editar o plano salvo envia o `id` de cada parte; escolher um modelo envia as partes sem `id`; parte nova adicionada no editor vai sem `id`
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick
**Commit**: `feat: envia o id das partes ao salvar o plano de divisão`

---

### T15: Criar o painel de padrões de gasto

**What**: `PadroesDeGasto.tsx` em `Sheet`: sugestões com aceitar, editar e recusar; padrões salvos com a média ao lado; estado vazio.
**Where**: `src/components/salario/PadroesDeGasto.tsx`
**Depends on**: T13
**Reuses**: `Sheet`, `MoneyInput`, `src/lib/dinheiro.ts`, `src/lib/erros.ts`
**Requirement**: PLANO-07, PLANO-09, PLANO-10, PLANO-11, PLANO-12

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes: aceitar envia o valor sugerido; editar envia o valor digitado; erro 400 aparece junto do campo com o valor preservado; recusar tira a sugestão; padrão salvo mostra "Média dos últimos 3 meses"; sem padrões nem sugestões mostra "Nenhum padrão no histórico. Crie um padrão para cada categoria que você quer acompanhar."
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick
**Commit**: `feat: cria o painel de padrões de gasto da Partilha`

---

### T16: Criar a linha de categoria do plano

**What**: `CategoriaDoPlano.tsx`: previsto editável, seletor de parte, certos por origem ao abrir, realizado e desvio em % no mês atual, e só leitura em mês passado.
**Where**: `src/components/salario/CategoriaDoPlano.tsx`
**Depends on**: T13
**Reuses**: `Select`, `MoneyInput`, Barra de rota (AZ-17)
**Requirement**: PLANO-04, PLANO-21, PLANO-24, PLANO-32

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes: mudar a parte chama o mapa; editar o previsto chama o ajuste; abrir mostra os certos separados por "Recorrente", "Cartão ou parcela" e "Pendente"; no mês atual mostra realizado e "Desvio de 15%"; em mês passado não há campo editável
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick
**Commit**: `feat: cria a linha de categoria do plano do mês`

---

### T17: Criar o cartão de parte do mês

**What**: `ParteDoMes.tsx`: valor da parte, soma dos previstos, livre, alerta de excesso e lista de categorias; e o grupo "Sem parte".
**Where**: `src/components/salario/ParteDoMes.tsx`
**Depends on**: T16
**Reuses**: `Alert` com listra (D-05), `CategoriaDoPlano`
**Requirement**: PLANO-14, PLANO-22, PLANO-23, PLANO-33, PLANO-34

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes: mostra valor, previsto e livre da parte; com excesso de R$ 120, mostra "O previsto passa desta parte em R$ 120,00. Mova categorias ou reduza previstos."; o grupo "Sem parte" mostra o total sem livre; parte com previsto zero mostra o realizado sem desvio
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick
**Commit**: `feat: cria o cartão de cada parte no plano do mês`

---

### T18: Criar o formulário de gasto planejado

**What**: `GastoPlanejadoForm.tsx`: diálogo com descrição, categoria e valor, e a exclusão de um gasto planejado.
**Where**: `src/components/salario/GastoPlanejadoForm.tsx`
**Depends on**: T13
**Reuses**: `Dialog`, `MoneyInput`, `src/lib/erros.ts`
**Requirement**: PLANO-35, PLANO-36, PLANO-37

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes: enviar com os três campos chama a API; campo vazio ou valor zero mostra o erro no campo sem enviar; erro do backend aparece no campo; excluir chama a API e fecha
- [ ] Gate check passes: `npx vitest run tests/salario`

**Tests**: unit
**Gate**: quick
**Commit**: `feat: cria o formulário de gasto planejado do mês`

---

### T19: Montar a seção Plano do mês na Partilha

**What**: `PlanoDoMes.tsx` com o seletor do mês, o total e a origem, o valor esperado, os cartões das partes, o botão "Aplicar nas Rotas", os estados travado, sem plano e só leitura, e a ligação com `GestaoDoSalario.tsx`.
**Where**: `src/components/salario/PlanoDoMes.tsx`
**Depends on**: T14, T15, T17, T18
**Reuses**: `CabecalhoDePagina`, seletor de período, `PadroesDeGasto`, `ParteDoMes`, `GastoPlanejadoForm`
**Requirement**: PLANO-14, PLANO-16, PLANO-17, PLANO-25, PLANO-26, PLANO-31

**Tools**:

- MCP: NONE
- Skill: NONE

**Done when**:

- [ ] Testes: sem plano salvo mostra "Salve um plano de divisão para planejar as partes."; total estimado mostra "Estimativa pela média dos últimos meses"; sem total pede o valor esperado e o envia; troca entre o mês atual e o seguinte; mês passado em só leitura; "Aplicar nas Rotas" chama a API e mostra o estado aplicado; recurso travado mostra o nome do recurso que falta
- [ ] Gate check passes: `npx tsc --noEmit -p . --incremental false && npm test`, `npm run lint` sem erros novos e `npm run build`

**Tests**: unit
**Gate**: build
**Commit**: `feat: monta a seção Plano do mês na Partilha`

---

## Phase Execution Map

```
Phase 1 → Phase 2 → Phase 3 → Phase 4

Phase 1:  T1, T2
Phase 2:  T3, T4, T5, T6, T7, T8, T9
Phase 3:  T10, T11, T12
Phase 4:  T13, T14, T15, T16, T17, T18, T19
```

Execution is strictly sequential - there is no intra-phase parallelism.

---

## Task Granularity Check

| Task | Scope | Status |
| ---- | ----- | ------ |
| T1: Modelos | 1 arquivo de modelos + migração gerada | ✅ Granular |
| T2: Ids das partes | 1 função + 1 campo do serializer | ⚠️ OK, coeso |
| T3: Padrões | 1 módulo novo | ✅ Granular |
| T4: Mapa | 2 funções no mesmo módulo | ⚠️ OK, coeso |
| T5: Total e certos | 3 funções no mesmo módulo | ⚠️ OK, coeso |
| T6: Montar rascunho | 1 função | ✅ Granular |
| T7: Aplicar | 1 função + leitura do aplicado | ⚠️ OK, coeso |
| T8: Ajuste e planejados | 3 funções pequenas | ⚠️ OK, coeso |
| T9: Realizado | 1 extensão de função | ✅ Granular |
| T10: Rotas dos padrões | 4 endpoints de um recurso | ⚠️ OK, coeso |
| T11: Mapa e plano do mês | 3 endpoints | ⚠️ OK, coeso |
| T12: Ajuste, aplicar, planejados | 4 endpoints | ⚠️ OK, coeso |
| T13: Serviços e tipos | 1 arquivo de serviços | ✅ Granular |
| T14 a T19 | 1 componente cada | ✅ Granular |

---

## Diagram-Definition Cross-Check

| Task | Depends On (task body) | Diagram Shows | Status |
| ---- | ---------------------- | ------------- | ------ |
| T1 | None | início da Fase 1 | ✅ Match |
| T2 | T1 | T1 → T2 | ✅ Match |
| T3 | T1 (Fase 1) | início de linha | ✅ Match |
| T4 | T2 (Fase 1) | início de linha | ✅ Match |
| T5 | T1 (Fase 1) | início de linha | ✅ Match |
| T6 | T3, T4, T5 | T3 → T6, T4 → T6, T5 → T6 | ✅ Match |
| T7 | T6 | T6 → T7 | ✅ Match |
| T8 | T7 | T7 → T8 | ✅ Match |
| T9 | T7 | T7 → T9 | ✅ Match |
| T10 | T3 (Fase 2) | sozinha | ✅ Match |
| T11 | T9 (Fase 2) | início de linha | ✅ Match |
| T12 | T11, T8 (Fase 2) | T11 → T12 | ✅ Match |
| T13 | T10, T12 (Fase 3) | início das linhas | ✅ Match |
| T14 | T13 | T13 → T14 | ✅ Match |
| T15 | T13 | T13 → T15 | ✅ Match |
| T16 | T13 | T13 → T16 | ✅ Match |
| T17 | T16 | T16 → T17 | ✅ Match |
| T18 | T13 | T13 → T18 | ✅ Match |
| T19 | T14, T15, T17, T18 | T14, T15, T17, T18 → T19 | ✅ Match |

---

## Test Co-location Validation

| Task | Code Layer Created/Modified | Matrix Requires | Task Says | Status |
| ---- | --------------------------- | --------------- | --------- | ------ |
| T1 | Modelos e migração | integration | integration | ✅ OK |
| T2 | Serviço do plano + serializer | integration | integration | ✅ OK |
| T3 a T9 | Serviços do plano | integration | integration | ✅ OK |
| T10 a T12 | Rotas da API | integration | integration | ✅ OK |
| T13 | Serviços e tipos (frontend) | none | none | ✅ OK |
| T14 a T19 | Componentes da Partilha | unit (frontend) | unit | ✅ OK |
