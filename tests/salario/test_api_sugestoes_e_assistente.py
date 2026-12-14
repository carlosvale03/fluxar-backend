"""
API de "Aceitar sugestões" e do assistente da primeira vez (PMES-18,
PMES-44, PMES-45, PLANO-31).

Hoje é 15/11/2026. Com os Seis potes e nenhuma categoria distribuída, Casa
(classe Essencial) tem "Necessidades" como sugestão e Pets não tem sugestão.
"""
from api.models import TravaDePlano
from core import travas
from salario import planejamento
from salario.models import CategoriaNaParte, GestaoDoSalario
from tests.permissoes.base import fechar, liberacao_de_testes
from transactions.models import Category

from .base import SalarioTestCase, categoria, hoje_em
from .test_ids_das_partes import seis_potes

URL_ACEITAR = '/api/salary/category-parts/accept-suggestions/'
URL_ASSISTENTE = '/api/salary/month-plan/wizard/'


def bloqueado(recurso):
    return {'detail': 'Este recurso não está disponível no seu plano.', 'code': 'plan_locked', 'feature': recurso}


class ApiSugestoesTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(seis_potes())
        self.gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        self.casa = Category.objects.get(user=self.a.usuario, name='Casa', type='EXPENSE', parent__isnull=True)
        self.pets = categoria(self.a, 'Pets')

    def mapa(self):
        return dict(CategoriaNaParte.objects.filter(gestao=self.gestao).values_list('categoria_id', 'parte_id'))


class AceitarSugestoesTests(ApiSugestoesTestCase):

    # PMES-18 ---------------------------------------------------------------

    def test_grava_as_sugeridas_e_deixa_as_sem_sugestao_a_distribuir(self):
        com_sugestao = sum(1 for p in planejamento.sugestoes_de_parte(self.a.usuario).values() if p is not None)

        resposta = self.client.post(URL_ACEITAR)

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data, {'accepted': com_sugestao})
        mapa = self.mapa()
        self.assertEqual(mapa[self.casa.pk], self.gestao.partes.get(nome='Necessidades').pk)
        self.assertNotIn(self.pets.pk, mapa)
        self.assertEqual(len(mapa), com_sugestao)

    def test_aceitar_de_novo_nao_muda_nada(self):
        self.client.post(URL_ACEITAR)
        antes = self.mapa()

        resposta = self.client.post(URL_ACEITAR)

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data, {'accepted': 0})
        self.assertEqual(self.mapa(), antes)


class AssistenteTests(ApiSugestoesTestCase):

    # PMES-44, PMES-45 ------------------------------------------------------

    def test_concluir_responde_first_time_falso_e_o_plano_deixa_de_ser_primeira_vez(self):
        self.assertTrue(planejamento.montar(self.a.usuario, 2026, 11)['first_time'])

        resposta = self.client.post(URL_ASSISTENTE)

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data, {'first_time': False})
        self.assertFalse(planejamento.montar(self.a.usuario, 2026, 11)['first_time'])

    def test_concluir_de_novo_nao_muda_a_data(self):
        self.client.post(URL_ASSISTENTE)
        concluido_em = GestaoDoSalario.objects.get(user=self.a.usuario).assistente_concluido_em

        with hoje_em(2026, 11, 20):
            resposta = self.client.post(URL_ASSISTENTE)

        self.assertEqual(resposta.data, {'first_time': False})
        self.assertEqual(GestaoDoSalario.objects.get(user=self.a.usuario).assistente_concluido_em, concluido_em)


class TravaTests(ApiSugestoesTestCase):

    # PLANO-31 --------------------------------------------------------------

    def test_com_um_dos_recursos_travado_as_rotas_recebem_403(self):
        for recurso in ('orcamentos', 'gestao_do_salario'):
            with self.subTest(recurso=recurso):
                liberacao_de_testes(False)
                fechar(recurso)
                try:
                    for url in (URL_ACEITAR, URL_ASSISTENTE):
                        resposta = self.client.post(url)
                        self.assertEqual(resposta.status_code, 403)
                        self.assertEqual(resposta.data, bloqueado(recurso))
                finally:
                    TravaDePlano.objects.all().delete()
                    travas.invalidar()
        self.assertEqual(self.mapa(), {})
        self.assertIsNone(GestaoDoSalario.objects.get(user=self.a.usuario).assistente_concluido_em)

    def test_sem_autenticacao_responde_401(self):
        self.client.force_authenticate(user=None)

        for url in (URL_ACEITAR, URL_ASSISTENTE):
            self.assertEqual(self.client.post(url).status_code, 401)
