# Planejamento das partes Specification

## Problem Statement

A Partilha divide o salário em partes por um modelo (pague-se primeiro, 50/30/20, seis potes ou personalizado), mas para aí: diz quanto vai para cada pote, não o que cada pote já tem de gastar. O usuário não vê, dentro de cada parte, o que já está certo no mês (recorrências, compras no cartão, parcelas, lançamentos pendentes) nem o quanto costuma gastar em cada categoria, e por isso não sabe quanto de cada parte está realmente livre. As Rotas (orçamentos) ficam soltas, montadas à mão e sem ligação com a divisão.

Origem: pedido do usuário em 01/11/2026, seguindo a decisão D-18 do `fluxar-frontend/PRODUCT.md` (o Azimute é o app do plano do salário). A análise dos dados importados do Mobills mostrou 110 padrões de gasto que se repetem por mês sem nenhuma recorrência cadastrada, o que torna os padrões por categoria a fonte principal do planejamento.

## Goals

- [ ] No início do mês, o usuário vê cada parte do modelo com o previsto por categoria e o que sobra livre nela, sem lançar nada à mão.
- [ ] O previsto de cada categoria é a Rota dela no mês: uma única fonte de limite, e o desvio das Rotas mede o plano do salário.
- [ ] Quem importou o histórico de outro app recebe padrões sugeridos para as categorias que se repetem.

## Out of Scope

Explicitly excluded. Documented to prevent scope creep.

| Feature | Reason |
| ------- | ------ |
| Detectar padrões pela descrição (assinaturas como "HBO max") e parcelas escritas na descrição ("(2/3)") | O planejamento é por categoria; a detecção por descrição é outra feature (Deferred Ideas no `context.md`) |
| Separar saldo de verdade por categoria ou mover dinheiro entre contas | O plano é previsão; mover dinheiro continua com a divisão por recebimento (spec `gestao-do-salario`) |
| Mudar a divisão por recebimento, as saídas descontadas ou o desfazer | Continuam como na spec `gestao-do-salario` (AD-053, AD-056, AD-057) |
| Atualizar sozinho o valor de um padrão já salvo | O padrão é do usuário; o app só mostra a média nova ao lado |
| Aviso por e-mail ou push sobre o plano | Não existe notificação no app |
| Planejar receitas que não são salário | Só as entradas de salário formam o total do mês |
| Restringir o uso do vale-alimentação a categorias de comida | Exige regra de uso por conta, que não existe |
| Mais de um plano por usuário | Mantido o plano único da gestão do salário |

---

## Assumptions & Open Questions

Every ambiguity is resolved or recorded here - nothing is left silently unclear.

| Assumption / decision | Chosen default | Rationale | Confirmed? |
| --------------------- | -------------- | --------- | ---------- |
| Relação com as Rotas | O previsto de cada categoria no mês é o limite da Rota dela naquele mês; aplicar o plano cria ou atualiza as Rotas, e editar a Rota de uma categoria planejada muda o previsto | Uma fonte só de limite; o desvio das Rotas passa a medir o plano | sim |
| Unidade do planejamento | O mês inteiro, sobre a soma das entradas de salário do mês | Quem tem mais de uma renda (emprego, bolsa, vale) planeja o mês de uma vez; a divisão por recebimento continua para mover o dinheiro | sim |
| Granularidade | Por categoria principal; as subcategorias somam na principal, como no gasto das Rotas (`budgets/services.py`) | Exemplo do usuário: "quanto gasto em cada categoria" e "dinheiro separado para cada categoria" | sim |
| Data que conta | A `report_date` (AD-046): compra no cartão no mês da compra, parcela N no mês dela, demais pela `date` | É a data que as Rotas e os relatórios já usam; a fatura que vence no mês continua no "Comprometido no mês" (SALARIO-52) | sim |
| Categoria em qual parte | Cada categoria principal de despesa fica em no máximo uma parte. Sugestão inicial: classe Essencial nas partes de referência Essencial, classe Dispensável nas de referência Dispensável, e categoria com o mesmo nome de uma parte (sem acento e sem caixa) nessa parte; o resto fica "Sem parte" | Reaproveita as classes de despesa (AD-025) e a referência das partes (SALARIO-54) | sim |
| Valor sugerido do padrão | Média mensal dos gastos da categoria nos 3 últimos meses completos, com os meses sem gasto contando zero, arredondada para cima no real inteiro | Mesma janela do histórico da gestão (SALARIO-53, SALARIO-56); o real inteiro deixa a Rota legível | sim |
| Quando sugerir um padrão | Categoria com gasto em pelo menos 2 dos 3 últimos meses completos | Um gasto isolado não é padrão | sim |
| Previsto da categoria no mês | O maior valor entre o padrão e a soma dos certos da categoria no mês, mais os gastos planejados do mês | Os certos são o piso: não dá para prever menos do que já está lançado | sim |
| O que é certo no mês | Despesas e compras no cartão com `report_date` no mês, efetivadas ou pendentes, de séries recorrentes, de parcelas ou lançadas como pendentes. A compra no cartão avulsa já efetivada (fatura paga) não é certo; enquanto pendente, entra como "Cartão ou parcela" | É o que já existe no Diário de Bordo para aquele mês | sim |
| Total do mês | Soma das receitas de salário (SALARIO-14) com `report_date` no mês, efetivadas e pendentes; sem nenhuma, a média do histórico (SALARIO-53), marcada como estimativa; sem histórico (média de salário dos últimos meses igual a zero, mesmo com despesas no histórico), o valor que o usuário informar | O plano é feito no início do mês, às vezes antes de o salário cair | sim |
| Valor de cada parte no plano mensal | As regras do plano salvo aplicadas ao total do mês: fixos primeiro, percentuais sobre o que sobra (AD-056) | Mesma conta da divisão, para o plano e a divisão baterem | sim |
| Meses que se planejam | O mês atual e o seguinte; meses passados ficam só para leitura | "No início do mês ele já pode gerir": dá para preparar o mês antes de ele começar | sim |
| Previsto acima do valor da parte | O plano pode ser salvo; a parte mostra o excesso e o app sugere mover categorias ou reduzir previstos | É um plano; bloquear impediria registrar a realidade | sim |
| Trocar o modelo do plano | Volta o mapa de categorias para a sugestão inicial do novo modelo; os padrões de valor ficam, porque são por categoria | As partes mudam de nome e número entre modelos | sim |
| Travas de plano | O planejamento exige os recursos `gestao_do_salario` e `orcamentos` (AD-017); com um deles travado, a etapa aparece travada e diz qual recurso falta | Aplicar o plano cria Rotas | sim |
| Rotas de categorias fora do plano | Aplicar o plano não mexe nelas | Podem ter sido criadas à mão para outro fim | sim |
| Edição ao mesmo tempo | A última gravação vale; aplicar duas vezes deixa as Rotas iguais | O plano é de um usuário só, e a Rota já é única por categoria e mês (`unique_budget_per_category_month`) | sim |
| Nomes na interface | "Padrões de gasto" para os padrões e "Previsto" para o valor do mês; se entram no glossário do Azimute fica para a interface | O termo de navegação é decisão do `PRODUCT.md`, não desta spec | sim |

**Open questions:** none - all resolved or logged above (required before the spec is confirmed).

---

## User Stories

### P1: Categorias nas partes ⭐ MVP

**User Story**: Como usuário com um plano de divisão salvo, quero dizer em qual parte entra cada categoria de despesa, para que cada pote saiba quais gastos são dele.

**Why P1**: Sem o mapa, nenhum gasto chega a uma parte.

**Acceptance Criteria**:

1. **PLANO-01** The system SHALL guardar, para cada categoria principal de despesa ativa do usuário, no máximo uma parte do plano salvo.
2. **PLANO-02** WHEN o usuário abre o planejamento sem mapa salvo THEN o sistema SHALL sugerir o mapa inicial: categorias da classe Essencial nas partes de referência Essencial, da classe Dispensável nas de referência Dispensável, e a categoria com o mesmo nome normalizado de uma parte nessa parte, que vale sobre a regra da classe.
3. **PLANO-03** WHEN uma classe corresponde a mais de uma parte THEN o sistema SHALL sugerir a primeira delas na ordem do plano.
4. **PLANO-04** WHEN o usuário move uma categoria para outra parte ou para "Sem parte" THEN o sistema SHALL gravar o mapa novo e recalcular o previsto das duas partes.
5. **PLANO-05** WHEN o usuário troca o modelo do plano THEN o sistema SHALL substituir o mapa pela sugestão inicial do novo modelo e manter os padrões de valor das categorias.
6. **PLANO-06** IF uma parte é excluída do plano THEN o sistema SHALL mandar as categorias dela para "Sem parte".

**Independent Test**: Com o modelo 50/30/20 e a categoria Mercado na classe Essencial, abrir o planejamento mostra Mercado em Essenciais; mover para Dispensáveis grava e recalcula as duas partes.

---

### P1: Padrões de gasto ⭐ MVP

**User Story**: Como usuário, quero ter um valor de referência por categoria, sugerido pelo meu histórico, para não montar o mês do zero.

**Why P1**: É a fonte principal do previsto para quem não tem recorrências nem cartão cadastrados.

**Acceptance Criteria**:

1. **PLANO-07** WHEN o usuário abre os padrões de gasto THEN o sistema SHALL sugerir um padrão para cada categoria principal de despesa sem padrão salvo que teve gasto em pelo menos 2 dos 3 últimos meses completos.
2. **PLANO-08** The system SHALL calcular o valor sugerido como a média mensal dos gastos da categoria e das subcategorias nos 3 últimos meses completos pela `report_date`, com mês sem gasto contando zero, arredondada para cima no real inteiro.
3. **PLANO-09** WHEN o usuário aceita uma sugestão, edita o valor ou cria um padrão para outra categoria THEN o sistema SHALL guardar o padrão com a categoria e o valor mensal.
4. **PLANO-10** IF o valor de um padrão for negativo ou passar de R$ 9.999.999.999,99 THEN o sistema SHALL recusar com "Informe um valor entre zero e R$ 9.999.999.999,99." junto do campo.
5. **PLANO-11** WHILE um padrão salvo existe the interface SHALL mostrar ao lado dele a média dos 3 últimos meses completos, sem mudar o valor salvo.
6. **PLANO-12** WHEN o usuário recusa uma sugestão THEN o sistema SHALL deixar de sugeri-la até a média da categoria mudar em mais de 20%.
7. **PLANO-13** IF o usuário tiver menos de 3 meses completos de histórico THEN o sistema SHALL usar os meses que existem, como na SALARIO-56, e exigir gasto em todos eles para sugerir.

**Independent Test**: Com gastos de R$ 300, R$ 0 e R$ 401 em Mercado nos 3 últimos meses completos, a sugestão é R$ 234; aceitar grava o padrão.

---

### P1: Plano do mês ⭐ MVP

**User Story**: Como usuário, quero ver no início do mês cada parte com o previsto por categoria e o que sobra livre, para saber quanto posso gastar em cada pote.

**Why P1**: É a gestão do salário que o usuário pediu: a divisão em potes com os gastos previsíveis dentro deles.

**Acceptance Criteria**:

1. **PLANO-14** WHEN o usuário abre o plano de um mês THEN o sistema SHALL mostrar o total do mês, cada parte com o valor dela, as categorias da parte com o previsto de cada uma, a soma dos previstos e o livre da parte (valor menos previsto).
2. **PLANO-15** The system SHALL calcular o total do mês como a soma das receitas de salário com `report_date` no mês, efetivadas e pendentes.
3. **PLANO-16** IF o mês não tiver receita de salário THEN o sistema SHALL usar a média de salário do histórico (SALARIO-53) e mostrar "Estimativa pela média dos últimos meses".
4. **PLANO-17** IF o mês não tiver receita de salário nem histórico THEN o sistema SHALL pedir o valor esperado do mês e usá-lo como total.
5. **PLANO-18** The system SHALL calcular o valor de cada parte aplicando as regras do plano salvo ao total do mês, com os fixos primeiro e os percentuais sobre o que sobra (AD-056).
6. **PLANO-19** The system SHALL calcular o previsto de cada categoria como o maior valor entre o padrão dela e a soma dos certos dela no mês, somado aos gastos planejados do mês na categoria.
7. **PLANO-20** The system SHALL contar como certo no mês toda despesa e compra no cartão, efetivada ou pendente, com `report_date` no mês e que pertence a uma série recorrente, a um parcelamento ou está pendente.
8. **PLANO-21** WHEN o usuário abre uma categoria do plano THEN a interface SHALL listar os certos dela no mês com descrição, data e valor, separados por origem: recorrente, cartão ou parcela, e pendente.
9. **PLANO-22** IF a soma dos previstos de uma parte passar do valor dela THEN a interface SHALL mostrar a parte com o excesso em reais e a mensagem "O previsto passa desta parte em R$ X. Mova categorias ou reduza previstos.", e SHALL permitir salvar o plano.
10. **PLANO-23** The interface SHALL mostrar as categorias "Sem parte" com previsto maior que zero num grupo próprio, com o total, fora do livre das partes.
11. **PLANO-24** WHEN o usuário ajusta o previsto de uma categoria no plano de um mês THEN o sistema SHALL gravar o valor só para aquele mês, sem mudar o padrão.
12. **PLANO-25** The system SHALL permitir planejar o mês atual e o seguinte, e SHALL mostrar os meses anteriores só para leitura.

**Independent Test**: Com salário de R$ 4.000 no mês, modelo seis potes e Mercado (padrão R$ 400) em Necessidades, o plano mostra Necessidades com R$ 2.200, Mercado com R$ 400 previsto e livre de R$ 1.800; uma compra parcelada de R$ 210 em Saúde no mês aparece como certo de Saúde.

---

### P1: O plano vira as Rotas ⭐ MVP

**User Story**: Como usuário, quero que o previsto de cada categoria seja a Rota dela no mês, para acompanhar o desvio sem montar orçamentos à mão.

**Why P1**: Liga a divisão ao acompanhamento do mês (D-18).

**Acceptance Criteria**:

1. **PLANO-26** WHEN o usuário aplica o plano de um mês THEN o sistema SHALL criar ou atualizar a Rota de cada categoria com previsto maior que zero naquele mês, com o limite igual ao previsto.
2. **PLANO-27** WHEN o usuário aplica o plano THEN o sistema SHALL manter sem mudança as Rotas do mês de categorias fora do plano.
3. **PLANO-28** WHEN o usuário aplica o mesmo plano duas vezes THEN o sistema SHALL deixar as Rotas iguais às da primeira aplicação, sem criar Rota repetida.
4. **PLANO-29** WHEN o usuário edita o limite da Rota de uma categoria planejada na tela de Rotas THEN o sistema SHALL usar o novo limite como previsto da categoria no plano daquele mês.
5. **PLANO-30** WHEN o previsto de uma categoria vai a zero num plano aplicado THEN o sistema SHALL excluir a Rota dela naquele mês.
6. **PLANO-31** IF o recurso `gestao_do_salario` ou o `orcamentos` estiver travado no plano de assinatura THEN a interface SHALL mostrar o planejamento travado com o nome do recurso que falta, e a API SHALL responder 403.

**Independent Test**: Aplicar um plano com Mercado em R$ 400 cria a Rota de Mercado no mês com limite R$ 400; mudar a Rota para R$ 450 faz o plano mostrar R$ 450.

---

### P2: Previsto e realizado no mês

**User Story**: Como usuário, quero ver durante o mês quanto já gastei de cada previsto e de cada parte, para corrigir o rumo antes de o mês acabar.

**Why P2**: O acompanhamento já existe nas Rotas; aqui ele ganha a visão por parte.

**Acceptance Criteria**:

1. **PLANO-32** WHEN o usuário abre o plano do mês atual THEN a interface SHALL mostrar, por categoria, o realizado, igual ao gasto da Rota dela no mês, e o desvio em percentual sobre o previsto (D-09).
2. **PLANO-33** WHEN o usuário abre o plano do mês atual THEN a interface SHALL mostrar, por parte, a soma do realizado das categorias dela e o desvio da parte em percentual sobre a soma dos previstos.
3. **PLANO-34** WHERE uma parte tem previsto zero the interface SHALL mostrar o realizado sem percentual de desvio.

**Independent Test**: Com Mercado previsto em R$ 400 e R$ 460 gastos no mês, a categoria mostra desvio de 15% e a parte soma os R$ 460.

---

### P2: Gastos planejados do mês

**User Story**: Como usuário, quero incluir no plano um gasto que só acontece naquele mês, para que ele já saia do pote certo.

**Why P2**: Cobre o que não é padrão nem está lançado, como um presente ou uma viagem.

**Acceptance Criteria**:

1. **PLANO-35** WHEN o usuário inclui um gasto planejado com descrição, categoria e valor num mês THEN o sistema SHALL somá-lo ao previsto da categoria só naquele mês.
2. **PLANO-36** IF o gasto planejado vier sem descrição, sem categoria ou com valor menor ou igual a zero THEN o sistema SHALL recusar e indicar o campo.
3. **PLANO-37** WHEN o usuário exclui um gasto planejado THEN o sistema SHALL tirá-lo do previsto da categoria e, com o plano aplicado, atualizar a Rota.

**Independent Test**: Incluir "Presente da mãe", Presentes, R$ 100 em novembro soma R$ 100 ao previsto de Presentes em novembro e não muda dezembro.

---

## Edge Cases

- IF uma categoria for desativada ou excluída THEN o sistema SHALL tirá-la do mapa, dos padrões e dos planos dos meses que ainda se planejam.
- WHEN uma despesa é lançada numa subcategoria THEN o sistema SHALL contá-la na categoria principal.
- IF o usuário não tiver plano de divisão salvo THEN a interface SHALL mostrar "Salve um plano de divisão para planejar as partes." com o atalho para o plano.
- WHEN uma nova receita de salário entra no mês depois de o plano ser aplicado THEN o sistema SHALL recalcular o total e o valor das partes, sem mudar os previstos nem as Rotas.
- IF o histórico não tiver nenhuma categoria que se repete THEN a interface SHALL mostrar "Nenhum padrão no histórico. Crie um padrão para cada categoria que você quer acompanhar."
- WHEN um ajuste de saldo é lançado THEN o sistema SHALL deixá-lo fora dos padrões, dos certos e do realizado (REL-03).
- IF o usuário tentar gravar o plano de um mês que não seja o atual nem o seguinte THEN a API SHALL responder 400 com "Só o mês atual e o seguinte podem ser planejados."
- IF um pedido usar categoria, parte ou gasto planejado de outro usuário THEN a API SHALL responder como se o objeto não existisse (AD-010).

---

## Implicit-Requirement Dimensions

| Dimension | Resolution |
| --------- | ---------- |
| Input validation & bounds | PLANO-10, PLANO-36 e o limite de meses (Edge Cases) |
| Failure / partial-failure states | Aplicar o plano grava todas as Rotas do mês ou nenhuma, na transação da requisição (`ATOMIC_REQUESTS`); coberto por PLANO-26 e PLANO-28 |
| Idempotency / retry / duplicate handling | PLANO-28; a Rota é única por categoria e mês |
| Auth boundaries & rate limits | PLANO-31 e o isolamento (Edge Cases); rate limit N/A because as rotas são de leitura e escrita do próprio usuário, cobertas pelo limite geral da API |
| Concurrency / ordering | A última gravação vale (Assumptions); aplicar é idempotente |
| Data lifecycle / expiry | Meses passados só leitura (PLANO-25); categoria excluída sai do plano (Edge Cases); a exclusão da conta apaga tudo em cascata com o usuário |
| Observability | N/A because não há dado bancário nem integração externa; vale o log padrão das views |
| External-dependency failure | N/A because a feature não chama serviço externo |
| State-transition integrity | Plano rascunho → aplicado; editar um plano aplicado atualiza as Rotas (PLANO-29, PLANO-30, PLANO-37); meses passados não mudam (PLANO-25) |

---

## Requirement Traceability

Each requirement gets a unique ID for tracking across design, tasks, and validation.

| Requirement ID | Story | Phase | Status |
| -------------- | ----- | ----- | ------ |
| PLANO-01 | P1: Categorias nas partes | T1, T4 | Implementing |
| PLANO-02 | P1: Categorias nas partes | T4 | Implementing |
| PLANO-03 | P1: Categorias nas partes | T4 | Implementing |
| PLANO-04 | P1: Categorias nas partes | T4, T11, T16 | Implementing |
| PLANO-05 | P1: Categorias nas partes | T2, T14 | Implementing |
| PLANO-06 | P1: Categorias nas partes | T1, T2 | Implementing |
| PLANO-07 | P1: Padrões de gasto | T3, T10, T15 | Implementing |
| PLANO-08 | P1: Padrões de gasto | T3 | Implementing |
| PLANO-09 | P1: Padrões de gasto | T3, T10, T15 | Implementing |
| PLANO-10 | P1: Padrões de gasto | T10, T15 | Implementing |
| PLANO-11 | P1: Padrões de gasto | T3, T15 | Implementing |
| PLANO-12 | P1: Padrões de gasto | T3, T10, T15 | Implementing |
| PLANO-13 | P1: Padrões de gasto | T3 | Implementing |
| PLANO-14 | P1: Plano do mês | T6, T11, T13, T17, T19 | Implementing |
| PLANO-15 | P1: Plano do mês | T5 | Implementing |
| PLANO-16 | P1: Plano do mês | T5, T19 | Implementing |
| PLANO-17 | P1: Plano do mês | T5, T11, T19 | Implementing |
| PLANO-18 | P1: Plano do mês | T6 | Implementing |
| PLANO-19 | P1: Plano do mês | T6 | Implementing |
| PLANO-20 | P1: Plano do mês | T5 | Implementing |
| PLANO-21 | P1: Plano do mês | T5, T16 | Implementing |
| PLANO-22 | P1: Plano do mês | T6, T17 | Implementing |
| PLANO-23 | P1: Plano do mês | T6, T17 | Implementing |
| PLANO-24 | P1: Plano do mês | T8, T12, T16 | Implementing |
| PLANO-25 | P1: Plano do mês | T5, T11, T19 | Implementing |
| PLANO-26 | P1: O plano vira as Rotas | T7, T12, T19 | Implementing |
| PLANO-27 | P1: O plano vira as Rotas | T7 | Implementing |
| PLANO-28 | P1: O plano vira as Rotas | T7, T12 | Implementing |
| PLANO-29 | P1: O plano vira as Rotas | T7 | Implementing |
| PLANO-30 | P1: O plano vira as Rotas | T7 | Implementing |
| PLANO-31 | P1: O plano vira as Rotas | T10, T11, T19 | Implementing |
| PLANO-32 | P2: Previsto e realizado no mês | T9, T16 | Implementing |
| PLANO-33 | P2: Previsto e realizado no mês | T9, T17 | Implementing |
| PLANO-34 | P2: Previsto e realizado no mês | T9, T17 | Implementing |
| PLANO-35 | P2: Gastos planejados do mês | T8, T12, T18 | Implementing |
| PLANO-36 | P2: Gastos planejados do mês | T12, T18 | Implementing |
| PLANO-37 | P2: Gastos planejados do mês | T8, T12, T18 | Implementing |

**Coverage:** 37 total, 0 mapped to tasks, 37 unmapped ⚠️

---

## Success Criteria

- [ ] Com os dados importados do Mobills da conta de teste, abrir o planejamento sugere padrões para as categorias que se repetem (Mercado, Transporte, Lazer e outras) sem nenhum cadastro manual.
- [ ] O usuário monta o plano de um mês, do modelo às Rotas, em menos de 5 minutos.
- [ ] Depois de aplicar o plano, o limite de cada Rota do mês é igual ao previsto da categoria no plano.
