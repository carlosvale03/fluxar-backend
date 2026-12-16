"""
Motor sob demanda e utilitários de recorrências.

Em vez de criar 12 ocorrências futuras antecipadamente, cada série
(`RecurringTransaction`) mantém `next_due_date` e gera uma transação
`PENDING` apenas quando a data se aproxima da janela da frequência
(na rotina diária, ao abrir `/api/recurring/` ou `/reports/action-center/`).
"""
import logging
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Max

from accounts.faturas import dia_no_mes, mes_seguinte
from core.datas import hoje

from .models import RecurringTransaction, Transaction

logger = logging.getLogger(__name__)

ANTECEDENCIA_POR_FREQUENCIA = {
    'DAILY': 0,
    'WEEKLY': 2,
    'MONTHLY': 5,
    'YEARLY': 7,
}
MAX_ANTECEDENCIA = max(ANTECEDENCIA_POR_FREQUENCIA.values())
MAX_GERACOES_POR_SERIE = 12

CENTAVOS = Decimal('0.01')
DOZE = Decimal('12')
CINQUENTA_E_DOIS = Decimal('52')
TRINTA = Decimal('30')


def dias_de_antecedencia(frequency):
    """Dias antes do vencimento em que a próxima transação nasce como PENDING."""
    return ANTECEDENCIA_POR_FREQUENCIA.get(frequency, 5)


def proxima_ocorrencia(start_date, frequency, depois_de):
    """
    Próxima data de ciclo estritamente maior que `depois_de`, ancorada no
    dia/mês de `start_date` via `dia_no_mes` para não derivar em meses curtos.
    """
    if depois_de < start_date:
        return start_date
    if frequency == 'DAILY':
        return depois_de + timedelta(days=1)
    if frequency == 'WEEKLY':
        semanas = ((depois_de - start_date).days // 7) + 1
        return start_date + timedelta(days=semanas * 7)
    if frequency == 'MONTHLY':
        mesmo_mes = dia_no_mes(depois_de.year, depois_de.month, start_date.day)
        if mesmo_mes > depois_de:
            return mesmo_mes
        mes, ano = mes_seguinte(depois_de.month, depois_de.year)
        return dia_no_mes(ano, mes, start_date.day)
    if frequency == 'YEARLY':
        mesmo_ano = dia_no_mes(depois_de.year, start_date.month, start_date.day)
        if mesmo_ano > depois_de:
            return mesmo_ano
        return dia_no_mes(depois_de.year + 1, start_date.month, start_date.day)
    return None


def primeira_ocorrencia_a_partir(start_date, frequency, referencia):
    """Menor data de ciclo >= `referencia`, ancorada em `start_date`."""
    if start_date >= referencia:
        return start_date
    if frequency == 'DAILY':
        return referencia
    if frequency == 'WEEKLY':
        dias = (referencia - start_date).days
        semanas = (dias + 6) // 7
        return start_date + timedelta(days=semanas * 7)
    if frequency == 'MONTHLY':
        candidato = dia_no_mes(referencia.year, referencia.month, start_date.day)
        if candidato < referencia:
            mes, ano = mes_seguinte(referencia.month, referencia.year)
            candidato = dia_no_mes(ano, mes, start_date.day)
        return candidato
    if frequency == 'YEARLY':
        candidato = dia_no_mes(referencia.year, start_date.month, start_date.day)
        if candidato < referencia:
            candidato = dia_no_mes(referencia.year + 1, start_date.month, start_date.day)
        return candidato
    return None


def calcular_proxima_data(start_date, frequency, *, depois_de=None, referencia=None, end_date=None):
    """
    Calcula a próxima data de ocorrência respeitando `depois_de`, avançando até
    `referencia` (quando informado) para evitar flood de datas antigas, e
    respeitando `end_date`.
    """
    candidato = (
        proxima_ocorrencia(start_date, frequency, depois_de)
        if depois_de is not None
        else start_date
    )
    if candidato is None:
        return None
    if referencia is not None and candidato < referencia:
        candidato = primeira_ocorrencia_a_partir(start_date, frequency, referencia)
    if candidato is not None and end_date is not None and candidato > end_date:
        return None
    return candidato


def datas_no_intervalo(rec, inicio, fim):
    """Lista ordenada de datas previstas para `rec` dentro de `[inicio, fim]`."""
    if fim < inicio or rec.start_date > fim or (rec.end_date and rec.end_date < inicio):
        return []
    limite_fim = min(fim, rec.end_date) if rec.end_date else fim
    if limite_fim < inicio:
        return []

    atual = primeira_ocorrencia_a_partir(rec.start_date, rec.frequency, max(inicio, rec.start_date))
    if atual is None:
        return []

    datas = []
    while atual is not None and atual <= limite_fim:
        datas.append(atual)
        atual = proxima_ocorrencia(rec.start_date, rec.frequency, atual)
    return datas


def valor_mensal_equivalente(amount, frequency):
    """Normaliza o valor da série para equivalente mensal com 2 casas decimais."""
    valor = Decimal(amount or 0)
    if frequency == 'YEARLY':
        bruto = valor / DOZE
    elif frequency == 'WEEKLY':
        bruto = (valor * CINQUENTA_E_DOIS) / DOZE
    elif frequency == 'DAILY':
        bruto = valor * TRINTA
    else:
        bruto = valor
    return bruto.quantize(CENTAVOS, rounding=ROUND_HALF_UP)


def _garantir_ocorrencia_da_data(serie, data_alvo, tags_do_usuario):
    """Cria a transação `PENDING` em `data_alvo` se ainda não existir (idempotente)."""
    ja_existe = Transaction.objects.filter(
        user_id=serie.user_id,
        recurring_source=serie,
        date=data_alvo,
    ).exists()
    if ja_existe:
        return None

    nova_tx = Transaction.objects.create(
        user_id=serie.user_id,
        description=serie.description,
        amount=serie.amount,
        type=serie.type,
        account=serie.account,
        credit_card=serie.credit_card,
        category=serie.category,
        date=data_alvo,
        status='PENDING',
        recurring_source=serie,
    )
    if tags_do_usuario:
        nova_tx.tags.set(tags_do_usuario)
    return nova_tx


def gerar_proxima_ocorrencia_agora(serie):
    """
    Materializa imediatamente `serie.next_due_date` (usado pela action
    `generate-now`) e avança `last_processed` e `next_due_date`.
    """
    with transaction.atomic():
        travada = (
            RecurringTransaction.objects.select_for_update(of=('self',))
            .select_related('account', 'credit_card', 'category')
            .prefetch_related('tags')
            .get(pk=serie.pk)
        )
        data_alvo = travada.next_due_date
        tags_do_usuario = [t for t in travada.tags.all() if t.user_id == travada.user_id]
        nova_tx = _garantir_ocorrencia_da_data(travada, data_alvo, tags_do_usuario)
        if nova_tx is None:
            nova_tx = Transaction.objects.filter(
                user_id=travada.user_id,
                recurring_source=travada,
                date=data_alvo,
            ).first()

        travada.last_processed = data_alvo
        proxima = calcular_proxima_data(
            travada.start_date,
            travada.frequency,
            depois_de=data_alvo,
            end_date=travada.end_date,
        )
        travada.next_due_date = proxima
        if proxima is None and travada.end_date is not None:
            travada.is_active = False
        travada.save(update_fields=['last_processed', 'next_due_date', 'is_active', 'updated_at'])
        return travada, nova_tx


def cancelar_pendente_da_serie(serie, transaction_id=None, data_hoje=None):
    """
    Remove uma ocorrência `PENDING` da série, recalcula `last_processed` e
    ajusta `next_due_date`:
    - Se a data cancelada estiver além da janela automática, restaura `next_due_date`
      para ela (revertendo uma antecipação).
    - Se já estiver dentro da janela automática, avança `next_due_date` para o
      próximo ciclo para não recriar imediatamente na rotina.
    """
    with transaction.atomic():
        travada = RecurringTransaction.objects.select_for_update(of=('self',)).get(pk=serie.pk)
        qs = Transaction.objects.filter(
            user_id=travada.user_id,
            recurring_source=travada,
            status='PENDING',
        )
        if transaction_id:
            try:
                tx = qs.filter(pk=transaction_id).first()
            except (ValueError, TypeError):
                tx = None
        else:
            tx = qs.order_by('-date', '-created_at').first()

        if tx is None:
            return None

        data_cancelada = tx.date
        tx.delete()

        ultima_restante = Transaction.objects.filter(
            user_id=travada.user_id,
            recurring_source=travada,
        ).aggregate(Max('date'))['date__max']
        travada.last_processed = ultima_restante

        data_ref = data_hoje or hoje()
        limite_janela = data_ref + timedelta(days=dias_de_antecedencia(travada.frequency))
        if travada.is_active:
            if data_cancelada > limite_janela:
                if travada.next_due_date is None or data_cancelada < travada.next_due_date:
                    travada.next_due_date = data_cancelada
            else:
                if travada.next_due_date is None or travada.next_due_date <= data_cancelada:
                    travada.next_due_date = calcular_proxima_data(
                        travada.start_date,
                        travada.frequency,
                        depois_de=data_cancelada,
                        end_date=travada.end_date,
                    )

        travada.save(update_fields=['last_processed', 'next_due_date', 'updated_at'])
        return travada, data_cancelada


def _materializar_serie(serie_id, data_hoje):
    """Processa uma única série sob trava de linha. Retorna quantas transações nasceram."""
    with transaction.atomic():
        serie = (
            RecurringTransaction.objects.select_for_update(of=('self',), skip_locked=True)
            .select_related('account', 'credit_card', 'category')
            .prefetch_related('tags')
            .filter(pk=serie_id)
            .first()
        )
        if serie is None or not serie.is_active or serie.next_due_date is None:
            return 0

        if serie.account_id and not serie.account.is_active:
            serie.is_active = False
            serie.next_due_date = None
            serie.save(update_fields=['is_active', 'next_due_date', 'updated_at'])
            return 0

        if serie.type not in ('INCOME', 'EXPENSE'):
            return 0

        limite = data_hoje + timedelta(days=dias_de_antecedencia(serie.frequency))
        if serie.next_due_date > limite:
            return 0

        tags_do_usuario = [t for t in serie.tags.all() if t.user_id == serie.user_id]
        geradas = 0
        iteracoes = 0

        while (
            serie.next_due_date is not None
            and serie.next_due_date <= limite
            and iteracoes < MAX_GERACOES_POR_SERIE
        ):
            iteracoes += 1
            data_alvo = serie.next_due_date
            if serie.end_date is not None and data_alvo > serie.end_date:
                serie.is_active = False
                serie.next_due_date = None
                break

            criada = _garantir_ocorrencia_da_data(serie, data_alvo, tags_do_usuario)
            if criada is not None:
                geradas += 1

            serie.last_processed = data_alvo
            proxima = calcular_proxima_data(
                serie.start_date,
                serie.frequency,
                depois_de=data_alvo,
                end_date=serie.end_date,
            )
            serie.next_due_date = proxima
            if proxima is None and serie.end_date is not None:
                serie.is_active = False
                break

        serie.save(update_fields=['last_processed', 'next_due_date', 'is_active', 'updated_at'])
        return geradas


def materializar_recorrencias(usuario=None, data_hoje=None):
    """
    Gera ocorrências `PENDING` das séries ativas cuja `next_due_date` entrou
    na janela de antecedência de sua frequência.

    Retorna `(geradas, falhas)`. Uma falha em uma série não interrompe as demais.
    """
    data_ref = data_hoje or hoje()
    limite_max = data_ref + timedelta(days=MAX_ANTECEDENCIA)
    qs = RecurringTransaction.objects.filter(
        is_active=True,
        next_due_date__isnull=False,
        next_due_date__lte=limite_max,
    )
    if usuario is not None:
        qs = qs.filter(user=usuario)

    serie_ids = list(qs.values_list('pk', flat=True))
    geradas = 0
    falhas = 0

    for serie_id in serie_ids:
        try:
            geradas += _materializar_serie(serie_id, data_ref)
        except Exception as erro:
            falhas += 1
            logger.error(
                'Erro ao materializar serie recorrente id=%s (%s).',
                serie_id,
                type(erro).__name__,
            )

    return geradas, falhas
