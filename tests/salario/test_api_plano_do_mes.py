"""
API do mapa de categorias e da leitura do plano do mês (PLANO-04, PLANO-14,
PLANO-17, PLANO-25, PLANO-31, AD-022 e o isolamento dos Edge Cases).

Hoje é 15/11/2026: novembro e dezembro se planejam; os anteriores ficam só
para leitura.
"""
import uuid
from datetime import date
from decimal import Decimal

from api.models import TravaDePlano
from core import travas
from salario.models import CategoriaNaParte, GestaoDoSalario, PlanoDoMes
from tests.permissoes.base import fechar, liberacao_de_testes
from transactions.models import ClasseDeDespesa

from .base import SalarioTestCase, categoria, distribuir, hoje_em, media_de, plano_50_30_20, receita

URL_MAPA = '/api/salary/category-parts/'
URL_PLANO_DO_MES = '/api/salary/month-plan/'
MES_NAO_PLANEJAVEL = 'Só o mês atual e o seguinte podem ser planejados.'
VALOR_FORA = 'Informe um valor entre zero e R$ 9.999.999.999,99.'


def bloqueado(recurso):
    return {'detail': 'Este recurso não está disponível no seu plano.', 'code': 'plan_locked', 'feature': recurso}


class ApiPlanoDoMesTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.mercado = categoria(self.a, 'Mercado', classe=essencial)
        media_de(self.a, self.mercado, '400.00')
        self.salvar_plano(plano_50_30_20())
        self.partes = {p.nome: p for p in GestaoDoSalario.objects.get(user=self.a.usuario).partes.all()}

    def plano(self, **params):
        resposta = self.client.get(URL_PLANO_DO_MES, params)
        self.assertEqual(resposta.status_code, 200, resposta.data)
        return resposta.data

    @staticmethod
    def parte_por_nome(corpo, nome):
        return next(p for p in corpo['parts'] if p['name'] == nome)

    @staticmethod
    def nomes(lista):
        return [c['category_name'] for c in lista['categories']]


class LeituraTests(ApiPlanoDoMesTestCase):

    # PLANO-14 --------------------------------------------------------------

    def test_mostra_o_total_as_partes_o_previsto_e_o_livre(self):
        receita(self.a, '4000.00', date(2026, 11, 5))
        # As categorias nas partes sugeridas, gravadas (AD-061)
        distribuir(self.a.usuario)

        corpo = self.plano(year=2026, month=11)

        self.assertEqual((corpo['year'], corpo['month'], corpo['editable']), (2026, 11, True))
        self.assertEqual((corpo['total'], corpo['total_origin']), ('4000.00', 'sugestao'))
        essenciais = self.parte_por_nome(corpo, 'Essenciais')
        self.assertEqual(
            (essenciais['amount'], essenciais['forecast_total'], essenciais['free']), ('2000.00', '400.00', '1600.00'),
        )
        mercado = next(c for c in essenciais['categories'] if c['category_name'] == 'Mercado')
        self.assertEqual(mercado['forecast'], '400.00')

    def test_inclui_classe_de_saida_efetiva_e_nula_nas_categorias_do_mes(self):
        sem_classe = categoria(self.a, 'Diversos')
        media_de(self.a, sem_classe, '150.00')
        distribuir(self.a.usuario)

        corpo = self.plano(year=2026, month=11)

        todas = (
            [c for p in corpo['parts'] for c in p['categories']]
            + list(corpo['to_distribute'])
            + list(corpo['unassigned']['categories'])
            + list(corpo['unassigned']['without_forecast'])
        )
        mercado = next(c for c in todas if c['category_name'] == 'Mercado')
        diversos = next(c for c in todas if c['category_name'] == 'Diversos')
        essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.assertEqual(
            mercado['expense_class'],
            {'id': str(essencial.pk), 'name': 'Essencial', 'color': essencial.cor},
        )
        self.assertIsNone(diversos['expense_class'])

    def test_sem_parametros_vale_o_mes_atual(self):
        corpo = self.plano()

        self.assertEqual((corpo['year'], corpo['month'], corpo['editable']), (2026, 11, True))

    # PLANO-25 --------------------------------------------------------------

    def test_mes_passado_responde_200_so_para_leitura(self):
        corpo = self.plano(year=2026, month=9)

        self.assertEqual((corpo['year'], corpo['month']), (2026, 9))
        self.assertFalse(corpo['editable'])

    # AD-022 ----------------------------------------------------------------

    def test_parametro_desconhecido_responde_400(self):
        resposta = self.client.get(URL_PLANO_DO_MES, {'year': '2026', 'month': '11', 'part': 'x'})

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['detail'], 'Filtro desconhecido: part.')

    def test_mes_invalido_responde_400_no_campo(self):
        resposta = self.client.get(URL_PLANO_DO_MES, {'year': '2026', 'month': '13'})

        self.assertEqual(resposta.status_code, 400)
        self.assertIn('month', resposta.data)


class MapaTests(ApiPlanoDoMesTestCase):

    # PLANO-04 --------------------------------------------------------------

    def test_mover_grava_e_o_plano_recalcula_as_duas_partes(self):
        dispensaveis = self.partes['Dispensáveis']

        resposta = self.client.put(
            URL_MAPA, {'category': str(self.mercado.pk), 'part': str(dispensaveis.pk)}, format='json',
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data, {'category': str(self.mercado.pk), 'part': str(dispensaveis.pk), 'account': None})
        self.assertEqual(CategoriaNaParte.objects.get(categoria=self.mercado).parte, dispensaveis)
        corpo = self.plano(year=2026, month=11)
        self.assertNotIn('Mercado', self.nomes(self.parte_por_nome(corpo, 'Essenciais')))
        self.assertIn('Mercado', self.nomes(self.parte_por_nome(corpo, 'Dispensáveis')))
        self.assertEqual(self.parte_por_nome(corpo, 'Essenciais')['forecast_total'], '0.00')
        self.assertEqual(self.parte_por_nome(corpo, 'Dispensáveis')['forecast_total'], '400.00')

    def test_mover_para_sem_parte(self):
        resposta = self.client.put(URL_MAPA, {'category': str(self.mercado.pk), 'part': None}, format='json')

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data, {'category': str(self.mercado.pk), 'part': None, 'account': None})
        corpo = self.plano(year=2026, month=11)
        self.assertEqual(self.nomes(corpo['unassigned']), ['Mercado'])
        self.assertEqual(corpo['unassigned']['forecast_total'], '400.00')

    # Isolamento (AD-010) ---------------------------------------------------

    def test_parte_de_outro_usuario_responde_400_igual_a_inexistente(self):
        self.client.force_authenticate(user=self.b.usuario)
        self.salvar_plano(plano_50_30_20())
        parte_da_b = GestaoDoSalario.objects.get(user=self.b.usuario).partes.first()
        self.client.force_authenticate(user=self.a.usuario)

        for parte_id in (parte_da_b.pk, uuid.uuid4()):
            resposta = self.client.put(URL_MAPA, {'category': str(self.mercado.pk), 'part': str(parte_id)}, format='json')

            self.assertEqual(resposta.status_code, 400)
            self.assertEqual(resposta.data, {'part': ['Parte não encontrada.']})
        self.assertFalse(CategoriaNaParte.objects.exists())

    def test_categoria_de_outro_usuario_responde_400_igual_a_inexistente(self):
        da_b = categoria(self.b, 'Mercado B')

        for categoria_id in (da_b.pk, uuid.uuid4()):
            resposta = self.client.put(
                URL_MAPA, {'category': str(categoria_id), 'part': str(self.partes['Essenciais'].pk)}, format='json',
            )

            self.assertEqual(resposta.status_code, 400)
            self.assertEqual(resposta.data, {'category': ['Categoria não encontrada.']})
        self.assertFalse(CategoriaNaParte.objects.exists())


class ValorEsperadoTests(ApiPlanoDoMesTestCase):

    # PLANO-17 --------------------------------------------------------------

    def test_sem_salario_nem_historico_o_valor_esperado_vira_o_total(self):
        resposta = self.client.put(
            URL_PLANO_DO_MES, {'year': 2026, 'month': 12, 'expected_amount': '3500.00'}, format='json',
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual((resposta.data['year'], resposta.data['month']), (2026, 12))
        self.assertEqual(
            (resposta.data['total'], resposta.data['total_origin'], resposta.data['expected_amount']),
            ('3500.00', 'informado', '3500.00'),
        )
        self.assertEqual(self.parte_por_nome(resposta.data, 'Essenciais')['amount'], '1750.00')
        self.assertEqual(self.plano(year=2026, month=12)['total'], '3500.00')

    def test_valor_esperado_negativo_responde_400_no_campo(self):
        resposta = self.client.put(
            URL_PLANO_DO_MES, {'year': 2026, 'month': 11, 'expected_amount': '-1.00'}, format='json',
        )

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data, {'expected_amount': [VALOR_FORA]})

    # PLANO-25 --------------------------------------------------------------

    def test_gravar_mes_passado_ou_alem_do_seguinte_responde_400(self):
        for ano, mes in ((2026, 10), (2027, 1)):
            resposta = self.client.put(
                URL_PLANO_DO_MES, {'year': ano, 'month': mes, 'expected_amount': '3500.00'}, format='json',
            )

            self.assertEqual(resposta.status_code, 400)
            self.assertEqual(resposta.data['detail'], MES_NAO_PLANEJAVEL)
        self.assertFalse(PlanoDoMes.objects.exists())


class TravaTests(ApiPlanoDoMesTestCase):

    # PLANO-31 --------------------------------------------------------------

    def test_com_um_dos_recursos_travado_as_rotas_recebem_403(self):
        chamadas = (
            lambda: self.client.get(URL_PLANO_DO_MES),
            lambda: self.client.put(
                URL_PLANO_DO_MES, {'year': 2026, 'month': 11, 'expected_amount': '1.00'}, format='json',
            ),
            lambda: self.client.put(URL_MAPA, {'category': str(self.mercado.pk), 'part': None}, format='json'),
        )
        for recurso in ('gestao_do_salario', 'orcamentos'):
            with self.subTest(recurso=recurso):
                liberacao_de_testes(False)
                fechar(recurso)
                try:
                    for chamar in chamadas:
                        resposta = chamar()
                        self.assertEqual(resposta.status_code, 403)
                        self.assertEqual(resposta.data, bloqueado(recurso))
                finally:
                    TravaDePlano.objects.all().delete()
                    travas.invalidar()
        self.assertFalse(CategoriaNaParte.objects.exists())
        self.assertFalse(PlanoDoMes.objects.exists())
