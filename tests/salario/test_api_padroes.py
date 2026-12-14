"""
API dos padrões de gasto, só para consulta (PMES-54, PMES-55, PLANO-31,
AD-022).

Hoje é 15/11/2026: os 3 últimos meses completos são agosto, setembro e
outubro.

Os testes de gravar, excluir e recusar padrão saíram com as rotas: não existe
mais padrão salvo nem recusa (AD-063, PMES-55). As rotas antigas respondem
404.
"""
from datetime import date

from api.models import TravaDePlano
from core import travas
from salario.models import CategoriaNaParte, GestaoDoSalario
from tests.permissoes.base import fechar, liberacao_de_testes

from .base import SalarioTestCase, categoria, despesa, hoje_em
from .test_ids_das_partes import seis_potes

URL_PADROES = '/api/salary/spending-patterns/'
AGO, SET, OUT = date(2026, 8, 10), date(2026, 9, 10), date(2026, 10, 10)
MESES_DE_AGOSTO_A_OUTUBRO = [{'year': 2026, 'month': 8}, {'year': 2026, 'month': 9}, {'year': 2026, 'month': 10}]


def bloqueado(recurso):
    return {'detail': 'Este recurso não está disponível no seu plano.', 'code': 'plan_locked', 'feature': recurso}


class ApiPadroesTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        self.mercado = categoria(self.a, 'Mercado')
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)

    def mercado_em(self, resposta):
        return next(c for c in resposta.data['categories'] if c['category_name'] == 'Mercado')


class ListaTests(ApiPadroesTestCase):

    # PMES-54 ---------------------------------------------------------------

    def test_novembro_traz_a_media_os_meses_e_o_pote(self):
        self.salvar_plano(seis_potes())
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        necessidades = gestao.partes.get(nome='Necessidades')
        CategoriaNaParte.objects.create(gestao=gestao, categoria=self.mercado, parte=necessidades)
        despesa(self.a, '300.00', AGO, self.mercado)
        despesa(self.a, '401.00', OUT, self.mercado)

        resposta = self.client.get(URL_PADROES, {'year': 2026, 'month': 11})

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data['months'], MESES_DE_AGOSTO_A_OUTUBRO)
        self.assertEqual(self.mercado_em(resposta), {
            'category': str(self.mercado.pk), 'category_name': 'Mercado',
            'part': {'id': str(necessidades.pk), 'name': 'Necessidades'}, 'outside': False,
            'average': '234.00',
            'months': [
                {'year': 2026, 'month': 8, 'spent': '300.00', 'excluded': False},
                {'year': 2026, 'month': 9, 'spent': '0.00', 'excluded': False},
                {'year': 2026, 'month': 10, 'spent': '401.00', 'excluded': False},
            ],
        })

    def test_outubro_usa_a_janela_de_julho_a_setembro(self):
        despesa(self.a, '90.00', date(2026, 7, 10), self.mercado)
        despesa(self.a, '120.00', SET, self.mercado)

        resposta = self.client.get(URL_PADROES, {'year': 2026, 'month': 10})

        self.assertEqual(
            resposta.data['months'],
            [{'year': 2026, 'month': 7}, {'year': 2026, 'month': 8}, {'year': 2026, 'month': 9}],
        )
        # (90 + 0 + 120) / 3
        self.assertEqual(self.mercado_em(resposta)['average'], '70.00')

    def test_sem_mes_vale_o_mes_atual(self):
        despesa(self.a, '300.00', AGO, self.mercado)

        self.assertEqual(self.client.get(URL_PADROES).data['months'], MESES_DE_AGOSTO_A_OUTUBRO)

    # AD-022 ----------------------------------------------------------------

    def test_parametro_desconhecido_responde_400(self):
        resposta = self.client.get(URL_PADROES, {'year': 2026, 'month': 11, 'category': str(self.mercado.pk)})

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['detail'], 'Filtro desconhecido: category.')


class RotasDeEscritaTests(ApiPadroesTestCase):

    # PMES-55 ---------------------------------------------------------------

    def test_gravar_excluir_e_recusar_padrao_respondem_404(self):
        url = f'{URL_PADROES}{self.mercado.pk}/'

        self.assertEqual(self.client.put(url, {'value': '100.00'}, format='json').status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 404)
        self.assertEqual(self.client.post(f'{url}dismiss/').status_code, 404)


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

    def test_sem_autenticacao_responde_401(self):
        self.client.force_authenticate(user=None)

        self.assertEqual(self.client.get(URL_PADROES).status_code, 401)
