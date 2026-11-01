"""
Padrões de gasto por categoria (PLANO-07 a PLANO-13).

- Média: o gasto mensal de cada categoria principal de despesa nos 3 últimos
  meses completos pela `report_date`, com as subcategorias somadas na
  principal e o mês sem gasto contando zero (PLANO-08). Os gastos são os de
  `regras.despesas`, sem os ajustes de saldo (REL-03). Quem tem menos
  histórico usa os meses que existem (`referencias.meses_do_historico`,
  SALARIO-56).
- Sugestão: categoria principal de despesa ativa, sem padrão salvo, com gasto
  em pelo menos 2 dos 3 meses, ou em todos com menos de 3 (PLANO-07,
  PLANO-13); o valor é a média arredondada para cima no real inteiro.
- Recusa: guarda a média do momento; a categoria volta a ser sugerida quando
  a média muda mais de 20% sobre ela (PLANO-12).
- O padrão salvo nunca muda sozinho: a média atual vai ao lado (PLANO-11).
"""
import logging
from decimal import ROUND_CEILING, Decimal

from django.db.models import Sum
from django.db.models.functions import Coalesce

from core.valores import CENTAVO, dinheiro
from reports import regras
from transactions.models import Category

from .models import PadraoDeGasto, SugestaoRecusada
from .referencias import MESES_DO_HISTORICO, meses_do_historico

logger = logging.getLogger(__name__)

ZERO = Decimal('0.00')
MESES_COM_GASTO_PARA_SUGERIR = 2
# Variação da média que faz uma recusa deixar de valer (PLANO-12)
VARIACAO_DA_RECUSA = Decimal('0.20')


def categorias_principais(usuario):
    """As categorias principais de despesa ativas do usuário, por nome."""
    return list(
        Category.objects.filter(user=usuario, type='EXPENSE', is_active=True, parent__isnull=True).order_by('name')
    )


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


def _resumo(usuario):
    """`(quantidade de meses, {categoria: soma}, {categoria: meses com gasto})` da janela."""
    meses = meses_do_historico(usuario)
    somas, meses_com_gasto = {}, {}
    for (categoria, _ano, _mes), valor in _gastos_por_mes(usuario, meses).items():
        somas[categoria] = somas.get(categoria, ZERO) + valor
        if valor > 0:
            meses_com_gasto[categoria] = meses_com_gasto.get(categoria, 0) + 1
    return len(meses), somas, meses_com_gasto


def medias_por_categoria(usuario):
    """`{categoria principal: média mensal}` na janela do histórico (PLANO-08)."""
    quantidade, somas, _ = _resumo(usuario)
    if not quantidade:
        return {}
    return {categoria: soma / quantidade for categoria, soma in somas.items()}


def meses_com_gasto(usuario):
    """`{categoria principal: em quantos meses da janela teve gasto}` (PLANO-07, PLANO-13)."""
    return _resumo(usuario)[2]


def valor_sugerido(media):
    """A média arredondada para cima no real inteiro (PLANO-08)."""
    return media.to_integral_value(rounding=ROUND_CEILING).quantize(CENTAVO)


def recusa_vale(media_na_recusa, media):
    """Se a recusa ainda vale: a média não mudou mais de 20% sobre a da recusa (PLANO-12)."""
    return abs(media.quantize(CENTAVO) - media_na_recusa) <= media_na_recusa * VARIACAO_DA_RECUSA


def sugestoes(usuario):
    """As sugestões de padrão, por nome da categoria (PLANO-07, PLANO-12, PLANO-13)."""
    quantidade, somas, com_gasto = _resumo(usuario)
    if not quantidade:
        return []
    minimo = MESES_COM_GASTO_PARA_SUGERIR if quantidade >= MESES_DO_HISTORICO else quantidade
    com_padrao = set(PadraoDeGasto.objects.filter(user=usuario).values_list('categoria_id', flat=True))
    recusas = dict(SugestaoRecusada.objects.filter(user=usuario).values_list('categoria_id', 'media_na_recusa'))
    lista = []
    for categoria in categorias_principais(usuario):
        if categoria.pk in com_padrao or com_gasto.get(categoria.pk, 0) < minimo:
            continue
        media = somas[categoria.pk] / quantidade
        if categoria.pk in recusas and recusa_vale(recusas[categoria.pk], media):
            continue
        lista.append({
            'categoria': categoria, 'media': media, 'valor': valor_sugerido(media),
            'meses_com_gasto': com_gasto[categoria.pk],
        })
    return lista


def salvar(usuario, categoria, valor):
    """Cria ou atualiza o padrão da categoria (PLANO-09)."""
    padrao, _ = PadraoDeGasto.objects.update_or_create(
        user=usuario, categoria=categoria, defaults={'valor': valor},
    )
    # Só ids (AD-019)
    logger.info('Padrão de gasto salvo usuario=%s categoria=%s', usuario.pk, categoria.pk)
    return padrao


def excluir(usuario, categoria):
    """Apaga o padrão da categoria, se existir."""
    PadraoDeGasto.objects.filter(user=usuario, categoria=categoria).delete()


def recusar(usuario, categoria):
    """Recusa a sugestão da categoria, guardando a média do momento (PLANO-12)."""
    media = medias_por_categoria(usuario).get(categoria.pk, ZERO)
    SugestaoRecusada.objects.update_or_create(
        user=usuario, categoria=categoria, defaults={'media_na_recusa': media.quantize(CENTAVO)},
    )


def padroes_em_json(usuario):
    """
    Os padrões salvos das categorias ativas, com a média atual ao lado
    (PLANO-11), e as sugestões (PLANO-07).
    """
    quantidade, somas, _ = _resumo(usuario)

    def media(categoria_id):
        return somas.get(categoria_id, ZERO) / quantidade if quantidade else ZERO

    salvos = (
        PadraoDeGasto.objects.filter(
            user=usuario, categoria__is_active=True, categoria__type='EXPENSE', categoria__parent__isnull=True,
        )
        .select_related('categoria').order_by('categoria__name')
    )
    return {
        'months_used': quantidade,
        'patterns': [
            {
                'category': str(padrao.categoria_id), 'category_name': padrao.categoria.name,
                'value': dinheiro(padrao.valor), 'average': dinheiro(media(padrao.categoria_id)),
            }
            for padrao in salvos
        ],
        'suggestions': [
            {
                'category': str(s['categoria'].pk), 'category_name': s['categoria'].name,
                'suggested_value': dinheiro(s['valor']), 'average': dinheiro(s['media']),
                'months_with_spending': s['meses_com_gasto'],
            }
            for s in sugestoes(usuario)
        ],
    }
