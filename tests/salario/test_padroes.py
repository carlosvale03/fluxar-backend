"""
Padrões de gasto e sugestões (PLANO-07 a PLANO-09, PLANO-11 a PLANO-13 e o
Edge Case do ajuste de saldo).

Hoje é 15/11/2026: os 3 últimos meses completos são agosto, setembro e
outubro.
"""
from datetime import date
from decimal import Decimal

from salario import padroes
from salario.models import PadraoDeGasto
from transactions.models import Transaction

from .base import SalarioTestCase, categoria, despesa, hoje_em

AGO, SET, OUT = date(2026, 8, 10), date(2026, 9, 10), date(2026, 10, 10)


class PadroesTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        self.mercado = categoria(self.a, 'Mercado')
        self.lazer = categoria(self.a, 'Lazer')
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)

    def sugestoes(self):
        return {s['category_name']: s for s in padroes.padroes_em_json(self.a.usuario)['suggestions']}


class SugestaoTests(PadroesTestCase):

    # PLANO-08 --------------------------------------------------------------

    def test_300_0_e_401_sugerem_234(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)

        sugestao = self.sugestoes()['Mercado']

        self.assertEqual(sugestao['suggested_value'], '234.00')
        self.assertEqual(sugestao['average'], '233.67')
        self.assertEqual(sugestao['months_with_spending'], 2)
        self.assertEqual(sugestao['category'], str(self.mercado.pk))
        self.assertEqual(padroes.medias_por_categoria(self.a.usuario)[self.mercado.pk].quantize(Decimal('0.01')),
                         Decimal('233.67'))

    def test_media_inteira_nao_sobe_um_real(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '300.00', SET, self.mercado)
        despesa(self.a, '300.00', OUT, self.mercado)

        self.assertEqual(self.sugestoes()['Mercado']['suggested_value'], '300.00')

    def test_poucos_centavos_acima_do_real_sobem_para_o_proximo_real(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '301.00', OUT, self.mercado)

        # 601 / 3 = 200,33
        self.assertEqual(self.sugestoes()['Mercado']['suggested_value'], '201.00')

    def test_subcategoria_soma_na_categoria_principal(self):
        feira = categoria(self.a, 'Feira', mae=self.mercado)
        despesa(self.a, '100.00', AGO, self.mercado)
        despesa(self.a, '200.00', AGO, feira)
        despesa(self.a, '300.00', SET, feira)

        sugestoes = self.sugestoes()

        self.assertEqual(sugestoes['Mercado']['suggested_value'], '200.00')
        self.assertEqual(sugestoes['Mercado']['months_with_spending'], 2)
        self.assertNotIn('Feira', sugestoes)

    def test_ajuste_de_saldo_fica_fora(self):
        despesa(self.a, '100.00', AGO, self.mercado)
        despesa(self.a, '100.00', SET, self.mercado)
        despesa(self.a, '900.00', OUT, self.mercado, is_balance_adjustment=True)
        despesa(self.a, '500.00', SET, self.lazer, is_balance_adjustment=True)
        despesa(self.a, '500.00', OUT, self.lazer, is_balance_adjustment=True)

        sugestoes = self.sugestoes()

        # (100 + 100 + 0) / 3
        self.assertEqual(sugestoes['Mercado']['average'], '66.67')
        self.assertEqual(sugestoes['Mercado']['suggested_value'], '67.00')
        self.assertNotIn('Lazer', sugestoes)

    # PLANO-07 --------------------------------------------------------------

    def test_gasto_em_1_de_3_meses_nao_sugere(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '50.00', SET, self.lazer)
        despesa(self.a, '50.00', OUT, self.lazer)

        sugestoes = self.sugestoes()

        self.assertNotIn('Mercado', sugestoes)
        self.assertIn('Lazer', sugestoes)

    def test_categoria_inativa_nao_e_sugerida(self):
        despesa(self.a, '50.00', SET, self.lazer)
        despesa(self.a, '50.00', OUT, self.lazer)
        self.lazer.is_active = False
        self.lazer.save()

        self.assertNotIn('Lazer', self.sugestoes())

    # PLANO-13 --------------------------------------------------------------

    def test_com_2_meses_de_historico_so_sugere_com_gasto_nos_2(self):
        despesa(self.a, '100.00', SET, self.mercado)
        despesa(self.a, '201.00', OUT, self.mercado)
        despesa(self.a, '80.00', OUT, self.lazer)

        resposta = padroes.padroes_em_json(self.a.usuario)
        sugestoes = {s['category_name']: s for s in resposta['suggestions']}

        self.assertEqual(resposta['months_used'], 2)
        # (100 + 201) / 2 = 150,50
        self.assertEqual(sugestoes['Mercado']['average'], '150.50')
        self.assertEqual(sugestoes['Mercado']['suggested_value'], '151.00')
        self.assertNotIn('Lazer', sugestoes)

    def test_com_1_mes_de_historico_sugere_com_gasto_nesse_mes(self):
        despesa(self.a, '120.00', OUT, self.mercado)

        resposta = padroes.padroes_em_json(self.a.usuario)
        sugestoes = {s['category_name']: s for s in resposta['suggestions']}

        self.assertEqual(resposta['months_used'], 1)
        self.assertEqual(sugestoes['Mercado']['suggested_value'], '120.00')
        self.assertEqual(sugestoes['Mercado']['months_with_spending'], 1)

    def test_sem_historico_nao_ha_sugestao(self):
        resposta = padroes.padroes_em_json(self.a.usuario)

        self.assertEqual(resposta, {'months_used': 0, 'patterns': [], 'suggestions': []})


class PadraoSalvoTests(PadroesTestCase):

    def setUp(self):
        super().setUp()
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)

    # PLANO-09 --------------------------------------------------------------

    def test_salvar_cria_e_depois_atualiza_o_padrao(self):
        padroes.salvar(self.a.usuario, self.mercado, Decimal('234.00'))
        padroes.salvar(self.a.usuario, self.mercado, Decimal('250.00'))

        self.assertEqual(
            list(PadraoDeGasto.objects.filter(user=self.a.usuario).values_list('categoria_id', 'valor')),
            [(self.mercado.pk, Decimal('250.00'))],
        )

    def test_padrao_de_categoria_sem_historico_tambem_e_salvo(self):
        padroes.salvar(self.a.usuario, self.lazer, Decimal('120.00'))

        resposta = padroes.padroes_em_json(self.a.usuario)

        self.assertEqual(resposta['patterns'], [
            {'category': str(self.lazer.pk), 'category_name': 'Lazer', 'value': '120.00', 'average': '0.00'},
        ])

    def test_excluir_apaga_o_padrao_e_a_categoria_volta_a_ser_sugerida(self):
        padroes.salvar(self.a.usuario, self.mercado, Decimal('234.00'))

        padroes.excluir(self.a.usuario, self.mercado)

        self.assertFalse(PadraoDeGasto.objects.filter(user=self.a.usuario).exists())
        self.assertIn('Mercado', self.sugestoes())

    # PLANO-11 --------------------------------------------------------------

    def test_categoria_com_padrao_nao_e_sugerida_e_mostra_a_media_ao_lado(self):
        padroes.salvar(self.a.usuario, self.mercado, Decimal('500.00'))

        resposta = padroes.padroes_em_json(self.a.usuario)

        self.assertEqual(resposta['suggestions'], [])
        self.assertEqual(resposta['patterns'], [
            {'category': str(self.mercado.pk), 'category_name': 'Mercado', 'value': '500.00', 'average': '233.67'},
        ])
        # Um gasto novo muda a média, não o valor salvo
        despesa(self.a, '300.00', SET, self.mercado)
        padrao = padroes.padroes_em_json(self.a.usuario)['patterns'][0]
        self.assertEqual((padrao['value'], padrao['average']), ('500.00', '333.67'))
        self.assertEqual(PadraoDeGasto.objects.get(user=self.a.usuario).valor, Decimal('500.00'))


class RecusaTests(PadroesTestCase):

    def setUp(self):
        super().setUp()
        # Média de R$ 200,00
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '300.00', OUT, self.mercado)
        padroes.recusar(self.a.usuario, self.mercado)

    # PLANO-12 --------------------------------------------------------------

    def test_recusar_tira_a_sugestao(self):
        self.assertNotIn('Mercado', self.sugestoes())
        self.assertFalse(PadraoDeGasto.objects.exists())

    def test_media_que_muda_exatamente_20_por_cento_continua_recusada(self):
        # 720 / 3 = 240, 20% acima de 200
        despesa(self.a, '120.00', SET, self.mercado)

        self.assertNotIn('Mercado', self.sugestoes())

    def mudar_outubro(self, valor):
        outubro = Transaction.objects.get(user=self.a.usuario, category=self.mercado, date=OUT)
        outubro.amount = Decimal(valor)
        outubro.save()

    def test_media_que_cai_20_por_cento_continua_recusada(self):
        # Outubro passa de 300 para 180: 480 / 3 = 160, 20% abaixo de 200
        self.mudar_outubro('180.00')

        self.assertNotIn('Mercado', self.sugestoes())

    def test_media_que_muda_mais_de_20_por_cento_volta_a_ser_sugerida(self):
        # 750 / 3 = 250, 25% acima de 200
        despesa(self.a, '150.00', SET, self.mercado)

        sugestao = self.sugestoes()['Mercado']

        self.assertEqual(sugestao['suggested_value'], '250.00')

    def test_media_que_cai_mais_de_20_por_cento_volta_a_ser_sugerida(self):
        # Outubro passa de 300 para 150: 450 / 3 = 150, 25% abaixo de 200
        self.mudar_outubro('150.00')

        self.assertEqual(self.sugestoes()['Mercado']['suggested_value'], '150.00')
