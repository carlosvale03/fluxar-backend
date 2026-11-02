# Plano do mês intuitivo Validation

## Validation: plano-do-mes-intuitivo - PASS

**Date**: 2026-11-01
**Spec**: `.specs/features/plano-do-mes-intuitivo/spec.md` (PMES-01 a PMES-62)
**Diff range**: backend `f005607..d4c8537` (17 commits); frontend `946ef87..808e99c` (20 commits; o último, `808e99c fix: limita a altura do fluxo do salário ao bloco dele`, chegou durante a verificação e teve `fluxo-do-salario.test.tsx` e `plano-do-mes.test.tsx` rodados de novo: 22 de 22 passam)
**Verifier**: subagente independente (autor ≠ verificador), versão leve pedida pelo usuário

Caminhos abaixo: `tests/salario/...py` é do `fluxar-backend`; `fluxar-frontend/tests/salario/...` é do frontend.

---

## Task Completion

| Task | Status | Notes |
| ---- | ------ | ----- |
| T1, T3 a T26 | ✅ Done | Todas marcadas `[x]` no `tasks.md`, com o gate de cada uma |
| T2 | ✅ Dispensada | Commit `672419e`: as categorias já guardam a data de criação |
| PMES-22 | ✅ Inline | Commit `24757f1`, fora das tarefas, como na rastreabilidade |

---

## Spec-Anchored Acceptance Criteria

### P1: Salário do mês escolhido pelo usuário

| AC | Spec-defined outcome | `file:line` + assertion | Result |
| -- | -------------------- | ----------------------- | ------ |
| PMES-01 | Receitas efetivadas e pendentes, sem ajuste, de 1º do mês anterior ao fim do mês, data decrescente, com data, descrição, conta, categoria e valor | `tests/salario/test_entradas.py:54` - `janela(2026, 11) == (2026-10-01, 2026-11-30)`; `tests/salario/test_entradas.py:58` - pendente primeiro, 01/10 por último, exclui ajuste, despesa, 30/09, 01/12 e outro usuário; `tests/salario/test_api_entradas.py:58` - datas `['2026-10-30','2026-10-30','2026-10-06']` e o item completo; `fluxar-frontend/tests/salario/entradas-do-mes.test.tsx:86` - ordem `["Freela","Bolsa IC","Vale alimentação","Emprego"]`, "06/10/2026", "Banco Azul", "Salário", "R$ 3.191,42" | ✅ PASS |
| PMES-02 | Marcar/desmarcar atualiza a soma na hora | `fluxar-frontend/tests/salario/entradas-do-mes.test.tsx:121` - soma "R$ 7.628,42" e depois "R$ 3.628,42" | ✅ PASS |
| PMES-03 | Confirmar grava a escolha e o total é a soma dos valores atuais | `tests/salario/test_entradas.py:178` - entradas gravadas e `entradas_confirmadas_em` preenchido; `tests/salario/test_api_entradas.py:113` - 200 com `('4437.00','entradas')`; `fluxar-frontend/tests/salario/entradas-do-mes.test.tsx:131` - PUT com `transactions: ["t-bolsa","t-emprego"]` | ✅ PASS |
| PMES-04 | UI "Conta em {mês de ano}" desabilitada; API 400 "Esta entrada já conta em {mês de ano}." | `tests/salario/test_api_entradas.py:124` - 400 `{'transactions': ['Esta entrada já conta em novembro de 2026.']}`; `tests/salario/test_entradas.py:150` - recusa e nada gravado; `tests/salario/test_api_entradas.py:84` - `used_in` `{2026, 11}` ao abrir outubro; `fluxar-frontend/tests/salario/entradas-do-mes.test.tsx:146` - "Conta em outubro de 2026", caixa desabilitada | ✅ PASS |
| PMES-05 | Primeira vez: receitas de salário no mês ou nos 7 últimos dias do anterior, não usadas | `tests/salario/test_entradas.py:81` - sugeridas `{bolsa, vale, dia_25}`; 24/10 e Prêmio de fora; `tests/salario/test_entradas.py:93` - `(4437.00, 'sugestao')` | ✅ PASS |
| PMES-06 | Meses seguintes: mesma categoria e conta, a até 10 dias da mesma data, não usada | `tests/salario/test_entradas.py:109` - só `('Bolsa IC', 28/11)`; outra conta, outra categoria e 11 dias de fora; `tests/salario/test_entradas.py:120` - dia 31; `tests/salario/test_entradas.py:139` - a já usada não é sugerida | ✅ PASS |
| PMES-07 | Total pelas sugeridas com "Sugestão: confirme as entradas" | `tests/salario/test_montar_entradas.py:56` - `('4437.00','sugestao',False)`; `fluxar-frontend/tests/salario/total-do-mes.test.tsx:81` - "R$ 4.437,00" e a nota "Sugestão: confirme as entradas" | ✅ PASS |
| PMES-08 | Junto do total, cada entrada com descrição, data e valor | `tests/salario/test_montar_entradas.py:40` - `incomes` com `('Bolsa IC','2026-10-30','4000.00')`; `fluxar-frontend/tests/salario/total-do-mes.test.tsx:88` - item "Bolsa IC" com "30/10" e "R$ 4.000,00" | ✅ PASS |
| PMES-09 | Entrada escolhida excluída sai da escolha e o total é recalculado | `tests/salario/test_entradas.py:214` - depois de `bolsa.delete()`, `(500.00, 'entradas', [vale])` | ✅ PASS |
| PMES-10 | Valor editado entra no total | `tests/salario/test_entradas.py:214` - vale para 500 dá `(4500.00, 'entradas')` | ✅ PASS |
| PMES-11 | Sem entrada: "Escolha as entradas que pagam {mês}." com "Escolher entradas" e "Ainda não recebi: informar valor esperado" | `tests/salario/test_montar_entradas.py:78` - `(None, None, [], False)`; `fluxar-frontend/tests/salario/total-do-mes.test.tsx:107` - os três textos exatos | ✅ PASS |
| PMES-12 | Com entrada, ignora o valor esperado e mostra "O valor esperado deixou de contar porque o mês já tem entradas." | `tests/salario/test_montar_entradas.py:100` - `('4000.00','entradas','3000.00',True)`; `tests/salario/test_entradas.py:237`; `fluxar-frontend/tests/salario/total-do-mes.test.tsx:141` - o texto exato | ✅ PASS |
| PMES-13 | Média só como dica "Média dos últimos meses: R$ X" | `tests/salario/test_montar_entradas.py:88` - `salary_average '3200.00'` e total nulo; `fluxar-frontend/tests/salario/total-do-mes.test.tsx:132` - "Média dos últimos meses: R$ 4.703,69" fora do total | ✅ PASS |
| PMES-14 | Mês anterior: entradas sem permitir mudar | `tests/salario/test_api_entradas.py:157` - PUT em outubro dá 400 "Só o mês atual e o seguinte podem ser planejados."; `fluxar-frontend/tests/salario/entradas-do-mes.test.tsx:183` - caixas desabilitadas, sem "Confirmar entradas"; `fluxar-frontend/tests/salario/plano-do-mes.test.tsx:339` - "Ver entradas" | ✅ PASS |

### P1: Categorias nos potes, definidas uma vez

| AC | Spec-defined outcome | `file:line` + assertion | Result |
| -- | -------------------- | ----------------------- | ------ |
| PMES-15 | Sem escolha gravada = "A distribuir", fora do previsto de todos os potes | `tests/salario/test_a_distribuir.py:54` - Casa em `to_distribute`, `part None`, Necessidades `forecast_total '0.00'` | ✅ PASS |
| PMES-16 | Topo, antes dos potes; "A distribuir ({n})"; com previsto primeiro; "Mais {n} sem previsto" | `tests/salario/test_a_distribuir.py:68` - Casa e Pets primeiro; `fluxar-frontend/tests/salario/a-distribuir.test.tsx:60` - heading "A distribuir (3)"; `fluxar-frontend/tests/salario/a-distribuir.test.tsx:66` - `["Casa","Lanche"]` e "Mais 1 sem previsto"; `fluxar-frontend/tests/salario/plano-do-mes.test.tsx:155` - blocos `["etapas","total","a-distribuir","potes","fora-dos-potes"]` | ✅ PASS |
| PMES-17 | "Sugerido: {pote}" com "Aceitar", ou "Sem sugestão" | `tests/salario/test_a_distribuir.py:54` - `suggested_part` Necessidades e Pets nulo; `fluxar-frontend/tests/salario/a-distribuir.test.tsx:80` - "Sugerido: Necessidades" e PUT com `p-nec`; `fluxar-frontend/tests/salario/a-distribuir.test.tsx:91` - "Sem sugestão" sem botão | ✅ PASS |
| PMES-18 | "Aceitar sugestões" grava as com sugestão e deixa as sem sugestão | `tests/salario/test_a_distribuir.py:80` - gravadas = principais − Pets, Casa→Necessidades, Lazer→Diversão, idempotente; `tests/salario/test_api_sugestoes_e_assistente.py:46` - 200 `{'accepted': N}`; `fluxar-frontend/tests/salario/a-distribuir.test.tsx:106` - POST na rota | ✅ PASS |
| PMES-19 | Nome ou "Mudar de pote" abre os potes na ordem do plano, mais "Fora dos potes", com o atual marcado | `fluxar-frontend/tests/salario/escolha-do-pote.test.tsx:53` - opções na ordem com "Fora dos potes" no fim e `aria-selected` no atual; `fluxar-frontend/tests/salario/a-distribuir.test.tsx:121` - o nome abre; `fluxar-frontend/tests/salario/categoria-do-plano.test.tsx:167` - "Mudar de pote" abre com o atual marcado | ✅ PASS |
| PMES-20 | Grava a escolha para todos os meses e mostra "Salvo para os próximos meses." | `fluxar-frontend/tests/salario/escolha-do-pote.test.tsx:85` - PUT e `toast.success("Salvo para os próximos meses.")`; `tests/salario/test_a_distribuir.py:101` - parte nula vai para "Fora dos potes"; `tests/salario/test_mapa.py:151` | ✅ PASS (o mapa é por gestão, sem mês; não há teste que abra dezembro depois de mover, ver lacuna 4) |
| PMES-21 | "Adicionar categorias" lista as que não estão no pote; escolher move | `fluxar-frontend/tests/salario/pote-do-mes.test.tsx:171` - lista `["Lanche","Mercado","Pet"]` e PUT `{cat-lanche, p-div}` | ✅ PASS (testado só no pote vazio; ver lacuna 5) |
| PMES-22 | Aviso antes de salvar: "As categorias voltam para A distribuir com as sugestões do novo modelo." | `fluxar-frontend/tests/salario/troca-de-modelo.test.tsx:12` - a nota com o texto exato; `tests/salario/test_a_distribuir.py:132` - o mapa é apagado na troca | ✅ PASS |
| PMES-23 | Categoria nova em "A distribuir" com a marca "Nova" | `tests/salario/test_a_distribuir.py:117` - `is_new` só para a criada depois da primeira gravação; `fluxar-frontend/tests/salario/a-distribuir.test.tsx:99` - "Nova" só em Lanche | ✅ PASS |
| PMES-24 | Teclado, foco visível, nome da categoria e do pote lidos | `fluxar-frontend/tests/salario/escolha-do-pote.test.tsx:105` - setas e Enter gravam `p-lib`; `fluxar-frontend/tests/salario/escolha-do-pote.test.tsx:53` - foco no atual, listbox "Pote de Lanche" | ⚠️ Parcial: o anel de foco visível não é afirmado (lacuna 3) |

### P1: Potes numa coluna, sem ruído

| AC | Spec-defined outcome | `file:line` + assertion | Result |
| -- | -------------------- | ----------------------- | ------ |
| PMES-25 | Uma coluna, na ordem do plano, linha-resumo com nome, valor, previsto e livre | `fluxar-frontend/tests/salario/pote-do-mes.test.tsx:84` - "R$ 2.000,00", "Previsto R$ 500,00", "Livre R$ 1.500,00"; `fluxar-frontend/tests/salario/plano-do-mes.test.tsx:155` - coluna `flex-col` | ✅ PASS |
| PMES-26 | "Passa R$ X" no lugar do livre, em alerta, aberto | `fluxar-frontend/tests/salario/pote-do-mes.test.tsx:109` - `aria-expanded true`, "Passa R$ 163,54", sem "Livre" | ✅ PASS |
| PMES-27 | Clicar abre/fecha; linha com nome, previsto editável e "Mudar de pote" | `fluxar-frontend/tests/salario/pote-do-mes.test.tsx:133` | ✅ PASS |
| PMES-28 | Sem gasto: só o previsto, sem realizado, barra ou desvio | `fluxar-frontend/tests/salario/categoria-do-plano.test.tsx:231` - sem "Realizado", "Desvio de", meter ou progressbar | ✅ PASS |
| PMES-29 | Com gasto: realizado e desvio na linha | `fluxar-frontend/tests/salario/categoria-do-plano.test.tsx:215` - "R$ 460,00" e "Desvio de 15%" | ✅ PASS |
| PMES-30 | Pote com gasto: realizado e barra; sem gasto, nada | `fluxar-frontend/tests/salario/pote-do-mes.test.tsx:154` - img "Realizado: R$ 460,00 de R$ 400,00, 15% acima do limite"; `fluxar-frontend/tests/salario/pote-do-mes.test.tsx:147` - sem os dois | ✅ PASS |
| PMES-31 | Pote vazio: "Nenhuma categoria neste pote." com "Adicionar categorias" | `fluxar-frontend/tests/salario/pote-do-mes.test.tsx:171` | ✅ PASS |
| PMES-32 | "Fora dos potes" com previsto > 0 num grupo recolhido depois dos potes, com o total | `tests/salario/test_a_distribuir.py:101` - `['Casa']`, `forecast_total '500.00'`; `fluxar-frontend/tests/salario/fora-dos-potes.test.tsx:41` - `aria-expanded false`, "Total previsto R$ 150,00" | ✅ PASS |
| PMES-33 | Nome da categoria mostra os certos por origem e os planejados | `fluxar-frontend/tests/salario/categoria-do-plano.test.tsx:179` - listas "Recorrente", "Cartão ou parcela", "Pendente", "Gastos planejados" | ✅ PASS |
| PMES-34 | Excesso com fundo tingido e ícone, sem borda só na lateral | `fluxar-frontend/tests/salario/pote-do-mes.test.tsx:123` - `bg-warn/12`, svg, zero `border-l-` | ✅ PASS |

### P1: Previsto recalculado todo mês

| AC | Spec-defined outcome | `file:line` + assertion | Result |
| -- | -------------------- | ----------------------- | ------ |
| PMES-35 | Média dos 3 meses completos, zero no mês sem gasto, para cima no real, com gasto em ≥ 2 (ou em todos com menos histórico) | `tests/salario/test_padroes.py:59` - 300/0/401 dá `234.00`; `tests/salario/test_padroes.py:112` - 1 de 3 dá zero; `tests/salario/test_padroes.py:130` - 2 meses de histórico exigem os 2; `tests/salario/test_padroes.py:43` - janela agosto a outubro | ✅ PASS |
| PMES-36 | Previsto = ajuste, ou max(média, certos) + planejados | `tests/salario/test_previsto_do_mes.py:61` - `234.00 'media'`; `tests/salario/test_previsto_do_mes.py:74` - `300.00 'certos'`; `tests/salario/test_previsto_do_mes.py:81` - `180.00 'ajuste'` | ✅ PASS |
| PMES-37 | Mês não planejado recalcula sem ajuste de outro mês | `tests/salario/test_previsto_do_mes.py:98` - dezembro `('301.00','media')` com janela set a nov | ✅ PASS |
| PMES-38 | "Usar R$ X de {mês anterior}" quando a Rota anterior difere | `tests/salario/test_previsto_do_mes.py:112` - `last_month {2026, 10, '250.00'}`; `tests/salario/test_previsto_do_mes.py:119` - nulo sem Rota ou igual; `fluxar-frontend/tests/salario/categoria-do-plano.test.tsx:119` - botão "Usar R$ 250,00 de outubro" | ✅ PASS |
| PMES-39 | Clicar grava X como ajuste só do mês planejado | `tests/salario/test_previsto_do_mes.py:128` - novembro `250.00 'ajuste'`, dezembro `234.00`, sem Rota; `fluxar-frontend/tests/salario/categoria-do-plano.test.tsx:119` - PUT `forecast` com `value "250.00"` | ✅ PASS |
| PMES-53 | Origem abaixo do nome: os 4 textos | `fluxar-frontend/tests/salario/categoria-do-plano.test.tsx:95` - "Média de ago a out", "Certos do mês", "Ajustado neste mês", "Sem média: gasto em menos de 2 dos 3 meses" | ✅ PASS |
| PMES-54 | Painel só consulta: média, os 3 meses e o pote, sem campo | `tests/salario/test_padroes.py:163`; `tests/salario/test_api_padroes.py:48`; `fluxar-frontend/tests/salario/padroes.test.tsx:88` - "Média do mês R$ 234,00"; `fluxar-frontend/tests/salario/padroes.test.tsx:124` - sem textbox nem botões | ✅ PASS |
| PMES-55 | Sem padrões salvos nem recusas; escrita responde 404 | `tests/salario/test_api_padroes.py:101` - PUT, DELETE e dismiss dão 404; `tests/salario/test_padroes.py:212` - as tabelas não existem | ✅ PASS |

### P1: Tela que se lê de relance

| AC | Spec-defined outcome | `file:line` + assertion | Result |
| -- | -------------------- | ----------------------- | ------ |
| PMES-56 | Etapas "Entradas", "Potes", "Aplicar" com concluída, da vez ou pendente | `fluxar-frontend/tests/salario/etapas-do-mes.test.tsx:72`, `:83`, `:123` - `data-estado` e `aria-current="step"` | ✅ PASS |
| PMES-57 | Fluxo das entradas aos potes, fitas proporcionais, rótulo para leitor de tela | `fluxar-frontend/tests/salario/fluxo-do-salario.test.tsx:45` - rótulo exato com cada entrada e pote; `fluxar-frontend/tests/salario/fluxo-do-salario.test.tsx:71` - a fita maior é a de Necessidades; `fluxar-frontend/tests/salario/total-do-mes.test.tsx:107` - sem total, sem fluxo | ✅ PASS |
| PMES-58 | Abaixo de 768px, barra de 100% com os mesmos potes e valores | `fluxar-frontend/tests/salario/fluxo-do-salario.test.tsx:89` - sem svg, "Divisão do salário: Necessidades 55%, ..." e os valores | ✅ PASS |
| PMES-59 | Quadrado tingido com ícone; nome 15px/600; linha ≥ 56px; neutro com inicial | `fluxar-frontend/tests/salario/categoria-do-plano.test.tsx:70` - `data-icone`, cor e 15%; `fluxar-frontend/tests/salario/categoria-do-plano.test.tsx:79` - "L" e `text-fg-secondary`; `fluxar-frontend/tests/salario/categoria-do-plano.test.tsx:89` - `text-[15px] font-semibold`; `tests/salario/test_previsto_do_mes.py:157` | ⚠️ Parcial: a altura mínima de 56px (`min-h-14` em `CategoriaDoPlano.tsx`) não é afirmada (lacuna 2) |
| PMES-60 | Nível do previsto na cor do pote, limitado a 100%, alerta quando passa | `fluxar-frontend/tests/salario/pote-do-mes.test.tsx:99` - `data-nivel 25` e `corDaParte(1)`; `fluxar-frontend/tests/salario/pote-do-mes.test.tsx:109` - `data-nivel 100` e `bg-warn` | ✅ PASS |
| PMES-61 | Barra fixa com previsto total, livre total, potes que passam e aplicar/selo | `fluxar-frontend/tests/salario/barra-de-acao.test.tsx:72` - "Previsto R$ 1.998,90 de R$ 4.437,00", "Livre R$ 2.438,10", "1 pote passa do valor"; `fluxar-frontend/tests/salario/plano-do-mes.test.tsx:155` - a barra é o último filho da coluna | ⚠️ Parcial: o `sticky` não é afirmado (lacuna 1) |
| PMES-62 | Movimento reduzido: sem animação | `fluxar-frontend/tests/salario/fluxo-do-salario.test.tsx:108` - nenhuma classe `animate-`; `fluxar-frontend/tests/salario/plano-do-mes.test.tsx:187` - nenhum `animate-az-` nem `animation-delay` | ✅ PASS |

### P1: Assistente da primeira vez

| AC | Spec-defined outcome | `file:line` + assertion | Result |
| -- | -------------------- | ----------------------- | ------ |
| PMES-40 | Primeira vez abre o assistente com 3 passos e "Passo N de 3" | `fluxar-frontend/tests/salario/assistente.test.tsx:124` - "Passo 1 de 3", `["1Entradas","2Categorias nos potes","3Previstos"]`; `tests/salario/test_previsto_do_mes.py:170` a `:184` - `first_time` e o que o tira | ✅ PASS |
| PMES-41 | Passo 1 só avança com entradas confirmadas ou valor esperado | `fluxar-frontend/tests/salario/assistente.test.tsx:143` - "Continuar" desabilitado até confirmar; `fluxar-frontend/tests/salario/assistente.test.tsx:159` - o valor informado libera | ✅ PASS |
| PMES-42 | Passo 2 mostra "A distribuir" com "Aceitar sugestões" | `fluxar-frontend/tests/salario/assistente.test.tsx:167` - "Passo 2 de 3", "A distribuir (1)", POST da rota | ✅ PASS |
| PMES-43 | Passo 3 mostra os previstos com a origem | `fluxar-frontend/tests/salario/assistente.test.tsx:181` - "Média de ago a out" e "R$ 400,00" | ✅ PASS |
| PMES-44 | "Fazer depois" fecha, mantém o gravado e mostra o plano | `fluxar-frontend/tests/salario/assistente.test.tsx:197`; `tests/salario/test_api_sugestoes_e_assistente.py:73` - `{'first_time': False}` | ✅ PASS |
| PMES-45 | Concluir mostra "Configuração salva. Nos próximos meses é só conferir e aplicar." | `fluxar-frontend/tests/salario/assistente.test.tsx:209` - o texto exato | ✅ PASS |

### P2: Conferir e aplicar o mês

| AC | Spec-defined outcome | `file:line` + assertion | Result |
| -- | -------------------- | ----------------------- | ------ |
| PMES-46 | Lista do que falta, cada item levando ao lugar | `fluxar-frontend/tests/salario/etapas-do-mes.test.tsx:72`, `:83`, `:94` - "Confirme as entradas", "3 categorias a distribuir", "Diversão passa R$ 163,54"; `fluxar-frontend/tests/salario/etapas-do-mes.test.tsx:101` - `onIrPara` com cada bloco | ✅ PASS |
| PMES-47 | "Pronto para aplicar" com "Aplicar nas Rotas" como única ação em destaque | `fluxar-frontend/tests/salario/barra-de-acao.test.tsx:82` - dourados `["Aplicar nas Rotas"]` | ✅ PASS |
| PMES-48 | Prévia "Vai criar {N} Rotas e atualizar {M}" com "Confirmar" e "Cancelar" | `fluxar-frontend/tests/salario/barra-de-acao.test.tsx:98` - "Vai criar 2 Rotas e atualizar 1"; `tests/salario/test_previsto_do_mes.py:147` - `{'create': 2, 'update': 1}` | ✅ PASS |
| PMES-49 | "Aplicado nas Rotas em {data}. As mudanças vão direto para as Rotas." | `fluxar-frontend/tests/salario/barra-de-acao.test.tsx:110` - o texto com 01/11/2026 e sem o botão | ✅ PASS |

### P2: Um valor de salário na Partilha

| AC | Spec-defined outcome | `file:line` + assertion | Result |
| -- | -------------------- | ----------------------- | ------ |
| PMES-50 | Com entradas confirmadas: "Com o salário de {mês} (R$ X)" | `tests/salario/test_referencias.py:173` - `month_salary {2026, 11, '4437.00'}`; `fluxar-frontend/tests/salario/salario-do-mes.test.tsx:71` - texto e Necessidades "R$ 2.440,35" | ✅ PASS |
| PMES-51 | Sem confirmadas: salário recebido mais recente | `tests/salario/test_referencias.py:181` - `month_salary` nulo com só sugestão; `fluxar-frontend/tests/salario/salario-do-mes.test.tsx:83` - "Com o salário recebido (R$ 437,00)" | ✅ PASS |
| PMES-52 | "Potes" nos textos da Partilha | `fluxar-frontend/tests/salario/potes.test.tsx:107` - nenhum texto visível casa com "parte" | ✅ PASS |

**Status**: 62 de 62 ACs com evidência `file:line`; 3 parciais em detalhes de CSS (PMES-24, PMES-59, PMES-61), sem nenhum AC sem teste.

---

## Edge Cases

- [x] Receita de outro usuário responde como inexistente: `tests/salario/test_api_entradas.py:142`
- [x] Fora da janela, 400 "A entrada não está na janela do mês.": `tests/salario/test_api_entradas.py:136`, `tests/salario/test_entradas.py:194`
- [x] Confirmar vazio apaga a escolha: `tests/salario/test_entradas.py:201`
- [x] Pendente que vira efetivada mantém o valor: `tests/salario/test_entradas.py:226`
- [~] Categoria distribuída desativada sai do pote: `tests/salario/test_montar.py:192`; não há afirmação de que ela fica fora de `to_distribute` (lacuna 6)
- [x] Sem plano de divisão, sem assistente: `fluxar-frontend/tests/salario/plano-do-mes.test.tsx:220`
- [~] Escolha mudada num mês aplicado não muda previstos nem Rotas: coberto pela regra herdada da spec `planejamento-das-partes`; sem teste novo específico
- [x] Recurso travado, rotas novas respondem 403: `tests/salario/test_api_entradas.py:169`, `tests/salario/test_api_sugestoes_e_assistente.py:97`

---

## Discrimination Sensor

Scratch isolado: backend copiado para `/tmp/sensor` dentro do container; frontend num `git worktree` temporário com junction do `node_modules`. Nada foi editado nas árvores reais.

| Mutation | File:line | Description | Killed? |
| -------- | --------- | ----------- | ------- |
| 1 | `salario/entradas.py:45` | `DIAS_DO_MES_ANTERIOR = 7` → `0` (primeira sugestão sem os últimos dias do mês anterior) | ✅ Killed: 3 falhas (`test_entradas.py` PrimeiraSugestaoTests x2, `test_montar_entradas.py` sugestão) |
| 2 | `salario/padroes.py:99` | `com_gasto >= minimo` → `com_gasto >= 1` (média com gasto em só 1 mês) | ✅ Killed: 3 falhas (`test_padroes.py` x2, `test_previsto_do_mes.py` sem média) |
| 3 | `salario/planejamento.py:396` | Categoria "A distribuir" somada no previsto do pote sugerido | ✅ Killed: 2 falhas (`test_a_distribuir.py` PMES-15 e troca de modelo) |
| 4 | `fluxar-frontend/src/components/salario/PoteDoMes.tsx:200` | Tira o `Math.min(..., 1)` do nível do pote (sem limite de 100%) | ✅ Killed: `pote-do-mes.test.tsx` "Diversão ... nível em alerta" falha (`data-nivel` diferente de 100) |

**Sensor depth**: lightweight (4 mutações, pedido do usuário)
**Result**: 4/4 killed - PASS

Isolamento conferido: `git status --porcelain` do backend vazio antes e depois; do frontend `?? AGENTS.md` antes e depois; `git worktree list` só com a árvore principal; `/tmp/sensor` removido do container.

---

## Code Quality (amostra)

| Principle | Status |
| --------- | ------ |
| Minimum code | ✅ |
| Surgical changes | ✅ (testes antigos reescritos com o motivo nos commits, AD-060, AD-061, AD-063) |
| No scope creep | ✅ ("Fazer depois" grava `assistente_concluido_em`, previsto no `design.md` linha 258) |
| Matches patterns | ✅ |
| Spec-anchored outcome check | ✅ textos e valores exatos da spec nas asserções |
| Per-layer Coverage Expectation | ✅ domínio 1:1 com os ACs; rotas novas com caminho feliz, 400, 403 e 401 |
| Every test maps to a spec requirement | ✅ cabeçalhos dos arquivos citam os PMES |
| Documented guidelines followed | ✅ `DESIGN.md` 7.1 do frontend e `tasks.md` |

---

## Gate Check

Os gates finais já tinham passado antes desta verificação (informados pelo orquestrador, não rodados de novo):

- **Backend**: `docker compose exec -T backend python manage.py test --noinput`: 1792 testes, 0 falhas
- **Frontend**: `npm test`: 765 testes, 0 falhas; `npx tsc --noEmit -p . --incremental false` sem erros; `npm run lint` sem erros novos; `npm run build` ok
- **Rodados nesta verificação**: `tests.salario.test_entradas`, `test_montar_entradas`, `test_padroes`, `test_previsto_do_mes`, `test_a_distribuir` (no scratch, como base dos mutantes); `pote-do-mes.test.tsx` sem mutação (10 de 10); `fluxo-do-salario.test.tsx` e `plano-do-mes.test.tsx` no HEAD `808e99c` (22 de 22)
- **Skipped tests**: nenhum

---

## Ranked gaps (nenhuma bloqueia o PASS)

1. **PMES-61, menor**: nenhum teste afirma que a barra de ação é fixa (`sticky` em `BarraDeAcaoDoMes.tsx:72`). Remover o `sticky` passaria. Correção: afirmar a classe em `barra-de-acao.test.tsx`.
2. **PMES-59, menor**: a altura mínima de 56px da linha (`min-h-14` em `CategoriaDoPlano.tsx:131`) não é afirmada, embora o mesmo teste afirme `text-[15px] font-semibold`. Correção: `toHaveClass("min-h-14")`.
3. **PMES-24, menor**: o foco visível na lista de potes não é afirmado (só o foco e o teclado). Correção: afirmar a classe `focus-visible:` da opção.
4. **PMES-20, cosmético**: "vale para todos os meses" não tem teste que mova a categoria e monte outro mês; a garantia vem da estrutura (`CategoriaNaParte` é por gestão, sem mês).
5. **PMES-21, cosmético**: "Adicionar categorias" só é testado no pote vazio; não há teste num pote que já tem categorias.
6. **Edge Case de categoria desativada, cosmético**: `test_montar.py:192` confere que ela sai dos potes, mas não que fica fora de `to_distribute`; o filtro de categoria ativa é o mesmo das duas listas.

---

## Requirement Traceability Update

| Requirement | Previous Status | New Status |
| ----------- | --------------- | ---------- |
| PMES-01 a PMES-62 | Implementing | ✅ Verified (PMES-24, PMES-59 e PMES-61 com as lacunas menores 1 a 3) |

---

## Summary

**Overall**: ✅ Ready

**Spec-anchored check**: 62/62 ACs com evidência; 3 parciais de CSS, 0 spec-precision gaps
**Sensor**: 4/4 mutações mortas
**Gate**: backend 1792, frontend 765, tsc, lint e build ok

**Next steps**: opcionalmente, fechar as lacunas 1 a 3 com uma asserção de classe cada.
