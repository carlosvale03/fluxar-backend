"""
Central de ações do dia (`GET /api/reports/action-center/`).

Reúne pendências vencidas/de hoje, faturas próximas, rotas acima do limite
(com sugestão de folga), salários aguardando Partilha e dias sem lançamento
usando poucas consultas agregadas.
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce

from accounts.models import CreditCardInvoice
from budgets.models import Budget
from core.datas import BRASILIA, hoje
from core.travas import acesso
from core.valores import dinheiro
from reports import regras
from salario import divisao as salario_divisao
from transactions.models import Transaction
from transactions.recorrencias import materializar_recorrencias


def construir_action_center(usuario):
    data_hoje = hoje()
    decisao = acesso(usuario)
    if decisao.livre or decisao.recurso_liberado('transacoes_recorrentes'):
        materializar_recorrencias(usuario=usuario, data_hoje=data_hoje)

    # 1. Transações pendentes vencendo hoje ou atrasadas
    qs_pendentes = (
        Transaction.objects.filter(
            user=usuario,
            status='PENDING',
            type__in=('EXPENSE', 'INCOME'),
            date__lte=data_hoje,
            is_balance_adjustment=False,
        )
        .select_related('account')
        .order_by('date', 'created_at')
    )
    resumo_pendentes = qs_pendentes.aggregate(
        total_count=Count('pk'),
        total_sum=Coalesce(Sum('amount'), Decimal('0.00')),
    )
    itens_pendentes = [
        {
            'id': str(t.pk),
            'description': t.description,
            'amount': dinheiro(t.amount),
            'date': t.date.isoformat(),
            'type': t.type,
            'account_name': t.account.name if t.account_id else None,
            'overdue_days': max(0, (data_hoje - t.date).days),
            'is_recurring': bool(t.recurring_source_id),
            'recurring_id': str(t.recurring_source_id) if t.recurring_source_id else None,
        }
        for t in qs_pendentes[:8]
    ]
    pending_transactions = {
        'count': resumo_pendentes['total_count'],
        'total_amount': dinheiro(resumo_pendentes['total_sum']),
        'items': itens_pendentes,
    }

    # 1b. Lançamentos recorrentes gerados para os próximos 7 dias
    qs_proximos_recorrentes = (
        Transaction.objects.filter(
            user=usuario,
            status='PENDING',
            recurring_source__isnull=False,
            type__in=('EXPENSE', 'INCOME'),
            date__gt=data_hoje,
            date__lte=data_hoje + timedelta(days=7),
            is_balance_adjustment=False,
        )
        .select_related('account')
        .order_by('date', 'created_at')
    )
    resumo_proximos = qs_proximos_recorrentes.aggregate(
        total_count=Count('pk'),
        total_sum=Coalesce(Sum('amount'), Decimal('0.00')),
    )
    itens_proximos_recorrentes = [
        {
            'id': str(t.pk),
            'recurring_id': str(t.recurring_source_id),
            'description': t.description,
            'amount': dinheiro(t.amount),
            'date': t.date.isoformat(),
            'type': t.type,
            'account_name': t.account.name if t.account_id else None,
            'days_until': (t.date - data_hoje).days,
        }
        for t in qs_proximos_recorrentes[:8]
    ]
    upcoming_recurring = {
        'count': resumo_proximos['total_count'],
        'total_amount': dinheiro(resumo_proximos['total_sum']),
        'items': itens_proximos_recorrentes,
    }

    # 2. Faturas fechando ou vencendo em breve
    upcoming_invoices = []
    if decisao.livre or decisao.recurso_liberado('cartoes'):
        faturas = (
            CreditCardInvoice.objects.filter(
                card__user=usuario,
                card__is_active=True,
                status__in=('OPEN', 'CLOSED', 'OVERDUE'),
                total_amount__gt=Decimal('0.00'),
            )
            .filter(
                Q(due_date__gte=data_hoje - timedelta(days=7), due_date__lte=data_hoje + timedelta(days=5))
                | Q(closing_date__gte=data_hoje - timedelta(days=2), closing_date__lte=data_hoje + timedelta(days=5))
            )
            .select_related('card')
            .order_by('due_date')[:6]
        )
        for fat in faturas:
            upcoming_invoices.append({
                'id': str(fat.pk),
                'card_id': str(fat.card_id),
                'card_name': fat.card.name,
                'total_amount': dinheiro(fat.total_amount),
                'closing_date': fat.closing_date.isoformat(),
                'due_date': fat.due_date.isoformat(),
                'status': fat.status,
                'days_to_due': (fat.due_date - data_hoje).days,
                'days_to_close': (fat.closing_date - data_hoje).days,
            })

    # 3. Rotas acima do limite e melhor folga disponível para remanejamento
    over_limit_budgets = []
    best_slack_budget = None
    if decisao.livre or decisao.recurso_liberado('orcamentos'):
        orcamentos = list(
            Budget.objects.filter(user=usuario, year=data_hoje.year, month=data_hoje.month)
            .select_related('category')
            .order_by('category__name')
        )
        if orcamentos:
            inicio, fim = regras.limites_do_mes(data_hoje.year, data_hoje.month)
            gastos_qs = (
                regras.despesas(usuario.pk, inicio, fim)
                .values('category_id', 'category__parent_id')
                .annotate(total=Coalesce(Sum('amount'), Decimal('0.00')))
            )
            gasto_direto = {}
            gasto_por_pai = {}
            for row in gastos_qs:
                cat_id = row['category_id']
                pai_id = row['category__parent_id']
                tot = row['total'] or Decimal('0.00')
                if cat_id:
                    gasto_direto[cat_id] = gasto_direto.get(cat_id, Decimal('0.00')) + tot
                if pai_id:
                    gasto_por_pai[pai_id] = gasto_por_pai.get(pai_id, Decimal('0.00')) + tot

            melhor_folga = Decimal('0.00')
            for orc in orcamentos:
                gasto = gasto_direto.get(orc.category_id, Decimal('0.00')) + gasto_por_pai.get(
                    orc.category_id, Decimal('0.00')
                )
                limite_valor = orc.amount_limit or Decimal('0.00')
                if gasto > limite_valor:
                    excesso = gasto - limite_valor
                    pct = float(round((gasto / limite_valor) * 100, 1)) if limite_valor > 0 else 100.0
                    over_limit_budgets.append({
                        'id': str(orc.pk),
                        'category_id': str(orc.category_id),
                        'category_name': orc.category.name,
                        'limit_amount': dinheiro(limite_valor),
                        'spent_amount': dinheiro(gasto),
                        'over_amount': dinheiro(excesso),
                        'usage_pct': pct,
                    })
                elif limite_valor > gasto:
                    folga = limite_valor - gasto
                    if folga > melhor_folga:
                        melhor_folga = folga
                        best_slack_budget = {
                            'id': str(orc.pk),
                            'category_name': orc.category.name,
                            'remaining_amount': dinheiro(folga),
                        }

            over_limit_budgets.sort(key=lambda b: Decimal(b['over_amount']), reverse=True)

    # 4. Salários recebidos aguardando Partilha
    salary_pending = {'count': 0, 'total_amount': '0.00', 'first_id': None}
    if decisao.livre or decisao.recurso_liberado('gestao_do_salario'):
        try:
            recebimentos = list(salario_divisao.pendentes(usuario))
            if recebimentos:
                soma_salarios = sum((r.amount for r in recebimentos), Decimal('0.00'))
                salary_pending = {
                    'count': len(recebimentos),
                    'total_amount': dinheiro(soma_salarios),
                    'first_id': str(recebimentos[0].pk),
                }
        except Exception:
            pass

    # 5. Dias sem registrar lançamento
    ultima_criacao = (
        Transaction.objects.filter(user=usuario, is_balance_adjustment=False)
        .order_by('-created_at')
        .values_list('created_at', flat=True)
        .first()
    )
    if ultima_criacao is not None:
        ultima_data = ultima_criacao.astimezone(BRASILIA).date()
        days_without_entry = max(0, (data_hoje - ultima_data).days)
    else:
        days_without_entry = None

    total_actions = (
        pending_transactions['count']
        + upcoming_recurring['count']
        + len(upcoming_invoices)
        + len(over_limit_budgets)
        + (1 if salary_pending['count'] > 0 else 0)
        + (1 if days_without_entry is not None and days_without_entry >= 3 else 0)
    )

    return {
        'pending_transactions': pending_transactions,
        'upcoming_recurring': upcoming_recurring,
        'upcoming_invoices': upcoming_invoices,
        'over_limit_budgets': over_limit_budgets,
        'best_slack_budget': best_slack_budget,
        'salary_pending': salary_pending,
        'days_without_entry': days_without_entry,
        'total_actions': total_actions,
    }
