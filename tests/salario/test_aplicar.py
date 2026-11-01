"""
Aplicar o plano do mês nas Rotas (PLANO-26 a PLANO-30, AD-058 e o Edge Case
da receita de salário que entra depois de aplicar).

Hoje é 15/11/2026.
"""
from datetime import date
from decimal import Decimal

from budgets.models import Budget
from salario import planejamento
from salario.models import GestaoDoSalario, PadraoDeGasto, PlanoDoMes, PrevistoAjustado
from transactions.models import Category, ClasseDeDespesa

from .base import SalarioTestCase, categoria, despesa, distribuir, hoje_em, receita
from .test_ids_das_partes import seis_potes


class AplicarTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(seis_potes())
        receita(self.a, '4000.00', date(2026, 11, 5))
        essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.mercado = categoria(self.a, 'Mercado', classe=essencial)
        self.lazer = Category.objects.get(user=self.a.usuario, name='Lazer', type='EXPENSE')
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=self.mercado, valor=Decimal('400.00'))
        # As categorias nas partes sugeridas, gravadas (AD-061)
        distribuir(self.a.usuario)

    def rotas(self, ano=2026, mes=11, usuario=None):
        return dict(
            Budget.objects.filter(user=usuario or self.a.usuario, year=ano, month=mes)
            .values_list('category__name', 'amount_limit')
        )

    def montar(self):
        return planejamento.montar(self.a.usuario, 2026, 11)

    def previsto(self, corpo, nome):
        categorias = [c for p in corpo['parts'] for c in p['categories']] + corpo['unassigned']['categories']
        return next(c['forecast'] for c in categorias if c['category_name'] == nome)

    def necessidades(self, corpo):
        return next(p for p in corpo['parts'] if p['name'] == 'Necessidades')


class AplicarTests(AplicarTestCase):

    # PLANO-26 --------------------------------------------------------------

    def test_aplicar_cria_a_rota_de_mercado_com_limite_400(self):
        planejamento.aplicar(self.a.usuario, 2026, 11)

        self.assertEqual(self.rotas(), {'Mercado': Decimal('400.00')})
        corpo = self.montar()
        self.assertTrue(corpo['applied'])
        self.assertIsNotNone(corpo['applied_at'])
        self.assertEqual(self.previsto(corpo, 'Mercado'), '400.00')
        # Nada em outro mês nem para outro usuário
        self.assertEqual(self.rotas(mes=12), {})
        self.assertEqual(self.rotas(usuario=self.b.usuario), {})

    def test_aplicar_atualiza_a_rota_que_ja_existia(self):
        Budget.objects.create(user=self.a.usuario, category=self.mercado, year=2026, month=11,
                              amount_limit=Decimal('300.00'))

        planejamento.aplicar(self.a.usuario, 2026, 11)

        self.assertEqual(self.rotas(), {'Mercado': Decimal('400.00')})

    def test_rascunho_ainda_nao_esta_aplicado(self):
        corpo = self.montar()

        self.assertEqual((corpo['applied'], corpo['applied_at']), (False, None))
        self.assertEqual(self.rotas(), {})

    # PLANO-27 --------------------------------------------------------------

    def test_rota_manual_de_categoria_sem_previsto_fica_igual(self):
        manual = Budget.objects.create(user=self.a.usuario, category=self.lazer, year=2026, month=11,
                                       amount_limit=Decimal('200.00'))
        de_dezembro = Budget.objects.create(user=self.a.usuario, category=self.mercado, year=2026, month=12,
                                            amount_limit=Decimal('50.00'))

        planejamento.aplicar(self.a.usuario, 2026, 11)

        manual.refresh_from_db()
        de_dezembro.refresh_from_db()
        self.assertEqual(manual.amount_limit, Decimal('200.00'))
        self.assertEqual(de_dezembro.amount_limit, Decimal('50.00'))
        self.assertEqual(self.rotas(), {'Mercado': Decimal('400.00'), 'Lazer': Decimal('200.00')})

    # PLANO-28 --------------------------------------------------------------

    def test_aplicar_duas_vezes_deixa_as_rotas_iguais(self):
        planejamento.aplicar(self.a.usuario, 2026, 11)
        primeira = list(Budget.objects.filter(user=self.a.usuario).values_list('pk', 'category_id', 'amount_limit'))

        planejamento.aplicar(self.a.usuario, 2026, 11)

        segunda = list(Budget.objects.filter(user=self.a.usuario).values_list('pk', 'category_id', 'amount_limit'))
        self.assertEqual(segunda, primeira)
        self.assertEqual(len(segunda), 1)
        self.assertEqual(PlanoDoMes.objects.filter(gestao__user=self.a.usuario).count(), 1)

    # PLANO-29 --------------------------------------------------------------

    def test_mudar_o_limite_da_rota_para_450_muda_o_previsto(self):
        planejamento.aplicar(self.a.usuario, 2026, 11)
        rota = Budget.objects.get(user=self.a.usuario, category=self.mercado)

        resposta = self.client.patch(f'/api/budgets/{rota.pk}/', {'amount_limit': '450.00'}, format='json')

        self.assertEqual(resposta.status_code, 200, resposta.data)
        corpo = self.montar()
        self.assertEqual(self.previsto(corpo, 'Mercado'), '450.00')
        self.assertEqual(self.necessidades(corpo)['forecast_total'], '450.00')
        self.assertEqual(self.necessidades(corpo)['free'], '1750.00')
        # O padrão continua o mesmo
        self.assertEqual(PadraoDeGasto.objects.get(categoria=self.mercado).valor, Decimal('400.00'))

    def test_no_aplicado_um_certo_novo_nao_sobe_o_previsto(self):
        planejamento.aplicar(self.a.usuario, 2026, 11)
        despesa(self.a, '600.00', date(2026, 11, 20), self.mercado, status='PENDING')

        mercado = next(c for c in self.necessidades(self.montar())['categories'] if c['category_name'] == 'Mercado')

        self.assertEqual(mercado['forecast'], '400.00')
        self.assertEqual(mercado['certain_total'], '600.00')

    # PLANO-30 --------------------------------------------------------------

    def test_categoria_planejada_que_vai_a_zero_tem_a_rota_excluida_na_proxima_aplicacao(self):
        planejamento.aplicar(self.a.usuario, 2026, 11)
        rota = Budget.objects.get(user=self.a.usuario, category=self.mercado)
        self.client.patch(f'/api/budgets/{rota.pk}/', {'amount_limit': '0.00'}, format='json')

        planejamento.aplicar(self.a.usuario, 2026, 11)

        self.assertEqual(self.rotas(), {})

    def test_ajuste_a_zero_no_rascunho_exclui_a_rota_ao_aplicar(self):
        Budget.objects.create(user=self.a.usuario, category=self.lazer, year=2026, month=11,
                              amount_limit=Decimal('200.00'))
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        plano_do_mes = PlanoDoMes.objects.create(gestao=gestao, ano=2026, mes=11)
        PrevistoAjustado.objects.create(plano=plano_do_mes, categoria=self.lazer, valor=Decimal('0.00'))

        planejamento.aplicar(self.a.usuario, 2026, 11)

        self.assertEqual(self.rotas(), {'Mercado': Decimal('400.00')})

    # AD-058: os ajustes do rascunho deixam de valer --------------------------

    def test_os_ajustes_do_rascunho_sao_apagados_ao_aplicar(self):
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        plano_do_mes = PlanoDoMes.objects.create(gestao=gestao, ano=2026, mes=11)
        PrevistoAjustado.objects.create(plano=plano_do_mes, categoria=self.mercado, valor=Decimal('380.00'))

        planejamento.aplicar(self.a.usuario, 2026, 11)

        self.assertFalse(PrevistoAjustado.objects.filter(plano=plano_do_mes).exists())
        self.assertEqual(self.rotas(), {'Mercado': Decimal('380.00')})
        self.assertEqual(self.previsto(self.montar(), 'Mercado'), '380.00')

    # Edge Cases: salário depois de aplicar -----------------------------------

    def test_nova_receita_de_salario_depois_de_aplicar_muda_as_partes_e_nao_as_rotas(self):
        planejamento.aplicar(self.a.usuario, 2026, 11)

        receita(self.a, '1000.00', date(2026, 11, 20))

        corpo = self.montar()
        self.assertEqual(corpo['total'], '5000.00')
        self.assertEqual(self.necessidades(corpo)['amount'], '2750.00')
        self.assertEqual(self.necessidades(corpo)['free'], '2350.00')
        self.assertEqual(self.previsto(corpo, 'Mercado'), '400.00')
        self.assertEqual(self.rotas(), {'Mercado': Decimal('400.00')})
