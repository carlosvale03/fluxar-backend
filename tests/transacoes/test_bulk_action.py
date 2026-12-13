from decimal import Decimal

from rest_framework import status

from tests.permissoes.base import liberacao_de_testes
from tests.saldo.base import SaldoTestCase
from transactions.models import Category, Transaction

URL_BULK_ACTION = '/api/transactions/bulk-action/'


class BulkActionTransactionsTests(SaldoTestCase):

    def setUp(self):
        super().setUp()
        liberacao_de_testes(True)

    def tearDown(self):
        liberacao_de_testes(True)
        super().tearDown()

    def test_set_category_confirm_pending_e_delete_com_recalculo(self):
        outra_despesa = Category.objects.create(user=self.a.usuario, name='Transporte', type='EXPENSE')
        t1 = self.lancar(
            self.a.conta, 'EXPENSE', '100.00', status='PENDING',
            category=self.a.despesa, description='Uber 1',
        )
        t2 = self.lancar(
            self.a.conta, 'EXPENSE', '50.00', status='PENDING',
            category=self.a.despesa, description='Uber 2',
        )
        ids = [str(t1.pk), str(t2.pk)]

        # 1. Trocar categoria em lote
        r_cat = self.cliente.post(
            URL_BULK_ACTION,
            {'transaction_ids': ids, 'action': 'set_category', 'category_id': str(outra_despesa.pk)},
            format='json',
        )
        self.assertEqual(r_cat.status_code, status.HTTP_200_OK, r_cat.data)
        self.assertEqual(r_cat.data['affected_count'], 2)
        self.assertEqual(Transaction.objects.get(pk=t1.pk).category_id, outra_despesa.pk)

        # 2. Efetivar pendentes em lote (1000 - 150 = 850.00)
        r_conf = self.cliente.post(
            URL_BULK_ACTION,
            {'transaction_ids': ids, 'action': 'confirm_pending'},
            format='json',
        )
        self.assertEqual(r_conf.status_code, status.HTTP_200_OK, r_conf.data)
        self.assertEqual(self.saldo(self.a.conta), Decimal('850.00'))

        # 3. Excluir em lote (saldo volta para 1000.00)
        r_del = self.cliente.post(
            URL_BULK_ACTION,
            {'transaction_ids': ids, 'action': 'delete'},
            format='json',
        )
        self.assertEqual(r_del.status_code, status.HTTP_200_OK, r_del.data)
        self.assertEqual(Transaction.objects.filter(pk__in=[t1.pk, t2.pk]).count(), 0)
        self.assertEqual(self.saldo(self.a.conta), Decimal('1000.00'))

    def test_recusa_acao_em_transacao_de_outro_usuario(self):
        t_b = self.lancar(
            self.b.conta, 'EXPENSE', '75.00', status='PENDING',
            usuario=self.b.usuario, category=self.b.despesa, description='De B',
        )
        resposta = self.cliente.post(
            URL_BULK_ACTION,
            {'transaction_ids': [str(t_b.pk)], 'action': 'delete'},
            format='json',
        )
        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(Transaction.objects.filter(pk=t_b.pk).exists())
