"""
Repartição de uma saída entre vários potes (AD-065).

O salário de R$ 3.000,00 cai na corrente em 05/10 e a divisão acontece em
10/10. O plano tem Necessidades (R$ 1.000,00 para a poupança), Diversão
(R$ 500,00 para a conta Lazer) e Liberdade (R$ 1.000,00 para a meta Viagem):
sem saídas, a divisão transfere R$ 2.500,00.
"""
from datetime import date
from decimal import Decimal

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from accounts.models import Account
from api.models import User
from salario.models import CategoriaNaParte, GestaoDoSalario, PartilhaDaSaida, SaidaDescontada
from transactions.models import Category, Transaction

from .base import URL_PLANO, hoje_em, parte, receita, url_da_divisao, url_do_desfazer
from .test_saidas import SaidasTestCase


def recusa(mensagem):
    return {'outflows': [mensagem]}


class ReparticaoTestCase(SaidasTestCase):

    def setUp(self):
        super().setUp()
        self.lazer_conta = Account.objects.create(user=self.a.usuario, name='Lazer A', type='CHECKING')
        self.salvar_plano([
            parte('Necessidades', 'FIXED', '1000.00', 'ACCOUNT', account=self.a.poupanca, reference='ESSENCIAL'),
            parte('Diversão', 'FIXED', '500.00', 'ACCOUNT', account=self.lazer_conta, reference='DISPENSAVEL'),
            parte('Liberdade', 'FIXED', '1000.00', 'GOAL', goal=self.a.viagem),
        ])
        self.necessidades, self.diversao, self.liberdade = [
            p['id'] for p in self.client.get(URL_PLANO).data['parts']
        ]

    def gastos(self, resposta):
        self.assertEqual(resposta.status_code, 200, resposta.data)
        return [(i['name'], i['spent'], i['transfer']) for i in resposta.data['items']]


class RepartirTests(ReparticaoTestCase):

    def test_transferencia_de_1000_repartida_em_400_200_400_desconta_de_cada_pote(self):
        saida = self.transferencia(self.a.poupanca, valor='1000.00')
        sem_saidas = self.revisar()
        self.assertEqual(sem_saidas.data['total'], '2500.00')

        resposta = self.revisar(outflows={str(saida.pk): [
            {'part': self.necessidades, 'amount': '400.00'},
            {'part': self.diversao, 'amount': '200.00'},
            {'part': self.liberdade, 'amount': '400.00'},
        ]})

        self.assertEqual(self.gastos(resposta), [
            ('Necessidades', '400.00', '600.00'), ('Diversão', '200.00', '300.00'), ('Liberdade', '400.00', '600.00'),
        ])
        self.assertEqual(resposta.data['total'], '1500.00')
        [listada] = resposta.data['outflows']
        self.assertEqual((listada['part_id'], listada['split']), (None, [
            {'part_id': self.necessidades, 'amount': '400.00'},
            {'part_id': self.diversao, 'amount': '200.00'},
            {'part_id': self.liberdade, 'amount': '400.00'},
        ]))

    def test_repartir_400_e_200_de_1000_desconta_600_e_o_resto_nao(self):
        saida = self.despesa(valor='1000.00')

        resposta = self.revisar(outflows={str(saida.pk): [
            {'part': self.necessidades, 'amount': '400.00'},
            {'part': self.diversao, 'amount': '200'},
        ]})

        self.assertEqual(self.gastos(resposta), [
            ('Necessidades', '400.00', '600.00'), ('Diversão', '200.00', '300.00'), ('Liberdade', '0.00', '1000.00'),
        ])
        self.assertEqual(resposta.data['total'], '1900.00')

    def test_recusa_soma_acima_valor_zero_pote_repetido_e_pote_fora_do_plano(self):
        saida = self.despesa(valor='1000.00')
        casos = (
            ('soma acima', [
                {'part': self.necessidades, 'amount': '600.00'}, {'part': self.diversao, 'amount': '400.01'},
            ], 'A soma das partes passa do valor da saída.'),
            ('valor zero', [
                {'part': self.necessidades, 'amount': '0.00'},
            ], 'Informe um valor maior que zero em cada pote.'),
            ('valor negativo', [
                {'part': self.necessidades, 'amount': '-5.00'},
            ], 'Informe um valor maior que zero em cada pote.'),
            ('valor que não é número', [
                {'part': self.necessidades, 'amount': 'abc'},
            ], 'Informe um valor maior que zero em cada pote.'),
            ('pote repetido', [
                {'part': self.necessidades, 'amount': '100.00'}, {'part': self.necessidades, 'amount': '100.00'},
            ], 'Escolha cada pote uma vez só em cada saída.'),
            ('pote fora do plano', [
                {'part': '999999', 'amount': '100.00'},
            ], 'Parte não encontrada.'),
        )
        for nome, lista, mensagem in casos:
            with self.subTest(nome):
                resposta = self.revisar(outflows={str(saida.pk): lista})

                self.assertEqual(resposta.status_code, 400, resposta.data)
                self.assertEqual(resposta.data, recusa(mensagem))

    def test_soma_igual_ao_valor_da_saida_e_aceita(self):
        saida = self.despesa(valor='1000.00')

        resposta = self.revisar(outflows={str(saida.pk): [
            {'part': self.necessidades, 'amount': '600.00'}, {'part': self.diversao, 'amount': '400.00'},
        ]})

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(resposta.data['total'], '1500.00')

    def test_lista_vazia_e_null_nao_descontam(self):
        primeira = self.despesa(valor='100.00')
        segunda = self.despesa(valor='50.00')

        resposta = self.revisar(outflows={str(primeira.pk): [], str(segunda.pk): None})

        self.assertEqual(resposta.data['total'], '2500.00')
        self.assertEqual([(s['part_id'], s['split']) for s in resposta.data['outflows']], [(None, []), (None, [])])

    def test_pedido_antigo_com_o_id_do_pote_desconta_a_saida_inteira(self):
        saida = self.despesa(valor='130.00')

        resposta = self.revisar(outflows={str(saida.pk): self.necessidades})

        self.assertEqual(self.gastos(resposta)[0], ('Necessidades', '130.00', '870.00'))
        [listada] = resposta.data['outflows']
        self.assertEqual((listada['part_id'], listada['split']), (self.necessidades, []))
        gerada = self.gerar(outflows={str(saida.pk): self.necessidades})
        self.assertEqual(gerada.status_code, 201, gerada.data)
        [registro] = SaidaDescontada.objects.all()
        self.assertEqual(
            [(p.item.nome_da_parte, p.valor) for p in registro.partilhas.all()], [('Necessidades', Decimal('130.00'))],
        )


class GerarRepartidaTests(ReparticaoTestCase):

    def test_gera_uma_saida_descontada_com_as_partilhas_e_desfazer_libera(self):
        saida = self.transferencia(self.a.poupanca, valor='1000.00')
        pedido = {str(saida.pk): [
            {'part': self.necessidades, 'amount': '400.00'}, {'part': self.liberdade, 'amount': '200.00'},
        ]}

        gerada = self.gerar(outflows=pedido)

        self.assertEqual(gerada.status_code, 201, gerada.data)
        self.assertEqual(
            [(t['part_name'], t['amount']) for t in gerada.data['transactions']],
            [('Necessidades', '600.00'), ('Diversão', '500.00'), ('Liberdade', '800.00')],
        )
        self.assertEqual(gerada.data['total'], '1900.00')
        [registro] = SaidaDescontada.objects.all()
        self.assertEqual(
            (registro.transacao_id, registro.valor, registro.valor_da_saida, registro.ativa),
            (saida.pk, Decimal('600.00'), Decimal('1000.00'), True),
        )
        self.assertEqual(
            [(p.item.nome_da_parte, p.valor) for p in PartilhaDaSaida.objects.order_by('pk')],
            [('Necessidades', Decimal('400.00')), ('Liberdade', Decimal('200.00'))],
        )
        self.assertEqual(gerada.data['outflows'][0]['parts'], [
            {'part_name': 'Necessidades', 'amount': '400.00'}, {'part_name': 'Liberdade', 'amount': '200.00'},
        ])
        self.assertEqual(gerada.data['outflows'][0]['amount'], '600.00')
        self.assertEqual(gerada.data['outflows_changed'], 0)
        self.assertEqual(self.client.get(url_da_divisao(gerada.data['id'])).data, gerada.data)

        # Outra divisão não vê a saída: outro salário no mesmo dia e na mesma conta
        outro_salario = receita(self.a, valor='1000.00', data=date(2026, 10, 5))
        self.assertNotIn(str(saida.pk), self.listadas(self.revisar(outro_salario)))

        with hoje_em(2026, 10, 11):
            desfeita = self.client.post(url_do_desfazer(gerada.data['id']), format='json')

        self.assertEqual(desfeita.status_code, 200, desfeita.data)
        self.assertFalse(SaidaDescontada.objects.filter(ativa=True).exists())
        self.assertIn(str(saida.pk), self.listadas(self.revisar(outro_salario, dia=(2026, 10, 11))))

    def test_saida_repartida_que_muda_de_valor_conta_como_mudada(self):
        saida = self.despesa(valor='1000.00')
        gerada = self.gerar(outflows={str(saida.pk): [{'part': self.necessidades, 'amount': '400.00'}]})
        self.assertEqual(gerada.status_code, 201, gerada.data)

        Transaction.objects.filter(pk=saida.pk).update(amount=Decimal('900.00'))

        with hoje_em(2026, 10, 10):
            self.assertEqual(self.client.get(url_da_divisao(gerada.data['id'])).data['outflows_changed'], 1)

    def test_geracao_com_pote_fora_do_plano_na_lista_recebe_divisao_mudou(self):
        saida = self.despesa(valor='1000.00')

        gerada = self.gerar(outflows={str(saida.pk): [{'part': '999999', 'amount': '100.00'}]})

        self.assertEqual(gerada.status_code, 400, gerada.data)
        self.assertEqual(
            str(gerada.data['detail']), 'A divisão mudou desde a revisão. Confira de novo antes de gerar.',
        )
        self.assertFalse(SaidaDescontada.objects.exists())


class AjudaDaTransferenciaTests(ReparticaoTestCase):
    """`after_transfer`: as saídas da conta de destino depois da transferência."""

    def despesa_na_poupanca(self, valor, data, descricao, categoria=None):
        return self.despesa(
            valor=valor, data=data, description=descricao, account=self.a.poupanca, categoria=categoria,
        )

    def test_lista_as_saidas_da_conta_de_destino_depois_da_transferencia(self):
        self.despesa_na_poupanca('80.00', date(2026, 10, 6), 'Antes da transferência')
        transferencia = self.transferencia(self.a.poupanca, valor='1000.00', data=date(2026, 10, 7))
        self.despesa_na_poupanca('357.95', date(2026, 10, 8), 'Pagamento de fatura', categoria=self.lazer)
        self.despesa_na_poupanca('45.00', date(2026, 10, 7), 'Mesmo dia')
        self.despesa_na_poupanca('10.00', date(2026, 10, 11), 'Depois de hoje')
        aporte = self.aporte()
        despesa = self.despesa(valor='30.00', data=date(2026, 10, 9))

        saidas = {s['id']: s for s in self.revisar().data['outflows']}

        self.assertEqual(saidas[str(transferencia.pk)]['after_transfer'], {
            'account_name': 'Poupança A',
            'outflows': [
                {'date': '2026-10-07', 'description': 'Mesmo dia', 'amount': '45.00', 'category_name': 'Comida'},
                {
                    'date': '2026-10-08', 'description': 'Pagamento de fatura', 'amount': '357.95',
                    'category_name': 'Lazer',
                },
            ],
        })
        self.assertIsNone(saidas[str(aporte.pk)]['after_transfer'])
        self.assertIsNone(saidas[str(despesa.pk)]['after_transfer'])

    def test_mostra_no_maximo_10_saidas(self):
        transferencia = self.transferencia(self.a.poupanca, valor='1000.00', data=date(2026, 10, 6))
        for dia in range(12):
            self.despesa_na_poupanca('1.00', date(2026, 10, 7 + dia % 3), f'Gasto {dia}')

        [listada] = self.revisar().data['outflows']

        self.assertEqual(listada['id'], str(transferencia.pk))
        self.assertEqual(len(listada['after_transfer']['outflows']), 10)


class SugestaoPeloMapaTests(ReparticaoTestCase):

    def setUp(self):
        super().setUp()
        self.gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        self.mercado = Category.objects.create(
            user=self.a.usuario, name='Mercado', type='EXPENSE', parent=self.comida,
        )

    def sugerida(self, saida):
        return {s['id']: s['suggested_part_id'] for s in self.revisar().data['outflows']}[str(saida.pk)]

    def test_despesa_de_mercado_vai_para_o_pote_do_mapa_mesmo_com_a_classe_apontando_outro(self):
        # Comida é Essencial: pela classe, a sugestão seria Necessidades
        CategoriaNaParte.objects.create(gestao=self.gestao, categoria=self.comida, parte_id=self.diversao)
        saida = self.despesa(valor='200.00', categoria=self.mercado)

        self.assertEqual(self.sugerida(saida), self.diversao)

    def test_sem_pote_no_mapa_fica_a_classe(self):
        saida = self.despesa(valor='200.00', categoria=self.mercado)
        self.assertEqual(self.sugerida(saida), self.necessidades)

        # "Fora dos potes" também não é pote
        CategoriaNaParte.objects.create(gestao=self.gestao, categoria=self.comida, parte=None)
        self.assertEqual(self.sugerida(saida), self.necessidades)

    def test_pote_do_mapa_zerado_nao_e_sugerido(self):
        CategoriaNaParte.objects.create(gestao=self.gestao, categoria=self.comida, parte_id=self.diversao)
        saida = self.despesa(valor='200.00', categoria=self.mercado)

        resposta = self.revisar(adjustments={self.diversao: '0.00'})

        self.assertEqual(resposta.data['outflows'][0]['suggested_part_id'], self.necessidades)
        self.assertEqual(resposta.data['outflows'][0]['id'], str(saida.pk))


class MigracaoDasPartilhasTests(TransactionTestCase):
    """A `salario.0006` converte cada saída descontada antiga numa partilha."""

    antes = [('salario', '0005_remove_padroes_salvos')]
    depois = [('salario', '0006_partilha_da_saida')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_saida_descontada_antiga_vira_uma_partilha_com_o_item_e_o_valor(self):
        usuario = User.objects.create_user(email='migracao@teste.fluxar', password='senha-de-teste-123', name='M')
        conta = Account.objects.create(user=usuario, name='Corrente', type='CHECKING')
        saida = Transaction.objects.create(
            user=usuario, type='EXPENSE', status='COMPLETED', account=conta, description='Mercado',
            amount=Decimal('130.00'), date=date(2026, 10, 6),
        )
        executor = MigrationExecutor(connection)
        executor.migrate(self.antes)
        velhos = executor.loader.project_state(self.antes).apps
        Divisao = velhos.get_model('salario', 'DivisaoDoSalario')
        Item = velhos.get_model('salario', 'ItemDaDivisao')
        Saida = velhos.get_model('salario', 'SaidaDescontada')
        divisao = Divisao.objects.create(
            user_id=usuario.pk, recebimento_ref=saida.pk, conta_de_origem_id=conta.pk,
            valor_recebido=Decimal('3000.00'), total=Decimal('70.00'), livre=Decimal('2800.00'),
        )
        item = Item.objects.create(divisao=divisao, ordem=0, nome_da_parte='Necessidades', valor=Decimal('200.00'))
        antiga = Saida.objects.create(
            divisao=divisao, item=item, transacao_id=saida.pk, transacao_ref=saida.pk, valor=Decimal('130.00'),
        )

        executor = MigrationExecutor(connection)
        executor.migrate(self.depois)

        novos = executor.loader.project_state(self.depois).apps
        registro = novos.get_model('salario', 'SaidaDescontada').objects.get(pk=antiga.pk)
        self.assertEqual((registro.valor, registro.valor_da_saida, registro.ativa), (
            Decimal('130.00'), Decimal('130.00'), True,
        ))
        partilhas = novos.get_model('salario', 'PartilhaDaSaida').objects.filter(saida_id=antiga.pk)
        self.assertEqual([(p.item_id, p.valor) for p in partilhas], [(item.pk, Decimal('130.00'))])
