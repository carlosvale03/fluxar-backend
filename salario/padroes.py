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
- Não existe padrão salvo nem recusa: a média é recalculada a cada mês, e o
  painel "Padrões de gasto" só a mostra (PMES-54, PMES-55).
"""
from decimal import ROUND_CEILING, Decimal

from django.db.models import Min, Sum
from django.db.models.functions import Coalesce

from accounts.faturas import dia_no_mes, mes_anterior
from core.valores import CENTAVO, dinheiro
from reports import regras
from transactions.models import Category, Transaction

from .models import CategoriaNaParte

ZERO = Decimal('0.00')
MESES_DA_MEDIA = 3
MESES_COM_GASTO_PARA_A_MEDIA = 2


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


def medias(usuario, ano, mes):
    """
    `{id da categoria principal: {average, months, spent_months}}` do mês
    planejado: a média do mês (zero sem gasto suficiente), o gasto de cada mês
    da janela e em quantos deles houve gasto (PMES-35).
    """
    meses = _meses_com_historico(usuario, ano, mes)
    gastos = _gastos_por_mes(usuario, meses)
    minimo = MESES_COM_GASTO_PARA_A_MEDIA if len(meses) >= MESES_DA_MEDIA else len(meses)
    resultado = {}
    for categoria in categorias_principais(usuario):
        do_mes = [{'year': a, 'month': m, 'spent': gastos.get((categoria.pk, a, m), ZERO)} for a, m in meses]
        com_gasto = sum(1 for item in do_mes if item['spent'] > 0)
        media = ZERO
        if meses and com_gasto >= minimo:
            media = arredondar(sum((item['spent'] for item in do_mes), ZERO) / len(meses))
        resultado[categoria.pk] = {'average': media, 'months': do_mes, 'spent_months': com_gasto}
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
