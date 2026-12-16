"""
Motor de Aprendizado Contínuo da Partilha (sugestões de recalibração em 1 clique).

Analisa os últimos 2 a 4 meses fechados + marcos determinísticos (metas e
reserva de emergência) com poucas consultas agregadas (zero N+1), aplicando:
- Histerese de 2 meses para desvios comportamentais (nunca reage a 1 mês atípico).
- Marcos imediatos para reserva concluída, meta atingida ou nova meta sem pote.
- Cooldown de 60 dias no "Agora não" (`SugestaoDispensada`), com reabertura
  antecipada apenas se o desvio agravar >= +50%.
- Recálculo server-side no `apply` preservando todos os IDs de `ParteDoPlano`
  para manter `CategoriaNaParte` intacto.
"""
import logging
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts.faturas import dia_no_mes, mes_anterior
from accounts.models import Account
from core.datas import hoje
from core.texto import normalizar
from core.valores import CENTAVO, dinheiro, reais
from goals.models import Goal
from goals.services import GoalService
from reports import regras
from transactions.models import Transaction

from . import calculo, divisao, plano
from .models import (
    CONTA, CONTA_DO_SALARIO, DISPENSAVEL, ESSENCIAL, META, PERCENTUAL,
    CategoriaNaParte, SugestaoDispensada,
)
from .outliers import filtrar_outliers_despesas, filtrar_outliers_receitas
from .serializers import meta_disponivel

logger = logging.getLogger(__name__)

ZERO = Decimal('0.00')
CEM = Decimal('100')
LIMIAR_DESVIO_PCT = Decimal('0.15')
LIMIAR_DESVIO_VALOR = Decimal('100.00')
LIMIAR_VARIACAO_RENDA = Decimal('0.15')
COOLDOWN_DIAS = 60
FATOR_AGRAVAMENTO = Decimal('1.50')

TERMOS_RESERVA = ('reserva', 'emergencia', 'emergência', 'seguranca', 'segurança', 'folego', 'fôlego')

SUGESTAO_INDISPONIVEL = 'Esta sugestão não está mais disponível para o seu plano atual.'


def _int_round(valor):
    return int(Decimal(str(valor)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def _eh_pote_reserva(parte):
    norm = normalizar(parte.nome or '')
    return any(t in norm for t in TERMOS_RESERVA)


def _eh_pote_gasto(parte, partes_com_categoria):
    return (
        parte.pk in partes_com_categoria
        or parte.tipo_de_destino == CONTA_DO_SALARIO
        or parte.referencia in (ESSENCIAL, DISPENSAVEL)
    )


def _eh_pote_poupanca(parte, partes_com_categoria):
    return not _eh_pote_gasto(parte, partes_com_categoria)


def _valor_estimado(pct, renda_base):
    if renda_base is None or renda_base <= ZERO:
        return None
    return dinheiro((renda_base * Decimal(pct) / CEM).quantize(CENTAVO))


def _dispensada_ativa(dispensa, metrica_atual, agora):
    """True se a dispensa ainda está em cooldown de 60 dias e não agravou >= 50%."""
    if dispensa is None:
        return False
    if agora - dispensa.dispensada_em >= timedelta(days=COOLDOWN_DIAS):
        return False
    if (
        metrica_atual is not None
        and dispensa.metrica_na_dispensa is not None
        and dispensa.metrica_na_dispensa > ZERO
        and metrica_atual >= dispensa.metrica_na_dispensa * FATOR_AGRAVAMENTO
    ):
        return False
    return True


def _partes_para_salvar(partes, alteracoes_pct=None, alteracoes_destino=None, nova_parte=None):
    """
    Constrói o payload compatível com `plano.salvar_plano` preservando o objeto
    `ParteDoPlano` em `id` para todas as partes existentes (mantendo `CategoriaNaParte`).
    """
    alteracoes_pct = alteracoes_pct or {}
    alteracoes_destino = alteracoes_destino or {}
    resultado = []
    for p in partes:
        novo_valor = alteracoes_pct.get(p.pk, p.valor)
        dest_override = alteracoes_destino.get(p.pk)
        if dest_override is not None:
            nome = dest_override.get('name', p.nome)
            dest_tipo = dest_override['destination_type']
            conta = dest_override.get('account')
            meta = dest_override.get('goal')
            extras = dest_override.get('extra_accounts', [])
        else:
            nome = p.nome
            dest_tipo = p.tipo_de_destino
            conta = p.conta if dest_tipo == CONTA else None
            meta = p.meta if dest_tipo == META else None
            extras = [extra.conta for extra in p.contas_extras.all()] if dest_tipo == CONTA else []
        resultado.append({
            'id': p,
            'name': nome[:60],
            'rule_type': p.tipo_de_regra,
            'value': Decimal(novo_valor).quantize(CENTAVO),
            'destination_type': dest_tipo,
            'account': conta,
            'goal': meta,
            'extra_accounts': extras,
            'reference': p.referencia,
        })
    if nova_parte is not None:
        resultado.append(nova_parte)
    return resultado


def _coletar_candidatos(usuario, gestao=None, partes=None):
    """
    Avalia os 6 gatilhos de aprendizado contínuo em 5-6 consultas agregadas.
    Retorna `(lista_candidatos, fresh_start_hint, gestao, partes)`.
    Cada candidato traz os campos públicos + metadados internos `_type`,
    `_target_key`, `_metric`, `_apply_fn`.
    """
    gestao = gestao if gestao is not None else plano.gestao_de(usuario)
    if gestao is None or not gestao.plano_salvo:
        return [], False, gestao, []
    partes = partes if partes is not None else plano.partes_do_plano(usuario, gestao)
    if not partes:
        return [], False, gestao, []

    ano_atual, mes_atual = regras.mes_atual()
    mes_ant, ano_ant = mes_anterior(mes_atual, ano_atual)
    ref_ant = dia_no_mes(ano_ant, mes_ant, 1)
    meses_4 = regras.meses_do_calendario(ref_ant, 4)
    meses_3 = meses_4[-3:]
    meses_2 = meses_4[-2:]
    meses_prev = meses_4[:2]

    ini_4m = regras.limites_do_mes(*meses_4[0])[0]
    ini_3m = regras.limites_do_mes(*meses_3[0])[0]
    fim_4m = regras.limites_do_mes(*meses_4[-1])[1]

    # Q1: Mapa de categorias nos potes
    mapa_cat = dict(
        CategoriaNaParte.objects.filter(gestao=gestao, parte__isnull=False).values_list('categoria_id', 'parte_id')
    )
    partes_com_categoria = set(mapa_cat.values())

    # Q2: Receitas individuais dos últimos 4 meses fechados (fora VOUCHER, com filtro de ganhos extras)
    cats_salario = plano.categorias_de_salario(usuario, gestao)
    meses_4_set = set(meses_4)
    rec_txs = list(
        regras.receitas(usuario, ini_4m, fim_4m)
        .exclude(account__type='VOUCHER')
        .values(
            'id', 'amount', 'description', 'date',
            'category_id', 'category__name', 'recurring_source_id',
        )
    )
    txs_sal = []
    txs_all = []
    for tx in rec_txs:
        k = (tx['date'].year, tx['date'].month)
        if k not in meses_4_set:
            continue
        item = {
            'id': tx['id'],
            'amount': tx['amount'] or ZERO,
            'description': tx['description'],
            'date': tx['date'],
            'month_key': k,
            'category_id': tx['category_id'],
            'category_name': tx['category__name'],
            'recurring_source_id': tx['recurring_source_id'],
        }
        txs_all.append(item)
        if tx['category_id'] in cats_salario:
            txs_sal.append(item)
    usa_sal = any(t['amount'] > ZERO for t in txs_sal)
    res_rec = filtrar_outliers_receitas(txs_sal if usa_sal else txs_all, meses_4)
    renda_mes = res_rec['por_mes_limpo']

    # Q3: Despesas individuais dos últimos 3 meses fechados (com filtro de pontos fora da curva)
    meses_3_set = set(meses_3)
    desp_txs_raw = list(
        regras.despesas(usuario, ini_3m, fim_4m)
        .annotate(
            categoria_principal=Coalesce('category__parent_id', 'category_id'),
            categoria_nome=Coalesce('category__parent__name', 'category__name'),
        )
        .values(
            'id', 'amount', 'description', 'report_date',
            'categoria_principal', 'categoria_nome',
            'account__type', 'recurring_source_id', 'is_installment',
        )
    )
    desp_txs = []
    for tx in desp_txs_raw:
        m_key = (tx['report_date'].year, tx['report_date'].month)
        if m_key not in meses_3_set:
            continue
        desp_txs.append({
            'id': tx['id'],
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
    res_desp = filtrar_outliers_despesas(desp_txs, res_rec['base_income'])
    gasto_pote_mes = {}
    gasto_total_mes = {m: ZERO for m in meses_3}
    for tx in res_desp['limpas']:
        m_key = tx['month_key']
        val = tx['amount']
        gasto_total_mes[m_key] += val
        parte_id = mapa_cat.get(tx['category_id'])
        if parte_id is not None:
            gasto_pote_mes[(parte_id, m_key)] = gasto_pote_mes.get((parte_id, m_key), ZERO) + val

    # Q4: Contas ativas + faturas abertas (para reserva real)
    contas = list(Account.objects.filter(user=usuario, is_active=True).order_by('-balance', 'name', 'pk'))
    faturas_abertas = regras.total(
        Transaction.objects.filter(user=usuario, type='CREDIT_CARD', status='PENDING')
    )
    liquidez = sum((c.balance for c in contas if c.type in ('CHECKING', 'SAVINGS', 'WALLET', 'PIGGY_BANK')), ZERO)
    reserva_liquida = max(ZERO, liquidez - faturas_abertas)
    investments = [c for c in contas if c.type == 'INVESTMENT']
    savings = [c for c in contas if c.type == 'SAVINGS']

    # Q5: Metas ativas
    metas = list(
        Goal.objects.filter(user=usuario, is_active=True)
        .select_related('account')
        .order_by('target_date', 'created_at', 'pk')
    )
    metas_prog = {m.pk: GoalService.get_progress(m) for m in metas}

    # Renda base dos últimos 2 meses fechados
    rendas_2m = [renda_mes[m] for m in meses_2 if renda_mes[m] > ZERO]
    renda_2m_media = (sum(rendas_2m, ZERO) / Decimal(len(rendas_2m))).quantize(CENTAVO) if rendas_2m else ZERO
    rendas_prev = [renda_mes[m] for m in meses_prev if renda_mes[m] > ZERO]
    renda_prev_media = (sum(rendas_prev, ZERO) / Decimal(len(rendas_prev))).quantize(CENTAVO) if rendas_prev else ZERO

    gastos_validos_3m = [gasto_total_mes[m] for m in meses_3 if gasto_total_mes[m] > ZERO]
    custo_vida_3m = (
        (sum(gastos_validos_3m, ZERO) / Decimal(len(gastos_validos_3m))).quantize(CENTAVO)
        if gastos_validos_3m else ZERO
    )
    meses_reserva = (reserva_liquida / custo_vida_3m) if custo_vida_3m > ZERO else ZERO
    meta_meses_reserva = Decimal('6') if (
        res_rec['income_stability'] == 'variable' or any('colchao' in normalizar(p.nome) for p in partes)
    ) else Decimal('3')

    # Desvios por pote nos 2 últimos meses fechados (histerese de 2 meses!)
    estouros = {}  # parte_id -> media_excesso (Decimal)
    sobras = {}    # parte_id -> media_sobra (Decimal)
    if all(renda_mes[m] > ZERO for m in meses_2):
        alvos_por_mes = {
            m: {item.parte.pk: item.valor for item in calculo.dividir(renda_mes[m], partes).itens}
            for m in meses_2
        }
        for parte in partes:
            if parte.tipo_de_regra != PERCENTUAL or not _eh_pote_gasto(parte, partes_com_categoria):
                continue
            excessos_m = []
            sobras_m = []
            for m in meses_2:
                alvo = alvos_por_mes[m].get(parte.pk, ZERO)
                gasto = gasto_pote_mes.get((parte.pk, m), ZERO)
                if alvo <= ZERO:
                    break
                diff = gasto - alvo
                if diff >= LIMIAR_DESVIO_VALOR and (diff / alvo) >= LIMIAR_DESVIO_PCT:
                    excessos_m.append(diff)
                elif (-diff) >= LIMIAR_DESVIO_VALOR and ((-diff) / alvo) >= LIMIAR_DESVIO_PCT:
                    sobras_m.append(-diff)
            if len(excessos_m) == 2:
                estouros[parte.pk] = (sum(excessos_m, ZERO) / Decimal('2')).quantize(CENTAVO)
            if len(sobras_m) == 2:
                sobras[parte.pk] = (sum(sobras_m, ZERO) / Decimal('2')).quantize(CENTAVO)

    por_id = {p.pk: p for p in partes}
    candidatos = []
    potes_usados_em_rebalance = set()

    # ------------------------------------------------------------------
    # Gatilho 1 (P1): Queda estrutural de renda (>= 15% nos últimos 2m)
    # ------------------------------------------------------------------
    if len(rendas_2m) == 2 and renda_prev_media > ZERO and renda_2m_media <= renda_prev_media * (Decimal('1') - LIMIAR_VARIACAO_RENDA):
        queda_pct = ((renda_prev_media - renda_2m_media) / renda_prev_media * CEM).quantize(Decimal('0.1'))
        pote_ess = next((p for p in partes if p.tipo_de_regra == PERCENTUAL and p.referencia == ESSENCIAL), None)
        doadores = [
            p for p in partes
            if p.tipo_de_regra == PERCENTUAL and (pote_ess is None or p.pk != pote_ess.pk) and p.valor >= Decimal('10')
        ]
        if pote_ess is not None and doadores:
            # Protege essenciais aumentando % para manter poder de compra próximo do anterior
            ess_reais_prev = (renda_prev_media * pote_ess.valor / CEM)
            novo_ess_pct = min(Decimal('80'), max(pote_ess.valor + Decimal('3'), Decimal(_int_round(ess_reais_prev / renda_2m_media * CEM))))
            delta = novo_ess_pct - pote_ess.valor
            # Doador prioritário: poupança primeiro, depois dispensáveis
            doadores.sort(key=lambda p: (0 if _eh_pote_poupanca(p, partes_com_categoria) else 1, -p.valor))
            alteracoes = {}
            restante = delta
            for d in doadores:
                if restante <= ZERO:
                    break
                piso = Decimal('5') if _eh_pote_poupanca(d, partes_com_categoria) else Decimal('8')
                disp = max(ZERO, d.valor - piso)
                tirar = min(disp, restante)
                if tirar >= Decimal('1'):
                    alteracoes[d.pk] = (d.valor - tirar).quantize(CENTAVO)
                    restante -= tirar
            ganho_efetivo = delta - restante
            if ganho_efetivo >= Decimal('2'):
                alteracoes[pote_ess.pk] = (pote_ess.valor + ganho_efetivo).quantize(CENTAVO)
                chave = f'{meses_2[-1][0]}-{meses_2[-1][1]:02d}'
                preview = [
                    {
                        'part_id': str(p.pk),
                        'name': p.nome,
                        'before_pct': dinheiro(p.valor),
                        'after_pct': dinheiro(alteracoes[p.pk]),
                        'before_amount': _valor_estimado(p.valor, renda_2m_media),
                        'after_amount': _valor_estimado(alteracoes[p.pk], renda_2m_media),
                    }
                    for p in partes if p.pk in alteracoes
                ]
                candidatos.append({
                    'id': f'income_drop:{chave}',
                    'type': 'income_drop',
                    'priority': 1,
                    'title': 'Sua renda caiu nos últimos 2 meses',
                    'description': (
                        f"A entrada média passou de {reais(renda_prev_media)} para {reais(renda_2m_media)} "
                        f"(-{queda_pct}%). Recalibrar os potes agora protege suas contas essenciais."
                    ),
                    'cta_label': 'Proteger essenciais',
                    'supports_scope': False,
                    'preview': preview,
                    '_type': 'income_drop',
                    '_target_key': chave,
                    '_metric': queda_pct,
                    '_apply_parts': lambda alt=alteracoes: _partes_para_salvar(partes, alteracoes_pct=alt),
                })

    # ------------------------------------------------------------------
    # Gatilho 2 (P2): Rebalanceamento neutro (Pote A estoura + Pote B sobra)
    # ------------------------------------------------------------------
    if estouros and sobras and renda_2m_media > ZERO:
        a_id, excesso_a = max(estouros.items(), key=lambda item: item[1])
        b_id, sobra_b = max(
            ((pid, val) for pid, val in sobras.items() if pid != a_id),
            key=lambda item: item[1],
            default=(None, ZERO),
        )
        if b_id is not None:
            pote_a, pote_b = por_id[a_id], por_id[b_id]
            pct_a = _int_round(excesso_a / renda_2m_media * CEM)
            pct_b = _int_round(sobra_b / renda_2m_media * CEM)
            piso_b = Decimal('5')
            max_tirar = int(max(ZERO, pote_b.valor - piso_b))
            delta_int = max(1, min(pct_a, pct_b, max_tirar)) if max_tirar >= 1 else 0
            if delta_int >= 1:
                delta = Decimal(delta_int)
                alteracoes = {
                    pote_a.pk: (pote_a.valor + delta).quantize(CENTAVO),
                    pote_b.pk: (pote_b.valor - delta).quantize(CENTAVO),
                }
                potes_usados_em_rebalance.update({pote_a.pk, pote_b.pk})
                chave = f'{pote_a.pk}:{pote_b.pk}'
                candidatos.append({
                    'id': f'rebalance_pair:{chave}',
                    'type': 'rebalance_pair',
                    'priority': 2,
                    'title': 'Seus potes estão fora da sua rotina',
                    'description': (
                        f"Nos últimos 2 meses, {pote_a.nome} passou {reais(excesso_a)} e "
                        f"{pote_b.nome} sobrou {reais(sobra_b)} em média. Quer recalibrar sem mudar seu total?"
                    ),
                    'cta_label': 'Recalibrar potes',
                    'supports_scope': False,
                    'preview': [
                        {
                            'part_id': str(pote_a.pk),
                            'name': pote_a.nome,
                            'before_pct': dinheiro(pote_a.valor),
                            'after_pct': dinheiro(alteracoes[pote_a.pk]),
                            'before_amount': _valor_estimado(pote_a.valor, renda_2m_media),
                            'after_amount': _valor_estimado(alteracoes[pote_a.pk], renda_2m_media),
                        },
                        {
                            'part_id': str(pote_b.pk),
                            'name': pote_b.nome,
                            'before_pct': dinheiro(pote_b.valor),
                            'after_pct': dinheiro(alteracoes[pote_b.pk]),
                            'before_amount': _valor_estimado(pote_b.valor, renda_2m_media),
                            'after_amount': _valor_estimado(alteracoes[pote_b.pk], renda_2m_media),
                        },
                    ],
                    '_type': 'rebalance_pair',
                    '_target_key': chave,
                    '_metric': excesso_a,
                    '_apply_parts': lambda alt=alteracoes: _partes_para_salvar(partes, alteracoes_pct=alt),
                })

    # ------------------------------------------------------------------
    # Gatilho 3 (P3): Estouro persistente sem par com sobra
    # ------------------------------------------------------------------
    for a_id, excesso_a in sorted(estouros.items(), key=lambda item: -item[1]):
        if a_id in potes_usados_em_rebalance or renda_2m_media <= ZERO:
            continue
        pote_a = por_id[a_id]
        # Doador mais elástico: dispensável com margem, senão maior pote de poupança
        doadores = [
            p for p in partes
            if p.tipo_de_regra == PERCENTUAL and p.pk != a_id and p.valor >= Decimal('10')
        ]
        doadores.sort(key=lambda p: (
            0 if p.referencia == DISPENSAVEL else (1 if _eh_pote_poupanca(p, partes_com_categoria) else 2),
            -p.valor,
        ))
        if not doadores:
            continue
        doador = doadores[0]
        piso = Decimal('8') if doador.referencia == DISPENSAVEL else Decimal('5')
        max_tirar = int(max(ZERO, doador.valor - piso))
        delta_int = min(max(1, _int_round(excesso_a / renda_2m_media * CEM)), max_tirar)
        if delta_int < 1:
            continue
        delta = Decimal(delta_int)
        alteracoes = {
            pote_a.pk: (pote_a.valor + delta).quantize(CENTAVO),
            doador.pk: (doador.valor - delta).quantize(CENTAVO),
        }
        chave = str(pote_a.pk)
        candidatos.append({
            'id': f'persistent_overshoot:{chave}',
            'type': 'persistent_overshoot',
            'priority': 3,
            'title': f'{pote_a.nome} passou do limite por 2 meses',
            'description': (
                f"Nos últimos 2 meses, {pote_a.nome} ficou {reais(excesso_a)} acima do planejado em média. "
                f"Ajustar +{delta_int}% tirando de {doador.nome} deixa o plano realista."
            ),
            'cta_label': 'Ajustar limite do pote',
            'supports_scope': False,
            'preview': [
                {
                    'part_id': str(pote_a.pk),
                    'name': pote_a.nome,
                    'before_pct': dinheiro(pote_a.valor),
                    'after_pct': dinheiro(alteracoes[pote_a.pk]),
                    'before_amount': _valor_estimado(pote_a.valor, renda_2m_media),
                    'after_amount': _valor_estimado(alteracoes[pote_a.pk], renda_2m_media),
                },
                {
                    'part_id': str(doador.pk),
                    'name': doador.nome,
                    'before_pct': dinheiro(doador.valor),
                    'after_pct': dinheiro(alteracoes[doador.pk]),
                    'before_amount': _valor_estimado(doador.valor, renda_2m_media),
                    'after_amount': _valor_estimado(alteracoes[doador.pk], renda_2m_media),
                },
            ],
            '_type': 'persistent_overshoot',
            '_target_key': chave,
            '_metric': excesso_a,
            '_apply_parts': lambda alt=alteracoes: _partes_para_salvar(partes, alteracoes_pct=alt),
        })
        break  # No máximo 1 estouro por rodada

    # ------------------------------------------------------------------
    # Gatilho 4 (P4): Marcos de vida (imediato, não exige 2 meses)
    # ------------------------------------------------------------------
    metas_vinculadas_ids = {p.meta_id for p in partes if p.tipo_de_destino == META and p.meta_id is not None}
    renda_ref = renda_2m_media if renda_2m_media > ZERO else None

    # 4a. Meta vinculada concluída (100% atingida)
    for parte in partes:
        if parte.tipo_de_destino == META and parte.meta is not None and parte.meta_id in metas_prog:
            if metas_prog[parte.meta_id]['remaining'] <= ZERO:
                proxima_meta = next(
                    (
                        m for m in metas
                        if m.pk != parte.meta_id and m.pk not in metas_vinculadas_ids
                        and metas_prog[m.pk]['remaining'] > ZERO and meta_disponivel(m)
                    ),
                    None,
                )
                conta_inv = investments[0] if investments else (savings[0] if savings else None)
                if proxima_meta is not None:
                    override = {parte.pk: {'name': proxima_meta.name, 'destination_type': META, 'goal': proxima_meta}}
                    novo_destino = proxima_meta.name
                elif conta_inv is not None:
                    override = {parte.pk: {'name': 'Investimentos', 'destination_type': CONTA, 'account': conta_inv}}
                    novo_destino = conta_inv.name
                else:
                    override = {parte.pk: {'name': 'Investimentos', 'destination_type': None}}
                    novo_destino = 'Investimentos'
                chave = f'completed:{parte.pk}:{parte.meta_id}'
                candidatos.append({
                    'id': f'goal_milestone:{chave}',
                    'type': 'goal_milestone',
                    'priority': 4,
                    'title': f'Destino {parte.meta.name} concluído',
                    'description': (
                        f"Você atingiu 100% de {parte.meta.name}. "
                        f"Direcione os {parte.valor:.0f}% deste pote para {novo_destino}."
                    ),
                    'cta_label': f'Direcionar para {novo_destino}',
                    'supports_scope': False,
                    'preview': [{
                        'part_id': str(parte.pk),
                        'name': override[parte.pk]['name'],
                        'before_pct': dinheiro(parte.valor),
                        'after_pct': dinheiro(parte.valor),
                        'before_amount': _valor_estimado(parte.valor, renda_ref),
                        'after_amount': _valor_estimado(parte.valor, renda_ref),
                        'before_destination': parte.meta.name,
                        'after_destination': novo_destino,
                    }],
                    '_type': 'goal_milestone',
                    '_target_key': chave,
                    '_metric': Decimal('100.00'),
                    '_apply_parts': lambda ov=override: _partes_para_salvar(partes, alteracoes_destino=ov),
                })
                break

    # 4b. Reserva de emergência atingiu a meta
    pote_reserva = next((p for p in partes if _eh_pote_reserva(p) and _eh_pote_poupanca(p, partes_com_categoria)), None)
    if pote_reserva is not None and custo_vida_3m > ZERO and meses_reserva >= meta_meses_reserva:
        proxima_meta = next(
            (
                m for m in metas
                if m.pk not in metas_vinculadas_ids and metas_prog[m.pk]['remaining'] > ZERO and meta_disponivel(m)
            ),
            None,
        )
        conta_inv = investments[0] if investments else None
        if proxima_meta is not None:
            override = {pote_reserva.pk: {'name': proxima_meta.name, 'destination_type': META, 'goal': proxima_meta}}
            novo_destino = proxima_meta.name
        elif conta_inv is not None:
            override = {pote_reserva.pk: {'name': 'Investimentos', 'destination_type': CONTA, 'account': conta_inv}}
            novo_destino = conta_inv.name
        else:
            override = {pote_reserva.pk: {'name': 'Investimentos', 'destination_type': None}}
            novo_destino = 'Investimentos'
        chave = f'reserve:{pote_reserva.pk}'
        meses_txt = f'{float(meses_reserva):.1f}'.replace('.', ',')
        candidatos.append({
            'id': f'goal_milestone:{chave}',
            'type': 'goal_milestone',
            'priority': 4,
            'title': 'Reserva de emergência concluída',
            'description': (
                f"Sua reserva já cobre {meses_txt} meses de custo de vida. "
                f"Que tal redirecionar os {pote_reserva.valor:.0f}% deste pote para {novo_destino}?"
            ),
            'cta_label': f'Redirecionar para {novo_destino}',
            'supports_scope': False,
            'preview': [{
                'part_id': str(pote_reserva.pk),
                'name': override[pote_reserva.pk]['name'],
                'before_pct': dinheiro(pote_reserva.valor),
                'after_pct': dinheiro(pote_reserva.valor),
                'before_amount': _valor_estimado(pote_reserva.valor, renda_ref),
                'after_amount': _valor_estimado(pote_reserva.valor, renda_ref),
                'before_destination': plano.nome_do_destino(pote_reserva.tipo_de_destino, pote_reserva.conta, pote_reserva.meta) or pote_reserva.nome,
                'after_destination': novo_destino,
            }],
            '_type': 'goal_milestone',
            '_target_key': chave,
            '_metric': meses_reserva.quantize(CENTAVO),
            '_apply_parts': lambda ov=override: _partes_para_salvar(partes, alteracoes_destino=ov),
        })

    # 4c. Nova meta ativa com cofrinho e sem pote vinculado
    meta_sem_pote = next(
        (
            m for m in metas
            if m.pk not in metas_vinculadas_ids
            and metas_prog[m.pk]['remaining'] > ZERO
            and meta_disponivel(m)
            and not any(t in normalizar(m.name) for t in TERMOS_RESERVA)
        ),
        None,
    )
    if meta_sem_pote is not None:
        pote_livre = next(
            (p for p in partes if p.tipo_de_destino is None and _eh_pote_poupanca(p, partes_com_categoria)),
            None,
        )
        mensal_meta = metas_prog[meta_sem_pote.pk]['monthly_suggestion']
        chave = f'new_goal:{meta_sem_pote.pk}'
        if pote_livre is not None:
            override = {pote_livre.pk: {'name': meta_sem_pote.name, 'destination_type': META, 'goal': meta_sem_pote}}
            candidatos.append({
                'id': f'goal_milestone:{chave}',
                'type': 'goal_milestone',
                'priority': 4,
                'title': f'Vincular o destino {meta_sem_pote.name} à Partilha',
                'description': (
                    f"O pote {pote_livre.nome} ({pote_livre.valor:.0f}%) ainda está sem destino. "
                    f"Você pode ligá-lo direto a {meta_sem_pote.name} em 1 clique."
                ),
                'cta_label': 'Vincular destino',
                'supports_scope': False,
                'preview': [{
                    'part_id': str(pote_livre.pk),
                    'name': meta_sem_pote.name[:60],
                    'before_pct': dinheiro(pote_livre.valor),
                    'after_pct': dinheiro(pote_livre.valor),
                    'before_amount': _valor_estimado(pote_livre.valor, renda_ref),
                    'after_amount': _valor_estimado(pote_livre.valor, renda_ref),
                    'before_destination': None,
                    'after_destination': meta_sem_pote.name,
                }],
                '_type': 'goal_milestone',
                '_target_key': chave,
                '_metric': mensal_meta or Decimal('1.00'),
                '_apply_parts': lambda ov=override: _partes_para_salvar(partes, alteracoes_destino=ov),
            })
        elif len(partes) < 5:
            doador = next(
                (
                    p for p in sorted(partes, key=lambda x: (0 if x.referencia == DISPENSAVEL else 1, -x.valor))
                    if p.tipo_de_regra == PERCENTUAL and p.valor >= Decimal('12')
                ),
                None,
            )
            if doador is not None:
                if renda_ref and renda_ref > ZERO and mensal_meta > ZERO:
                    desejado = max(4, min(12, _int_round(mensal_meta / renda_ref * CEM)))
                else:
                    desejado = 6
                delta_int = min(desejado, int(doador.valor - Decimal('8')))
                if delta_int >= 3:
                    delta = Decimal(delta_int)
                    alteracoes = {doador.pk: (doador.valor - delta).quantize(CENTAVO)}
                    novo = {
                        'id': None,
                        'name': meta_sem_pote.name[:60],
                        'rule_type': PERCENTUAL,
                        'value': delta.quantize(CENTAVO),
                        'destination_type': META,
                        'account': None,
                        'goal': meta_sem_pote,
                        'extra_accounts': [],
                        'reference': '',
                    }
                    candidatos.append({
                        'id': f'goal_milestone:{chave}',
                        'type': 'goal_milestone',
                        'priority': 4,
                        'title': f'Criar pote para o destino {meta_sem_pote.name}',
                        'description': (
                            f"Você criou o destino {meta_sem_pote.name}"
                            + (f" ({reais(mensal_meta)}/mês)" if mensal_meta > ZERO else '')
                            + f". Quer separar {delta_int}% todo mês tirando de {doador.nome}?"
                        ),
                        'cta_label': f'Criar pote de {delta_int}%',
                        'supports_scope': False,
                        'preview': [
                            {
                                'part_id': None,
                                'name': meta_sem_pote.name[:60],
                                'before_pct': '0.00',
                                'after_pct': dinheiro(delta),
                                'before_amount': '0.00' if renda_ref else None,
                                'after_amount': _valor_estimado(delta, renda_ref),
                                'before_destination': None,
                                'after_destination': meta_sem_pote.name,
                            },
                            {
                                'part_id': str(doador.pk),
                                'name': doador.nome,
                                'before_pct': dinheiro(doador.valor),
                                'after_pct': dinheiro(alteracoes[doador.pk]),
                                'before_amount': _valor_estimado(doador.valor, renda_ref),
                                'after_amount': _valor_estimado(alteracoes[doador.pk], renda_ref),
                            },
                        ],
                        '_type': 'goal_milestone',
                        '_target_key': chave,
                        '_metric': mensal_meta or Decimal('1.00'),
                        '_apply_parts': lambda alt=alteracoes, np=novo: _partes_para_salvar(
                            partes, alteracoes_pct=alt, nova_parte=np,
                        ),
                    })

    # ------------------------------------------------------------------
    # Gatilho 5 (P5): Sobra crônica em pote de gasto -> capturar para futuro
    # ------------------------------------------------------------------
    receptores = [p for p in partes if p.tipo_de_regra == PERCENTUAL and _eh_pote_poupanca(p, partes_com_categoria)]
    receptores.sort(key=lambda p: (0 if _eh_pote_reserva(p) else 1, p.ordem))
    if receptores and renda_2m_media > ZERO:
        receptor = receptores[0]
        for b_id, sobra_b in sorted(sobras.items(), key=lambda item: -item[1]):
            if b_id in potes_usados_em_rebalance or b_id == receptor.pk:
                continue
            pote_b = por_id[b_id]
            piso_b = Decimal('8')
            max_tirar = int(max(ZERO, pote_b.valor - piso_b))
            delta_int = min(max(2, _int_round((sobra_b / Decimal('2')) / renda_2m_media * CEM)), max_tirar)
            if delta_int < 2:
                continue
            delta = Decimal(delta_int)
            alteracoes = {
                pote_b.pk: (pote_b.valor - delta).quantize(CENTAVO),
                receptor.pk: (receptor.valor + delta).quantize(CENTAVO),
            }
            chave = f'{pote_b.pk}:{receptor.pk}'
            candidatos.append({
                'id': f'chronic_surplus:{chave}',
                'type': 'chronic_surplus',
                'priority': 5,
                'title': f'Sobrou dinheiro em {pote_b.nome} por 2 meses',
                'description': (
                    f"{pote_b.nome} terminou os últimos 2 meses com {reais(sobra_b)} de folga em média. "
                    f"Mover {delta_int}% para {receptor.nome} acelera seus objetivos sem apertar sua rotina."
                ),
                'cta_label': f'Mover {delta_int}% para {receptor.nome}',
                'supports_scope': False,
                'preview': [
                    {
                        'part_id': str(pote_b.pk),
                        'name': pote_b.nome,
                        'before_pct': dinheiro(pote_b.valor),
                        'after_pct': dinheiro(alteracoes[pote_b.pk]),
                        'before_amount': _valor_estimado(pote_b.valor, renda_2m_media),
                        'after_amount': _valor_estimado(alteracoes[pote_b.pk], renda_2m_media),
                    },
                    {
                        'part_id': str(receptor.pk),
                        'name': receptor.nome,
                        'before_pct': dinheiro(receptor.valor),
                        'after_pct': dinheiro(alteracoes[receptor.pk]),
                        'before_amount': _valor_estimado(receptor.valor, renda_2m_media),
                        'after_amount': _valor_estimado(alteracoes[receptor.pk], renda_2m_media),
                    },
                ],
                '_type': 'chronic_surplus',
                '_target_key': chave,
                '_metric': sobra_b,
                '_apply_parts': lambda alt=alteracoes: _partes_para_salvar(partes, alteracoes_pct=alt),
            })
            break

    # ------------------------------------------------------------------
    # Gatilho 6 (P6): Alta estrutural de renda (Save More Tomorrow)
    # ------------------------------------------------------------------
    if (
        len(rendas_2m) == 2
        and renda_prev_media > ZERO
        and renda_2m_media >= renda_prev_media * (Decimal('1') + LIMIAR_VARIACAO_RENDA)
        and receptores
    ):
        alta_pct = ((renda_2m_media - renda_prev_media) / renda_prev_media * CEM).quantize(Decimal('0.1'))
        ganho_reais = (renda_2m_media - renda_prev_media).quantize(CENTAVO)
        pote_ess = next((p for p in partes if p.tipo_de_regra == PERCENTUAL and p.referencia == ESSENCIAL and p.valor >= Decimal('25')), None)
        receptor = receptores[0]
        if pote_ess is not None and pote_ess.pk != receptor.pk:
            # 50% do ganho real vai para o futuro sem reduzir o valor em R$ do pote essencial
            delta_int = max(2, min(10, _int_round((ganho_reais / Decimal('2')) / renda_2m_media * CEM)))
            if pote_ess.valor - Decimal(delta_int) >= Decimal('20'):
                delta = Decimal(delta_int)
                alteracoes = {
                    pote_ess.pk: (pote_ess.valor - delta).quantize(CENTAVO),
                    receptor.pk: (receptor.valor + delta).quantize(CENTAVO),
                }
                chave = f'{meses_2[-1][0]}-{meses_2[-1][1]:02d}'
                candidatos.append({
                    'id': f'income_raise:{chave}',
                    'type': 'income_raise',
                    'priority': 6,
                    'title': 'Sua renda cresceu nos últimos 2 meses',
                    'description': (
                        f"Suas entradas subiram {alta_pct}% (+{reais(ganho_reais)}/mês). "
                        f"Que tal direcionar metade desse ganho (+{delta_int}%) para {receptor.nome} sem perder conforto?"
                    ),
                    'cta_label': f'Aumentar {receptor.nome} em +{delta_int}%',
                    'supports_scope': False,
                    'preview': [
                        {
                            'part_id': str(receptor.pk),
                            'name': receptor.nome,
                            'before_pct': dinheiro(receptor.valor),
                            'after_pct': dinheiro(alteracoes[receptor.pk]),
                            'before_amount': _valor_estimado(receptor.valor, renda_2m_media),
                            'after_amount': _valor_estimado(alteracoes[receptor.pk], renda_2m_media),
                        },
                        {
                            'part_id': str(pote_ess.pk),
                            'name': pote_ess.nome,
                            'before_pct': dinheiro(pote_ess.valor),
                            'after_pct': dinheiro(alteracoes[pote_ess.pk]),
                            'before_amount': _valor_estimado(pote_ess.valor, renda_2m_media),
                            'after_amount': _valor_estimado(alteracoes[pote_ess.pk], renda_2m_media),
                        },
                    ],
                    '_type': 'income_raise',
                    '_target_key': chave,
                    '_metric': alta_pct,
                    '_apply_parts': lambda alt=alteracoes: _partes_para_salvar(partes, alteracoes_pct=alt),
                })

    # Q6: Filtrar dispensadas em cooldown (salvo agravamento >= +50%)
    dispensas = {
        (d.tipo, d.chave_alvo): d
        for d in SugestaoDispensada.objects.filter(gestao=gestao)
    }
    agora = timezone.now()
    ativos = [
        c for c in candidatos
        if not _dispensada_ativa(dispensas.get((c['_type'], c['_target_key'])), c['_metric'], agora)
    ]
    ativos.sort(key=lambda c: c['priority'])

    fresh_start = hoje().day <= 10 or divisao.pendentes(usuario).exists()
    return ativos, fresh_start, gestao, partes


def _publico(item):
    return {k: v for k, v in item.items() if not k.startswith('_')}


def listar_insights(usuario, gestao=None, partes=None):
    """Corpo de `GET /api/salary/insights/` e do bloco `insights` em `month-plan`."""
    ativos, fresh_start, _, _ = _coletar_candidatos(usuario, gestao=gestao, partes=partes)
    visiveis = [_publico(c) for c in ativos[:3]]
    return {
        'fresh_start_hint': fresh_start,
        'count': len(visiveis),
        'top_insight': visiveis[0] if visiveis else None,
        'items': visiveis,
    }


@transaction.atomic
def aplicar_insight(usuario, insight_id, scope='plan_and_current_month'):
    """
    Recomputa os insights server-side, encontra `insight_id` e aplica a mutação
    atomicamente via `plano.salvar_plano` preservando todos os IDs das partes
    (para não apagar `CategoriaNaParte`).
    """
    ativos, _, gestao, _ = _coletar_candidatos(usuario)
    alvo = next((c for c in ativos if c['id'] == insight_id), None)
    if alvo is None:
        raise ValidationError({'insight_id': [SUGESTAO_INDISPONIVEL]})

    novas_partes = alvo['_apply_parts']()
    plano.salvar_plano(usuario, novas_partes)
    logger.info(
        'Insight aplicado usuario=%s tipo=%s scope=%s',
        usuario.pk, alvo['_type'], scope,
    )
    return {
        'applied': True,
        'scope': scope,
        'plan': plano.plano_em_json(usuario),
        'insights': listar_insights(usuario),
    }


@transaction.atomic
def dispensar_insight(usuario, insight_id):
    """
    Grava cooldown de 60 dias para `insight_id` em `SugestaoDispensada`.
    Se o insight estiver ativo agora, registra também a métrica atual para
    reabertura antecipada em caso de agravamento >= +50%.
    """
    gestao = plano.gestao_de(usuario)
    if gestao is None or not gestao.plano_salvo:
        raise ValidationError({'insight_id': [SUGESTAO_INDISPONIVEL]})

    if ':' not in insight_id:
        raise ValidationError({'insight_id': [SUGESTAO_INDISPONIVEL]})
    tipo, chave_alvo = insight_id.split(':', 1)
    if not tipo or not chave_alvo or len(tipo) > 30 or len(chave_alvo) > 120:
        raise ValidationError({'insight_id': [SUGESTAO_INDISPONIVEL]})

    ativos, _, _, _ = _coletar_candidatos(usuario, gestao=gestao)
    alvo = next((c for c in ativos if c['id'] == insight_id), None)
    metrica = alvo['_metric'] if alvo is not None else None

    SugestaoDispensada.objects.update_or_create(
        gestao=gestao,
        tipo=tipo,
        chave_alvo=chave_alvo,
        defaults={'metrica_na_dispensa': metrica},
    )
    logger.info('Insight dispensado usuario=%s tipo=%s', usuario.pk, tipo)
    return {
        'dismissed': True,
        'cooldown_days': COOLDOWN_DIAS,
        'insights': listar_insights(usuario, gestao=gestao),
    }
