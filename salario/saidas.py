"""
Saídas desde o salário (SALARIO-64 a SALARIO-69, SALARIO-75, AD-057, AD-065).

- `elegiveis`: as saídas efetivadas da conta do recebimento (despesas,
  transferências, aportes em metas, que são transferências, e pagamentos de
  fatura) com data entre a do recebimento e o fim da janela, no calendário
  de Brasília, e as compras no cartão pagas pela conta do recebimento com
  data de pagamento nesse intervalo, uma linha por parcela, menos as geradas por
  divisões do salário, os ajustes de saldo e as já descontadas numa divisão
  ativa (SALARIO-64). O pagamento de fatura não cria transação: as compras
  pagas ficam `COMPLETED`, na conta que pagou e com `payment_date`; o
  estorno as devolve a pendentes, na conta do cartão e sem data de
  pagamento, e elas saem da lista.
- `fim_da_janela`: a véspera do próximo salário na mesma conta ou hoje, o
  que vier antes (SALARIO-75). O próximo salário é a primeira receita
  efetivada da conta, numa categoria de salário e sem ser ajuste de saldo
  (as mesmas regras que põem um recebimento na lista dos salários a
  dividir), com data posterior à do recebimento. Um salário no mesmo dia
  não fecha a janela: os dois listam as mesmas saídas, e a descontada num
  deles sai da lista do outro. Um salário ainda pendente também não fecha.
- `sugestoes`: a parte sugerida para cada saída (SALARIO-65, AD-065).
  Despesa e compra no cartão: a parte da categoria principal (a mãe, quando
  existe) no mapa de categorias (AD-061); sem parte no mapa, a primeira
  parte cuja referência é a classe efetiva da categoria (as classes padrão
  Essencial e Dispensável, AD-052); o destino da compra é o nome do cartão.
  Transferência: a primeira parte
  com destino na meta do aporte ligado a ela ou o pote dono da conta da
  perna de entrada, como primeira conta ou conta a mais (AD-066). Nos demais casos, nenhuma. A revisão passa só as partes com valor
  calculado maior que zero, para a sugestão nunca apontar para uma parte
  zerada.
- `escolhidas`: confere o `outflows` da requisição, `{id da saída: id da
  parte | null | [{"part": id da parte, "amount": "400.00"}]}`, e devolve as
  saídas descontadas com quanto sai de cada parte. O id da parte desconta a
  saída inteira; a lista a reparte entre as partes, com a soma até o valor
  dela, e o que não for repartido não é descontado (AD-065). Uma saída fora
  da lista, uma parte fora do plano, uma parte repetida, um valor que não é
  maior que zero ou uma soma acima do valor da saída recebem 400 no campo
  `outflows` (SALARIO-69).
- `depois_das_transferencias`: numa transferência para outra conta do
  usuário que não é aporte em meta, as saídas dessa conta da data da
  transferência até o fim da janela, pelas mesmas regras de `elegiveis`, só
  como ajuda para repartir (AD-065).
"""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db.models import Case, DateField, Exists, F, OuterRef, Q, When
from rest_framework.exceptions import ValidationError

from core.datas import hoje
from core.valores import dinheiro
from goals.models import GoalDeposit
from transactions.classes import mapa_de_classes
from transactions.models import Transaction

from . import planejamento, plano
from .calculo import contas_do_pote
from .models import META, SaidaDescontada
from .referencias import referencia_da_classe

TIPOS_DE_SAIDA = ('EXPENSE', 'TRANSFER_OUT', 'INVOICE_PAYMENT')
COMPRA_NO_CARTAO = 'CREDIT_CARD'
TIPOS_COM_CLASSE = ('EXPENSE', COMPRA_NO_CARTAO)
SAIDA_NAO_ENCONTRADA = 'Saída não encontrada.'
PARTE_NAO_ENCONTRADA = 'Parte não encontrada.'
VALOR_DA_PARTILHA = 'Informe um valor maior que zero em cada pote.'
SOMA_ACIMA_DA_SAIDA = 'A soma das partes passa do valor da saída.'
PARTE_REPETIDA = 'Escolha cada pote uma vez só em cada saída.'
ZERO = Decimal('0.00')
CENTAVO = Decimal('0.01')
# Quantas saídas da conta de destino a ajuda da transferência mostra (AD-065)
SAIDAS_DEPOIS_DA_TRANSFERENCIA = 10


def fim_da_janela(usuario, recebimento):
    """O último dia das saídas do recebimento: hoje ou a véspera do próximo salário na mesma conta (SALARIO-75)."""
    proximo = (
        Transaction.objects.filter(
            user=usuario, type='INCOME', status='COMPLETED', account_id=recebimento.account_id,
            is_balance_adjustment=False, category_id__in=plano.categorias_de_salario(usuario),
            date__gt=recebimento.date,
        )
        .order_by('date')
        .values_list('date', flat=True)
        .first()
    )
    fim = hoje()
    if proximo is not None:
        fim = min(fim, proximo - timedelta(days=1))
    return fim


def _saidas_da_conta(usuario, conta_id, inicio, fim):
    """As saídas efetivadas da conta, de `inicio` a `fim`, que podem ser descontadas (SALARIO-64)."""
    descontada = SaidaDescontada.objects.filter(transacao_ref=OuterRef('pk'), ativa=True)
    return (
        Transaction.objects.filter(
            Q(type__in=TIPOS_DE_SAIDA, date__gte=inicio, date__lte=fim)
            | Q(type=COMPRA_NO_CARTAO, payment_date__gte=inicio, payment_date__lte=fim),
            user=usuario, account_id=conta_id, status='COMPLETED',
            divisao_do_salario__isnull=True, is_balance_adjustment=False,
        )
        .exclude(Exists(descontada))
        .annotate(data_da_saida=Case(
            When(type=COMPRA_NO_CARTAO, then=F('payment_date')), default=F('date'), output_field=DateField(),
        ))
        .select_related('category', 'credit_card')
        .order_by('data_da_saida', 'created_at', 'pk')
    )


def elegiveis(usuario, recebimento, fim=None):
    """As saídas que podem ser descontadas na divisão do recebimento (SALARIO-64), da mais antiga para a mais recente."""
    fim = fim if fim is not None else fim_da_janela(usuario, recebimento)
    return _saidas_da_conta(usuario, recebimento.account_id, recebimento.date, fim)


def data_da_saida(saida):
    """A data da saída: a do pagamento para a compra no cartão paga, a da transação nos demais casos."""
    if saida.type == COMPRA_NO_CARTAO and saida.payment_date is not None:
        return saida.payment_date
    return saida.date


def _destinos_das_transferencias(usuario, saidas):
    """
    `({id da saída: (id da conta, nome)}, {id da saída: (id da meta, nome)})`:
    a conta da perna de entrada de cada transferência e a meta do aporte
    ligado a ela, pelas pernas ou, nos registros antigos, pelo `transfer_id`.
    """
    transferencias = [s for s in saidas if s.type == 'TRANSFER_OUT' and s.transfer_id is not None]
    if not transferencias:
        return {}, {}
    por_transfer_id = {s.transfer_id: s.pk for s in transferencias}
    contas = {}
    entradas = Transaction.objects.filter(
        user=usuario, type='TRANSFER_IN', transfer_id__in=list(por_transfer_id),
    ).select_related('account')
    for entrada in entradas:
        if entrada.account_id is not None:
            contas[por_transfer_id[entrada.transfer_id]] = (entrada.account_id, entrada.account.name)
    metas = {}
    ids = [s.pk for s in transferencias]
    aportes = GoalDeposit.objects.filter(
        Q(transacao_saida_id__in=ids) | Q(transaction_id__in=list(por_transfer_id)),
        goal__user=usuario, type='DEPOSIT',
    ).select_related('goal')
    for aporte in aportes:
        saida = aporte.transacao_saida_id if aporte.transacao_saida_id in ids else por_transfer_id.get(aporte.transaction_id)
        if saida is not None:
            metas[saida] = (aporte.goal_id, aporte.goal.name)
    return contas, metas


def _primeira(partes, condicao):
    return next((parte for parte in partes if condicao(parte)), None)


def _parte_do_mapa(saida, mapa, partes):
    """A parte da categoria principal da saída no mapa (AD-061), se ela está entre `partes`."""
    if saida.category_id is None:
        return None
    parte_id = mapa.get(saida.category.parent_id or saida.category_id)
    if parte_id in (None, planejamento.FORA):
        return None
    return _primeira(partes, lambda p: p.pk == parte_id)


def sugestoes(usuario, saidas, partes, destinos=None):
    """
    `{id da saída: (parte sugerida | None, nome do destino | None, tipo_destino | None)}`
    (SALARIO-65, AD-065). `tipo_destino` é `'GOAL'`, `'ACCOUNT'` ou `None`.
    """
    contas, metas = destinos if destinos is not None else _destinos_das_transferencias(usuario, saidas)
    com_classe = any(s.type in TIPOS_COM_CLASSE for s in saidas)
    classes = mapa_de_classes(usuario) if com_classe else {}
    mapa = planejamento.mapa(usuario) if com_classe else {}
    resultado = {}
    for saida in saidas:
        sugerida = destino = tipo_destino = None
        if saida.type in TIPOS_COM_CLASSE:
            sugerida = _parte_do_mapa(saida, mapa, partes)
            referencia = referencia_da_classe(classes.get(saida.category_id))
            if sugerida is None and referencia:
                sugerida = _primeira(partes, lambda p: p.referencia == referencia)
            if saida.credit_card_id is not None:
                destino = saida.credit_card.name
        elif saida.type == 'TRANSFER_OUT':
            meta = metas.get(saida.pk)
            conta = contas.get(saida.pk)
            if meta is not None:
                destino = meta[1]
                tipo_destino = 'GOAL'
                sugerida = _primeira(partes, lambda p: p.tipo_de_destino == META and p.meta_id == meta[0])
            elif conta is not None:
                destino = conta[1]
                tipo_destino = 'ACCOUNT'
            if sugerida is None and conta is not None:
                # O pote dono da conta que recebeu, pela primeira conta ou por uma a mais (AD-066)
                sugerida = _primeira(partes, lambda p: str(conta[0]) in contas_do_pote(p))
        elif saida.credit_card_id is not None:
            destino = saida.credit_card.name
        resultado[saida.pk] = (sugerida, destino, tipo_destino)
    return resultado


def depois_das_transferencias(usuario, recebimento, saidas, destinos=None, fim=None):
    """
    `{id da saída: {account_name, outflows}}` das transferências para outra
    conta do usuário que não são aporte em meta: as primeiras
    `SAIDAS_DEPOIS_DA_TRANSFERENCIA` saídas da conta de destino, da data da
    transferência até o fim da janela do recebimento, só como ajuda (AD-065).
    """
    contas, metas = destinos if destinos is not None else _destinos_das_transferencias(usuario, saidas)
    alvos = [s for s in saidas if s.pk in contas and s.pk not in metas]
    if not alvos:
        return {}
    fim = fim if fim is not None else fim_da_janela(usuario, recebimento)
    contas_alvo = {contas[s.pk][0] for s in alvos}
    inicio_min = min(s.date for s in alvos)
    descontada = SaidaDescontada.objects.filter(transacao_ref=OuterRef('pk'), ativa=True)
    todas_depois = (
        Transaction.objects.filter(
            Q(type__in=TIPOS_DE_SAIDA, date__gte=inicio_min, date__lte=fim)
            | Q(type=COMPRA_NO_CARTAO, payment_date__gte=inicio_min, payment_date__lte=fim),
            user=usuario, account_id__in=contas_alvo, status='COMPLETED',
            divisao_do_salario__isnull=True, is_balance_adjustment=False,
        )
        .exclude(Exists(descontada))
        .annotate(data_da_saida=Case(
            When(type=COMPRA_NO_CARTAO, then=F('payment_date')), default=F('date'), output_field=DateField(),
        ))
        .select_related('category')
        .order_by('data_da_saida', 'created_at', 'pk')
    )
    por_conta = {}
    for outra in todas_depois:
        por_conta.setdefault(outra.account_id, []).append(outra)
    resultado = {}
    for saida in alvos:
        conta_id, nome = contas[saida.pk]
        depois = [
            outra for outra in por_conta.get(conta_id, ()) if outra.data_da_saida >= saida.date
        ][:SAIDAS_DEPOIS_DA_TRANSFERENCIA]
        resultado[saida.pk] = {
            'account_name': nome,
            'outflows': [
                {
                    'date': data_da_saida(outra).isoformat(),
                    'description': outra.description,
                    'amount': dinheiro(outra.amount),
                    'category_name': outra.category.name if outra.category_id else None,
                }
                for outra in depois
            ],
        }
    return resultado


def _recusar(mensagem):
    raise ValidationError({'outflows': [mensagem]})


def _valor_da_partilha(bruto):
    """O valor de uma partilha: um número com até dois decimais e maior que zero; senão, 400 (AD-065)."""
    if isinstance(bruto, bool) or not isinstance(bruto, (str, int, float, Decimal)):
        _recusar(VALOR_DA_PARTILHA)
    try:
        valor = Decimal(str(bruto))
    except (InvalidOperation, ValueError):
        _recusar(VALOR_DA_PARTILHA)
    if not valor.is_finite() or valor <= 0 or valor != valor.quantize(CENTAVO):
        _recusar(VALOR_DA_PARTILHA)
    return valor.quantize(CENTAVO)


def _partilhas_do_pedido(saida, escolha, partes_por_id):
    """
    `[(parte, valor)]` de uma saída: o id da parte desconta a saída inteira e
    a lista a reparte (AD-065). `None`, texto vazio e lista vazia não
    descontam.
    """
    if escolha in (None, '', []):
        return []
    if not isinstance(escolha, list):
        valido = isinstance(escolha, (str, int)) and not isinstance(escolha, bool)
        parte = partes_por_id.get(str(escolha)) if valido else None
        if parte is None:
            _recusar(PARTE_NAO_ENCONTRADA)
        return [(parte, saida.amount)]
    partilhas, vistas = [], set()
    for linha in escolha:
        parte = partes_por_id.get(str(linha.get('part'))) if isinstance(linha, dict) else None
        if parte is None:
            _recusar(PARTE_NAO_ENCONTRADA)
        if parte.pk in vistas:
            _recusar(PARTE_REPETIDA)
        vistas.add(parte.pk)
        partilhas.append((parte, _valor_da_partilha(linha.get('amount'))))
    if sum((valor for _, valor in partilhas), ZERO) > saida.amount:
        _recusar(SOMA_ACIMA_DA_SAIDA)
    return partilhas


def escolhidas(saidas, partes, pedido):
    """
    Confere `pedido` (`{id da saída: id da parte | None | [{part, amount}]}`)
    e devolve `[(saida, [(parte, valor)])]` das saídas descontadas, na ordem
    de `saidas` (SALARIO-66, SALARIO-69, AD-065). As saídas fora do pedido,
    com `None` ou com a lista vazia não são descontadas.
    """
    pedido = {str(chave): valor for chave, valor in (pedido or {}).items()}
    por_id = {str(saida.pk): saida for saida in saidas}
    if set(pedido) - set(por_id):
        _recusar(SAIDA_NAO_ENCONTRADA)
    partes_por_id = {str(parte.pk): parte for parte in partes}
    resultado = []
    for saida in saidas:
        partilhas = _partilhas_do_pedido(saida, pedido.get(str(saida.pk)), partes_por_id)
        if partilhas:
            resultado.append((saida, partilhas))
    return resultado


def partes_apontadas(pedido):
    """Os ids, como texto, das partes que o pedido aponta, na saída inteira ou repartida."""
    ids = set()
    for escolha in (pedido or {}).values():
        if isinstance(escolha, list):
            ids |= {str(linha.get('part')) for linha in escolha if isinstance(linha, dict)}
        elif escolha not in (None, ''):
            ids.add(str(escolha))
    return ids


def repartida(pedido, saida):
    """Se o pedido reparte a saída numa lista (AD-065)."""
    return isinstance((pedido or {}).get(str(saida.pk)), list)


def gastos_por_parte(descontadas):
    """`{id da parte: soma do que as saídas descontadas tiram dela}` (AD-065)."""
    gastos = {}
    for _, partilhas in descontadas:
        for parte, valor in partilhas:
            gastos[str(parte.pk)] = gastos.get(str(parte.pk), ZERO) + valor
    return gastos


def saida_em_json(saida, sugerida, destino, tipo_destino=None, partilhas=(), repartida=False, depois=None):
    """
    Uma saída na revisão (SALARIO-64, SALARIO-65, SALARIO-71, AD-065):
    `part_id` é a parte da saída descontada inteira, `split` a repartição do
    pedido e `after_transfer` a ajuda da transferência para outra conta.
    """
    inteira = partilhas[0][0] if partilhas and not repartida else None
    return {
        'id': str(saida.pk),
        'date': data_da_saida(saida).isoformat(),
        'description': saida.description,
        'amount': dinheiro(saida.amount),
        'type': saida.type,
        'destination_name': destino,
        'destination_kind': tipo_destino,
        'category_name': saida.category.name if saida.category_id else None,
        'suggested_part_id': str(sugerida.pk) if sugerida is not None else None,
        'part_id': str(inteira.pk) if inteira is not None else None,
        'split': [
            {'part_id': str(parte.pk), 'amount': dinheiro(valor)} for parte, valor in partilhas
        ] if repartida else [],
        'after_transfer': depois,
    }
