# Partilha: o fluxo do mês

Este é o documento único da página Partilha (`/salario`). Ele substitui as specs `gestao-do-salario`, `planejamento-das-partes` e `plano-do-mes-intuitivo`, que diziam coisas diferentes sobre a mesma página. As decisões de projeto continuam no `STATE.md` (AD-053 a AD-069). O visual segue a seção 7.1 do `DESIGN.md` do frontend.

## A ideia

O usuário monta uma vez e repete todo mês. Ele diz uma vez quais categorias e quais contas são de cada pote. A partir disso, o mês seguinte começa do mesmo ponto: as entradas sugeridas, os potes com as categorias, as Rotas e as transferências para as contas certas. Tudo pode ser mudado a qualquer momento e vale dali em diante.

## A linha

A página é um caminho só, de cima para baixo, para um mês: **Plano → Entradas → Potes → Aplicação**. O seletor do mês fica no topo, e cada etapa mostra se está concluída, se é a da vez ou se está pendente. Não existe outra seção que divida o salário.

### 1. Plano

- Aqui fica o modelo de divisão (seis potes, 50/30/20, pague-se primeiro ou personalizado), com os potes na ordem e a regra de cada um (percentual ou valor fixo).
- **Contas do pote (AD-066).** Cada pote tem uma ou mais contas, onde o dinheiro dele fica, ou uma meta. A primeira conta recebe as transferências. As outras são contas que também guardam o dinheiro do pote. Por exemplo, Necessidades fica com Banco Inter e Conta do vale alimentação, e as transferências vão para o Banco Inter. A mesma conta pode estar em mais de um pote; quando a conta decide um pote (sugestão do destino de uma entrada, "Já está em"), vale o primeiro na ordem do plano. Pote sem conta deixa o dinheiro na conta onde a entrada caiu, e a tela diz qual é essa conta.
- Cada pote tem a explicação dele, a mesma do "Como funciona" do modelo.
- Editar o plano, as contas dos potes e trocar de modelo acontecem aqui. Trocar de modelo avisa que as categorias voltam para "A distribuir".
- Na primeira vez, sem plano salvo, esta etapa é a escolha do modelo, e as outras ficam pendentes.

### 2. Entradas

- O usuário escolhe as receitas que pagam o mês. A janela vai do dia 1 do mês anterior ao fim do mês, e uma receita conta para um mês só (AD-060).
- Sem nenhuma escolha, o sistema sugere: as receitas das categorias de salário do mês e dos últimos 7 dias do mês anterior ou, se o mês anterior foi confirmado, as receitas que repetem as dele. A sugestão aparece como sugestão até ser confirmada.
- **Destino de cada entrada (AD-066).** Cada entrada tem um destino:
  - "Dividir entre os potes": é o padrão.
  - "Tudo para {pote}": a entrada inteira vai para um pote só. Exemplo: o vale alimentação, todo para Necessidades.
  - **Sugestão do destino:** é o destino da entrada da mesma categoria e conta no mês anterior; sem ela, "Tudo para" o pote dono da conta da entrada, quando a conta é de um pote; sem nada disso, dividir.
- O salário do mês é a soma das entradas. Só as entradas "Dividir" passam pelas regras do plano; as "Tudo para" somam inteiras no pote delas.
- Cada entrada mostra o estado do dinheiro dela:
  - "Dividida em dd/mm";
  - "A dividir";
  - "Já está em {pote}": entrada "Tudo para" um pote que caiu numa conta desse pote, e por isso não precisa de transferência.
- Sem receita nenhuma, o usuário pode informar um valor esperado. A média dos últimos meses é só uma dica.
- As categorias que contam como salário (para a sugestão) se ajustam aqui, em "Categorias de salário".
- O fluxo do salário mostra as entradas indo para os potes: as "Dividir" se dividem pelas regras e as "Tudo para" vão direto ao pote.

### 3. Potes

- Cada pote mostra o valor dele no mês, as contas dele, o previsto das categorias, o que já saiu no mês, o livre e quanto do dinheiro dele já chegou às contas dele: "R$ X já transferidos de R$ Y". O valor é o das regras sobre as entradas "Dividir", com os fixos primeiro e os percentuais sobre o resto (AD-056), mais as entradas "Tudo para" ele.
- **Conta de cada categoria (AD-068).** Num pote com mais de uma conta, cada categoria mostra para qual conta vai o dinheiro dela; o padrão é a primeira conta. A escolha vale para todos os meses e pode ser trocada a qualquer momento. O pote mostra quanto cabe em cada conta: cada conta a mais recebe a soma do previsto das categorias dela, e a primeira recebe o resto do valor do pote, inclusive o livre (por exemplo, Necessidades com R$ 2.440,35: Conta do vale alimentação R$ 500,00 para Supermercado e Banco Inter R$ 1.940,35).
- **Pote de guardar.** É o pote que não tem categorias de gasto, como Liberdade financeira e Poupança. A linha dele diz para onde o dinheiro vai ("Guardado em Mercado Pago"), sem tratar a falta de categorias como pendência.
- As categorias ficam dentro dos potes. Categoria sem escolha fica em "A distribuir" e não conta em nenhum pote; "Aceitar sugestões" resolve as que têm sugestão em um clique. "Fora dos potes" é escolha do usuário (AD-061). A escolha vale para todos os meses.
- O previsto de cada categoria é recalculado a cada mês: a média dos 3 meses completos anteriores ou os gastos certos do mês, o que for maior, mais os gastos planejados. Editar o previsto vale só para aquele mês, e "Usar R$ X de {mês}" traz o limite da Rota do mês anterior (AD-063).
- **Mês atípico (AD-066).** Quando o gasto de um dos 3 meses passa de 3 vezes a mediana dos três, esse mês fica fora da média, e a linha avisa: "Outubro ficou fora: gasto atípico (Moto R$ 23.223,00)". Exige que a mediana seja maior que zero.
- O que já saiu aparece por categoria e por pote assim que houver gasto; antes disso, a linha mostra só o previsto.
- "Médias de gasto" (antes "Padrões de gasto") mostra, só para consulta, a média de cada categoria, os meses e o pote.

### 4. Aplicação

Duas ações, nesta ordem, cada uma com o estado dela:

1. **Limites nas Rotas:** o previsto de cada categoria que está num pote vira a Rota dela no mês, com a prévia "Vai criar N Rotas e atualizar M". Categoria em "A distribuir" ou "Fora dos potes" não vira Rota: é só sugestão. Depois de aplicar, a Rota é o previsto (AD-058).
2. **Dinheiro nos potes:** cada entrada "A dividir" tem "Dividir", que abre a revisão.
   - **Entrada "Dividir":** a revisão transfere para as contas de cada pote o valor dele, descontando o que já saiu da entrada desde que ela caiu (AD-057, AD-065). Nada é transferido para a conta que é a própria conta da entrada.
   - **Para qual conta do pote (AD-068):** a parte do pote vai primeiro às contas a mais, até completar o que cabe em cada uma no mês (o previsto das categorias dela, menos o que já chegou nela no mês, por divisões anteriores ou por entradas que caíram nela com destino nesse pote); o resto vai para a primeira conta. Por exemplo, com o vale (R$ 437,00) já na Conta do vale alimentação, a divisão da Bolsa leva R$ 63,00 para ela e o resto de Necessidades para o Banco Inter.
   - **Entrada "Tudo para" um pote, numa conta de outro dono:** a revisão transfere o valor inteiro, menos o que já saiu, para a primeira conta do pote.
   - **Entrada já numa conta do pote:** não tem nada a dividir e aparece como "Já está em {pote}".
   - As divisões feitas ficam listadas, com "Desfazer" enquanto valer o prazo.
   - Se as transferências de uma divisão forem apagadas fora da Partilha, ela se desfaz sozinha e a entrada volta a "A dividir"; com só parte delas apagada, o pote conta só as que existem (AD-067).

**A próxima ação** é o único botão dourado, na barra fixa, e segue a ordem das etapas: confirmar as entradas, depois distribuir as categorias ("Distribuir 19 categorias" leva à faixa "A distribuir"), aplicar nas Rotas e dividir cada entrada.

### O que já saiu da entrada (AD-065)

A revisão conta só o que saiu da conta onde a entrada caiu, da data dela até hoje ou até o próximo salário nessa conta: despesas, compras no cartão pagas pela conta (pela data do pagamento), transferências e aportes. O dinheiro que já estava em outras contas nunca entra. O total sempre fecha: o que já saiu mais o que será transferido é o valor da entrada.

- **Cada saída pode ser repartida entre potes.** Por padrão, ela vai inteira para um pote. Com "Repartir", o usuário divide em valores por pote. A soma das partes não passa do valor da saída, e o que não for repartido não é descontado.
- **Sugestão:**
  - a transferência vai para o pote dono da conta que recebeu;
  - o aporte vai para o pote da meta;
  - a despesa e a compra no cartão vão para o pote da categoria pelo mapa de categorias (AD-061) ou, sem mapa, pela classe.
- **Ajuda para repartir, sem cálculo automático:** numa transferência para outra conta do usuário, a revisão mostra o que saiu dessa conta desde a transferência. Quem decide quanto daquilo veio da entrada é o usuário.

### Dinheiro comprometido (AD-069)

O usuário não pode achar que tem o salário inteiro livre quando parte dele já tem dono. A página mostra o comprometido do mês antes das etapas, logo abaixo do seletor do mês.

- **O que entra no comprometido:**
  - os gastos certos do mês, como hoje: pendentes, parcelas e recorrentes de cada categoria (as faturas importadas do Mobills chegam como despesas pendentes);
  - os gastos que se repetem todo mês e ainda não foram lançados;
  - as despesas pendentes sem categoria.
- **Gasto que se repete.** Mesma descrição (sem acento, sem caixa e sem a marca de parcela) e mesma categoria, uma vez só por mês, em pelo menos 2 dos 3 meses da média, incluindo o mais recente, com valor variando até 10% do último. Ele aparece no dia mediano, com o último valor. A parcela seguinte leva o número seguinte ("Cadeira Gamer (4/5)"), e a última parcela (n/n) para de repetir. Gasto com mais de um lançamento no mesmo mês, como o supermercado, não é um gasto que se repete.
- **Sem contar duas vezes.** Assim que aparece no mês um lançamento da mesma descrição e categoria, pago ou pendente, o gasto que se repete passa a ser aquele lançamento. O comprometido também é parte do previsto da categoria (o previsto nunca fica abaixo dele), e não uma soma a mais.
- **Sugestão não é ação.** Nada é lançado sozinho. Cada gasto que se repete tem "Não repete mais", que vale para os meses seguintes e pode ser desfeito; se um gasto do grupo aparecer depois, ele volta a repetir.
- **O resumo:** o salário do mês, o comprometido e o não comprometido (salário menos comprometido; o "Livre" do plano é outra conta, que desconta o previsto inteiro), com o comprometido aberto em lançados a pagar, já pagos e que se repetem. Ao abrir, uma linha do tempo do mês, pela data, mostra cada gasto com o pote e a situação: pago, pendente, vai repetir ou atrasado (data passada e ainda não pago).
- **Fora dos potes.** O que está comprometido em categorias sem pote, ou sem categoria, aparece num aviso próprio: esse dinheiro também sai do salário.
- **Em cada pote:** "R$ X dos R$ Y já têm dono", e a barra do pote mostra o comprometido antes do resto do previsto.
- Só os meses a partir do atual têm gastos que se repetem; os passados mostram o que aconteceu.
- **Dinheiro em conta (AD-070).** O usuário liga ou desliga "Somar o dinheiro em conta". Ligado, o resumo mostra também o que está nas contas marcadas, sem o salário do mês que caiu nelas (para não contar o salário duas vezes), e o não comprometido passa a ser o salário mais esse dinheiro em conta, menos o que ainda vai sair (a pagar e que se repete; o já pago já saiu das contas). A escolha das contas fica numa janela própria, com busca e "Marcar todas"/"Desmarcar todas", para não poluir a tela mesmo com 50 contas; o resumo mostra só "N de M contas". Por padrão todas as contas ativas entram, e a conta criada depois entra sozinha. Ligar, desligar e as contas valem para todos os meses.

## O que saiu da página

- A seção "Salário recebido" no topo: as entradas e o "Dividir" foram para as etapas 2 e 4.
- O cartão "Seu plano" separado, com o campo "Simular com", virou a etapa 1.
- A coluna lateral:
  - "Entradas do salário" foi para a etapa 2;
  - "Divisões recentes" foi para a etapa 4;
  - "Comprometido no mês" saiu da coluna e voltou como o resumo do comprometido acima das etapas (AD-069);
  - "Seu histórico" saiu.
- O assistente da primeira vez: a própria página, em etapas, faz esse papel.

## Como saber que funciona

Com os dados importados do Mobills, em novembro:

- **Destinos e potes:** o vale alimentação tem destino "Tudo para Necessidades" e aparece "Já está em Necessidades". A Bolsa IC é "Dividir". Necessidades vale 55% de R$ 4.000 mais R$ 437.
- **Rotas:** a prévia conta só as categorias que estão em potes.
- **Média de Transporte:** fica sem o mês da moto, com o aviso do mês atípico.
- **Potes de guardar:** dizem onde o dinheiro fica.
- **Próxima ação:** a barra fixa aponta para a etapa pendente.
