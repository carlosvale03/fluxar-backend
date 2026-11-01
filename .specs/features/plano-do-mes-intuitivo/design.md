# Plano do mês intuitivo Design

**Spec**: `.specs/features/plano-do-mes-intuitivo/spec.md`
**Status**: Approved

---

## Architecture Overview

A feature reaproveita o planejamento do app `salario`, mudando três pontos:

- **De onde vem o total do mês.** As entradas escolhidas pelo usuário substituem a soma automática por categoria de salário e a média do histórico.
- **Categoria sem escolha gravada.** Hoje ela conta pelo pote sugerido; passa a ficar em "A distribuir".
- **Seção "Plano do mês".** É reescrita no frontend, com componentes menores e um assistente da primeira vez.

O cálculo do previsto, dos certos, do realizado e da aplicação nas Rotas não muda (AD-058).

**Entradas do mês:**
- **Guarda.** Ficam numa tabela nova, `EntradaDoMes`, com uma linha por transação escolhida. O `OneToOneField` para a transação garante no banco que uma entrada conta para um mês só (PMES-04).
- **Exclusão e edição.** O `CASCADE` tira da escolha a entrada excluída (PMES-09). O valor é lido da transação a cada montagem, então uma edição aparece sozinha (PMES-10).
- **Sugestão.** Não é gravada: é calculada na leitura enquanto o mês não tem entradas confirmadas (PMES-05 a PMES-07).

```mermaid
graph TD
    UI[Partilha: Plano do mês] -->|GET/PUT| API[salario/views.py]
    API --> ENT[salario/entradas.py]
    API --> PL[salario/planejamento.py]
    API --> PD[salario/padroes.py]
    ENT --> TX[transactions.Transaction INCOME]
    ENT --> EM[EntradaDoMes]
    PL -->|total do mês| ENT
    PL -->|mapa: a distribuir, potes, fora| MAPA[CategoriaNaParte]
    PL --> CALC[calculo.dividir]
    PL -->|aplicar| BUD[budgets.Budget]
    UI --> ASS[AssistenteDoPlano]
    ASS -->|passo 1| ENT
    ASS -->|passo 2| MAPA
    ASS -->|passo 3| PD
```

### Abordagens consideradas

| Abordagem | Como funciona | Por que não (ou sim) |
| --------- | ------------- | -------------------- |
| **A. Tabela de entradas por mês com `OneToOne` na transação (escolhida)** | `EntradaDoMes(plano, transacao)`; o total soma os valores atuais das transações | A unicidade de "um mês só" fica no banco; exclusão e edição da transação se refletem sozinhas; sugestão calculada, sem estado a limpar |
| B. Campo `mes_do_salario` na própria `Transaction` | A receita guarda para qual mês conta | Mistura uma regra da Partilha no modelo central de transações, que a importação, a edição e a exportação tocam; exige migração numa tabela grande |
| C. Lista de ids num `JSONField` do `PlanoDoMes` | Ids das transações escolhidas | Sem integridade referencial: entrada excluída fica pendurada e a unicidade entre meses precisa ser verificada à mão |

---

## Code Reuse Analysis

### Existing Components to Leverage

| Component | Location | How to Use |
| --------- | -------- | ---------- |
| `total_do_mes`, `montar`, `mapa`, `sugestao_inicial`, `mover`, `aplicar` | `salario/planejamento.py` | `total_do_mes` passa a ler as entradas; `mapa` passa a separar distribuídas, fora dos potes e a distribuir; `sugestao_inicial` vira a sugestão mostrada em "A distribuir" |
| `_plano_do_mes_travado`, `meses_planejaveis` | `salario/planejamento.py:154, 396` | Escritas das entradas e do assistente no mesmo padrão de trava e de meses planejáveis |
| `padroes.sugestoes`, `padroes.salvar` | `salario/padroes.py` | Sugestão de padrão por categoria no corpo do plano (PMES-35) e "Usar todas" (PMES-38) |
| `plano.categorias_de_salario`, `plano.gestao_de` | `salario/plano.py` | Sugestão da primeira vez (PMES-05) |
| `historico` | `salario/referencias.py:74` | Média de salário como dica (PMES-13) |
| `regras.limites_do_mes`, `regras.mes_atual`, `mes_seguinte` | `reports/regras.py`, `salario/` | Janela das entradas (PMES-01) e datas em Brasília (AD-008) |
| `OwnedPrimaryKeyRelatedField`, `get_owned_or_400` | `core/fields.py` (AD-032) | Transações escolhidas só do usuário (Edge Cases) |
| `RecursoLiberado`, `ParametrosConhecidosMixin` | `core/travas.py`, `core/` (AD-017, AD-022) | Travas e parâmetros nas rotas novas |
| `Sheet`, `Popover`, `Checkbox`, `MoneyInput`, `Badge`, `Button`, `BarraDeRota` | `src/components/ui/` | Lista de entradas (Sheet), escolha do pote (Popover), marcação das entradas (Checkbox) |
| `dinheiro.ts`, `erros.ts`, `apiClient` | `src/lib/`, `src/services/` (AD-036, AD-041, AD-042) | Conta em centavos, erros por campo, Sonner |
| `GastoPlanejadoForm`, `PadroesDeGasto` | `src/components/salario/` | Mantidos; `PadroesDeGasto` ganha o pote de cada categoria (PMES-39) |

### Integration Points

| System | Integration Method |
| ------ | ------------------ |
| Transações | `EntradaDoMes.transacao` é `OneToOneField(Transaction, CASCADE)`; nenhuma mudança no app `transactions` além do `created_at` da categoria |
| Categorias | `Category` ganha `created_at` (nulo nas existentes) para a marca "Nova" (PMES-23) |
| Mapa de categorias (AD-059) | `CategoriaNaParte` ganha `gravada_em`; sem linha = "A distribuir"; linha com `parte` nula = "Fora dos potes" |
| Referências da Partilha (`GET /salary/references/`) | Ganha `month_salary` com o total do mês atual quando as entradas estão confirmadas (PMES-50) |
| Travas (AD-017) | Rotas novas com `RecursoLiberado('gestao_do_salario')` e `RecursoLiberado('orcamentos')` |
| Limpeza dos dados (AD-050) | `EntradaDoMes` entra em `MODELOS_DO_USUARIO` |

---

## Components

### `salario/entradas.py` (novo)

- **Purpose**: Entradas que formam o salário do mês: janela, sugestão, confirmação e soma.
- **Interfaces**:
  - `janela(ano, mes) -> (date, date)`: do dia 1 do mês anterior ao último dia do mês (PMES-01).
  - `elegiveis(usuario, ano, mes) -> QuerySet[Transaction]`: `INCOME`, efetivadas e pendentes, `is_balance_adjustment=False`, `date` na janela, em ordem de data decrescente.
  - `escolhidas(usuario, ano, mes) -> list[Transaction]`: as entradas confirmadas do mês.
  - `sugeridas(usuario, ano, mes) -> list[Transaction]`, só sem entradas confirmadas no mês:
    - **Primeira vez** (nenhum mês do usuário tem entradas confirmadas): receitas das categorias de salário com `date` no mês ou nos 7 últimos dias do mês anterior (PMES-05).
    - **Com o mês anterior confirmado**: para cada entrada dele, a receita elegível da mesma categoria e da mesma conta com `date` a até 10 dias da mesma data no mês seguinte. Usa o último dia do mês quando o dia não existe, como no AD-006. Com duas candidatas, fica a de data mais próxima (PMES-06).
    - Nos dois casos, só entram as receitas ainda não escolhidas em outro mês.
  - `confirmar(usuario, ano, mes, ids) -> None`: sob a trava do `PlanoDoMes`, troca as `EntradaDoMes` do mês pelas novas e marca `entradas_confirmadas_em`. Com `ids` vazio, apaga a escolha e limpa a marca (Edge Cases). Recusa com 400:
    - transação de outro mês: "Esta entrada já conta em {mês de ano}." (PMES-04);
    - transação fora da janela: "A entrada não está na janela do mês." (Edge Cases).
  - `total(usuario, ano, mes, plano_do_mes) -> (Decimal | None, origem, list[Transaction])`, nesta ordem:
    1. entradas confirmadas (`entradas`);
    2. sugeridas (`sugestao`);
    3. valor esperado (`informado`);
    4. nenhum (`None`).
  - `listagem(usuario, ano, mes) -> list[dict]`: cada elegível com `selected`, `suggested` e `used_in` (`{year, month}` ou nulo), para a lista da interface.
- **Dependencies**: `EntradaDoMes`, `PlanoDoMes`, `plano.categorias_de_salario`, `regras`
- **Reuses**: o padrão de trava de `_plano_do_mes_travado`

### `salario/planejamento.py` (mudanças)

- `total_do_mes` delega para `entradas.total`. A média do histórico deixa de ser origem (PMES-13).
- **`mapa(usuario, gestao, partes)`** devolve `{categoria_id: parte_id | FORA | None}`:
  - `parte_id` quando a linha gravada aponta um pote;
  - `FORA` quando a linha existe com `parte` nula;
  - `None` sem linha ("A distribuir", PMES-15).
  - `sugestao_inicial` não entra mais no mapa.
- `sugestoes_de_parte(usuario, gestao, partes) -> dict[categoria_id, parte_id | None]` devolve a sugestão das categorias sem linha (PMES-17).
- `aceitar_sugestoes(usuario) -> int` grava a sugestão de toda categoria sem linha que tem sugestão (PMES-18).
- **`mover(usuario, categoria, parte)`**:
  - `parte` nula grava "Fora dos potes" (PMES-20);
  - grava também `gravada_em`.
- **`montar`** ganha no corpo:
  - `total_origin` (`entradas`, `sugestao`, `informado`) e `incomes`, a lista das entradas que formam o total (PMES-07, PMES-08);
  - `incomes_confirmed` e `salary_average` (PMES-13);
  - `expected_ignored`: `true` quando há valor esperado e o mês tem entradas (PMES-12);
  - `to_distribute`: as categorias sem linha, com `suggested_part` (`{id, name}` ou nulo) e `is_new` (PMES-16, PMES-17, PMES-23);
  - `pattern_suggestion` em cada categoria, com o valor sugerido ou nulo (PMES-35);
  - `apply_preview: {create, update}`: Rotas a criar e a atualizar (PMES-48);
  - `first_time` (PMES-40).
- **"Fora dos potes":** `unassigned` passa a trazer só as categorias com linha e `parte` nula; `without_forecast` continua para as sem previsto.
- **`is_new`:** a categoria tem `created_at` posterior ao primeiro `gravada_em` do mapa da gestão.
- **`first_time`:** a gestão não tem `assistente_concluido_em`, nenhum mês tem entradas confirmadas e não há linha no mapa.
- `concluir_assistente(usuario)` marca `GestaoDoSalario.assistente_concluido_em`, chamado em "Fazer depois" e na conclusão (PMES-44, PMES-45).
- `aplicar` não muda: as categorias "A distribuir" com previsto também viram Rota, porque a Rota é por categoria, não por pote.

### `salario/padroes.py` (mudança)

- `usar_todas(usuario) -> int` grava o padrão de cada sugestão ativa com o valor sugerido (PMES-38).

### `salario/referencias.py` (mudança)

- `referencias(usuario)` ganha `month_salary: {year, month, amount}` quando o mês atual tem entradas confirmadas; senão `null` (PMES-50, PMES-51).

### Rotas novas em `salario/urls.py` e `salario/views.py`

| Método e rota | Corpo | Resposta | Requisitos |
| ------------- | ----- | -------- | ---------- |
| `GET /salary/month-plan/incomes/?year=&month=` | - | `{window: {start, end}, incomes: [{id, date, description, account, category, amount, status, selected, suggested, used_in}]}` | PMES-01, PMES-04 a PMES-06 |
| `PUT /salary/month-plan/incomes/` | `{year, month, transactions: [id]}` | o plano do mês | PMES-03, PMES-04, Edge Cases |
| `POST /salary/category-parts/accept-suggestions/` | - | `{accepted: n}` | PMES-18 |
| `POST /salary/spending-patterns/accept-all/` | - | a lista de padrões | PMES-38 |
| `POST /salary/month-plan/wizard/` | - | `{first_time: false}` | PMES-44, PMES-45 |

- Todas com `[IsAuthenticated, RecursoLiberado('gestao_do_salario'), RecursoLiberado('orcamentos')]`.
- As escritas fora do mês atual e do seguinte respondem 400 com "Só o mês atual e o seguinte podem ser planejados." (PMES-14).
- O `PUT` de entradas usa `OwnedPrimaryKeyRelatedField(many=True)` sobre `Transaction`: id de outro usuário responde 400 como inexistente (AD-010).
- `PUT /salary/category-parts/` continua; `part` nulo agora significa "Fora dos potes".

### Frontend: seção "Plano do mês" reescrita

**Location**: `src/components/salario/`

| Componente | Papel | Requisitos |
| ---------- | ----- | ---------- |
| `TotalDoMes.tsx` (novo) | Total, origem, entradas que o formam, aviso de sugestão, dica da média, valor esperado e aviso de valor ignorado | PMES-07, PMES-08, PMES-11 a PMES-13 |
| `EntradasDoMes.tsx` (novo) | `Sheet` com a lista de entradas em `Checkbox`, soma ao vivo, "Conta em {mês}" desabilitado e "Confirmar entradas"; só leitura em mês passado | PMES-01 a PMES-04, PMES-14 |
| `EscolhaDoPote.tsx` (novo) | `Popover` com os potes na ordem e "Fora dos potes", o atual marcado, navegável por teclado (`role="listbox"`), toast "Salvo para os próximos meses." | PMES-19, PMES-20, PMES-24 |
| `ADistribuir.tsx` (novo) | Grupo do topo: "A distribuir (N)", "Sugerido: {pote}" com "Aceitar", "Sem sugestão", "Nova", "Aceitar sugestões", recolhidas as sem previsto | PMES-16 a PMES-18, PMES-23 |
| `CategoriaDoPlano.tsx` (reescrito) | Linha compacta: nome (abre certos e planejados), previsto editável, "Sugestão R$ X" com "Usar", realizado e desvio só com gasto, "Mudar de pote" | PMES-27 a PMES-29, PMES-33, PMES-35, PMES-36 |
| `PoteDoMes.tsx` (substitui `ParteDoMes.tsx`) | Linha-resumo (nome, valor, previsto, livre ou "Passa R$ X"), barra e realizado só com gasto, abre e fecha, vem aberto com excesso, "Nenhuma categoria neste pote." e "Adicionar categorias" | PMES-21, PMES-25, PMES-26, PMES-30, PMES-31, PMES-34 |
| `ForaDosPotes.tsx` (novo, sai do `ParteDoMes`) | Grupo recolhido com total e categorias com previsto | PMES-32 |
| `PendenciasDoMes.tsx` (novo) | Lista do que falta com atalhos, "Pronto para aplicar", prévia "Vai criar N Rotas e atualizar M" e o estado aplicado | PMES-37, PMES-46 a PMES-49 |
| `AssistenteDoPlano.tsx` (novo) | 3 passos dentro da seção, "Passo N de 3", "Fazer depois", mensagem final | PMES-40 a PMES-45 |
| `PlanoDoMes.tsx` (reescrito) | Container: mês, `TotalDoMes`, `PendenciasDoMes`, `ADistribuir`, potes, `ForaDosPotes`; abre o assistente com `first_time` | PMES-25, PMES-40 |
| `PadroesDeGasto.tsx` (mudança) | Mostra o pote de cada categoria | PMES-39 |
| `GestaoDoSalario.tsx`, `ResumoDoPlano.tsx`, `EditorDoPlano.tsx` (mudança) | Base da prévia pelo `month_salary`; "pote" nos textos | PMES-50 a PMES-52 |

- **Services**: `src/services/salario.ts` ganha `getEntradasDoMes`, `confirmarEntradas`, `aceitarSugestoesDePote`, `usarTodosOsPadroes` e `concluirAssistente`; os tipos ficam em `src/types/salario.ts`.
- **Excesso do pote (PMES-34)**: aviso com fundo tingido de alerta e ícone na linha-resumo, sem o `Alert` com listra lateral.

---

## Data Models

### `EntradaDoMes` (novo)

```python
class EntradaDoMes(models.Model):
    plano = FK(PlanoDoMes, CASCADE, related_name='entradas')
    transacao = OneToOneField('transactions.Transaction', CASCADE, related_name='entrada_do_mes')  # PMES-04
```

### Campos novos

```python
PlanoDoMes.entradas_confirmadas_em = DateTime(null=True)       # sugeridas -> confirmadas
GestaoDoSalario.assistente_concluido_em = DateTime(null=True)  # PMES-40, PMES-44
CategoriaNaParte.gravada_em = DateTime(auto_now=True)          # marca "Nova" (PMES-23)
Category.created_at = DateTime(null=True)                      # nulo nas existentes; preenchido ao criar
```

- **Migração do `Category.created_at`:** a coluna entra nula e depois ganha `default=timezone.now`, então as categorias existentes ficam nulas e nunca aparecem como "Nova".
- **Migração do `CategoriaNaParte.gravada_em`:** as linhas existentes recebem a data da migração.

**Total do mês:**

1. Com entradas confirmadas: soma dos `amount` atuais das transações delas.
2. Sem confirmadas e com sugeridas: soma das sugeridas, origem `sugestao`.
3. Sem as duas e com valor esperado: o valor esperado, origem `informado`.
4. Senão: `None`.

**Relationships**: `EntradaDoMes` fica pendurada no `PlanoDoMes` (da `GestaoDoSalario`) e na `Transaction` do mesmo usuário. A exclusão da conta apaga tudo em cascata (AD-018, AD-050).

---

## Error Handling Strategy

| Error Scenario | Handling | User Impact |
| -------------- | -------- | ----------- |
| Entrada já escolhida em outro mês | 400 no campo `transactions`: "Esta entrada já conta em {mês de ano}." (PMES-04); a unicidade do `OneToOne` também segura a corrida | A lista já mostra a entrada desabilitada; numa corrida, o aviso vem no Sonner e a lista é relida |
| Entrada fora da janela | 400: "A entrada não está na janela do mês." | Aviso no Sonner |
| Transação de outro usuário ou que não é receita | 400 como inexistente (AD-010, AD-032) | Aviso de "não encontrada" |
| Escrita em mês passado | 400 com "Só o mês atual e o seguinte podem ser planejados." | A interface já mostra o mês só para leitura |
| Recurso travado | 403 pelo `RecursoLiberado` | Seção travada, sem assistente |
| Falha ao confirmar entradas ou aceitar sugestões | `ATOMIC_REQUESTS`: nada gravado | Aviso com "Tentar de novo" (AD-042), seleção preservada |
| Mudar de pote falha | 400 ou erro de rede | Toast de erro; o pote anterior continua marcado |

---

## Risks & Concerns

| Concern | Location (file:line) | Impact | Mitigation |
| ------- | -------------------- | ------ | ---------- |
| PMES-34 contraria a D-05 do `PRODUCT.md` (alertas com listra lateral) | `fluxar-frontend/PRODUCT.md:173` | Dois estilos de alerta no app | Exceção restrita ao excesso do pote, decidida na spec aprovada; registrada como AD-062 e sinalizada ao usuário para revisar a D-05 |
| `mapa` deixa de devolver a sugestão para categorias sem linha | `salario/planejamento.py:124-143` | Quem ainda não distribuiu nada vê os potes com previsto zero até aceitar as sugestões | Comportamento pedido (PMES-15); o assistente e o "Aceitar sugestões" do topo resolvem em um clique; testes do `planejamento-das-partes` que dependiam da sugestão como mapa são atualizados na mesma tarefa |
| `total_do_mes` deixa de usar a média | `salario/planejamento.py:161-176` | Testes PLANO-16 passam a falhar | PLANO-15 a PLANO-17 são substituídos por PMES-01 a PMES-13; os testes antigos mudam na tarefa do total, com o motivo no commit |
| Sugestão de entradas consulta receitas a cada montagem | `salario/entradas.py` (novo) | Uma consulta a mais por `GET` do plano | A janela tem no máximo 2 meses; uma consulta com `select_related('category', 'account')` e o índice de `report_date`/`date` |
| `PlanoDoMes.tsx` com 334 linhas mistura estado e layout | `src/components/salario/PlanoDoMes.tsx` | Regressões ao reescrever | O container só busca e distribui dados; cada bloco vira um componente com teste próprio |
| `ParteDoMes.tsx` sai | `src/components/salario/ParteDoMes.tsx` | Testes `parte-do-mes.test.tsx` deixam de valer | Substituídos por `pote-do-mes.test.tsx` na mesma tarefa, cobrindo PLANO-14, PLANO-22 e PLANO-33 com o layout novo |
| Corrida entre duas confirmações do mesmo mês | `entradas.confirmar` | Seleções misturadas | Trava `select_for_update` do `PlanoDoMes`, como nas outras escritas |

---

## Tech Decisions (only non-obvious ones)

| Decision | Choice | Rationale |
| -------- | ------ | --------- |
| Guardar a escolha de entradas | Tabela `EntradaDoMes` com `OneToOne` na transação | Unicidade entre meses no banco; exclusão e edição refletidas sem código (AD-060) |
| Sugestão de entradas | Calculada na leitura, nunca gravada | Sem estado a limpar quando as receitas mudam; vira escolha só ao confirmar |
| "A distribuir" vs "Fora dos potes" | Ausência de linha vs linha com `parte` nula | O modelo atual já distingue os dois; nenhuma coluna nova (AD-061) |
| "Primeira vez" | Campo `assistente_concluido_em` na gestão, mais a ausência de entradas e de mapa | "Fazer depois" não pode reabrir o assistente a cada visita |
| Marca "Nova" | `Category.created_at` posterior ao primeiro `gravada_em` do mapa | Sem histórico de categorias vistas; as categorias antigas ficam nulas e não aparecem como novas |
| Escolha do pote | `Popover` com lista de opções, não `Select` | O `Select` parecia filtro (avaliação); o popover abre a partir do nome da categoria e mostra todos os potes de uma vez |
