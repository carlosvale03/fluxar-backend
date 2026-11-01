"""
Plano do mês no rascunho (PLANO-14, PLANO-18, PLANO-19, PLANO-22,
PLANO-23, AD-056 e os Edge Cases de categoria desativada e sem plano).

Hoje é 15/11/2026.
"""
from datetime import date
from decimal import Decimal

from accounts.models import CreditCard
from salario import planejamento
from salario.models import GastoPlanejado, GestaoDoSalario, PadraoDeGasto, PlanoDoMes
from transactions.models import Category, ClasseDeDespesa

from .base import SalarioTestCase, categoria, despesa, distribuir, hoje_em, parte, receita
from .test_ids_das_partes import seis_potes


class MontarTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.mercado = categoria(self.a, 'Mercado', classe=self.essencial)
        self.saude = categoria(self.a, 'Saúde', classe=self.essencial)

    def padrao(self, cat, valor):
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=cat, valor=Decimal(valor))

    def plano_do_mes(self, ano=2026, mes=11):
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        return PlanoDoMes.objects.get_or_create(gestao=gestao, ano=ano, mes=mes)[0]

    def montar(self, ano=2026, mes=11):
        return planejamento.montar(self.a.usuario, ano, mes)

    @staticmethod
    def parte_por_nome(corpo, nome):
        return next(p for p in corpo['parts'] if p['name'] == nome)

    @staticmethod
    def categoria_por_nome(parte_, nome):
        return next(c for c in parte_['categories'] if c['category_name'] == nome)


class SeisPotesTests(MontarTestCase):

    def setUp(self):
        super().setUp()
        self.salvar_plano(seis_potes())
        receita(self.a, '4000.00', date(2026, 11, 5))
        # As categorias nas partes sugeridas, gravadas (AD-061)
        distribuir(self.a.usuario)

    # PLANO-14, PLANO-18 ----------------------------------------------------

    def test_4000_nos_seis_potes_da_necessidades_2200_e_livre_1800_com_mercado_a_400(self):
        self.padrao(self.mercado, '400.00')

        corpo = self.montar()

        self.assertTrue(corpo['has_plan'])
        self.assertEqual((corpo['total'], corpo['total_origin']), ('4000.00', 'sugestao'))
        self.assertEqual(
            [(p['name'], p['amount']) for p in corpo['parts']],
            [
                ('Necessidades', '2200.00'), ('Liberdade financeira', '400.00'),
                ('Poupança para gastos futuros', '400.00'), ('Educação', '400.00'),
                ('Diversão', '400.00'), ('Doações', '200.00'),
            ],
        )
        necessidades = self.parte_por_nome(corpo, 'Necessidades')
        self.assertEqual(self.categoria_por_nome(necessidades, 'Mercado')['forecast'], '400.00')
        self.assertEqual(self.categoria_por_nome(necessidades, 'Mercado')['pattern'], '400.00')
        self.assertEqual(necessidades['forecast_total'], '400.00')
        self.assertEqual(necessidades['free'], '1800.00')
        self.assertEqual(necessidades['excess'], '0.00')

    def test_parcela_no_cartao_aparece_como_certo_da_categoria(self):
        cartao = CreditCard.objects.create(
            user=self.a.usuario, name='Cartão', limit=Decimal('5000.00'), closing_day=10, due_day=20,
            account=self.a.conta,
        )
        despesa(
            self.a, '210.00', date(2026, 12, 20), self.saude, status='PENDING', tipo='CREDIT_CARD',
            credit_card=cartao, purchase_date=date(2026, 10, 20), description='Dentista',
            is_installment=True, installment_number=2, installment_total=3,
        )

        saude = self.categoria_por_nome(self.parte_por_nome(self.montar(), 'Necessidades'), 'Saúde')

        self.assertEqual(saude['certain_total'], '210.00')
        self.assertEqual(saude['certain'][0]['description'], 'Dentista')
        self.assertEqual(saude['certain'][0]['date'], '2026-11-20')
        self.assertEqual(saude['certain'][0]['amount'], '210.00')
        self.assertEqual(saude['certain'][0]['origin'], 'card_or_installment')
        self.assertEqual(saude['forecast'], '210.00')

    # PLANO-19 --------------------------------------------------------------

    def test_previsto_e_o_maior_entre_padrao_e_certos(self):
        self.padrao(self.mercado, '400.00')
        despesa(self.a, '300.00', date(2026, 11, 10), self.mercado, status='PENDING')
        despesa(self.a, '150.00', date(2026, 11, 20), self.mercado, status='PENDING')
        self.padrao(self.saude, '400.00')
        despesa(self.a, '100.00', date(2026, 11, 10), self.saude, status='PENDING')

        necessidades = self.parte_por_nome(self.montar(), 'Necessidades')

        self.assertEqual(self.categoria_por_nome(necessidades, 'Mercado')['forecast'], '450.00')
        self.assertEqual(self.categoria_por_nome(necessidades, 'Saúde')['forecast'], '400.00')
        self.assertEqual(necessidades['forecast_total'], '850.00')
        self.assertEqual(necessidades['free'], '1350.00')

    def test_gastos_planejados_somam_ao_previsto(self):
        self.padrao(self.mercado, '400.00')
        despesa(self.a, '450.00', date(2026, 11, 10), self.mercado, status='PENDING')
        GastoPlanejado.objects.create(
            plano=self.plano_do_mes(), descricao='Ceia', categoria=self.mercado, valor=Decimal('100.00'),
        )
        GastoPlanejado.objects.create(
            plano=self.plano_do_mes(), descricao='Remédio', categoria=self.saude, valor=Decimal('80.00'),
        )

        necessidades = self.parte_por_nome(self.montar(), 'Necessidades')

        mercado = self.categoria_por_nome(necessidades, 'Mercado')
        self.assertEqual(mercado['forecast'], '550.00')
        self.assertEqual(mercado['planned'][0]['description'], 'Ceia')
        self.assertEqual(mercado['planned'][0]['amount'], '100.00')
        self.assertEqual(self.categoria_por_nome(necessidades, 'Saúde')['forecast'], '80.00')

    # PLANO-22 --------------------------------------------------------------

    def test_previsto_acima_do_valor_da_parte_devolve_o_excesso(self):
        doacoes = categoria(self.a, 'Doações')
        distribuir(self.a.usuario)
        self.padrao(doacoes, '320.00')

        parte_ = self.parte_por_nome(self.montar(), 'Doações')

        self.assertEqual(parte_['amount'], '200.00')
        self.assertEqual(parte_['forecast_total'], '320.00')
        self.assertEqual(parte_['excess'], '120.00')
        self.assertEqual(parte_['free'], '-120.00')

    # PLANO-23 --------------------------------------------------------------

    def test_categorias_sem_parte_com_previsto_vem_no_grupo_proprio_fora_do_livre(self):
        pets = categoria(self.a, 'Pets')
        self.padrao(pets, '150.00')
        self.padrao(self.mercado, '400.00')
        planejamento.mover(self.a.usuario, self.mercado, None)
        # Sem parte e sem previsto: fora do grupo
        categoria(self.a, 'Diversos')
        distribuir(self.a.usuario)

        corpo = self.montar()

        self.assertEqual(corpo['unassigned']['forecast_total'], '550.00')
        self.assertEqual(
            [(c['category_name'], c['forecast'], c['part']) for c in corpo['unassigned']['categories']],
            [('Mercado', '400.00', None), ('Pets', '150.00', None)],
        )
        necessidades = self.parte_por_nome(corpo, 'Necessidades')
        self.assertEqual(necessidades['forecast_total'], '0.00')
        self.assertEqual(necessidades['free'], '2200.00')
        self.assertNotIn('Mercado', [c['category_name'] for p in corpo['parts'] for c in p['categories']])

    def test_categorias_sem_parte_e_sem_previsto_vem_a_parte_para_receber_parte_ou_padrao(self):
        # PLANO-04, PLANO-09 e PLANO-35 precisam delas na tela, fora do grupo e do total
        planejamento.mover(self.a.usuario, self.mercado, None)
        categoria(self.a, 'Diversos')
        distribuir(self.a.usuario)

        corpo = self.montar()

        self.assertEqual(corpo['unassigned']['categories'], [])
        self.assertEqual(corpo['unassigned']['forecast_total'], '0.00')
        sem_previsto = {c['category_name']: c for c in corpo['unassigned']['without_forecast']}
        self.assertEqual(
            {nome: (c['forecast'], c['part']) for nome, c in sem_previsto.items() if nome in ('Diversos', 'Mercado')},
            {'Diversos': ('0.00', None), 'Mercado': ('0.00', None)},
        )
        self.assertNotIn('Saúde', sem_previsto)

    # Edge Cases ------------------------------------------------------------

    def test_categoria_desativada_fica_fora(self):
        self.padrao(self.mercado, '400.00')
        self.mercado.is_active = False
        self.mercado.save()

        corpo = self.montar()

        nomes = [c['category_name'] for p in corpo['parts'] for c in p['categories']]
        nomes += [c['category_name'] for c in corpo['unassigned']['categories']]
        self.assertNotIn('Mercado', nomes)
        self.assertEqual(self.parte_por_nome(corpo, 'Necessidades')['forecast_total'], '0.00')


class RegrasDoPlanoTests(MontarTestCase):

    # AD-056 ----------------------------------------------------------------

    def test_fixos_saem_antes_dos_percentuais(self):
        self.salvar_plano([
            parte('Aluguel', 'FIXED', '1000.00', 'SALARY_ACCOUNT'),
            parte('Essenciais', 'PERCENT', '50.00', 'SALARY_ACCOUNT', reference='ESSENCIAL'),
            parte('Dispensáveis', 'PERCENT', '50.00', 'SALARY_ACCOUNT', reference='DISPENSAVEL'),
        ])
        receita(self.a, '3000.00', date(2026, 11, 5))

        corpo = self.montar()

        self.assertEqual(
            [(p['name'], p['amount']) for p in corpo['parts']],
            [('Aluguel', '1000.00'), ('Essenciais', '1000.00'), ('Dispensáveis', '1000.00')],
        )

    # PLANO-17 --------------------------------------------------------------

    def test_sem_total_as_partes_ficam_sem_valor(self):
        self.salvar_plano(seis_potes())
        distribuir(self.a.usuario)
        self.padrao(self.mercado, '400.00')

        corpo = self.montar()

        self.assertEqual((corpo['total'], corpo['total_origin'], corpo['expected_amount']), (None, None, None))
        necessidades = self.parte_por_nome(corpo, 'Necessidades')
        self.assertEqual(
            (necessidades['amount'], necessidades['free'], necessidades['excess'], necessidades['forecast_total']),
            (None, None, None, '400.00'),
        )

    def test_valor_esperado_vira_o_total(self):
        self.salvar_plano(seis_potes())
        plano_do_mes = self.plano_do_mes()
        plano_do_mes.valor_esperado = Decimal('2000.00')
        plano_do_mes.save()

        corpo = self.montar()

        self.assertEqual(
            (corpo['total'], corpo['total_origin'], corpo['expected_amount']), ('2000.00', 'informado', '2000.00'),
        )
        self.assertEqual(self.parte_por_nome(corpo, 'Necessidades')['amount'], '1100.00')

    # Edge Cases: sem plano ---------------------------------------------------

    def test_sem_plano_de_divisao_salvo_has_plan_e_falso(self):
        corpo = self.montar()

        self.assertFalse(corpo['has_plan'])
        self.assertNotIn('parts', corpo)

    def test_gestao_so_com_categorias_de_salario_tambem_nao_tem_plano(self):
        GestaoDoSalario.objects.create(user=self.a.usuario, categorias_configuradas=True)

        self.assertFalse(self.montar()['has_plan'])

    def test_os_meses_editaveis_sao_o_atual_e_o_seguinte(self):
        self.salvar_plano(seis_potes())

        self.assertEqual(
            [(self.montar(a, m)['editable'], self.montar(a, m)['is_current_month'])
             for a, m in ((2026, 10), (2026, 11), (2026, 12))],
            [(False, False), (True, True), (True, False)],
        )

    def test_dados_de_outro_usuario_nao_entram(self):
        self.salvar_plano(seis_potes())
        receita(self.a, '4000.00', date(2026, 11, 5))
        mercado_b = Category.objects.create(user=self.b.usuario, name='Mercado', type='EXPENSE')
        PadraoDeGasto.objects.create(user=self.b.usuario, categoria=mercado_b, valor=Decimal('999.00'))
        despesa(self.b, '500.00', date(2026, 11, 10), mercado_b, status='PENDING')

        corpo = self.montar()

        self.assertEqual(sum(Decimal(p['forecast_total']) for p in corpo['parts']), Decimal('0'))
        self.assertEqual(corpo['unassigned']['forecast_total'], '0.00')
