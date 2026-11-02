"""
Previsto recalculado todo mês e o resto do corpo da nova tela (PMES-36 a
PMES-40, PMES-44, PMES-48, PMES-53, AD-063).

Hoje é 15/11/2026: a janela de novembro e de dezembro é agosto, setembro e
outubro.
"""
from datetime import date
from decimal import Decimal

from budgets.models import Budget
from salario import entradas, planejamento
from salario.models import CategoriaNaParte, GestaoDoSalario, PrevistoAjustado
from transactions.models import Category, ClasseDeDespesa

from .base import SalarioTestCase, categoria, despesa, distribuir, hoje_em, receita
from .test_ids_das_partes import seis_potes

AGO, SET, OUT = date(2026, 8, 10), date(2026, 9, 10), date(2026, 10, 10)


class PrevistoTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(seis_potes())
        self.salario = receita(self.a, '4000.00', date(2026, 11, 5))
        essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.mercado = categoria(self.a, 'Mercado', classe=essencial, icon='cart', color='#2E7D32')
        self.saude = categoria(self.a, 'Saúde', classe=essencial)
        # Mercado: R$ 300, R$ 0 e R$ 401 de agosto a outubro (PMES-35)
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)

    def montar(self, ano=2026, mes=11):
        return planejamento.montar(self.a.usuario, ano, mes)

    @staticmethod
    def categoria_no(corpo, nome):
        todas = (
            [c for p in corpo['parts'] for c in p['categories']] + corpo['unassigned']['categories']
            + corpo['unassigned']['without_forecast'] + corpo['to_distribute']
        )
        return next(c for c in todas if c['category_name'] == nome)

    def rota(self, cat, valor, ano=2026, mes=10):
        return Budget.objects.create(user=self.a.usuario, category=cat, year=ano, month=mes, amount_limit=Decimal(valor))


class PrevistoTests(PrevistoTestCase):

    def setUp(self):
        super().setUp()
        distribuir(self.a.usuario)

    # PMES-36, PMES-53 ------------------------------------------------------

    def test_300_0_e_401_dao_previsto_de_234_pela_media(self):
        mercado = self.categoria_no(self.montar(), 'Mercado')

        self.assertEqual(mercado['forecast'], '234.00')
        self.assertEqual(mercado['forecast_origin'], 'media')
        self.assertEqual(mercado['average'], '234.00')
        self.assertEqual(mercado['average_months'], [
            {'year': 2026, 'month': 8, 'spent': '300.00', 'excluded': False},
            {'year': 2026, 'month': 9, 'spent': '0.00', 'excluded': False},
            {'year': 2026, 'month': 10, 'spent': '401.00', 'excluded': False},
        ])
        self.assertNotIn('pattern', mercado)

    def test_certos_maiores_que_a_media_dao_a_origem_certos(self):
        despesa(self.a, '300.00', date(2026, 11, 20), self.mercado, status='PENDING')

        mercado = self.categoria_no(self.montar(), 'Mercado')

        self.assertEqual((mercado['forecast'], mercado['forecast_origin']), ('300.00', 'certos'))

    def test_ajuste_do_mes_da_a_origem_ajuste(self):
        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal('180.00'))

        mercado = self.categoria_no(self.montar(), 'Mercado')

        self.assertEqual((mercado['forecast'], mercado['forecast_origin']), ('180.00', 'ajuste'))

    def test_gasto_em_1_dos_3_meses_da_sem_media_e_previsto_zero(self):
        despesa(self.a, '150.00', SET, self.saude)

        saude = self.categoria_no(self.montar(), 'Saúde')

        self.assertEqual((saude['forecast'], saude['forecast_origin']), ('0.00', 'sem_media'))
        self.assertEqual(saude['average'], '0.00')

    # PMES-37 ---------------------------------------------------------------

    def test_dezembro_recalcula_pela_janela_dele_sem_o_ajuste_de_novembro(self):
        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal('250.00'))
        despesa(self.a, '500.00', date(2026, 11, 10), self.mercado)

        with hoje_em(2026, 12, 2):
            mercado = self.categoria_no(self.montar(2026, 12), 'Mercado')

        # Setembro a novembro: (0 + 401 + 500) / 3 = 300,33
        self.assertEqual((mercado['forecast'], mercado['forecast_origin']), ('301.00', 'media'))
        self.assertEqual([(m['year'], m['month']) for m in mercado['average_months']],
                         [(2026, 9), (2026, 10), (2026, 11)])

    # PMES-38 ---------------------------------------------------------------

    def test_last_month_traz_o_limite_da_rota_de_outubro_diferente_do_previsto(self):
        self.rota(self.mercado, '250.00')

        mercado = self.categoria_no(self.montar(), 'Mercado')

        self.assertEqual(mercado['last_month'], {'year': 2026, 'month': 10, 'amount': '250.00'})

    def test_last_month_vem_nulo_sem_rota_ou_com_o_mesmo_valor(self):
        self.assertIsNone(self.categoria_no(self.montar(), 'Mercado')['last_month'])

        self.rota(self.mercado, '234.00')

        self.assertIsNone(self.categoria_no(self.montar(), 'Mercado')['last_month'])

    # PMES-39 ---------------------------------------------------------------

    def test_usar_o_valor_do_mes_passado_grava_so_no_mes_planejado(self):
        self.rota(self.mercado, '250.00')
        ultimo = self.categoria_no(self.montar(), 'Mercado')['last_month']

        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal(ultimo['amount']))

        novembro = self.categoria_no(self.montar(), 'Mercado')
        self.assertEqual((novembro['forecast'], novembro['forecast_origin']), ('250.00', 'ajuste'))
        self.assertIsNone(novembro['last_month'])
        self.assertEqual(self.categoria_no(self.montar(2026, 12), 'Mercado')['forecast'], '234.00')
        self.assertEqual(
            list(PrevistoAjustado.objects.filter(plano__gestao__user=self.a.usuario)
                 .values_list('plano__ano', 'plano__mes', 'valor')),
            [(2026, 11, Decimal('250.00'))],
        )
        self.assertFalse(Budget.objects.filter(user=self.a.usuario, year=2026, month=11).exists())

    # PMES-48 ---------------------------------------------------------------

    def test_apply_preview_conta_2_a_criar_e_1_a_atualizar(self):
        despesa(self.a, '120.00', date(2026, 11, 25), self.saude, status='PENDING')
        academia = categoria(self.a, 'Academia')
        despesa(self.a, '90.00', date(2026, 11, 25), academia, status='PENDING')
        self.rota(self.mercado, '200.00', mes=11)

        # Academia, criada depois do mapa, está "A distribuir" e não vira Rota (AD-066)
        self.assertEqual(self.montar()['apply_preview'], {'create': 1, 'update': 1})

    # Mês atípico (AD-066) -----------------------------------------------------

    def test_mes_atipico_fica_fora_do_previsto_e_avisa_com_o_maior_gasto(self):
        transporte = Category.objects.get(user=self.a.usuario, name='Transporte', type='EXPENSE')
        onibus = categoria(self.a, 'Ônibus', mae=transporte)
        despesa(self.a, '220.80', AGO, transporte)
        despesa(self.a, '80.91', SET, onibus)
        despesa(self.a, '23223.00', OUT, transporte, description='Moto')
        despesa(self.a, '1340.45', date(2026, 10, 20), onibus, description='Passes')

        linha = self.categoria_no(self.montar(), 'Transporte')

        self.assertEqual((linha['average'], linha['forecast']), ('151.00', '151.00'))
        self.assertEqual([m['excluded'] for m in linha['average_months']], [False, False, True])
        self.assertEqual(linha['atypical'], {'year': 2026, 'month': 10, 'description': 'Moto', 'amount': '23223.00'})
        self.assertIsNone(self.categoria_no(self.montar(), 'Mercado')['atypical'])

    # Ícone e cor da categoria (PMES-59) --------------------------------------

    def test_icone_e_cor_vem_da_categoria(self):
        corpo = self.montar()

        mercado = self.categoria_no(corpo, 'Mercado')
        self.assertEqual((mercado['category_icon'], mercado['category_color']), ('cart', '#2E7D32'))
        saude = self.categoria_no(corpo, 'Saúde')
        self.assertEqual((saude['category_icon'], saude['category_color']), (None, None))


class PrimeiraVezTests(PrevistoTestCase):

    # PMES-40, PMES-44 ------------------------------------------------------

    def test_sem_assistente_entradas_ou_mapa_e_a_primeira_vez(self):
        self.assertTrue(self.montar()['first_time'])

    def test_concluir_o_assistente_tira_a_primeira_vez(self):
        planejamento.concluir_assistente(self.a.usuario)

        self.assertFalse(self.montar()['first_time'])
        self.assertIsNotNone(GestaoDoSalario.objects.get(user=self.a.usuario).assistente_concluido_em)

    def test_entradas_confirmadas_tiram_a_primeira_vez(self):
        entradas.confirmar(self.a.usuario, 2026, 11, [self.salario])

        self.assertFalse(self.montar()['first_time'])

    def test_uma_linha_no_mapa_tira_a_primeira_vez(self):
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        CategoriaNaParte.objects.create(gestao=gestao, categoria=self.mercado)

        self.assertFalse(self.montar()['first_time'])
