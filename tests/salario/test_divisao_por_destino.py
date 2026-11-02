"""
Divisão de uma entrada pelo destino dela (AD-066).

O cenário é o de `test_destino_das_entradas`: hoje é 15/11/2026, a Bolsa IC
(R$ 4.000) caiu na Corrente e o Vale (R$ 437) na conta do vale, que é conta a
mais de Necessidades (primeira conta: a Poupança).
"""
from datetime import date
from decimal import Decimal

from salario.models import DivisaoDoSalario
from transactions.models import Transaction
from transactions.services import TransactionService

from .base import URL_DIVISOES, URL_REVISAO, despesa, url_do_desfazer
from .test_destino_das_entradas import DestinoTestCase

JA_NO_POTE = {'receipt': ['Esta entrada já está numa conta do pote.']}


class DivisaoPorDestinoTestCase(DestinoTestCase):

    def revisar(self, recebimento, **extra):
        return self.client.post(URL_REVISAO, {'receipt': str(recebimento.pk), **extra}, format='json')

    def gerar(self, recebimento, **extra):
        return self.client.post(URL_DIVISOES, {'receipt': str(recebimento.pk), **extra}, format='json')

    @staticmethod
    def itens(resposta):
        return [
            (i['name'], i['amount'], i['spent'], i['transfer'], i['generates_transaction']) for i in resposta.data['items']
        ]


class TudoParaUmPoteTests(DivisaoPorDestinoTestCase):

    def setUp(self):
        super().setUp()
        self.confirmar(self.bolsa, self.vale, destinations={str(self.bolsa.pk): str(self.necessidades.pk)})
        self.mercado = despesa(self.a, '150.00', date(2026, 11, 2), description='Mercado')

    def test_revisao_tem_um_item_so_com_o_valor_inteiro_menos_as_saidas(self):
        resposta = self.revisar(self.bolsa, outflows={str(self.mercado.pk): str(self.necessidades.pk)})

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(self.itens(resposta), [('Necessidades', '4000.00', '150.00', '3850.00', True)])
        self.assertEqual(resposta.data['items'][0]['destination_name'], 'Poupança A')
        self.assertEqual((resposta.data['total'], resposta.data['free']), ('3850.00', '0.00'))

    def test_saida_repartida_desconta_so_a_parte_do_pote(self):
        resposta = self.revisar(self.bolsa, outflows={
            str(self.mercado.pk): [{'part': str(self.necessidades.pk), 'amount': '100.00'}],
        })

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(self.itens(resposta), [('Necessidades', '4000.00', '100.00', '3900.00', True)])
        self.assertEqual((resposta.data['total'], resposta.data['free']), ('3900.00', '0.00'))

    def test_saida_apontada_para_outro_pote_recebe_400(self):
        resposta = self.revisar(self.bolsa, outflows={str(self.mercado.pk): str(self.lazer.pk)})

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data, {'outflows': ['Parte não encontrada.']})

    def test_geracao_transfere_para_a_primeira_conta_e_o_desfazer_devolve(self):
        resposta = self.gerar(self.bolsa, outflows={str(self.mercado.pk): str(self.necessidades.pk)})

        self.assertEqual(resposta.status_code, 201, resposta.data)
        self.assertEqual(
            [(t['kind'], t['destination_name'], t['amount']) for t in resposta.data['transactions']],
            [('TRANSFER', 'Poupança A', '3850.00')],
        )
        self.assertEqual(len(resposta.data['items']), 1)
        self.assertEqual(self.saldo(self.a.poupanca), Decimal('3850.00'))
        self.assertEqual(self.pote(self.montar(), 'Necessidades')['transferred'], '3850.00')

        desfeita = self.client.post(url_do_desfazer(resposta.data['id']))

        self.assertEqual(desfeita.status_code, 200, desfeita.data)
        self.assertEqual(self.saldo(self.a.poupanca), Decimal('0.00'))
        corpo = self.montar()
        self.assertEqual(self.pote(corpo, 'Necessidades')['transferred'], '0.00')
        self.assertEqual(self.entrada(corpo, self.bolsa)['state'], 'a_dividir')

    def test_repetir_a_chave_devolve_a_mesma_divisao_de_um_item(self):
        chave = '6f1f3c55-8f43-4c37-9a36-1b1d5b6f1a01'
        primeira = self.gerar(self.bolsa, idempotency_key=chave)
        segunda = self.gerar(self.bolsa, idempotency_key=chave)

        self.assertEqual((primeira.status_code, segunda.status_code), (201, 201))
        self.assertEqual(segunda.data, primeira.data)
        self.assertEqual(DivisaoDoSalario.objects.count(), 1)
        self.assertEqual(Transaction.objects.filter(divisao_do_salario__isnull=False).count(), 2)


class JaNoPoteTests(DivisaoPorDestinoTestCase):

    def setUp(self):
        super().setUp()
        self.confirmar(self.bolsa, self.vale)

    def test_revisao_e_geracao_da_entrada_ja_no_pote_recebem_400(self):
        self.assertEqual(self.entrada(self.montar(), self.vale)['state'], 'ja_no_pote')

        for chamada in (self.revisar, self.gerar):
            with self.subTest(chamada=chamada.__name__):
                resposta = chamada(self.vale)

                self.assertEqual(resposta.status_code, 400)
                self.assertEqual(resposta.data, JA_NO_POTE)
        self.assertFalse(DivisaoDoSalario.objects.exists())


class DividirTests(DivisaoPorDestinoTestCase):

    def test_pote_dono_da_conta_da_entrada_nao_recebe_transferencia(self):
        self.confirmar(self.bolsa, self.vale, destinations={str(self.vale.pk): None})

        revisao = self.revisar(self.vale)

        self.assertEqual(revisao.status_code, 200, revisao.data)
        self.assertEqual(self.itens(revisao), [
            ('Necessidades', '240.35', '0.00', '240.35', False),
            ('Lazer', '131.10', '0.00', '131.10', False),
            ('Guardar', '65.55', '0.00', '65.55', True),
        ])
        self.assertEqual((revisao.data['total'], revisao.data['free']), ('65.55', '371.45'))

        gerada = self.gerar(self.vale)

        self.assertEqual(gerada.status_code, 201, gerada.data)
        self.assertEqual([t['part_name'] for t in gerada.data['transactions']], ['Guardar'])
        self.assertEqual(self.saldo(self.a.poupanca), Decimal('0.00'))

    def test_transferencia_para_a_conta_a_mais_sugere_o_pote_dono_dela(self):
        transfer_id = TransactionService.create_transfer(
            user=self.a.usuario, account_from=self.a.conta, account_to=self.conta_do_vale,
            amount=Decimal('80.00'), date=date(2026, 11, 1), description='Para o vale',
        )
        saida = Transaction.objects.get(transfer_id=transfer_id, type='TRANSFER_OUT')

        resposta = self.revisar(self.bolsa)

        self.assertEqual(resposta.status_code, 200, resposta.data)
        [listada] = resposta.data['outflows']
        self.assertEqual(
            (listada['id'], listada['suggested_part_id'], listada['destination_name']),
            (str(saida.pk), str(self.necessidades.pk), 'Vale alimentação A'),
        )
