from datetime import date
from decimal import Decimal

from rest_framework import status

from accounts.models import CreditCardInvoice
from tests.permissoes.base import fechar, liberacao_de_testes
from tests.saldo.base import SaldoTestCase
from transactions.models import Transaction

URL_BULK_CREATE = '/api/transactions/bulk-create/'


class BulkCreateTransactionsTests(SaldoTestCase):

    def setUp(self):
        super().setUp()
        liberacao_de_testes(True)

    def tearDown(self):
        liberacao_de_testes(True)
        super().tearDown()

    def test_lote_misto_cria_e_recalcula_saldo_e_faturas_em_uma_requisicao(self):
        payload = {
            'items': [
                {
                    'type': 'EXPENSE',
                    'description': 'Mercado central',
                    'amount': '150.00',
                    'date': '2026-09-15',
                    'category': str(self.a.despesa.pk),
                    'account': str(self.a.conta.pk),
                },
                {
                    'type': 'INCOME',
                    'description': 'Freela design',
                    'amount': '400.00',
                    'date': '2026-09-16',
                    'category': str(self.a.receita.pk),
                    'account': str(self.a.conta.pk),
                },
                {
                    'type': 'CREDIT_CARD_EXPENSE',
                    'description': 'Tenis corrida',
                    'amount': '300.00',
                    'date': '2026-09-05',
                    'category': str(self.a.despesa.pk),
                    'credit_card': str(self.a.cartao.pk),
                    'installments': 2,
                },
            ]
        }

        resposta = self.cliente.post(URL_BULK_CREATE, payload, format='json')

        self.assertEqual(resposta.status_code, status.HTTP_201_CREATED, resposta.data)
        self.assertEqual(resposta.data, {'created_count': 3, 'transactions_count': 4})

        # Conta começou com 1000.00: -150.00 + 400.00 = 1250.00 (compra no cartão é PENDING)
        self.assertEqual(self.saldo(self.a.conta), Decimal('1250.00'))

        # Parcela 1 em 09/2026 (150.00) e Parcela 2 em 10/2026 (150.00)
        fatura_set = CreditCardInvoice.objects.get(card=self.a.cartao, month=9, year=2026)
        fatura_out = CreditCardInvoice.objects.get(card=self.a.cartao, month=10, year=2026)
        self.assertEqual(fatura_set.total_amount, Decimal('150.00'))
        self.assertEqual(fatura_out.total_amount, Decimal('150.00'))

        parcelas = Transaction.objects.filter(
            user=self.a.usuario, credit_card=self.a.cartao, type='CREDIT_CARD',
        ).order_by('installment_number')
        self.assertEqual(parcelas.count(), 2)
        self.assertIsNotNone(parcelas[0].report_date)
        self.assertEqual(parcelas[1].parent_transaction_id, parcelas[0].pk)

    def test_atomicidade_um_item_invalido_nao_grava_nenhum_e_devolve_indice(self):
        payload = {
            'items': [
                {
                    'type': 'EXPENSE',
                    'description': 'Padaria',
                    'amount': '25.00',
                    'date': '2026-09-15',
                    'category': str(self.a.despesa.pk),
                    'account': str(self.a.conta.pk),
                },
                {
                    'type': 'EXPENSE',
                    'description': 'Ok',  # menor que 3 caracteres
                    'amount': '50.00',
                    'date': '2026-09-15',
                    'category': str(self.a.despesa.pk),
                    'account': str(self.a.conta.pk),
                },
            ]
        }

        resposta = self.cliente.post(URL_BULK_CREATE, payload, format='json')

        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST, resposta.data)
        self.assertIn('item_errors', resposta.data)
        self.assertIn('1', resposta.data['item_errors'])
        self.assertEqual(Transaction.objects.filter(user=self.a.usuario).count(), 0)
        self.assertEqual(self.saldo(self.a.conta), Decimal('1000.00'))

    def test_isolamento_recusa_conta_de_outro_usuario(self):
        payload = {
            'items': [
                {
                    'type': 'EXPENSE',
                    'description': 'Tentativa indevida',
                    'amount': '80.00',
                    'date': '2026-09-15',
                    'category': str(self.a.despesa.pk),
                    'account': str(self.b.conta.pk),
                },
            ]
        }

        resposta = self.cliente.post(URL_BULK_CREATE, payload, format='json')

        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('0', resposta.data['item_errors'])
        self.assertEqual(Transaction.objects.filter(user=self.a.usuario).count(), 0)
        self.assertEqual(self.saldo(self.b.conta), Decimal('1000.00'))

    def test_limite_diario_do_plano_bloqueia_lote_acima_do_limite(self):
        liberacao_de_testes(False)
        # Mantém o usuário adequado ao plano COMMON (sem poupança/categorias extras ativas)
        self.a.poupanca.is_active = False
        self.a.poupanca.save(update_fields=['is_active'])
        self.a.cofrinho.is_active = False
        self.a.cofrinho.save(update_fields=['is_active'])
        self.a.usuario.categories.update(is_default=True)
        self.a.usuario.plan = 'COMMON'
        self.a.usuario.trial_ends_at = None
        self.a.usuario.save(update_fields=['plan', 'trial_ends_at'])
        fechar('limite_transacoes_dia', plano='COMMON', limite=5)

        items = [
            {
                'type': 'EXPENSE',
                'description': f'Gasto {i + 1}',
                'amount': '10.00',
                'date': date.today().isoformat(),
                'category': str(self.a.despesa.pk),
                'account': str(self.a.conta.pk),
            }
            for i in range(6)
        ]

        resposta = self.cliente.post(URL_BULK_CREATE, {'items': items}, format='json')

        self.assertEqual(resposta.status_code, status.HTTP_403_FORBIDDEN, resposta.data)
        self.assertEqual(resposta.data.get('code'), 'plan_limit_reached')
        self.assertEqual(Transaction.objects.filter(user=self.a.usuario).count(), 0)

    def test_recusa_lote_acima_de_100_itens(self):
        items = [
            {
                'type': 'EXPENSE',
                'description': f'Item {i + 1}',
                'amount': '1.00',
                'date': '2026-09-15',
                'category': str(self.a.despesa.pk),
                'account': str(self.a.conta.pk),
            }
            for i in range(101)
        ]

        resposta = self.cliente.post(URL_BULK_CREATE, {'items': items}, format='json')

        self.assertEqual(resposta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Transaction.objects.filter(user=self.a.usuario).count(), 0)
