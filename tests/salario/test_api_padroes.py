"""
API dos padrões de gasto, só para consulta (PMES-54, PLANO-31).

Hoje é 15/11/2026: os 3 últimos meses completos são agosto, setembro e
outubro.

Os testes de gravar, excluir e recusar padrão saíram com as rotas: não existe
mais padrão salvo nem recusa (AD-063, PMES-55).
"""
from datetime import date

from api.models import TravaDePlano
from core import travas
from tests.permissoes.base import fechar, liberacao_de_testes

from .base import SalarioTestCase, categoria, despesa, hoje_em

URL_PADROES = '/api/salary/spending-patterns/'
AGO, SET, OUT = date(2026, 8, 10), date(2026, 9, 10), date(2026, 10, 10)


def bloqueado(recurso):
    return {'detail': 'Este recurso não está disponível no seu plano.', 'code': 'plan_locked', 'feature': recurso}


class ApiPadroesTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        self.mercado = categoria(self.a, 'Mercado')
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)


class ListaTests(ApiPadroesTestCase):

    # PMES-54 ---------------------------------------------------------------

    def test_lista_a_media_e_os_meses_de_cada_categoria(self):
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)

        resposta = self.client.get(URL_PADROES)

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(
            resposta.data['months'],
            [{'year': 2026, 'month': 8}, {'year': 2026, 'month': 9}, {'year': 2026, 'month': 10}],
        )
        mercado = next(c for c in resposta.data['categories'] if c['category_name'] == 'Mercado')
        self.assertEqual(mercado, {
            'category': str(self.mercado.pk), 'category_name': 'Mercado', 'part': None, 'average': '234.00',
            'months': [
                {'year': 2026, 'month': 8, 'spent': '300.00'}, {'year': 2026, 'month': 9, 'spent': '0.00'},
                {'year': 2026, 'month': 10, 'spent': '401.00'},
            ],
        })

    def test_parametro_desconhecido_responde_400(self):
        resposta = self.client.get(URL_PADROES, {'month': '11'})

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['detail'], 'Filtro desconhecido: month.')


class TravaTests(ApiPadroesTestCase):

    # PLANO-31 --------------------------------------------------------------

    def test_com_um_dos_recursos_travado_a_rota_recebe_403(self):
        for recurso in ('orcamentos', 'gestao_do_salario'):
            with self.subTest(recurso=recurso):
                liberacao_de_testes(False)
                fechar(recurso)
                try:
                    resposta = self.client.get(URL_PADROES)
                    self.assertEqual(resposta.status_code, 403)
                    self.assertEqual(resposta.data, bloqueado(recurso))
                finally:
                    TravaDePlano.objects.all().delete()
                    travas.invalidar()
