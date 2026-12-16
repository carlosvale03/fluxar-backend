"""
Entradas que formam o salário do mês (spec `plano-do-mes-intuitivo`, AD-060).

- Janela: do dia 1 do mês anterior ao último dia do mês planejado (PMES-01).
  Entram as receitas efetivadas e pendentes de qualquer conta do usuário,
  sem os ajustes de saldo, pela `date`.
- Cada receita conta em no máximo um mês (`EntradaDoMes`, PMES-04).
- Sugestão, só enquanto o mês não tem entradas escolhidas e calculada na
  leitura, nunca gravada:
  - Primeira vez (nenhum mês tem entradas): as receitas das categorias de
    salário (SALARIO-14) com `date` no mês ou nos 7 últimos dias do mês
    anterior (PMES-05).
  - Com entradas no mês anterior: para cada uma, a receita da mesma
    categoria e da mesma conta com `date` a até 10 dias da mesma data um
    mês depois, no último dia do mês quando o dia não existe (AD-006); com
    duas candidatas, a de data mais próxima (PMES-06).
  - Nos dois casos, só as receitas ainda não escolhidas em outro mês.
- Total do mês: a soma dos valores atuais das entradas escolhidas
  (PMES-03, PMES-10); sem elas, a das sugeridas (PMES-07); sem as duas, o
  valor esperado (PMES-12); sem ele, nenhum.

Destino de cada entrada (AD-066):

- Nulo é "Dividir entre os potes"; um pote é "Tudo para" ele.
- Sugestão: o destino da entrada da mesma categoria e da mesma conta no mês
  anterior, mesmo quando é "Dividir"; sem ela, o pote dono da conta da
  entrada (primeira conta ou conta a mais); sem nada disso, "Dividir".
- Confirmar grava o destino enviado; a entrada sem destino no pedido fica
  com o que já tinha no mês ou, se é nova no mês, com a sugestão. Enquanto
  o mês não tem entradas escolhidas, vale a sugestão de cada sugerida.
- Estado: `dividida` com divisão ativa; `ja_no_pote` quando o destino é um
  pote e a conta da entrada é uma das contas dele; `a_dividir` nos demais.
"""
import logging
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts.faturas import dia_no_mes, mes_anterior, mes_seguinte
from core.datas import BRASILIA
from core.valores import dinheiro
from reports import regras
from transactions.models import Transaction

from . import plano
from .calculo import contas_do_pote
from .models import DivisaoDoSalario, EntradaDoMes, GestaoDoSalario, PlanoDoMes

logger = logging.getLogger(__name__)

# Origens do total do mês (AD-060)
ENTRADAS = 'entradas'
SUGESTAO = 'sugestao'
INFORMADO = 'informado'

# Dias do fim do mês anterior que a primeira sugestão olha (PMES-05)
DIAS_DO_MES_ANTERIOR = 7
# Distância máxima da mesma data no mês seguinte (PMES-06)
DIAS_DE_TOLERANCIA = 10

MESES = [
    'janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho',
    'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro',
]
JA_CONTA_EM = 'Esta entrada já conta em {mes}.'
FORA_DA_JANELA = 'A entrada não está na janela do mês.'

# Estados do dinheiro de cada entrada (AD-066)
DIVIDIDA = 'dividida'
A_DIVIDIR = 'a_dividir'
JA_NO_POTE = 'ja_no_pote'


def nome_do_mes(ano, mes):
    """O mês por extenso, como "outubro de 2026"."""
    return f'{MESES[mes - 1]} de {ano}'


def janela(ano, mes):
    """`(dia 1 do mês anterior, último dia do mês)` (PMES-01)."""
    anterior, ano_anterior = mes_anterior(mes, ano)
    return dia_no_mes(ano_anterior, anterior, 1), regras.limites_do_mes(ano, mes)[1]


def elegiveis(usuario, ano, mes):
    """As receitas efetivadas e pendentes na janela, sem ajustes de saldo, da mais recente (PMES-01)."""
    inicio, fim = janela(ano, mes)
    return (
        Transaction.objects.filter(
            user=usuario, type='INCOME', status__in=['COMPLETED', 'PENDING'], is_balance_adjustment=False,
            date__gte=inicio, date__lte=fim,
        )
        .select_related('category', 'account')
        .order_by('-date', '-created_at', 'pk')
    )


def _plano(usuario, ano, mes):
    return PlanoDoMes.objects.filter(gestao__user=usuario, ano=ano, mes=mes).first()


def escolhidas(usuario, ano, mes):
    """As receitas escolhidas para o mês, da mais recente (PMES-03)."""
    return list(
        Transaction.objects.filter(
            entrada_do_mes__plano__gestao__user=usuario,
            entrada_do_mes__plano__ano=ano, entrada_do_mes__plano__mes=mes,
        )
        .select_related('category', 'account')
        .order_by('-date', '-created_at', 'pk')
    )


def _usadas_em(usuario, ano, mes):
    """`{id da receita: (ano, mes)}` das receitas escolhidas em outros meses (PMES-04)."""
    return {
        transacao: (a, m)
        for transacao, a, m in EntradaDoMes.objects.filter(plano__gestao__user=usuario)
        .exclude(plano__ano=ano, plano__mes=mes)
        .values_list('transacao_id', 'plano__ano', 'plano__mes')
    }


def _um_mes_depois(data):
    """A mesma data no mês seguinte, no último dia quando o dia não existe (AD-006)."""
    mes, ano = mes_seguinte(data.month, data.year)
    return dia_no_mes(ano, mes, data.day)


def sugeridas(usuario, ano, mes):
    """As receitas sugeridas para o mês, só enquanto ele não tem entradas escolhidas (PMES-05, PMES-06)."""
    if EntradaDoMes.objects.filter(plano__gestao__user=usuario, plano__ano=ano, plano__mes=mes).exists():
        return []
    usadas = _usadas_em(usuario, ano, mes)
    livres = [t for t in elegiveis(usuario, ano, mes) if t.pk not in usadas]
    anterior, ano_anterior = mes_anterior(mes, ano)
    do_mes_anterior = escolhidas(usuario, ano_anterior, anterior)
    if do_mes_anterior:
        lista = []
        for entrada in do_mes_anterior:
            alvo = _um_mes_depois(entrada.date)
            candidatas = [
                t for t in livres
                if t.category_id == entrada.category_id and t.account_id == entrada.account_id
                and abs((t.date - alvo).days) <= DIAS_DE_TOLERANCIA and t not in lista
            ]
            if candidatas:
                lista.append(min(candidatas, key=lambda t: abs((t.date - alvo).days)))
        return sorted(lista, key=lambda t: livres.index(t))
    if usadas:
        # Outro mês já tem entradas, mas não o anterior: nada a sugerir
        return []
    inicio = regras.limites_do_mes(ano, mes)[0] - timedelta(days=DIAS_DO_MES_ANTERIOR)
    salario = plano.categorias_de_salario(usuario)
    return [t for t in livres if t.category_id in salario and t.date >= inicio]


def _recusar_usadas(transacoes, usadas):
    for transacao in transacoes:
        if transacao.pk in usadas:
            raise ValidationError({'transactions': [JA_CONTA_EM.format(mes=nome_do_mes(*usadas[transacao.pk]))]})


def _destinos_do_mes_anterior(usuario, ano, mes):
    """`{(categoria, conta): id do pote | None}` das entradas do mês anterior, a mais recente primeiro (AD-066)."""
    anterior, ano_anterior = mes_anterior(mes, ano)
    destinos = {}
    linhas = (
        EntradaDoMes.objects.filter(plano__gestao__user=usuario, plano__ano=ano_anterior, plano__mes=anterior)
        .order_by('-transacao__date', '-transacao__created_at', 'pk')
        .values_list('transacao__category_id', 'transacao__account_id', 'parte_id')
    )
    for categoria, conta, parte in linhas:
        destinos.setdefault((categoria, conta), parte)
    return destinos


def destinos_sugeridos(usuario, ano, mes, transacoes, partes=None):
    """`{id da receita: pote sugerido | None}` para as `transacoes` no mês (AD-066)."""
    partes = partes if partes is not None else plano.partes_do_plano(usuario)
    por_id = {parte.pk: parte for parte in partes}
    do_mes_anterior = _destinos_do_mes_anterior(usuario, ano, mes)
    resultado = {}
    for transacao in transacoes:
        chave = (transacao.category_id, transacao.account_id)
        if chave in do_mes_anterior:
            resultado[transacao.pk] = por_id.get(do_mes_anterior[chave])
        else:
            resultado[transacao.pk] = plano.dono_da_conta(partes, transacao.account_id)
    return resultado


def destinos_gravados(usuario, ano, mes, partes=None):
    """`{id da receita escolhida: pote | None}` do mês (AD-066)."""
    partes = partes if partes is not None else plano.partes_do_plano(usuario)
    por_id = {parte.pk: parte for parte in partes}
    return {
        transacao: por_id.get(parte)
        for transacao, parte in EntradaDoMes.objects.filter(
            plano__gestao__user=usuario, plano__ano=ano, plano__mes=mes,
        ).values_list('transacao_id', 'parte_id')
    }


def destinos_do_total(usuario, ano, mes, origem, lista, partes=None):
    """`{id da receita: pote | None}` das entradas do total: o gravado nas escolhidas, o sugerido nas sugeridas."""
    if origem == ENTRADAS:
        return destinos_gravados(usuario, ano, mes, partes)
    if origem == SUGESTAO:
        return destinos_sugeridos(usuario, ano, mes, lista, partes)
    return {}


@transaction.atomic
def confirmar(usuario, ano, mes, transacoes, destinos=None):
    """
    Troca a escolha do mês pelas `transacoes`, receitas do usuário já
    validadas (PMES-03). Sem nenhuma, apaga a escolha (Edge Cases). Recusa
    com 400 a receita de outro mês (PMES-04) e a de fora da janela.

    `destinos` é `{id da receita: ParteDoPlano | None}`; a entrada fora dele
    mantém o destino que já tinha no mês ou recebe a sugestão (AD-066).
    """
    inicio, fim = janela(ano, mes)
    for transacao in transacoes:
        if not inicio <= transacao.date <= fim:
            raise ValidationError({'transactions': [FORA_DA_JANELA]})
    gestao, _ = GestaoDoSalario.objects.get_or_create(user=usuario)
    PlanoDoMes.objects.get_or_create(gestao=gestao, ano=ano, mes=mes)
    plano_do_mes = PlanoDoMes.objects.select_for_update().get(gestao=gestao, ano=ano, mes=mes)
    _recusar_usadas(transacoes, _usadas_em(usuario, ano, mes))
    unicas = list({t.pk: t for t in transacoes}.values())
    enviados = {str(chave): parte for chave, parte in (destinos or {}).items()}
    ja_gravados = dict(plano_do_mes.entradas.values_list('transacao_id', 'parte_id'))
    novas = [t for t in unicas if str(t.pk) not in enviados and t.pk not in ja_gravados]
    sugeridos = destinos_sugeridos(usuario, ano, mes, novas) if novas else {}

    def destino_de(t):
        if str(t.pk) in enviados:
            parte = enviados[str(t.pk)]
        elif t.pk in ja_gravados:
            return ja_gravados[t.pk]
        else:
            parte = sugeridos.get(t.pk)
        return parte.pk if parte is not None else None

    plano_do_mes.entradas.all().delete()
    try:
        with transaction.atomic():
            EntradaDoMes.objects.bulk_create(
                [EntradaDoMes(plano=plano_do_mes, transacao=t, parte_id=destino_de(t)) for t in unicas],
            )
    except IntegrityError:
        # Escolhida ao mesmo tempo em outro mês: a unicidade do banco segura (PMES-04)
        _recusar_usadas(transacoes, _usadas_em(usuario, ano, mes))
        raise
    plano_do_mes.entradas_confirmadas_em = timezone.now() if transacoes else None
    plano_do_mes.save(update_fields=['entradas_confirmadas_em'])
    # Só ids e quantidades (AD-019)
    logger.info('Entradas do mês confirmadas usuario=%s mes=%s-%s entradas=%s', usuario.pk, ano, mes, len(transacoes))
    return plano_do_mes


def total(usuario, ano, mes, plano_do_mes=None):
    """
    `(total, origem, entradas)` do mês: as escolhidas, as sugeridas, o valor
    esperado ou `(None, None, [])` (PMES-03, PMES-07, PMES-12).
    """
    lista = escolhidas(usuario, ano, mes)
    if lista:
        return sum((t.amount for t in lista), regras.ZERO), ENTRADAS, lista
    lista = sugeridas(usuario, ano, mes)
    if lista:
        return sum((t.amount for t in lista), regras.ZERO), SUGESTAO, lista
    plano_do_mes = plano_do_mes if plano_do_mes is not None else _plano(usuario, ano, mes)
    if plano_do_mes is not None and plano_do_mes.valor_esperado is not None:
        return plano_do_mes.valor_esperado, INFORMADO, []
    return None, None, []


@transaction.atomic
def trocar_destino(usuario, ano, mes, transacao_id, parte):
    """
    Troca o destino de uma entrada escolhida no mês (AD-066). Devolve falso
    quando a receita não é uma entrada do mês.
    """
    entrada = EntradaDoMes.objects.select_for_update().filter(
        plano__gestao__user=usuario, plano__ano=ano, plano__mes=mes, transacao_id=transacao_id,
    ).first()
    if entrada is None:
        return False
    entrada.parte = parte
    entrada.save(update_fields=['parte'])
    # Só ids (AD-019)
    logger.info('Destino da entrada trocado usuario=%s entrada=%s', usuario.pk, entrada.pk)
    return True


def _pote_em_json(parte):
    return {'id': str(parte.pk), 'name': parte.nome} if parte is not None else None


def estado(transacao, destino, divisao):
    """`dividida`, `ja_no_pote` ou `a_dividir` (AD-066)."""
    if divisao is not None:
        return DIVIDIDA
    if destino is not None and transacao.account_id is not None and str(transacao.account_id) in contas_do_pote(destino):
        return JA_NO_POTE
    return A_DIVIDIR


def entrada_em_json(transacao, destino=None, sugerido=None, divisoes=None):
    """
    Uma receita na lista de entradas e no total do mês (PMES-01, PMES-08).
    `division` é a divisão ativa dela (`{id, date}`), e `can_divide` diz se
    ela pode ser dividida: efetivada e com conta (AD-064). `destination` é o
    pote gravado, `suggested_destination` o sugerido para a entrada ainda não
    confirmada, e `state` usa o gravado ou, sem ele, o sugerido (AD-066).
    """
    if divisoes is not None:
        divisao = divisoes.get(transacao.pk)
    else:
        divisao = DivisaoDoSalario.objects.filter(recebimento_ref=transacao.pk, desfeita_em__isnull=True).first()
    return {
        'id': str(transacao.pk),
        'date': transacao.date.isoformat(),
        'description': transacao.description,
        'account': str(transacao.account_id) if transacao.account_id else None,
        'account_name': transacao.account.name if transacao.account_id else None,
        'category': str(transacao.category_id) if transacao.category_id else None,
        'category_name': transacao.category.name if transacao.category_id else None,
        'amount': dinheiro(transacao.amount),
        'status': transacao.status,
        'division': (
            {'id': str(divisao.pk), 'date': timezone.localtime(divisao.criada_em, BRASILIA).date().isoformat()}
            if divisao else None
        ),
        'can_divide': (
            transacao.status == 'COMPLETED' and transacao.account_id is not None and not transacao.is_balance_adjustment
        ),
        'destination': _pote_em_json(destino),
        'suggested_destination': _pote_em_json(sugerido),
        'state': estado(transacao, destino if destino is not None else sugerido, divisao),
    }


def _divisoes_ativas_por_recebimento(transacoes):
    refs = [t.pk for t in transacoes]
    if not refs:
        return {}
    return {
        d.recebimento_ref: d
        for d in DivisaoDoSalario.objects.filter(recebimento_ref__in=refs, desfeita_em__isnull=True)
    }


def entradas_em_json(usuario, ano, mes, origem, lista, partes=None, destinos=None):
    """As entradas do total do mês com o destino gravado ou, nas sugeridas, o sugerido (AD-066)."""
    destinos = destinos if destinos is not None else destinos_do_total(usuario, ano, mes, origem, lista, partes)
    divisoes = _divisoes_ativas_por_recebimento(lista)
    if origem == ENTRADAS:
        return [entrada_em_json(t, destino=destinos.get(t.pk), divisoes=divisoes) for t in lista]
    return [entrada_em_json(t, sugerido=destinos.get(t.pk), divisoes=divisoes) for t in lista]


def listagem(usuario, ano, mes):
    """
    Cada receita da janela com `selected`, `suggested` e `used_in` (PMES-01,
    PMES-04 a PMES-06); a escolhida traz o destino gravado, e as demais, o
    sugerido (AD-066).
    """
    selecionadas = {t.pk for t in escolhidas(usuario, ano, mes)}
    sugestoes = {t.pk for t in sugeridas(usuario, ano, mes)}
    usadas = _usadas_em(usuario, ano, mes)
    partes = plano.partes_do_plano(usuario)
    lista = list(elegiveis(usuario, ano, mes))
    divisoes = _divisoes_ativas_por_recebimento(lista)
    gravados = destinos_gravados(usuario, ano, mes, partes)
    sugeridos = destinos_sugeridos(usuario, ano, mes, [t for t in lista if t.pk not in selecionadas], partes)
    return [
        {
            **entrada_em_json(t, destino=gravados.get(t.pk), sugerido=sugeridos.get(t.pk), divisoes=divisoes),
            'selected': t.pk in selecionadas,
            'suggested': t.pk in sugestoes,
            'used_in': {'year': usadas[t.pk][0], 'month': usadas[t.pk][1]} if t.pk in usadas else None,
        }
        for t in lista
    ]
