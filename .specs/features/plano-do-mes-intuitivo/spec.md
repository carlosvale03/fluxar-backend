# Plano do mês intuitivo Specification

## Problem Statement

O Plano do mês da Partilha (spec `planejamento-das-partes`) funciona, mas o usuário deu nota 2 de 10 no primeiro uso, com a conta importada do Mobills, em 01/11/2026. Os problemas aparecem logo na abertura:

- **Total do mês errado para o usuário.** O plano de novembro mostrava R$ 4.703,69, a média de agosto a outubro, porque o salário de R$ 4.437 (R$ 4.000 da Bolsa IC e R$ 437 do vale) caiu em 30/10 e conta para outubro pelo mês do calendário. O usuário não tinha como corrigir o valor.
- **Três totais diferentes na mesma página.** "Seu plano" divide R$ 437, o "Plano do mês" divide R$ 4.703,69 e o usuário esperava R$ 4.437.
- **Mudar uma categoria de pote não parece possível.** É feito por um select dentro de cada linha, que parece um filtro e não a ação principal. A tela parecia "fixa".
- **Grade desequilibrada e cheia de ruído.** A grade de duas colunas põe potes longos ao lado de cartões vazios. Cada categoria repete barra, "Realizado R$ 0,00" e "Desvio de −100%" no começo do mês.
- **Padrões fora do plano.** Os padrões de gasto ficam num painel lateral, sem o pote de cada categoria, e são aceitos um por um.

A avaliação heurística (Nielsen) deu 15 de 40.

O usuário quer fazer a configuração uma vez: escolher quais entradas formam o salário, pôr cada categoria num pote e aceitar os previstos. Nos meses seguintes, ele só quer conferir e aplicar com poucos cliques assim que o salário cai.

Origem: conversa com o usuário em 01/11/2026, depois da avaliação com as skills ux-heuristics e impeccable.

## Goals

- [ ] O total do mês é sempre a soma das entradas que o usuário escolheu, ou um valor que ele informou, nunca uma estimativa silenciosa.
- [ ] Na primeira vez, o usuário configura o plano em um assistente de 3 passos; nos meses seguintes, confere e aplica o mês em até 3 cliques quando nada mudou.
- [ ] Mudar uma categoria de pote é uma ação visível, feita sem procurar, e a escolha vale para todos os meses.
- [ ] A Partilha mostra um único valor de salário do mês.

## Out of Scope

| Feature | Reason |
| ------- | ------ |
| Arrastar e soltar categorias entre potes | Decisão do usuário: clicar na categoria e depois no pote funciona no celular e no teclado |
| Detectar sozinho, por aprendizado, quais entradas são salário | As sugestões usam regras simples (categoria de salário e mês anterior); a escolha final é do usuário |
| Mudar a divisão por recebimento (transferências, desfazer, saídas descontadas) | Continua como na spec `gestao-do-salario` (AD-053, AD-056, AD-057) |
| Mudar as regras dos certos e da aplicação nas Rotas | Continuam como na spec `planejamento-das-partes` (PLANO-20, PLANO-21, PLANO-26 a PLANO-30, AD-058); o previsto e os padrões mudam aqui (PMES-35 a PMES-39, PMES-53 a PMES-55) |
| Renomear "parte" para "pote" fora da Partilha | Os termos da navegação são decisão do `PRODUCT.md` |
| Notificação de que o salário caiu | Não existe notificação no app |
| Mais de um plano por usuário | Mantido o plano único da gestão do salário |

---

## Assumptions & Open Questions

| Assumption / decision | Chosen default | Rationale | Confirmed? |
| --------------------- | -------------- | --------- | ---------- |
| Quem define o total do mês | O total é a soma das entradas que o usuário escolhe para o mês; sem nenhuma entrada, o valor esperado que ele informa; sem os dois, o plano fica sem total. A média do histórico vira só uma dica ao lado | Pedido do usuário: "se o sistema trouxer um valor que não faz sentido, como o usuário vai mudar isso?" | sim |
| Quais entradas podem ser escolhidas | Receitas (`INCOME`) de qualquer conta do usuário, efetivadas ou pendentes, sem ajuste de saldo, com `date` entre o dia 1 do mês anterior e o último dia do mês planejado | O salário do fim do mês paga o mês seguinte; pendentes cobrem o salário que ainda vai cair | sim |
| Uma entrada em mais de um mês | Cada entrada conta para no máximo um mês; a já escolhida em outro mês aparece com "Conta em {mês}" e não pode ser marcada | Evita contar o mesmo dinheiro duas vezes | sim |
| Sugestão de entradas na primeira vez | Ficam marcadas como sugestão as receitas das categorias de salário (SALARIO-14) com `date` no mês planejado ou nos últimos 7 dias do mês anterior, ainda não usadas em outro mês | Cobre o salário que cai no fim do mês (o caso do usuário: 30/10 para novembro) | sim |
| Sugestão de entradas nos meses seguintes | Para cada entrada escolhida no mês anterior, fica sugerida a receita da mesma categoria e da mesma conta com `date` até 10 dias antes ou depois da mesma data um mês depois, ainda não usada | O usuário recebe as mesmas rendas nos mesmos dias; a escolha de um mês ensina o seguinte | sim |
| Sugestão antes de confirmar | O total usa as entradas sugeridas, marcado como "Sugestão: confirme as entradas", até o usuário confirmar | O plano funciona no primeiro acesso sem esconder que o valor ainda não foi conferido | sim |
| Valor esperado junto com entradas | O valor esperado só vale enquanto o mês não tem entrada escolhida; ao escolher a primeira entrada, ele deixa de contar e a tela diz isso | Somar os dois contaria o salário duas vezes quando ele cair | sim |
| Categoria ainda não distribuída | Categoria principal de despesa ativa sem escolha gravada fica em "A distribuir" e não conta em nenhum pote, mesmo com sugestão | "Medir antes de opinar" (PRODUCT.md): o pote só soma o que o usuário confirmou; "Aceitar sugestões" resolve tudo num clique | sim |
| Fora dos potes | A escolha "Fora dos potes" (hoje "Sem parte") é gravada e tira a categoria de "A distribuir" | Distingue "ainda não decidi" de "decidi que não entra em pote" | sim |
| Trocar o modelo do plano | Continua voltando o mapa para as sugestões do novo modelo (PLANO-05, AD-059); agora as categorias voltam para "A distribuir" com a sugestão nova, e a troca avisa antes | As partes mudam de nome e número entre modelos | sim |
| Como mudar de pote | Clicar na categoria abre a lista dos potes, mais "Fora dos potes", e clicar num pote grava | Decisão do usuário; funciona no celular e no teclado | sim |
| Termo na tela | O Plano do mês e o "Seu plano" chamam as partes de "potes" nos textos da Partilha; as rotas da API e os nomes no código ficam | O usuário fala "pote"; o modelo padrão já se chama "Seis potes" | sim |
| Primeira vez | É a primeira vez enquanto o usuário não confirmou entradas em nenhum mês e não tem nenhuma categoria distribuída | O assistente não deve voltar para quem já configurou | sim |
| Mês passado | Continua só para leitura (PLANO-25), mostrando as entradas escolhidas sem permitir mudar | Mantém a regra do planejamento | sim |
| Seleção mudada depois de aplicar | Muda o total e o valor dos potes, sem mudar os previstos nem as Rotas | Mesma regra da receita nova depois de aplicar (spec `planejamento-das-partes`, Edge Cases) | sim |

| Previsto de cada categoria | Calculado de novo a cada mês: o maior valor entre a média do mês (média dos 3 últimos meses completos anteriores ao mês planejado) e os certos do mês, mais os gastos planejados. O ajuste vale só para o mês em que foi feito. Não existe mais valor fixo de padrão salvo por categoria | Decisão do usuário: o valor muda de um mês para o outro e não pode ficar fixo a partir do momento em que ele define | sim |
| Padrões salvos e recusas que já existem | Deixam de ser usados e saem do banco; o painel "Padrões de gasto" passa a só mostrar as médias | Decisão do usuário: "Só média automática" | sim |
| Botão do mês passado | "Usar R$ X de {mês}" traz o limite da Rota da categoria no mês anterior e grava como ajuste só do mês planejado; aparece só quando houve Rota no mês anterior e o valor é diferente do previsto | Decisão do usuário: o valor do mês passado é o previsto que ele usou, não o gasto real | sim |
| Visual da tela | Segue a seção 7.1 do `DESIGN.md` do frontend (esboço aprovado em 01/11/2026): etapas no topo, fluxo do salário, faixa "A distribuir", potes com nível, quadrado de categoria e barra de ação fixa | Aprovado pelo usuário a partir das referências pesquisadas | sim |

**Open questions:** none - all resolved or logged above (required before the spec is confirmed).

---

## User Stories

### P1: Salário do mês escolhido pelo usuário ⭐ MVP

**User Story**: Como usuário, quero escolher quais entradas das minhas contas formam o salário do mês, para que o plano divida o dinheiro que eu de fato tenho.

**Why P1**: O total errado invalida todo o resto do plano, e hoje o usuário não consegue corrigi-lo.

**Acceptance Criteria**:

1. **PMES-01** WHEN o usuário abre "Escolher entradas" num mês planejável THEN a interface SHALL listar as receitas efetivadas e pendentes de todas as contas dele, sem ajustes de saldo, com `date` entre o dia 1 do mês anterior e o último dia do mês planejado, em ordem de data decrescente, com data, descrição, conta, categoria e valor.
2. **PMES-02** WHEN o usuário marca ou desmarca uma entrada THEN a interface SHALL atualizar na hora a soma mostrada na lista.
3. **PMES-03** WHEN o usuário confirma as entradas THEN o sistema SHALL gravar a escolha do mês e usar a soma dos valores atuais das entradas escolhidas como total do mês.
4. **PMES-04** IF uma entrada já estiver escolhida em outro mês THEN a interface SHALL mostrá-la com "Conta em {mês de ano}" e sem permitir marcá-la, e a API SHALL recusar com 400 e "Esta entrada já conta em {mês de ano}."
5. **PMES-05** WHILE o mês não tem entradas confirmadas e nenhum mês tem, the system SHALL sugerir as receitas das categorias de salário com `date` no mês planejado ou nos 7 últimos dias do mês anterior, ainda não escolhidas em outro mês.
6. **PMES-06** WHILE o mês não tem entradas confirmadas e o mês anterior tem, the system SHALL sugerir, para cada entrada escolhida no mês anterior, a receita da mesma categoria e da mesma conta com `date` a até 10 dias da mesma data no mês seguinte, ainda não escolhida em outro mês.
7. **PMES-07** WHILE o mês tem entradas sugeridas e não confirmadas, the interface SHALL mostrar o total com a soma das sugeridas e o aviso "Sugestão: confirme as entradas".
8. **PMES-08** The interface SHALL mostrar, junto do total do mês, cada entrada que o forma, com descrição, data e valor.
9. **PMES-09** WHEN uma entrada escolhida é excluída THEN o sistema SHALL tirá-la da escolha do mês e recalcular o total.
10. **PMES-10** WHEN o valor de uma entrada escolhida é editado THEN o sistema SHALL usar o novo valor no total do mês.
11. **PMES-11** IF o mês não tiver entrada escolhida nem sugerida THEN a interface SHALL mostrar "Escolha as entradas que pagam {mês}." com o botão "Escolher entradas" e a opção "Ainda não recebi: informar valor esperado".
12. **PMES-12** WHILE o mês tem pelo menos uma entrada escolhida, the system SHALL ignorar o valor esperado do mês, e a interface SHALL mostrar "O valor esperado deixou de contar porque o mês já tem entradas."
13. **PMES-13** The interface SHALL mostrar a média de salário do histórico (SALARIO-53) como dica "Média dos últimos meses: R$ X", sem usá-la como total do mês.
14. **PMES-14** WHERE o mês é anterior ao atual the interface SHALL mostrar as entradas escolhidas sem permitir mudar a escolha.

**Independent Test**: Com as receitas de 30/10 de R$ 4.000 (Bolsa IC) e R$ 437 (Vale alimentação) e a de 06/10 de R$ 3.191,42 (Emprego), o plano de novembro sugere as duas de 30/10 e mostra R$ 4.437,00 com "Sugestão: confirme as entradas". Confirmar grava a escolha; abrir outubro mostra as duas com "Conta em novembro de 2026".

---

### P1: Categorias nos potes, definidas uma vez ⭐ MVP

**User Story**: Como usuário, quero pôr cada categoria de despesa num pote com poucos cliques e que isso fique salvo, para não repetir o trabalho todo mês.

**Why P1**: Sem saber que dá para mudar o pote, o usuário acha a tela fixa e não confia no plano.

**Acceptance Criteria**:

1. **PMES-15** The system SHALL tratar como "A distribuir" toda categoria principal de despesa ativa sem escolha gravada, e SHALL deixá-la fora do previsto de todos os potes.
2. **PMES-16** WHILE há categorias "A distribuir", the interface SHALL mostrá-las no topo do plano, antes dos potes, com o título "A distribuir ({quantidade})", as que têm previsto maior que zero primeiro e as demais recolhidas em "Mais {quantidade} sem previsto".
3. **PMES-17** The interface SHALL mostrar em cada categoria "A distribuir" a sugestão de pote (PLANO-02, PLANO-03) como "Sugerido: {pote}" com o botão "Aceitar", ou "Sem sugestão" quando não houver.
4. **PMES-18** WHEN o usuário clica em "Aceitar sugestões" THEN o sistema SHALL gravar o pote sugerido de todas as categorias "A distribuir" que têm sugestão e deixar as sem sugestão em "A distribuir".
5. **PMES-19** WHEN o usuário clica no nome de uma categoria "A distribuir" ou no botão "Mudar de pote" de uma categoria já distribuída THEN a interface SHALL abrir a lista dos potes do plano, na ordem do plano, mais "Fora dos potes", com o pote atual marcado.
6. **PMES-20** WHEN o usuário escolhe um pote ou "Fora dos potes" na lista THEN o sistema SHALL gravar a escolha, que vale para todos os meses, e a interface SHALL mostrar "Salvo para os próximos meses."
7. **PMES-21** WHEN o usuário clica em "Adicionar categorias" num pote THEN a interface SHALL listar as categorias que não estão nele, e escolher uma SHALL movê-la para esse pote.
8. **PMES-22** WHEN o usuário vai trocar o modelo do plano THEN a interface SHALL avisar antes de salvar: "As categorias voltam para A distribuir com as sugestões do novo modelo."
9. **PMES-23** WHEN uma categoria principal de despesa é criada THEN a interface SHALL mostrá-la em "A distribuir" com a marca "Nova".
10. **PMES-24** The interface SHALL permitir escolher o pote pela lista com o teclado, com foco visível e o nome da categoria e do pote lidos pelo leitor de tela.

**Independent Test**: Com o modelo Seis potes e nenhuma categoria distribuída, Casa (classe Essencial) aparece em "A distribuir" com "Sugerido: Necessidades" e Necessidades tem previsto R$ 0,00. "Aceitar sugestões" leva Casa para Necessidades. Mudar Lanche para Diversão pela lista grava a escolha, e o plano de dezembro já mostra Lanche em Diversão.

---

### P1: Potes numa coluna, sem ruído ⭐ MVP

**User Story**: Como usuário, quero ver o mês como uma lista curta de potes com quanto entra, quanto está previsto e quanto sobra, e abrir só o pote que me interessa.

**Why P1**: A grade de cartões desequilibrada e a repetição de barras e desvios esconderam o essencial.

**Acceptance Criteria**:

1. **PMES-25** The interface SHALL mostrar os potes numa única coluna, na ordem do plano, cada um numa linha-resumo com nome, valor do pote, previsto e livre.
2. **PMES-26** IF o previsto de um pote passar do valor dele THEN a linha-resumo SHALL trocar o livre por "Passa R$ X" em destaque de alerta, e o pote SHALL vir aberto.
3. **PMES-27** WHEN o usuário clica na linha-resumo de um pote THEN a interface SHALL abrir ou fechar a lista de categorias dele, com uma linha por categoria contendo nome, previsto editável e o botão "Mudar de pote".
4. **PMES-28** WHILE uma categoria não tem gasto no mês, the interface SHALL mostrar só o previsto dela, sem realizado, barra ou desvio.
5. **PMES-29** WHILE uma categoria tem gasto no mês atual, the interface SHALL mostrar o realizado e o desvio dela (PLANO-32) na mesma linha da categoria.
6. **PMES-30** WHILE um pote tem gasto no mês atual, the interface SHALL mostrar na linha-resumo o realizado e uma barra de previsto × realizado; sem gasto, SHALL omitir os dois.
7. **PMES-31** IF um pote não tiver categorias THEN a interface SHALL mostrar, ao abri-lo, "Nenhuma categoria neste pote." com o botão "Adicionar categorias".
8. **PMES-32** The interface SHALL mostrar as categorias "Fora dos potes" com previsto maior que zero num grupo recolhido depois dos potes, com o total.
9. **PMES-33** WHEN o usuário clica no nome de uma categoria distribuída THEN a interface SHALL mostrar os certos dela no mês por origem (PLANO-21) e os gastos planejados.
10. **PMES-34** The interface SHALL avisar o excesso de um pote com fundo tingido e ícone, sem borda colorida só na lateral.

**Independent Test**: No dia 1 do mês, sem gastos, nenhuma linha mostra "Realizado" nem "Desvio". Diversão, com previsto de R$ 633,90 e valor de R$ 470,36, vem aberta com "Passa R$ 163,54". Clicar em Necessidades abre as categorias dela.

---

### P1: Previsto recalculado todo mês ⭐ MVP

**User Story**: Como usuário, quero que o previsto de cada categoria venha calculado pelos meus últimos meses, já pronto para aplicar, e que eu possa trocá-lo só naquele mês, para não ter um valor fixo que envelhece.

**Why P1**: O valor de referência muda de um mês para o outro; um padrão gravado uma vez ficava errado nos meses seguintes.

**Acceptance Criteria**:

1. **PMES-35** The system SHALL calcular a média do mês de cada categoria principal de despesa como a média mensal dos gastos dela e das subcategorias nos 3 últimos meses completos anteriores ao mês planejado e já encerrados, pela `report_date`, com mês sem gasto contando zero, arredondada para cima no real inteiro, quando a categoria teve gasto em pelo menos 2 desses meses (com menos de 3 meses de histórico, em todos), e zero nos outros casos.
2. **PMES-36** The system SHALL calcular o previsto de cada categoria no rascunho como o ajuste do mês, quando existe, ou senão o maior valor entre a média do mês e a soma dos certos, mais os gastos planejados.
3. **PMES-37** WHEN o usuário abre um mês que ainda não foi planejado THEN o sistema SHALL calcular o previsto de cada categoria pelo PMES-36, sem usar ajuste nem valor de outro mês.
4. **PMES-38** WHERE a categoria teve Rota no mês anterior ao planejado com limite diferente do previsto atual the interface SHALL mostrar na linha dela o botão "Usar R$ X de {mês anterior}", com X igual ao limite daquela Rota.
5. **PMES-39** WHEN o usuário clica em "Usar R$ X de {mês anterior}" THEN o sistema SHALL gravar X como ajuste do previsto da categoria só no mês planejado (PLANO-24).
6. **PMES-53** The interface SHALL mostrar abaixo do nome de cada categoria a origem do previsto: "Média de {mês} a {mês}", "Certos do mês", "Ajustado neste mês" ou "Sem média: gasto em menos de 2 dos 3 meses".
7. **PMES-54** The interface SHALL mostrar o painel "Padrões de gasto" só para consulta, com a média de cada categoria, o gasto de cada um dos 3 meses que a formam e o pote dela, sem campo para gravar valor.
8. **PMES-55** The system SHALL deixar de gravar e de usar padrões de valor fixo e recusas de sugestão (PLANO-07 a PLANO-12), e as rotas de escrita de padrão SHALL responder 404.

**Independent Test**: Com gastos de R$ 300, R$ 0 e R$ 401 em Mercado em agosto, setembro e outubro, o previsto de novembro de Mercado é R$ 234. Com a Rota de Mercado em outubro em R$ 250, a linha mostra "Usar R$ 250,00 de outubro"; clicar grava R$ 250 só em novembro. Dezembro volta a usar a média de setembro a novembro.

---

### P1: Tela que se lê de relance ⭐ MVP

**User Story**: Como usuário, quero bater o olho na tela e saber quanto entrou, para onde vai, o que falta decidir e o que fazer agora.

**Why P1**: A tela é a entrega central do produto (D-18) e foi avaliada como confusa, genérica e sem cor.

**Acceptance Criteria**:

1. **PMES-56** The interface SHALL mostrar no topo do plano as etapas "Entradas", "Potes" e "Aplicar", cada uma marcada como concluída, a da vez ou pendente.
2. **PMES-57** WHILE o mês tem total, the interface SHALL mostrar o fluxo do salário: as entradas que formam o total, à esquerda, ligadas por faixas de largura proporcional ao valor a cada pote, à direita, com o nome e o valor do pote, e um rótulo para leitor de tela com cada entrada e cada pote em reais.
3. **PMES-58** WHERE a tela tem menos de 768px de largura the interface SHALL trocar o fluxo do salário pela barra de 100% da divisão, com os mesmos potes e valores.
4. **PMES-59** The interface SHALL mostrar cada categoria com o ícone dela num quadrado tingido com a cor da categoria, o nome em 15px e peso 600, e uma linha de pelo menos 56px separada da seguinte; sem cor ou ícone cadastrados, com a cor neutra e a inicial do nome.
5. **PMES-60** The interface SHALL mostrar em cada pote, na cor dele no "Seu plano", o nível do previsto sobre o valor do pote, limitado a 100%, e SHALL trocar a cor do nível pela de alerta quando o previsto passa do valor.
6. **PMES-61** The interface SHALL fixar no rodapé da seção, enquanto ela está na tela, a barra com o previsto total, o livre total, a quantidade de potes que passam do valor e o botão "Aplicar nas Rotas" ou o selo do plano aplicado.
7. **PMES-62** WHILE o sistema operacional pede movimento reduzido, the interface SHALL mostrar o plano sem animações, já com os valores finais.

**Independent Test**: No plano de novembro com R$ 4.437,00, o topo mostra "Entradas" concluída; o fluxo liga Bolsa IC e Vale aos seis potes, com o rótulo de leitor de tela listando os valores; Diversão mostra o nível em cor de alerta; a barra do rodapé mostra o previsto, o livre e "1 pote passa do valor". Com largura de 375px, o fluxo vira a barra de 100%.

---

### P1: Assistente da primeira vez ⭐ MVP

**User Story**: Como usuário que abre o Plano do mês pela primeira vez, quero ser guiado nas três decisões que fazem o plano, para não ter que descobrir a tela sozinho.

**Why P1**: É a configuração que o usuário faz uma vez e reaproveita todo mês.

**Acceptance Criteria**:

1. **PMES-40** WHEN o usuário abre o Plano do mês pela primeira vez THEN a interface SHALL abrir o assistente na seção, com os passos "Entradas", "Categorias nos potes" e "Previstos", e o indicador "Passo N de 3".
2. **PMES-41** WHILE o assistente está no passo "Entradas", the interface SHALL mostrar a escolha de entradas do mês atual (PMES-01 a PMES-07) e só avançar depois de confirmar as entradas ou informar o valor esperado.
3. **PMES-42** WHILE o assistente está no passo "Categorias nos potes", the interface SHALL mostrar as categorias "A distribuir" com "Aceitar sugestões" e a lista de potes (PMES-16 a PMES-20).
4. **PMES-43** WHILE o assistente está no passo "Previstos", the interface SHALL mostrar as categorias distribuídas com o previsto calculado e a origem dele (PMES-36, PMES-53).
5. **PMES-44** WHEN o usuário clica em "Fazer depois" em qualquer passo THEN a interface SHALL fechar o assistente, manter o que já foi gravado e mostrar o plano.
6. **PMES-45** WHEN o usuário conclui o passo "Previstos" THEN a interface SHALL mostrar o plano do mês com "Configuração salva. Nos próximos meses é só conferir e aplicar."

**Independent Test**: Uma conta com plano de divisão salvo, sem entradas confirmadas e sem categorias distribuídas, abre o assistente no passo 1. Confirmar as entradas, aceitar as sugestões de pote e concluir mostra o plano com a mensagem final. Recarregar a página não abre o assistente de novo.

---

### P2: Conferir e aplicar o mês

**User Story**: Como usuário que já configurou o plano, quero ver o que falta conferir no mês e aplicar com poucos cliques.

**Why P2**: É a rotina mensal; depende das histórias P1.

**Acceptance Criteria**:

1. **PMES-46** The interface SHALL mostrar no topo do plano a lista do que falta, cada item levando ao lugar dele: "Confirme as entradas", "{N} categorias a distribuir" e "{pote} passa R$ X".
2. **PMES-47** WHILE não falta nada da lista e o plano não foi aplicado, the interface SHALL mostrar "Pronto para aplicar" com o botão "Aplicar nas Rotas" como a única ação em destaque da seção.
3. **PMES-48** WHEN o usuário clica em "Aplicar nas Rotas" THEN a interface SHALL mostrar antes a prévia "Vai criar {N} Rotas e atualizar {M}" com "Confirmar" e "Cancelar".
4. **PMES-49** WHILE o plano do mês está aplicado, the interface SHALL mostrar "Aplicado nas Rotas em {data}. As mudanças vão direto para as Rotas." no lugar do botão de aplicar.

**Independent Test**: Com as entradas confirmadas, todas as categorias distribuídas e sem excesso, o topo mostra "Pronto para aplicar"; aplicar mostra a prévia e, depois de confirmar, a frase com a data.

---

### P2: Um valor de salário na Partilha

**User Story**: Como usuário, quero que a Partilha mostre um único salário do mês, para não comparar três totais diferentes.

**Why P2**: Resolve a confusão entre "Seu plano" e o "Plano do mês" sem mudar a divisão por recebimento.

**Acceptance Criteria**:

1. **PMES-50** WHILE o mês atual tem entradas confirmadas, the interface SHALL usar o total do mês como base da prévia do "Seu plano", com "Com o salário de {mês} (R$ X)".
2. **PMES-51** WHILE o mês atual não tem entradas confirmadas, the interface SHALL manter a prévia do "Seu plano" com o salário recebido mais recente, como hoje.
3. **PMES-52** The interface SHALL chamar as partes de "potes" nos textos da Partilha.

**Independent Test**: Com as entradas de novembro confirmadas em R$ 4.437,00, "Seu plano" mostra "Com o salário de novembro (R$ 4.437,00)" e Necessidades (55%) com R$ 2.440,35.

---

## Edge Cases

- IF a escolha de entradas tiver uma receita de outro usuário THEN a API SHALL responder como se ela não existisse (AD-010).
- IF a escolha de entradas tiver uma receita com `date` fora da janela do mês (PMES-01) THEN a API SHALL recusar com 400 e "A entrada não está na janela do mês."
- IF o usuário confirmar a escolha sem nenhuma entrada marcada THEN o sistema SHALL apagar a escolha do mês e voltar ao estado do PMES-11.
- WHEN uma entrada escolhida muda de pendente para efetivada THEN o sistema SHALL mantê-la na escolha com o mesmo valor.
- WHEN uma categoria distribuída é desativada ou excluída THEN o sistema SHALL tirá-la do pote e não mostrá-la em "A distribuir".
- IF o usuário não tiver plano de divisão salvo THEN a interface SHALL manter "Salve um plano de divisão para planejar as partes." sem abrir o assistente.
- WHEN a escolha de entradas muda num mês já aplicado THEN o sistema SHALL recalcular o total e o valor dos potes sem mudar os previstos nem as Rotas.
- IF o recurso `gestao_do_salario` ou `orcamentos` estiver travado THEN a interface SHALL mostrar o plano travado como no PLANO-31, sem o assistente, e as rotas novas SHALL responder 403.

---

## Implicit-Requirement Dimensions

| Dimension | Resolution |
| --------- | ---------- |
| Input validation & bounds | PMES-04 e a janela do mês (Edge Cases); o valor esperado mantém a validação do PLANO-17 |
| Failure / partial-failure states | Confirmar entradas e "Aceitar sugestões" gravam tudo ou nada, na transação da requisição (`ATOMIC_REQUESTS`) |
| Idempotency / retry / duplicate handling | Confirmar a mesma escolha duas vezes deixa a mesma escolha; aceitar sugestões já aceitas não muda nada; uma entrada conta em um mês só (PMES-04) |
| Auth boundaries & rate limits | Isolamento por usuário e travas de recurso (Edge Cases); rate limit N/A because as rotas são do próprio usuário, cobertas pelo limite geral da API |
| Concurrency / ordering | A última gravação vale; a unicidade da entrada por mês é garantida no banco, e a segunda gravação recebe o 400 do PMES-04 |
| Data lifecycle / expiry | Entrada excluída sai da escolha (PMES-09); meses passados só leitura (PMES-14); a exclusão da conta apaga tudo em cascata com o usuário |
| Observability | N/A because não há integração externa; vale o log padrão das views, só com ids (AD-019) |
| External-dependency failure | N/A because a feature não chama serviço externo |
| State-transition integrity | Entradas: sugeridas → confirmadas; categoria: a distribuir → num pote ou fora dos potes; plano: rascunho → aplicado (PMES-49) |

---

## Requirement Traceability

| Requirement ID | Story | Phase | Status |
| -------------- | ----- | ----- | ------ |
| PMES-01 | P1: Salário do mês escolhido pelo usuário | T3, T9, T11, T12 | Implementing |
| PMES-02 | P1: Salário do mês escolhido pelo usuário | T12 | Implementing |
| PMES-03 | P1: Salário do mês escolhido pelo usuário | T1, T3, T9, T11, T12 | Implementing |
| PMES-04 | P1: Salário do mês escolhido pelo usuário | T1, T3, T9, T12 | Implementing |
| PMES-05 | P1: Salário do mês escolhido pelo usuário | T3 | Implementing |
| PMES-06 | P1: Salário do mês escolhido pelo usuário | T3 | Implementing |
| PMES-07 | P1: Salário do mês escolhido pelo usuário | T3, T4, T13 | Implementing |
| PMES-08 | P1: Salário do mês escolhido pelo usuário | T4, T13 | Implementing |
| PMES-09 | P1: Salário do mês escolhido pelo usuário | T1, T3 | Implementing |
| PMES-10 | P1: Salário do mês escolhido pelo usuário | T3 | Implementing |
| PMES-11 | P1: Salário do mês escolhido pelo usuário | T4, T13 | Implementing |
| PMES-12 | P1: Salário do mês escolhido pelo usuário | T3, T4, T13 | Implementing |
| PMES-13 | P1: Salário do mês escolhido pelo usuário | T4, T13 | Implementing |
| PMES-14 | P1: Salário do mês escolhido pelo usuário | T9, T12, T20 | Implementing |
| PMES-15 | P1: Categorias nos potes, definidas uma vez | T5 | Implementing |
| PMES-16 | P1: Categorias nos potes, definidas uma vez | T5, T15 | Implementing |
| PMES-17 | P1: Categorias nos potes, definidas uma vez | T5, T15 | Implementing |
| PMES-18 | P1: Categorias nos potes, definidas uma vez | T5, T10, T11, T15 | Implementing |
| PMES-19 | P1: Categorias nos potes, definidas uma vez | T14 | Implementing |
| PMES-20 | P1: Categorias nos potes, definidas uma vez | T5, T14 | Implementing |
| PMES-21 | P1: Categorias nos potes, definidas uma vez | T17 | Implementing |
| PMES-22 | P1: Categorias nos potes, definidas uma vez | inline (fora das tarefas) | Implementing |
| PMES-23 | P1: Categorias nos potes, definidas uma vez | T5, T15 | Implementing |
| PMES-24 | P1: Categorias nos potes, definidas uma vez | T14 | Implementing |
| PMES-25 | P1: Potes numa coluna, sem ruído | T17, T20 | Implementing |
| PMES-26 | P1: Potes numa coluna, sem ruído | T17 | Implementing |
| PMES-27 | P1: Potes numa coluna, sem ruído | T17 | Implementing |
| PMES-28 | P1: Potes numa coluna, sem ruído | T16 | Implementing |
| PMES-29 | P1: Potes numa coluna, sem ruído | T16 | Implementing |
| PMES-30 | P1: Potes numa coluna, sem ruído | T17 | Implementing |
| PMES-31 | P1: Potes numa coluna, sem ruído | T17 | Implementing |
| PMES-32 | P1: Potes numa coluna, sem ruído | T5, T18 | Implementing |
| PMES-33 | P1: Potes numa coluna, sem ruído | T16 | Implementing |
| PMES-34 | P1: Potes numa coluna, sem ruído | T17 | Implementing |
| PMES-35 | P1: Previsto recalculado todo mês | T7 | Implementing |
| PMES-36 | P1: Previsto recalculado todo mês | T6 | Implementing |
| PMES-37 | P1: Previsto recalculado todo mês | T6 | Implementing |
| PMES-38 | P1: Previsto recalculado todo mês | T6, T16 | Implementing |
| PMES-39 | P1: Previsto recalculado todo mês | T6, T16 | Implementing |
| PMES-40 | P1: Assistente da primeira vez | T6, T21 | Implementing |
| PMES-41 | P1: Assistente da primeira vez | T21 | Implementing |
| PMES-42 | P1: Assistente da primeira vez | T21 | Implementing |
| PMES-43 | P1: Assistente da primeira vez | T21 | Implementing |
| PMES-44 | P1: Assistente da primeira vez | T6, T10, T11, T21 | Implementing |
| PMES-45 | P1: Assistente da primeira vez | T21 | Implementing |
| PMES-46 | P2: Conferir e aplicar o mês | T19 | Implementing |
| PMES-47 | P2: Conferir e aplicar o mês | T26 | Implementing |
| PMES-48 | P2: Conferir e aplicar o mês | T6, T26 | Implementing |
| PMES-49 | P2: Conferir e aplicar o mês | T26 | Implementing |
| PMES-50 | P2: Um valor de salário na Partilha | T8, T23 | Implementing |
| PMES-51 | P2: Um valor de salário na Partilha | T8, T23 | Implementing |
| PMES-52 | P2: Um valor de salário na Partilha | T24 | Implementing |
| PMES-53 | P1: Previsto recalculado todo mês | T6, T16 | Implementing |
| PMES-54 | P1: Previsto recalculado todo mês | T7, T10, T11, T22 | Implementing |
| PMES-55 | P1: Previsto recalculado todo mês | T7, T10 | Implementing |
| PMES-56 | P1: Tela que se lê de relance | T19 | Implementing |
| PMES-57 | P1: Tela que se lê de relance | T25 | Implementing |
| PMES-58 | P1: Tela que se lê de relance | T25 | Implementing |
| PMES-59 | P1: Tela que se lê de relance | T16 | Implementing |
| PMES-60 | P1: Tela que se lê de relance | T17 | Implementing |
| PMES-61 | P1: Tela que se lê de relance | T26 | Implementing |
| PMES-62 | P1: Tela que se lê de relance | T25, T20 | Implementing |

**Coverage:** 62 total, 62 mapped to tasks, 0 unmapped

---

## Success Criteria

- [ ] Com a conta importada do Mobills, o plano de novembro mostra R$ 4.437,00 depois de confirmar as entradas sugeridas, sem digitar valor.
- [ ] Na primeira vez, o usuário conclui o assistente em menos de 5 minutos.
- [ ] Num mês seguinte sem mudanças, o usuário confirma as entradas e aplica o plano em até 3 cliques.
- [ ] A reavaliação heurística da seção passa de 15 para pelo menos 30 de 40, e o usuário dá pelo menos 8 de 10.
