"""
Recebimentos a dividir, revisão e geração da divisão (SALARIO-24, SALARIO-29
a SALARIO-43).

A geração (AD-026, AD-053) corre num `atomic`, com a linha do recebimento
travada: um segundo pedido para o mesmo recebimento espera o primeiro e, ao
seguir, encontra a divisão gravada (SALARIO-39). A repetição da mesma chave
devolve a divisão já gravada, sem gerar de novo (SALARIO-37, AD-007), e a
resposta é remontada do registro; a chave de uma divisão desfeita recebe
409 (SALARIO-79). As transferências saem por
`TransactionService.create_transfer` e os aportes por `GoalService.aportar`,
que soma o aporte só na meta escolhida (SALARIO-33, AD-028). Qualquer erro
desfaz o lote inteiro (SALARIO-36).

As saídas da conta do salário desde o recebimento (`saidas`, AD-057) entram
na revisão e são descontadas das partes escolhidas; cada transação leva o
que a parte ainda transfere, e as saídas descontadas ficam registradas na
divisão até ela ser desfeita (SALARIO-64 a SALARIO-70, SALARIO-72). Cada
saída pode sair inteira de uma parte ou ser repartida entre várias, e cada
parte desconta o valor da partilha dela (AD-065). Quando
as saídas cobrem todas as partes, a divisão é gravada sem transações
(SALARIO-73), e o corpo da divisão conta as saídas descontadas que mudaram
depois da geração (SALARIO-77).

A geração confere que a divisão é a revisada: o total enviado pela revisão
e as partes apontadas pelos ajustes e pelas saídas precisam bater com o
plano de agora (SALARIO-74).

O destino da entrada do mês decide as partes (AD-066):

- "Dividir" (sem destino, ou receita que não é entrada de um mês): todas as
  partes do plano; a parte do pote que tem a conta da entrada não gera
  transferência, porque o dinheiro já está nele.
- "Tudo para" um pote, numa conta que não é dele: um item só, desse pote,
  com o valor inteiro da entrada, menos as saídas descontadas, transferido
  para a primeira conta do pote (ou aportado na meta dele).
- "Tudo para" um pote, numa conta dele: nada a dividir; a revisão e a
  geração recebem 400 no campo `receipt`.

Para qual conta do pote (AD-068): o que o pote transfere, já sem as saídas,
completa primeiro as contas a mais, na ordem, até o que cabe em cada uma no
mês da entrada (o previsto das categorias dela menos o que já chegou nela);
o resto vai para a primeira conta. Cada conta que recebe vira um item da
divisão; o da primeira conta leva as saídas descontadas e os ajustes, que
continuam por pote. O pote que tem a conta da entrada continua sem
transferência: o dinheiro já está nele.
"""
import copy
import logging
from datetime import datetime, time, timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Prefetch
from django.http import Http404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError

from accounts.faturas import mes_anterior
from accounts.saldo import travar
from core.datas import BRASILIA, hoje
from core.fields import RECEBIMENTO_NAO_ENCONTRADO
from core.valores import dinheiro
from goals.models import Goal, GoalDeposit
from goals.services import GoalService
from reports.regras import limites_do_mes, mes_atual
from transactions.models import Transaction
from transactions.services import TransactionService

from . import entradas, planejamento, plano, saidas
from .calculo import ZERO, AjustesAcimaDoRecebido, contas_do_pote, dividir
from .models import (
    CONTA, FIXO, META, DivisaoDoSalario, EntradaDoMes, ItemDaDivisao, PartilhaDaSaida, PlanoDoMes, SaidaDescontada,
)
from .serializers import conta_disponivel, meta_disponivel
from .signals import ignorar_desfazer_automatico

logger = logging.getLogger(__name__)

JA_DIVIDIDO = 'Este salário já foi dividido.'
AJUSTES_ACIMA_DO_RECEBIDO = 'Os valores passam do salário recebido.'
AJUSTE_DE_OUTRA_PARTE = 'Ajuste de uma parte que não está no plano.'
DESTINO_FALTANDO = 'Escolha o destino de todas as partes.'
DESTINO_NAO_DISPONIVEL = 'O destino da parte {nome} não está mais disponível.'
NADA_A_GERAR = 'Nenhuma parte do plano gera transação.'
CHAVE_COM_OUTRO_SALARIO = 'Este identificador de divisão já foi usado com outro salário.'
DIVISAO_MUDOU = 'A divisão mudou desde a revisão. Confira de novo antes de gerar.'
DIVISAO_DESFEITA = 'Esta divisão foi desfeita. Abra a revisão de novo para dividir.'
DESCRICAO = 'Divisão do salário: {nome}'
JA_NO_POTE = 'Esta entrada já está numa conta do pote.'
# Prazo para desfazer, em dias depois da data da geração (SALARIO-49)
PRAZO_PARA_DESFAZER = 7


class DivisaoDesfeita(APIException):
    """A chave da tentativa é de uma divisão já desfeita (SALARIO-79): 409, sem devolver a divisão."""
    status_code = status.HTTP_409_CONFLICT
    default_detail = DIVISAO_DESFEITA
    default_code = 'division_undone'


class PlanoDesatualizado(APIException):
    """O plano foi alterado entre a revisão e a geração: 409."""
    status_code = status.HTTP_409_CONFLICT
    default_detail = DIVISAO_MUDOU
    default_code = 'plan_changed'


def recebimento_valido(usuario, transacao, categorias=None):
    """
    Receita efetivada, com conta, que não é ajuste de saldo e que está numa
    categoria de salário do usuário ou foi escolhida como entrada de um mês
    (SALARIO-40, AD-064). A importada também vale (SALARIO-24).
    """
    if categorias is None:
        categorias = plano.categorias_de_salario(usuario)
    return (
        transacao is not None and transacao.user_id == usuario.pk and transacao.type == 'INCOME'
        and transacao.status == 'COMPLETED' and transacao.account_id is not None
        and not transacao.is_balance_adjustment
        and (transacao.category_id in categorias or EntradaDoMes.objects.filter(transacao_id=transacao.pk).exists())
    )


def conferir_recebimento(usuario, transacao):
    """Levanta 400 no campo `receipt` se a transação não é um salário recebido (SALARIO-40)."""
    if not recebimento_valido(usuario, transacao):
        raise ValidationError({'receipt': [RECEBIMENTO_NAO_ENCONTRADO]})


def divisao_ativa(recebimento_id):
    return DivisaoDoSalario.objects.filter(recebimento_ref=recebimento_id, desfeita_em__isnull=True)


def conferir_nao_dividido(recebimento_id):
    """Levanta 400 se o recebimento já tem uma divisão ativa (SALARIO-38)."""
    if divisao_ativa(recebimento_id).exists():
        raise ValidationError({'detail': JA_DIVIDIDO})


def pendentes(usuario):
    """
    Os salários efetivados do mês atual e do anterior, no calendário de
    Brasília, sem divisão ativa, do mais recente para o mais antigo
    (SALARIO-24).
    """
    ano, mes = mes_atual()
    mes_ant, ano_ant = mes_anterior(mes, ano)
    inicio, _ = limites_do_mes(ano_ant, mes_ant)
    _, fim = limites_do_mes(ano, mes)
    dividido = DivisaoDoSalario.objects.filter(recebimento_ref=OuterRef('pk'), desfeita_em__isnull=True)
    return (
        Transaction.objects.filter(
            user=usuario, type='INCOME', status='COMPLETED', account__isnull=False,
            is_balance_adjustment=False, category_id__in=plano.categorias_de_salario(usuario),
            date__gte=inicio, date__lte=fim,
        )
        .exclude(Exists(dividido))
        .select_related('account', 'category')
        .order_by('-date', '-created_at')
    )


def recebimento_em_json(transacao):
    return {
        'id': str(transacao.pk),
        'description': transacao.description,
        'amount': dinheiro(transacao.amount),
        'date': transacao.date.isoformat(),
        'account': str(transacao.account_id),
        'account_name': transacao.account.name,
        'category': str(transacao.category_id) if transacao.category_id else None,
        'category_name': transacao.category.name if transacao.category_id else None,
        'imported': transacao.import_batch is not None,
    }


def calcular(usuario, recebimento, ajustes=None, partes=None, gastos=None):
    """
    A divisão do recebimento pelo plano salvo, com os ajustes da revisão
    (SALARIO-26 a SALARIO-30) e as saídas descontadas de cada parte
    (`gastos`, SALARIO-66). Ajuste de uma parte fora do plano ou acima do
    recebido recebe 400 no campo `adjustments`.
    """
    if partes is None:
        partes = plano.partes_do_plano(usuario)
    ajustes = {str(chave): valor for chave, valor in (ajustes or {}).items()}
    if set(ajustes) - {str(parte.pk) for parte in partes}:
        raise ValidationError({'adjustments': [AJUSTE_DE_OUTRA_PARTE]})
    try:
        return dividir(
            recebimento.amount, partes, ajustes, conta_do_recebimento=recebimento.account_id, gastos=gastos,
        )
    except AjustesAcimaDoRecebido:
        raise ValidationError({'adjustments': [AJUSTES_ACIMA_DO_RECEBIDO]})


def conferir_partes_do_pedido(partes, ajustes, pedido):
    """
    Na geração, um ajuste ou uma saída que aponta para uma parte fora do
    plano quer dizer que o plano foi salvo de novo depois da revisão: 400
    `{detail}` com `DIVISAO_MUDOU` (SALARIO-74), no lugar das mensagens de
    campo da revisão.
    """
    ids = {str(parte.pk) for parte in partes}
    apontadas = {str(chave) for chave in (ajustes or {})}
    apontadas |= saidas.partes_apontadas(pedido)
    if apontadas - ids:
        raise ValidationError({'detail': DIVISAO_MUDOU})


def partes_da_entrada(usuario, recebimento):
    """
    As partes da divisão pelo destino da entrada (AD-066): o plano inteiro
    em "Dividir"; em "Tudo para", só o pote, com o valor inteiro da entrada
    como valor fixo. A entrada já numa conta do pote recebe 400 em `receipt`.
    """
    partes = plano.partes_do_plano(usuario)
    destino_id = EntradaDoMes.objects.filter(transacao_id=recebimento.pk).values_list('parte_id', flat=True).first()
    destino = next((parte for parte in partes if parte.pk == destino_id), None) if destino_id else None
    if destino is None:
        return partes
    if str(recebimento.account_id) in contas_do_pote(destino):
        raise ValidationError({'receipt': [JA_NO_POTE]})
    inteira = copy.copy(destino)
    inteira.tipo_de_regra, inteira.valor = FIXO, recebimento.amount
    return [inteira]


def calcular_com_saidas(usuario, recebimento, ajustes=None, pedido=None, geracao=False, lista=None):
    """
    A divisão com as saídas desde o recebimento (SALARIO-64 a SALARIO-67,
    SALARIO-69). Devolve `(partes, elegiveis, descontadas, resultado)`;
    `descontadas` é `[(saida, [(parte, valor)])]` (AD-065). Na `geracao`, as partes apontadas
    pelo pedido são conferidas antes (SALARIO-74). As partes seguem o
    destino da entrada (AD-066).
    """
    partes = partes_da_entrada(usuario, recebimento)
    if geracao:
        conferir_partes_do_pedido(partes, ajustes, pedido)
    lista = lista if lista is not None else list(saidas.elegiveis(usuario, recebimento))
    descontadas = saidas.escolhidas(lista, partes, pedido)
    resultado = calcular(usuario, recebimento, ajustes, partes=partes, gastos=saidas.gastos_por_parte(descontadas))
    repartir_nas_contas(resultado, a_completar_nas_contas(usuario, recebimento, resultado))
    return partes, lista, descontadas, resultado


def _extras(parte):
    """As contas a mais do pote gravado, na ordem (AD-066)."""
    if parte.tipo_de_destino != CONTA or getattr(parte, 'pk', None) is None or not hasattr(parte, 'contas_extras'):
        return []
    return list(parte.contas_extras.all())


def mes_da_entrada(recebimento):
    """O mês que a entrada paga (AD-060); a receita fora de `EntradaDoMes` fica no mês do recebimento."""
    entrada = EntradaDoMes.objects.filter(transacao_id=recebimento.pk).select_related('plano').first()
    return (entrada.plano.ano, entrada.plano.mes) if entrada is not None else (recebimento.date.year, recebimento.date.month)


def a_completar_nas_contas(usuario, recebimento, resultado):
    """
    `{(id do pote, id da conta a mais como texto): quanto falta}` no mês da
    entrada (AD-068): o previsto das categorias da conta menos o que já
    chegou nela, sem ficar abaixo de zero. Só calcula o plano do mês quando
    um pote que transfere tem contas a mais e há categoria com conta.
    """
    if not any(item.gera_transacao and _extras(item.parte) for item in resultado.itens):
        return {}
    gestao = plano.gestao_de(usuario)
    escolhidas = planejamento.contas_escolhidas(gestao)
    if not escolhidas:
        return {}
    ano, mes = mes_da_entrada(recebimento)
    todas = plano.partes_do_plano(usuario, gestao)
    plano_do_mes = PlanoDoMes.objects.filter(gestao=gestao, ano=ano, mes=mes).first()
    linhas = planejamento.categorias_do_mes(usuario, plano_do_mes, ano, mes, planejamento.mapa(usuario, gestao, todas))
    previstos = planejamento.previsto_nas_contas(linhas, escolhidas, todas)
    if not previstos:
        return {}
    _, origem, lista = planejamento.total_do_mes(usuario, ano, mes, plano_do_mes)
    destinos = entradas.destinos_do_total(usuario, ano, mes, origem, lista, todas)
    _, _, transferidos, *_ = planejamento.dividido_aos_potes(lista)
    recebidos = planejamento.recebido_nas_contas(lista, destinos, transferidos)
    return {chave: max(ZERO, previsto - recebidos.get(chave, ZERO)) for chave, previsto in previstos.items()}


def repartir_nas_contas(resultado, faltam):
    """
    Reparte o que cada pote transfere entre as contas dele (AD-068): as
    contas a mais, na ordem, até o que falta em cada uma; o resto, na
    primeira. Grava `item.contas` só quando alguma conta a mais recebe.
    """
    for item in resultado.itens:
        item.contas = None
        if not item.gera_transacao:
            continue
        resto, nas_extras = item.transferir, []
        for extra in _extras(item.parte):
            valor = min(resto, faltam.get((item.parte.pk, str(extra.conta_id)), ZERO))
            if valor > 0:
                nas_extras.append((extra.conta, valor))
                resto -= valor
        if nas_extras:
            item.contas = [(item.parte.conta, resto)] + nas_extras


def contas_do_item(item):
    """
    `[(conta, valor da parte na conta, transfere, primeira)]` do item: um só
    sem repartição; repartido, a primeira conta fica com o valor do pote
    menos o das contas a mais e leva as saídas descontadas (AD-068).
    """
    parte = item.parte
    if not item.contas:
        conta = parte.conta if parte.tipo_de_destino == CONTA else None
        return [(conta, item.valor, item.transferir, True)]
    (primeira, resto), *extras = item.contas
    nas_extras = sum((valor for _, valor in extras), ZERO)
    na_primeira = [(primeira, item.valor - nas_extras, resto, True)]
    return na_primeira + [(conta, valor, valor, False) for conta, valor in extras]


def valores_do_item(gasto, transferir, passou):
    """O já gasto, o que será transferido e quanto passou de uma parte (SALARIO-66, SALARIO-67)."""
    return {'spent': dinheiro(gasto), 'transfer': dinheiro(transferir), 'exceeded': dinheiro(passou)}


def itens_da_revisao(item, origem):
    """
    As linhas da revisão de um pote: uma só, ou uma por conta que recebe,
    juntas e na ordem das contas (AD-068). Cada linha diz a conta
    (`account_name`) e o pote (`part_id`); a soma dos `amount` é o valor do
    pote, e só a da primeira conta tem as saídas, a redução e o ajuste.
    """
    base = {**plano.item_em_json(item), 'origin_account': origem}
    linhas = []
    for conta, valor, transfere, primeira in contas_do_item(item):
        linha = {
            **base, 'account_name': conta.name if conta is not None else None,
            **valores_do_item(item.gasto, transfere, item.passou),
        }
        if item.contas:
            linha.update({
                'amount': dinheiro(valor), 'destination_name': conta.name,
                'generates_transaction': transfere > 0,
            })
            if not primeira:
                linha.update({'reduced': False, 'adjusted': False, **valores_do_item(ZERO, transfere, ZERO)})
        linhas.append(linha)
    return linhas


def revisao_em_json(recebimento, divisao, data, saidas_em_json=(), plan_updated_at=None):
    """O corpo de `POST /salary/divisions/preview/` (SALARIO-29, SALARIO-64 a SALARIO-67)."""
    origem = {'id': str(recebimento.account_id), 'name': recebimento.account.name}
    return {
        'receipt': recebimento_em_json(recebimento),
        'items': [linha for item in divisao.itens for linha in itens_da_revisao(item, origem)],
        'outflows': list(saidas_em_json),
        'total': dinheiro(divisao.total),
        'free': dinheiro(divisao.livre),
        'date': data.isoformat(),
        'plan_updated_at': plan_updated_at.isoformat() if plan_updated_at else None,
    }


def revisar(usuario, recebimento, ajustes=None, pedido=None, auto_suggest_outflows=False):
    """
    A revisão da divisão de um recebimento, sem gravar nada. Lista todas as
    saídas que podem ser descontadas, com a parte sugerida e a escolhida no
    `pedido`, inteira ou repartida, e a ajuda das transferências para outras
    contas; sem pedido, nenhuma é descontada (SALARIO-64, SALARIO-65,
    AD-065). Com `auto_suggest_outflows=True` e `pedido` vazio, aplica as
    sugestões de saída em 1 único cálculo.
    """
    conferir_recebimento(usuario, recebimento)
    conferir_nao_dividido(recebimento.pk)
    fim = saidas.fim_da_janela(usuario, recebimento)
    lista = list(saidas.elegiveis(usuario, recebimento, fim=fim))
    partes = partes_da_entrada(usuario, recebimento)
    destinos = saidas._destinos_das_transferencias(usuario, lista)
    if auto_suggest_outflows and not pedido and lista:
        base = calcular(usuario, recebimento, ajustes, partes=partes)
        com_valor = [item.parte for item in base.itens if item.valor > 0]
        sugeridas = saidas.sugestoes(usuario, lista, com_valor, destinos=destinos)
        pedido = {
            str(saida.pk): str(sugeridas[saida.pk][0].pk) if sugeridas[saida.pk][0] is not None else None
            for saida in lista
        }
        descontadas = saidas.escolhidas(lista, partes, pedido)
        resultado = calcular(usuario, recebimento, ajustes, partes=partes, gastos=saidas.gastos_por_parte(descontadas))
        repartir_nas_contas(resultado, a_completar_nas_contas(usuario, recebimento, resultado))
    else:
        descontadas = saidas.escolhidas(lista, partes, pedido)
        resultado = calcular(usuario, recebimento, ajustes, partes=partes, gastos=saidas.gastos_por_parte(descontadas))
        repartir_nas_contas(resultado, a_completar_nas_contas(usuario, recebimento, resultado))
        com_valor = [item.parte for item in resultado.itens if item.valor > 0]
        sugeridas = saidas.sugestoes(usuario, lista, com_valor, destinos=destinos)
    depois = saidas.depois_das_transferencias(usuario, recebimento, lista, destinos=destinos, fim=fim)
    partilhas = {saida.pk: lista_de_partilhas for saida, lista_de_partilhas in descontadas}
    corpo = [
        saidas.saida_em_json(
            saida, sugeridas[saida.pk][0], sugeridas[saida.pk][1],
            tipo_destino=sugeridas[saida.pk][2],
            partilhas=partilhas.get(saida.pk, ()),
            repartida=saidas.repartida(pedido, saida), depois=depois.get(saida.pk),
        )
        for saida in lista
    ]
    gestao = plano.gestao_de(usuario)
    return revisao_em_json(recebimento, resultado, hoje(), corpo, plan_updated_at=gestao.atualizada_em if gestao else None)


# --- Geração (SALARIO-32 a SALARIO-43) ---

def pela_chave(usuario, chave, recebimento_id):
    """
    A divisão já gravada com a chave da tentativa, ou `None`. A mesma chave
    com outro recebimento recebe 400; a chave de uma divisão já desfeita
    recebe 409, para a interface abrir a revisão de novo em vez de mostrar a
    divisão desfeita como gerada (SALARIO-79).
    """
    if chave is None:
        return None
    anterior = DivisaoDoSalario.objects.filter(user=usuario, chave=chave).first()
    if anterior is not None and str(anterior.recebimento_ref) != str(recebimento_id):
        raise ValidationError({'detail': CHAVE_COM_OUTRO_SALARIO})
    if anterior is not None and anterior.desfeita_em is not None:
        raise DivisaoDesfeita()
    return anterior


def destino_disponivel(parte):
    """O destino ainda recebe a parte: conta ativa, ou meta ativa com cofrinho ativo."""
    if parte.tipo_de_destino == CONTA:
        return conta_disponivel(parte.conta)
    if parte.tipo_de_destino == META:
        meta = parte.meta
        return meta_disponivel(meta) and meta.account is not None and meta.account.is_active
    return True


def conferir_partes(resultado, descontadas=()):
    """
    As recusas da geração, na ordem SALARIO-41, SALARIO-42 e SALARIO-43. Sem
    nenhuma parte que gere transação, a divisão só é recusada quando também
    não desconta nenhuma saída: com saídas descontadas, ela é gravada sem
    transações, para registrar as saídas e tirar o salário da lista dos que
    faltam dividir (SALARIO-73).
    """
    # Sem nada a transferir, a parte sem destino não precisa de um (SALARIO-67)
    if any(item.transferir > 0 and item.parte.tipo_de_destino is None for item in resultado.itens):
        raise ValidationError({'detail': DESTINO_FALTANDO})
    for item in resultado.itens:
        if item.gera_transacao and not destino_disponivel(item.parte):
            raise ValidationError({'detail': DESTINO_NAO_DISPONIVEL.format(nome=item.parte.nome)})
        # As contas a mais que recebem também precisam estar ativas (AD-068)
        if any(not conta_disponivel(conta) for conta, _ in (item.contas or ())[1:]):
            raise ValidationError({'detail': DESTINO_NAO_DISPONIVEL.format(nome=item.parte.nome)})
    if not any(item.gera_transacao for item in resultado.itens) and not descontadas:
        raise ValidationError({'detail': NADA_A_GERAR})


def _gerar_item(usuario, recebimento, parte, conta, valor, data, divisao):
    """
    Cria a transferência para a `conta` do pote, ou o aporte na meta dele,
    com o `valor` que ele ainda transfere depois das saídas descontadas
    (SALARIO-66, AD-068), efetivado e com a data `data`, e marca as duas
    pernas com a divisão (SALARIO-32, SALARIO-35). Devolve
    `(saida, entrada, transfer_id)`.
    """
    descricao = DESCRICAO.format(nome=parte.nome)
    if parte.tipo_de_destino == CONTA:
        transfer_id = TransactionService.create_transfer(
            user=usuario, account_from=recebimento.account, account_to=conta,
            amount=valor, date=data, description=descricao,
        )
    else:
        try:
            GoalService.aportar(parte.meta, valor, data, account=recebimento.account, description=descricao)
        except DjangoValidationError as erro:
            raise ValidationError({'detail': erro.messages[0]})
        registro = GoalDeposit.objects.filter(goal_id=parte.meta_id, account_id=recebimento.account_id).latest('pk')
        transfer_id = registro.transaction_id
    pernas = Transaction.objects.filter(transfer_id=transfer_id, user=usuario)
    pernas.update(divisao_do_salario=divisao.pk)
    return pernas.get(type='TRANSFER_OUT'), pernas.get(type='TRANSFER_IN'), transfer_id


@transaction.atomic
def gerar(usuario, recebimento_id, chave=None, ajustes=None, pedido=None, total_esperado=None, plan_updated_at=None):
    """
    Gera as transações da divisão do recebimento pelo plano salvo, com os
    ajustes da revisão e as saídas descontadas do `pedido` (SALARIO-66).
    Com `total_esperado`, o total revisado, um total recalculado diferente
    recebe 400 `DIVISAO_MUDOU`, antes das demais recusas (SALARIO-74).
    Devolve `(divisao, criada)`; `criada` é falso quando a chave já tinha
    sido usada para esse recebimento. Quando as saídas descontadas cobrem
    todas as partes, a divisão é gravada sem transações (SALARIO-73).

    A divisão, os itens e as saídas descontadas nascem num savepoint, antes
    das transações: a restrição única parcial das saídas recusa a mesma
    saída descontada ao mesmo tempo por outra divisão, que deixou de estar
    na lista (SALARIO-64, SALARIO-69).
    """
    anterior = pela_chave(usuario, chave, recebimento_id)
    if anterior is not None:
        return anterior, False
    recebimento = Transaction.objects.select_for_update().filter(pk=recebimento_id, user=usuario).first()
    conferir_recebimento(usuario, recebimento)
    # Um pedido com a mesma chave pode ter terminado enquanto este esperava a trava
    anterior = pela_chave(usuario, chave, recebimento_id)
    if anterior is not None:
        return anterior, False
    conferir_nao_dividido(recebimento.pk)
    if plan_updated_at is not None:
        gestao = plano.gestao_de(usuario)
        if gestao is None or gestao.atualizada_em != plan_updated_at:
            raise PlanoDesatualizado()

    _, _, descontadas, resultado = calcular_com_saidas(usuario, recebimento, ajustes, pedido, geracao=True)
    if total_esperado is not None and total_esperado != resultado.total:
        raise ValidationError({'detail': DIVISAO_MUDOU})
    conferir_partes(resultado, descontadas)
    try:
        # Savepoint: com ATOMIC_REQUESTS, o erro de restrição sem ele
        # inutilizaria a transação da requisição
        with transaction.atomic():
            divisao = DivisaoDoSalario.objects.create(
                user=usuario, recebimento=recebimento, recebimento_ref=recebimento.pk,
                conta_de_origem_id=recebimento.account_id, chave=chave, valor_recebido=recebimento.amount,
                total=resultado.total, livre=resultado.livre,
            )
            # Um item por conta que recebe; o da primeira conta leva as saídas (AD-068)
            registros, a_gerar = {}, []
            for item in resultado.itens:
                parte = item.parte
                for conta, valor, transfere, primeira in contas_do_item(item):
                    registro = ItemDaDivisao.objects.create(
                        divisao=divisao, ordem=len(a_gerar), parte_id=parte.pk, nome_da_parte=parte.nome,
                        tipo_de_destino=parte.tipo_de_destino or '',
                        conta=conta if parte.tipo_de_destino == CONTA else None,
                        meta=parte.meta if parte.tipo_de_destino == META else None,
                        valor=valor, reduzida=item.reduzida and primeira,
                    )
                    if primeira:
                        registros[parte.pk] = registro
                    a_gerar.append((registro, parte, conta, transfere if item.gera_transacao else ZERO))
            # As saídas descontadas e quanto sai de cada parte (SALARIO-68, AD-065)
            gravadas = SaidaDescontada.objects.bulk_create([
                SaidaDescontada(
                    divisao=divisao, transacao=saida, transacao_ref=saida.pk,
                    valor=sum((valor for _, valor in partilhas), ZERO), valor_da_saida=saida.amount,
                )
                for saida, partilhas in descontadas
            ])
            PartilhaDaSaida.objects.bulk_create([
                PartilhaDaSaida(saida=gravada, item=registros[parte.pk], valor=valor)
                for gravada, (_, partilhas) in zip(gravadas, descontadas)
                for parte, valor in partilhas
            ])
    except IntegrityError:
        # A mesma chave gravada ao mesmo tempo por outro pedido (SALARIO-39)
        anterior = pela_chave(usuario, chave, recebimento_id)
        if anterior is not None:
            return anterior, False
        if divisao_ativa(recebimento.pk).exists():
            raise ValidationError({'detail': JA_DIVIDIDO})
        # Uma saída descontada ao mesmo tempo por outra divisão (SALARIO-64)
        raise ValidationError({'outflows': [saidas.SAIDA_NAO_ENCONTRADA]})

    data = hoje()
    geradas = 0
    for registro, parte, conta, transfere in a_gerar:
        if transfere <= 0:
            continue
        registro.transacao_saida, registro.transacao_entrada, registro.transfer_id = _gerar_item(
            usuario, recebimento, parte, conta, transfere, data, divisao,
        )
        registro.save(update_fields=['transacao_saida', 'transacao_entrada', 'transfer_id'])
        geradas += 1
    # Só ids e quantidades (SALARIO-18, AD-019)
    logger.info(
        'Divisão do salário gerada divisao=%s usuario=%s transacoes=%s saidas=%s',
        divisao.pk, usuario.pk, geradas, len(descontadas),
    )
    return divisao, True


def data_da_divisao(divisao):
    """O dia da geração no calendário de Brasília: a data das transações geradas."""
    return timezone.localtime(divisao.criada_em, BRASILIA).date()


def prazo_para_desfazer(divisao):
    """O último dia em que a divisão ainda pode ser desfeita (SALARIO-49)."""
    return data_da_divisao(divisao) + timedelta(days=PRAZO_PARA_DESFAZER)


def desfaziveis(usuario):
    """
    As divisões do usuário que ainda podem ser desfeitas: não desfeitas e
    geradas há no máximo `PRAZO_PARA_DESFAZER` dias no calendário de Brasília
    (`hoje() <= prazo_para_desfazer`), da mais recente para a mais antiga
    (SALARIO-45, SALARIO-49).
    """
    primeiro_dia = hoje() - timedelta(days=PRAZO_PARA_DESFAZER)
    inicio = datetime.combine(primeiro_dia, time.min, tzinfo=BRASILIA)
    return (
        DivisaoDoSalario.objects
        .filter(user=usuario, desfeita_em__isnull=True, criada_em__gte=inicio)
        .select_related('conta_de_origem', 'recebimento')
        .prefetch_related(
            Prefetch('itens', queryset=ItemDaDivisao.objects.select_related('conta', 'meta').order_by('ordem', 'pk')),
            Prefetch('saidas', queryset=SaidaDescontada.objects.select_related('transacao').prefetch_related('partilhas').order_by('pk')),
        )
        .order_by('-criada_em', '-pk')
    )


# --- Desfazer (SALARIO-46 a SALARIO-51) ---

JA_DESFEITA = 'Esta divisão já foi desfeita.'
PRAZO_ACABOU = 'O prazo para desfazer esta divisão acabou.'
TRANSFERENCIA_MUDOU = 'A transferência para {destino} mudou.'
APORTE_MUDOU = 'O aporte em {meta} mudou.'
META_SEM_O_VALOR = 'A meta {nome} não tem mais o valor aportado pela divisão.'


def gastos_dos_itens(divisao):
    """`{id do item: soma das partilhas das saídas descontadas nele}`, também nas divisões desfeitas (AD-065)."""
    gastos = {}
    for item_id, valor in PartilhaDaSaida.objects.filter(saida__divisao=divisao).values_list('item_id', 'valor'):
        gastos[item_id] = gastos.get(item_id, ZERO) + valor
    return gastos


def transferido(item, gastos):
    """O que o item transferiu: o valor da parte menos as saídas descontadas, sem ficar abaixo de zero."""
    return max(ZERO, item.valor - gastos.get(item.pk, ZERO))


def _item_mudou(divisao, item, data, valor):
    """
    Se as transações do item não são mais as geradas: alguma perna apagada,
    ou com valor (`valor`, o transferido), data, status, conta ou marca
    diferentes; no aporte, também o registro da meta (SALARIO-48).
    """
    pernas = {
        perna.pk: perna
        for perna in Transaction.objects.filter(pk__in=[item.transacao_saida_id, item.transacao_entrada_id])
    }
    saida, entrada = pernas.get(item.transacao_saida_id), pernas.get(item.transacao_entrada_id)
    if saida is None or entrada is None:
        return True
    if item.tipo_de_destino == META:
        if item.meta is None:
            return True
        destino = item.meta.account_id
    else:
        destino = item.conta_id
    for perna, conta in ((saida, divisao.conta_de_origem_id), (entrada, destino)):
        if (
            perna.amount != valor or perna.date != data or perna.status != 'COMPLETED'
            or perna.account_id is None or perna.account_id != conta
            or perna.transfer_id != item.transfer_id or perna.divisao_do_salario != divisao.pk
        ):
            return True
    if item.tipo_de_destino == META:
        return not GoalDeposit.objects.filter(
            goal_id=item.meta_id, type='DEPOSIT', amount=valor, transacao_entrada_id=entrada.pk,
        ).exists()
    return False


def _mensagem_de_mudanca(item):
    if item.tipo_de_destino == META:
        return APORTE_MUDOU.format(meta=item.meta.name if item.meta is not None else item.nome_da_parte)
    return TRANSFERENCIA_MUDOU.format(destino=item.conta.name if item.conta is not None else item.nome_da_parte)


@transaction.atomic
def desfazer(usuario, divisao_id):
    """
    Desfaz a divisão inteira (SALARIO-46, SALARIO-47): confere o prazo e cada
    item e só então apaga as transações uma a uma, para que os sinais
    recalculem saldos e metas e recusem uma meta negativa. Grava
    `desfeita_em`, o que libera o recebimento para uma nova divisão. Qualquer
    falha desfaz tudo (SALARIO-50). Trava a divisão, depois as contas e só
    então as metas (AD-045). A divisão sem transações (SALARIO-73) só
    libera as saídas descontadas e o recebimento.
    """
    divisao = DivisaoDoSalario.objects.select_for_update().filter(pk=divisao_id, user=usuario).first()
    if divisao is None:
        raise Http404
    if divisao.desfeita_em is not None:
        raise ValidationError({'detail': JA_DESFEITA})
    if hoje() > prazo_para_desfazer(divisao):
        raise ValidationError({'detail': PRAZO_ACABOU})

    itens = [item for item in divisao.itens.select_related('conta', 'meta').order_by('ordem', 'pk') if item.transfer_id]
    contas = [divisao.conta_de_origem_id]
    contas += [item.conta_id for item in itens]
    contas += [item.meta.account_id for item in itens if item.meta is not None]
    contas += Transaction.objects.filter(
        user=usuario, divisao_do_salario=divisao.pk,
    ).values_list('account_id', flat=True)
    travar(*contas)
    metas = {
        meta.pk: meta
        for meta in Goal.objects.select_for_update().filter(
            pk__in=[item.meta_id for item in itens if item.meta_id],
        ).order_by('pk')
    }

    data = data_da_divisao(divisao)
    gastos = gastos_dos_itens(divisao)
    for item in itens:
        if _item_mudou(divisao, item, data, transferido(item, gastos)):
            raise ValidationError({'detail': _mensagem_de_mudanca(item)})
    aportado = {}
    for item in itens:
        if item.tipo_de_destino == META:
            aportado[item.meta_id] = aportado.get(item.meta_id, 0) + transferido(item, gastos)
    for meta_id, valor in aportado.items():
        meta = metas[meta_id]
        if meta.current_amount < valor:
            raise ValidationError({'detail': META_SEM_O_VALOR.format(nome=meta.name)})

    with ignorar_desfazer_automatico():
        for item in itens:
            # Uma instância por vez: a parceira sai junto (sync_transfer_delete)
            Transaction.objects.get(pk=item.transacao_saida_id).delete()
    divisao.desfeita_em = timezone.now()
    divisao.save(update_fields=['desfeita_em'])
    # As saídas descontadas voltam a poder entrar numa divisão (SALARIO-70)
    liberadas = divisao.saidas.filter(ativa=True).update(ativa=False)
    # Só ids e quantidades (SALARIO-18, AD-019)
    logger.info(
        'Divisão do salário desfeita divisao=%s usuario=%s transacoes=%s saidas=%s',
        divisao.pk, usuario.pk, len(itens), liberadas,
    )
    return divisao


@transaction.atomic
def desfazer_se_sem_transacoes(divisao_id):
    """
    Desfaz a divisão ativa cujas transações geradas foram todas apagadas fora
    da Partilha (AD-067): grava `desfeita_em` e libera as saídas descontadas,
    como o desfazer, para a entrada voltar a "A dividir" e o pote não contar
    dinheiro que não foi transferido. A divisão que nunca gerou transação
    (SALARIO-73) não muda. Devolve se desfez.
    """
    divisao = DivisaoDoSalario.objects.select_for_update().filter(pk=divisao_id, desfeita_em__isnull=True).first()
    if divisao is None or not divisao.itens.filter(transfer_id__isnull=False).exists():
        return False
    if Transaction.objects.filter(divisao_do_salario=divisao.pk).exists():
        return False
    divisao.desfeita_em = timezone.now()
    divisao.save(update_fields=['desfeita_em'])
    liberadas = divisao.saidas.filter(ativa=True).update(ativa=False)
    # Só ids e quantidades (AD-019)
    logger.info(
        'Divisão do salário desfeita por falta de transações divisao=%s usuario=%s saidas=%s',
        divisao.pk, divisao.user_id, liberadas,
    )
    return True


def saida_mudou(registro, conta_de_origem_id):
    """
    Se a saída descontada não é mais a que entrou na divisão (SALARIO-77):
    excluída, com valor diferente do que tinha na geração (a repartida desconta
    só parte dele, AD-065) ou sem valer mais como saída
    da conta do recebimento (não efetivada, em outra conta ou compra no
    cartão com o pagamento estornado).
    """
    saida = registro.transacao
    if saida is None or saida.amount != registro.valor_da_saida:
        return True
    if saida.status != 'COMPLETED' or saida.account_id is None or saida.account_id != conta_de_origem_id:
        return True
    return saida.type == saidas.COMPRA_NO_CARTAO and saida.payment_date is None


def saidas_mudadas(divisao, descontadas):
    """Quantas saídas descontadas na divisão ativa mudaram depois da geração; na desfeita, zero (SALARIO-77)."""
    if divisao.desfeita_em is not None:
        return 0
    return sum(
        1 for registro in descontadas if registro.ativa and saida_mudou(registro, divisao.conta_de_origem_id)
    )


def divisao_em_json(divisao):
    """
    O corpo da divisão gerada, montado só do registro: a repetição da mesma
    chave recebe a mesma resposta (SALARIO-37). `outflows_changed` conta as
    saídas descontadas que mudaram depois da geração (SALARIO-77).
    """
    cache = getattr(divisao, '_prefetched_objects_cache', {})
    if 'itens' in cache:
        itens = list(divisao.itens.all())
    else:
        itens = list(divisao.itens.select_related('conta', 'meta').order_by('ordem', 'pk'))
    origem = {
        'id': str(divisao.conta_de_origem_id) if divisao.conta_de_origem_id else None,
        'name': divisao.conta_de_origem.name if divisao.conta_de_origem_id else None,
    }
    data = data_da_divisao(divisao).isoformat()
    recebimento = divisao.recebimento
    nomes = {item.pk: item.nome_da_parte for item in itens}
    if 'saidas' in cache:
        descontadas = list(divisao.saidas.all())
    else:
        descontadas = list(divisao.saidas.select_related('transacao').prefetch_related('partilhas').order_by('pk'))
    gastos = {}
    for registro in descontadas:
        for partilha in registro.partilhas.all():
            gastos[partilha.item_id] = gastos.get(partilha.item_id, ZERO) + partilha.valor

    def destino(item):
        return plano.nome_do_destino(item.tipo_de_destino, item.conta, item.meta) or item.nome_da_parte

    def valores(item):
        gasto = gastos.get(item.pk, ZERO)
        return valores_do_item(gasto, transferido(item, gastos), max(ZERO, gasto - item.valor))

    def saida_em_json(registro):
        # A saída excluída depois da divisão fica só com o id e o valor descontado
        saida = registro.transacao
        partilhas = list(registro.partilhas.all())
        return {
            'id': str(registro.transacao_ref),
            'date': saidas.data_da_saida(saida).isoformat() if saida is not None else None,
            'description': saida.description if saida is not None else None,
            'amount': dinheiro(registro.valor),
            'type': saida.type if saida is not None else None,
            'part_name': ', '.join(nomes.get(p.item_id, '') for p in partilhas),
            'parts': [{'part_name': nomes.get(p.item_id), 'amount': dinheiro(p.valor)} for p in partilhas],
        }

    return {
        'id': str(divisao.pk),
        'receipt': {
            'id': str(divisao.recebimento_ref),
            'amount': dinheiro(divisao.valor_recebido),
            'account': origem['id'],
            'account_name': origem['name'],
            'date': recebimento.date.isoformat() if recebimento is not None else None,
            'description': recebimento.description if recebimento is not None else None,
        },
        'items': [
            {
                'part_id': str(item.parte_id) if item.parte_id else None,
                'name': item.nome_da_parte,
                'account_name': item.conta.name if item.conta is not None else None,
                'destination_type': item.tipo_de_destino or None,
                'destination_name': plano.nome_do_destino(item.tipo_de_destino, item.conta, item.meta),
                'amount': dinheiro(item.valor),
                'reduced': item.reduzida,
                'generates_transaction': item.transfer_id is not None,
                **valores(item),
            }
            for item in itens
        ],
        'outflows': [saida_em_json(registro) for registro in descontadas],
        'outflows_changed': saidas_mudadas(divisao, descontadas),
        'transactions': [
            {
                'transfer_id': str(item.transfer_id),
                'out_transaction_id': str(item.transacao_saida_id) if item.transacao_saida_id else None,
                'in_transaction_id': str(item.transacao_entrada_id) if item.transacao_entrada_id else None,
                'kind': 'GOAL_DEPOSIT' if item.tipo_de_destino == META else 'TRANSFER',
                'part_name': item.nome_da_parte,
                'origin_account': origem,
                'destination_type': item.tipo_de_destino,
                'destination_name': destino(item),
                'account': str(item.conta_id) if item.conta_id else None,
                'goal': str(item.meta_id) if item.meta_id else None,
                'amount': dinheiro(transferido(item, gastos)),
                'date': data,
            }
            for item in itens if item.transfer_id is not None
        ],
        'total': dinheiro(divisao.total),
        'free': dinheiro(divisao.livre),
        'date': data,
        'created_at': divisao.criada_em.isoformat(),
        'can_undo_until': prazo_para_desfazer(divisao).isoformat(),
        'undone_at': divisao.desfeita_em.isoformat() if divisao.desfeita_em else None,
    }
