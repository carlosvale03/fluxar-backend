"""
O plano de divisão do usuário e as categorias de salário (SALARIO-04 a
SALARIO-07, SALARIO-12 a SALARIO-14).

Salvar o plano mantém os ids das partes enviadas com `id` (PLANO-05,
PLANO-06, AD-059): o mapa de categorias nas partes aponta para elas.

Cada pote tem a primeira conta, a do destino em conta, que recebe as
transferências, e as contas a mais (`ContaDoPote`), que também guardam o
dinheiro dele; uma conta pertence a um pote só (AD-066).

Uma categoria de um pote com mais de uma conta pode ter a conta dela
(`CategoriaNaParte.conta`, AD-068); tirar a conta do pote devolve a
categoria para a primeira conta.
"""
import logging

from django.db import transaction
from django.db.models import Prefetch

from core.texto import normalizar
from core.valores import dinheiro
from goals.services import GoalService
from transactions.models import Category

from .calculo import contas_do_pote
from .models import CONTA, CONTA_DO_SALARIO, META, CategoriaNaParte, ContaDoPote, GestaoDoSalario, ParteDoPlano

logger = logging.getLogger(__name__)

NOME_DO_SALARIO = 'salario'
FICA_NA_CONTA_DO_SALARIO = 'Fica na conta do salário'


def gestao_de(usuario):
    """A gestão do salário do usuário, ou `None` se ele nunca configurou."""
    return GestaoDoSalario.objects.filter(user=usuario).first()


def categorias_padrao(usuario):
    """
    As categorias de receita ativas do usuário chamadas "Salário" (sem
    diferença de maiúsculas e acentos) e as subcategorias delas (SALARIO-14).
    """
    receitas = list(Category.objects.filter(user=usuario, type='INCOME', is_active=True).values('id', 'name', 'parent_id'))
    escolhidas = {c['id'] for c in receitas if normalizar(c['name']) == NOME_DO_SALARIO}
    mudou = True
    while mudou:
        novas = {c['id'] for c in receitas if c['parent_id'] in escolhidas} - escolhidas
        escolhidas |= novas
        mudou = bool(novas)
    return escolhidas


def categorias_de_salario(usuario, gestao=None):
    """Os ids das categorias de salário: as configuradas ou, sem configuração, as padrão."""
    gestao = gestao if gestao is not None else gestao_de(usuario)
    if gestao is not None and gestao.categorias_configuradas:
        return set(gestao.categorias.values_list('id', flat=True))
    return categorias_padrao(usuario)


def partes_do_plano(usuario, gestao=None):
    """As partes do plano salvo, na ordem."""
    gestao = gestao if gestao is not None else gestao_de(usuario)
    if gestao is None:
        return []
    return list(
        gestao.partes.select_related('conta', 'meta', 'meta__account')
        .prefetch_related(Prefetch('contas_extras', queryset=ContaDoPote.objects.select_related('conta').order_by('pk')))
        .order_by('ordem', 'pk')
    )


def dono_da_conta(partes, conta_id):
    """O pote de `partes` que tem a conta, como primeira ou a mais, ou `None` (AD-066)."""
    if conta_id is None:
        return None
    return next((parte for parte in partes if str(conta_id) in contas_do_pote(parte)), None)


def contas_em_json(parte):
    """`[{id, name, primary}]`: a primeira conta do pote e as contas a mais, na ordem (AD-066)."""
    contas = []
    if parte.tipo_de_destino == CONTA and parte.conta_id is not None:
        contas.append({'id': str(parte.conta_id), 'name': parte.conta.name, 'primary': True})
    contas += [
        {'id': str(extra.conta_id), 'name': extra.conta.name, 'primary': False} for extra in parte.contas_extras.all()
    ]
    return contas


def nome_do_destino(tipo, conta, meta):
    """O nome mostrado para o destino da parte; sem destino, `None`."""
    if tipo == CONTA_DO_SALARIO:
        return FICA_NA_CONTA_DO_SALARIO
    if tipo == CONTA and conta is not None:
        return conta.name
    if tipo == META and meta is not None:
        return meta.name
    return None


@transaction.atomic
def salvar_plano(usuario, partes, categorias=None, origem=None, ritmo=None, perfil_cold_start=None):
    """
    Grava as `partes` do plano, na ordem da lista (SALARIO-07, SALARIO-12),
    e, com `categorias`, as categorias de salário (SALARIO-14). Cada parte é
    o `validated_data` do `PlanPartSerializer`.

    A parte com o `id` de uma parte salva é atualizada no lugar; a sem `id`
    é criada; as salvas que não vieram são excluídas, e as categorias delas
    ficam "Fora dos potes" (PLANO-06). Quando nenhuma parte salva continua
    (troca de modelo), o mapa de categorias é apagado, e as categorias voltam
    para "A distribuir" com as sugestões do novo modelo (PLANO-05, AD-059,
    AD-061).
    """
    gestao, _ = GestaoDoSalario.objects.select_for_update().get_or_create(user=usuario)
    salvas = {p.pk: p for p in gestao.partes.all()}
    mantidas, novas = [], []
    for ordem, dados in enumerate(partes):
        enviada = dados.get('id')
        existente = salvas.get(enviada.pk) if enviada is not None else None
        if existente is not None and existente not in mantidas:
            mantidas.append(existente)
        else:
            existente = ParteDoPlano(gestao=gestao)
            novas.append(existente)
        existente.ordem = ordem
        existente.nome = dados['name']
        existente.tipo_de_regra = dados['rule_type']
        existente.valor = dados['value']
        existente.tipo_de_destino = dados.get('destination_type')
        existente.conta = dados.get('account')
        existente.meta = dados.get('goal')
        existente.referencia = dados.get('reference') or ''

    trocou_modelo = bool(salvas and not mantidas)
    if trocou_modelo:
        CategoriaNaParte.objects.filter(gestao=gestao).delete()
        gestao.mapa_iniciado_em = None
    gestao.partes.exclude(pk__in=[p.pk for p in mantidas]).delete()
    ParteDoPlano.objects.bulk_update(
        mantidas, ['ordem', 'nome', 'tipo_de_regra', 'valor', 'tipo_de_destino', 'conta', 'meta', 'referencia'],
    )
    ParteDoPlano.objects.bulk_create(novas)
    # As contas a mais são gravadas de novo a cada salvar, na ordem enviada (AD-066)
    ContaDoPote.objects.filter(gestao=gestao).delete()
    ContaDoPote.objects.bulk_create([
        ContaDoPote(gestao=gestao, parte=parte, conta=conta)
        for parte, dados in zip(_na_ordem(mantidas, novas), partes)
        for conta in dados.get('extra_accounts') or []
    ])
    devolver_a_primeira_conta(gestao)
    gestao.plano_salvo = True
    campos = ['plano_salvo', 'atualizada_em']
    if trocou_modelo:
        campos.append('mapa_iniciado_em')
    if origem is not None:
        gestao.origem_do_plano = origem
        campos.append('origem_do_plano')
    elif trocou_modelo:
        gestao.origem_do_plano = ''
        campos.append('origem_do_plano')
    if ritmo is not None:
        gestao.ritmo = ritmo
        campos.append('ritmo')
    elif trocou_modelo:
        gestao.ritmo = ''
        campos.append('ritmo')
    if perfil_cold_start is not None:
        gestao.perfil_cold_start = perfil_cold_start
        campos.append('perfil_cold_start')
    if categorias is not None:
        gestao.categorias.set(categorias)
        gestao.categorias_configuradas = True
        campos.append('categorias_configuradas')
    gestao.save(update_fields=campos)
    # Só ids e quantidades (SALARIO-18, AD-019)
    logger.info('Plano do salário salvo usuario=%s partes=%s', usuario.pk, len(partes))
    return gestao


def devolver_a_primeira_conta(gestao):
    """
    Limpa a conta das categorias cuja conta não é mais uma conta a mais do
    pote delas: a categoria volta para a primeira conta (AD-068).
    """
    extras = set(ContaDoPote.objects.filter(gestao=gestao).values_list('parte_id', 'conta_id'))
    soltas = [
        pk for pk, parte_id, conta_id in CategoriaNaParte.objects.filter(gestao=gestao, conta__isnull=False)
        .values_list('pk', 'parte_id', 'conta_id')
        if (parte_id, conta_id) not in extras
    ]
    if soltas:
        CategoriaNaParte.objects.filter(pk__in=soltas).update(conta=None)


def conta_da_categoria(parte, conta_escolhida_id):
    """
    `{id, name}` da conta efetiva de uma categoria no pote (AD-068): a
    escolhida, se ainda for uma conta a mais do pote, ou a primeira; o pote
    sem contas dá `None`.
    """
    contas = contas_em_json(parte)
    if not contas:
        return None
    escolhida = None
    if conta_escolhida_id is not None:
        escolhida = next((c for c in contas if not c['primary'] and c['id'] == str(conta_escolhida_id)), None)
    conta = escolhida or contas[0]
    return {'id': conta['id'], 'name': conta['name']}


def _na_ordem(mantidas, novas):
    """As partes gravadas na ordem do pedido, pela `ordem` de cada uma."""
    return sorted(mantidas + novas, key=lambda parte: parte.ordem)


@transaction.atomic
def salvar_categorias(usuario, categorias):
    """
    Grava só as categorias de salário (SALARIO-14), sem mexer nas partes nem
    marcar o plano como salvo: o usuário escolhe quais receitas são salário
    antes de montar o plano.
    """
    gestao, _ = GestaoDoSalario.objects.select_for_update().get_or_create(user=usuario)
    gestao.categorias.set(categorias)
    gestao.categorias_configuradas = True
    gestao.save(update_fields=['categorias_configuradas', 'atualizada_em'])
    # Só ids e quantidades (SALARIO-18, AD-019)
    logger.info('Categorias de salário salvas usuario=%s categorias=%s', usuario.pk, len(categorias))
    return gestao


def parte_em_json(parte):
    """Uma parte do plano salvo na resposta da API."""
    meta = parte.meta if parte.tipo_de_destino == META else None
    mensal = None
    if meta is not None and meta.target_date:
        mensal = dinheiro(GoalService.get_progress(meta)['monthly_suggestion'])
    return {
        'id': str(parte.pk),
        'name': parte.nome,
        'rule_type': parte.tipo_de_regra,
        'value': dinheiro(parte.valor),
        'destination_type': parte.tipo_de_destino,
        'destination_name': nome_do_destino(parte.tipo_de_destino, parte.conta, parte.meta),
        'account': str(parte.conta_id) if parte.tipo_de_destino == CONTA and parte.conta_id else None,
        'goal': str(parte.meta_id) if meta is not None else None,
        # As contas do pote, a primeira com `primary` (AD-066)
        'accounts': contas_em_json(parte),
        'extra_accounts': [str(extra.conta_id) for extra in parte.contas_extras.all()],
        'reference': parte.referencia,
        # Quanto a meta pede por mês para chegar na data-alvo (SALARIO-55)
        'goal_monthly_needed': mensal,
        'goal_target_date': meta.target_date.isoformat() if meta is not None and meta.target_date else None,
    }


def plano_em_json(usuario):
    """O corpo de `GET /salary/plan/`."""
    gestao = gestao_de(usuario)
    return {
        'has_plan': bool(gestao and gestao.plano_salvo),
        'parts': [parte_em_json(parte) for parte in partes_do_plano(usuario, gestao)],
        'salary_categories': sorted(str(pk) for pk in categorias_de_salario(usuario, gestao)),
        'plan_origin': (gestao.origem_do_plano or None) if gestao else None,
        'pace': (gestao.ritmo or None) if gestao else None,
    }


def item_em_json(item):
    """Um item calculado por `dividir` na simulação e na revisão."""
    parte = item.parte
    return {
        'part_id': str(parte.id) if getattr(parte, 'id', None) is not None else None,
        'name': parte.nome,
        'destination_type': parte.tipo_de_destino,
        'destination_name': nome_do_destino(parte.tipo_de_destino, getattr(parte, 'conta', None), getattr(parte, 'meta', None)),
        'amount': dinheiro(item.valor),
        'reduced': item.reduzida,
        'adjusted': item.ajustada,
        'generates_transaction': item.gera_transacao,
    }
