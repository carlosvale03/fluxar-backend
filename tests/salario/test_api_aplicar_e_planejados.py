"""
API do ajuste do previsto, da aplicação nas Rotas e dos gastos planejados
(PLANO-24, PLANO-26, PLANO-28, PLANO-30, PLANO-31, PLANO-35 a PLANO-37 e os
Edge Cases de meses e de isolamento).

Hoje é 15/11/2026: novembro e dezembro se planejam.
"""
import uuid
from datetime import date
from decimal import Decimal

from api.models import TravaDePlano
from budgets.models import Budget
from core import travas
from salario import planejamento
from salario.models import GastoPlanejado, GestaoDoSalario, ParteDoPlano, PlanoDoMes, PrevistoAjustado
from tests.permissoes.base import fechar, liberacao_de_testes
from transactions.models import ClasseDeDespesa

from .base import SalarioTestCase, categoria, distribuir, hoje_em, media_de, plano_50_30_20, receita

URL_PREVISTO = '/api/salary/month-plan/forecast/'
URL_APLICAR = '/api/salary/month-plan/apply/'
URL_PLANEJADOS = '/api/salary/month-plan/planned/'
URL_PLANO_DO_MES = '/api/salary/month-plan/'
MES_NAO_PLANEJAVEL = 'Só o mês atual e o seguinte podem ser planejados.'
VALOR_FORA = 'Informe um valor entre zero e R$ 9.999.999.999,99.'
VALOR_NAO_POSITIVO = 'O valor deve ser maior que zero.'


def url_do_planejado(pk):
    return f'{URL_PLANEJADOS}{pk}/'


def bloqueado(recurso):
    return {'detail': 'Este recurso não está disponível no seu plano.', 'code': 'plan_locked', 'feature': recurso}


class ApiEscritaTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.mercado = categoria(self.a, 'Mercado', classe=essencial)
        self.presentes = categoria(self.a, 'Presentes')
        media_de(self.a, self.mercado, '400.00')
        self.salvar_plano(plano_50_30_20())
        receita(self.a, '4000.00', date(2026, 11, 5))
        # As categorias nas partes sugeridas, gravadas (AD-061)
        distribuir(self.a.usuario)

    def plano(self, ano=2026, mes=11):
        return self.client.get(URL_PLANO_DO_MES, {'year': ano, 'month': mes}).data

    @staticmethod
    def previsto(corpo, nome):
        grupos = corpo['parts'] + [corpo['unassigned']]
        for grupo in grupos:
            for linha in grupo['categories']:
                if linha['category_name'] == nome:
                    return linha['forecast']
        return None

    def rota(self, cat, mes=11, ano=2026):
        return Budget.objects.filter(user=self.a.usuario, category=cat, month=mes, year=ano).first()

    def aplicar(self, ano=2026, mes=11):
        return self.client.post(URL_APLICAR, {'year': ano, 'month': mes}, format='json')

    def planejar(self, **corpo):
        dados = {'year': 2026, 'month': 11, 'description': 'Presente da mãe',
                 'category': str(self.presentes.pk), 'value': '100.00'}
        dados.update(corpo)
        return self.client.post(URL_PLANEJADOS, {k: v for k, v in dados.items() if v is not None}, format='json')


class AplicarTests(ApiEscritaTestCase):

    # PLANO-26 --------------------------------------------------------------

    def test_aplicar_responde_com_o_plano_aplicado_e_cria_as_rotas(self):
        resposta = self.aplicar()

        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.data['applied'])
        self.assertIsNotNone(resposta.data['applied_at'])
        self.assertEqual(self.previsto(resposta.data, 'Mercado'), '400.00')
        self.assertEqual(self.rota(self.mercado).amount_limit, Decimal('400.00'))

    # PLANO-28 --------------------------------------------------------------

    def test_aplicar_duas_vezes_responde_igual_sem_rota_repetida(self):
        primeira = self.aplicar()

        segunda = self.aplicar()

        self.assertEqual(segunda.status_code, 200)
        self.assertEqual(segunda.data, primeira.data)
        rotas = Budget.objects.filter(user=self.a.usuario, category=self.mercado, month=11, year=2026)
        self.assertEqual([r.amount_limit for r in rotas], [Decimal('400.00')])

    def test_sem_plano_de_divisao_responde_400(self):
        self.client.force_authenticate(user=self.b.usuario)

        resposta = self.aplicar()

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['detail'], 'Salve um plano de divisão para planejar as partes.')
        self.assertFalse(Budget.objects.filter(user=self.b.usuario).exists())


class PrevistoTests(ApiEscritaTestCase):

    # PLANO-24 --------------------------------------------------------------

    def test_ajuste_no_rascunho_vale_so_no_mes_e_dezembro_continua_com_a_media(self):
        resposta = self.client.put(
            URL_PREVISTO, {'year': 2026, 'month': 11, 'category': str(self.mercado.pk), 'value': '450.00'},
            format='json',
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(self.previsto(resposta.data, 'Mercado'), '450.00')
        self.assertEqual(self.previsto(self.plano(2026, 12), 'Mercado'), '400.00')
        self.assertIsNone(self.rota(self.mercado))

    def test_ajuste_no_aplicado_grava_a_rota(self):
        self.aplicar()

        resposta = self.client.put(
            URL_PREVISTO, {'year': 2026, 'month': 11, 'category': str(self.mercado.pk), 'value': '300.00'},
            format='json',
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(self.rota(self.mercado).amount_limit, Decimal('300.00'))
        self.assertEqual(self.previsto(resposta.data, 'Mercado'), '300.00')

    def test_valor_fora_do_intervalo_responde_400_no_campo(self):
        for valor in ('-1.00', '10000000000.00'):
            resposta = self.client.put(
                URL_PREVISTO, {'year': 2026, 'month': 11, 'category': str(self.mercado.pk), 'value': valor},
                format='json',
            )

            self.assertEqual(resposta.status_code, 400)
            self.assertEqual(resposta.data, {'value': [VALOR_FORA]})
        self.assertFalse(PrevistoAjustado.objects.exists())

    def test_categoria_de_outro_usuario_responde_400_igual_a_inexistente(self):
        da_b = categoria(self.b, 'Mercado B')

        for categoria_id in (da_b.pk, uuid.uuid4()):
            resposta = self.client.put(
                URL_PREVISTO, {'year': 2026, 'month': 11, 'category': str(categoria_id), 'value': '10.00'},
                format='json',
            )

            self.assertEqual(resposta.status_code, 400)
            self.assertEqual(resposta.data, {'category': ['Categoria não encontrada.']})
        self.assertFalse(PrevistoAjustado.objects.exists())


class PlanejadosTests(ApiEscritaTestCase):

    # PLANO-35 --------------------------------------------------------------

    def test_incluir_soma_no_previsto_so_no_mes(self):
        resposta = self.planejar()

        self.assertEqual(resposta.status_code, 201)
        self.assertEqual(self.previsto(resposta.data, 'Presentes'), '100.00')
        linha = next(c for c in resposta.data['unassigned']['categories'] if c['category_name'] == 'Presentes')
        gasto = GastoPlanejado.objects.get()
        self.assertEqual(linha['planned'], [{'id': str(gasto.pk), 'description': 'Presente da mãe', 'amount': '100.00'}])
        self.assertIsNone(self.previsto(self.plano(2026, 12), 'Presentes'))

    # PLANO-36 --------------------------------------------------------------

    def test_sem_descricao_sem_categoria_ou_valor_zero_responde_400_no_campo(self):
        casos = (
            ({'description': None}, 'description', 'Este campo é obrigatório.'),
            ({'description': '  '}, 'description', 'Este campo é obrigatório.'),
            ({'category': None}, 'category', 'Este campo é obrigatório.'),
            ({'value': '0.00'}, 'value', VALOR_NAO_POSITIVO),
            ({'value': '-5.00'}, 'value', VALOR_NAO_POSITIVO),
        )
        for corpo, campo, mensagem in casos:
            with self.subTest(campo=campo, corpo=corpo):
                resposta = self.planejar(**corpo)

                self.assertEqual(resposta.status_code, 400)
                self.assertEqual(resposta.data, {campo: [mensagem]})
        self.assertFalse(GastoPlanejado.objects.exists())

    # PLANO-37 --------------------------------------------------------------

    def test_excluir_tira_do_previsto(self):
        self.planejar()
        gasto = GastoPlanejado.objects.get()

        resposta = self.client.delete(url_do_planejado(gasto.pk))

        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(GastoPlanejado.objects.exists())
        self.assertIsNone(self.previsto(resposta.data, 'Presentes'))

    def test_excluir_no_aplicado_atualiza_a_rota_e_exclui_a_que_vai_a_zero(self):
        # Só a categoria num pote vira Rota (AD-066)
        planejamento.mover(self.a.usuario, self.presentes, ParteDoPlano.objects.get(nome='Dispensáveis'))
        self.planejar()
        self.aplicar()
        self.assertEqual(self.rota(self.presentes).amount_limit, Decimal('100.00'))
        gasto = GastoPlanejado.objects.get()

        resposta = self.client.delete(url_do_planejado(gasto.pk))

        self.assertEqual(resposta.status_code, 200)
        self.assertIsNone(self.rota(self.presentes))
        self.assertEqual(self.rota(self.mercado).amount_limit, Decimal('400.00'))

    def test_excluir_planejado_de_outro_usuario_responde_404(self):
        self.client.force_authenticate(user=self.b.usuario)
        self.salvar_plano(plano_50_30_20())
        presentes_b = categoria(self.b, 'Presentes B')
        self.planejar(category=str(presentes_b.pk))
        gasto_da_b = GastoPlanejado.objects.get()
        self.client.force_authenticate(user=self.a.usuario)

        for pk in (gasto_da_b.pk, uuid.uuid4()):
            self.assertEqual(self.client.delete(url_do_planejado(pk)).status_code, 404)
        self.assertTrue(GastoPlanejado.objects.filter(pk=gasto_da_b.pk).exists())


class MesesTests(ApiEscritaTestCase):

    # PLANO-25 e Edge Case dos meses -----------------------------------------

    def test_escrita_em_mes_passado_responde_400(self):
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        outubro = PlanoDoMes.objects.create(gestao=gestao, ano=2026, mes=10)
        antigo = GastoPlanejado.objects.create(
            plano=outubro, descricao='Antigo', categoria=self.presentes, valor=Decimal('50.00'),
        )
        chamadas = (
            lambda: self.client.put(
                URL_PREVISTO, {'year': 2026, 'month': 10, 'category': str(self.mercado.pk), 'value': '10.00'},
                format='json',
            ),
            lambda: self.aplicar(2026, 10),
            lambda: self.planejar(month=10),
            lambda: self.client.delete(url_do_planejado(antigo.pk)),
        )
        for chamar in chamadas:
            resposta = chamar()
            self.assertEqual(resposta.status_code, 400)
            self.assertEqual(resposta.data['detail'], MES_NAO_PLANEJAVEL)
        outubro.refresh_from_db()
        self.assertIsNone(outubro.aplicado_em)
        self.assertEqual(list(GastoPlanejado.objects.all()), [antigo])
        self.assertFalse(PrevistoAjustado.objects.exists())
        self.assertFalse(Budget.objects.filter(user=self.a.usuario).exists())


class TravaTests(ApiEscritaTestCase):

    # PLANO-31 --------------------------------------------------------------

    def test_com_um_dos_recursos_travado_as_rotas_recebem_403(self):
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        novembro = PlanoDoMes.objects.create(gestao=gestao, ano=2026, mes=11)
        gasto = GastoPlanejado.objects.create(
            plano=novembro, descricao='Presente', categoria=self.presentes, valor=Decimal('50.00'),
        )
        chamadas = (
            lambda: self.client.put(
                URL_PREVISTO, {'year': 2026, 'month': 11, 'category': str(self.mercado.pk), 'value': '10.00'},
                format='json',
            ),
            lambda: self.aplicar(),
            lambda: self.planejar(),
            lambda: self.client.delete(url_do_planejado(gasto.pk)),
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
        self.assertEqual(list(GastoPlanejado.objects.all()), [gasto])
        self.assertFalse(Budget.objects.filter(user=self.a.usuario).exists())
        self.assertFalse(PrevistoAjustado.objects.exists())
