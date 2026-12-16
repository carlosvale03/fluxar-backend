"""
Total do mês, certos e meses planejáveis (PLANO-17, PLANO-20, PLANO-21,
PLANO-25, PMES-03, PMES-05, PMES-07, PMES-12, PMES-13 e o Edge Case do ajuste
de saldo). PLANO-15 e PLANO-16 foram substituídos pelas entradas do mês
(AD-060).

Hoje é 15/11/2026, salvo onde o teste muda o relógio.
"""
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from accounts.models import CreditCard
from salario import entradas, planejamento
from salario.models import GestaoDoSalario, PlanoDoMes
from transactions.models import Category, RecurringTransaction

from .base import SalarioTestCase, categoria, despesa, hoje_em, receita


class PlanejamentoTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)


class TotalDoMesTests(PlanejamentoTestCase):

    # PMES-05, PMES-07 (substituem PLANO-15, AD-060) -------------------------

    def test_sem_entradas_escolhidas_os_salarios_efetivados_e_pendentes_do_mes_sao_sugeridos(self):
        receita(self.a, '3000.00', date(2026, 11, 5))
        receita(self.a, '1500.00', date(2026, 11, 20), status='PENDING')
        # Fora: antes dos 7 últimos dias de outubro, receita que não é salário e salário de outro usuário
        receita(self.a, '9000.00', date(2026, 10, 5))
        premio = Category.objects.get(user=self.a.usuario, name='Prêmio')
        receita(self.a, '700.00', date(2026, 11, 8), categoria=premio)
        receita(self.b, '5000.00', date(2026, 11, 5))

        total, origem, _ = planejamento.total_do_mes(self.a.usuario, 2026, 11)

        self.assertEqual((total, origem), (Decimal('4500.00'), 'sugestao'))

    def test_ajuste_de_saldo_nao_entra_no_total(self):
        receita(self.a, '3000.00', date(2026, 11, 5))
        receita(self.a, '800.00', date(2026, 11, 6), is_balance_adjustment=True)

        self.assertEqual(planejamento.total_do_mes(self.a.usuario, 2026, 11)[:2], (Decimal('3000.00'), 'sugestao'))

    # PMES-03 ---------------------------------------------------------------

    def test_com_entradas_escolhidas_o_total_e_a_soma_delas(self):
        bolsa = receita(self.a, '4000.00', date(2026, 10, 30))
        receita(self.a, '3000.00', date(2026, 11, 5))
        entradas.confirmar(self.a.usuario, 2026, 11, [bolsa])

        self.assertEqual(
            planejamento.total_do_mes(self.a.usuario, 2026, 11), (Decimal('4000.00'), 'entradas', [bolsa]),
        )

    # PMES-13 (substitui PLANO-16, AD-060) ------------------------------------

    def test_sem_salario_no_mes_a_media_do_historico_nao_vira_o_total(self):
        receita(self.a, '3000.00', date(2026, 8, 5))
        receita(self.a, '3000.00', date(2026, 9, 5))
        receita(self.a, '3600.00', date(2026, 10, 5))

        self.assertEqual(planejamento.total_do_mes(self.a.usuario, 2026, 11), (None, None, []))

    def test_o_mes_seguinte_sem_salario_tambem_fica_sem_total(self):
        receita(self.a, '3000.00', date(2026, 10, 5))
        receita(self.a, '3100.00', date(2026, 11, 5))

        self.assertEqual(planejamento.total_do_mes(self.a.usuario, 2026, 12), (None, None, []))

    # PLANO-17, PMES-12 -------------------------------------------------------

    def test_sem_entradas_usa_o_valor_esperado(self):
        gestao = GestaoDoSalario.objects.create(user=self.a.usuario)
        plano_do_mes = PlanoDoMes.objects.create(gestao=gestao, ano=2026, mes=11, valor_esperado=Decimal('2500.00'))

        total = planejamento.total_do_mes(self.a.usuario, 2026, 11, plano_do_mes)

        self.assertEqual(total, (Decimal('2500.00'), 'informado', []))

    def test_historico_so_de_despesas_tambem_pede_o_valor_esperado(self):
        despesa(self.a, '300.00', date(2026, 10, 5), categoria(self.a, 'Mercado'))
        gestao = GestaoDoSalario.objects.create(user=self.a.usuario)
        plano_do_mes = PlanoDoMes.objects.create(gestao=gestao, ano=2026, mes=11, valor_esperado=Decimal('2500.00'))

        self.assertEqual(
            planejamento.total_do_mes(self.a.usuario, 2026, 11, plano_do_mes), (Decimal('2500.00'), 'informado', []),
        )

    def test_sem_entradas_sugestao_nem_valor_esperado_nao_ha_total(self):
        self.assertEqual(planejamento.total_do_mes(self.a.usuario, 2026, 11), (None, None, []))


class CertosTests(PlanejamentoTestCase):

    def setUp(self):
        super().setUp()
        self.casa = Category.objects.get(user=self.a.usuario, name='Casa', type='EXPENSE')
        self.aluguel = Category.objects.get(user=self.a.usuario, name='Aluguel', parent=self.casa)
        self.saude = categoria(self.a, 'Saúde')
        self.lazer = Category.objects.get(user=self.a.usuario, name='Lazer', type='EXPENSE')
        self.cartao = CreditCard.objects.create(
            user=self.a.usuario, name='Cartão', limit=Decimal('5000.00'), closing_day=10, due_day=20,
            account=self.a.conta,
        )
        self.serie = RecurringTransaction.objects.create(
            user=self.a.usuario, description='Aluguel', amount=Decimal('1200.00'), type='EXPENSE',
            account=self.a.conta, category=self.aluguel, frequency='MONTHLY', start_date=date(2026, 9, 10),
        )

    def compra_no_cartao(self, valor, data_da_compra, categoria_, parcela=None, total=None, status='PENDING'):
        return despesa(
            self.a, valor, date(2026, 12, 20), categoria_, status=status, tipo='CREDIT_CARD',
            credit_card=self.cartao, purchase_date=data_da_compra, description='Ótica',
            is_installment=parcela is not None, installment_number=parcela, installment_total=total,
        )

    def resumo(self, certos):
        return {
            categoria_id: [(c['description'], c['date'], c['amount'], c['origin']) for c in lista]
            for categoria_id, lista in certos.items()
        }

    # PLANO-20, PLANO-21 ----------------------------------------------------

    def test_recorrente_parcela_e_pendente_entram_com_a_origem_e_a_avulsa_efetivada_nao(self):
        despesa(self.a, '1200.00', date(2026, 11, 10), self.aluguel, status='PENDING',
                recurring_source=self.serie, description='Aluguel')
        # Parcela 2 de 3 de uma compra de 20/10: conta em 20/11
        self.compra_no_cartao('210.00', date(2026, 10, 20), self.saude, parcela=2, total=3)
        despesa(self.a, '90.00', date(2026, 11, 25), self.lazer, status='PENDING', description='Show')
        # Fora: avulsa efetivada, parcela de outro mês, recorrente de dezembro e ajuste de saldo
        despesa(self.a, '60.00', date(2026, 11, 12), self.lazer, description='Cinema')
        self.compra_no_cartao('210.00', date(2026, 10, 20), self.saude, parcela=1, total=3)
        despesa(self.a, '1200.00', date(2026, 12, 10), self.aluguel, status='PENDING', recurring_source=self.serie)
        despesa(self.a, '40.00', date(2026, 11, 3), self.lazer, status='PENDING', is_balance_adjustment=True)

        certos = planejamento.certos(self.a.usuario, 2026, 11)

        self.assertEqual(self.resumo(certos), {
            self.casa.pk: [('Aluguel', '2026-11-10', Decimal('1200.00'), 'recurring')],
            self.saude.pk: [('Ótica', '2026-11-20', Decimal('210.00'), 'card_or_installment')],
            self.lazer.pk: [('Show', '2026-11-25', Decimal('90.00'), 'pending')],
        })

    def test_recorrente_ja_efetivada_continua_certa(self):
        despesa(self.a, '1200.00', date(2026, 11, 10), self.aluguel, recurring_source=self.serie,
                description='Aluguel')

        self.assertEqual(self.resumo(planejamento.certos(self.a.usuario, 2026, 11)), {
            self.casa.pk: [('Aluguel', '2026-11-10', Decimal('1200.00'), 'recurring')],
        })

    def test_compra_no_cartao_pendente_conta_no_mes_da_compra_como_cartao(self):
        self.serie.delete()
        self.compra_no_cartao('150.00', date(2026, 11, 2), self.lazer)

        self.assertEqual(self.resumo(planejamento.certos(self.a.usuario, 2026, 11)), {
            self.lazer.pk: [('Ótica', '2026-11-02', Decimal('150.00'), 'card_or_installment')],
        })
        self.assertEqual(planejamento.certos(self.a.usuario, 2026, 12), {})

    def test_certos_de_outro_usuario_nao_entram(self):
        self.serie.delete()
        despesa(self.b, '90.00', date(2026, 11, 25), status='PENDING',
                categoria=Category.objects.get(user=self.b.usuario, name='Lazer', type='EXPENSE'))

        self.assertEqual(planejamento.certos(self.a.usuario, 2026, 11), {})


class MesesPlanejaveisTests(SalarioTestCase):

    # PLANO-25 --------------------------------------------------------------

    def test_em_15_de_novembro_sao_novembro_e_dezembro(self):
        with hoje_em(2026, 11, 15):
            self.assertEqual(planejamento.meses_planejaveis(), [(2026, 11), (2026, 12)])

    def test_em_31_de_dezembro_sao_dezembro_e_janeiro_do_ano_seguinte(self):
        with hoje_em(2026, 12, 31):
            self.assertEqual(planejamento.meses_planejaveis(), [(2026, 12), (2027, 1)])

    def test_a_virada_do_mes_segue_o_horario_de_brasilia(self):
        # 01/01/2027 às 2h UTC ainda é 31/12/2026 em Brasília (AD-008)
        agora = datetime(2027, 1, 1, 2, 0, tzinfo=dt_timezone.utc)
        with mock.patch('django.utils.timezone.now', return_value=agora):
            self.assertEqual(planejamento.meses_planejaveis(), [(2026, 12), (2027, 1)])
