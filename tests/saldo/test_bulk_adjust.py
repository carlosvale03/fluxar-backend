from decimal import Decimal

from rest_framework import status

from tests.saldo.base import SaldoTestCase
from transactions.models import Transaction

URL_BULK_ADJUST = '/api/accounts/bulk-adjust-balance/'


class BulkAdjustBalanceTests(SaldoTestCase):

    def test_ajusta_duas_contas_e_ignora_sem_diferenca(self):
        payload = {
            'adjustments': [
                {'account_id': str(self.a.conta.pk), 'new_balance': '1250.00'},
                {'account_id': str(self.a.poupanca.pk), 'new_balance': '0.00'},
                {'account_id': str(self.a.cofrinho.pk), 'new_balance': '300.50'},
            ]
        }

        resposta = self.cliente.post(URL_BULK_ADJUST, payload, format='json')

        self.assertEqual(resposta.status_code, status.HTTP_201_CREATED, resposta.data)
        self.assertEqual(resposta.data, {'adjusted_count': 2, 'unchanged_count': 1})
        self.assertEqual(self.saldo(self.a.conta), Decimal('1250.00'))
        self.assertEqual(self.saldo(self.a.poupanca), Decimal('0.00'))
        self.assertEqual(self.saldo(self.a.cofrinho), Decimal('300.50'))
        self.assertEqual(
            Transaction.objects.filter(user=self.a.usuario, is_balance_adjustment=True).count(),
            2,
        )

    def test_recusa_conta_de_outro_usuario_atomicamente(self):
        payload = {
            'adjustments': [
                {'account_id': str(self.a.conta.pk), 'new_balance': '1500.00'},
                {'account_id': str(self.b.conta.pk), 'new_balance': '200.00'},
            ]
        }

        resposta = self.cliente.post(URL_BULK_ADJUST, payload, format='json')

        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.saldo(self.a.conta), Decimal('1000.00'))
        self.assertEqual(self.saldo(self.b.conta), Decimal('1000.00'))
        self.assertEqual(
            Transaction.objects.filter(user=self.a.usuario, is_balance_adjustment=True).count(),
            0,
        )
