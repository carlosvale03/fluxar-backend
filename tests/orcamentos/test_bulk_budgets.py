from datetime import date
from decimal import Decimal

from rest_framework import status

from budgets.models import Budget
from tests.permissoes.base import liberacao_de_testes
from tests.saldo.base import SaldoTestCase
from transactions.models import Category


class BulkBudgetsTests(SaldoTestCase):

    def setUp(self):
        super().setUp()
        liberacao_de_testes(True)

    def tearDown(self):
        liberacao_de_testes(True)
        super().tearDown()

    def test_suggestions_calcula_media_ultimos_3_meses_e_retorna_limite_atual(self):
        # Gastos nos 3 meses anteriores a 09/2026: 06/2026, 07/2026 e 08/2026 (total = 600 -> média = 200.00)
        self.lancar(self.a.conta, 'EXPENSE', '150.00', date=date(2026, 6, 10), category=self.a.despesa)
        self.lancar(self.a.conta, 'EXPENSE', '300.00', date=date(2026, 7, 10), category=self.a.despesa)
        self.lancar(self.a.conta, 'EXPENSE', '150.00', date=date(2026, 8, 10), category=self.a.despesa)

        Budget.objects.create(
            user=self.a.usuario, category=self.a.despesa,
            month=9, year=2026, amount_limit=Decimal('450.00'),
        )

        resposta = self.cliente.get('/api/budgets/suggestions/?month=9&year=2026')
        self.assertEqual(resposta.status_code, status.HTTP_200_OK, resposta.data)

        item = next(i for i in resposta.data['items'] if i['category_id'] == str(self.a.despesa.pk))
        self.assertEqual(item['avg_3m'], '200.00')
        self.assertEqual(item['current_limit'], '450.00')

    def test_bulk_upsert_cria_e_atualiza_rotas_do_mes(self):
        lazer = Category.objects.create(user=self.a.usuario, name='Lazer', type='EXPENSE')
        Budget.objects.create(
            user=self.a.usuario, category=self.a.despesa,
            month=9, year=2026, amount_limit=Decimal('200.00'),
        )

        resposta = self.cliente.post(
            '/api/budgets/bulk-upsert/',
            {
                'month': 9,
                'year': 2026,
                'items': [
                    {'category_id': str(self.a.despesa.pk), 'amount_limit': '350.00'},
                    {'category_id': str(lazer.pk), 'amount_limit': '180.00'},
                ],
            },
            format='json',
        )

        self.assertEqual(resposta.status_code, status.HTTP_200_OK, resposta.data)
        self.assertEqual(resposta.data, {'created_count': 1, 'updated_count': 1})
        self.assertEqual(
            Budget.objects.get(user=self.a.usuario, category=self.a.despesa, month=9, year=2026).amount_limit,
            Decimal('350.00'),
        )
        self.assertEqual(
            Budget.objects.get(user=self.a.usuario, category=lazer, month=9, year=2026).amount_limit,
            Decimal('180.00'),
        )

    def test_reallocate_transfere_limite_e_impede_origem_negativa(self):
        lazer = Category.objects.create(user=self.a.usuario, name='Lazer', type='EXPENSE')
        orc_lazer = Budget.objects.create(
            user=self.a.usuario, category=lazer,
            month=9, year=2026, amount_limit=Decimal('300.00'),
        )
        orc_mercado = Budget.objects.create(
            user=self.a.usuario, category=self.a.despesa,
            month=9, year=2026, amount_limit=Decimal('200.00'),
        )

        ok = self.cliente.post(
            '/api/budgets/reallocate/',
            {
                'source_budget_id': str(orc_lazer.pk),
                'target_budget_id': str(orc_mercado.pk),
                'amount': '120.00',
            },
            format='json',
        )
        self.assertEqual(ok.status_code, status.HTTP_200_OK, ok.data)
        self.assertEqual(ok.data, {'source_limit': '180.00', 'target_limit': '320.00'})

        excesso = self.cliente.post(
            '/api/budgets/reallocate/',
            {
                'source_budget_id': str(orc_lazer.pk),
                'target_budget_id': str(orc_mercado.pk),
                'amount': '500.00',
            },
            format='json',
        )
        self.assertEqual(excesso.status_code, status.HTTP_400_BAD_REQUEST)
        orc_lazer.refresh_from_db()
        self.assertEqual(orc_lazer.amount_limit, Decimal('180.00'))
