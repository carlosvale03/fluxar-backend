"""
Motor determinístico do Modelo Personalizado Inteligente ("Sob medida") da Partilha.

Analisa sinais reais do banco (gastos por categoria/classe nos últimos 3 meses,
volatilidade de renda em até 6 meses, recorrências ativas, contas por tipo,
vales VOUCHER, reserva líquida real e metas/Destinos ativos) para compor de 3 a
5 potes ordenados por prioridade, com percentuais inteiros somando 100%,
vínculos automáticos de contas/metas/categorias e explicação transparente em
linguagem humana.

Funciona tanto com histórico (>= 2 meses completos com receita e despesa) quanto
em cold-start (< 2 meses, com 3 perguntas simples), mantendo zero N+1 e 100% de
aritmética em Decimal.
"""
import logging
import statistics
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

from django.db import transaction
from django.db.models import Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.utils import timezone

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
    RITMO_ACELERADO, RITMO_CONFORTAVEL, RITMO_EQUILIBRADO, CategoriaNaParte, GestaoDoSalario,
)
from .referencias import referencia_da_classe
from .serializers import PlanPartSerializer, conferir_soma, meta_disponivel, meta_do_cofrinho

logger = logging.getLogger(__name__)

ZERO = Decimal('0.00')
CEM = Decimal('100')

# Termos normalizados para classificação semântica determinística
TERMOS_RESERVA = ('reserva', 'emergencia', 'emergência', 'seguranca', 'segurança', 'colchao', 'colchão')
TERMOS_DIVIDA = ('divida', 'emprestimo', 'financiamento', 'juros', 'cheque especial', 'renegociacao', 'parcela')
TERMOS_ALIMENTACAO = ('comida', 'alimentacao', 'mercado', 'supermercado', 'restaurante', 'refeicao', 'feira', 'hortifruti')
TERMOS_FIXAS = (
    'casa', 'moradia', 'aluguel', 'condominio', 'energia', 'luz', 'agua', 'internet',
    'saude', 'plano', 'educacao', 'escola', 'faculdade', 'seguro', 'telefone', 'celular',
    'transporte', 'assinatura', 'mensalidade', 'academia', 'imposto',
)

# Equivalência mensal de recorrências
FATOR_RECORRENCIA = {
    'MONTHLY': Decimal('1'),
    'WEEKLY': Decimal('4.33'),
    'DAILY': Decimal('30'),
    'YEARLY': Decimal('1') / Decimal('12'),
}

# Pesos de baseline no cold-start
COLD_START_BASE = {
    'low': (50, 30),
    'medium': (63, 24),
    'high': (75, 17),
}

RITMOS_VALIDOS = (RITMO_CONFORTAVEL, RITMO_EQUILIBRADO, RITMO_ACELERADO)


def _contem_termo(texto, termos):
    norm = normalizar(texto or '')
    return any(termo in norm for termo in termos)


def _arredondar_int(valor):
    return int(Decimal(str(valor)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def _mediana_decimal(valores):
    if not valores:
        return ZERO
    ordenados = sorted(valores)
    meio = len(ordenados) // 2
    if len(ordenados) % 2 == 1:
        return ordenados[meio]
    return (ordenados[meio - 1] + ordenados[meio]) / Decimal('2')


def _formatar_meses(valor):
    return f'{valor:.1f}'.replace('.', ',')


def coletar_sinais(usuario, monthly_income=None):
    """
    Reúne os sinais reais do usuário em no máximo 7 consultas agregadas (zero N+1).
    """
    ano_atual, mes_atual = regras.mes_atual()
    mes_ant, ano_ant = mes_anterior(mes_atual, ano_atual)
    ref_fim_anterior = dia_no_mes(ano_ant, mes_ant, 1)
    meses_6 = regras.meses_do_calendario(ref_fim_anterior, 6)
    meses_3 = meses_6[-3:]
    ini_6m = regras.limites_do_mes(*meses_6[0])[0]
    ini_3m = regras.limites_do_mes(*meses_3[0])[0]
    fim_3m = regras.limites_do_mes(*meses_3[-1])[1]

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

    # Q5: Receitas nos últimos 6 meses fechados (agregação única)
    rec_rows = list(
        regras.receitas(usuario, ini_6m, fim_3m)
        .annotate(m=TruncMonth('date'))
        .values('m', 'account__type', 'category_id')
        .order_by()
        .annotate(total=Sum('amount'))
    )
    rec_sal_por_mes = {k: ZERO for k in meses_6}
    rec_all_por_mes = {k: ZERO for k in meses_6}
    rec_voucher_por_mes = {k: ZERO for k in meses_6}
    for row in rec_rows:
        chave = (row['m'].year, row['m'].month)
        if chave not in rec_all_por_mes:
            continue
        val = row['total'] or ZERO
        if row['account__type'] == 'VOUCHER':
            rec_voucher_por_mes[chave] += val
        else:
            rec_all_por_mes[chave] += val
            if row['category_id'] in categorias_salario_ids:
                rec_sal_por_mes[chave] += val

    usa_cat_salario = any(rec_sal_por_mes[m] > 0 for m in meses_3)
    rec_dinheiro_por_mes = rec_sal_por_mes if usa_cat_salario else rec_all_por_mes

    # Volatilidade da renda nos últimos 6m (meses com entrada > 0)
    receitas_6m_positivas = [rec_dinheiro_por_mes[m] for m in meses_6 if rec_dinheiro_por_mes[m] > 0]
    income_volatility_pct = 0.0
    income_stability = 'stable'
    if len(receitas_6m_positivas) >= 2:
        media_rec = statistics.mean(receitas_6m_positivas)
        if media_rec > 0:
            cv = statistics.stdev(receitas_6m_positivas) / media_rec
            income_volatility_pct = round(float(cv * Decimal('100')), 1)
            if cv > Decimal('0.20'):
                income_stability = 'variable'
            elif cv > Decimal('0.10'):
                income_stability = 'mixed'

    # Q6: Despesas nos últimos 3 meses fechados por (categoria raiz, ano, mes, eh_voucher)
    desp_rows = list(
        regras.despesas(usuario, ini_3m, fim_3m)
        .annotate(categoria_principal=Coalesce('category__parent_id', 'category_id'))
        .values('categoria_principal', 'report_date__year', 'report_date__month', 'account__type')
        .order_by()
        .annotate(total=Sum('amount'))
    )
    desp_cat_mes_total = {}
    desp_cat_mes_dinheiro = {}
    desp_mes_total = {m: ZERO for m in meses_3}
    desp_mes_dinheiro = {m: ZERO for m in meses_3}
    desp_mes_voucher = {m: ZERO for m in meses_3}
    for row in desp_rows:
        m_key = (row['report_date__year'], row['report_date__month'])
        if m_key not in desp_mes_total:
            continue
        val = row['total'] or ZERO
        cat_id = row['categoria_principal']
        desp_mes_total[m_key] += val
        if cat_id is not None:
            desp_cat_mes_total[(cat_id, m_key)] = desp_cat_mes_total.get((cat_id, m_key), ZERO) + val
        if row['account__type'] == 'VOUCHER':
            desp_mes_voucher[m_key] += val
        else:
            desp_mes_dinheiro[m_key] += val
            if cat_id is not None:
                desp_cat_mes_dinheiro[(cat_id, m_key)] = desp_cat_mes_dinheiro.get((cat_id, m_key), ZERO) + val

    # Meses completos com dados (receita > 0 e despesa > 0)
    meses_completos = [m for m in meses_3 if rec_dinheiro_por_mes[m] > 0 and desp_mes_total[m] > 0]
    months_with_data = len(meses_completos)

    # Renda mensal base
    receitas_3m_positivas = [rec_dinheiro_por_mes[m] for m in meses_3 if rec_dinheiro_por_mes[m] > 0]
    if monthly_income is not None and monthly_income > 0:
        base_income = Decimal(monthly_income).quantize(CENTAVO)
    elif receitas_3m_positivas:
        base_income = _mediana_decimal(receitas_3m_positivas).quantize(CENTAVO)
    else:
        total_mes_atual, _, _ = entradas.total(usuario, ano_atual, mes_atual)
        base_income = total_mes_atual.quantize(CENTAVO) if total_mes_atual and total_mes_atual > 0 else ZERO

    # Voucher mensal (média de entradas em voucher ou de gastos em voucher nos meses com movimento)
    vouchers_rec_3m = [rec_voucher_por_mes[m] for m in meses_3 if rec_voucher_por_mes[m] > 0]
    vouchers_desp_3m = [desp_mes_voucher[m] for m in meses_3 if desp_mes_voucher[m] > 0]
    if vouchers_rec_3m:
        voucher_monthly = (sum(vouchers_rec_3m, ZERO) / Decimal(len(vouchers_rec_3m))).quantize(CENTAVO)
    elif vouchers_desp_3m:
        voucher_monthly = (sum(vouchers_desp_3m, ZERO) / Decimal(len(vouchers_desp_3m))).quantize(CENTAVO)
    else:
        voucher_monthly = ZERO

    # Média aparada (exclui mês atípico > 3x mediana, mesma regra de padroes.py) por categoria
    meses_base = meses_completos if months_with_data >= 2 else [m for m in meses_3 if desp_mes_total[m] > 0]
    cat_medias_total = {}
    cat_medias_dinheiro = {}
    essencial_media_dinheiro = ZERO
    dispensavel_media_dinheiro = ZERO
    sem_classe_media_dinheiro = ZERO

    for cat in categorias:
        serie_total = [
            {'year': a, 'month': m, 'spent': desp_cat_mes_total.get((cat.pk, (a, m)), ZERO), 'excluded': False}
            for a, m in meses_base
        ]
        atipico = padroes.mes_atipico(serie_total)
        if atipico is not None:
            atipico['excluded'] = True
        validos = [(item['year'], item['month']) for item in serie_total if not item['excluded']]
        if validos:
            m_tot = sum((desp_cat_mes_total.get((cat.pk, k), ZERO) for k in validos), ZERO) / Decimal(len(validos))
            m_din = sum((desp_cat_mes_dinheiro.get((cat.pk, k), ZERO) for k in validos), ZERO) / Decimal(len(validos))
        else:
            m_tot = m_din = ZERO
        cat_medias_total[cat.pk] = m_tot
        cat_medias_dinheiro[cat.pk] = m_din

        ref = referencia_da_classe(classes.get(cat.pk))
        if ref == ESSENCIAL:
            essencial_media_dinheiro += m_din
        elif ref == DISPENSAVEL:
            dispensavel_media_dinheiro += m_din
        else:
            sem_classe_media_dinheiro += m_din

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
        custo_vida_mensal = _mediana_decimal([desp_mes_total[m] for m in meses_base]).quantize(CENTAVO)
        gasto_dinheiro_mensal = _mediana_decimal([desp_mes_dinheiro[m] for m in meses_base]).quantize(CENTAVO)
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

    # Percentuais históricos sobre renda em dinheiro
    # Categorias sem classe são divididas: se tem recorrência ativa -> essencial, senão -> dispensável
    for cat in categorias:
        if referencia_da_classe(classes.get(cat.pk)) == '':
            m_din = cat_medias_dinheiro.get(cat.pk, ZERO)
            if cat.pk in recorrente_por_cat or _contem_termo(cat.name, TERMOS_FIXAS):
                essencial_media_dinheiro += m_din
            else:
                dispensavel_media_dinheiro += m_din

    if base_income > 0 and months_with_data >= 2:
        essential_pct = round(float((essencial_media_dinheiro / base_income) * CEM), 1)
        discretionary_pct = round(float((dispensavel_media_dinheiro / base_income) * CEM), 1)
        gasto_pct = round(float((gasto_dinheiro_mensal / base_income) * CEM), 1)
        savings_rate_pct = round(100.0 - gasto_pct, 1)
        committed_fixed_pct = round(float((total_recorrentes_mensal / base_income) * CEM), 1)
        is_deficit = gasto_pct >= 98.0
    else:
        essential_pct = 0.0
        discretionary_pct = 0.0
        savings_rate_pct = 0.0
        committed_fixed_pct = (
            round(float((total_recorrentes_mensal / base_income) * CEM), 1) if base_income > 0 else 0.0
        )
        is_deficit = False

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
        'is_deficit': is_deficit,
        'categorias': categorias,
        'classes': classes,
        'cat_medias_total': cat_medias_total,
        'cat_medias_dinheiro': cat_medias_dinheiro,
    }


def _escolher_conta_para_reserva(sinais, usadas):
    """Escolhe cofrinho livre (sem meta única, SALARIO-76) ou poupança."""
    for piggy in sinais['piggy_banks']:
        if piggy.pk not in usadas and piggy.pk not in sinais['cofrinhos_com_meta'] and meta_do_cofrinho(piggy) is None:
            return piggy
    for sav in sinais['savings']:
        if sav.pk not in usadas:
            return sav
    return None


def _resolver_destino_gasto_com_voucher(sinais):
    """
    Para o pote de gasto que contém Alimentação quando há conta VOUCHER ativa:
    usa conta corrente principal + extra_accounts=[voucher] para satisfazer
    PlanPartSerializer._conferir_extras (AD-066 / AD-068) sem gerar transferência
    circular quando o salário cai na conta corrente.
    """
    if not sinais['vouchers']:
        return CONTA_DO_SALARIO, None, []
    voucher = sinais['vouchers'][0]
    primeira = (sinais['checking'] or sinais['wallets'] or [None])[0]
    if primeira is None:
        return CONTA_DO_SALARIO, None, []
    return CONTA, primeira, [voucher]


def _distribuir_pool_futuro(cenario, s_pool, sinais, priority):
    """
    Reparte `s_pool` (inteiro >= 4) entre 1 a 3 potes de futuro (inteiros >= 3)
    garantindo soma exata == s_pool.
    Retorna lista de `(role, pct)`.
    """
    tem_metas = sinais['active_goals_count'] > 0 or priority == 'goals'
    tem_invest = bool(sinais['investments']) or priority == 'invest'

    if cenario == 'A':
        # Aperto / Dívidas: Quitar dívidas + Fôlego inicial (1 mês)
        folego = max(3, min(8, round(s_pool * 0.30)))
        if s_pool - folego < 3:
            folego = max(2, s_pool // 2)
        dividas = s_pool - folego
        return [('debt_payoff', dividas), ('emergency_reserve', folego)]

    if cenario == 'B':
        # Renda variável sem reserva completa: Colchão de renda + Reserva (+ Destinos se houver metas)
        if tem_metas and s_pool >= 14:
            destinos = max(4, min(8, round(s_pool * 0.20)))
            resto = s_pool - destinos
            colchao = max(5, round(resto * 0.50))
            reserva = resto - colchao
            return [('income_buffer', colchao), ('emergency_reserve', reserva), ('goals', destinos)]
        colchao = max(2, round(s_pool * 0.50))
        reserva = s_pool - colchao
        return [('income_buffer', colchao), ('emergency_reserve', reserva)]

    if cenario == 'C':
        # Reserva incompleta
        if tem_metas and s_pool >= 10:
            destinos = max(4, round(s_pool * 0.35))
            reserva = s_pool - destinos
            return [('emergency_reserve', reserva), ('goals', destinos)]
        if tem_invest and s_pool >= 12 and priority == 'invest':
            invest = max(4, round(s_pool * 0.30))
            reserva = s_pool - invest
            return [('emergency_reserve', reserva), ('investments', invest)]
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

    if tem_metas and priority == 'goals':
        return [('goals', s_pool)]
    return [('investments', s_pool)]


def _calcular_alocacao_por_ritmo(cenario, e_base, d_base, piso_e, piso_d, pace, sinais, priority):
    """
    Aplica o Glide Path para um ritmo (`confortavel`, `equilibrado`, `acelerado`)
    garantindo soma == 100%, pisos anti-burnout e aviso transparente se necessário.
    """
    if pace == RITMO_CONFORTAVEL:
        corte_d, corte_e, s_min = 2, 0, 5
    elif pace == RITMO_ACELERADO:
        corte_d, corte_e, s_min = 10, 4, 10
    else:
        corte_d, corte_e, s_min = 5, 2, 7

    d_alvo = max(piso_d, d_base - corte_d)
    e_alvo = e_base
    if corte_e > 0 and e_base > 48:
        e_alvo = max(piso_e, e_base - corte_e)

    # Garante espaço mínimo para o pool de futuro sem quebrar o piso anti-burnout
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
            # Em casos extremos de renda muito comprometida, reduz s_min até no mínimo 4%
            s_pool = max(4, 100 - e_alvo - d_alvo)
            if e_alvo + d_alvo + s_pool > 100:
                e_alvo = 100 - d_alvo - s_pool
    s_pool = 100 - e_alvo - d_alvo

    futuro = _distribuir_pool_futuro(cenario, s_pool, sinais, priority)
    pace_warning = None
    if pace == RITMO_ACELERADO and d_base > 0 and (d_base - d_alvo) / d_base > 0.30:
        pace_warning = (
            'Este ritmo reduz seu Dia a dia em mais de 30% frente ao seu padrão atual. '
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
    separa_fixas = potes[idx_essencial]['name'] == 'Contas fixas'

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


def _montar_bullets(sinais, source, target_months, cold_start):
    """Exatamente 3 bullets humanos, objetivos e sem travessão."""
    bullets = []
    if source == 'history':
        ess_val = (sinais['base_income'] * Decimal(str(sinais['essential_pct'])) / CEM).quantize(CENTAVO)
        bullets.append(
            f"Nos últimos {sinais['months_analyzed']} meses, {sinais['essential_pct']:.0f}% da sua renda "
            f"foi para Essenciais ({reais(ess_val)}/mês)."
        )
    else:
        if sinais['base_income'] > 0:
            bullets.append(f"Base de renda detectada: {reais(sinais['base_income'])}/mês.")
        elif cold_start:
            pesos = {'low': 'até 50%', 'medium': 'cerca de 60 a 70%', 'high': 'acima de 75%'}
            bullets.append(f"Estimativa inicial com contas obrigatórias em {pesos.get(cold_start['fixed_weight'], '60 a 70%')}.")
        else:
            bullets.append('Responda 3 perguntas rápidas para calibrar seus potes sem histórico anterior.')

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


def _construir_potes(cenario, e_alvo, d_alvo, futuro, sinais, e_base, d_base, source, pace, target_months):
    """Monta a lista completa de potes propostos, com destinos, valores em R$ e motivos."""
    base_income = sinais['base_income']
    usadas = set()
    separa_fixas = (cenario in ('B', 'C', 'D')) and (
        sinais['committed_fixed_pct'] >= 20.0 or len(sinais['recorrente_por_cat']) >= 2
    )
    nome_essencial = 'Contas fixas' if separa_fixas else 'Essenciais'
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

    # Motivo do pote essencial
    ritmo_rotulo = {
        RITMO_CONFORTAVEL: 'Confortável',
        RITMO_EQUILIBRADO: 'Equilibrado',
        RITMO_ACELERADO: 'Acelerado',
    }[pace]
    if source == 'history':
        if e_alvo < e_base:
            motivo_e = (
                f"Você gastou em média {e_base}% em {nome_essencial.lower()} nos últimos "
                f"{sinais['months_analyzed']} meses. Ajustamos para {e_alvo}% no ritmo {ritmo_rotulo}."
            )
        else:
            motivo_e = (
                f"Espelha sua média real de {e_base}% nos últimos {sinais['months_analyzed']} meses "
                f"para caber com tranquilidade."
            )
    else:
        motivo_e = f"Cobre suas contas obrigatórias com {e_alvo}% da renda sem aperto."
    if extras_gasto:
        motivo_e += ' Seu vale já fica vinculado neste pote para alimentação.'

    pote_essencial = info_pote(
        'essential', nome_essencial, e_alvo,
        dest_tipo_gasto, dest_conta_gasto, None, extras_gasto,
        ESSENCIAL, motivo_e, base_pct=e_base if source == 'history' else None,
    )

    if source == 'history':
        if d_alvo < d_base:
            motivo_d = (
                f"Padrão recente de {d_base}% ajustado para {d_alvo}% no ritmo {ritmo_rotulo}, "
                f"mantendo margem para gastar sem culpa."
            )
        else:
            motivo_d = f"Mantém seu padrão atual de {d_alvo}% para o dia a dia e lazer."
    else:
        motivo_d = 'Espaço livre para gastos variáveis e lazer do dia a dia, sem culpa.'

    pote_dia = info_pote(
        'lifestyle', 'Dia a dia', d_alvo,
        CONTA_DO_SALARIO, None, None, [],
        DISPENSAVEL, motivo_d, base_pct=d_base if source == 'history' else None,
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
                # Múltiplas metas ou cold-start com prioridade em metas: só vincula
                # conta compartilhada se TODAS as metas ativas apontarem para o mesmo
                # cofrinho ativo (evita conta inativa e evita SALARIO-76 de meta única).
                conta_g = None
                if len(metas_dest) >= 2 and all(m['can_link'] for m in metas_dest):
                    cofrinhos_unicos = {m['goal'].account_id for m in metas_dest}
                    if len(cofrinhos_unicos) == 1:
                        candidata = metas_dest[0]['goal'].account
                        if meta_do_cofrinho(candidata) is None:
                            conta_g = candidata
                dest_t = CONTA if conta_g else None
                n_metas = len(metas_dest)
                if n_metas > 1:
                    motivo_g = f"Fatia dedicada aos seus {n_metas} destinos ativos."
                    if sinais['active_goals_monthly_needed'] > 0:
                        motivo_g += f" Total sugerido: {reais(sinais['active_goals_monthly_needed'])}/mês."
                else:
                    motivo_g = 'Separa todo mês uma fatia fixa para seus planos e metas.'
                potes_futuro.append(info_pote('goals', 'Destinos', pct, dest_t, conta_g, None, [], '', motivo_g))
        elif role == 'investments':
            conta_inv = next((c for c in sinais['investments'] if c.pk not in usadas), None)
            if conta_inv is None:
                conta_inv = next((c for c in sinais['savings'] if c.pk not in usadas), None)
            if conta_inv:
                usadas.add(conta_inv.pk)
            dest_t = CONTA if conta_inv else None
            motivo_i = (
                f"Direciona {pct}% todo mês para {conta_inv.name} para fazer seu patrimônio crescer."
                if conta_inv else
                'Reserva esta fatia para investimentos de médio e longo prazo.'
            )
            potes_futuro.append(info_pote('investments', 'Investimentos', pct, dest_t, conta_inv, None, [], '', motivo_i))

    # Ordem de prioridade em cascata (Cenário D coloca Dia a dia antes de Investimentos; demais protegem futuro antes de Dia a dia)
    if cenario == 'D':
        potes = [pote_essencial, pote_dia, *potes_futuro]
    else:
        potes = [pote_essencial, *potes_futuro, pote_dia]

    return potes


def gerar_previa(usuario, pace=RITMO_EQUILIBRADO, monthly_income=None, cold_start=None):
    """
    Calcula o preview completo do plano "Sob medida" sem gravar nada no banco.
    """
    pace = pace if pace in RITMOS_VALIDOS else RITMO_EQUILIBRADO
    sinais = coletar_sinais(usuario, monthly_income=monthly_income)
    tem_historico = sinais['months_with_data'] >= 2
    needs_cold_start = not tem_historico
    source = 'history' if tem_historico else 'cold_start'
    confidence = 'high' if sinais['months_with_data'] >= 3 else ('medium' if tem_historico else 'low')

    cs = cold_start or {}
    priority = cs.get('priority')
    income_stability = cs.get('income_stability') if (needs_cold_start and cs.get('income_stability')) else sinais['income_stability']
    fixed_weight = cs.get('fixed_weight') or 'medium'

    # Meta de meses de reserva
    if priority == 'debt' or (tem_historico and sinais['is_deficit']):
        target_months = 1
    elif income_stability == 'variable':
        target_months = 6
    elif income_stability == 'mixed':
        target_months = 4
    else:
        target_months = 3

    # Escolha do cenário (A/B/C/D)
    if priority == 'debt' or (tem_historico and sinais['is_deficit'] and priority is None):
        cenario = 'A'
        profile_label = 'Saindo do aperto com fôlego protegido'
    elif income_stability == 'variable' and sinais['emergency_reserve_months'] < 6.0:
        cenario = 'B'
        profile_label = 'Renda variável com colchão de proteção'
    elif sinais['emergency_reserve_months'] < float(target_months) and priority != 'invest':
        cenario = 'C'
        profile_label = (
            'Construindo reserva com metas ativas'
            if (sinais['active_goals_count'] > 0 or priority == 'goals')
            else 'Foco em construir sua reserva de emergência'
        )
    elif sinais['emergency_reserve_months'] < float(target_months) and priority == 'invest':
        cenario = 'C'
        profile_label = 'Fortalecendo reserva enquanto investe'
    else:
        cenario = 'D'
        profile_label = (
            'Reserva pronta, acelerando destinos e investimentos'
            if (sinais['active_goals_count'] > 0 or priority == 'goals')
            else 'Reserva pronta, foco em multiplicar patrimônio'
        )

    # Baseline E e D
    piso_d = 6 if cenario == 'A' else (8 if cenario == 'B' else 10)
    piso_e = max(15, min(78, _arredondar_int(sinais['committed_fixed_pct'])))
    if tem_historico:
        e_base = max(15, min(84, _arredondar_int(sinais['essential_pct'])))
        d_base = max(piso_d, min(65, _arredondar_int(sinais['discretionary_pct'])))
        if e_base + d_base > 96:
            # Em déficit, preserva essenciais e comprime dispensáveis até sobrar fôlego mínimo
            d_base = max(piso_d, min(d_base, 96 - e_base))
            if e_base + d_base > 96:
                e_base = 96 - d_base
    else:
        e_base, d_base = COLD_START_BASE.get(fixed_weight, COLD_START_BASE['medium'])
        e_base = max(e_base, piso_e)

    # Resumo dos 3 ritmos (instantâneo, em memória)
    paces_summary = {}
    resultados_ritmos = {}
    for r in RITMOS_VALIDOS:
        res = _calcular_alocacao_por_ritmo(cenario, e_base, d_base, piso_e, piso_d, r, sinais, priority)
        resultados_ritmos[r] = res
        paces_summary[r] = {
            'savings_pct': float(res[2]),
            'lifestyle_pct': float(res[1]),
        }

    e_alvo, d_alvo, _, futuro, pace_warning = resultados_ritmos[pace]
    potes = _construir_potes(cenario, e_alvo, d_alvo, futuro, sinais, e_base, d_base, source, pace, target_months)
    cats_por_pote, mapa_direto = _mapear_categorias(potes, sinais)

    parts_json = []
    for idx, pote in enumerate(potes):
        item = {k: v for k, v in pote.items() if not k.startswith('_')}
        item['categories'] = cats_por_pote[idx]
        parts_json.append(item)

    diagnosis = {
        'months_analyzed': sinais['months_analyzed'],
        'monthly_income': dinheiro(sinais['base_income']) if sinais['base_income'] > 0 else None,
        'voucher_monthly': dinheiro(sinais['voucher_monthly']),
        'income_stability': income_stability,
        'income_volatility_pct': sinais['income_volatility_pct'],
        'essential_pct': sinais['essential_pct'] if tem_historico else float(e_base),
        'discretionary_pct': sinais['discretionary_pct'] if tem_historico else float(d_base),
        'savings_rate_pct': sinais['savings_rate_pct'] if tem_historico else float(100 - e_base - d_base),
        'emergency_reserve_amount': dinheiro(sinais['reserva_liquida']),
        'emergency_reserve_months': sinais['emergency_reserve_months'],
        'emergency_reserve_target_months': target_months,
        'active_goals_count': sinais['active_goals_count'],
        'active_goals_monthly_needed': dinheiro(sinais['active_goals_monthly_needed']),
        'bullets': _montar_bullets(sinais, source, target_months, cold_start),
    }

    return {
        'source': source,
        'confidence': confidence,
        'needs_cold_start': needs_cold_start,
        'pace': pace,
        'pace_warning': pace_warning,
        'profile_label': profile_label,
        'diagnosis': diagnosis,
        'parts': parts_json,
        'paces_summary': paces_summary,
        # Metadados internos consumidos apenas por `aplicar_plano_sob_medida` (removidos antes da resposta HTTP)
        '_internal': {
            'potes': potes,
            'mapa_direto': mapa_direto,
        },
    }


def previa_em_json(usuario, pace=RITMO_EQUILIBRADO, monthly_income=None, cold_start=None):
    """Corpo público de `POST /api/salary/smart-plan/preview/`."""
    resultado = gerar_previa(usuario, pace=pace, monthly_income=monthly_income, cold_start=cold_start)
    resultado.pop('_internal', None)
    return resultado


@transaction.atomic
def aplicar_plano_sob_medida(
    usuario,
    pace=RITMO_EQUILIBRADO,
    monthly_income=None,
    cold_start=None,
    parts_override=None,
    request=None,
):
    """
    Aplica o plano Sob Medida em uma única transação atômica:
    1. Grava as partes e contas extras (`ParteDoPlano` + `ContaDoPote`).
    2. Mapeia automaticamente todas as categorias principais de despesa (`CategoriaNaParte`),
       incluindo vínculo da conta `VOUCHER` em Alimentação quando aplicável.
    3. Grava `origem_do_plano='SMART'`, `ritmo`, `perfil_cold_start`, `mapa_iniciado_em`
       e conclui o assistente de primeiro uso.
    """
    previa = gerar_previa(usuario, pace=pace, monthly_income=monthly_income, cold_start=cold_start)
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
        perfil_cold_start=cold_start,
    )
    partes_salvas = plano.partes_do_plano(usuario, gestao)

    # Mapeamento automático de categorias
    CategoriaNaParte.objects.filter(gestao=gestao).delete()
    novas_linhas = []
    if usar_mapa_por_indice and len(partes_salvas) == len(potes_sugeridos):
        for cat_id, (idx_pote, conta_id) in mapa_direto.items():
            parte_alvo = partes_salvas[idx_pote]
            # Só grava conta se ela ainda for uma conta extra do pote (AD-068)
            extras_ids = {extra.conta_id for extra in parte_alvo.contas_extras.all()}
            conta_efetiva = conta_id if (conta_id in extras_ids) else None
            novas_linhas.append(
                CategoriaNaParte(gestao=gestao, categoria_id=cat_id, parte=parte_alvo, conta_id=conta_efetiva)
            )
    else:
        # Com parts_override, usa sugestao_inicial baseada em nome e referência de classe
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
