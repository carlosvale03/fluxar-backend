"""
Destino das entradas do mês e valor dos potes (AD-066).

Hoje é 15/11/2026. Necessidades (55%) tem a Poupança como primeira conta e a
conta do Vale alimentação como conta a mais; Lazer (30%) fica na conta do
salário e Guardar (15%) vai para a meta Viagem. A Bolsa IC (R$ 4.000) caiu
na Corrente e o Vale (R$ 437) na conta do vale, em 30/10, e pagam novembro.
"""
from datetime import date
from decimal import Decimal

from accounts.models import Account
from salario import entradas, planejamento
from salario.models import EntradaDoMes, GestaoDoSalario, ParteDoPlano, PlanoDoMes
from transactions.models import Transaction

from .base import URL_DIVISOES, SalarioTestCase, despesa, hoje_em, parte, receita

URL_ENTRADAS = '/api/salary/month-plan/incomes/'
URL_PLANO_DO_MES = '/api/salary/month-plan/'


def url_do_destino(transacao):
    return f'{URL_ENTRADAS}{transacao.pk}/destination/'


class DestinoTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.conta_do_vale = Account.objects.create(user=self.a.usuario, name='Vale alimentação A', type='CHECKING')
        self.salvar_plano([
            {
                **parte('Necessidades', 'PERCENT', '55.00', 'ACCOUNT', account=self.a.poupanca),
                'extra_accounts': [str(self.conta_do_vale.pk)],
            },
            parte('Lazer', 'PERCENT', '30.00', 'SALARY_ACCOUNT'),
            parte('Guardar', 'PERCENT', '15.00', 'GOAL', goal=self.a.viagem),
        ])
        self.necessidades = ParteDoPlano.objects.get(nome='Necessidades')
        self.lazer = ParteDoPlano.objects.get(nome='Lazer')
        self.guardar = ParteDoPlano.objects.get(nome='Guardar')
        self.bolsa = receita(self.a, '4000.00', date(2026, 10, 30), description='Bolsa IC')
        self.vale = receita(self.a, '437.00', date(2026, 10, 30), description='Vale alimentação', conta=self.conta_do_vale)

    def montar(self, ano=2026, mes=11):
        return planejamento.montar(self.a.usuario, ano, mes)

    @staticmethod
    def entrada(corpo, transacao):
        return next(e for e in corpo['incomes'] if e['id'] == str(transacao.pk))

    @staticmethod
    def pote(corpo, nome):
        return next(p for p in corpo['parts'] if p['name'] == nome)

    def confirmar(self, *transacoes, **destinos):
        corpo = {'year': 2026, 'month': 11, 'transactions': [str(t.pk) for t in transacoes]}
        if destinos:
            corpo['destinations'] = destinos['destinations']
        return self.client.put(URL_ENTRADAS, corpo, format='json')

    def destinos_gravados(self):
        return dict(EntradaDoMes.objects.values_list('transacao__description', 'parte__nome'))


class SugestaoDoDestinoTests(DestinoTestCase):

    def test_sem_mes_anterior_a_sugestao_e_o_pote_dono_da_conta(self):
        corpo = self.montar()

        self.assertEqual(corpo['total_origin'], 'sugestao')
        vale = self.entrada(corpo, self.vale)
        self.assertEqual(
            (vale['destination'], vale['suggested_destination'], vale['state']),
            (None, {'id': str(self.necessidades.pk), 'name': 'Necessidades'}, 'ja_no_pote'),
        )
        bolsa = self.entrada(corpo, self.bolsa)
        self.assertEqual((bolsa['destination'], bolsa['suggested_destination'], bolsa['state']), (None, None, 'a_dividir'))

    def test_confirmar_sem_destinos_grava_a_sugestao(self):
        resposta = self.confirmar(self.bolsa, self.vale)

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(self.destinos_gravados(), {'Bolsa IC': None, 'Vale alimentação': 'Necessidades'})
        vale = self.entrada(resposta.data, self.vale)
        self.assertEqual(
            (vale['destination'], vale['suggested_destination'], vale['state']),
            ({'id': str(self.necessidades.pk), 'name': 'Necessidades'}, None, 'ja_no_pote'),
        )

    def test_a_sugestao_vem_primeiro_do_destino_do_mes_anterior(self):
        # Em outubro, a receita da mesma categoria e conta do vale foi "Dividir", e a da Corrente, toda para Lazer
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        outubro = PlanoDoMes.objects.create(gestao=gestao, ano=2026, mes=10)
        vale_de_setembro = receita(self.a, '437.00', date(2026, 9, 30), description='Vale de setembro', conta=self.conta_do_vale)
        bolsa_de_setembro = receita(self.a, '4000.00', date(2026, 9, 30), description='Bolsa de setembro')
        EntradaDoMes.objects.create(plano=outubro, transacao=vale_de_setembro, parte=None)
        EntradaDoMes.objects.create(plano=outubro, transacao=bolsa_de_setembro, parte=self.lazer)

        corpo = self.montar()

        self.assertEqual(self.entrada(corpo, self.vale)['suggested_destination'], None)
        self.assertEqual(
            self.entrada(corpo, self.bolsa)['suggested_destination'], {'id': str(self.lazer.pk), 'name': 'Lazer'},
        )
        # Sem nada "Tudo para" Necessidades, ela vale 55% de 437 + 0 = 240,35
        self.assertEqual(self.pote(corpo, 'Necessidades')['amount'], '240.35')
        self.assertEqual(self.pote(corpo, 'Lazer')['amount'], '4131.10')

    def test_listagem_traz_o_destino_gravado_e_o_sugerido(self):
        self.confirmar(self.bolsa)

        lista = self.client.get(URL_ENTRADAS, {'year': 2026, 'month': 11}).data['incomes']

        bolsa = next(e for e in lista if e['id'] == str(self.bolsa.pk))
        vale = next(e for e in lista if e['id'] == str(self.vale.pk))
        self.assertEqual((bolsa['selected'], bolsa['destination'], bolsa['suggested_destination']), (True, None, None))
        self.assertEqual(
            (vale['selected'], vale['destination'], vale['suggested_destination'], vale['state']),
            (False, None, {'id': str(self.necessidades.pk), 'name': 'Necessidades'}, 'ja_no_pote'),
        )


class DestinosDoPedidoTests(DestinoTestCase):

    def test_destinos_enviados_valem_sobre_a_sugestao(self):
        resposta = self.confirmar(self.bolsa, self.vale, destinations={
            str(self.bolsa.pk): str(self.guardar.pk), str(self.vale.pk): None,
        })

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(self.destinos_gravados(), {'Bolsa IC': 'Guardar', 'Vale alimentação': None})
        self.assertEqual(self.entrada(resposta.data, self.bolsa)['state'], 'a_dividir')

    def test_confirmar_de_novo_mantem_o_destino_ja_escolhido(self):
        self.confirmar(self.bolsa, destinations={str(self.bolsa.pk): str(self.guardar.pk)})

        self.confirmar(self.bolsa, self.vale)

        self.assertEqual(self.destinos_gravados(), {'Bolsa IC': 'Guardar', 'Vale alimentação': 'Necessidades'})

    def test_destino_de_receita_fora_do_pedido_recebe_400(self):
        resposta = self.confirmar(self.bolsa, destinations={str(self.vale.pk): None})

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(
            resposta.data, {'destinations': ['O destino é de uma entrada que não está entre as escolhidas.']},
        )
        self.assertFalse(EntradaDoMes.objects.exists())

    def test_pote_de_outro_usuario_recebe_a_mensagem_de_inexistente(self):
        self.client.force_authenticate(user=self.b.usuario)
        self.salvar_plano([parte('Tudo', 'PERCENT', '100.00', 'SALARY_ACCOUNT')])
        pote_de_b = ParteDoPlano.objects.get(nome='Tudo')
        self.client.force_authenticate(user=self.a.usuario)

        for valor in (str(pote_de_b.pk), 'abc', True):
            with self.subTest(valor=valor):
                resposta = self.confirmar(self.bolsa, destinations={str(self.bolsa.pk): valor})

                self.assertEqual(resposta.status_code, 400)
                self.assertEqual(resposta.data, {'destinations': ['Parte não encontrada.']})


class TrocaDoDestinoTests(DestinoTestCase):

    def setUp(self):
        super().setUp()
        self.confirmar(self.bolsa, self.vale)

    def trocar(self, transacao, parte_id, ano=2026, mes=11):
        return self.client.put(url_do_destino(transacao), {'year': ano, 'month': mes, 'part': parte_id}, format='json')

    def test_troca_o_destino_e_devolve_o_plano_do_mes(self):
        resposta = self.trocar(self.bolsa, str(self.lazer.pk))

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(self.entrada(resposta.data, self.bolsa)['destination'], {'id': str(self.lazer.pk), 'name': 'Lazer'})
        # Lazer: 30% de 0 + 4.000; Necessidades: 55% de 0 + 437
        self.assertEqual(self.pote(resposta.data, 'Lazer')['amount'], '4000.00')
        self.assertEqual(self.pote(resposta.data, 'Necessidades')['amount'], '437.00')
        self.assertEqual(resposta.data['incomes_split_total'], '0.00')

    def test_destino_nulo_volta_para_dividir(self):
        resposta = self.trocar(self.vale, None)

        self.assertEqual(resposta.status_code, 200)
        vale = self.entrada(resposta.data, self.vale)
        self.assertEqual((vale['destination'], vale['state']), (None, 'a_dividir'))
        self.assertEqual(resposta.data['incomes_split_total'], '4437.00')

    def test_receita_que_nao_e_entrada_do_mes_recebe_404(self):
        outra = receita(self.a, '50.00', date(2026, 11, 2), description='Reembolso')

        for transacao, mes in ((outra, 11), (self.bolsa, 12)):
            with self.subTest(transacao=transacao.description, mes=mes):
                self.assertEqual(self.trocar(transacao, None, mes=mes).status_code, 404)

    def test_receita_de_outro_usuario_recebe_404(self):
        de_b = receita(self.b, '1000.00', date(2026, 10, 30))

        self.assertEqual(self.trocar(de_b, None).status_code, 404)

    def test_mes_fora_do_atual_e_do_seguinte_recebe_400(self):
        resposta = self.trocar(self.bolsa, None, mes=10)

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data, {'detail': 'Só o mês atual e o seguinte podem ser planejados.', 'code': 'invalid'})

    def test_pote_de_outro_usuario_recebe_400(self):
        resposta = self.trocar(self.bolsa, '999999')

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data, {'part': ['Parte não encontrada.']})


class ValorDosPotesTests(DestinoTestCase):

    def test_necessidades_vale_55_por_cento_de_4000_mais_o_vale(self):
        self.confirmar(self.bolsa, self.vale)

        corpo = self.montar()

        self.assertEqual((corpo['total'], corpo['incomes_split_total']), ('4437.00', '4000.00'))
        self.assertEqual(
            [(p['name'], p['amount']) for p in corpo['parts']],
            [('Necessidades', '2637.00'), ('Lazer', '1200.00'), ('Guardar', '600.00')],
        )
        self.assertEqual(self.pote(corpo, 'Necessidades')['accounts'], [
            {'id': str(self.a.poupanca.pk), 'name': 'Poupança A', 'primary': True},
            {'id': str(self.conta_do_vale.pk), 'name': 'Vale alimentação A', 'primary': False},
        ])

    def test_so_com_sugestao_o_valor_usa_o_destino_sugerido(self):
        corpo = self.montar()

        self.assertEqual(corpo['incomes_split_total'], '4000.00')
        self.assertEqual(self.pote(corpo, 'Necessidades')['amount'], '2637.00')

    def test_sem_entradas_o_valor_esperado_e_dividido_pelas_regras(self):
        EntradaDoMes.objects.all().delete()
        self.bolsa.delete()
        self.vale.delete()
        planejamento.informar_valor_esperado(self.a.usuario, 2026, 11, 1000)

        corpo = self.montar()

        self.assertEqual((corpo['total_origin'], corpo['incomes_split_total']), ('informado', '1000.00'))
        self.assertEqual([p['amount'] for p in corpo['parts']], ['550.00', '300.00', '150.00'])

    def test_transferred_soma_o_que_a_divisao_da_entrada_transferiu_para_cada_pote(self):
        self.confirmar(self.bolsa, self.vale)
        self.assertEqual([p['transferred'] for p in self.montar()['parts']], ['0.00', '0.00', '0.00'])

        resposta = self.client.post(URL_DIVISOES, {'receipt': str(self.bolsa.pk)}, format='json')
        self.assertEqual(resposta.status_code, 201, resposta.data)

        corpo = self.montar()
        # Lazer fica na conta do salário: nada transferido
        self.assertEqual(
            [(p['name'], p['transferred']) for p in corpo['parts']],
            [('Necessidades', '2200.00'), ('Lazer', '0.00'), ('Guardar', '600.00')],
        )
        self.assertEqual(self.entrada(corpo, self.bolsa)['state'], 'dividida')

    def test_already_spent_soma_as_saidas_descontadas_de_cada_pote(self):
        # AD-065: o pote mostra o transferido e o que já tinha saído dele antes da divisão
        self.confirmar(self.bolsa, self.vale)
        gasto = despesa(self.a, '534.00', date(2026, 10, 31))

        resposta = self.client.post(URL_DIVISOES, {
            'receipt': str(self.bolsa.pk), 'outflows': {str(gasto.pk): str(self.necessidades.pk)},
        }, format='json')
        self.assertEqual(resposta.status_code, 201, resposta.data)

        necessidades = next(p for p in self.montar()['parts'] if p['name'] == 'Necessidades')
        self.assertEqual((necessidades['transferred'], necessidades['already_spent']), ('1666.00', '534.00'))

    def test_transferencia_apagada_fora_da_partilha_nao_conta_como_transferida(self):
        # AD-067: o pote só conta as transferências que ainda existem
        self.confirmar(self.bolsa, self.vale)
        resposta = self.client.post(URL_DIVISOES, {'receipt': str(self.bolsa.pk)}, format='json')
        self.assertEqual(resposta.status_code, 201, resposta.data)
        Transaction.objects.filter(
            divisao_do_salario=resposta.data['id'], type='TRANSFER_OUT', amount=Decimal('2200.00'),
        ).first().delete()

        transferidos = {p['name']: p['transferred'] for p in self.montar()['parts']}

        self.assertEqual((transferidos['Necessidades'], transferidos['Guardar']), ('0.00', '600.00'))

    def test_estado_ja_no_pote_so_quando_a_conta_e_do_pote_de_destino(self):
        self.confirmar(self.bolsa, self.vale, destinations={
            str(self.bolsa.pk): str(self.necessidades.pk), str(self.vale.pk): str(self.necessidades.pk),
        })

        corpo = self.montar()

        self.assertEqual(
            [(self.entrada(corpo, t)['description'], self.entrada(corpo, t)['state']) for t in (self.bolsa, self.vale)],
            [('Bolsa IC', 'a_dividir'), ('Vale alimentação', 'ja_no_pote')],
        )
        self.assertEqual(entradas.estado(self.vale, None, None), 'a_dividir')
