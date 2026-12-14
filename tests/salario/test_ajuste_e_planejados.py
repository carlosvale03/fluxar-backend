"""
Ajuste do previsto e gastos planejados (PLANO-24, PLANO-35, PLANO-37,
PLANO-30, AD-058).

Hoje é 15/11/2026.
"""
from datetime import date
from decimal import Decimal

from budgets.models import Budget
from salario import planejamento
from salario.models import GastoPlanejado, ParteDoPlano, PrevistoAjustado
from transactions.models import ClasseDeDespesa

from .base import SalarioTestCase, categoria, distribuir, hoje_em, media_de, receita
from .test_ids_das_partes import seis_potes


class AjusteTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(seis_potes())
        receita(self.a, '4000.00', date(2026, 11, 5))
        essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.mercado = categoria(self.a, 'Mercado', classe=essencial)
        self.presentes = categoria(self.a, 'Presentes')
        media_de(self.a, self.mercado, '400.00')
        # As categorias nas partes sugeridas, gravadas (AD-061)
        distribuir(self.a.usuario)

    def previsto(self, nome, ano=2026, mes=11):
        corpo = planejamento.montar(self.a.usuario, ano, mes)
        categorias = [c for p in corpo['parts'] for c in p['categories']] + corpo['unassigned']['categories']
        return next((c['forecast'] for c in categorias if c['category_name'] == nome), '0.00')

    def rotas(self):
        return dict(
            Budget.objects.filter(user=self.a.usuario, year=2026, month=11).values_list('category__name', 'amount_limit')
        )

    def incluir(self, valor='100.00', cat=None, mes=11, descricao='Presente da mãe'):
        return planejamento.incluir_planejado(
            self.a.usuario, 2026, mes, cat or self.presentes, descricao, Decimal(valor),
        )


class AjusteTests(AjusteTestCase):

    # PLANO-24 --------------------------------------------------------------

    def test_ajuste_no_rascunho_vale_so_no_mes_e_dezembro_continua_com_a_media(self):
        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal('380.00'))

        self.assertEqual(self.previsto('Mercado'), '380.00')
        self.assertEqual(self.previsto('Mercado', mes=12), '400.00')
        self.assertEqual(self.rotas(), {})

        corpo = planejamento.montar(self.a.usuario, 2026, 11)
        mercado = next(c for p in corpo['parts'] for c in p['categories'] if c['category_name'] == 'Mercado')
        self.assertEqual((mercado['adjusted'], mercado['average']), ('380.00', '400.00'))

    def test_ajustar_de_novo_troca_o_valor(self):
        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal('380.00'))
        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal('500.00'))

        self.assertEqual(self.previsto('Mercado'), '500.00')
        self.assertEqual(PrevistoAjustado.objects.filter(categoria=self.mercado).count(), 1)

    def test_ajuste_no_aplicado_grava_a_rota(self):
        planejamento.aplicar(self.a.usuario, 2026, 11)

        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal('450.00'))

        self.assertEqual(self.rotas(), {'Mercado': Decimal('450.00')})
        self.assertEqual(self.previsto('Mercado'), '450.00')
        self.assertFalse(PrevistoAjustado.objects.exists())

    def test_ajuste_a_zero_no_aplicado_exclui_a_rota(self):
        planejamento.aplicar(self.a.usuario, 2026, 11)

        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal('0.00'))

        self.assertEqual(self.rotas(), {})
        self.assertEqual(self.previsto('Mercado'), '0.00')


class PlanejadosTests(AjusteTestCase):

    # PLANO-35 --------------------------------------------------------------

    def test_planejado_de_100_em_novembro_soma_so_em_novembro(self):
        gasto = self.incluir()

        self.assertEqual(self.previsto('Presentes'), '100.00')
        self.assertEqual(self.previsto('Presentes', mes=12), '0.00')
        self.assertEqual(
            (gasto.descricao, gasto.categoria_id, gasto.valor, gasto.plano.ano, gasto.plano.mes),
            ('Presente da mãe', self.presentes.pk, Decimal('100.00'), 2026, 11),
        )

    def test_com_ajuste_no_rascunho_incluir_um_planejado_soma_no_ajuste(self):
        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal('380.00'))

        self.incluir(cat=self.mercado)

        self.assertEqual(PrevistoAjustado.objects.get(categoria=self.mercado).valor, Decimal('480.00'))
        self.assertEqual(self.previsto('Mercado'), '480.00')

    def test_no_aplicado_incluir_soma_na_rota_e_cria_a_que_falta(self):
        planejamento.aplicar(self.a.usuario, 2026, 11)

        self.incluir(cat=self.mercado)
        self.incluir('60.00')

        self.assertEqual(self.rotas(), {'Mercado': Decimal('500.00'), 'Presentes': Decimal('60.00')})
        self.assertEqual(self.previsto('Mercado'), '500.00')

    # PLANO-37 --------------------------------------------------------------

    def test_excluir_o_planejado_tira_do_previsto(self):
        gasto = self.incluir(cat=self.mercado)
        self.assertEqual(self.previsto('Mercado'), '500.00')

        planejamento.excluir_planejado(self.a.usuario, gasto)

        self.assertFalse(GastoPlanejado.objects.exists())
        self.assertEqual(self.previsto('Mercado'), '400.00')

    def test_excluir_com_ajuste_no_rascunho_subtrai_do_ajuste(self):
        planejamento.ajustar(self.a.usuario, 2026, 11, self.mercado, Decimal('380.00'))
        gasto = self.incluir(cat=self.mercado)

        planejamento.excluir_planejado(self.a.usuario, gasto)

        self.assertEqual(self.previsto('Mercado'), '380.00')

    def test_excluir_no_aplicado_tira_da_rota(self):
        gasto = self.incluir(cat=self.mercado)
        planejamento.aplicar(self.a.usuario, 2026, 11)
        self.assertEqual(self.rotas(), {'Mercado': Decimal('500.00')})

        planejamento.excluir_planejado(self.a.usuario, gasto)

        self.assertEqual(self.rotas(), {'Mercado': Decimal('400.00')})
        self.assertEqual(self.previsto('Mercado'), '400.00')

    # PLANO-30 --------------------------------------------------------------

    def test_excluir_no_aplicado_exclui_a_rota_que_chega_a_zero(self):
        # Só a categoria num pote vira Rota (AD-066)
        planejamento.mover(self.a.usuario, self.presentes, ParteDoPlano.objects.get(nome='Diversão'))
        gasto = self.incluir()
        planejamento.aplicar(self.a.usuario, 2026, 11)
        self.assertEqual(self.rotas(), {'Mercado': Decimal('400.00'), 'Presentes': Decimal('100.00')})

        planejamento.excluir_planejado(self.a.usuario, gasto)

        self.assertEqual(self.rotas(), {'Mercado': Decimal('400.00')})
        self.assertEqual(self.previsto('Presentes'), '0.00')
