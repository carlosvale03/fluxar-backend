# Partilha: o fluxo do mês

Documento único da página Partilha (`/salario`). Substitui as specs `gestao-do-salario`, `planejamento-das-partes` e `plano-do-mes-intuitivo`, que diziam coisas diferentes sobre a mesma página. As decisões de projeto continuam no `STATE.md` (AD-053 a AD-064). O visual segue a seção 7.1 do `DESIGN.md` do frontend.

## A linha

A página é um caminho só, de cima para baixo, para um mês: **Plano → Entradas → Potes → Aplicação**. O seletor do mês fica no topo, e cada etapa mostra se está concluída, se é a da vez ou se está pendente. Não existe outra seção que divida o salário.

### 1. Plano

- O modelo de divisão (seis potes, 50/30/20, pague-se primeiro ou personalizado), com os potes na ordem, a regra de cada um (percentual ou valor fixo) e a conta ou meta de destino.
- Cada pote tem a explicação dele, a mesma do "Como funciona" do modelo.
- Editar o plano e trocar de modelo acontecem aqui. Trocar de modelo avisa que as categorias voltam para "A distribuir".
- Na primeira vez, sem plano salvo, esta etapa é a escolha do modelo, e as outras ficam pendentes.

### 2. Entradas

- O usuário escolhe as receitas que pagam o mês. A janela vai do dia 1 do mês anterior ao fim do mês, e uma receita conta para um mês só. A soma delas é o salário do mês (AD-060).
- Sem nenhuma escolha, o sistema sugere: as receitas das categorias de salário do mês e dos últimos 7 dias do mês anterior ou, se o mês anterior foi confirmado, as receitas que repetem as dele. A sugestão aparece como sugestão até ser confirmada.
- Sem receita nenhuma, o usuário pode informar um valor esperado. A média dos últimos meses é só uma dica.
- Cada entrada mostra se o dinheiro dela já foi dividido entre as contas dos potes ("Dividida em dd/mm") ou não ("A dividir").
- As categorias que contam como salário (para a sugestão) se ajustam aqui, num link "Categorias de salário".
- O fluxo do salário mostra as entradas se dividindo nos potes.

### 3. Potes

- Cada pote mostra o valor dele no mês (as regras do plano sobre o salário do mês: fixos primeiro, percentuais sobre o resto, AD-056), o previsto das categorias, o que já saiu no mês e o livre.
- A explicação do pote fica à mão, como no Plano.
- As categorias ficam dentro dos potes. Categoria sem escolha fica em "A distribuir" e não conta em nenhum pote; "Aceitar sugestões" resolve em um clique. "Fora dos potes" é escolha do usuário (AD-061). A escolha vale para todos os meses.
- O previsto de cada categoria é recalculado a cada mês: a média dos 3 meses completos anteriores ou os gastos certos do mês, o que for maior, mais os gastos planejados. Editar o previsto vale só para aquele mês, e "Usar R$ X de {mês}" traz o limite da Rota do mês anterior (AD-063).
- O que já saiu aparece por categoria e por pote assim que houver gasto; antes disso, a linha mostra só o previsto.

### 4. Aplicação

Duas ações, nesta ordem, cada uma com o estado dela:

1. **Limites nas Rotas:** o previsto de cada categoria vira a Rota dela no mês, com a prévia "Vai criar N Rotas e atualizar M". Depois de aplicar, a Rota é o previsto (AD-058).
2. **Dinheiro nos potes:** cada entrada "A dividir" tem "Dividir", que abre a revisão da divisão. A revisão transfere para a conta de cada pote o valor dele, descontando o que já saiu da entrada desde que ela caiu (AD-057). As divisões feitas ficam listadas, com "Desfazer" enquanto valer o prazo.

### O que já saiu da entrada (AD-065)

A revisão segue o dinheiro da entrada, sem inventar dinheiro que não existe e sem ignorar o que existe:

- **Saídas diretas.** As saídas da conta onde a entrada caiu, da data dela até hoje ou até o próximo salário nessa conta: despesas, compras no cartão pagas pela conta (pela data do pagamento) e transferências para metas. Cada uma é descontada de um pote.
- **Transferência para outra conta sua vira um lote.** O valor transferido passa a ser acompanhado na conta de destino, a partir da data da transferência. O dinheiro que já estava lá antes não entra.
- **Gastos na outra conta consomem o lote.** As saídas da conta de destino depois da transferência saem primeiro do lote, em ordem de data, até ele acabar. Cada gasto conta só pela parte que o lote cobriu: com R$ 350 já na conta e R$ 8 transferidos, um pagamento de R$ 357,95 conta R$ 8 da entrada. Um gasto já coberto por outro lote conta só pelo que sobrou dele.
- **A sobra do lote** (transferido menos o que foi gasto) é dinheiro da entrada que ainda está na outra conta. Ela é sugerida para o pote cuja conta de destino é aquela; sem pote nessa conta, o usuário escolhe.
- **Um nível só.** Uma transferência que sai da conta de destino dentro do lote conta como gasto do lote, para o usuário escolher o pote, sem ser seguida de novo.
- **Sugestão de pote** de cada gasto, direto ou do lote: o pote da categoria pelo mapa de categorias (AD-061); sem mapa, pela classe da despesa.
- Cada pote recebe na transferência o valor dele menos tudo o que já saiu dele, direto ou pelos lotes. A soma continua o valor da entrada.

O botão dourado da página é sempre a próxima ação pendente desta etapa. Uma barra fixa no rodapé mostra o previsto, o livre e essa ação.

## O que saiu da página

- A seção "Salário recebido" no topo: as entradas e o "Dividir" foram para as etapas 2 e 4.
- O cartão "Seu plano" separado, com o campo "Simular com": virou a etapa 1. O valor de cada pote aparece na etapa 3, sobre o salário do mês.
- A coluna lateral: "Entradas do salário" foi para a etapa 2; "Divisões recentes", para a etapa 4. "Comprometido no mês" e "Seu histórico" saíram, porque os gastos certos já entram no previsto e a média aparece como dica.
- O assistente da primeira vez: a própria página, em etapas, faz esse papel.

## Como saber que funciona

- Com os dados importados do Mobills, novembro mostra R$ 4.437,00 em Entradas, com as duas receitas de 30/10 marcadas "A dividir".
- Os potes somam o valor deles a partir desse total, e cada um abre a explicação.
- Aplicar cria as Rotas. "Dividir" numa entrada abre a revisão, que desconta o que já saiu, e depois a entrada aparece como "Dividida".
