"""
Só as categorias em potes viram Rota (AD-066).

Hoje é 15/11/2026. Mercado está em Necessidades, Presentes está "Fora dos
potes" e Casa está "A distribuir"; as três têm média de gasto.
"""
from datetime import date
from decimal import Decimal

from budgets.models import Budget
from salario import planejamento
from salario.models import CategoriaNaParte, GestaoDoSalario, ParteDoPlano

from .base import SalarioTestCase, categoria, hoje_em, media_de, receita
from .test_ids_das_partes import seis_potes


class RotasDosPotesTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(seis_potes())
        receita(self.a, '4000.00', date(2026, 11, 5))
        self.mercado = categoria(self.a, 'Mercado')
        self.presentes = categoria(self.a, 'Presentes')
        self.casa = categoria(self.a, 'Casa')
        media_de(self.a, self.mercado, '400.00')
        media_de(self.a, self.presentes, '100.00')
        media_de(self.a, self.casa, '500.00')
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        CategoriaNaParte.objects.create(
            gestao=gestao, categoria=self.mercado, parte=ParteDoPlano.objects.get(nome='Necessidades'),
        )
        CategoriaNaParte.objects.create(gestao=gestao, categoria=self.presentes, parte=None)

    def rotas(self):
        return dict(
            Budget.objects.filter(user=self.a.usuario, year=2026, month=11).values_list('category__name', 'amount_limit')
        )

    def rota(self, cat, valor):
        Budget.objects.create(user=self.a.usuario, category=cat, year=2026, month=11, amount_limit=Decimal(valor))

    def test_previa_conta_so_as_categorias_em_potes(self):
        self.rota(self.presentes, '50.00')

        self.assertEqual(planejamento.montar(self.a.usuario, 2026, 11)['apply_preview'], {'create': 1, 'update': 0})

    def test_aplicar_grava_so_a_rota_das_categorias_em_potes_e_nao_mexe_nas_outras(self):
        self.rota(self.presentes, '50.00')

        planejamento.aplicar(self.a.usuario, 2026, 11)

        self.assertEqual(self.rotas(), {'Mercado': Decimal('400.00'), 'Presentes': Decimal('50.00')})

    def test_categoria_planejada_que_foi_a_zero_perde_a_rota_so_quando_esta_num_pote(self):
        self.rota(self.mercado, '400.00')
        self.rota(self.presentes, '50.00')
        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal('0'))
        planejamento.ajustar(self.a.usuario, 2026, 11, self.presentes, Decimal('0'))

        planejamento.aplicar(self.a.usuario, 2026, 11)

        self.assertEqual(self.rotas(), {'Presentes': Decimal('50.00')})
