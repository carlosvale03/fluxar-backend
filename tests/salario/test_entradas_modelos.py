"""
Modelo das entradas do mês (PMES-03, PMES-04, PMES-09 e a limpeza dos dados,
AD-050).
"""
from datetime import date
from unittest import mock

from django.db import IntegrityError, transaction

from api.limpeza import limpar_dados
from salario.models import EntradaDoMes, GestaoDoSalario, PlanoDoMes
from tests.painel_admin.base import DESTRUIR, OK, criar_admin
from transactions.models import Transaction

from .base import SalarioTestCase, receita


class EntradaDoMesTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        self.gestao = GestaoDoSalario.objects.create(user=self.a.usuario, plano_salvo=True)
        self.outubro = PlanoDoMes.objects.create(gestao=self.gestao, ano=2026, mes=10)
        self.novembro = PlanoDoMes.objects.create(gestao=self.gestao, ano=2026, mes=11)
        self.bolsa = receita(self.a, '4000.00', date(2026, 10, 30), description='Bolsa IC')

    # PMES-04 ---------------------------------------------------------------

    def test_a_mesma_transacao_nao_entra_em_dois_meses(self):
        EntradaDoMes.objects.create(plano=self.novembro, transacao=self.bolsa)

        with self.assertRaises(IntegrityError), transaction.atomic():
            EntradaDoMes.objects.create(plano=self.outubro, transacao=self.bolsa)

        self.assertEqual(
            list(EntradaDoMes.objects.values_list('plano_id', 'transacao_id')), [(self.novembro.pk, self.bolsa.pk)],
        )

    # PMES-09 ---------------------------------------------------------------

    def test_excluir_a_transacao_tira_a_entrada_da_escolha(self):
        vale = receita(self.a, '437.00', date(2026, 10, 30), description='Vale alimentação')
        EntradaDoMes.objects.create(plano=self.novembro, transacao=self.bolsa)
        EntradaDoMes.objects.create(plano=self.novembro, transacao=vale)

        self.bolsa.delete()

        self.assertEqual(list(self.novembro.entradas.values_list('transacao_id', flat=True)), [vale.pk])

    def test_excluir_o_plano_do_mes_apaga_as_entradas_sem_tocar_nas_transacoes(self):
        EntradaDoMes.objects.create(plano=self.novembro, transacao=self.bolsa)

        self.novembro.delete()

        self.assertFalse(EntradaDoMes.objects.exists())
        self.assertTrue(Transaction.objects.filter(pk=self.bolsa.pk).exists())

    # AD-050: limpeza dos dados -------------------------------------------------

    @mock.patch(DESTRUIR, return_value=OK)
    def test_a_limpeza_dos_dados_apaga_as_entradas(self, destruir):
        EntradaDoMes.objects.create(plano=self.novembro, transacao=self.bolsa)
        gestao_b = GestaoDoSalario.objects.create(user=self.b.usuario, plano_salvo=True)
        plano_b = PlanoDoMes.objects.create(gestao=gestao_b, ano=2026, mes=11)
        entrada_b = EntradaDoMes.objects.create(plano=plano_b, transacao=receita(self.b, '3000.00', date(2026, 11, 5)))

        limpar_dados(self.a.usuario, criar_admin())

        self.assertFalse(EntradaDoMes.objects.filter(plano__gestao__user=self.a.usuario).exists())
        # As do outro usuário ficam
        self.assertEqual(list(EntradaDoMes.objects.values_list('pk', flat=True)), [entrada_b.pk])
