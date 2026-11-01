# Planejamento das partes Design

**Spec**: `.specs/features/planejamento-das-partes/spec.md`
**Status**: Approved

---

## Architecture Overview

O planejamento fica no app `salario`, ao lado do plano de divisão, em dois módulos novos: `padroes.py` (padrões de gasto e sugestões) e `planejamento.py` (mapa de categorias, plano do mês e aplicação nas Rotas). O valor de cada parte sai da mesma função pura da divisão (`calculo.dividir`), com o total do mês no lugar do recebido, para o plano e a divisão darem o mesmo número (AD-056).

O plano do mês tem dois estados:

- **Rascunho** (mês ainda não aplicado): o previsto de cada categoria é calculado na hora, como o maior valor entre o padrão e os certos do mês, ou o ajuste do mês quando existe, mais os gastos planejados.
- **Aplicado**: a aplicação grava as Rotas do mês, e daí em diante **a Rota é o previsto**. Ajustar o previsto, incluir ou excluir um gasto planejado grava na Rota; editar a Rota na tela de Rotas muda o plano sem sincronização nenhuma (PLANO-29), porque é o mesmo registro.

```mermaid
graph TD
    UI[Partilha: Plano do mês] -->|GET/PUT| API[salario/views.py]
    API --> PL[salario/planejamento.py]
    API --> PD[salario/padroes.py]
    PL --> CALC[salario/calculo.dividir]
    PL --> PD
    PL --> CERTOS[certos do mês: Transaction por report_date]
    PL -->|rascunho| AJ[PrevistoAjustado + GastoPlanejado]
    PL -->|aplicar / aplicado| BUD[budgets.Budget]
    PD --> HIST[regras.despesas: 3 meses completos]
    ROTAS[Tela de Rotas] -->|edita limite| BUD
```

### Abordagens consideradas

| Abordagem | Como funciona | Por que não (ou sim) |
| --------- | ------------- | -------------------- |
| **A. Rascunho calculado, Rota como fonte depois de aplicar (escolhida)** | Antes de aplicar, previsto calculado; depois, o previsto é o `Budget.amount_limit` | Uma fonte só depois de aplicar; PLANO-29 sai de graça; nenhuma sincronização |
| B. Tabela própria de previsto sempre, espelhada nas Rotas | `PrevistoDoMes` como fonte e um gancho no salvar da Rota para copiar de volta | Duas fontes do mesmo número e um gancho no `BudgetViewSet` e no `bulk_import` que precisa cobrir todo caminho de escrita |
| C. Tudo calculado sempre, Rota atualizada a cada transação | Signal em `Transaction` recalcula e regrava as Rotas | A Rota mudaria sozinha embaixo do usuário, e cada lançamento custaria uma recomputação do plano |

---

## Code Reuse Analysis

### Existing Components to Leverage

| Component | Location | How to Use |
| --------- | -------- | ---------- |
| `dividir` | `salario/calculo.py:103` | Valor de cada parte sobre o total do mês, sem ajustes nem gastos (PLANO-18) |
| `partes_do_plano`, `gestao_de`, `categorias_de_salario` | `salario/plano.py` | Partes na ordem, gestão e categorias de salário do total do mês (PLANO-15) |
| `historico`, `meses_do_historico` | `salario/referencias.py` | Média de salário para o total estimado (PLANO-16) e janela de 3 meses completos dos padrões (PLANO-08, PLANO-13) |
| `referencia_da_classe`, `mapa_de_classes` | `salario/referencias.py`, `transactions/classes.py` (AD-052) | Classe efetiva de cada categoria para o mapa inicial (PLANO-02) |
| `regras.despesas`, `limites_do_mes`, `mes_atual`, `total` | `reports/regras.py` | Gastos dos padrões e realizado pela `report_date` (AD-046), mês atual em Brasília (AD-008) |
| `BudgetService.get_budget_usage` | `budgets/services.py:6` | Realizado e status de cada Rota no P2 (PLANO-32), já com as subcategorias |
| `normalizar` | `core/texto.py` | Nome da categoria igual ao da parte (PLANO-02) |
| `dinheiro`, `CENTAVO` | `core/valores.py` | Valores na API (AD-041) |
| `OwnedPrimaryKeyRelatedField`, `get_owned_or_400` | `core/fields.py` (AD-032) | Categoria, parte e gasto planejado só do usuário |
| `RecursoLiberado` | `core/travas.py:281` | Exigir `gestao_do_salario` e `orcamentos` nas rotas novas (PLANO-31) |
| `src/lib/dinheiro.ts`, `src/lib/erros.ts`, `apiClient` | frontend (AD-036, AD-041, AD-042) | Conta em centavos, formatação, erros por campo e Sonner |
| `BarraDaDivisao`, `ReferenciasDoMes` | `src/components/salario/` | Padrão visual das partes e dos números do mês |

### Integration Points

| System | Integration Method |
| ------ | ------------------ |
| Plano de divisão (`PUT /salary/plan/`) | As partes passam a aceitar `id` opcional; com `id`, a parte é atualizada no lugar e mantém as categorias dela |
| Rotas (`budgets.Budget`) | Aplicar o plano faz `update_or_create` por `(user, category, month, year)`, protegido pela `unique_budget_per_category_month`; previsto a zero exclui a Rota (PLANO-30) |
| Categorias | `CategoriaNaParte` e `PadraoDeGasto` apontam para `transactions.Category` com `CASCADE`; categoria desativada é filtrada na leitura (Edge Cases) |
| Travas (AD-017, AD-044) | Rotas novas com `RecursoLiberado('gestao_do_salario')` e `RecursoLiberado('orcamentos')`; o `/auth/me` já informa os dois recursos para a interface |

---

## Components

### `salario/padroes.py`

- **Purpose**: Padrões de gasto salvos, sugestões pelo histórico e recusas.
- **Interfaces**:
  - `medias_por_categoria(usuario) -> dict[category_id, Decimal]` - média mensal dos 3 últimos meses completos por categoria principal, com subcategorias somadas e mês sem gasto contando zero (PLANO-08)
  - `meses_com_gasto(usuario) -> dict[category_id, int]` - em quantos meses da janela a categoria teve gasto (PLANO-07, PLANO-13)
  - `sugestoes(usuario) -> list[dict]` - categorias sem padrão, com gasto em 2 dos 3 meses (ou em todos, com menos de 3), fora das recusas ainda válidas (PLANO-12); valor arredondado para cima no real inteiro
  - `salvar(usuario, categoria, valor) -> PadraoDeGasto` - cria ou atualiza (PLANO-09)
  - `excluir(usuario, categoria)` e `recusar(usuario, categoria)` - a recusa guarda a média do momento
  - `padroes_em_json(usuario) -> dict` - salvos com a média atual ao lado (PLANO-11) e sugestões
- **Dependencies**: `regras.despesas`, `referencias.meses_do_historico`
- **Reuses**: a janela do histórico da gestão (SALARIO-56)

### `salario/planejamento.py`

- **Purpose**: Mapa de categorias nas partes, montagem do plano de um mês e aplicação nas Rotas.
- **Interfaces**:
  - `meses_planejaveis() -> list[(ano, mes)]` - o atual e o seguinte em Brasília (PLANO-25)
  - `mapa(usuario, gestao, partes) -> dict[category_id, parte_id | None]` - o salvo ou, sem linha salva, a sugestão inicial: nome igual ao de uma parte, senão a primeira parte da referência da classe, senão "Sem parte" (PLANO-02, PLANO-03)
  - `mover(usuario, categoria, parte | None)` - grava a linha do mapa (PLANO-04)
  - `ao_salvar_plano(gestao, ids_antigos, ids_novos)` - chamado por `plano.salvar_plano`: sem nenhum id antigo entre os novos, apaga o mapa (troca de modelo, PLANO-05); partes excluídas deixam as categorias em "Sem parte" pelo `SET_NULL` (PLANO-06)
  - `total_do_mes(usuario, plano_do_mes) -> (Decimal, origem)` - receitas de salário com `report_date` no mês, efetivadas e pendentes; senão a média do histórico (`estimativa`); senão o `valor_esperado` do usuário (`informado`); senão `None` (PLANO-15 a PLANO-17)
  - `certos(usuario, ano, mes) -> dict[category_id, list[dict]]` - despesas e compras no cartão com `report_date` no mês, sem ajuste de saldo, com `recurring_source`, `is_installment`/`parent_transaction` ou `status=PENDING`, agrupadas pela categoria principal e com a origem (PLANO-20, PLANO-21)
  - `montar(usuario, ano, mes) -> dict` - o corpo do plano: total, partes com valor (por `dividir`), categorias com padrão, certos, ajuste, planejados, previsto, livre, excesso e o grupo "Sem parte" (PLANO-14, PLANO-19, PLANO-22, PLANO-23); no aplicado, previsto = limite da Rota, e no mês atual, realizado e desvio (PLANO-32 a PLANO-34)
  - `ajustar(usuario, ano, mes, categoria, valor)` - rascunho grava `PrevistoAjustado`; aplicado grava a Rota (PLANO-24, PLANO-29)
  - `incluir_planejado(...)` e `excluir_planejado(...)` - no aplicado, soma ou subtrai na Rota e exclui a Rota que chega a zero (PLANO-35, PLANO-37, PLANO-30)
  - `aplicar(usuario, ano, mes)` - sob `select_for_update` do `PlanoDoMes`: grava as Rotas das categorias com previsto maior que zero, apaga as Rotas de categorias planejadas que foram a zero, marca `aplicado_em` e apaga os `PrevistoAjustado` do mês, que deixam de valer (PLANO-26 a PLANO-28, PLANO-30)
- **Dependencies**: `padroes`, `calculo.dividir`, `plano`, `referencias.historico`, `budgets.Budget`, `BudgetService`
- **Reuses**: `regras` e o padrão de travas e transação atômica do app

### Rotas novas em `salario/urls.py` e `salario/views.py`

| Método e rota | Corpo | Requisitos |
| ------------- | ----- | ---------- |
| `GET /salary/spending-patterns/` | - | PLANO-07, PLANO-11 |
| `PUT /salary/spending-patterns/<category_id>/` | `{value}` | PLANO-09, PLANO-10 |
| `DELETE /salary/spending-patterns/<category_id>/` | - | PLANO-09 |
| `POST /salary/spending-patterns/<category_id>/dismiss/` | - | PLANO-12 |
| `PUT /salary/category-parts/` | `{category, part}` (`part` nulo = "Sem parte") | PLANO-04 |
| `GET /salary/month-plan/?year=&month=` | - | PLANO-14 a PLANO-23, PLANO-32 a PLANO-34 |
| `PUT /salary/month-plan/` | `{year, month, expected_amount}` | PLANO-17 |
| `PUT /salary/month-plan/forecast/` | `{year, month, category, value}` | PLANO-24, PLANO-29 |
| `POST /salary/month-plan/apply/` | `{year, month}` | PLANO-26 a PLANO-28 |
| `POST /salary/month-plan/planned/` | `{year, month, description, category, value}` | PLANO-35, PLANO-36 |
| `DELETE /salary/month-plan/planned/<id>/` | - | PLANO-37 |

- Todas com `[IsAuthenticated, RecursoLiberado('gestao_do_salario'), RecursoLiberado('orcamentos')]` (PLANO-31). O `GET` aceita qualquer mês; as escritas fora do atual e do seguinte respondem 400 com "Só o mês atual e o seguinte podem ser planejados." Parâmetros desconhecidos respondem 400 (`ParametrosConhecidosMixin`, AD-022).
- `PlanPartSerializer` ganha `id` opcional, conferido contra as partes do próprio plano.
- As escritas respondem 200 (201 no gasto planejado novo) com o corpo atualizado: o plano do mês, o mapa gravado ou a lista de padrões. A interface não precisa reler depois de gravar, exceto ao mover categoria.
- `DELETE` de um padrão que não existe, numa categoria válida, responde 200 (idempotente).
- No corpo do plano do mês, `unassigned.categories` traz só as categorias "Sem parte" com previsto (PLANO-23); `unassigned.without_forecast` traz as sem previsto, fora do total, para receberem parte, padrão ou gasto planejado na tela (PLANO-04, PLANO-09, PLANO-35).

### Frontend: seção "Plano do mês" na Partilha

- **Location**: `src/components/salario/`
  - `PlanoDoMes.tsx` - container: seletor do mês (atual e seguinte; anteriores só leitura), total do mês com a origem ("Estimativa pela média dos últimos meses"), campo do valor esperado (PLANO-17), botão "Aplicar nas Rotas" e o estado aplicado
  - `ParteDoMes.tsx` - um cartão por parte: valor, previsto, livre e o alerta de excesso (PLANO-22); lista de `CategoriaDoPlano`
  - `CategoriaDoPlano.tsx` - linha da categoria: previsto editável, seletor da parte (PLANO-04), certos por origem ao abrir (PLANO-21), realizado e desvio no mês atual (PLANO-32)
  - `PadroesDeGasto.tsx` - painel lateral (`Sheet`) com sugestões (aceitar, editar, recusar) e padrões salvos com a média ao lado
  - `GastoPlanejadoForm.tsx` - diálogo de descrição, categoria e valor (PLANO-35, PLANO-36)
- **Integration**: `GestaoDoSalario.tsx` renderiza `PlanoDoMes` abaixo do `ResumoDoPlano` quando `has_plan`; sem plano, a mensagem "Salve um plano de divisão para planejar as partes." O `EditorDoPlano` passa a enviar o `id` das partes vindas do plano salvo, e as partes de um modelo vão sem `id`.
- **Services**: `src/services/salario.ts` ganha as chamadas novas; tipos em `src/types`.
- **Reuses**: `MoneyInput`, `Sheet`, `Select`, `Badge`, `Alert` com listra (D-05), Barra de rota (AZ-17) para previsto × realizado, `dinheiro.ts` e `erros.ts`.

---

## Data Models

### `PadraoDeGasto`

```python
class PadraoDeGasto(models.Model):
    user = FK(User, CASCADE, related_name='padroes_de_gasto')
    categoria = FK('transactions.Category', CASCADE, related_name='+')   # categoria principal
    valor = Decimal(12, 2)                                                # >= 0
    atualizado_em = DateTime(auto_now=True)
    # UniqueConstraint(user, categoria)
```

### `SugestaoRecusada`

```python
class SugestaoRecusada(models.Model):
    user = FK(User, CASCADE, related_name='+')
    categoria = FK('transactions.Category', CASCADE, related_name='+')
    media_na_recusa = Decimal(12, 2)      # volta a sugerir quando a média muda mais de 20% (PLANO-12)
    # UniqueConstraint(user, categoria)
```

### `CategoriaNaParte`

```python
class CategoriaNaParte(models.Model):
    gestao = FK(GestaoDoSalario, CASCADE, related_name='categorias_nas_partes')
    categoria = FK('transactions.Category', CASCADE, related_name='+')
    parte = FK(ParteDoPlano, SET_NULL, null=True)   # nulo = "Sem parte" escolhido (PLANO-06)
    # UniqueConstraint(gestao, categoria): no máximo uma parte por categoria (PLANO-01)
```

Sem linha para uma categoria, vale a sugestão inicial (PLANO-02).

### `PlanoDoMes`, `PrevistoAjustado`, `GastoPlanejado`

```python
class PlanoDoMes(models.Model):
    gestao = FK(GestaoDoSalario, CASCADE, related_name='planos_do_mes')
    ano = PositiveInteger; mes = PositiveSmallInteger
    valor_esperado = Decimal(12, 2, null=True)   # PLANO-17
    aplicado_em = DateTime(null=True)            # rascunho -> aplicado
    # UniqueConstraint(gestao, ano, mes)

class PrevistoAjustado(models.Model):            # só no rascunho (PLANO-24)
    plano = FK(PlanoDoMes, CASCADE, related_name='ajustes')
    categoria = FK('transactions.Category', CASCADE, related_name='+')
    valor = Decimal(12, 2)                        # o previsto final da categoria no mês
    # UniqueConstraint(plano, categoria)

class GastoPlanejado(models.Model):              # PLANO-35
    id = UUID(primary key)
    plano = FK(PlanoDoMes, CASCADE, related_name='planejados')
    descricao = Char(120)
    categoria = FK('transactions.Category', CASCADE, related_name='+')
    valor = Decimal(12, 2)                        # > 0
```

**Previsto de uma categoria no mês:**

- Rascunho com ajuste: `ajuste` (já é o valor final; incluir ou excluir um planejado soma ou subtrai no ajuste).
- Rascunho sem ajuste: `max(padrao, soma dos certos) + soma dos planejados`.
- Aplicado: o `amount_limit` da Rota da categoria no mês, ou zero sem Rota.

**Relationships**: tudo pendurado na `GestaoDoSalario` (uma por usuário) ou no próprio usuário, então a exclusão da conta apaga em cascata (AD-018, AD-050: entram em `MODELOS_DO_USUARIO`).

---

## Error Handling Strategy

| Error Scenario | Handling | User Impact |
| -------------- | -------- | ----------- |
| Valor do padrão ou do previsto fora de 0 a 9.999.999.999,99 | 400 no campo `value` (PLANO-10) | Mensagem junto do campo, valor digitado preservado |
| Gasto planejado sem descrição, categoria ou com valor ≤ 0 | 400 por campo (PLANO-36) | Erros nos campos do diálogo |
| Escrita num mês que não é o atual nem o seguinte | 400 com `detail` | Aviso no Sonner; meses passados já aparecem só para leitura |
| Categoria, parte ou gasto de outro usuário | 400 no campo ou 404 no endereço, igual a inexistente (AD-010, AD-032) | Mensagem de "não encontrada" |
| Recurso travado | 403 pelo `RecursoLiberado` (PLANO-31) | Seção travada com o nome do recurso que falta |
| Aplicar sem plano de divisão salvo | 400 com `detail` "Salve um plano de divisão para planejar as partes." | Mesmo texto do estado vazio |
| Sem plano de divisão salvo | `GET /salary/month-plan/` responde `has_plan: false` | "Salve um plano de divisão para planejar as partes." |
| Sem salário, histórico nem valor esperado | Total `null`, partes sem valor | Campo "Quanto você espera receber neste mês" em destaque |
| Falha no meio da aplicação | `ATOMIC_REQUESTS`: nenhuma Rota gravada | Aviso com "Tentar de novo" (AD-042) |

---

## Risks & Concerns

| Concern | Location (file:line) | Impact | Mitigation |
| ------- | -------------------- | ------ | ---------- |
| Salvar o plano apaga e recria todas as partes | `salario/plano.py:84-85` | Os ids mudam a cada gravação e o `CASCADE`/`SET_NULL` apagaria o mapa de categorias toda vez | `salvar_plano` passa a atualizar no lugar as partes com `id`, criar as sem `id` e excluir as que sumiram; testes da gestão do salário cobrem que a divisão continua igual |
| As divisões guardam as partes só pelo nome e pela ordem nos itens | `salario/models.py` (`ItemDaDivisao`) | Nenhum, mas confirma que mudar o `salvar_plano` não quebra histórico | Nada a fazer; registrado para o Verifier |
| `BudgetService` com comentários de decisão antiga e soma de 1 nível de subcategorias | `budgets/services.py:13-27` | O realizado do plano herda essa regra | O plano usa a mesma regra (categoria principal + subcategorias), então previsto e realizado batem; a limpeza dos comentários fica fora |
| `regras.despesas` não conta despesa pendente | `reports/regras.py:84-94` | O realizado ignora pendentes, enquanto os certos as incluem | Esperado: certos são o que vai sair; realizado é o que saiu. A interface separa "Previsto", "Certos" e "Realizado" |
| Dados importados sem recorrência, cartão ou parcela | conta de teste (`context.md`) | Os certos ficam vazios para quem vem do Mobills | Os padrões sugeridos são a fonte principal; um teste usa um histórico só com despesas avulsas |
| `GestaoDoSalario.tsx` já concentra a página | `src/components/salario/GestaoDoSalario.tsx` | Crescer o componente aumenta o risco de regressão | `PlanoDoMes` busca os próprios dados e só recebe `has_plan` e as partes |
| Consultas por categoria no plano | `planejamento.montar` | N+1 com muitas categorias | Uma agregação por fonte (`values('categoria_principal').annotate(Sum)`), com a categoria principal por `Coalesce(category__parent_id, category_id)` |

---

## Tech Decisions (only non-obvious ones)

| Decision | Choice | Rationale |
| -------- | ------ | --------- |
| Fonte do previsto depois de aplicar | A Rota (`Budget.amount_limit`) | Uma fonte só; PLANO-29 sem sincronização (AD-058) |
| Detectar troca de modelo | Nenhum id de parte antiga entre as novas | O servidor não sabe qual modelo a interface usou; com o `id` opcional, editar mantém e trocar de modelo zera (AD-059) |
| Ajuste do rascunho | Valor final da categoria no mês | Evita conta de "padrão menos planejados" na interface |
| Arredondamento da sugestão | Para cima no real inteiro (`ROUND_CEILING` em `Decimal`) | Assumption aprovada; nunca sugere abaixo da média |
| Valor das partes | `calculo.dividir(total, partes)` | Mesma regra da divisão (AD-056) |
