"""
Total do plano do mês pelas entradas (PMES-07, PMES-08, PMES-11 a PMES-13,
AD-060).

Hoje é 01/11/2026. A Bolsa IC (R$ 4.000) e o Vale alimentação (R$ 437)
caíram em 30/10 e pagam novembro.
"""
from datetime import date
from decimal import Decimal

from salario import entradas, planejamento
from salario.models import GestaoDoSalario, PlanoDoMes

from .base import SalarioTestCase, hoje_em, receita
from .test_ids_das_partes import seis_potes


class MontarComEntradasTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 1)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(seis_potes())

    def montar(self, ano=2026, mes=11):
        return planejamento.montar(self.a.usuario, ano, mes)

    def recebe_em_30_10(self):
        self.bolsa = receita(self.a, '4000.00', date(2026, 10, 30), description='Bolsa IC')
        self.vale = receita(self.a, '437.00', date(2026, 10, 30), description='Vale alimentação')

    def valor_esperado(self, valor, ano=2026, mes=11):
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        PlanoDoMes.objects.update_or_create(gestao=gestao, ano=ano, mes=mes, defaults={'valor_esperado': Decimal(valor)})

    # PMES-03, PMES-08 --------------------------------------------------------

    def test_com_entradas_confirmadas_a_origem_e_entradas_com_cada_uma_listada(self):
        self.recebe_em_30_10()
        entradas.confirmar(self.a.usuario, 2026, 11, [self.bolsa, self.vale])

        corpo = self.montar()

        self.assertEqual((corpo['total'], corpo['total_origin'], corpo['incomes_confirmed']), ('4437.00', 'entradas', True))
        self.assertEqual(
            sorted((i['description'], i['date'], i['amount']) for i in corpo['incomes']),
            [('Bolsa IC', '2026-10-30', '4000.00'), ('Vale alimentação', '2026-10-30', '437.00')],
        )
        # 55% de 4.437 vai para Necessidades
        self.assertEqual(next(p for p in corpo['parts'] if p['name'] == 'Necessidades')['amount'], '2440.35')

    # PMES-07 ---------------------------------------------------------------

    def test_so_com_sugestao_a_origem_e_sugestao(self):
        self.recebe_em_30_10()

        corpo = self.montar()

        self.assertEqual(
            (corpo['total'], corpo['total_origin'], corpo['incomes_confirmed']), ('4437.00', 'sugestao', False),
        )
        self.assertEqual(sorted(i['description'] for i in corpo['incomes']), ['Bolsa IC', 'Vale alimentação'])

    # PMES-11, PMES-12 --------------------------------------------------------

    def test_sem_entradas_e_com_valor_esperado_a_origem_e_informado(self):
        self.valor_esperado('3000.00')

        corpo = self.montar()

        self.assertEqual(
            (corpo['total'], corpo['total_origin'], corpo['incomes'], corpo['expected_ignored']),
            ('3000.00', 'informado', [], False),
        )

    def test_sem_nada_o_total_e_nulo(self):
        corpo = self.montar()

        self.assertEqual(
            (corpo['total'], corpo['total_origin'], corpo['incomes'], corpo['incomes_confirmed']),
            (None, None, [], False),
        )

    # PMES-13 ---------------------------------------------------------------

    def test_a_media_vem_em_salary_average_e_nunca_vira_o_total(self):
        receita(self.a, '3000.00', date(2026, 8, 5))
        receita(self.a, '3000.00', date(2026, 9, 5))
        receita(self.a, '3600.00', date(2026, 10, 5))

        corpo = self.montar()

        self.assertEqual(corpo['salary_average'], '3200.00')
        self.assertEqual((corpo['total'], corpo['total_origin']), (None, None))

    # PMES-12 ---------------------------------------------------------------

    def test_valor_esperado_com_entradas_fica_ignorado(self):
        self.recebe_em_30_10()
        self.valor_esperado('3000.00')
        entradas.confirmar(self.a.usuario, 2026, 11, [self.bolsa])

        corpo = self.montar()

        self.assertEqual(
            (corpo['total'], corpo['total_origin'], corpo['expected_amount'], corpo['expected_ignored']),
            ('4000.00', 'entradas', '3000.00', True),
        )
