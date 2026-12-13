from datetime import timedelta
from decimal import Decimal

from rest_framework import status

from accounts.models import CreditCardInvoice
from budgets.models import Budget
from core.datas import hoje
from tests.permissoes.base import liberacao_de_testes
from tests.saldo.base import SaldoTestCase
from transactions.models import Category, Transaction

URL_ACTION_CENTER = '/api/reports/action-center/'


class ActionCenterTests(SaldoTestCase):

    def setUp(self):
        super().setUp()
        liberacao_de_testes(True)

    def tearDown(self):
        liberacao_de_testes(True)
        super().tearDown()

    def test_retorna_pendencias_fatura_rotas_e_isolamento(self):
        data_hoje = hoje()
        # Pendência vencida do usuário A
        self.lancar(
            self.a.conta, 'EXPENSE', '120.00',
            status='PENDING', date=data_hoje - timedelta(days=1),
            description='Internet vencida',
        )
        # Pendência futura (não entra)
        self.lancar(
            self.a.conta, 'EXPENSE', '90.00',
            status='PENDING', date=data_hoje + timedelta(days=4),
            description='Conta futura',
        )
        # Pendência de outro usuário (não vaza)
        self.lancar(
            self.b.conta, 'EXPENSE', '500.00',
            status='PENDING', usuario=self.b.usuario, date=data_hoje,
            description='Pendência de B',
        )

        # Fatura vencendo em 2 dias
        CreditCardInvoice.objects.create(
            card=self.a.cartao,
            month=data_hoje.month,
            year=data_hoje.year,
            status='CLOSED',
            total_amount=Decimal('450.00'),
            closing_date=data_hoje - timedelta(days=5),
            due_date=data_hoje + timedelta(days=2),
        )

        # Rotas do mês: Mercado estourada e Lazer com folga
        Budget.objects.create(
            user=self.a.usuario, category=self.a.despesa,
            month=data_hoje.month, year=data_hoje.year,
            amount_limit=Decimal('200.00'),
        )
        lazer = Category.objects.create(user=self.a.usuario, name='Lazer', type='EXPENSE')
        Budget.objects.create(
            user=self.a.usuario, category=lazer,
            month=data_hoje.month, year=data_hoje.year,
            amount_limit=Decimal('300.00'),
        )
        self.lancar(
            self.a.conta, 'EXPENSE', '260.00',
            status='COMPLETED', date=data_hoje, category=self.a.despesa,
            description='Compra mercado',
        )

        resposta = self.cliente.get(URL_ACTION_CENTER)

        self.assertEqual(resposta.status_code, status.HTTP_200_OK, resposta.data)
        dados = resposta.data

        self.assertEqual(dados['pending_transactions']['count'], 1)
        self.assertEqual(dados['pending_transactions']['total_amount'], '120.00')
        self.assertEqual(dados['pending_transactions']['items'][0]['description'], 'Internet vencida')
        self.assertEqual(dados['pending_transactions']['items'][0]['overdue_days'], 1)

        self.assertEqual(len(dados['upcoming_invoices']), 1)
        self.assertEqual(dados['upcoming_invoices'][0]['card_name'], self.a.cartao.name)
        self.assertEqual(dados['upcoming_invoices'][0]['total_amount'], '450.00')

        self.assertEqual(len(dados['over_limit_budgets']), 1)
        self.assertEqual(dados['over_limit_budgets'][0]['category_name'], self.a.despesa.name)
        self.assertEqual(dados['over_limit_budgets'][0]['over_amount'], '60.00')
        self.assertEqual(dados['best_slack_budget']['category_name'], 'Lazer')
        self.assertEqual(dados['best_slack_budget']['remaining_amount'], '300.00')
        self.assertEqual(dados['days_without_entry'], 0)
        self.assertGreaterEqual(dados['total_actions'], 3)
