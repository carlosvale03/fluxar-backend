"""
Entradas que formam o salário do mês (PMES-01, PMES-03 a PMES-07, PMES-09,
PMES-10, PMES-12 e os Edge Cases da janela e da escolha vazia).

O caso do usuário: a Bolsa IC (R$ 4.000) e o Vale alimentação (R$ 437)
caem em 30/10 e pagam novembro; o Emprego (R$ 3.191,42) caiu em 06/10.
Hoje é 01/11/2026.
"""
from datetime import date
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from salario import entradas
from salario.models import DivisaoDoSalario, EntradaDoMes, GestaoDoSalario, PlanoDoMes
from transactions.models import Category

from .base import SalarioTestCase, categoria, despesa, hoje_em, receita


class EntradasTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 1)
        relogio.start()
        self.addCleanup(relogio.stop)
        # Subcategorias do Salário também são categorias de salário (SALARIO-14)
        self.cat_bolsa = categoria(self.a, 'Bolsa IC', mae=self.a.salario, tipo='INCOME')
        self.cat_vale = categoria(self.a, 'Vale alimentação', mae=self.a.salario, tipo='INCOME')
        self.bolsa = self.receita('4000.00', date(2026, 10, 30), 'Bolsa IC', self.cat_bolsa)
        self.vale = self.receita('437.00', date(2026, 10, 30), 'Vale alimentação', self.cat_vale)
        self.emprego = self.receita('3191.42', date(2026, 10, 6), 'Emprego')

    def receita(self, valor, data, descricao, cat=None, **extra):
        return receita(self.a, valor, data, categoria=cat, description=descricao, **extra)

    def confirmar(self, ano, mes, transacoes):
        return entradas.confirmar(self.a.usuario, ano, mes, transacoes)

    def sugeridas(self, ano=2026, mes=11):
        return [(t.description, t.date) for t in entradas.sugeridas(self.a.usuario, ano, mes)]

    def assertRecusa(self, mensagem, ano, mes, transacoes):
        with self.assertRaises(ValidationError) as erro:
            self.confirmar(ano, mes, transacoes)
        self.assertEqual(erro.exception.detail, {'transactions': [mensagem]})


class JanelaTests(EntradasTestCase):

    # PMES-01 ---------------------------------------------------------------

    def test_janela_vai_do_dia_1_do_mes_anterior_ao_fim_do_mes(self):
        self.assertEqual(entradas.janela(2026, 11), (date(2026, 10, 1), date(2026, 11, 30)))
        self.assertEqual(entradas.janela(2027, 1), (date(2026, 12, 1), date(2027, 1, 31)))

    def test_receitas_efetivadas_e_pendentes_da_janela_da_mais_recente(self):
        pendente = self.receita('500.00', date(2026, 11, 28), 'Freela', status='PENDING')
        primeiro_dia = self.receita('50.00', date(2026, 10, 1), 'Reembolso')
        # Fora: ajuste de saldo, despesa, antes e depois da janela e de outro usuário
        self.receita('800.00', date(2026, 11, 2), 'Ajuste', is_balance_adjustment=True)
        despesa(self.a, '90.00', date(2026, 11, 3), Category.objects.get(user=self.a.usuario, name='Lazer'))
        self.receita('3000.00', date(2026, 9, 30), 'Setembro')
        self.receita('3000.00', date(2026, 12, 1), 'Dezembro')
        receita(self.b, '5000.00', date(2026, 11, 5))

        lista = list(entradas.elegiveis(self.a.usuario, 2026, 11))

        self.assertEqual(lista[0], pendente)
        self.assertEqual(lista[-1], primeiro_dia)
        self.assertEqual(
            {t.pk for t in lista}, {pendente.pk, self.bolsa.pk, self.vale.pk, self.emprego.pk, primeiro_dia.pk},
        )


class PrimeiraSugestaoTests(EntradasTestCase):

    # PMES-05 ---------------------------------------------------------------

    def test_sugere_as_de_30_10_e_deixa_de_fora_a_de_06_10(self):
        premio = Category.objects.get(user=self.a.usuario, name='Prêmio', type='INCOME')
        # Nos 7 últimos dias, mas não é categoria de salário
        self.receita('700.00', date(2026, 10, 29), 'Prêmio', premio)
        # 24/10 é o oitavo dia antes do fim de outubro
        self.receita('100.00', date(2026, 10, 24), 'Adiantamento')
        dia_25 = self.receita('200.00', date(2026, 10, 25), 'Hora extra')

        sugeridas = entradas.sugeridas(self.a.usuario, 2026, 11)

        self.assertEqual({t.pk for t in sugeridas}, {self.bolsa.pk, self.vale.pk, dia_25.pk})

    def test_o_total_sugerido_e_4437_com_origem_sugestao(self):
        total, origem, lista = entradas.total(self.a.usuario, 2026, 11)

        self.assertEqual((total, origem), (Decimal('4437.00'), 'sugestao'))
        self.assertEqual({t.pk for t in lista}, {self.bolsa.pk, self.vale.pk})

    def test_mes_com_entradas_escolhidas_nao_tem_sugestao(self):
        self.confirmar(2026, 11, [self.bolsa])

        self.assertEqual(self.sugeridas(), [])


class SugestaoPeloMesAnteriorTests(EntradasTestCase):

    # PMES-06 ---------------------------------------------------------------

    def test_mesma_categoria_e_conta_a_ate_10_dias_fica_a_mais_proxima(self):
        self.confirmar(2026, 11, [self.bolsa, self.vale])
        perto = self.receita('4000.00', date(2026, 11, 28), 'Bolsa IC', self.cat_bolsa)
        self.receita('4000.00', date(2026, 12, 4), 'Bolsa IC tardia', self.cat_bolsa)
        # Fora: outra conta, outra categoria e a 11 dias
        self.receita('437.00', date(2026, 11, 30), 'Vale em outra conta', self.cat_vale, conta=self.a.poupanca)
        self.receita('437.00', date(2026, 11, 30), 'Vale no Salário', self.a.salario)
        self.receita('437.00', date(2026, 12, 11), 'Vale atrasado', self.cat_vale)

        self.assertEqual(self.sugeridas(2026, 12), [('Bolsa IC', perto.date)])

    def test_no_dia_31_usa_o_ultimo_dia_do_mes_seguinte(self):
        dia_31 = self.receita('4000.00', date(2026, 10, 31), 'Bolsa IC', self.cat_bolsa)
        self.confirmar(2026, 11, [dia_31])
        # A 10 dias de 30/11, o último dia de novembro
        self.receita('4000.00', date(2026, 11, 20), 'Bolsa IC de novembro', self.cat_bolsa)

        self.assertEqual(self.sugeridas(2026, 12), [('Bolsa IC de novembro', date(2026, 11, 20))])

    def test_cada_receita_e_sugerida_uma_vez_so(self):
        self.confirmar(2026, 11, [self.bolsa, self.vale])
        self.receita('4000.00', date(2026, 11, 30), 'Bolsa IC', self.cat_bolsa)

        self.assertEqual(self.sugeridas(2026, 12), [('Bolsa IC', date(2026, 11, 30))])


class UsoEmOutroMesTests(EntradasTestCase):

    # PMES-04 ---------------------------------------------------------------

    def test_a_entrada_ja_usada_nao_e_sugerida(self):
        adiantada = self.receita('4000.00', date(2026, 11, 28), 'Bolsa adiantada', self.cat_bolsa)
        self.confirmar(2026, 11, [self.bolsa, adiantada])
        # Para 30/10 (alvo 30/11), 28/11 já conta em novembro; fica 03/12
        self.receita('4000.00', date(2026, 12, 3), 'Bolsa IC', self.cat_bolsa)

        sugeridas = self.sugeridas(2026, 12)

        self.assertNotIn(('Bolsa adiantada', date(2026, 11, 28)), sugeridas)
        self.assertEqual(sugeridas, [('Bolsa IC', date(2026, 12, 3))])

    def test_confirmar_com_entrada_de_outro_mes_recusa(self):
        self.confirmar(2026, 10, [self.bolsa])

        self.assertRecusa('Esta entrada já conta em outubro de 2026.', 2026, 11, [self.vale, self.bolsa])

        self.assertFalse(EntradaDoMes.objects.filter(plano__mes=11).exists())
        self.assertEqual(list(EntradaDoMes.objects.values_list('transacao_id', flat=True)), [self.bolsa.pk])

    def test_a_listagem_marca_a_usada_a_escolhida_e_a_sugerida(self):
        self.confirmar(2026, 10, [self.bolsa])
        self.confirmar(2026, 11, [self.vale])

        lista = {item['description']: item for item in entradas.listagem(self.a.usuario, 2026, 11)}

        self.assertEqual(lista['Bolsa IC']['used_in'], {'year': 2026, 'month': 10})
        self.assertEqual((lista['Bolsa IC']['selected'], lista['Bolsa IC']['suggested']), (False, False))
        self.assertEqual((lista['Vale alimentação']['selected'], lista['Vale alimentação']['used_in']), (True, None))
        self.assertEqual(
            {k: lista['Vale alimentação'][k] for k in ('date', 'amount', 'account_name', 'category_name', 'status')},
            {'date': '2026-10-30', 'amount': '437.00', 'account_name': 'Corrente A',
             'category_name': 'Vale alimentação', 'status': 'COMPLETED'},
        )


    def test_a_entrada_diz_se_ja_foi_dividida_e_se_pode_ser(self):
        # AD-064: "Dividida em dd/mm" ou "A dividir" na etapa Entradas
        DivisaoDoSalario.objects.create(
            user=self.a.usuario, recebimento=self.vale, recebimento_ref=self.vale.pk,
            valor_recebido=Decimal('437.00'), total=Decimal('437.00'), livre=Decimal('0.00'),
        )

        lista = {item['description']: item for item in entradas.listagem(self.a.usuario, 2026, 11)}

        self.assertEqual(lista['Vale alimentação']['division']['id'], str(DivisaoDoSalario.objects.get().pk))
        self.assertEqual((lista['Bolsa IC']['division'], lista['Bolsa IC']['can_divide']), (None, True))


class ConfirmarTests(EntradasTestCase):

    # PMES-03 ---------------------------------------------------------------

    def test_confirmar_grava_a_escolha_e_marca_o_mes(self):
        plano_do_mes = self.confirmar(2026, 11, [self.bolsa, self.vale])

        self.assertEqual(set(plano_do_mes.entradas.values_list('transacao_id', flat=True)), {self.bolsa.pk, self.vale.pk})
        self.assertIsNotNone(plano_do_mes.entradas_confirmadas_em)

    def test_confirmar_de_novo_troca_a_escolha(self):
        self.confirmar(2026, 11, [self.bolsa, self.vale])

        self.confirmar(2026, 11, [self.vale])
        self.confirmar(2026, 11, [self.vale])

        self.assertEqual(list(EntradaDoMes.objects.values_list('transacao_id', flat=True)), [self.vale.pk])

    # Edge Cases --------------------------------------------------------------

    def test_entrada_fora_da_janela_recusa(self):
        setembro = self.receita('3000.00', date(2026, 9, 30), 'Setembro')

        self.assertRecusa('A entrada não está na janela do mês.', 2026, 11, [self.bolsa, setembro])

        self.assertFalse(EntradaDoMes.objects.exists())

    def test_confirmar_sem_nenhuma_entrada_apaga_a_escolha(self):
        self.confirmar(2026, 11, [self.bolsa, self.vale])

        plano_do_mes = self.confirmar(2026, 11, [])

        self.assertFalse(EntradaDoMes.objects.exists())
        self.assertIsNone(plano_do_mes.entradas_confirmadas_em)


class TotalTests(EntradasTestCase):

    # PMES-03, PMES-09, PMES-10 -----------------------------------------------

    def test_total_soma_os_valores_atuais_das_escolhidas(self):
        self.confirmar(2026, 11, [self.bolsa, self.vale])
        self.assertEqual(entradas.total(self.a.usuario, 2026, 11)[:2], (Decimal('4437.00'), 'entradas'))

        self.vale.amount = Decimal('500.00')
        self.vale.save()
        self.assertEqual(entradas.total(self.a.usuario, 2026, 11)[:2], (Decimal('4500.00'), 'entradas'))

        self.bolsa.delete()
        total, origem, lista = entradas.total(self.a.usuario, 2026, 11)
        self.assertEqual((total, origem, lista), (Decimal('500.00'), 'entradas', [self.vale]))

    def test_entrada_pendente_que_vira_efetivada_continua_com_o_mesmo_valor(self):
        freela = self.receita('500.00', date(2026, 11, 20), 'Freela', status='PENDING')
        self.confirmar(2026, 11, [freela])

        freela.status = 'COMPLETED'
        freela.save()

        self.assertEqual(entradas.total(self.a.usuario, 2026, 11)[:2], (Decimal('500.00'), 'entradas'))

    # PMES-12 ---------------------------------------------------------------

    def test_valor_esperado_so_vale_sem_entradas(self):
        gestao = GestaoDoSalario.objects.create(user=self.a.usuario)
        plano_do_mes = PlanoDoMes.objects.create(gestao=gestao, ano=2026, mes=12, valor_esperado=Decimal('2500.00'))
        self.confirmar(2026, 11, [self.bolsa])

        # Dezembro: sem entradas nem sugestão (nada perto de 30/11)
        self.assertEqual(entradas.total(self.a.usuario, 2026, 12, plano_do_mes), (Decimal('2500.00'), 'informado', []))

        dezembro = self.receita('4000.00', date(2026, 12, 1), 'Bolsa IC', self.cat_bolsa)
        self.confirmar(2026, 12, [dezembro])
        plano_do_mes.refresh_from_db()
        self.assertEqual(entradas.total(self.a.usuario, 2026, 12, plano_do_mes)[:2], (Decimal('4000.00'), 'entradas'))

    def test_sem_entradas_sugestao_nem_valor_esperado_nao_ha_total(self):
        self.assertEqual(entradas.total(self.a.usuario, 2027, 1), (None, None, []))
