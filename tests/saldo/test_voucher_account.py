from decimal import Decimal

from rest_framework import status

from accounts.models import Account
from reports import regras
from tests.saldo.base import SaldoTestCase


class VoucherAccountTests(SaldoTestCase):

    def test_cria_conta_voucher_e_soma_em_disponivel(self):
        resposta = self.cliente.post(
            '/api/accounts/',
            {
                'name': 'Caju Alimentação',
                'type': 'VOUCHER',
                'initial_balance': '450.00',
                'institution': 'caju',
                'color': '#EE4D2D',
            },
            format='json',
        )

        self.assertEqual(resposta.status_code, status.HTTP_201_CREATED, resposta.data)
        self.assertEqual(resposta.data['type'], 'VOUCHER')
        conta = Account.objects.get(pk=resposta.data['id'])
        self.assertEqual(conta.balance, Decimal('450.00'))

        partes = regras.patrimonio(self.a.usuario)
        self.assertEqual(partes['disponivel'], Decimal('1450.00'))
