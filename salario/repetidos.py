"""
Gastos que se repetem todo mês e o dinheiro comprometido do mês (AD-069).

Gasto que se repete:

- Janela: os mesmos 3 meses completos da média (`padroes.janela`). Os
  gastos são os de `regras.despesas` com categoria, agrupados pela chave da
  descrição (`chave`: sem acento, sem caixa e sem a marca de parcela, como
  "(3/5)") e pela categoria principal.
- Um grupo se repete quando aparece uma vez só em cada mês em que aparece,
  em pelo menos 2 meses da janela, incluindo o mais recente, com cada valor
  a no máximo 10% do último. Grupo com mais de um gasto no mesmo mês (o
  supermercado) não se repete.
- A parcela que já foi a última (`n/n`) não se repete; a seguinte leva o
  número seguinte na descrição. No mês seguinte ao atual, o último gasto do
  grupo pode ser o lançado no mês atual, em qualquer status.
- No mês planejado, o gasto esperado vem no dia mediano dos meses em que
  apareceu, com o último valor. Ele sai da lista quando o mês já tem uma
  despesa ou compra no cartão da mesma chave e categoria principal, em
  qualquer status: aí ele é aquele lançamento.
- Só os meses a partir do atual têm gastos que se repetem; os passados só
  mostram o que aconteceu.
- "Não repete mais" grava `RepeticaoDispensada`; o grupo volta se aparecer
  um gasto dele depois da dispensa.

Comprometido do mês: os certos de cada categoria (`planejamento.certos`) e
os gastos que se repetem, mais as despesas pendentes sem categoria, cada um
com a situação: `paid` (efetivado), `pending`, `expected` (vai se repetir) e
`late` (pendente ou esperado com a data já passada).
"""
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models.functions import Coalesce
from django.utils import timezone

from accounts.faturas import dia_no_mes
from core.datas import BRASILIA
from core.texto import normalizar
from reports import regras
from transactions.models import Transaction

from .models import RepeticaoDispensada
from .padroes import janela

ZERO = Decimal('0.00')
MESES_COM_O_GASTO = 2
# Cada valor do grupo fica a no máximo essa fração do último
TOLERANCIA = Decimal('0.10')
# "(3/5)", "3/5" ou "- 3/5" no fim da descrição
PARCELA = re.compile(r'[\s\-(]*(\d{1,3})\s*/\s*(\d{1,3})\s*\)?\s*$')

# Situações do comprometido
PAGO = 'paid'
PENDENTE = 'pending'
ESPERADO = 'expected'
ATRASADO = 'late'
# Origem do certo que vem de um gasto que se repete
REPETE = 'repeat'


def parcela(descricao):
    """`(número, total)` da marca de parcela no fim da descrição, ou `None`."""
    achado = PARCELA.search(descricao or '')
    if achado is None:
        return None
    numero, total = int(achado.group(1)), int(achado.group(2))
    return (numero, total) if 0 < numero <= total else None


def sem_parcela(descricao):
    """A descrição sem a marca de parcela do fim."""
    return PARCELA.sub('', descricao or '').strip() if parcela(descricao) else (descricao or '').strip()


def chave(descricao):
    """A chave do grupo: a descrição sem parcela, sem acento, sem caixa e com espaços simples."""
    return ' '.join(normalizar(sem_parcela(descricao)).split())


def _proxima_descricao(descricao):
    """A descrição do próximo mês: a parcela seguinte, quando tem marca de parcela."""
    marca = parcela(descricao)
    if marca is None:
        return descricao
    return f'{sem_parcela(descricao)} ({marca[0] + 1}/{marca[1]})'


def _parecidos(valores, ultimo):
    return all(abs(valor - ultimo) <= ultimo * TOLERANCIA for valor in valores)


def _lancados(usuario, inicio, fim):
    """As despesas e compras no cartão com categoria entre `inicio` e `fim`, em qualquer status, pela data."""
    return (
        Transaction.objects.filter(
            user=usuario, type__in=['EXPENSE', 'CREDIT_CARD'], category__isnull=False,
            report_date__gte=inicio, report_date__lte=fim, is_balance_adjustment=False,
        )
        .annotate(categoria_principal=Coalesce('category__parent_id', 'category_id'))
        .order_by('report_date', 'created_at', 'pk')
    )


def _por_chave(transacoes):
    """`{(chave, categoria principal): última transação}`."""
    return {(chave(t.description), t.categoria_principal): t for t in transacoes}


def repetidos(usuario, ano, mes):
    """
    `{id da categoria principal: [certo]}` dos gastos que vão se repetir no
    mês, cada um com `key`, descrição, data esperada, valor e a origem
    `repeat`, pela data. Vazio nos meses antes do atual.
    """
    if (ano, mes) < regras.mes_atual():
        return {}
    meses = janela(ano, mes)
    inicio = regras.limites_do_mes(*meses[0])[0]
    fim = regras.limites_do_mes(*meses[-1])[1]
    grupos = defaultdict(lambda: defaultdict(list))
    historico = (
        regras.despesas(usuario, inicio, fim).filter(category__isnull=False)
        .annotate(categoria_principal=Coalesce('category__parent_id', 'category_id'))
        .order_by('report_date', 'created_at', 'pk')
    )
    for transacao in historico:
        data = transacao.report_date
        grupos[(chave(transacao.description), transacao.categoria_principal)][(data.year, data.month)].append(transacao)
    inicio_do_mes = regras.limites_do_mes(ano, mes)[0]
    ja_no_mes = _por_chave(_lancados(usuario, inicio_do_mes, regras.limites_do_mes(ano, mes)[1]))
    # Entre a janela e o mês planejado: o mês atual, quando se planeja o seguinte
    depois_da_janela = _por_chave(_lancados(usuario, fim + timedelta(days=1), inicio_do_mes - timedelta(days=1)))
    dispensas = {
        (dispensa.chave, dispensa.categoria_id): timezone.localtime(dispensa.dispensada_em, BRASILIA).date()
        for dispensa in RepeticaoDispensada.objects.filter(gestao__user=usuario)
    }
    resultado = {}
    for (chave_do_grupo, categoria), por_mes in grupos.items():
        if not chave_do_grupo or (chave_do_grupo, categoria) in ja_no_mes:
            continue
        if meses[-1] not in por_mes or len(por_mes) < MESES_COM_O_GASTO:
            continue
        if any(len(lista) > 1 for lista in por_mes.values()):
            continue
        gastos = [lista[0] for _, lista in sorted(por_mes.items())]
        ultimo = gastos[-1]
        if not _parecidos([g.amount for g in gastos], ultimo.amount):
            continue
        ultimo = depois_da_janela.get((chave_do_grupo, categoria), ultimo)
        marca = parcela(ultimo.description)
        if marca is not None and marca[0] >= marca[1]:
            continue
        dispensada = dispensas.get((chave_do_grupo, categoria))
        if dispensada is not None and ultimo.report_date <= dispensada:
            continue
        dias = sorted(g.report_date.day for g in gastos)
        resultado.setdefault(categoria, []).append({
            'id': None,
            'key': chave_do_grupo,
            'description': _proxima_descricao(ultimo.description),
            'date': dia_no_mes(ano, mes, dias[(len(dias) - 1) // 2]).isoformat(),
            'amount': ultimo.amount,
            'origin': REPETE,
        })
    for lista in resultado.values():
        lista.sort(key=lambda certo: (certo['date'], certo['description']))
    return resultado


def situacao(certo, hoje):
    """A situação de um certo no comprometido: pago, pendente, esperado ou atrasado."""
    if certo['origin'] == REPETE:
        return ATRASADO if certo['date'] < hoje.isoformat() else ESPERADO
    if certo.get('status') == 'COMPLETED':
        return PAGO
    return ATRASADO if certo['date'] < hoje.isoformat() else PENDENTE


def pendentes_sem_categoria(usuario, ano, mes):
    """As despesas e compras no cartão pendentes do mês sem categoria, como certos."""
    inicio, fim = regras.limites_do_mes(ano, mes)
    return [
        {
            'id': str(t.pk), 'description': t.description, 'date': t.report_date.isoformat(),
            'amount': t.amount, 'origin': 'pending', 'status': t.status,
        }
        for t in Transaction.objects.filter(
            user=usuario, type__in=['EXPENSE', 'CREDIT_CARD'], status='PENDING', category__isnull=True,
            report_date__gte=inicio, report_date__lte=fim, is_balance_adjustment=False,
        ).order_by('report_date', 'created_at', 'pk')
    ]
