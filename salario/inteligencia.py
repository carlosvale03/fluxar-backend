"""
Motor determinístico do Modelo Personalizado Inteligente ("Sob medida") da Partilha.

Exige histórico real mínimo (pelo menos 2 meses completos com entradas e despesas)
para nunca inventar dados sobre um usuário recém-chegado, ganhando precisão até 6
meses fechados de histórico.

Separa automaticamente pontos fora da curva (gastos extraordinários pontuais e
ganhos extras sazonais/isolados) via `salario.outliers` para não distorcer os
potes, mantendo zero N+1 e 100% de aritmética em Decimal.
"""
import logging
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

from django.db import transaction
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts.faturas import dia_no_mes, mes_anterior
from accounts.models import Account
from core.texto import normalizar
from core.valores import CENTAVO, dinheiro, reais
from goals.models import Goal
from goals.services import GoalService
from reports import regras
from transactions.classes import mapa_de_classes
from transactions.models import RecurringTransaction, Transaction

from . import entradas, padroes, planejamento, plano
from .models import (
    CONTA, CONTA_DO_SALARIO, DISPENSAVEL, ESSENCIAL, META, ORIGEM_SOB_MEDIDA, PERCENTUAL,
    RITMO_ACELERADO, RITMO_CONFORTAVEL, RITMO_EQUILIBRADO, CategoriaNaParte,
)
from .outliers import (
    filtrar_outliers_despesas,
    filtrar_outliers_receitas,
    mediana_decimal,
)
from .referencias import referencia_da_classe
from .serializers import PlanPartSerializer, conferir_soma, meta_disponivel, meta_do_cofrinho

logger = logging.getLogger(__name__)

ZERO = Decimal('0.00')
CEM = Decimal('100')

MIN_MESES_HISTORICO = 2
JANELA_MESES = 6
HISTORICO_INSUFICIENTE = (
    'O plano sob medida precisa de pelo menos 2 meses completos de histórico para aprender seus padrões.'
)

# Termos normalizados para classificação semântica determinística
TERMOS_RESERVA = ('reserva', 'emergencia', 'emergência', 'seguranca', 'segurança', 'colchao', 'colchão')
TERMOS_DIVIDA = ('divida', 'emprestimo', 'financiamento', 'juros', 'cheque especial', 'renegociacao', 'parcela')
TERMOS_ALIMENTACAO = ('comida', 'alimentacao', 'mercado', 'supermercado', 'restaurante', 'refeicao', 'feira', 'hortifruti')
TERMOS_FIXAS = (
    'casa', 'moradia', 'aluguel', 'condominio', 'energia', 'luz', 'agua', 'internet',
    'saude', 'plano', 'educacao', 'escola', 'faculdade', 'seguro', 'telefone', 'celular',
    'transporte', 'assinatura', 'mensalidade', 'academia', 'imposto',
)
TERMOS_CONTA_ESPECIFICA = (
    'meta', 'xmeta', 'fatura', 'saude', 'transporte', 'viagem', 'casamento',
    'moto', 'carro', 'casa', 'gado', 'despesa', 'pagamento', 'coletiva',
)

# Equivalência mensal de recorrências
FATOR_RECORRENCIA = {
    'MONTHLY': Decimal('1'),
    'WEEKLY': Decimal('4.33'),
    'DAILY': Decimal('30'),
    'YEARLY': Decimal('1') / Decimal('12'),
}

RITMOS_VALIDOS = (RITMO_CONFORTAVEL, RITMO_EQUILIBRADO, RITMO_ACELERADO)


def _contem_termo(texto, termos):
    norm = normalizar(texto or '')
    return any(termo in norm for termo in termos)


def _arredondar_int(valor):
    return int(Decimal(str(valor)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def _formatar_meses(valor):
    return f'{valor:.1f}'.replace('.', ',')


def _media_categoria_com_recencia(validos, valores_por_mes, ultimos_3_set):
    """
    Média de gasto da categoria sobre os meses válidos; quando há 4+ meses na
    janela, dá peso maior (1,5x) aos 3 meses mais recentes sem apagar o histórico.
    """
    if not validos:
        return ZERO
    if len(validos) <= 3:
        return sum((valores_por_mes.get(k, ZERO) for k in validos), ZERO) / Decimal(len(validos))
    soma_ponderada = ZERO
    soma_pesos = ZERO
    for k in validos:
        peso = Decimal('1.5') if k in ultimos_3_set else Decimal('1.0')
        soma_ponderada += valores_por_mes.get(k, ZERO) * peso
        soma_pesos += peso
    return soma_ponderada / soma_pesos if soma_pesos > ZERO else ZERO


def coletar_sinais(usuario, monthly_income=None):
    """
    Reúne os sinais reais do usuário nos últimos 6 meses fechados em até 7
    consultas enxutas (zero N+1), já filtrando pontos fora da curva.
    """
    ano_atual, mes_atual = regras.mes_atual()
    mes_ant, ano_ant = mes_anterior(mes_atual, ano_atual)
    ref_fim_anterior = dia_no_mes(ano_ant, mes_ant, 1)
    meses_6 = regras.meses_do_calendario(ref_fim_anterior, JANELA_MESES)
    meses_6_set = set(meses_6)
    ini_6m = regras.limites_do_mes(*meses_6[0])[0]
    fim_6m = regras.limites_do_mes(*meses_6[-1])[1]

    # Q1: Contas ativas
    contas = list(Account.objects.filter(user=usuario, is_active=True).order_by('-balance', 'name', 'pk'))
    vouchers = [c for c in contas if c.type == 'VOUCHER']
    piggy_banks = [c for c in contas if c.type == 'PIGGY_BANK']
    savings = [c for c in contas if c.type == 'SAVINGS']
    investments = [c for c in contas if c.type == 'INVESTMENT']
    checking = [c for c in contas if c.type == 'CHECKING']
    wallets = [c for c in contas if c.type == 'WALLET']

    # Q2: Faturas em aberto (mesma regra de regras.patrimonio)
    faturas_abertas = regras.total(
        Transaction.objects.filter(user=usuario, type='CREDIT_CARD', status='PENDING')
    )
    liquidez_bruta = sum(
        (c.balance for c in contas if c.type in ('CHECKING', 'SAVINGS', 'WALLET', 'PIGGY_BANK')), ZERO,
    )
    reserva_liquida = max(ZERO, liquidez_bruta - faturas_abertas)

    # Q3: Metas ativas + progresso
    metas = list(
        Goal.objects.filter(user=usuario, is_active=True)
        .select_related('account')
        .order_by('target_date', 'created_at', 'pk')
    )
    metas_info = []
    meta_reserva = None
    metas_destino = []
    cofrinhos_com_meta = set()
    for meta in metas:
        if meta.account_id:
            cofrinhos_com_meta.add(meta.account_id)
        prog = GoalService.get_progress(meta)
        info = {
            'goal': meta,
            'remaining': prog['remaining'],
            'monthly_suggestion': prog['monthly_suggestion'],
            'months_remaining': prog['months_remaining'],
            'percentage': prog['percentage'],
            'can_link': meta_disponivel(meta),
        }
        metas_info.append(info)
        if meta_reserva is None and _contem_termo(meta.name, TERMOS_RESERVA):
            meta_reserva = info
        elif prog['remaining'] > 0:
            metas_destino.append(info)

    active_goals_monthly_needed = sum((m['monthly_suggestion'] for m in metas_destino), ZERO)

    # Q4: Categorias raiz ativas + classes efetivas (2 queries leves)
    categorias = padroes.categorias_principais(usuario)
    classes = mapa_de_classes(usuario)
    categorias_salario_ids = plano.categorias_de_salario(usuario)

    # Q5: Receitas nos últimos 6 meses fechados (lançamentos individuais para separar ganhos extras pontuais)
    rec_txs = list(
        regras.receitas(usuario, ini_6m, fim_6m)
        .values(
            'id', 'amount', 'description', 'date',
            'account__type', 'category_id', 'category__name', 'recurring_source_id',
        )
    )
    rec_voucher_por_mes = {k: ZERO for k in meses_6}
    txs_sal = []
    txs_all = []
    for tx in rec_txs:
        chave = (tx['date'].year, tx['date'].month)
        if chave not in meses_6_set:
            continue
        val = tx['amount'] or ZERO
        if tx['account__type'] == 'VOUCHER':
            rec_voucher_por_mes[chave] += val
        else:
            item = {
                'id': tx['id'],
                'amount': val,
                'description': tx['description'],
                'date': tx['date'],
                'month_key': chave,
                'category_id': tx['category_id'],
                'category_name': tx['category__name'],
                'recurring_source_id': tx['recurring_source_id'],
            }
            txs_all.append(item)
            if tx['category_id'] in categorias_salario_ids:
                txs_sal.append(item)

    usa_cat_salario = any(t['amount'] > ZERO for t in txs_sal)
    txs_dinheiro = txs_sal if usa_cat_salario else txs_all
    res_rec = filtrar_outliers_receitas(txs_dinheiro, meses_6)
    rec_dinheiro_por_mes = res_rec['por_mes_limpo']
    base_income_hist = res_rec['base_income']
    income_stability = res_rec['income_stability']
    income_volatility_pct = res_rec['income_volatility_pct']

    if monthly_income is not None and monthly_income > 0:
        base_income = Decimal(monthly_income).quantize(CENTAVO)
    elif base_income_hist > ZERO:
        base_income = base_income_hist
    else:
        total_mes_atual, _, _ = entradas.total(usuario, ano_atual, mes_atual)
        base_income = total_mes_atual.quantize(CENTAVO) if total_mes_atual and total_mes_atual > 0 else ZERO

    # Q6: Despesas nos últimos 6 meses fechados (lançamentos individuais para separar pontos fora da curva)
    desp_txs_raw = list(
        regras.despesas(usuario, ini_6m, fim_6m)
        .annotate(
            categoria_principal=Coalesce('category__parent_id', 'category_id'),
            categoria_nome=Coalesce('category__parent__name', 'category__name'),
        )
        .values(
            'id', 'type', 'amount', 'description', 'report_date',
            'categoria_principal', 'categoria_nome',
            'account__type', 'recurring_source_id', 'is_installment',
        )
    )
    desp_txs = []
    for tx in desp_txs_raw:
        m_key = (tx['report_date'].year, tx['report_date'].month)
        if m_key not in meses_6_set:
            continue
        desp_txs.append({
            'id': tx['id'],
            'type': tx['type'],
            'amount': tx['amount'] or ZERO,
            'description': tx['description'],
            'date': tx['report_date'],
            'month_key': m_key,
            'category_id': tx['categoria_principal'],
            'category_name': tx['categoria_nome'],
            'account_type': tx['account__type'],
            'recurring_source_id': tx['recurring_source_id'],
            'is_installment': tx['is_installment'],
        })

    renda_para_corte = base_income_hist if base_income_hist > ZERO else base_income
    res_desp = filtrar_outliers_despesas(desp_txs, renda_para_corte)

    desp_cat_mes_total = {}
    desp_cat_mes_dinheiro = {}
    desp_mes_total = {m: ZERO for m in meses_6}
    desp_mes_dinheiro = {m: ZERO for m in meses_6}
    desp_mes_voucher = {m: ZERO for m in meses_6}
    cartao_parcelas_mes = {m: ZERO for m in meses_6}
    meses_ativos_por_cat = {}
    for tx in res_desp['limpas']:
        m_key = tx['month_key']
        val = tx['amount']
        cat_id = tx['category_id']
        desp_mes_total[m_key] += val
        if cat_id is not None:
            desp_cat_mes_total[(cat_id, m_key)] = desp_cat_mes_total.get((cat_id, m_key), ZERO) + val
            meses_ativos_por_cat.setdefault(cat_id, set()).add(m_key)
        if tx['account_type'] == 'VOUCHER':
            desp_mes_voucher[m_key] += val
        else:
            desp_mes_dinheiro[m_key] += val
            if cat_id is not None:
                desp_cat_mes_dinheiro[(cat_id, m_key)] = desp_cat_mes_dinheiro.get((cat_id, m_key), ZERO) + val
            if tx['type'] == 'CREDIT_CARD' or tx['is_installment']:
                cartao_parcelas_mes[m_key] += val

    # Meses completos na janela de 6 meses (receita limpa > 0 e despesa limpa > 0)
    meses_completos = [m for m in meses_6 if rec_dinheiro_por_mes[m] > ZERO and desp_mes_total[m] > ZERO]
    months_with_data = len(meses_completos)

    # Voucher mensal (média dos até 3 últimos meses com entrada ou gasto em voucher)
    vouchers_rec = [rec_voucher_por_mes[m] for m in meses_6 if rec_voucher_por_mes[m] > ZERO][-3:]
    vouchers_desp = [desp_mes_voucher[m] for m in meses_6 if desp_mes_voucher[m] > ZERO][-3:]
    if vouchers_rec:
        voucher_monthly = (sum(vouchers_rec, ZERO) / Decimal(len(vouchers_rec))).quantize(CENTAVO)
    elif vouchers_desp:
        voucher_monthly = (sum(vouchers_desp, ZERO) / Decimal(len(vouchers_desp))).quantize(CENTAVO)
    else:
        voucher_monthly = ZERO

    # Média aparada (com recência para 4–6 meses) por categoria raiz
    meses_base = meses_completos
    ultimos_3_set = set(meses_base[-3:])
    cat_medias_total = {}
    cat_medias_dinheiro = {}
    essencial_media_dinheiro = ZERO
    dispensavel_media_dinheiro = ZERO

    for cat in categorias:
        serie_total = [
            {'year': a, 'month': m, 'spent': desp_cat_mes_total.get((cat.pk, (a, m)), ZERO), 'excluded': False}
            for a, m in meses_base
        ]
        if len(meses_base) >= 3:
            atipico = padroes.mes_atipico(serie_total)
            if atipico is not None:
                atipico['excluded'] = True
        validos = [(item['year'], item['month']) for item in serie_total if not item['excluded']]
        tot_cat_map = {k: desp_cat_mes_total.get((cat.pk, k), ZERO) for k in validos}
        din_cat_map = {k: desp_cat_mes_dinheiro.get((cat.pk, k), ZERO) for k in validos}
        m_tot = _media_categoria_com_recencia(validos, tot_cat_map, ultimos_3_set)
        m_din = _media_categoria_com_recencia(validos, din_cat_map, ultimos_3_set)
        cat_medias_total[cat.pk] = m_tot
        cat_medias_dinheiro[cat.pk] = m_din

        ref = referencia_da_classe(classes.get(cat.pk))
        if ref == ESSENCIAL:
            essencial_media_dinheiro += m_din
        elif ref == DISPENSAVEL:
            dispensavel_media_dinheiro += m_din

    # Q7: Recorrências ativas de despesa
    recorrentes = list(
        RecurringTransaction.objects.filter(user=usuario, is_active=True, type='EXPENSE')
        .select_related('category')
    )
    recorrente_por_cat = {}
    for rec in recorrentes:
        cat_raiz = rec.category.parent_id if (rec.category and rec.category.parent_id) else rec.category_id
        mensal = rec.amount * FATOR_RECORRENCIA.get(rec.frequency, Decimal('1'))
        if cat_raiz is not None:
            recorrente_por_cat[cat_raiz] = recorrente_por_cat.get(cat_raiz, ZERO) + mensal
    total_recorrentes_mensal = sum(recorrente_por_cat.values(), ZERO)

    # Custo de vida total (inclui alimentação no voucher, para reserva de emergência!)
    if meses_base:
        custo_vida_mensal = mediana_decimal([desp_mes_total[m] for m in meses_base]).quantize(CENTAVO)
        gasto_dinheiro_mensal = mediana_decimal([desp_mes_dinheiro[m] for m in meses_base]).quantize(CENTAVO)
    else:
        custo_vida_mensal = total_recorrentes_mensal.quantize(CENTAVO)
        gasto_dinheiro_mensal = custo_vida_mensal

    # Reserva em meses de custo de vida
    if custo_vida_mensal > 0:
        emergency_reserve_months = round(float(reserva_liquida / custo_vida_mensal), 1)
    elif base_income > 0 and reserva_liquida > 0:
        emergency_reserve_months = round(float(reserva_liquida / base_income), 1)
    else:
        emergency_reserve_months = 0.0

    # Categorias sem classe: se tem recorrência ativa ou nome fixo -> essencial, senão -> dispensável
    categorias_repetidas = set()
    compromissos_fixos_mensal = ZERO
    min_rep = max(2, len(meses_base) - 1) if len(meses_base) >= 3 else 2
    meses_base_set = set(meses_base)

    for cat in categorias:
        ref = referencia_da_classe(classes.get(cat.pk))
        m_din = cat_medias_dinheiro.get(cat.pk, ZERO)
        em_meses = len(meses_ativos_por_cat.get(cat.pk, set()) & meses_base_set)
        if meses_base and em_meses >= min_rep:
            categorias_repetidas.add(cat.pk)
        if ref == '':
            if cat.pk in recorrente_por_cat or _contem_termo(cat.name, TERMOS_FIXAS):
                essencial_media_dinheiro += m_din
                ref_efetiva = ESSENCIAL
            else:
                dispensavel_media_dinheiro += m_din
                ref_efetiva = DISPENSAVEL
        else:
            ref_efetiva = ref

        if cat.pk in recorrente_por_cat or (
            cat.pk in categorias_repetidas and (ref_efetiva == ESSENCIAL or _contem_termo(cat.name, TERMOS_FIXAS))
        ):
            compromissos_fixos_mensal += max(recorrente_por_cat.get(cat.pk, ZERO), m_din)

    media_cartao_parcelas = (
        (sum((cartao_parcelas_mes[m] for m in meses_base), ZERO) / Decimal(len(meses_base))).quantize(CENTAVO)
        if meses_base else ZERO
    )
    compromissos_base = max(total_recorrentes_mensal, compromissos_fixos_mensal, media_cartao_parcelas)

    if base_income > 0 and months_with_data >= MIN_MESES_HISTORICO:
        essential_pct = round(float((essencial_media_dinheiro / base_income) * CEM), 1)
        discretionary_pct = round(float((dispensavel_media_dinheiro / base_income) * CEM), 1)
        gasto_pct = round(float((gasto_dinheiro_mensal / base_income) * CEM), 1)
        savings_rate_pct = round(100.0 - gasto_pct, 1)
        committed_fixed_pct = min(78.0, round(float((compromissos_base / base_income) * CEM), 1))
        is_deficit = gasto_pct >= 98.0
    else:
        essential_pct = None
        discretionary_pct = None
        savings_rate_pct = None
        committed_fixed_pct = (
            min(78.0, round(float((compromissos_base / base_income) * CEM), 1)) if base_income > 0 else 0.0
        )
        is_deficit = False

    outliers = {
        'excluded_expenses_count': res_desp['excluded_count'],
        'excluded_expenses_total': res_desp['excluded_total'],
        'excluded_expenses_sample': res_desp['excluded_sample'],
        'excluded_incomes_count': res_rec['excluded_count'],
        'excluded_incomes_total': res_rec['excluded_total'],
        'excluded_incomes_sample': res_rec['excluded_sample'],
        'expense_cutoff': res_desp['expense_cutoff'],
        'income_cutoff': res_rec['income_cutoff'],
    }

    return {
        'months_analyzed': months_with_data,
        'months_with_data': months_with_data,
        'base_income': base_income,
        'voucher_monthly': voucher_monthly,
        'has_voucher': bool(vouchers),
        'vouchers': vouchers,
        'piggy_banks': piggy_banks,
        'savings': savings,
        'investments': investments,
        'checking': checking,
        'wallets': wallets,
        'cofrinhos_com_meta': cofrinhos_com_meta,
        'meta_reserva': meta_reserva,
        'metas_destino': metas_destino,
        'active_goals_count': len(metas_destino),
        'active_goals_monthly_needed': active_goals_monthly_needed.quantize(CENTAVO),
        'reserva_liquida': reserva_liquida.quantize(CENTAVO),
        'custo_vida_mensal': custo_vida_mensal,
        'emergency_reserve_months': emergency_reserve_months,
        'income_volatility_pct': income_volatility_pct,
        'income_stability': income_stability,
        'essential_pct': essential_pct,
        'discretionary_pct': discretionary_pct,
        'savings_rate_pct': savings_rate_pct,
        'committed_fixed_pct': committed_fixed_pct,
        'total_recorrentes_mensal': total_recorrentes_mensal.quantize(CENTAVO),
        'recorrente_por_cat': recorrente_por_cat,
        'categorias_repetidas': categorias_repetidas,
        'media_cartao_parcelas': media_cartao_parcelas,
        'is_deficit': is_deficit,
        'categorias': categorias,
        'classes': classes,
        'cat_medias_total': cat_medias_total,
        'cat_medias_dinheiro': cat_medias_dinheiro,
        'outliers': outliers,
    }


def _conta_tem_meta_unica(conta, sinais):
    return conta.pk in sinais['cofrinhos_com_meta'] or meta_do_cofrinho(conta) is not None


def _escolher_conta_para_reserva(sinais, usadas):
    """
    Escolhe a conta mais coerente para Reserva/Colchão sem sequestrar cofrinhos
    dedicados a metas específicas (ex.: Casamento, Moto, Fatura).
    """
    candidatas = [
        *sinais['savings'],
        *sinais['piggy_banks'],
        *sinais['investments'],
        *sinais['checking'],
    ]
    # 1. Conta explicitamente dedicada à reserva / emergência / colchão (e sem meta única vinculada)
    for conta in candidatas:
        if conta.pk in usadas or _conta_tem_meta_unica(conta, sinais):
            continue
        if _contem_termo(conta.name, TERMOS_RESERVA):
            return conta
    # 2. Poupança genérica (sem nome de finalidade específica)
    for sav in sinais['savings']:
        if sav.pk not in usadas and not _contem_termo(sav.name, TERMOS_CONTA_ESPECIFICA):
            return sav
    # 3. Cofrinho livre genérico (sem meta vinculada e sem finalidade específica)
    for piggy in sinais['piggy_banks']:
        if piggy.pk not in usadas and not _conta_tem_meta_unica(piggy, sinais) and not _contem_termo(piggy.name, TERMOS_CONTA_ESPECIFICA):
            return piggy
    return None


def _resolver_destino_gasto_com_voucher(sinais):
    """
    Para o pote de gasto que contém Alimentação quando há conta VOUCHER ativa:
    usa conta corrente principal (priorizando conta de despesas/pagamentos se houver)
    + extra_accounts=[voucher] para satisfazer AD-066 / AD-068.
    """
    if not sinais['vouchers']:
        return CONTA_DO_SALARIO, None, []
    voucher = sinais['vouchers'][0]
    conta_desp = next(
        (c for c in sinais['checking'] if _contem_termo(c.name, ('despesa', 'pagamento', 'principal'))),
        None,
    )
    primeira = conta_desp or (sinais['checking'] or sinais['wallets'] or [None])[0]
    if primeira is None:
        return CONTA_DO_SALARIO, None, []
    return CONTA, primeira, [voucher]


def _distribuir_pool_futuro(cenario, s_pool, sinais, teto_reserva=20):
    """
    Reparte `s_pool` (inteiro >= 4) entre 1 a 3 potes de futuro (inteiros >= 3)
    com teto realista na Reserva de emergência (evita concentrar 40%+ num só pote).
    """
    tem_metas = sinais['active_goals_count'] > 0

    if cenario == 'A':
        folego = max(3, min(8, round(s_pool * 0.30)))
        if s_pool - folego < 3:
            folego = max(2, s_pool // 2)
        dividas = s_pool - folego
        return [('debt_payoff', dividas), ('emergency_reserve', folego)]

    if cenario == 'B':
        if tem_metas and s_pool >= 14:
            destinos = max(4, min(8, round(s_pool * 0.20)))
            resto = s_pool - destinos
            reserva = min(teto_reserva, max(5, round(resto * 0.50)))
            colchao = resto - reserva
            return [('income_buffer', colchao), ('emergency_reserve', reserva), ('goals', destinos)]
        reserva = min(teto_reserva, max(3, round(s_pool * 0.55)))
        colchao = s_pool - reserva
        return [('income_buffer', colchao), ('emergency_reserve', reserva)]

    if cenario == 'C':
        if tem_metas and s_pool >= 10:
            reserva = min(teto_reserva, max(6, round(s_pool * 0.65)))
            destinos = s_pool - reserva
            if destinos > max(10, round(s_pool * 0.45)) and (destinos - 5) >= 6:
                invest = destinos - round(s_pool * 0.35)
                destinos -= invest
                if invest >= 5:
                    return [('emergency_reserve', reserva), ('goals', destinos), ('investments', invest)]
            return [('emergency_reserve', reserva), ('goals', destinos)]
        reserva = min(teto_reserva, s_pool)
        sobra_futuro = s_pool - reserva
        if sobra_futuro >= 5:
            return [('emergency_reserve', reserva), ('investments', sobra_futuro)]
        if sobra_futuro > 0 and s_pool - 5 >= 10:
            return [('emergency_reserve', s_pool - 5), ('investments', 5)]
        return [('emergency_reserve', s_pool)]

    # Cenário D: Reserva completa
    if tem_metas and s_pool >= 10:
        base_income = sinais['base_income']
        meta_mensal = sinais['active_goals_monthly_needed']
        if base_income > 0 and meta_mensal > 0:
            meta_pct = _arredondar_int((meta_mensal / base_income) * CEM)
            destinos = max(5, min(s_pool - 5, min(meta_pct, max(5, round(s_pool * 0.65)))))
        else:
            destinos = max(5, round(s_pool * 0.45))
        invest = s_pool - destinos
        return [('goals', destinos), ('investments', invest)]

    return [('investments', s_pool)]


def _calcular_alocacao_por_ritmo(cenario, e_base, d_base, piso_e, piso_d, pace, sinais):
    """
    Calcula potes realistas pelo ritmo (`confortavel`, `equilibrado`, `acelerado`):
    - Se a sobra natural já é alta, limita o pool de poupança a um teto saudável
      e devolve margem para Compromissos do mês e Livre para gastar.
    - Se a sobra natural é menor que a meta de poupança, aplica Glide Path suave
      parando assim que atinge a meta do ritmo e respeitando o piso anti-burnout.
    """
    if pace == RITMO_CONFORTAVEL:
        meta_guardar, corte_d_max, corte_e_max, s_min, teto_reserva, teto_total_guardar = 15, 2, 0, 5, 15, 25
    elif pace == RITMO_ACELERADO:
        meta_guardar, corte_d_max, corte_e_max, s_min, teto_reserva, teto_total_guardar = 30, 10, 4, 10, 25, 38
    else:
        teto_res = 22 if sinais['emergency_reserve_months'] < 1.0 else 20
        meta_guardar, corte_d_max, corte_e_max, s_min, teto_reserva, teto_total_guardar = 20, 5, 2, 7, teto_res, 30

    sobra_natural = 100 - e_base - d_base
    e_alvo = e_base
    d_alvo = d_base

    if cenario != 'A' and sobra_natural >= meta_guardar:
        # Usuário já tem folga natural: não comprime gastos e limita reserva/investimentos a teto viável
        if sobra_natural > teto_total_guardar:
            s_pool = teto_total_guardar
            excesso_folga = sobra_natural - s_pool
            # Reforça compromissos com margem de segurança (até +5 p.p.) e libera o resto na conta livre
            margem_e = min(5, max(1, excesso_folga // 2)) if excesso_folga >= 2 else 0
            e_alvo = e_base + margem_e
            d_alvo = d_base + (excesso_folga - margem_e)
        else:
            s_pool = sobra_natural
    else:
        falta = max(0, meta_guardar - sobra_natural)
        corte_d = min(corte_d_max, falta, max(0, d_base - piso_d))
        d_alvo = d_base - corte_d
        restante = falta - corte_d
        if restante > 0 and corte_e_max > 0 and e_base > 48:
            corte_e = min(corte_e_max, restante, max(0, e_base - piso_e))
            e_alvo = e_base - corte_e

        # Garante espaço mínimo s_min sem violar pisos
        if e_alvo + d_alvo > 100 - s_min:
            excesso = (e_alvo + d_alvo) - (100 - s_min)
            red_d = min(excesso, max(0, d_alvo - piso_d))
            d_alvo -= red_d
            excesso -= red_d
            if excesso > 0:
                red_e = min(excesso, max(0, e_alvo - piso_e))
                e_alvo -= red_e
                excesso -= red_e
            if excesso > 0:
                s_pool = max(4, 100 - e_alvo - d_alvo)
                if e_alvo + d_alvo + s_pool > 100:
                    e_alvo = 100 - d_alvo - s_pool
        s_pool = 100 - e_alvo - d_alvo

    futuro = _distribuir_pool_futuro(cenario, s_pool, sinais, teto_reserva=teto_reserva)
    pace_warning = None
    if pace == RITMO_ACELERADO and d_base > 0 and d_alvo < d_base and (d_base - d_alvo) / d_base > 0.30:
        pace_warning = (
            'Este ritmo reduz seu pote livre em mais de 30% frente ao seu padrão atual. '
            'Se apertar no mês, você pode voltar para Equilibrado em 1 clique.'
        )
    return e_alvo, d_alvo, s_pool, futuro, pace_warning


def _mapear_categorias(potes, sinais):
    """
    Mapeia todas as categorias principais de despesa ativas para os potes propostos.
    Retorna `{indice_do_pote: [categoria_dict]}` e `{categoria_id: (indice_do_pote, conta_id | None)}`.
    """
    idx_essencial = next((i for i, p in enumerate(potes) if p['role'] == 'essential'), 0)
    idx_dia = next((i for i, p in enumerate(potes) if p['role'] == 'lifestyle'), idx_essencial)
    idx_divida = next((i for i, p in enumerate(potes) if p['role'] == 'debt_payoff'), None)
    separa_fixas = potes[idx_essencial]['name'] in ('Contas fixas', 'Compromissos do mês')

    voucher = sinais['vouchers'][0] if sinais['vouchers'] else None
    pote_com_voucher = next(
        (i for i, p in enumerate(potes) if voucher and str(voucher.pk) in p['extra_accounts']),
        None,
    )

    por_pote = {i: [] for i in range(len(potes))}
    mapa_direto = {}

    for cat in sinais['categorias']:
        ref = referencia_da_classe(sinais['classes'].get(cat.pk))
        eh_alimentacao = _contem_termo(cat.name, TERMOS_ALIMENTACAO)
        rec_val = sinais['recorrente_por_cat'].get(cat.pk, ZERO)
        media_tot = sinais['cat_medias_total'].get(cat.pk, ZERO)
        eh_fixa_forte = (
            rec_val > 0
            or (media_tot > 0 and rec_val >= media_tot * Decimal('0.50'))
            or (ref == ESSENCIAL and _contem_termo(cat.name, TERMOS_FIXAS))
        )

        if idx_divida is not None and _contem_termo(cat.name, TERMOS_DIVIDA):
            alvo = idx_divida
        elif eh_alimentacao and pote_com_voucher is not None:
            alvo = pote_com_voucher
        elif separa_fixas:
            alvo = idx_essencial if eh_fixa_forte else idx_dia
        else:
            if ref == ESSENCIAL:
                alvo = idx_essencial
            elif ref == DISPENSAVEL:
                alvo = idx_dia
            else:
                alvo = idx_essencial if eh_fixa_forte else idx_dia

        conta_cat = voucher if (eh_alimentacao and alvo == pote_com_voucher and voucher is not None) else None
        por_pote[alvo].append({
            'id': str(cat.pk),
            'name': cat.name,
            'icon': cat.icon,
            'color': cat.color,
            'account': str(conta_cat.pk) if conta_cat else None,
        })
        mapa_direto[cat.pk] = (alvo, conta_cat.pk if conta_cat else None)

    return por_pote, mapa_direto


def _montar_bullets(sinais, elegivel, target_months):
    """Exatamente 3 bullets humanos, objetivos e sem travessão."""
    bullets = []
    if not elegivel:
        meses = sinais['months_analyzed']
        if meses == 1:
            bullets.append(
                'Você já tem 1 mês completo registrado. Falta apenas mais 1 mês para liberar o plano sob medida.'
            )
        else:
            bullets.append(
                'Ainda não há 2 meses completos de entradas e despesas para analisar seus padrões reais.'
            )
        bullets.append(
            'O plano sob medida não inventa números: ele aprende com sua rotina e ganha precisão até 6 meses de histórico.'
        )
        bullets.append(
            'Enquanto isso, comece por um modelo clássico (como o 50/30/20) ou monte seu personalizado do zero.'
        )
        return bullets

    ess_pct = sinais['essential_pct'] or 0.0
    ess_val = (sinais['base_income'] * Decimal(str(ess_pct)) / CEM).quantize(CENTAVO)
    bullets.append(
        f"Nos últimos {sinais['months_analyzed']} meses, {ess_pct:.0f}% da sua renda "
        f"foi para Essenciais ({reais(ess_val)}/mês)."
    )

    meses_res = sinais['emergency_reserve_months']
    if meses_res > 0:
        if meses_res >= target_months:
            bullets.append(
                f"Sua reserva atual cobre {_formatar_meses(meses_res)} meses e já atinge a meta de {target_months} meses."
            )
        else:
            bullets.append(
                f"Sua reserva atual cobre {_formatar_meses(meses_res)} meses. Meta recomendada: {target_months} meses."
            )
    else:
        bullets.append(f"Você ainda não tem reserva líquida mapeada. Meta inicial recomendada: {target_months} meses.")

    if sinais['active_goals_count'] > 0:
        n = sinais['active_goals_count']
        rotulo = 'destino ativo' if n == 1 else 'destinos ativos'
        if sinais['active_goals_monthly_needed'] > 0:
            bullets.append(f"Você tem {n} {rotulo} que pedem {reais(sinais['active_goals_monthly_needed'])}/mês.")
        else:
            bullets.append(f"Você tem {n} {rotulo} já incluído na divisão.")
    elif sinais['has_voucher']:
        if sinais['voucher_monthly'] > 0:
            bullets.append(f"Seu vale de {reais(sinais['voucher_monthly'])}/mês já entra vinculado em Alimentação.")
        else:
            bullets.append('Sua conta de vale já entra vinculada para organizar alimentação sem distorcer o salário.')
    elif sinais['income_stability'] == 'variable':
        bullets.append(
            f"Sua renda oscilou {sinais['income_volatility_pct']:.0f}% nos últimos meses. Incluímos um Colchão de renda."
        )
    else:
        bullets.append('Você pode alternar o ritmo entre Confortável, Equilibrado e Acelerado em 1 clique.')

    return bullets[:3]


def _construir_potes(cenario, e_alvo, d_alvo, futuro, sinais, e_base, d_base, pace, target_months):
    """Monta a lista completa de potes propostos, com destinos, valores em R$ e motivos."""
    base_income = sinais['base_income']
    usadas = set()
    separa_fixas = (cenario in ('B', 'C', 'D')) and (
        sinais['committed_fixed_pct'] >= 20.0
        or len(sinais['recorrente_por_cat']) >= 2
        or len(sinais['categorias_repetidas']) >= 2
    )
    nome_essencial = 'Compromissos do mês' if separa_fixas else 'Essenciais'
    dest_tipo_gasto, dest_conta_gasto, extras_gasto = _resolver_destino_gasto_com_voucher(sinais)

    def est(pct):
        if base_income <= 0:
            return None
        return dinheiro((base_income * Decimal(pct) / CEM).quantize(CENTAVO))

    def info_pote(role, nome, pct, dest_tipo, conta, meta, extras, ref, motivo, base_pct=None):
        delta = round(float(pct - base_pct), 1) if base_pct is not None else None
        return {
            'role': role,
            'name': nome[:60],
            'rule_type': PERCENTUAL,
            'value': dinheiro(Decimal(pct)),
            'estimated_amount': est(pct),
            'baseline_pct': float(base_pct) if base_pct is not None else None,
            'delta_pct': delta,
            'destination_type': dest_tipo,
            'destination_name': plano.nome_do_destino(dest_tipo, conta, meta),
            'account': str(conta.pk) if dest_tipo == CONTA and conta else None,
            'goal': str(meta.pk) if dest_tipo == META and meta else None,
            'extra_accounts': [str(c.pk) for c in extras],
            'reference': ref,
            'reason': motivo,
            '_conta_obj': conta,
            '_meta_obj': meta,
            '_extras_objs': extras,
        }

    ritmo_rotulo = {
        RITMO_CONFORTAVEL: 'Confortável',
        RITMO_EQUILIBRADO: 'Equilibrado',
        RITMO_ACELERADO: 'Acelerado',
    }[pace]
    if e_alvo > e_base:
        margem = e_alvo - e_base
        motivo_e = (
            f"Separa seus gastos fixos e contas certas (média de {e_base}%) com +{margem}% de margem "
            f"para variações de faturas e imprevistos do mês."
        )
    elif e_alvo < e_base:
        motivo_e = (
            f"Você gastou em média {e_base}% em {nome_essencial.lower()} nos últimos "
            f"{sinais['months_analyzed']} meses. Ajustamos para {e_alvo}% no ritmo {ritmo_rotulo}."
        )
    else:
        motivo_e = (
            f"Separa sua média real de {e_base}% em compromissos essenciais e recorrentes "
            f"para garantir o pagamento das contas do mês."
        )
    if extras_gasto:
        motivo_e += ' Seu vale já fica vinculado neste pote para alimentação.'

    pote_essencial = info_pote(
        'essential', nome_essencial, e_alvo,
        dest_tipo_gasto, dest_conta_gasto, None, extras_gasto,
        ESSENCIAL, motivo_e, base_pct=e_base,
    )

    if d_alvo > d_base:
        motivo_d = (
            f"Sua média foi de {d_base}%, ampliada para {d_alvo}% após separar compromissos e reserva. "
            f"O que estiver nesta conta está livre para gastar sem peso."
        )
    elif d_alvo < d_base:
        motivo_d = (
            f"Padrão recente de {d_base}% ajustado para {d_alvo}% no ritmo {ritmo_rotulo}. "
            f"O saldo aqui fica livre para lazer e gastos soltos até o fim do mês."
        )
    else:
        motivo_d = (
            f"Mantém {d_alvo}% livre na conta após separar contas e poupança: "
            f"se o dinheiro está aqui, você pode gastar sem culpa."
        )

    pote_dia = info_pote(
        'lifestyle', 'Livre para gastar', d_alvo,
        CONTA_DO_SALARIO, None, None, [],
        DISPENSAVEL, motivo_d, base_pct=d_base,
    )

    potes_futuro = []
    for role, pct in futuro:
        if role == 'debt_payoff':
            potes_futuro.append(info_pote(
                'debt_payoff', 'Quitar dívidas', pct,
                CONTA_DO_SALARIO, None, None, [], '',
                'Prioridade máxima após essenciais para acelerar a saída do aperto e eliminar juros.',
            ))
        elif role == 'income_buffer':
            conta_colchao = _escolher_conta_para_reserva(sinais, usadas)
            if conta_colchao:
                usadas.add(conta_colchao.pk)
            potes_futuro.append(info_pote(
                'income_buffer', 'Colchão de renda', pct,
                CONTA if conta_colchao else None, conta_colchao, None, [], '',
                'Protege os meses de entrada mais baixa sem precisar mexer na sua reserva de emergência.',
            ))
        elif role == 'emergency_reserve':
            nome_res = 'Fôlego inicial' if cenario == 'A' else 'Reserva de emergência'
            meta_res = sinais['meta_reserva']
            if meta_res and meta_res['can_link']:
                dest_t, conta_r, meta_r = META, None, meta_res['goal']
                motivo_r = (
                    f"Aporte automático na meta {meta_r.name} até completar {target_months} "
                    f"{'mês' if target_months == 1 else 'meses'} de custo de vida."
                )
            else:
                conta_r = _escolher_conta_para_reserva(sinais, usadas)
                if conta_r:
                    usadas.add(conta_r.pk)
                dest_t = CONTA if conta_r else None
                meta_r = None
                if cenario == 'A':
                    motivo_r = 'Cria um fôlego rápido de 1 mês para imprevistos não voltarem para o cartão.'
                else:
                    motivo_r = (
                        f"Sua reserva atual cobre {_formatar_meses(sinais['emergency_reserve_months'])} meses. "
                        f"Meta recomendada: {target_months} meses."
                    )
            potes_futuro.append(info_pote('emergency_reserve', nome_res, pct, dest_t, conta_r, meta_r, [], '', motivo_r))
        elif role == 'goals':
            metas_dest = sinais['metas_destino']
            if len(metas_dest) == 1:
                unica = metas_dest[0]
                g = unica['goal']
                if unica['can_link']:
                    dest_t, conta_g, meta_g = META, None, g
                    motivo_g = f"Vinculado direto ao destino {g.name}."
                    if unica['monthly_suggestion'] > 0:
                        motivo_g += f" Aporte sugerido: {reais(unica['monthly_suggestion'])}/mês."
                else:
                    dest_t, conta_g, meta_g = None, None, None
                    motivo_g = (
                        f"Dedicado ao destino {g.name}. Vincule um cofrinho a este destino "
                        f"para automatizar os aportes."
                    )
                potes_futuro.append(info_pote('goals', g.name, pct, dest_t, conta_g, meta_g, [], '', motivo_g))
            else:
                conta_g = None
                if len(metas_dest) >= 2 and all(m['can_link'] for m in metas_dest):
                    cofrinhos_unicos = {m['goal'].account_id for m in metas_dest}
                    if len(cofrinhos_unicos) == 1:
                        candidata = metas_dest[0]['goal'].account
                        if meta_do_cofrinho(candidata) is None:
                            conta_g = candidata
                dest_t = CONTA if conta_g else None
                n_metas = len(metas_dest)
                motivo_g = f"Fatia dedicada aos seus {n_metas} destinos ativos."
                if sinais['active_goals_monthly_needed'] > 0:
                    motivo_g += f" Total sugerido: {reais(sinais['active_goals_monthly_needed'])}/mês."
                potes_futuro.append(info_pote('goals', 'Destinos', pct, dest_t, conta_g, None, [], '', motivo_g))
        elif role == 'investments':
            conta_inv = next((c for c in sinais['investments'] if c.pk not in usadas), None)
            if conta_inv is None:
                conta_inv = next(
                    (
                        c for c in sinais['savings']
                        if c.pk not in usadas
                        and not _contem_termo(c.name, TERMOS_RESERVA)
                        and not _contem_termo(c.name, TERMOS_CONTA_ESPECIFICA)
                    ),
                    None,
                )
            if conta_inv:
                usadas.add(conta_inv.pk)
            dest_t = CONTA if conta_inv else None
            motivo_i = (
                f"Direciona {pct}% todo mês para {conta_inv.name} para fazer seu patrimônio crescer."
                if conta_inv else
                'Reserva esta fatia antes de gastar para investimentos ou objetivos futuros.'
            )
            potes_futuro.append(info_pote('investments', 'Investimentos', pct, dest_t, conta_inv, None, [], '', motivo_i))

    return [pote_essencial, *potes_futuro, pote_dia]


def gerar_previa(usuario, pace=RITMO_EQUILIBRADO, monthly_income=None):
    """
    Calcula o preview do plano "Sob medida" exclusivamente sobre histórico real.
    Se o usuário tiver menos de 2 meses completos, retorna `eligible=False` sem
    inventar potes nem percentuais fictícios.
    """
    pace = pace if pace in RITMOS_VALIDOS else RITMO_EQUILIBRADO
    sinais = coletar_sinais(usuario, monthly_income=monthly_income)
    meses_analisados = sinais['months_with_data']
    elegivel = meses_analisados >= MIN_MESES_HISTORICO
    months_remaining = max(0, MIN_MESES_HISTORICO - meses_analisados)
    income_stability = sinais['income_stability']

    if not elegivel:
        target_months = 6 if income_stability == 'variable' else (4 if income_stability == 'mixed' else 3)
        diagnosis = {
            'months_analyzed': meses_analisados,
            'monthly_income': dinheiro(sinais['base_income']) if sinais['base_income'] > 0 else None,
            'voucher_monthly': dinheiro(sinais['voucher_monthly']),
            'income_stability': income_stability,
            'income_volatility_pct': sinais['income_volatility_pct'],
            'essential_pct': None,
            'discretionary_pct': None,
            'savings_rate_pct': None,
            'emergency_reserve_amount': dinheiro(sinais['reserva_liquida']),
            'emergency_reserve_months': sinais['emergency_reserve_months'],
            'emergency_reserve_target_months': target_months,
            'active_goals_count': sinais['active_goals_count'],
            'active_goals_monthly_needed': dinheiro(sinais['active_goals_monthly_needed']),
            'outliers': sinais['outliers'],
            'bullets': _montar_bullets(sinais, elegivel=False, target_months=target_months),
        }
        return {
            'eligible': False,
            'min_months_required': MIN_MESES_HISTORICO,
            'months_remaining': months_remaining,
            'source': 'insufficient_history',
            'confidence': 'insufficient',
            'needs_cold_start': False,
            'pace': pace,
            'pace_warning': None,
            'profile_label': 'Aprendendo seus padrões',
            'diagnosis': diagnosis,
            'parts': [],
            'paces_summary': {},
            '_internal': {'potes': [], 'mapa_direto': {}},
        }

    # Precisão crescente de 2 a 6 meses completos
    if meses_analisados >= 5:
        confidence = 'very_high'
    elif meses_analisados >= 3:
        confidence = 'high'
    else:
        confidence = 'medium'

    if sinais['is_deficit']:
        target_months = 1
    elif income_stability == 'variable':
        target_months = 6
    elif income_stability == 'mixed':
        target_months = 4
    else:
        target_months = 3

    if sinais['is_deficit']:
        cenario = 'A'
        profile_label = 'Saindo do aperto com fôlego protegido'
    elif income_stability == 'variable' and sinais['emergency_reserve_months'] < 6.0:
        cenario = 'B'
        profile_label = 'Renda variável com colchão de proteção'
    elif sinais['emergency_reserve_months'] < float(target_months):
        cenario = 'C'
        profile_label = (
            'Construindo reserva com metas ativas'
            if sinais['active_goals_count'] > 0
            else 'Foco em construir sua reserva de emergência'
        )
    else:
        cenario = 'D'
        profile_label = (
            'Reserva pronta, acelerando destinos e investimentos'
            if sinais['active_goals_count'] > 0
            else 'Reserva pronta, foco em multiplicar patrimônio'
        )

    piso_d = 6 if cenario == 'A' else (8 if cenario == 'B' else 10)
    piso_e = max(15, min(78, _arredondar_int(sinais['committed_fixed_pct'])))
    e_base = max(15, min(84, _arredondar_int(sinais['essential_pct'] or 0)))
    d_base = max(piso_d, min(65, _arredondar_int(sinais['discretionary_pct'] or 0)))
    if e_base + d_base > 96:
        d_base = max(piso_d, min(d_base, 96 - e_base))
        if e_base + d_base > 96:
            e_base = 96 - d_base

    paces_summary = {}
    resultados_ritmos = {}
    for r in RITMOS_VALIDOS:
        res = _calcular_alocacao_por_ritmo(cenario, e_base, d_base, piso_e, piso_d, r, sinais)
        resultados_ritmos[r] = res
        paces_summary[r] = {
            'savings_pct': float(res[2]),
            'lifestyle_pct': float(res[1]),
        }

    e_alvo, d_alvo, _, futuro, pace_warning = resultados_ritmos[pace]
    potes = _construir_potes(cenario, e_alvo, d_alvo, futuro, sinais, e_base, d_base, pace, target_months)
    cats_por_pote, mapa_direto = _mapear_categorias(potes, sinais)

    parts_json = []
    for idx, pote in enumerate(potes):
        item = {k: v for k, v in pote.items() if not k.startswith('_')}
        item['categories'] = cats_por_pote[idx]
        parts_json.append(item)

    diagnosis = {
        'months_analyzed': meses_analisados,
        'monthly_income': dinheiro(sinais['base_income']) if sinais['base_income'] > 0 else None,
        'voucher_monthly': dinheiro(sinais['voucher_monthly']),
        'income_stability': income_stability,
        'income_volatility_pct': sinais['income_volatility_pct'],
        'essential_pct': sinais['essential_pct'],
        'discretionary_pct': sinais['discretionary_pct'],
        'savings_rate_pct': sinais['savings_rate_pct'],
        'emergency_reserve_amount': dinheiro(sinais['reserva_liquida']),
        'emergency_reserve_months': sinais['emergency_reserve_months'],
        'emergency_reserve_target_months': target_months,
        'active_goals_count': sinais['active_goals_count'],
        'active_goals_monthly_needed': dinheiro(sinais['active_goals_monthly_needed']),
        'outliers': sinais['outliers'],
        'bullets': _montar_bullets(sinais, elegivel=True, target_months=target_months),
    }

    return {
        'eligible': True,
        'min_months_required': MIN_MESES_HISTORICO,
        'months_remaining': 0,
        'source': 'history',
        'confidence': confidence,
        'needs_cold_start': False,
        'pace': pace,
        'pace_warning': pace_warning,
        'profile_label': profile_label,
        'diagnosis': diagnosis,
        'parts': parts_json,
        'paces_summary': paces_summary,
        '_internal': {
            'potes': potes,
            'mapa_direto': mapa_direto,
        },
    }


def previa_em_json(usuario, pace=RITMO_EQUILIBRADO, monthly_income=None):
    """Corpo público de `POST /api/salary/smart-plan/preview/`."""
    resultado = gerar_previa(usuario, pace=pace, monthly_income=monthly_income)
    resultado.pop('_internal', None)
    return resultado


@transaction.atomic
def aplicar_plano_sob_medida(
    usuario,
    pace=RITMO_EQUILIBRADO,
    monthly_income=None,
    parts_override=None,
    request=None,
):
    """
    Aplica o plano Sob Medida em uma única transação atômica.
    Exige ao menos 2 meses completos de histórico real (`eligible=True`).
    """
    previa = gerar_previa(usuario, pace=pace, monthly_income=monthly_income)
    if not previa['eligible']:
        raise ValidationError({'detail': HISTORICO_INSUFICIENTE})

    interno = previa['_internal']
    potes_sugeridos = interno['potes']
    mapa_direto = interno['mapa_direto']

    if parts_override is not None:
        conferir_soma(parts_override)
        partes_validadas = parts_override
        usar_mapa_por_indice = False
    else:
        brutas = [
            {
                'name': p['name'],
                'rule_type': p['rule_type'],
                'value': p['value'],
                'destination_type': p['destination_type'],
                'account': p['account'],
                'goal': p['goal'],
                'extra_accounts': p['extra_accounts'],
                'reference': p['reference'],
            }
            for p in potes_sugeridos
        ]
        ctx_request = request if request is not None else SimpleNamespace(user=usuario)
        serializer = PlanPartSerializer(data=brutas, many=True, context={'request': ctx_request})
        serializer.is_valid(raise_exception=True)
        partes_validadas = serializer.validated_data
        conferir_soma(partes_validadas)
        usar_mapa_por_indice = True

    gestao = plano.salvar_plano(
        usuario,
        partes_validadas,
        origem=ORIGEM_SOB_MEDIDA,
        ritmo=previa['pace'],
    )
    partes_salvas = plano.partes_do_plano(usuario, gestao)

    CategoriaNaParte.objects.filter(gestao=gestao).delete()
    novas_linhas = []
    if usar_mapa_por_indice and len(partes_salvas) == len(potes_sugeridos):
        for cat_id, (idx_pote, conta_id) in mapa_direto.items():
            parte_alvo = partes_salvas[idx_pote]
            extras_ids = {extra.conta_id for extra in parte_alvo.contas_extras.all()}
            conta_efetiva = conta_id if (conta_id in extras_ids) else None
            novas_linhas.append(
                CategoriaNaParte(gestao=gestao, categoria_id=cat_id, parte=parte_alvo, conta_id=conta_efetiva)
            )
    else:
        sugestoes = planejamento.sugestoes_de_parte(usuario, gestao, partes=partes_salvas)
        for cat_id, parte_id in sugestoes.items():
            if parte_id is not None:
                novas_linhas.append(CategoriaNaParte(gestao=gestao, categoria_id=cat_id, parte_id=parte_id))

    if novas_linhas:
        CategoriaNaParte.objects.bulk_create(novas_linhas)

    agora = timezone.now()
    gestao.mapa_iniciado_em = agora
    if gestao.assistente_concluido_em is None:
        gestao.assistente_concluido_em = agora
    gestao.save(update_fields=['mapa_iniciado_em', 'assistente_concluido_em', 'atualizada_em'])
    logger.info(
        'Plano sob medida aplicado usuario=%s partes=%s categorias=%s ritmo=%s',
        usuario.pk, len(partes_salvas), len(novas_linhas), previa['pace'],
    )
    return {
        'plan': plano.plano_em_json(usuario),
        'categories_mapped': len(novas_linhas),
    }
