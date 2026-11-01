# Planejamento das partes Context

**Gathered:** 2026-11-01
**Spec:** `.specs/features/planejamento-das-partes/spec.md`
**Status:** Ready for design

---

## Feature Boundary

Depois de o modelo dividir o salário em partes, cada parte recebe as categorias de despesa que são dela e o previsto de cada categoria no mês, formado pelos padrões de gasto do usuário e pelo que já está certo no mês (recorrências, compras no cartão, parcelas e pendentes). O previsto de cada categoria é a Rota dela no mês. A divisão por recebimento, que move o dinheiro, não muda.

---

## Implementation Decisions

### Relação com as Rotas

- O previsto de cada categoria no mês vira a Rota dela: aplicar o plano cria ou atualiza as Rotas, e editar a Rota muda o previsto. Uma fonte só de limite.

### Unidade do planejamento

- O plano é do mês inteiro, sobre a soma das entradas de salário do mês (emprego, bolsa, vale). A divisão por recebimento continua só para mover o dinheiro.

### Granularidade e caminho dos gastos

- O planejamento é por categoria. Cada categoria pertence a um pote, e as compras no cartão e as recorrências entram no pote pela categoria delas.
- Os padrões do usuário dizem quanto ele gasta em cada categoria; com eles, cada categoria já tem um dinheiro separado dentro do pote.

### Agent's Discretion

- Regras de sugestão do padrão (janela de 3 meses, mínimo de 2 meses com gasto, arredondamento no real inteiro), o previsto como o maior valor entre padrão e certos, a data que conta (`report_date`), os meses planejáveis e o comportamento das travas. Todas estão nas Assumptions da spec e foram aprovadas pelo usuário em 01/11/2026.

### Declined / Undiscussed Gray Areas → Assumptions

- Data que conta, mapa inicial de categorias, valor e critério da sugestão, previsto, total do mês sem salário, meses planejáveis, previsto acima da parte, troca de modelo, travas, Rotas fora do plano, edição ao mesmo tempo e nomes na interface: registrados nas Assumptions da spec.

---

## Specific References

- Exemplo do usuário: salário de R$ 4.000 dividido nos seis potes; os gastos no cartão e as recorrências já caem no pote certo pela categoria; os padrões de gasto por categoria separam o dinheiro de cada categoria dentro do pote.
- Dados da conta de teste (importação do Mobills de 01/11/2026): 1.322 despesas, nenhuma recorrência cadastrada, nenhum cartão e nenhuma parcela formal, e 110 combinações de descrição e categoria que se repetem em 2 meses ou mais (HBO max, internet, Mercado, RU, transporte Oeiras–Picos, Meli+, iFood Club).

---

## Deferred Ideas

- Detectar assinaturas pela descrição (valor fixo todo mês, como HBO max e Meli+) e sugerir criar a recorrência.
- Reconhecer parcelas escritas na descrição ("(2/3)") de dados importados e tratá-las como parcelas futuras.
- Reservar saldo de verdade por categoria dentro da conta (envelope).
