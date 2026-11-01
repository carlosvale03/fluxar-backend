# Planejamento das partes Validation

**Verdict: FAIL**
**Result**: FAIL

**Date**: 2026-11-01
**Spec**: `.specs/features/planejamento-das-partes/spec.md`
**Verifier**: independente (autor ≠ verificador), sensor leve

As 37 ACs e os 8 Edge Cases têm evidência em teste, e os valores asseridos batem com a spec. O veredito é FAIL por três motivos: três mutantes sobreviveram (no frontend, o aviso de excesso com R$ 0,00 e o desvio de categoria sem previsto; no backend, o mínimo de meses da PLANO-13 com 1 mês de histórico), a interface esconde as categorias "Sem parte" sem previsto (o usuário não consegue criar padrão, incluir gasto planejado nem dar uma parte a elas pelo plano) e os testes do frontend usam um contrato que o backend não devolve (`excess: null` e categorias sem previsto em `unassigned`).

## Diff ranges

| Repo | Branch | Range | Commits |
| ---- | ------ | ----- | ------- |
| fluxar-backend | `feat/planejamento-das-partes` | `docs/spec-planejamento-das-partes..feat/planejamento-das-partes` (HEAD `1b8b2c5`) | 14 (`6efdd9a` a `1b8b2c5`; código em `6efdd9a`, `f252f5d`, `00bc7ec`, `fdabb37`, `cb16cd1`, `2a5691d`, `f445452`, `64bafa5`, `d510157`, `2c12881`, `5b43ff7`, `6b4da6c`) |
| fluxar-frontend | `feat/planejamento-das-partes` | `development..feat/planejamento-das-partes` (HEAD `7bb9699`) | 7 (`ca2624a`, `17270e1`, `8bbdb93`, `93ebcb9`, `b9396cd`, `b337ddd`, `7bb9699`) |

## Gate

- Backend: `docker compose exec -T backend python manage.py test tests.salario --noinput` → 308 testes, OK.
- Frontend: `npx vitest run tests/salario` → 19 arquivos, 169 testes, OK.
- Nenhum teste pulado; nenhuma asserção antiga enfraquecida (T2 manteve os testes de `tests/salario` sem mudança de asserção).

## Task Completion

| Task | Status | Notes |
| ---- | ------ | ----- |
| T1 a T12 (backend) | ✅ Done | commits `6efdd9a` a `6b4da6c` |
| T13 a T19 (frontend) | ✅ Done | commits `ca2624a` a `7bb9699` |

## Evidência por AC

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

## Edge Cases

- [x] Categoria desativada ou excluída sai do mapa, dos padrões e dos planos: `test_planejamento_modelos.py:68` (exclusão apaga padrão, mapa, ajuste e planejado), `test_montar.py:171` (desativada fora do plano), `test_padroes.py:103`.
- [x] Subcategoria conta na principal: `test_padroes.py:65`, `test_realizado.py:68` (Feira em Mercado), `test_total_e_certos.py:123` (Aluguel em Casa).
- [x] Sem plano de divisão: "Salve um plano de divisão para planejar as partes." com atalho: FE `plano-do-mes.test.tsx:111`, `:120`, `:129`; `test_montar.py:233`; `test_api_aplicar_e_planejados.py:102`.
- [x] Salário novo depois de aplicar muda total e partes, não previstos nem Rotas: `test_aplicar.py:171`.
- [x] "Nenhum padrão no histórico. Crie um padrão para cada categoria que você quer acompanhar.": FE `padroes.test.tsx:154`.
- [x] Ajuste de saldo fora dos padrões, certos e realizado: `test_padroes.py:77`, `test_total_e_certos.py:45`, `:123`, `test_realizado.py:78`.
- [x] Mês fora do atual e do seguinte: 400 "Só o mês atual e o seguinte podem ser planejados.": `test_api_plano_do_mes.py:188`, `test_api_aplicar_e_planejados.py:238` (previsto, aplicar, incluir e excluir planejado).
- [x] Objeto de outro usuário responde como inexistente: `test_api_padroes.py:151` (404), `test_api_plano_do_mes.py:134`, `:147` (400 "Parte/Categoria não encontrada."), `test_api_aplicar_e_planejados.py:151`, `:221` (404), `test_ids_das_partes.py:99`.

## Discrimination Sensor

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
**Result**: 5 de 8 mortos; sobreviveram B2, F1 e F2 - FAIL ❌

## Code Quality

| Principle | Status |
| --------- | ------ |
| Minimum code / surgical changes | ✅ |
| No scope creep | ✅ |
| Matches patterns (serviços em `salario/`, `OwnedPrimaryKeyRelatedField`, `ParametrosConhecidosMixin`, logs só com ids) | ✅ |
| Spec-anchored outcome check (asserted values match spec) | ✅ no backend; ⚠️ no frontend, fixtures fora do contrato (gap 4) |
| Per-layer coverage (domínio 1:1; rotas com caminho feliz, borda e erro) | ✅ |
| Every test maps to a spec requirement | ✅ |
| Documented guidelines followed: `.specs/STATE.md` (AD-010, AD-019, AD-022, AD-041, AD-056, AD-058, AD-059) | ⚠️ AD-058 promete um aviso que não existe (gap 5) |

## Gaps ranqueados

1. **Major - mutante F1 sobrevivente (PLANO-22).** `ParteDoMes.tsx:86` decide o aviso por `excess > 0`, mas o teste `parte-do-mes.test.tsx:47` usa `excess: null` (fixture em `parte-do-mes.test.tsx:31`), enquanto o backend devolve `'0.00'` quando não há excesso (`salario/planejamento.py:339`). Com `>= 0`, toda parte sem excesso mostraria "O previsto passa desta parte em R$ 0,00." e nenhum teste quebra. Correção: fixture com `excess: "0.00"` e um teste "parte sem excesso não mostra o aviso" com o valor que a API devolve.
2. **Major - mutante F2 sobrevivente (PLANO-34).** Nenhum teste do frontend renderiza uma categoria com realizado e `deviation: null`; `parte-do-mes.test.tsx:82` usa `categories: []`. Correção: em `categoria-do-plano.test.tsx`, categoria com `forecast: "0.00"`, `spent: "80.00"`, `deviation: null` mostra "Realizado" e nenhum "Desvio de".
3. **Major - categorias "Sem parte" sem previsto somem da interface (PLANO-04, PLANO-09, PLANO-35).** O backend só manda em `unassigned.categories` as com previsto > 0 (`salario/planejamento.py:343`), e o `PlanoDoMes.tsx:174` monta a lista de categorias do painel de padrões e do formulário de gasto planejado a partir do plano. Uma categoria sem classe correspondente e sem padrão (ex.: Presentes no 50/30/20) não aparece para criar padrão, para incluir gasto planejado nem para ganhar uma parte; o botão "Mostrar as categorias sem previsto" (`ParteDoMes.tsx:147`) nunca recebe dados reais. Correção: o backend manda todas as "Sem parte" em `unassigned.categories` e soma no total só as com previsto (ou um campo à parte para elas), ou a interface busca as categorias de despesa pelo serviço de categorias; teste de API e de tela com uma categoria "Sem parte" e previsto zero.
4. **Minor - fixtures do frontend fora do contrato da API.** Além do gap 1, `parte-do-mes.test.tsx:97` alimenta "Viagem" com previsto zero em `unassigned`, o que o backend não envia hoje. Correção: alinhar as fixtures ao que `montar` devolve (ou o contrato ao gap 3) e manter um teste de contrato entre `src/types/salario.ts` e `planejamento.montar`.
5. **Minor - AD-058 promete um aviso que não existe.** O trade-off da AD-058 diz que "a interface avisa quando os certos passam do previsto"; a spec não exige isso em nenhuma AC, e o teste `test_aplicar.py:125` confirma que, aplicado, um certo de R$ 600 deixa o previsto em R$ 400. Sem o aviso, PLANO-19 (os certos são o piso) deixa de valer em silêncio depois de aplicar. Correção: implementar o aviso na `CategoriaDoPlano` quando `certain_total > forecast` (com teste) ou corrigir o texto da AD-058. Relacionado: com a Rota editada para zero na tela de Rotas, a Rota com limite zero fica até a próxima aplicação (`test_aplicar.py:136`); a spec fala em excluir quando o previsto vai a zero, e o caminho pela tela de Rotas não exclui na hora.
6. **Major - mutante B2 sobrevivente (PLANO-13).** `test_padroes.py:113` usa 2 meses, valor em que o mínimo fixo (2) e o mínimo pela quantidade coincidem. O mutante B2 (mínimo fixo em 2) sobreviveu: com 1 mês completo de histórico, uma categoria com gasto nesse mês deveria ser sugerida e não é. Correção: teste com a primeira transação em outubro (1 mês na janela) que sugere a categoria com gasto em outubro.
7. **Spec-precision - "sem histórico" (PLANO-17).** A implementação trata como "sem histórico" a média de salário zero (`salario/planejamento.py:171`), inclusive com despesas no histórico (`test_total_e_certos.py:78`). Coerente com SALARIO-53, mas a spec não define; registrar na spec.
8. **Spec-precision - compra no cartão avulsa (PLANO-20).** O Problem Statement lista "compras no cartão" entre os certos; a PLANO-20 exige recorrente, parcela ou pendente. A implementação deixa fora a compra avulsa efetivada (`salario/planejamento.py:196`); como as compras ficam pendentes até a fatura ser paga (`accounts/faturas.py:248`), a compra avulsa conta até o pagamento e sai depois, o que muda o previsto de um mês passado. Registrar a regra na spec.
9. **Spec-precision - decisões de API não escritas na spec.** Aplicar sem plano de divisão responde 400 com `detail` (`test_api_aplicar_e_planejados.py:102`); `DELETE` de padrão inexistente responde 200; as escritas devolvem o plano do mês em vez de 204. São coerentes com o resto da API, mas só estão no código; registrar no design.

## Interpretações dos autores avaliadas

- **PLANO-30/27 (Rota que vai a zero):** aceita. No rascunho só a categoria com ajuste zero perde a Rota, o que protege as Rotas manuais (PLANO-27); no aplicado, a Rota é o previsto (AD-058), então limite zero exclui na reaplicação. A Rota manual de categoria sem previsto vira previsto depois de aplicar e aparece em "Sem parte"; isso decorre da AD-058 e não contraria a PLANO-27, porque a Rota não muda. Ver a ressalva da tela de Rotas no gap 5.
- **PLANO-20/21 (cartão):** aceita como leitura literal da PLANO-20, com a imprecisão do gap 8.
- **PLANO-17 ("sem histórico" = média zero):** aceita, com o gap 7.
- **API (400 sem plano, DELETE 200, escritas devolvem o plano):** aceitas, com o gap 9.
- **Aviso de certos acima do previsto (AD-058):** a spec não exige; o desencontro é entre a AD-058 e o código (gap 5).

## Requirement Traceability Update

| Requirement | Previous Status | New Status |
| ----------- | --------------- | ---------- |
| PLANO-01 a PLANO-03, PLANO-05 a PLANO-08, PLANO-10 a PLANO-12, PLANO-14 a PLANO-21, PLANO-24 a PLANO-33, PLANO-36, PLANO-37 | Implementing | ✅ Verified |
| PLANO-13, PLANO-22, PLANO-34 | Implementing | ❌ Needs Fix (mutantes B2, F1, F2) |
| PLANO-04, PLANO-09, PLANO-35 | Implementing | ❌ Needs Fix (gap 3) |

## Summary

**Overall**: ❌ Not Ready

**Spec-anchored check**: 37 de 37 ACs com evidência e valores da spec; 3 lacunas de precisão da spec (gaps 7, 8, 9).
**Sensor**: 5 de 8 mortos; sobreviveram B2, F1 e F2
**Gate**: backend 308 OK; frontend 169 OK.

**Next steps**: corrigir os gaps 1, 2, 3 e 6 (testes do frontend, lista de categorias "Sem parte" e teste de 1 mês de histórico), decidir o gap 5 e reverificar.
