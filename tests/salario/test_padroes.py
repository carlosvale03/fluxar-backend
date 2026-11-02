"""
Média do mês por categoria (PMES-35, PMES-54, PMES-55 e o Edge Case do
ajuste de saldo).

Hoje é 15/11/2026: a janela de novembro e de dezembro é agosto, setembro e
outubro.

Os testes de gravar, excluir, recusar e sugerir padrão saíram com o código:
não existe mais padrão salvo nem recusa (AD-063, PMES-55).
"""
from datetime import date
from decimal import Decimal

from django.db import connection

from salario import padroes
from salario.models import CategoriaNaParte, GestaoDoSalario

from .base import SalarioTestCase, categoria, despesa, hoje_em
from .test_ids_das_partes import seis_potes

AGO, SET, OUT = date(2026, 8, 10), date(2026, 9, 10), date(2026, 10, 10)


class PadroesTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        self.mercado = categoria(self.a, 'Mercado')
        self.pets = categoria(self.a, 'Pets')
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)

    def media(self, cat, ano=2026, mes=11):
        return padroes.medias(self.a.usuario, ano, mes)[cat.pk]


class JanelaTests(PadroesTestCase):

    # PMES-35 ---------------------------------------------------------------

    def test_novembro_e_dezembro_planejados_em_novembro_usam_agosto_a_outubro(self):
        self.assertEqual(padroes.janela(2026, 11), [(2026, 8), (2026, 9), (2026, 10)])
        self.assertEqual(padroes.janela(2026, 12), [(2026, 8), (2026, 9), (2026, 10)])

    def test_mes_passado_usa_os_3_meses_antes_dele(self):
        self.assertEqual(padroes.janela(2026, 10), [(2026, 7), (2026, 8), (2026, 9)])

    def test_dezembro_planejado_em_dezembro_usa_setembro_a_novembro(self):
        with hoje_em(2026, 12, 2):
            self.assertEqual(padroes.janela(2026, 12), [(2026, 9), (2026, 10), (2026, 11)])


class MediaTests(PadroesTestCase):

    # PMES-35 ---------------------------------------------------------------

    def test_300_0_e_401_dao_234_com_o_gasto_de_cada_mes(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)

        media = self.media(self.mercado)

        # 701 / 3 = 233,67, para cima no real inteiro
        self.assertEqual(media['average'], Decimal('234.00'))
        self.assertEqual(media['months'], [
            {'year': 2026, 'month': 8, 'spent': Decimal('300.00'), 'excluded': False},
            {'year': 2026, 'month': 9, 'spent': Decimal('0.00'), 'excluded': False},
            {'year': 2026, 'month': 10, 'spent': Decimal('401.00'), 'excluded': False},
        ])
        self.assertEqual(media['spent_months'], 2)

    def test_media_inteira_nao_sobe_um_real(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '300.00', SET, self.mercado)
        despesa(self.a, '300.00', OUT, self.mercado)

        self.assertEqual(self.media(self.mercado)['average'], Decimal('300.00'))

    def test_poucos_centavos_acima_do_real_sobem_para_o_proximo_real(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '301.00', OUT, self.mercado)

        # 601 / 3 = 200,33
        self.assertEqual(self.media(self.mercado)['average'], Decimal('201.00'))

    def test_subcategoria_soma_na_categoria_principal(self):
        feira = categoria(self.a, 'Feira', mae=self.mercado)
        despesa(self.a, '100.00', AGO, self.mercado)
        despesa(self.a, '200.00', AGO, feira)
        despesa(self.a, '300.00', SET, feira)

        medias = padroes.medias(self.a.usuario, 2026, 11)

        # (300 + 300 + 0) / 3
        self.assertEqual(medias[self.mercado.pk]['average'], Decimal('200.00'))
        self.assertEqual(medias[self.mercado.pk]['spent_months'], 2)
        self.assertNotIn(feira.pk, medias)

    def test_ajuste_de_saldo_fica_fora(self):
        despesa(self.a, '100.00', AGO, self.mercado)
        despesa(self.a, '100.00', SET, self.mercado)
        despesa(self.a, '900.00', OUT, self.mercado, is_balance_adjustment=True)
        despesa(self.a, '500.00', SET, self.pets, is_balance_adjustment=True)
        despesa(self.a, '500.00', OUT, self.pets, is_balance_adjustment=True)

        # (100 + 100 + 0) / 3 = 66,67
        self.assertEqual(self.media(self.mercado)['average'], Decimal('67.00'))
        self.assertEqual(self.media(self.pets)['average'], Decimal('0.00'))

    def test_gasto_em_2_de_3_meses_da_media_e_em_1_da_zero(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '50.00', SET, self.pets)
        despesa(self.a, '50.00', OUT, self.pets)

        self.assertEqual(self.media(self.mercado)['average'], Decimal('0.00'))
        self.assertEqual(self.media(self.mercado)['spent_months'], 1)
        # 100 / 3 = 33,33
        self.assertEqual(self.media(self.pets)['average'], Decimal('34.00'))

    def test_categoria_inativa_fica_fora(self):
        despesa(self.a, '50.00', SET, self.pets)
        despesa(self.a, '50.00', OUT, self.pets)
        self.pets.is_active = False
        self.pets.save()

        self.assertNotIn(self.pets.pk, padroes.medias(self.a.usuario, 2026, 11))

    def test_com_2_meses_de_historico_exige_gasto_nos_2(self):
        despesa(self.a, '100.00', SET, self.mercado)
        despesa(self.a, '201.00', OUT, self.mercado)
        despesa(self.a, '80.00', OUT, self.pets)

        # (100 + 201) / 2 = 150,50
        self.assertEqual(self.media(self.mercado)['average'], Decimal('151.00'))
        self.assertEqual([(m['year'], m['month']) for m in self.media(self.mercado)['months']],
                         [(2026, 9), (2026, 10)])
        self.assertEqual(self.media(self.pets)['average'], Decimal('0.00'))

    def test_com_1_mes_de_historico_basta_o_gasto_nesse_mes(self):
        despesa(self.a, '120.00', OUT, self.mercado)

        self.assertEqual(self.media(self.mercado)['average'], Decimal('120.00'))

    def test_sem_historico_a_media_e_zero(self):
        self.assertEqual(self.media(self.mercado), {'average': Decimal('0.00'), 'months': [], 'spent_months': 0, 'atypical': None})

    def test_dezembro_planejado_em_dezembro_recalcula_pela_janela_dele(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)
        despesa(self.a, '500.00', date(2026, 11, 10), self.mercado)

        with hoje_em(2026, 12, 2):
            # Setembro a novembro: (0 + 401 + 500) / 3 = 300,33
            self.assertEqual(self.media(self.mercado, 2026, 12)['average'], Decimal('301.00'))


class ConsultaTests(PadroesTestCase):

    # PMES-54 ---------------------------------------------------------------

    def test_traz_a_media_os_3_meses_e_o_pote(self):
        self.salvar_plano(seis_potes())
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        necessidades = gestao.partes.get(nome='Necessidades')
        CategoriaNaParte.objects.create(gestao=gestao, categoria=self.mercado, parte=necessidades)
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)

        corpo = padroes.consulta(self.a.usuario, 2026, 11)

        self.assertEqual(
            corpo['months'], [{'year': 2026, 'month': 8}, {'year': 2026, 'month': 9}, {'year': 2026, 'month': 10}],
        )
        self.assertEqual([c for c in corpo['categories'] if c['category_name'] in ('Mercado', 'Pets')], [
            {
                'category': str(self.mercado.pk), 'category_name': 'Mercado',
                'part': {'id': str(necessidades.pk), 'name': 'Necessidades'}, 'outside': False,
                'average': '234.00',
                'months': [
                    {'year': 2026, 'month': 8, 'spent': '300.00', 'excluded': False},
                    {'year': 2026, 'month': 9, 'spent': '0.00', 'excluded': False},
                    {'year': 2026, 'month': 10, 'spent': '401.00', 'excluded': False},
                ],
            },
            {
                'category': str(self.pets.pk), 'category_name': 'Pets', 'part': None, 'outside': False,
                'average': '0.00',
                'months': [
                    {'year': 2026, 'month': 8, 'spent': '0.00', 'excluded': False},
                    {'year': 2026, 'month': 9, 'spent': '0.00', 'excluded': False},
                    {'year': 2026, 'month': 10, 'spent': '0.00', 'excluded': False},
                ],
            },
        ])


    def test_distingue_a_distribuir_de_fora_dos_potes(self):
        self.salvar_plano(seis_potes())
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        CategoriaNaParte.objects.create(gestao=gestao, categoria=self.mercado, parte=None)

        por_nome = {c['category_name']: c for c in padroes.consulta(self.a.usuario, 2026, 11)['categories']}

        self.assertEqual((por_nome['Mercado']['part'], por_nome['Mercado']['outside']), (None, True))
        self.assertEqual((por_nome['Pets']['part'], por_nome['Pets']['outside']), (None, False))


class TabelasAntigasTests(PadroesTestCase):

    # PMES-55 ---------------------------------------------------------------

    def test_as_tabelas_dos_padroes_salvos_e_das_recusas_nao_existem(self):
        tabelas = connection.introspection.table_names()

        self.assertNotIn('salario_padraodegasto', tabelas)
        self.assertNotIn('salario_sugestaorecusada', tabelas)


class MesAtipicoTests(PadroesTestCase):

    # AD-066 ----------------------------------------------------------------

    def test_outubro_acima_de_3_vezes_a_mediana_fica_fora_da_media(self):
        despesa(self.a, '220.80', AGO, self.mercado)
        despesa(self.a, '80.91', SET, self.mercado)
        despesa(self.a, '23223.00', OUT, self.mercado, description='Moto')
        despesa(self.a, '1340.45', date(2026, 10, 20), self.mercado, description='Revisão')

        media = self.media(self.mercado)

        # (220,80 + 80,91) / 2 = 150,855, para cima no real inteiro
        self.assertEqual(media['average'], Decimal('151.00'))
        self.assertEqual(
            [(m['month'], m['spent'], m['excluded']) for m in media['months']],
            [(8, Decimal('220.80'), False), (9, Decimal('80.91'), False), (10, Decimal('24563.45'), True)],
        )
        self.assertEqual((media['spent_months'], media['atypical']), (2, (2026, 10)))

    def test_gasto_de_ate_3_vezes_a_mediana_continua_na_media(self):
        despesa(self.a, '100.00', AGO, self.mercado)
        despesa(self.a, '100.00', SET, self.mercado)
        despesa(self.a, '300.00', OUT, self.mercado)

        media = self.media(self.mercado)

        self.assertEqual((media['average'], media['atypical']), (Decimal('167.00'), None))

    def test_mediana_zero_nao_marca_mes_atipico(self):
        # Histórico desde agosto, em outra categoria
        despesa(self.a, '10.00', AGO, self.pets)
        despesa(self.a, '5000.00', OUT, self.mercado)

        media = self.media(self.mercado)

        # Gasto em 1 dos 3 meses: sem média, e nenhum mês fora
        self.assertEqual((media['average'], media['atypical']), (Decimal('0.00'), None))
        self.assertEqual([m['excluded'] for m in media['months']], [False, False, False])

    def test_sem_o_mes_atipico_um_mes_so_com_gasto_nao_da_media(self):
        despesa(self.a, '100.00', AGO, self.mercado)
        despesa(self.a, '5000.00', OUT, self.mercado)

        media = self.media(self.mercado)

        # Mediana 100: outubro fica fora, e só agosto tem gasto entre os outros dois
        self.assertEqual((media['average'], media['atypical'], media['spent_months']), (Decimal('0.00'), (2026, 10), 1))

    def test_sem_o_mes_atipico_vale_a_regra_dos_meses_com_gasto(self):
        despesa(self.a, '100.00', AGO, self.mercado)
        despesa(self.a, '100.00', SET, self.mercado)
        despesa(self.a, '900.00', OUT, self.mercado)
        despesa(self.a, '50.00', SET, self.pets)
        despesa(self.a, '40.00', AGO, self.pets)
        despesa(self.a, '500.00', OUT, self.pets)

        self.assertEqual(self.media(self.mercado)['average'], Decimal('100.00'))
        # Pets: mediana 50, outubro fora, (40 + 50) / 2 = 45
        self.assertEqual(self.media(self.pets)['average'], Decimal('45.00'))
