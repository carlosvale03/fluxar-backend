"""
Realizado e desvio no mês atual (PLANO-32 a PLANO-34).

Hoje é 15/11/2026.
"""
from datetime import date
from decimal import Decimal

from budgets.models import Budget
from budgets.services import BudgetService
from salario import planejamento
from salario.models import PadraoDeGasto
from transactions.models import Category, ClasseDeDespesa

from .base import SalarioTestCase, categoria, despesa, distribuir, hoje_em, receita
from .test_ids_das_partes import seis_potes


class RealizadoTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(seis_potes())
        receita(self.a, '4000.00', date(2026, 11, 5))
        essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.mercado = categoria(self.a, 'Mercado', classe=essencial)
        self.feira = categoria(self.a, 'Feira', mae=self.mercado)
        self.saude = categoria(self.a, 'Saúde', classe=essencial)
        self.lazer = Category.objects.get(user=self.a.usuario, name='Lazer', type='EXPENSE')
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=self.mercado, valor=Decimal('400.00'))
        # Mercado: R$ 460,00 gastos, R$ 160,00 deles na subcategoria Feira
        despesa(self.a, '300.00', date(2026, 11, 3), self.mercado)
        despesa(self.a, '160.00', date(2026, 11, 9), self.feira)
        # As categorias nas partes sugeridas, gravadas (AD-061)
        distribuir(self.a.usuario)

    def montar(self, mes=11):
        return planejamento.montar(self.a.usuario, 2026, mes)

    @staticmethod
    def parte(corpo, nome):
        return next(p for p in corpo['parts'] if p['name'] == nome)

    @staticmethod
    def categoria(parte_, nome):
        return next(c for c in parte_['categories'] if c['category_name'] == nome)


class RealizadoTests(RealizadoTestCase):

    # PLANO-32 --------------------------------------------------------------

    def test_mercado_previsto_400_com_460_gastos_mostra_desvio_de_15(self):
        mercado = self.categoria(self.parte(self.montar(), 'Necessidades'), 'Mercado')

        self.assertEqual(mercado['forecast'], '400.00')
        self.assertEqual(mercado['spent'], '460.00')
        self.assertEqual(mercado['deviation'], 15.0)

    def test_gasto_abaixo_do_previsto_da_desvio_negativo(self):
        PadraoDeGasto.objects.filter(categoria=self.mercado).update(valor=Decimal('500.00'))

        mercado = self.categoria(self.parte(self.montar(), 'Necessidades'), 'Mercado')

        self.assertEqual(mercado['deviation'], -8.0)

    def test_realizado_e_igual_ao_gasto_da_rota_no_mes(self):
        despesa(self.a, '25.00', date(2026, 10, 30), self.mercado)
        planejamento.aplicar(self.a.usuario, 2026, 11)
        rota = Budget.objects.get(user=self.a.usuario, category=self.mercado, month=11, year=2026)

        mercado = self.categoria(self.parte(self.montar(), 'Necessidades'), 'Mercado')

        self.assertEqual(Decimal(mercado['spent']), BudgetService.get_budget_usage(rota)['total_spent'])
        self.assertEqual(mercado['spent'], '460.00')

    def test_despesa_pendente_e_ajuste_de_saldo_nao_entram_no_realizado(self):
        despesa(self.a, '120.00', date(2026, 11, 20), self.lazer, status='PENDING')
        despesa(self.a, '70.00', date(2026, 11, 4), self.lazer, is_balance_adjustment=True)

        lazer = self.categoria(self.parte(self.montar(), 'Diversão'), 'Lazer')

        self.assertEqual(lazer['forecast'], '120.00')
        self.assertEqual(lazer['spent'], '0.00')
        self.assertEqual(lazer['deviation'], -100.0)

    # PLANO-33 --------------------------------------------------------------

    def test_a_parte_soma_o_realizado_e_calcula_o_desvio_sobre_a_soma_dos_previstos(self):
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=self.saude, valor=Decimal('200.00'))
        despesa(self.a, '40.00', date(2026, 11, 10), self.saude)

        necessidades = self.parte(self.montar(), 'Necessidades')

        self.assertEqual(necessidades['forecast_total'], '600.00')
        self.assertEqual(necessidades['spent'], '500.00')
        # (500 - 600) / 600
        self.assertEqual(necessidades['deviation'], -16.67)

    # PLANO-34 --------------------------------------------------------------

    def test_parte_com_previsto_zero_mostra_o_realizado_sem_desvio(self):
        despesa(self.a, '80.00', date(2026, 11, 7), self.lazer)

        diversao = self.parte(self.montar(), 'Diversão')

        self.assertEqual(diversao['forecast_total'], '0.00')
        self.assertEqual(diversao['spent'], '80.00')
        self.assertIsNone(diversao['deviation'])
        lazer = self.categoria(diversao, 'Lazer')
        self.assertEqual((lazer['spent'], lazer['deviation']), ('80.00', None))

    # Fora do mês atual ---------------------------------------------------------

    def test_o_mes_seguinte_vem_sem_realizado(self):
        despesa(self.a, '90.00', date(2026, 12, 2), self.mercado)

        corpo = self.montar(mes=12)

        necessidades = self.parte(corpo, 'Necessidades')
        mercado = self.categoria(necessidades, 'Mercado')
        self.assertEqual((mercado['spent'], mercado['deviation']), (None, None))
        self.assertEqual((necessidades['spent'], necessidades['deviation']), (None, None))
        self.assertEqual((corpo['unassigned']['spent'], corpo['unassigned']['deviation']), (None, None))
