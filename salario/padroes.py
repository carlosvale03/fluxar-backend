"""
Média do mês por categoria (PMES-35, PMES-54, AD-063).

- Janela: os 3 últimos meses completos antes do mês planejado e já
  encerrados no calendário de Brasília (AD-008); para o mês seguinte ao
  atual, a mesma janela do atual. Quem tem menos histórico usa os meses que
  existem desde o mês da primeira transação (SALARIO-56).
- Média: o gasto mensal de cada categoria principal de despesa na janela,
  pela `report_date`, com as subcategorias somadas na principal e o mês sem
  gasto contando zero, arredondado para cima no real inteiro. Os gastos são
  os de `regras.despesas`, sem os ajustes de saldo (REL-03).
- A média só vale com gasto em pelo menos 2 meses da janela, ou em todos
  com menos de 3 meses de histórico; nos outros casos é zero.
- Mês atípico (AD-066): com os 3 meses na janela e a mediana dos gastos
  mensais maior que zero, o mês com gasto acima de 3 vezes a mediana fica
  fora da média, que passa a ser sobre os outros meses, com a mesma regra
  de meses com gasto e o mesmo arredondamento. O mês fica marcado com
  `excluded`, e o plano do mês mostra o maior gasto da categoria nele.
- Não existe padrão salvo nem recusa: a média é recalculada a cada mês, e o
  painel "Padrões de gasto" só a mostra (PMES-54, PMES-55).
"""
from decimal import ROUND_CEILING, Decimal

from django.db.models import Min, Q, Sum
from django.db.models.functions import Coalesce

from accounts.faturas import dia_no_mes, mes_anterior
from core.valores import CENTAVO, dinheiro
from reports import regras
from transactions.models import Category, Transaction

from .models import CategoriaNaParte

ZERO = Decimal('0.00')
MESES_DA_MEDIA = 3
MESES_COM_GASTO_PARA_A_MEDIA = 2
# O mês com gasto acima dessa vez a mediana fica fora da média (AD-066)
VEZES_A_MEDIANA = 3


def categorias_principais(usuario):
    """As categorias principais de despesa ativas do usuário, por nome."""
    return list(
        Category.objects.filter(user=usuario, type='EXPENSE', is_active=True, parent__isnull=True).order_by('name')
    )


def janela(ano, mes):
    """
    `[(ano, mes)]` dos 3 meses completos antes do mês planejado e já
    encerrados, do mais antigo ao mais recente (PMES-35).
    """
    ano, mes = min((ano, mes), regras.mes_atual())
    mes_ant, ano_ant = mes_anterior(mes, ano)
    return regras.meses_do_calendario(dia_no_mes(ano_ant, mes_ant, 1), MESES_DA_MEDIA)


def _meses_com_historico(usuario, ano, mes):
    """Os meses da janela a partir do mês da primeira transação (SALARIO-56)."""
    primeira = Transaction.objects.filter(
        user=usuario, is_balance_adjustment=False,
    ).aggregate(primeira=Min('report_date'))['primeira']
    if primeira is None:
        return []
    return [(a, m) for a, m in janela(ano, mes) if (a, m) >= (primeira.year, primeira.month)]


def _gastos_por_mes(usuario, meses):
    """`{(categoria principal, ano, mes): soma}` dos gastos nos `meses`."""
    if not meses:
        return {}
    inicio = regras.limites_do_mes(*meses[0])[0]
    fim = regras.limites_do_mes(*meses[-1])[1]
    somas = (
        regras.despesas(usuario, inicio, fim).filter(category__isnull=False)
        .annotate(categoria_principal=Coalesce('category__parent_id', 'category_id'))
        .values('categoria_principal', 'report_date__year', 'report_date__month')
        .order_by()
        .annotate(total=Sum('amount'))
    )
    return {
        (soma['categoria_principal'], soma['report_date__year'], soma['report_date__month']): soma['total']
        for soma in somas
    }


def arredondar(media):
    """A média arredondada para cima no real inteiro (PMES-35)."""
    return media.to_integral_value(rounding=ROUND_CEILING).quantize(CENTAVO)


def mes_atipico(do_mes):
    """
    O item do mês com gasto acima de 3 vezes a mediana dos 3 meses, quando a
    mediana é maior que zero, ou `None` (AD-066).
    """
    if len(do_mes) != MESES_DA_MEDIA:
        return None
    mediana = sorted(item['spent'] for item in do_mes)[MESES_DA_MEDIA // 2]
    if mediana <= 0:
        return None
    maior = max(do_mes, key=lambda item: item['spent'])
    return maior if maior['spent'] > VEZES_A_MEDIANA * mediana else None


def medias(usuario, ano, mes, categorias=None):
    """
    `{id da categoria principal: {average, months, spent_months, atypical}}`
    do mês planejado: a média do mês (zero sem gasto suficiente), o gasto de
    cada mês da janela, com `excluded` no mês atípico, em quantos dos meses
    da média houve gasto e o `(ano, mes)` atípico ou `None` (PMES-35, AD-066).
    """
    categorias = categorias if categorias is not None else categorias_principais(usuario)
    meses = _meses_com_historico(usuario, ano, mes)
    gastos = _gastos_por_mes(usuario, meses)
    minimo = MESES_COM_GASTO_PARA_A_MEDIA if len(meses) >= MESES_DA_MEDIA else len(meses)
    resultado = {}
    for categoria in categorias:
        do_mes = [
            {'year': a, 'month': m, 'spent': gastos.get((categoria.pk, a, m), ZERO), 'excluded': False}
            for a, m in meses
        ]
        atipico = mes_atipico(do_mes)
        if atipico is not None:
            atipico['excluded'] = True
        da_media = [item for item in do_mes if not item['excluded']]
        com_gasto = sum(1 for item in da_media if item['spent'] > 0)
        media = ZERO
        if da_media and com_gasto >= minimo:
            media = arredondar(sum((item['spent'] for item in da_media), ZERO) / len(da_media))
        resultado[categoria.pk] = {
            'average': media, 'months': do_mes, 'spent_months': com_gasto,
            'atypical': (atipico['year'], atipico['month']) if atipico is not None else None,
        }
    return resultado


def maiores_gastos(usuario, pares):
    """
    Batch de `maior_gasto`: recebe `[(categoria_id, ano, mes)]` e devolve
    `{(categoria_id, ano, mes): {year, month, description, amount} | None}`
    em uma consulta por mês distinto (no máximo 3), eliminando N+1.
    """
    if not pares:
        return {}
    por_mes = {}
    for categoria_id, ano, mes in pares:
        por_mes.setdefault((ano, mes), set()).add(categoria_id)
    resultado = {}
    for (ano, mes), categorias_ids in por_mes.items():
        inicio, fim = regras.limites_do_mes(ano, mes)
        transacoes = (
            regras.despesas(usuario, inicio, fim)
            .filter(Q(category_id__in=categorias_ids) | Q(category__parent_id__in=categorias_ids))
            .annotate(categoria_principal=Coalesce('category__parent_id', 'category_id'))
            .order_by('-amount', 'report_date', 'pk')
        )
        for t in transacoes:
            chave = (t.categoria_principal, ano, mes)
            if chave not in resultado:
                resultado[chave] = {
                    'year': ano, 'month': mes, 'description': t.description, 'amount': dinheiro(t.amount),
                }
    return resultado


def consulta(usuario, ano, mes):
    """
    O corpo do painel "Padrões de gasto": a média, os meses e o pote de cada
    categoria (PMES-54). `part` nulo com `outside` falso é "A distribuir";
    com `outside` verdadeiro, "Fora dos potes" (AD-061).
    """
    linhas = CategoriaNaParte.objects.filter(gestao__user=usuario).select_related('parte')
    potes = {linha.categoria_id: {'id': str(linha.parte_id), 'name': linha.parte.nome} for linha in linhas if linha.parte_id}
    fora = {linha.categoria_id for linha in linhas if linha.parte_id is None}
    das_categorias = medias(usuario, ano, mes)
    return {
        'months': [{'year': a, 'month': m} for a, m in _meses_com_historico(usuario, ano, mes)],
        'categories': [
            {
                'category': str(categoria.pk), 'category_name': categoria.name,
                'part': potes.get(categoria.pk),
                'outside': categoria.pk in fora,
                'average': dinheiro(das_categorias[categoria.pk]['average']),
                'months': [
                    {**item, 'spent': dinheiro(item['spent'])} for item in das_categorias[categoria.pk]['months']
                ],
            }
            for categoria in categorias_principais(usuario)
        ],
    }
