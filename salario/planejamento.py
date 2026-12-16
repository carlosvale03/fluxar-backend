"""
Planejamento das partes da Partilha (spec `planejamento-das-partes`).

Mapa de categorias nas partes (PLANO-01 a PLANO-04, PMES-15 a PMES-18,
AD-061):

- Cada categoria principal de despesa ativa fica em no máximo uma parte do
  plano salvo; a linha gravada em `CategoriaNaParte` vale. A linha com a
  parte nula é "Fora dos potes" (`FORA`).
- Sem linha gravada, a categoria está "A distribuir" e não conta em nenhuma
  parte (PMES-15). A sugestão inicial (PLANO-02) só aparece para aceitar: a
  parte com o mesmo nome da categoria, sem acento e sem caixa; senão, a
  primeira parte, na ordem do plano, com a referência da classe efetiva da
  categoria (AD-052, PLANO-03); senão, nenhuma.
- A categoria "A distribuir" criada depois da primeira gravação do mapa é
  nova (PMES-23).

Total do mês e certos (PLANO-20, PLANO-21, PLANO-25, PMES-07, PMES-12,
PMES-13):

- Os meses planejáveis são o atual e o seguinte no calendário de Brasília
  (AD-008); os anteriores ficam só para leitura.
- O total do mês vem das entradas (`entradas.total`, AD-060): as escolhidas,
  as sugeridas ou o valor esperado. A média de salário do histórico
  (SALARIO-53) vai ao lado como dica e nunca vira o total (PMES-13).
- Os certos do mês são as despesas e as compras no cartão com `report_date`
  no mês, efetivadas ou pendentes, de uma série recorrente, de um
  parcelamento ou pendentes, sem os ajustes de saldo (REL-03), agrupados na
  categoria principal, com a origem de cada um. Nos meses a partir do
  atual, os gastos que se repetem todo mês e ainda não estão lançados
  entram nos certos da categoria com a origem `repeat` (AD-069).

Dinheiro comprometido (AD-069, `repetidos`):

- `committed` traz cada certo do mês, os que se repetem e as despesas
  pendentes sem categoria, com a situação e o pote da categoria, pela data;
  o total, o pago, o que falta pagar, o que se repete, quantos estão
  atrasados, o que está em categorias fora dos potes e o livre (o total do
  mês menos o comprometido, sem total quando o mês não tem).
- Cada pote traz `committed`, a soma dos certos das categorias dele. O
  comprometido é parte do previsto (o previsto nunca fica abaixo dos
  certos), não uma soma a mais.
- Dinheiro em conta (AD-070): `committed.accounts` traz as contas ativas,
  com o saldo, o salário do mês que caiu em cada uma (as entradas do total
  efetivadas) e se entra na soma. Ligado, o não comprometido com as contas
  é o salário mais o saldo das contas marcadas sem o salário que caiu nelas,
  menos o que ainda vai sair (a pagar e que se repete): o já pago já saiu
  das contas.

Plano do mês (PLANO-14, PLANO-18, PLANO-19, PLANO-22, PLANO-23, AD-058):

- O valor de cada parte sai de `calculo.dividir` sobre as entradas
  "Dividir" do mês (ou o valor esperado, sem entradas): os fixos primeiro e
  os percentuais sobre o que sobra (AD-056); somam-se a ele as entradas
  "Tudo para" a parte (AD-066). `transferred` é o que as divisões ativas
  das entradas do mês já transferiram para ela, e `already_spent`, o que
  elas descontaram dela pelas saídas desde a entrada (AD-065).
- Conta de cada categoria (AD-068): num pote com mais de uma conta, cada
  categoria tem a conta dela (`account`: a escolhida ou a primeira).
  `accounts_split` diz, por conta, o que cabe nela no mês (`amount`: nas
  contas a mais, a soma do previsto das categorias dela; na primeira, o
  valor do pote menos essas somas, sem ficar abaixo de zero) e o que já
  chegou nela (`received`: as transferências das divisões ativas das
  entradas do mês para ela, mais as entradas do mês com destino no pote que
  caíram nela).
- No rascunho, o previsto de cada categoria é o ajuste do mês, quando
  existe; senão, o maior valor entre a média do mês (`padroes.medias`,
  PMES-35) e a soma dos certos, mais os gastos planejados (PMES-36, AD-063).
  A média é recalculada a cada mês; o ajuste vale só no mês dele (PMES-37).
- A origem do previsto é `ajuste` com ajuste do mês (no aplicado, com a
  Rota diferente do calculado), `certos` quando os certos passam da média,
  `media` com média e `sem_media` sem nenhum dos dois (PMES-53).
- `last_month` traz o limite da Rota da categoria no mês anterior quando ele
  é diferente do previsto; usá-lo é o mesmo ajuste do mês (PMES-38, PMES-39).
- `apply_preview` conta as Rotas que aplicar vai criar e as que vai
  atualizar (PMES-48).
- `first_time` vale enquanto o assistente não foi concluído, nenhum mês tem
  entradas confirmadas e o mapa não tem linha (PMES-40, PMES-44).
- Cada parte mostra o valor, a soma dos previstos das categorias dela, o
  livre (valor menos previsto) e o excesso, quando o previsto passa do valor.
- As categorias "Fora dos potes" com previsto maior que zero vêm num grupo
  próprio, fora do livre das partes (PMES-32); as "A distribuir" vêm em
  `to_distribute`, com a sugestão de parte (PMES-16, PMES-17).

Aplicação nas Rotas (PLANO-26 a PLANO-30, AD-058):

- Aplicar grava, sob a trava do `PlanoDoMes`, a Rota do mês de cada
  categoria que está num pote com previsto maior que zero (AD-066: "A
  distribuir" e "Fora dos potes" não viram Rota), com o limite igual ao
  previsto, e
  apaga os ajustes do rascunho, que deixam de valer. Daí em diante, a Rota é
  o previsto: editar a Rota na tela de Rotas muda o plano (PLANO-29).
- Uma categoria planejada que foi a zero tem a Rota do mês excluída
  (PLANO-30): no rascunho, a que tem ajuste do mês igual a zero; no
  aplicado, a que tem a Rota com limite zero. As Rotas das demais
  categorias ficam como estão (PLANO-27).
- Aplicar de novo grava os mesmos limites, sem Rota repetida, porque a Rota
  é única por categoria e mês (PLANO-28).

Ajuste do previsto e gastos planejados (PLANO-24, PLANO-35, PLANO-37):

- No rascunho, o ajuste grava o previsto final da categoria só naquele mês,
  sem mudar a média dos meses seguintes; no aplicado, grava o limite da Rota, e o ajuste a
  zero exclui a Rota (PLANO-30).
- O gasto planejado soma no previsto da categoria só no mês dele. Incluir
  ou excluir um gasto planejado soma ou subtrai no ajuste do rascunho,
  quando existe, e no limite da Rota do aplicado, excluindo a Rota que
  chega a zero (PLANO-30).

Realizado e desvio no mês atual (PLANO-32 a PLANO-34):

- O realizado de cada categoria é o gasto da Rota dela no mês: as despesas
  de `regras.despesas` (sem as pendentes nem os ajustes de saldo) da
  categoria e das subcategorias dela, como em `BudgetService`.
- O desvio é o realizado menos o previsto, em percentual sobre o previsto
  (D-09); a parte soma o realizado das categorias e calcula o desvio sobre a
  soma dos previstos. Com previsto zero, o desvio é nulo.
- Fora do mês atual, realizado e desvio vêm nulos.
"""
import logging
from decimal import Decimal

from django.db import transaction
from django.db.models import Min, Q, Sum
from django.utils import timezone
from django.db.models.functions import Coalesce

from accounts.faturas import mes_anterior, mes_seguinte
from budgets.models import Budget
from core.texto import normalizar
from core.valores import dinheiro
from reports import regras
from transactions.classes import mapa_de_classes
from transactions.models import RecurringTransaction, Transaction
from transactions.recorrencias import datas_no_intervalo

from . import entradas, padroes, plano, repetidos
from .calculo import dividir
from .models import (
    CategoriaNaParte, GastoPlanejado, GestaoDoSalario, ItemDaDivisao, PartilhaDaSaida, PlanoDoMes, PrevistoAjustado,
    RepeticaoDispensada,
)
from .padroes import categorias_principais
from .referencias import historico, referencia_da_classe

logger = logging.getLogger(__name__)

ZERO = Decimal('0.00')
CEM = Decimal('100')

# Categoria com a linha do mapa e a parte nula: "Fora dos potes" (AD-061)
FORA = 'fora'

# Origens do previsto (PMES-53)
MEDIA = 'media'
CERTOS = 'certos'
AJUSTE = 'ajuste'
SEM_MEDIA = 'sem_media'

# Origens dos certos (PLANO-21)
RECORRENTE = 'recurring'
CARTAO_OU_PARCELA = 'card_or_installment'
PENDENTE = 'pending'


def sugestao_inicial(categoria, classe, partes):
    """O id da parte sugerida para a categoria, ou `None` (PLANO-02, PLANO-03)."""
    nome = normalizar(categoria.name)
    for parte in partes:
        if normalizar(parte.nome) == nome:
            return parte.pk
    referencia = referencia_da_classe(classe)
    if referencia:
        for parte in partes:
            if parte.referencia == referencia:
                return parte.pk
    return None


def contas_escolhidas(gestao):
    """`{id da categoria: id da conta escolhida, como texto}` das categorias com conta gravada (AD-068)."""
    if gestao is None:
        return {}
    return {
        categoria: str(conta)
        for categoria, conta in CategoriaNaParte.objects.filter(gestao=gestao, conta__isnull=False)
        .values_list('categoria_id', 'conta_id')
    }


def previsto_nas_contas(linhas, escolhidas, partes):
    """
    `{(id do pote, id da conta a mais como texto): soma do previsto das
    categorias do pote com essa conta}` (AD-068).
    """
    extras = {(parte.pk, str(extra.conta_id)) for parte in partes for extra in parte.contas_extras.all()}
    somas = {}
    for linha in linhas:
        chave = (linha['parte'], escolhidas.get(linha['categoria'].pk))
        if chave in extras:
            somas[chave] = somas.get(chave, ZERO) + linha['previsto']
    return somas


def recebido_nas_contas(lista, destinos, recebidos_das_divisoes):
    """
    `{(id do pote, id da conta como texto): já chegou}` no mês (AD-068): as
    transferências das divisões ativas das entradas para a conta, mais as
    entradas com destino no pote que caíram nela.
    """
    recebidos = dict(recebidos_das_divisoes)
    for transacao in lista:
        destino = destinos.get(transacao.pk)
        if destino is not None and transacao.account_id is not None:
            chave = (destino.pk, str(transacao.account_id))
            recebidos[chave] = recebidos.get(chave, ZERO) + transacao.amount
    return recebidos


def contas_do_pote_em_json(parte, valor, previstos, recebidos):
    """`[{id, name, primary, amount, received}]` do pote, na ordem das contas (AD-068)."""
    contas = plano.contas_em_json(parte)
    if not contas:
        return []
    extras = sum((previstos.get((parte.pk, c['id']), ZERO) for c in contas if not c['primary']), ZERO)
    resultado = []
    for conta in contas:
        if conta['primary']:
            cabe = max(ZERO, (valor if valor is not None else ZERO) - extras)
        else:
            cabe = previstos.get((parte.pk, conta['id']), ZERO)
        recebido = recebidos.get((parte.pk, conta['id']), ZERO)
        resultado.append({**conta, 'amount': dinheiro(cabe), 'received': dinheiro(recebido)})
    return resultado


def _gravadas(gestao):
    if gestao is None:
        return {}
    return dict(CategoriaNaParte.objects.filter(gestao=gestao).values_list('categoria_id', 'parte_id'))


def mapa(usuario, gestao=None, partes=None, categorias=None, gravadas=None):
    """
    `{id da categoria: id da parte | FORA | None}` para cada categoria
    principal de despesa ativa: a parte gravada, "Fora dos potes" ou, sem
    linha, `None` ("A distribuir") (PLANO-01, PMES-15).
    """
    gestao = gestao if gestao is not None else plano.gestao_de(usuario)
    gravadas = gravadas if gravadas is not None else _gravadas(gestao)
    categorias = categorias if categorias is not None else categorias_principais(usuario)
    resultado = {}
    for categoria in categorias:
        if categoria.pk not in gravadas:
            resultado[categoria.pk] = None
        else:
            resultado[categoria.pk] = gravadas[categoria.pk] if gravadas[categoria.pk] is not None else FORA
    return resultado


def sugestoes_de_parte(usuario, gestao=None, partes=None, categorias=None, gravadas=None, classes=None):
    """`{id da categoria "A distribuir": id da parte sugerida | None}` (PLANO-02, PLANO-03, PMES-17)."""
    gestao = gestao if gestao is not None else plano.gestao_de(usuario)
    partes = partes if partes is not None else plano.partes_do_plano(usuario, gestao)
    gravadas = gravadas if gravadas is not None else _gravadas(gestao)
    categorias = categorias if categorias is not None else categorias_principais(usuario)
    sem_linha = [c for c in categorias if c.pk not in gravadas]
    if not sem_linha:
        return {}
    classes = classes if classes is not None else mapa_de_classes(usuario)
    return {c.pk: sugestao_inicial(c, classes.get(c.pk), partes) for c in sem_linha}


@transaction.atomic
def aceitar_sugestoes(usuario):
    """Grava a parte sugerida das categorias "A distribuir" que têm sugestão; devolve quantas (PMES-18)."""
    gestao, _ = GestaoDoSalario.objects.get_or_create(user=usuario)
    gestao = GestaoDoSalario.objects.select_for_update().get(pk=gestao.pk)
    sugestoes = {c: p for c, p in sugestoes_de_parte(usuario, gestao).items() if p is not None}
    CategoriaNaParte.objects.bulk_create(
        [CategoriaNaParte(gestao=gestao, categoria_id=c, parte_id=p) for c, p in sugestoes.items()],
    )
    if sugestoes and gestao.mapa_iniciado_em is None:
        gestao.mapa_iniciado_em = timezone.now()
        gestao.save(update_fields=['mapa_iniciado_em'])
    # Só ids e quantidades (AD-019)
    logger.info('Sugestões de parte aceitas usuario=%s categorias=%s', usuario.pk, len(sugestoes))
    return len(sugestoes)


SEM_CONTA = object()


@transaction.atomic
def mover(usuario, categoria, parte, conta=SEM_CONTA):
    """
    Grava a parte da categoria para todos os meses; `parte` nula é "Fora dos
    potes" (PLANO-04, PMES-20). Com `conta`, grava também a conta da
    categoria no pote, já conferida como uma das contas dele; a primeira
    conta fica gravada como nula (AD-068). Sem `conta`, mudar de pote zera a
    conta, e ficar no mesmo pote a mantém.
    """
    gestao, _ = GestaoDoSalario.objects.get_or_create(user=usuario)
    gestao = GestaoDoSalario.objects.select_for_update().get(pk=gestao.pk)
    atual = CategoriaNaParte.objects.filter(gestao=gestao, categoria=categoria).first()
    if conta is SEM_CONTA:
        mesma = atual is not None and parte is not None and atual.parte_id == parte.pk
        conta_id = atual.conta_id if mesma else None
    else:
        conta_id = conta.pk if conta is not None and parte is not None and conta.pk != parte.conta_id else None
    CategoriaNaParte.objects.update_or_create(
        gestao=gestao, categoria=categoria, defaults={'parte': parte, 'conta_id': conta_id},
    )
    if gestao.mapa_iniciado_em is None:
        gestao.mapa_iniciado_em = timezone.now()
        gestao.save(update_fields=['mapa_iniciado_em'])
    # Só ids (AD-019)
    logger.info('Categoria movida de parte usuario=%s categoria=%s', usuario.pk, categoria.pk)


def meses_planejaveis():
    """`[(ano, mes)]` do mês atual e do seguinte em Brasília (PLANO-25)."""
    ano, mes = regras.mes_atual()
    seguinte, ano_seguinte = mes_seguinte(mes, ano)
    return [(ano, mes), (ano_seguinte, seguinte)]


def total_do_mes(usuario, ano, mes, plano_do_mes=None):
    """
    `(total, origem, entradas)` do mês pelas entradas escolhidas, sugeridas
    ou pelo valor esperado; `(None, None, [])` sem nenhum (AD-060).
    """
    return entradas.total(usuario, ano, mes, plano_do_mes)


def origem_do_certo(transacao):
    """A origem de um certo: recorrente, cartão ou parcela, ou pendente (PLANO-21)."""
    if transacao.recurring_source_id is not None:
        return RECORRENTE
    if transacao.type == 'CREDIT_CARD' or transacao.is_installment or transacao.parent_transaction_id is not None:
        return CARTAO_OU_PARCELA
    return PENDENTE


def certos(usuario, ano, mes):
    """
    `{id da categoria principal: [certo]}` do mês, cada certo com descrição,
    data, valor (`Decimal`) e origem, pela data (PLANO-20, PLANO-21).
    Inclui também ocorrências projetadas de séries recorrentes ativas que ainda
    não foram materializadas no mês.
    """
    inicio, fim = regras.limites_do_mes(ano, mes)
    transacoes = (
        Transaction.objects.filter(
            Q(recurring_source__isnull=False) | Q(is_installment=True) | Q(parent_transaction__isnull=False)
            | Q(status='PENDING'),
            user=usuario, type__in=['EXPENSE', 'CREDIT_CARD'], category__isnull=False,
            report_date__gte=inicio, report_date__lte=fim, is_balance_adjustment=False,
        )
        .annotate(categoria_principal=Coalesce('category__parent_id', 'category_id'))
        .order_by('report_date', 'created_at', 'pk')
    )
    resultado = {}
    for transacao in transacoes:
        resultado.setdefault(transacao.categoria_principal, []).append({
            'id': str(transacao.pk),
            'description': transacao.description,
            'date': transacao.report_date.isoformat(),
            'amount': transacao.amount,
            'origin': origem_do_certo(transacao),
            'status': transacao.status,
        })

    recs_ativas = list(
        RecurringTransaction.objects.filter(
            user=usuario, is_active=True, type='EXPENSE', category__isnull=False,
        ).select_related('category')
    )
    if recs_ativas:
        existentes = set(
            Transaction.objects.filter(
                user=usuario,
                recurring_source__in=recs_ativas,
                date__gte=inicio,
                date__lte=fim,
                is_balance_adjustment=False,
            ).values_list('recurring_source_id', 'date')
        )
        for rec in recs_ativas:
            if rec.category.user_id != usuario.pk:
                continue
            cat_principal = rec.category.parent_id or rec.category_id
            for data_oc in datas_no_intervalo(rec, inicio, fim):
                if (rec.pk, data_oc) in existentes:
                    continue
                resultado.setdefault(cat_principal, []).append({
                    'id': f'recurring-{rec.pk}-{data_oc.isoformat()}',
                    'description': rec.description,
                    'date': data_oc.isoformat(),
                    'amount': rec.amount,
                    'origin': RECORRENTE,
                    'status': 'PROJECTED',
                })

    for lista in resultado.values():
        lista.sort(key=lambda certo: certo['date'])
    return resultado


def _certo_em_json(certo):
    return {
        'id': certo['id'], 'key': certo.get('key'), 'description': certo['description'], 'date': certo['date'],
        'amount': dinheiro(certo['amount']), 'origin': certo['origin'],
    }


def certos_e_repetidos(usuario, ano, mes):
    """Os certos do mês com os gastos que se repetem e ainda não estão lançados, pela data (AD-069)."""
    resultado = {categoria: list(lista) for categoria, lista in certos(usuario, ano, mes).items()}
    for categoria, lista in repetidos.repetidos(usuario, ano, mes).items():
        juntos = resultado.setdefault(categoria, [])
        chaves_projetadas = {
            repetidos.chave(c['description'])
            for c in juntos
            if c.get('origin') == RECORRENTE and c.get('status') == 'PROJECTED'
        }
        novas = [item for item in lista if item.get('key') not in chaves_projetadas]
        if novas:
            juntos.extend(novas)
            juntos.sort(key=lambda certo: certo['date'])
    return resultado


def categorias_do_mes(usuario, plano_do_mes, ano, mes, mapa_do_plano, categorias=None):
    """As categorias principais ativas com a média, os certos, o ajuste, os planejados e o previsto."""
    categorias = categorias if categorias is not None else categorias_principais(usuario)
    medias = padroes.medias(usuario, ano, mes, categorias=categorias)
    pares_atipicos = [
        (categoria.pk, *medias[categoria.pk]['atypical'])
        for categoria in categorias
        if medias[categoria.pk]['atypical']
    ]
    maiores = padroes.maiores_gastos(usuario, pares_atipicos)
    certos_do_mes = certos_e_repetidos(usuario, ano, mes)
    mes_ant, ano_ant = mes_anterior(mes, ano)
    do_mes_anterior = dict(
        Budget.objects.filter(user=usuario, year=ano_ant, month=mes_ant).values_list('category_id', 'amount_limit')
    )
    ajustes, planejados, rotas = {}, {}, None
    if plano_do_mes is not None and plano_do_mes.aplicado_em is not None:
        rotas = dict(
            Budget.objects.filter(user=usuario, year=ano, month=mes).values_list('category_id', 'amount_limit')
        )
    if plano_do_mes is not None:
        ajustes = dict(plano_do_mes.ajustes.values_list('categoria_id', 'valor'))
        for gasto in plano_do_mes.planejados.all():
            planejados.setdefault(gasto.categoria_id, []).append(gasto)
    classes_por_categoria = mapa_de_classes(usuario)
    linhas = []
    for categoria in categorias:
        media = medias[categoria.pk]
        lista = certos_do_mes.get(categoria.pk, [])
        soma_dos_certos = sum((c['amount'] for c in lista), ZERO)
        do_mes = planejados.get(categoria.pk, [])
        soma_dos_planejados = sum((g.valor for g in do_mes), ZERO)
        ajuste = ajustes.get(categoria.pk)
        calculado = max(media['average'], soma_dos_certos) + soma_dos_planejados
        if rotas is not None:
            # Aplicado: a Rota existente (ou o ajuste explícito a zero) é o previsto (AD-058).
            # Categoria nova ou movida depois da aplicação mantém o previsto calculado até aplicar.
            sem_rota = categoria.pk not in rotas and ajuste is None
            if categoria.pk in rotas:
                previsto = rotas[categoria.pk]
            elif ajuste is not None:
                previsto = ajuste
            else:
                previsto = calculado
        elif ajuste is not None:
            sem_rota = False
            previsto = ajuste
        else:
            sem_rota = False
            previsto = calculado
        if ajuste is not None or (rotas is not None and categoria.pk in rotas and previsto != calculado):
            origem = AJUSTE
        elif soma_dos_certos > media['average']:
            origem = CERTOS
        elif media['average'] > 0:
            origem = MEDIA
        else:
            origem = SEM_MEDIA
        anterior = do_mes_anterior.get(categoria.pk)
        linhas.append({
            'categoria': categoria, 'classe': classes_por_categoria.get(categoria.pk),
            'parte': mapa_do_plano.get(categoria.pk), 'media': media,
            # O mês que ficou fora da média, com o maior gasto dele (AD-066)
            'atipico': maiores.get((categoria.pk, *media['atypical'])) if media['atypical'] else None,
            'certos': lista, 'soma_dos_certos': soma_dos_certos, 'planejados': do_mes,
            'ajuste': ajuste, 'previsto': previsto, 'origem': origem, 'sem_rota': sem_rota,
            # O limite da Rota do mês anterior, quando muda o previsto (PMES-38)
            'mes_anterior': (
                {'year': ano_ant, 'month': mes_ant, 'amount': dinheiro(anterior)}
                if anterior is not None and anterior != previsto else None
            ),
        })
    return linhas


def realizado(usuario, ano, mes):
    """`{id da categoria principal: gasto no mês}`, como o gasto das Rotas (PLANO-32)."""
    inicio, fim = regras.limites_do_mes(ano, mes)
    somas = (
        regras.despesas(usuario, inicio, fim).filter(category__isnull=False)
        .annotate(categoria_principal=Coalesce('category__parent_id', 'category_id'))
        .values('categoria_principal').order_by().annotate(total=Sum('amount'))
    )
    return {soma['categoria_principal']: soma['total'] for soma in somas}


def desvio(gasto, previsto):
    """O realizado menos o previsto, em percentual do previsto; nulo sem gasto ou com previsto zero (PLANO-34)."""
    if gasto is None or previsto <= 0:
        return None
    return float(((gasto - previsto) * CEM / previsto).quantize(Decimal('0.01')))


def _realizado_em_json(gasto, previsto):
    return {
        'spent': dinheiro(gasto) if gasto is not None else None,
        'deviation': desvio(gasto, previsto),
    }


def _categoria_em_json(linha):
    classe = linha.get('classe')
    return {
        'category': str(linha['categoria'].pk),
        'category_name': linha['categoria'].name,
        'category_icon': linha['categoria'].icon,
        'category_color': linha['categoria'].color,
        'expense_class': (
            {'id': str(classe.pk), 'name': classe.nome, 'color': classe.cor}
            if classe is not None
            else None
        ),
        'part': str(linha['parte']) if linha['parte'] not in (None, FORA) else None,
        # A conta efetiva da categoria no pote: a escolhida ou a primeira (AD-068)
        'account': linha.get('conta'),
        # A média do mês e os meses que a formam (PMES-35)
        'average': dinheiro(linha['media']['average']),
        'average_months': [{**m, 'spent': dinheiro(m['spent'])} for m in linha['media']['months']],
        'atypical': linha['atipico'],
        'forecast_origin': linha['origem'],
        'last_month': linha['mes_anterior'],
        'certain_total': dinheiro(linha['soma_dos_certos']),
        'certain': [_certo_em_json(c) for c in linha['certos']],
        'planned': [
            {'id': str(g.pk), 'description': g.descricao, 'amount': dinheiro(g.valor)} for g in linha['planejados']
        ],
        'adjusted': dinheiro(linha['ajuste']) if linha['ajuste'] is not None else None,
        'forecast': dinheiro(linha['previsto']),
        'without_budget': linha['sem_rota'],
        **_realizado_em_json(linha['realizado'], linha['previsto']),
    }


def montar(usuario, ano, mes):
    """O corpo de `GET /salary/month-plan/` para o mês (PLANO-14 a PLANO-23, PLANO-32 a PLANO-34)."""
    gestao = plano.gestao_de(usuario)
    corpo = {
        'year': ano, 'month': mes,
        'editable': (ano, mes) in meses_planejaveis(),
        'is_current_month': (ano, mes) == regras.mes_atual(),
        'has_plan': bool(gestao and gestao.plano_salvo),
        'applied': False,
        'applied_at': None,
        'first_time': False,
    }
    if not corpo['has_plan']:
        return corpo
    corpo['first_time'] = primeira_vez(gestao)
    partes = plano.partes_do_plano(usuario, gestao)
    plano_do_mes = PlanoDoMes.objects.filter(gestao=gestao, ano=ano, mes=mes).first()
    if plano_do_mes is not None and plano_do_mes.aplicado_em is not None:
        corpo['applied'] = True
        corpo['applied_at'] = plano_do_mes.aplicado_em.isoformat()
    total, origem, do_total = total_do_mes(usuario, ano, mes, plano_do_mes)
    destinos = entradas.destinos_do_total(usuario, ano, mes, origem, do_total, partes)
    a_dividir = total_a_dividir(total, origem, do_total, destinos)
    valores = valores_dos_potes(partes, a_dividir, do_total, destinos)
    transferidos, ja_gastos, transferidos_nas_contas, tem_divisoes_ativas, transferido_sem_pote = dividido_aos_potes(
        do_total,
    )
    categorias = categorias_principais(usuario)
    gravadas = _gravadas(gestao)
    mapa_do_plano = mapa(usuario, gestao, partes, categorias=categorias, gravadas=gravadas)
    linhas = categorias_do_mes(usuario, plano_do_mes, ano, mes, mapa_do_plano, categorias=categorias)
    # A conta de cada categoria e o que cabe e já chegou em cada conta do pote (AD-068)
    escolhidas = contas_escolhidas(gestao)
    previstos_nas_contas = previsto_nas_contas(linhas, escolhidas, partes)
    recebidos = recebido_nas_contas(do_total, destinos, transferidos_nas_contas)
    potes_por_id = {parte.pk: parte for parte in partes}
    for linha in linhas:
        pote = potes_por_id.get(linha['parte'])
        linha['conta'] = plano.conta_da_categoria(pote, escolhidas.get(linha['categoria'].pk)) if pote else None
    sugestoes = sugestoes_de_parte(usuario, gestao, partes, categorias=categorias, gravadas=gravadas)
    nomes_das_partes = {parte.pk: parte.nome for parte in partes}
    primeira_gravacao = gestao.mapa_iniciado_em
    if primeira_gravacao is None:
        primeira_gravacao = CategoriaNaParte.objects.filter(gestao=gestao).aggregate(primeira=Min('gravada_em'))['primeira']
    gastos = realizado(usuario, ano, mes) if corpo['is_current_month'] else None
    for linha in linhas:
        linha['realizado'] = gastos.get(linha['categoria'].pk, ZERO) if gastos is not None else None

    def soma_do_realizado(lista):
        return sum((linha['realizado'] for linha in lista), ZERO) if gastos is not None else None

    corpo_das_partes = []
    for parte in partes:
        das_categorias = [linha for linha in linhas if linha['parte'] == parte.pk]
        previsto = sum((linha['previsto'] for linha in das_categorias), ZERO)
        media_historica = sum((linha['media']['average'] for linha in das_categorias), ZERO)
        valor = valores.get(parte.pk)
        if valor is not None and valor > ZERO and media_historica > ZERO:
            adherence_delta = valor - media_historica
            if media_historica > valor * Decimal('1.15'):
                adherence_status = 'tight'
            elif media_historica < valor * Decimal('0.80'):
                adherence_status = 'slack'
            else:
                adherence_status = 'aligned'
        else:
            adherence_delta = None
            adherence_status = None
        corpo_das_partes.append({
            'id': str(parte.pk),
            'name': parte.nome,
            'amount': dinheiro(valor) if valor is not None else None,
            'forecast_total': dinheiro(previsto),
            'free': dinheiro(valor - previsto) if valor is not None else None,
            'excess': dinheiro(max(ZERO, previsto - valor)) if valor is not None else None,
            # Aderência do pote à média real de 3 meses (0 queries extras)
            'historical_average': dinheiro(media_historica),
            'adherence_status': adherence_status,
            'adherence_delta': dinheiro(adherence_delta) if adherence_delta is not None else None,
            # As contas do pote e o que as divisões das entradas do mês já
            # transferiram para ele ou descontaram dele pelas saídas (AD-065, AD-066)
            'accounts': plano.contas_em_json(parte),
            'accounts_split': contas_do_pote_em_json(parte, valor, previstos_nas_contas, recebidos),
            'transferred': dinheiro(transferidos.get(parte.pk, ZERO)),
            # Os certos das categorias do pote, já dentro do previsto (AD-069)
            'committed': dinheiro(sum((linha['soma_dos_certos'] for linha in das_categorias), ZERO)),
            'already_spent': dinheiro(ja_gastos.get(parte.pk, ZERO)),
            **_realizado_em_json(soma_do_realizado(das_categorias), previsto),
            'categories': [_categoria_em_json(linha) for linha in das_categorias],
        })
    fora = [linha for linha in linhas if linha['parte'] == FORA]
    sem_parte = [linha for linha in fora if linha['previsto'] > 0]
    # Com previsto primeiro, cada grupo por nome (PMES-16)
    a_distribuir = sorted(
        (linha for linha in linhas if linha['parte'] is None), key=lambda linha: linha['previsto'] <= 0,
    )

    def a_distribuir_em_json(linha):
        sugerida = sugestoes.get(linha['categoria'].pk)
        return {
            **_categoria_em_json(linha),
            'suggested_part': {'id': str(sugerida), 'name': nomes_das_partes[sugerida]} if sugerida else None,
            # Criada depois da primeira gravação do mapa (PMES-23)
            'is_new': primeira_gravacao is not None and linha['categoria'].created_at > primeira_gravacao,
        }

    previsto_sem_parte = sum((linha['previsto'] for linha in sem_parte), ZERO)
    esperado = (
        dinheiro(plano_do_mes.valor_esperado)
        if plano_do_mes is not None and plano_do_mes.valor_esperado is not None else None
    )
    # O que já tem dono no mês e o dinheiro em conta (AD-069, AD-070)
    comprometido = comprometido_do_mes(usuario, ano, mes, linhas, nomes_das_partes, total)
    comprometido['accounts'] = dinheiro_em_conta(usuario, gestao, do_total, total, comprometido)
    return {
        **corpo,
        'total': dinheiro(total) if total is not None else None,
        'total_origin': origem,
        # As entradas que formam o total (PMES-07, PMES-08)
        'incomes': entradas.entradas_em_json(usuario, ano, mes, origem, do_total, partes, destinos=destinos),
        'incomes_confirmed': origem == entradas.ENTRADAS,
        'suggested_income_ids': [str(t.pk) for t in do_total] if origem == entradas.SUGESTAO else [],
        # O que passa pelas regras do plano: as entradas "Dividir" ou o valor esperado (AD-066)
        'incomes_split_total': dinheiro(a_dividir) if a_dividir is not None else None,
        # Só dica, nunca o total (PMES-13)
        'salary_average': historico(usuario)['salary_average'],
        'expected_amount': esperado,
        # O valor esperado deixa de contar quando o mês tem entradas (PMES-12)
        'expected_ignored': esperado is not None and origem == entradas.ENTRADAS,
        'parts': corpo_das_partes,
        'unassigned': {
            'forecast_total': dinheiro(previsto_sem_parte),
            **_realizado_em_json(soma_do_realizado(sem_parte), previsto_sem_parte),
            'categories': [_categoria_em_json(linha) for linha in sem_parte],
            # Fora do grupo e do total (PLANO-23), mas na tela para receber parte, padrão ou planejado
            'without_forecast': [_categoria_em_json(linha) for linha in fora if linha['previsto'] <= 0],
        },
        # Sem escolha gravada: fora de todos os potes até o usuário escolher (PMES-15 a PMES-17, PMES-23)
        'to_distribute': [a_distribuir_em_json(linha) for linha in a_distribuir],
        'suggestions_count': sum(1 for p in sugestoes.values() if p is not None),
        'apply_preview': previa_da_aplicacao(usuario, ano, mes, linhas),
        'has_active_divisions': tem_divisoes_ativas,
        'unlinked_transferred': dinheiro(transferido_sem_pote),
        'committed': comprometido,
    }


def comprometido_do_mes(usuario, ano, mes, linhas, nomes_das_partes, total):
    """
    O dinheiro comprometido do mês (AD-069): os certos de cada categoria, com
    os que se repetem, e as despesas pendentes sem categoria, pela data, com
    a situação e o pote de cada um, e as somas.
    """
    hoje = regras.hoje()
    lista = []
    for linha in linhas:
        pote = linha['parte'] if em_pote(linha) else None
        for certo in linha['certos']:
            lista.append((certo, linha['categoria'], pote))
    lista.extend((certo, None, None) for certo in repetidos.pendentes_sem_categoria(usuario, ano, mes))
    lista.sort(key=lambda item: (item[0]['date'], item[0]['description']))
    somas = {'total': ZERO, repetidos.PAGO: ZERO, 'a_pagar': ZERO, repetidos.REPETE: ZERO, 'fora': ZERO}
    atrasados = 0
    itens = []
    for certo, categoria, pote in lista:
        situacao = repetidos.situacao(certo, hoje)
        valor = certo['amount']
        somas['total'] += valor
        if certo['origin'] == repetidos.REPETE:
            somas[repetidos.REPETE] += valor
        elif situacao == repetidos.PAGO:
            somas[repetidos.PAGO] += valor
        else:
            somas['a_pagar'] += valor
        if pote is None:
            somas['fora'] += valor
        atrasados += situacao == repetidos.ATRASADO
        itens.append({
            **_certo_em_json(certo),
            'status': situacao,
            'category': str(categoria.pk) if categoria else None,
            'category_name': categoria.name if categoria else None,
            'part': {'id': str(pote), 'name': nomes_das_partes[pote]} if pote else None,
        })
    return {
        'total': dinheiro(somas['total']),
        'paid': dinheiro(somas[repetidos.PAGO]),
        'to_pay': dinheiro(somas['a_pagar']),
        'repeats': dinheiro(somas[repetidos.REPETE]),
        'outside': dinheiro(somas['fora']),
        'late_count': atrasados,
        'free': dinheiro(total - somas['total']) if total is not None else None,
        'items': itens,
    }


def dinheiro_em_conta(usuario, gestao, do_total, total, comprometido):
    """
    O dinheiro em conta no comprometido (AD-070): cada conta ativa com o
    saldo, o salário do mês que caiu nela e se entra na soma; a soma das
    marcadas, sem o salário, e o não comprometido com elas.
    """
    fora = set(gestao.contas_fora_da_soma.values_list('pk', flat=True))
    salario_na_conta = {}
    for transacao in do_total:
        if transacao.status == 'COMPLETED' and transacao.account_id is not None:
            salario_na_conta[transacao.account_id] = salario_na_conta.get(transacao.account_id, ZERO) + transacao.amount
    contas = list(usuario.accounts.filter(is_active=True).order_by('name', 'pk'))
    marcadas = [conta for conta in contas if conta.pk not in fora]
    saldo = sum((conta.balance for conta in marcadas), ZERO)
    salario = sum((salario_na_conta.get(conta.pk, ZERO) for conta in marcadas), ZERO)
    ainda_vai_sair = Decimal(comprometido['to_pay']) + Decimal(comprometido['repeats'])
    return {
        'show': gestao.mostrar_contas,
        'balance': dinheiro(saldo),
        'salary': dinheiro(salario),
        'balance_without_salary': dinheiro(saldo - salario),
        'free': dinheiro((total or ZERO) + saldo - salario - ainda_vai_sair),
        'included_count': len(marcadas),
        'items': [
            {
                'id': str(conta.pk), 'name': conta.name, 'institution': conta.institution, 'color': conta.color,
                'balance': dinheiro(conta.balance), 'salary': dinheiro(salario_na_conta.get(conta.pk, ZERO)),
                'included': conta.pk not in fora,
            }
            for conta in contas
        ],
    }


@transaction.atomic
def escolher_contas(usuario, mostrar, contas=None):
    """
    Liga ou desliga o dinheiro em conta no comprometido e, com `contas`,
    grava as que entram na soma: as outras ativas ficam fora (AD-070).
    """
    gestao, _ = GestaoDoSalario.objects.get_or_create(user=usuario)
    gestao.mostrar_contas = mostrar
    gestao.save(update_fields=['mostrar_contas', 'atualizada_em'])
    if contas is not None:
        marcadas = {conta.pk for conta in contas}
        gestao.contas_fora_da_soma.set(usuario.accounts.filter(is_active=True).exclude(pk__in=marcadas))
    # Só ids e quantidades (AD-019)
    logger.info(
        'Dinheiro em conta %s usuario=%s contas=%s', 'ligado' if mostrar else 'desligado', usuario.pk,
        len(contas) if contas is not None else '-',
    )


@transaction.atomic
def dispensar_repeticao(usuario, chave, categoria, repete):
    """
    "Não repete mais" grava a dispensa do gasto que se repete; `repete`
    verdadeiro a desfaz (AD-069).
    """
    gestao, _ = GestaoDoSalario.objects.get_or_create(user=usuario)
    if repete:
        RepeticaoDispensada.objects.filter(gestao=gestao, chave=chave, categoria=categoria).delete()
    else:
        RepeticaoDispensada.objects.update_or_create(gestao=gestao, chave=chave, categoria=categoria)
    # Só ids (AD-019)
    logger.info('Repetição %s usuario=%s categoria=%s', 'retomada' if repete else 'dispensada', usuario.pk, categoria.pk)


def total_a_dividir(total, origem, lista, destinos):
    """
    O que passa pelas regras do plano (AD-066): a soma das entradas
    "Dividir"; sem entradas, o valor esperado inteiro; sem nada, `None`.
    """
    if total is None:
        return None
    if origem in (entradas.ENTRADAS, entradas.SUGESTAO):
        return sum((t.amount for t in lista if destinos.get(t.pk) is None), ZERO)
    return total


def valores_dos_potes(partes, a_dividir, lista, destinos):
    """
    `{id do pote: valor}`: as regras do plano sobre `a_dividir`, os fixos
    primeiro (AD-056), mais as entradas "Tudo para" cada pote (AD-066).
    """
    if a_dividir is None:
        return {}
    valores = {item.parte.pk: item.valor for item in dividir(a_dividir, partes).itens}
    for transacao in lista:
        destino = destinos.get(transacao.pk)
        if destino is not None:
            valores[destino.pk] = valores.get(destino.pk, ZERO) + transacao.amount
    return valores


def dividido_aos_potes(lista):
    """
    `({id do pote: transferido}, {id do pote: já gasto}, {(id do pote, id
    da conta como texto): transferido}, tem_divisoes_ativas, transferido_sem_pote)`
    das divisões ativas das entradas: o transferido soma os itens que geraram
    transação, pelo valor menos as saídas descontadas neles, por pote e por
    conta (um pote pode ter um item por conta, AD-068); o já gasto soma as
    saídas descontadas de cada pote, com ou sem transferência (AD-065, AD-066);
    `transferido_sem_pote` soma as transferências ativas cuja parte foi
    apagada (ex.: troca de modelo).
    """
    from .models import DivisaoDoSalario

    refs = [t.pk for t in lista]
    if not refs:
        return {}, {}, {}, False, ZERO
    tem_ativas = DivisaoDoSalario.objects.filter(recebimento_ref__in=refs, desfeita_em__isnull=True).exists()
    itens = list(
        ItemDaDivisao.objects.filter(
            divisao__recebimento_ref__in=refs, divisao__desfeita_em__isnull=True,
        ).values_list('pk', 'parte_id', 'valor', 'transfer_id', 'transacao_saida_id', 'conta_id')
    )
    if not itens:
        return {}, {}, {}, tem_ativas, ZERO
    gastos = dict(
        PartilhaDaSaida.objects.filter(item_id__in=[item[0] for item in itens])
        .values('item_id').order_by().annotate(soma=Sum('valor')).values_list('item_id', 'soma')
    )
    transferidos, ja_gastos, nas_contas = {}, {}, {}
    sem_pote = ZERO
    for pk, parte, valor, transfer_id, saida_id, conta_id in itens:
        gasto = gastos.get(pk, ZERO)
        if parte is not None:
            ja_gastos[parte] = ja_gastos.get(parte, ZERO) + gasto
        # A transferência apagada fora da Partilha não conta (AD-067)
        if transfer_id is not None and saida_id is not None:
            transferido = max(ZERO, valor - gasto)
            if parte is None:
                sem_pote += transferido
            else:
                transferidos[parte] = transferidos.get(parte, ZERO) + transferido
                if conta_id is not None:
                    chave = (parte, str(conta_id))
                    nas_contas[chave] = nas_contas.get(chave, ZERO) + transferido
    return transferidos, ja_gastos, nas_contas, tem_ativas, sem_pote


def primeira_vez(gestao):
    """Sem assistente concluído, sem entradas confirmadas em nenhum mês e sem mapa (PMES-40)."""
    return (
        gestao.assistente_concluido_em is None
        and not gestao.planos_do_mes.filter(entradas_confirmadas_em__isnull=False).exists()
        and not gestao.categorias_nas_partes.exists()
    )


def em_pote(linha):
    """Se a categoria está num pote: "A distribuir" e "Fora dos potes" não viram Rota (AD-066)."""
    return linha['parte'] not in (None, FORA)


def previa_da_aplicacao(usuario, ano, mes, linhas):
    """`{create, update}`: as Rotas que aplicar vai criar e as que vai atualizar, só das categorias em potes (PMES-48, AD-066)."""
    com_rota = set(Budget.objects.filter(user=usuario, year=ano, month=mes).values_list('category_id', flat=True))
    com_previsto = [linha['categoria'].pk for linha in linhas if em_pote(linha) and linha['previsto'] > 0]
    atualizar = sum(1 for categoria in com_previsto if categoria in com_rota)
    return {'create': len(com_previsto) - atualizar, 'update': atualizar}


def concluir_assistente(usuario):
    """Marca o assistente da primeira vez como concluído, só na primeira chamada (PMES-44, PMES-45)."""
    gestao, _ = GestaoDoSalario.objects.get_or_create(user=usuario)
    if gestao.assistente_concluido_em is None:
        gestao.assistente_concluido_em = timezone.now()
        gestao.save(update_fields=['assistente_concluido_em'])
        # Só ids (AD-019)
        logger.info('Assistente do plano concluído usuario=%s', usuario.pk)


@transaction.atomic
def aplicar(usuario, ano, mes):
    """Grava as Rotas do mês pelo previsto de cada categoria que está num pote (PLANO-26 a PLANO-30, AD-066)."""
    gestao = GestaoDoSalario.objects.get(user=usuario)
    PlanoDoMes.objects.get_or_create(gestao=gestao, ano=ano, mes=mes)
    plano_do_mes = PlanoDoMes.objects.select_for_update().get(gestao=gestao, ano=ano, mes=mes)
    aplicado = plano_do_mes.aplicado_em is not None
    partes = plano.partes_do_plano(usuario, gestao)
    linhas = categorias_do_mes(usuario, plano_do_mes, ano, mes, mapa(usuario, gestao, partes))
    gravadas = excluidas = 0
    # Só as categorias em potes viram Rota (AD-066)
    for linha in filter(em_pote, linhas):
        categoria = linha['categoria']
        if linha['previsto'] > 0:
            Budget.objects.update_or_create(
                user=usuario, category=categoria, month=mes, year=ano,
                defaults={'amount_limit': linha['previsto']},
            )
            gravadas += 1
        elif aplicado or linha['ajuste'] is not None:
            excluidas += Budget.objects.filter(user=usuario, category=categoria, month=mes, year=ano).delete()[0]
    plano_do_mes.ajustes.all().delete()
    plano_do_mes.aplicado_em = timezone.now()
    plano_do_mes.save(update_fields=['aplicado_em'])
    # Só ids e quantidades (AD-019)
    logger.info(
        'Plano do mês aplicado usuario=%s mes=%s-%s rotas=%s excluidas=%s', usuario.pk, ano, mes, gravadas, excluidas,
    )
    return plano_do_mes


def _plano_do_mes_travado(usuario, ano, mes):
    """O `PlanoDoMes` do mês, criado se preciso, sob `select_for_update`."""
    gestao, _ = GestaoDoSalario.objects.get_or_create(user=usuario)
    PlanoDoMes.objects.get_or_create(gestao=gestao, ano=ano, mes=mes)
    return PlanoDoMes.objects.select_for_update().get(gestao=gestao, ano=ano, mes=mes)


@transaction.atomic
def informar_valor_esperado(usuario, ano, mes, valor):
    """Grava o valor esperado do mês, o total quando o mês não tem entradas (PLANO-17, PMES-12)."""
    plano_do_mes = _plano_do_mes_travado(usuario, ano, mes)
    plano_do_mes.valor_esperado = valor
    plano_do_mes.save(update_fields=['valor_esperado'])
    # Só ids (AD-019)
    logger.info('Valor esperado do mês informado usuario=%s mes=%s-%s', usuario.pk, ano, mes)


def _gravar_rota(usuario, categoria, ano, mes, limite):
    """Grava o limite da Rota do mês; limite zero ou menor exclui a Rota (PLANO-30)."""
    if limite > 0:
        Budget.objects.update_or_create(
            user=usuario, category=categoria, month=mes, year=ano, defaults={'amount_limit': limite},
        )
    else:
        Budget.objects.filter(user=usuario, category=categoria, month=mes, year=ano).delete()


def _somar_na_rota(usuario, categoria, ano, mes, diferenca, plano_do_mes=None):
    rota = Budget.objects.select_for_update().filter(user=usuario, category=categoria, month=mes, year=ano).first()
    novo = (rota.amount_limit if rota is not None else ZERO) + diferenca
    _gravar_rota(usuario, categoria, ano, mes, novo)
    if plano_do_mes is not None:
        if novo > 0:
            PrevistoAjustado.objects.filter(plano=plano_do_mes, categoria=categoria).delete()
        else:
            PrevistoAjustado.objects.update_or_create(plano=plano_do_mes, categoria=categoria, defaults={'valor': ZERO})


def _somar_no_ajuste(plano_do_mes, categoria, diferenca):
    ajuste = PrevistoAjustado.objects.filter(plano=plano_do_mes, categoria=categoria).first()
    if ajuste is not None:
        ajuste.valor = max(ZERO, ajuste.valor + diferenca)
        ajuste.save(update_fields=['valor'])


@transaction.atomic
def ajustar(usuario, ano, mes, categoria, valor):
    """Grava o previsto da categoria só no mês (PLANO-24); no aplicado, na Rota (AD-058)."""
    plano_do_mes = _plano_do_mes_travado(usuario, ano, mes)
    if plano_do_mes.aplicado_em is not None:
        _gravar_rota(usuario, categoria, ano, mes, valor)
        if valor > 0:
            PrevistoAjustado.objects.filter(plano=plano_do_mes, categoria=categoria).delete()
        else:
            PrevistoAjustado.objects.update_or_create(plano=plano_do_mes, categoria=categoria, defaults={'valor': ZERO})
    else:
        PrevistoAjustado.objects.update_or_create(plano=plano_do_mes, categoria=categoria, defaults={'valor': valor})
    # Só ids (AD-019)
    logger.info('Previsto ajustado usuario=%s categoria=%s mes=%s-%s', usuario.pk, categoria.pk, ano, mes)


@transaction.atomic
def incluir_planejado(usuario, ano, mes, categoria, descricao, valor):
    """Inclui um gasto só daquele mês no previsto da categoria (PLANO-35)."""
    plano_do_mes = _plano_do_mes_travado(usuario, ano, mes)
    gasto = GastoPlanejado.objects.create(plano=plano_do_mes, descricao=descricao, categoria=categoria, valor=valor)
    if plano_do_mes.aplicado_em is not None:
        _somar_na_rota(usuario, categoria, ano, mes, valor, plano_do_mes=plano_do_mes)
    else:
        _somar_no_ajuste(plano_do_mes, categoria, valor)
    # Só ids (AD-019)
    logger.info('Gasto planejado incluído usuario=%s gasto=%s', usuario.pk, gasto.pk)
    return gasto


@transaction.atomic
def excluir_planejado(usuario, gasto):
    """Tira o gasto planejado do previsto e, no aplicado, da Rota (PLANO-37, PLANO-30)."""
    plano_do_mes = PlanoDoMes.objects.select_for_update().get(pk=gasto.plano_id, gestao__user=usuario)
    categoria, valor = gasto.categoria, gasto.valor
    gasto.delete()
    if plano_do_mes.aplicado_em is not None:
        _somar_na_rota(usuario, categoria, plano_do_mes.ano, plano_do_mes.mes, -valor, plano_do_mes=plano_do_mes)
    else:
        _somar_no_ajuste(plano_do_mes, categoria, -valor)
    # Só ids (AD-019)
    logger.info('Gasto planejado excluído usuario=%s plano=%s', usuario.pk, plano_do_mes.pk)
