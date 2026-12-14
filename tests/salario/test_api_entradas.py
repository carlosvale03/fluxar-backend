"""
API das entradas do mês (PMES-01, PMES-03, PMES-04, PMES-14, PLANO-31,
AD-010, AD-022 e os Edge Cases de isolamento e da janela).

Hoje é 15/11/2026: novembro e dezembro se planejam. A Bolsa IC (R$ 4.000)
e o Vale alimentação (R$ 437) caíram em 30/10 e pagam novembro; o Emprego
(R$ 3.191,42) caiu em 06/10.
"""
from datetime import date

from api.models import TravaDePlano
from core import travas
from salario import entradas
from salario.models import EntradaDoMes
from tests.permissoes.base import fechar, liberacao_de_testes

from .base import SalarioTestCase, categoria, despesa, hoje_em, receita
from .test_ids_das_partes import seis_potes

URL_ENTRADAS = '/api/salary/month-plan/incomes/'
MES_NAO_PLANEJAVEL = 'Só o mês atual e o seguinte podem ser planejados.'
TRANSACAO_NAO_ENCONTRADA = 'Transação não encontrada.'


def bloqueado(recurso):
    return {'detail': 'Este recurso não está disponível no seu plano.', 'code': 'plan_locked', 'feature': recurso}


class ApiEntradasTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(seis_potes())
        self.emprego = categoria(self.a, 'Emprego', tipo='INCOME')
        self.salario_de_outubro = receita(
            self.a, '3191.42', date(2026, 10, 6), categoria=self.emprego, description='Emprego',
        )
        self.bolsa = receita(self.a, '4000.00', date(2026, 10, 30), description='Bolsa IC')
        self.vale = receita(self.a, '437.00', date(2026, 10, 30), description='Vale alimentação')

    def confirmar(self, transacoes, ano=2026, mes=11):
        return self.client.put(
            URL_ENTRADAS, {'year': ano, 'month': mes, 'transactions': [str(t.pk) for t in transacoes]},
            format='json',
        )

    def escolhidas(self, ano=2026, mes=11):
        return set(EntradaDoMes.objects.filter(plano__ano=ano, plano__mes=mes).values_list('transacao_id', flat=True))


class ListaTests(ApiEntradasTestCase):

    # PMES-01, PMES-05 --------------------------------------------------------

    def test_lista_a_janela_com_selected_suggested_e_used_in(self):
        resposta = self.client.get(URL_ENTRADAS, {'year': 2026, 'month': 11})

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data['window'], {'start': '2026-10-01', 'end': '2026-11-30'})
        lista = resposta.data['incomes']
        # Da data mais recente para a mais antiga
        self.assertEqual([e['date'] for e in lista], ['2026-10-30', '2026-10-30', '2026-10-06'])
        self.assertEqual(
            {(e['description'], e['selected'], e['suggested'], e['used_in']) for e in lista},
            {
                ('Vale alimentação', False, True, None),
                ('Bolsa IC', False, True, None),
                ('Emprego', False, False, None),
            },
        )
        self.assertEqual(next(e for e in lista if e['description'] == 'Bolsa IC'), {
            'id': str(self.bolsa.pk), 'date': '2026-10-30', 'description': 'Bolsa IC',
            'account': str(self.a.conta.pk), 'account_name': 'Corrente A',
            'category': str(self.a.salario.pk), 'category_name': 'Salário',
            'amount': '4000.00', 'status': 'COMPLETED', 'division': None, 'can_divide': True,
            # Sem pote dono da conta nem mês anterior: "Dividir" (AD-066)
            'destination': None, 'suggested_destination': None, 'state': 'a_dividir',
            'selected': False, 'suggested': True, 'used_in': None,
        })

    # PMES-04 ---------------------------------------------------------------

    def test_entrada_escolhida_em_novembro_aparece_com_used_in_em_outubro(self):
        entradas.confirmar(self.a.usuario, 2026, 11, [self.bolsa, self.vale])

        resposta = self.client.get(URL_ENTRADAS, {'year': 2026, 'month': 10})

        self.assertEqual(resposta.status_code, 200)
        usadas = {e['description']: e['used_in'] for e in resposta.data['incomes']}
        self.assertEqual(usadas['Bolsa IC'], {'year': 2026, 'month': 11})
        self.assertEqual(usadas['Vale alimentação'], {'year': 2026, 'month': 11})
        self.assertIsNone(usadas['Emprego'])

    def test_sem_mes_vale_o_mes_atual(self):
        resposta = self.client.get(URL_ENTRADAS)

        self.assertEqual(resposta.data['window'], {'start': '2026-10-01', 'end': '2026-11-30'})

    # AD-022 ----------------------------------------------------------------

    def test_parametro_desconhecido_responde_400(self):
        resposta = self.client.get(URL_ENTRADAS, {'year': 2026, 'month': 11, 'conta': 'x'})

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['detail'], 'Filtro desconhecido: conta.')


class ConfirmarTests(ApiEntradasTestCase):

    # PMES-03 ---------------------------------------------------------------

    def test_confirmar_responde_200_com_o_plano_do_mes(self):
        resposta = self.confirmar([self.bolsa, self.vale])

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual((resposta.data['year'], resposta.data['month']), (2026, 11))
        self.assertEqual((resposta.data['total'], resposta.data['total_origin']), ('4437.00', 'entradas'))
        self.assertTrue(resposta.data['incomes_confirmed'])
        self.assertEqual(self.escolhidas(), {self.bolsa.pk, self.vale.pk})

    # PMES-04 ---------------------------------------------------------------

    def test_entrada_de_outro_mes_responde_400_com_a_mensagem(self):
        do_dia_5 = receita(self.a, '500.00', date(2026, 11, 5), categoria=self.emprego, description='Freela')
        self.confirmar([do_dia_5])

        resposta = self.confirmar([do_dia_5], mes=12)

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data, {'transactions': ['Esta entrada já conta em novembro de 2026.']})
        self.assertEqual(self.escolhidas(mes=12), set())

    # Edge Cases --------------------------------------------------------------

    def test_entrada_fora_da_janela_responde_400(self):
        resposta = self.confirmar([self.salario_de_outubro], mes=12)

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data, {'transactions': ['A entrada não está na janela do mês.']})

    def test_transacao_de_outro_usuario_ou_que_nao_e_receita_responde_400_como_inexistente(self):
        da_b = receita(self.b, '999.00', date(2026, 11, 5))
        gasto = despesa(self.a, '50.00', date(2026, 11, 5), categoria(self.a, 'Mercado'))
        ajuste = receita(self.a, '10.00', date(2026, 11, 5), is_balance_adjustment=True)

        for alvo in (da_b, gasto, ajuste):
            with self.subTest(alvo=alvo.description):
                resposta = self.confirmar([alvo])

                self.assertEqual(resposta.status_code, 400)
                self.assertEqual(resposta.data, {'transactions': [TRANSACAO_NAO_ENCONTRADA]})
        self.assertFalse(EntradaDoMes.objects.exists())

    # PMES-14 ---------------------------------------------------------------

    def test_mes_passado_responde_400(self):
        resposta = self.confirmar([self.salario_de_outubro], mes=10)

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['detail'], MES_NAO_PLANEJAVEL)
        self.assertFalse(EntradaDoMes.objects.exists())


class TravaTests(ApiEntradasTestCase):

    # PLANO-31 --------------------------------------------------------------

    def test_com_um_dos_recursos_travado_as_rotas_recebem_403(self):
        for recurso in ('orcamentos', 'gestao_do_salario'):
            with self.subTest(recurso=recurso):
                liberacao_de_testes(False)
                fechar(recurso)
                try:
                    for resposta in (self.client.get(URL_ENTRADAS), self.confirmar([self.bolsa])):
                        self.assertEqual(resposta.status_code, 403)
                        self.assertEqual(resposta.data, bloqueado(recurso))
                finally:
                    TravaDePlano.objects.all().delete()
                    travas.invalidar()
        self.assertFalse(EntradaDoMes.objects.exists())
