"""
API dos padrões de gasto (PLANO-07, PLANO-09, PLANO-10, PLANO-12, PLANO-31
e o isolamento dos Edge Cases).

Hoje é 15/11/2026: os 3 últimos meses completos são agosto, setembro e
outubro.
"""
import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from api.models import TravaDePlano
from core import travas
from salario.models import PadraoDeGasto, SugestaoRecusada
from tests.permissoes.base import fechar, liberacao_de_testes

from .base import SalarioTestCase, categoria, despesa, hoje_em

URL_PADROES = '/api/salary/spending-patterns/'
VALOR_FORA = 'Informe um valor entre zero e R$ 9.999.999.999,99.'
AGO, SET, OUT = date(2026, 8, 10), date(2026, 9, 10), date(2026, 10, 10)


def url_do_padrao(categoria_):
    return f'{URL_PADROES}{categoria_.pk}/'


def url_da_recusa(categoria_):
    return f'{URL_PADROES}{categoria_.pk}/dismiss/'


def bloqueado(recurso):
    return {'detail': 'Este recurso não está disponível no seu plano.', 'code': 'plan_locked', 'feature': recurso}


class ApiPadroesTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        self.mercado = categoria(self.a, 'Mercado')
        self.lazer = categoria(self.a, 'Lazer')
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)


class ListaTests(ApiPadroesTestCase):

    def test_lista_os_salvos_com_a_media_e_as_sugestoes(self):
        # Mercado: 300, 0 e 401 sugerem R$ 234 (PLANO-08); Lazer tem padrão salvo
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)
        despesa(self.a, '90.00', SET, self.lazer)
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=self.lazer, valor=Decimal('150.00'))

        resposta = self.client.get(URL_PADROES)

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data, {
            'months_used': 3,
            'patterns': [
                {'category': str(self.lazer.pk), 'category_name': 'Lazer', 'value': '150.00', 'average': '30.00'},
            ],
            'suggestions': [
                {
                    'category': str(self.mercado.pk), 'category_name': 'Mercado', 'suggested_value': '234.00',
                    'average': '233.67', 'months_with_spending': 2,
                },
            ],
        })

    def test_parametro_desconhecido_responde_400(self):
        resposta = self.client.get(URL_PADROES, {'month': '11'})

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['detail'], 'Filtro desconhecido: month.')


class SalvarTests(ApiPadroesTestCase):

    # PLANO-09 --------------------------------------------------------------

    def test_aceitar_a_sugestao_grava_o_padrao_e_tira_da_lista(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)

        resposta = self.client.put(url_do_padrao(self.mercado), {'value': '234.00'}, format='json')

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(PadraoDeGasto.objects.get(user=self.a.usuario, categoria=self.mercado).valor,
                         Decimal('234.00'))
        self.assertEqual(resposta.data['patterns'], [
            {'category': str(self.mercado.pk), 'category_name': 'Mercado', 'value': '234.00', 'average': '233.67'},
        ])
        self.assertEqual(resposta.data['suggestions'], [])

    def test_editar_o_valor_atualiza_o_padrao_sem_duplicar(self):
        self.client.put(url_do_padrao(self.lazer), {'value': '100.00'}, format='json')

        resposta = self.client.put(url_do_padrao(self.lazer), {'value': '120.50'}, format='json')

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(list(PadraoDeGasto.objects.filter(user=self.a.usuario).values_list('valor', flat=True)),
                         [Decimal('120.50')])

    def test_zero_e_o_maximo_sao_aceitos(self):
        for valor in ('0.00', '9999999999.99'):
            resposta = self.client.put(url_do_padrao(self.lazer), {'value': valor}, format='json')
            self.assertEqual(resposta.status_code, 200, resposta.data)
            self.assertEqual(PadraoDeGasto.objects.get(categoria=self.lazer).valor, Decimal(valor))

    # PLANO-10 --------------------------------------------------------------

    def test_valor_negativo_ou_acima_do_maximo_responde_400_no_campo(self):
        for valor in ('-1.00', '10000000000.00'):
            resposta = self.client.put(url_do_padrao(self.lazer), {'value': valor}, format='json')

            self.assertEqual(resposta.status_code, 400)
            self.assertEqual(resposta.data, {'value': [VALOR_FORA]})
        self.assertFalse(PadraoDeGasto.objects.exists())

    def test_excluir_apaga_o_padrao(self):
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=self.lazer, valor=Decimal('150.00'))

        resposta = self.client.delete(url_do_padrao(self.lazer))

        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(PadraoDeGasto.objects.exists())
        self.assertEqual(resposta.data['patterns'], [])


class RecusaTests(ApiPadroesTestCase):

    # PLANO-12 --------------------------------------------------------------

    def test_recusar_tira_a_sugestao_da_lista(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)

        resposta = self.client.post(url_da_recusa(self.mercado))

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data['suggestions'], [])
        self.assertEqual(self.client.get(URL_PADROES).data['suggestions'], [])
        self.assertFalse(PadraoDeGasto.objects.exists())


class IsolamentoTests(ApiPadroesTestCase):

    def test_categoria_de_outro_usuario_responde_404_como_inexistente(self):
        da_b = categoria(self.b, 'Mercado B')
        PadraoDeGasto.objects.create(user=self.b.usuario, categoria=da_b, valor=Decimal('50.00'))

        for alvo in (da_b, SimpleNamespace(pk=uuid.uuid4())):
            with self.subTest(alvo=str(alvo.pk)):
                self.assertEqual(self.client.put(url_do_padrao(alvo), {'value': '10.00'}, format='json').status_code,
                                 404)
                self.assertEqual(self.client.delete(url_do_padrao(alvo)).status_code, 404)
                self.assertEqual(self.client.post(url_da_recusa(alvo)).status_code, 404)

        self.assertEqual(PadraoDeGasto.objects.get(user=self.b.usuario).valor, Decimal('50.00'))
        self.assertFalse(PadraoDeGasto.objects.filter(user=self.a.usuario).exists())
        self.assertFalse(SugestaoRecusada.objects.exists())


class TravaTests(ApiPadroesTestCase):

    # PLANO-31 --------------------------------------------------------------

    def chamadas(self):
        return (
            lambda: self.client.get(URL_PADROES),
            lambda: self.client.put(url_do_padrao(self.lazer), {'value': '10.00'}, format='json'),
            lambda: self.client.delete(url_do_padrao(self.lazer)),
            lambda: self.client.post(url_da_recusa(self.lazer)),
        )

    def test_com_um_dos_recursos_travado_as_rotas_recebem_403(self):
        for recurso in ('orcamentos', 'gestao_do_salario'):
            with self.subTest(recurso=recurso):
                liberacao_de_testes(False)
                fechar(recurso)
                try:
                    for chamar in self.chamadas():
                        resposta = chamar()
                        self.assertEqual(resposta.status_code, 403)
                        self.assertEqual(resposta.data, bloqueado(recurso))
                finally:
                    TravaDePlano.objects.all().delete()
                    travas.invalidar()
        self.assertFalse(PadraoDeGasto.objects.exists())
        self.assertFalse(SugestaoRecusada.objects.exists())
