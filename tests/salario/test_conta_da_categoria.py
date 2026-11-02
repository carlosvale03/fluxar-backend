"""
Conta de cada categoria num pote com mais de uma conta (AD-068).

O cenário é o de `test_destino_das_entradas`: hoje é 15/11/2026,
Necessidades (55%) tem a Poupança como primeira conta e a conta do Vale
alimentação como conta a mais. Supermercado, em Necessidades, tem o previsto
de R$ 500,00 em novembro.
"""
from datetime import date
from decimal import Decimal

from salario import planejamento
from salario.models import CategoriaNaParte, DivisaoDoSalario, ItemDaDivisao
from transactions.models import Transaction

from .base import URL_DIVISOES, URL_REVISAO, categoria, despesa, parte, url_do_desfazer
from .test_destino_das_entradas import DestinoTestCase

URL_MAPA = '/api/salary/category-parts/'
FORA_DO_POTE = {'account': ['Escolha uma das contas do pote.']}


class ContaDaCategoriaTestCase(DestinoTestCase):

    def setUp(self):
        super().setUp()
        self.supermercado = categoria(self.a, 'Supermercado')
        planejamento.mover(self.a.usuario, self.supermercado, self.necessidades)
        planejamento.ajustar(self.a.usuario, 2026, 11, self.supermercado, Decimal('500.00'))

    def gravar(self, conta, parte=None, categoria=None):
        corpo = {
            'category': str((categoria or self.supermercado).pk),
            'part': str((parte or self.necessidades).pk),
        }
        if conta is not False:
            corpo['account'] = str(conta.pk) if conta is not None else None
        return self.client.put(URL_MAPA, corpo, format='json')

    def conta_gravada(self, categoria=None):
        return CategoriaNaParte.objects.get(categoria=categoria or self.supermercado).conta_id

    def categoria_no_plano(self, corpo, nome='Supermercado'):
        return next(c for p in corpo['parts'] for c in p['categories'] if c['category_name'] == nome)

    @staticmethod
    def divisao_das_contas(pote):
        return [(c['name'], c['primary'], c['amount'], c['received']) for c in pote['accounts_split']]


class GravarContaTests(ContaDaCategoriaTestCase):

    def test_grava_a_conta_a_mais_e_o_plano_mostra_a_conta_da_categoria(self):
        resposta = self.gravar(self.conta_do_vale)

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(resposta.data, {
            'category': str(self.supermercado.pk), 'part': str(self.necessidades.pk),
            'account': str(self.conta_do_vale.pk),
        })
        self.assertEqual(self.conta_gravada(), self.conta_do_vale.pk)
        self.assertEqual(
            self.categoria_no_plano(self.montar())['account'],
            {'id': str(self.conta_do_vale.pk), 'name': 'Vale alimentação A'},
        )

    def test_sem_escolha_a_conta_da_categoria_e_a_primeira_do_pote(self):
        self.assertEqual(
            self.categoria_no_plano(self.montar())['account'],
            {'id': str(self.a.poupanca.pk), 'name': 'Poupança A'},
        )

    def test_escolher_a_primeira_conta_grava_nulo(self):
        self.gravar(self.conta_do_vale)

        resposta = self.gravar(self.a.poupanca)

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertIsNone(resposta.data['account'])
        self.assertIsNone(self.conta_gravada())

    def test_conta_fora_do_pote_recebe_400(self):
        for conta in (self.a.conta, self.b.conta):
            with self.subTest(conta=conta.name):
                resposta = self.gravar(conta)

                self.assertEqual(resposta.status_code, 400)
                esperado = FORA_DO_POTE if conta == self.a.conta else {'account': ['Conta não encontrada.']}
                self.assertEqual(resposta.data, esperado)
        self.assertIsNone(self.conta_gravada())

    def test_conta_num_pote_sem_contas_recebe_400(self):
        resposta = self.gravar(self.a.poupanca, parte=self.lazer)

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data, FORA_DO_POTE)

    def test_categoria_fora_dos_potes_nao_tem_conta(self):
        self.client.put(URL_MAPA, {'category': str(self.supermercado.pk), 'part': None}, format='json')

        corpo = self.montar()

        self.assertEqual(corpo['unassigned']['categories'][0]['account'], None)

    def test_mudar_de_pote_zera_a_conta(self):
        self.gravar(self.conta_do_vale)

        resposta = self.gravar(False, parte=self.lazer)

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertIsNone(self.conta_gravada())

    def test_ficar_no_mesmo_pote_sem_account_mantem_a_conta(self):
        self.gravar(self.conta_do_vale)

        self.gravar(False)

        self.assertEqual(self.conta_gravada(), self.conta_do_vale.pk)

    def test_tirar_a_conta_do_pote_devolve_a_categoria_para_a_primeira(self):
        self.gravar(self.conta_do_vale)
        ids = {p.nome: str(p.pk) for p in (self.necessidades, self.lazer, self.guardar)}

        self.salvar_plano([
            {
                **parte('Necessidades', 'PERCENT', '55.00', 'ACCOUNT', account=self.a.poupanca),
                'id': ids['Necessidades'],
            },
            {**parte('Lazer', 'PERCENT', '30.00', 'SALARY_ACCOUNT'), 'id': ids['Lazer']},
            {**parte('Guardar', 'PERCENT', '15.00', 'GOAL', goal=self.a.viagem), 'id': ids['Guardar']},
        ])

        self.assertIsNone(self.conta_gravada())
        self.assertEqual(CategoriaNaParte.objects.get(categoria=self.supermercado).parte_id, self.necessidades.pk)

    def test_manter_a_conta_no_pote_mantem_a_escolha(self):
        self.gravar(self.conta_do_vale)
        ids = {p.nome: str(p.pk) for p in (self.necessidades, self.lazer, self.guardar)}

        self.salvar_plano([
            {
                **parte('Necessidades', 'PERCENT', '55.00', 'ACCOUNT', account=self.a.poupanca),
                'id': ids['Necessidades'], 'extra_accounts': [str(self.conta_do_vale.pk)],
            },
            {**parte('Lazer', 'PERCENT', '30.00', 'SALARY_ACCOUNT'), 'id': ids['Lazer']},
            {**parte('Guardar', 'PERCENT', '15.00', 'GOAL', goal=self.a.viagem), 'id': ids['Guardar']},
        ])

        self.assertEqual(self.conta_gravada(), self.conta_do_vale.pk)

    def test_excluir_a_conta_deixa_a_categoria_na_primeira(self):
        self.gravar(self.conta_do_vale)

        Transaction.objects.filter(account=self.conta_do_vale).delete()
        self.conta_do_vale.delete()

        self.assertIsNone(self.conta_gravada())


class ContasDoPoteNoPlanoTests(ContaDaCategoriaTestCase):

    def test_o_que_cabe_em_cada_conta_de_necessidades(self):
        # Bolsa e Vale "Dividir": Necessidades vale 55% de R$ 4.437,00
        self.confirmar(self.bolsa, self.vale, destinations={str(self.vale.pk): None})
        self.gravar(self.conta_do_vale)

        pote = self.pote(self.montar(), 'Necessidades')

        self.assertEqual(pote['amount'], '2440.35')
        self.assertEqual(self.divisao_das_contas(pote), [
            ('Poupança A', True, '1940.35', '0.00'),
            ('Vale alimentação A', False, '500.00', '0.00'),
        ])

    def test_sem_categoria_na_conta_a_mais_tudo_cabe_na_primeira(self):
        self.confirmar(self.bolsa, self.vale, destinations={str(self.vale.pk): None})

        pote = self.pote(self.montar(), 'Necessidades')

        self.assertEqual(self.divisao_das_contas(pote), [
            ('Poupança A', True, '2440.35', '0.00'),
            ('Vale alimentação A', False, '0.00', '0.00'),
        ])

    def test_a_primeira_conta_nao_fica_abaixo_de_zero(self):
        self.confirmar(self.bolsa, self.vale, destinations={str(self.vale.pk): None})
        self.gravar(self.conta_do_vale)
        planejamento.ajustar(self.a.usuario, 2026, 11, self.supermercado, Decimal('3000.00'))

        pote = self.pote(self.montar(), 'Necessidades')

        self.assertEqual(self.divisao_das_contas(pote)[0], ('Poupança A', True, '0.00', '0.00'))

    def test_a_entrada_tudo_para_o_pote_conta_como_recebida_na_conta_dela(self):
        self.confirmar(self.bolsa, self.vale)
        self.gravar(self.conta_do_vale)

        pote = self.pote(self.montar(), 'Necessidades')

        self.assertEqual(pote['amount'], '2637.00')
        self.assertEqual(self.divisao_das_contas(pote), [
            ('Poupança A', True, '2137.00', '0.00'),
            ('Vale alimentação A', False, '500.00', '437.00'),
        ])

    def test_pote_com_uma_conta_so_tem_a_conta_com_o_valor_do_pote(self):
        self.confirmar(self.bolsa, self.vale)

        corpo = self.montar()

        self.assertEqual(self.pote(corpo, 'Lazer')['accounts_split'], [])
        self.assertEqual(self.pote(corpo, 'Guardar')['accounts_split'], [])


class DivisaoPorContaTests(ContaDaCategoriaTestCase):
    """A Bolsa "Dividir" e o Vale "Tudo para Necessidades", já na conta do vale."""

    def setUp(self):
        super().setUp()
        self.confirmar(self.bolsa, self.vale)
        self.gravar(self.conta_do_vale)

    def revisar(self, **extra):
        return self.client.post(URL_REVISAO, {'receipt': str(self.bolsa.pk), **extra}, format='json')

    def gerar(self, **extra):
        return self.client.post(URL_DIVISOES, {'receipt': str(self.bolsa.pk), **extra}, format='json')

    @staticmethod
    def itens(resposta):
        return [
            (i['name'], i['account_name'], i['amount'], i['spent'], i['transfer'], i['generates_transaction'])
            for i in resposta.data['items']
        ]

    def test_revisao_completa_o_vale_e_manda_o_resto_para_a_primeira_conta(self):
        resposta = self.revisar()

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(self.itens(resposta), [
            ('Necessidades', 'Poupança A', '2137.00', '0.00', '2137.00', True),
            ('Necessidades', 'Vale alimentação A', '63.00', '0.00', '63.00', True),
            ('Lazer', None, '1200.00', '0.00', '1200.00', False),
            ('Guardar', None, '600.00', '0.00', '600.00', True),
        ])
        necessidades = [i for i in resposta.data['items'] if i['name'] == 'Necessidades']
        self.assertEqual({i['part_id'] for i in necessidades}, {str(self.necessidades.pk)})
        self.assertEqual(
            [i['destination_name'] for i in necessidades], ['Poupança A', 'Vale alimentação A'],
        )
        self.assertEqual((resposta.data['total'], resposta.data['free']), ('2800.00', '1200.00'))

    def test_as_saidas_saem_da_primeira_conta(self):
        mercado = despesa(self.a, '150.00', date(2026, 11, 2), description='Mercado')

        resposta = self.revisar(outflows={str(mercado.pk): str(self.necessidades.pk)})

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(self.itens(resposta)[:2], [
            ('Necessidades', 'Poupança A', '2137.00', '150.00', '1987.00', True),
            ('Necessidades', 'Vale alimentação A', '63.00', '0.00', '63.00', True),
        ])
        self.assertEqual(resposta.data['total'], '2650.00')

    def test_o_ajuste_continua_por_pote(self):
        resposta = self.revisar(adjustments={str(self.necessidades.pk): '50.00'})

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(self.itens(resposta)[:2], [
            ('Necessidades', 'Poupança A', '0.00', '0.00', '0.00', False),
            ('Necessidades', 'Vale alimentação A', '50.00', '0.00', '50.00', True),
        ])

    def test_geracao_cria_dois_itens_do_pote_e_o_desfazer_apaga_os_dois(self):
        resposta = self.gerar()

        self.assertEqual(resposta.status_code, 201, resposta.data)
        self.assertEqual(
            [(t['part_name'], t['destination_name'], t['amount']) for t in resposta.data['transactions']],
            [('Necessidades', 'Poupança A', '2137.00'), ('Necessidades', 'Vale alimentação A', '63.00'),
             ('Guardar', 'Viagem A', '600.00')],
        )
        self.assertEqual(
            ItemDaDivisao.objects.filter(parte=self.necessidades, transfer_id__isnull=False).count(), 2,
        )
        self.assertEqual(self.saldo(self.a.poupanca), Decimal('2137.00'))
        self.assertEqual(self.saldo(self.conta_do_vale), Decimal('500.00'))
        pote = self.pote(self.montar(), 'Necessidades')
        self.assertEqual(pote['transferred'], '2200.00')
        self.assertEqual(self.divisao_das_contas(pote), [
            ('Poupança A', True, '2137.00', '2137.00'),
            ('Vale alimentação A', False, '500.00', '500.00'),
        ])

        desfeita = self.client.post(url_do_desfazer(resposta.data['id']))

        self.assertEqual(desfeita.status_code, 200, desfeita.data)
        self.assertEqual(Transaction.objects.filter(divisao_do_salario__isnull=False).count(), 0)
        self.assertEqual(self.saldo(self.a.poupanca), Decimal('0.00'))
        self.assertEqual(self.saldo(self.conta_do_vale), Decimal('437.00'))
        pote = self.pote(self.montar(), 'Necessidades')
        self.assertEqual(pote['transferred'], '0.00')
        self.assertEqual(self.divisao_das_contas(pote)[1], ('Vale alimentação A', False, '500.00', '437.00'))

    def test_divisao_gravada_lista_os_itens_por_conta(self):
        resposta = self.gerar()

        self.assertEqual(
            [(i['name'], i['account_name'], i['amount'], i['transfer']) for i in resposta.data['items']],
            [('Necessidades', 'Poupança A', '2137.00', '2137.00'),
             ('Necessidades', 'Vale alimentação A', '63.00', '63.00'),
             ('Lazer', None, '1200.00', '1200.00'),
             ('Guardar', None, '600.00', '600.00')],
        )
        self.assertEqual(resposta.data['items'][1]['part_id'], str(self.necessidades.pk))

    def test_com_saida_o_pote_transfere_por_conta_menos_o_ja_gasto(self):
        mercado = despesa(self.a, '150.00', date(2026, 11, 2), description='Mercado')

        resposta = self.gerar(outflows={str(mercado.pk): str(self.necessidades.pk)})

        self.assertEqual(resposta.status_code, 201, resposta.data)
        pote = self.pote(self.montar(), 'Necessidades')
        self.assertEqual((pote['transferred'], pote['already_spent']), ('2050.00', '150.00'))
        self.assertEqual(
            [c['received'] for c in pote['accounts_split']], ['1987.00', '500.00'],
        )

    def test_apagar_so_a_transferencia_do_vale_mantem_a_divisao(self):
        resposta = self.gerar()
        divisao_id = resposta.data['id']

        with self.captureOnCommitCallbacks(execute=True):
            Transaction.objects.get(
                divisao_do_salario=divisao_id, type='TRANSFER_IN', account=self.conta_do_vale,
            ).delete()

        self.assertIsNone(DivisaoDoSalario.objects.get(pk=divisao_id).desfeita_em)
        pote = self.pote(self.montar(), 'Necessidades')
        self.assertEqual(pote['transferred'], '2137.00')

        with self.captureOnCommitCallbacks(execute=True):
            for transacao in Transaction.objects.filter(divisao_do_salario=divisao_id, type='TRANSFER_OUT'):
                transacao.delete()

        self.assertIsNotNone(DivisaoDoSalario.objects.get(pk=divisao_id).desfeita_em)

    def test_vale_ja_completo_manda_tudo_para_a_primeira_conta(self):
        planejamento.ajustar(self.a.usuario, 2026, 11, self.supermercado, Decimal('400.00'))

        resposta = self.revisar()

        self.assertEqual(self.itens(resposta)[0], ('Necessidades', 'Poupança A', '2200.00', '0.00', '2200.00', True))
        self.assertEqual([i['name'] for i in resposta.data['items']], ['Necessidades', 'Lazer', 'Guardar'])


class TudoParaOPoteTests(ContaDaCategoriaTestCase):

    def test_tudo_para_necessidades_tambem_completa_a_conta_a_mais(self):
        self.confirmar(self.bolsa, self.vale, destinations={
            str(self.bolsa.pk): str(self.necessidades.pk), str(self.vale.pk): None,
        })
        self.gravar(self.conta_do_vale)

        resposta = self.client.post(URL_REVISAO, {'receipt': str(self.bolsa.pk)}, format='json')

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(
            [(i['account_name'], i['transfer']) for i in resposta.data['items']],
            [('Poupança A', '3500.00'), ('Vale alimentação A', '500.00')],
        )
