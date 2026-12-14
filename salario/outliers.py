"""
Filtro estatístico determinístico de pontos fora da curva (outliers) para
receitas e despesas da Partilha.

Objetivo: separar lançamentos pontuais extraordinários (ex.: uma compra de
R$ 25.000 em meio a gastos de R$ 50–300, ou um 13º/bônus/venda pontual) antes
de calcular o plano Sob Medida e os insights mensais, sem jamais descartar
contas fixas ou parcelamentos que realmente fazem parte da rotina.

100% em Decimal, determinístico e sem consultas ao banco.
"""
from decimal import Decimal
import statistics

from core.valores import CENTAVO, dinheiro

ZERO = Decimal('0.00')
CEM = Decimal('100')
FATOR_MAD_SIGMA = Decimal('1.4826')
PISO_OUTLIER_DESPESA = Decimal('500.00')


def mediana_decimal(valores):
    """Mediana exata em Decimal; retorna Decimal('0.00') para lista vazia."""
    if not valores:
        return ZERO
    ordenados = sorted(valores)
    meio = len(ordenados) // 2
    if len(ordenados) % 2 == 1:
        return ordenados[meio]
    return (ordenados[meio - 1] + ordenados[meio]) / Decimal('2')


def percentil_decimal(valores_ordenados, p):
    """Percentil em [0, 1] por interpolação linear em Decimal."""
    if not valores_ordenados:
        return ZERO
    n = len(valores_ordenados)
    if n == 1:
        return valores_ordenados[0]
    pos = Decimal(str(p)) * Decimal(n - 1)
    idx = int(pos)
    frac = pos - Decimal(idx)
    if idx >= n - 1:
        return valores_ordenados[-1]
    baixo = valores_ordenados[idx]
    alto = valores_ordenados[idx + 1]
    return baixo + (alto - baixo) * frac


def _mad_decimal(valores, med):
    if not valores:
        return ZERO
    desvios = [abs(v - med) for v in valores]
    return mediana_decimal(desvios)


def _tem_repeticao_em_outro_mes(item, todos, chave_cat=None, min_fator=Decimal('0.50'), max_fator=Decimal('2.00')):
    """
    Retorna True se houver lançamento semelhante em outro mês da janela
    (e mesma categoria raiz quando `chave_cat` for informada).
    Protege lançamentos recorrentes cadastrados manualmente sem RecurringTransaction.
    """
    valor = item['amount']
    if valor <= ZERO:
        return False
    minimo = valor * min_fator
    maximo = valor * max_fator
    mes_item = item['month_key']
    cat_item = item.get(chave_cat) if chave_cat else None

    for outro in todos:
        if outro['month_key'] == mes_item:
            continue
        if chave_cat and outro.get(chave_cat) != cat_item:
            continue
        outro_val = outro['amount']
        if minimo <= outro_val <= maximo:
            return True
    return False


def _serializar_outlier(descricao, valor, data, categoria):
    if hasattr(data, 'isoformat'):
        data_str = data.isoformat()
    else:
        data_str = str(data)
    return {
        'description': (descricao or '')[:80] or 'Lançamento pontual',
        'amount': dinheiro(Decimal(valor).quantize(CENTAVO)),
        'date': data_str,
        'category': categoria or 'Sem categoria',
    }


def _calcula_estabilidade_renda(valores_positivos):
    """Retorna `(income_stability, income_volatility_pct)` em cima dos meses positivos."""
    if len(valores_positivos) < 2:
        return 'stable', 0.0
    media = statistics.mean(valores_positivos)
    if media <= ZERO:
        return 'stable', 0.0
    cv = statistics.stdev(valores_positivos) / media
    vol_pct = round(float(cv * CEM), 1)
    if cv > Decimal('0.20'):
        return 'variable', vol_pct
    if cv > Decimal('0.10'):
        return 'mixed', vol_pct
    return 'stable', vol_pct


def filtrar_outliers_receitas(transacoes_rec, meses_janela):
    """
    Filtra ganhos extras pontuais em duas camadas (transação e teto mensal).

    Cada item de `transacoes_rec` deve ter:
    `{id, amount, description, date, month_key, category_id, category_name, recurring_source_id}`.
    """
    por_mes_bruto = {m: ZERO for m in meses_janela}
    contagem_mes = {}
    for tx in transacoes_rec:
        m = tx['month_key']
        if m in por_mes_bruto:
            por_mes_bruto[m] += tx['amount']
            contagem_mes[m] = contagem_mes.get(m, 0) + 1

    # Camada 1: transação individual extra em mês que já possui outra entrada
    # (se for a única entrada do mês, deixamos para a Camada 2 limitar só o excedente
    # acima da mediana, evitando zerar um mês válido de salário).
    valores_tx = sorted(tx['amount'] for tx in transacoes_rec if tx['amount'] > ZERO)
    limpas_camada1 = []
    amostras = []
    excedente_total = ZERO
    excedente_count = 0

    teto_tx_dist = None
    if len(valores_tx) >= 3:
        med_tx = mediana_decimal(valores_tx)
        q1_tx = percentil_decimal(valores_tx, 0.25)
        q3_tx = percentil_decimal(valores_tx, 0.75)
        iqr_tx = q3_tx - q1_tx
        if med_tx > ZERO:
            teto_tx_dist = max(med_tx * Decimal('2.5'), q3_tx + Decimal('1.5') * iqr_tx)

    tx_limpas_por_mes = {m: [] for m in meses_janela}
    for tx in transacoes_rec:
        m = tx['month_key']
        if m not in tx_limpas_por_mes:
            continue
        protegida = (
            tx.get('recurring_source_id') is not None
            or _tem_repeticao_em_outro_mes(
                tx, transacoes_rec, chave_cat=None,
                min_fator=Decimal('0.80'), max_fator=Decimal('1.25'),
            )
        )
        eh_extra_tx = False
        if (
            not protegida
            and contagem_mes.get(m, 0) >= 2
            and teto_tx_dist is not None
            and tx['amount'] > teto_tx_dist
        ):
            # Verifica se existe ao menos outro lançamento não-outlier no mesmo mês
            outras_normais = [
                o for o in transacoes_rec
                if o['month_key'] == m and o is not tx and o['amount'] <= teto_tx_dist
            ]
            if outras_normais:
                eh_extra_tx = True

        if eh_extra_tx:
            amostras.append(
                (tx['amount'], _serializar_outlier(tx.get('description'), tx['amount'], tx['date'], tx.get('category_name')))
            )
            excedente_total += tx['amount']
            excedente_count += 1
        else:
            limpas_camada1.append(tx)
            tx_limpas_por_mes[m].append(tx)

    # Soma mensal após Camada 1
    por_mes_limpo = {
        m: sum((t['amount'] for t in tx_limpas_por_mes[m]), ZERO)
        for m in meses_janela
    }

    # Camada 2: teto mensal via mediana leave-one-out + MAD (protege meses com par semelhante)
    pos = [(m, por_mes_limpo[m]) for m in meses_janela if por_mes_limpo[m] > ZERO]
    income_cutoff = None

    if len(pos) == 2:
        (m1, v1), (m2, v2) = pos
        menor, maior_m, maior_v = (v1, m2, v2) if v1 <= v2 else (v2, m1, v1)
        teto_2 = (menor * Decimal('1.60')).quantize(CENTAVO)
        income_cutoff = teto_2
        if maior_v >= teto_2 and menor > ZERO:
            excesso = (maior_v - menor).quantize(CENTAVO)
            if excesso > ZERO:
                por_mes_limpo[maior_m] = menor.quantize(CENTAVO)
                excedente_total += excesso
                excedente_count += 1
                desc = _descricao_ganho_extra(maior_m, tx_limpas_por_mes[maior_m])
                cat = _categoria_ganho_extra(tx_limpas_por_mes[maior_m])
                amostras.append((
                    excesso,
                    _serializar_outlier(desc, excesso, f'{maior_m[0]}-{maior_m[1]:02d}-01', cat),
                ))
    elif len(pos) >= 3:
        tetos_calculados = []
        # Avalia em cima do snapshot antes de capar para comparar contra a distribuição dos demais meses
        snapshot_pos = list(pos)
        for m, v in snapshot_pos:
            outros = [ov for om, ov in snapshot_pos if om != m]
            if not outros:
                continue
            med_outros = mediana_decimal(outros)
            if med_outros <= ZERO:
                continue
            # Protege mudança estrutural ou ganho repetido em outro mês (valor próximo >= 85% e <= 118%)
            tem_par_alto = any(v * Decimal('0.85') <= ov <= v * Decimal('1.18') for ov in outros)
            mad_outros = _mad_decimal(outros, med_outros)
            sigma_outros = FATOR_MAD_SIGMA * mad_outros
            teto_m = max(med_outros * Decimal('1.50'), med_outros + Decimal('3') * sigma_outros).quantize(CENTAVO)
            tetos_calculados.append(teto_m)
            if not tem_par_alto and v > teto_m:
                excesso = (v - med_outros).quantize(CENTAVO)
                if excesso > ZERO:
                    por_mes_limpo[m] = med_outros.quantize(CENTAVO)
                    excedente_total += excesso
                    excedente_count += 1
                    desc = _descricao_ganho_extra(m, tx_limpas_por_mes[m])
                    cat = _categoria_ganho_extra(tx_limpas_por_mes[m])
                    amostras.append((
                        excesso,
                        _serializar_outlier(desc, excesso, f'{m[0]}-{m[1]:02d}-01', cat),
                    ))
        if tetos_calculados:
            income_cutoff = mediana_decimal(tetos_calculados).quantize(CENTAVO)

    positivos_limpos = [por_mes_limpo[m] for m in meses_janela if por_mes_limpo[m] > ZERO]
    base_income = mediana_decimal(positivos_limpos).quantize(CENTAVO) if positivos_limpos else ZERO
    income_stability, income_volatility_pct = _calcula_estabilidade_renda(positivos_limpos)

    amostras.sort(key=lambda pair: pair[0], reverse=True)
    return {
        'por_mes_limpo': por_mes_limpo,
        'base_income': base_income,
        'income_stability': income_stability,
        'income_volatility_pct': income_volatility_pct,
        'income_cutoff': dinheiro(income_cutoff) if income_cutoff is not None else None,
        'excluded_count': excedente_count,
        'excluded_total': dinheiro(excedente_total.quantize(CENTAVO)),
        'excluded_sample': [item for _, item in amostras[:5]],
    }


def _descricao_ganho_extra(m_key, txs_mes):
    if len(txs_mes) == 1 and txs_mes[0].get('description'):
        return f"Ganho extra ({txs_mes[0]['description'][:40]})"
    return f"Ganho extra em {m_key[1]:02d}/{m_key[0]}"


def _categoria_ganho_extra(txs_mes):
    if len(txs_mes) == 1 and txs_mes[0].get('category_name'):
        return txs_mes[0]['category_name']
    return 'Receita extra'


def filtrar_outliers_despesas(transacoes_desp, base_income):
    """
    Separa despesas extraordinárias (pontos fora da curva, ex.: gasto pontual de
    R$ 25.000 em meio a gastos normais) sem excluir recorrências, parcelamentos ou
    despesas fixas que se repetem em meses diferentes.

    Cada item de `transacoes_desp` deve ter:
    `{id, amount, description, date, month_key, category_id, category_name, account_type, recurring_source_id, is_installment}`.
    """
    valores_globais = sorted(
        tx['amount'] for tx in transacoes_desp
        if tx.get('account_type') != 'VOUCHER' and tx['amount'] > ZERO
    )

    teto_global_dist = None
    if len(valores_globais) >= 5:
        med_g = mediana_decimal(valores_globais)
        q1_g = percentil_decimal(valores_globais, 0.25)
        q3_g = percentil_decimal(valores_globais, 0.75)
        iqr_g = q3_g - q1_g
        cand = max(q3_g + Decimal('6') * iqr_g, med_g * Decimal('10'))
        if cand > ZERO:
            teto_global_dist = cand.quantize(CENTAVO)

    teto_renda = (base_income * Decimal('0.80')).quantize(CENTAVO) if base_income and base_income > ZERO else None

    # Limiar por categoria raiz quando há amostra suficiente na categoria
    por_cat = {}
    meses_por_cat = {}
    for tx in transacoes_desp:
        cat_id = tx.get('category_id')
        if cat_id is None or tx['amount'] <= ZERO:
            continue
        por_cat.setdefault(cat_id, []).append(tx['amount'])
        meses_por_cat.setdefault(cat_id, set()).add(tx['month_key'])

    teto_cat = {}
    for cat_id, vals in por_cat.items():
        if len(vals) >= 4 or len(meses_por_cat.get(cat_id, set())) >= 2:
            ord_c = sorted(vals)
            med_c = mediana_decimal(ord_c)
            q1_c = percentil_decimal(ord_c, 0.25)
            q3_c = percentil_decimal(ord_c, 0.75)
            iqr_c = q3_c - q1_c
            if med_c > ZERO:
                teto_cat[cat_id] = max(med_c * Decimal('5'), q3_c + Decimal('3') * iqr_c).quantize(CENTAVO)

    piso_cat_relevante = max(
        Decimal('200.00'),
        (base_income * Decimal('0.15')).quantize(CENTAVO) if base_income and base_income > ZERO else PISO_OUTLIER_DESPESA,
    )

    limpas = []
    excluidas = []
    amostras = []
    excluded_total = ZERO

    for tx in transacoes_desp:
        valor = tx['amount']
        protegida = (
            tx.get('recurring_source_id') is not None
            or bool(tx.get('is_installment'))
            or _tem_repeticao_em_outro_mes(tx, transacoes_desp, chave_cat='category_id')
        )
        eh_outlier = False
        if not protegida and valor > ZERO:
            cat_id = tx.get('category_id')
            cond_renda = teto_renda is not None and valor >= teto_renda
            cond_dist = (
                teto_global_dist is not None
                and valor > teto_global_dist
                and valor >= PISO_OUTLIER_DESPESA
            )
            cond_cat = (
                cat_id in teto_cat
                and valor > teto_cat[cat_id]
                and valor >= piso_cat_relevante
            )
            if cond_renda or cond_dist or cond_cat:
                eh_outlier = True

        if eh_outlier:
            excluidas.append(tx)
            excluded_total += valor
            amostras.append(
                (valor, _serializar_outlier(tx.get('description'), valor, tx['date'], tx.get('category_name')))
            )
        else:
            limpas.append(tx)

    tetos_ativos = []
    if teto_renda is not None:
        tetos_ativos.append(teto_renda)
    if teto_global_dist is not None:
        tetos_ativos.append(max(PISO_OUTLIER_DESPESA, teto_global_dist))
    expense_cutoff = min(tetos_ativos).quantize(CENTAVO) if tetos_ativos else None

    amostras.sort(key=lambda pair: pair[0], reverse=True)
    return {
        'limpas': limpas,
        'excluidas': excluidas,
        'expense_cutoff': dinheiro(expense_cutoff) if expense_cutoff is not None else None,
        'excluded_count': len(excluidas),
        'excluded_total': dinheiro(excluded_total.quantize(CENTAVO)),
        'excluded_sample': [item for _, item in amostras[:5]],
    }
