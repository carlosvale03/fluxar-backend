"""
Testes da revisão de planos, preços editáveis no admin, cota mensal de
importação, Partilha 50/30/20 no Essencial e win-back por e-mail (+16 dias).
"""
from datetime import date, timedelta
from decimal import Decimal
import io
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework import status

from accounts.models import Account, CreditCard
from api.auditoria import Acoes
from api.migrations import __name__ as _mig_pkg  # noqa: F401
from api.models import PrecoDePlano, SystemLog, TravaDePlano, TrialExtensaoToken, User
from api.winback import enviar_emails_winback_trial
from core import travas
from data_exchange.models import RegistroDeImportacao
from tests.importacao.base import MAPEAMENTO, arquivo_csv
from transactions.models import Category

from .base import PermissoesTestCase, criar_admin, criar_usuario, liberacao_de_testes


def aplicar_matriz_revisada():
    """Aplica as travas e preços da migration 0021 + 0022 no banco de teste."""
    from importlib import import_module

    m21 = import_module('api.migrations.0021_trial_e_travas_lancamento')
    m22 = import_module('api.migrations.0022_planos_precos_e_revisao_travas')

    for plano, recursos in m21.RECURSOS_POR_PLANO.items():
        for chave, liberado in recursos.items():
            TravaDePlano.objects.update_or_create(
                chave=chave, plano=plano, defaults={'liberado': liberado, 'limite': None},
            )
    for plano, limites in m21.LIMITES_POR_PLANO.items():
        for chave, limite in limites.items():
            TravaDePlano.objects.update_or_create(
                chave=chave, plano=plano, defaults={'liberado': None, 'limite': limite},
            )
    for plano, (mensal, anual) in m22.PRECOS_INICIAIS.items():
        PrecoDePlano.objects.update_or_create(
            plano=plano, defaults={'valor_mensal': mensal, 'valor_anual_mensal': anual},
        )
    for plano, recursos in m22.RECURSOS_ATUALIZADOS.items():
        for chave, liberado in recursos.items():
            TravaDePlano.objects.update_or_create(
                chave=chave, plano=plano, defaults={'liberado': liberado, 'limite': None},
            )
    for plano, limites in m22.LIMITES_ATUALIZADOS.items():
        for chave, limite in limites.items():
            TravaDePlano.objects.update_or_create(
                chave=chave, plano=plano, defaults={'liberado': None, 'limite': limite},
            )
    travas.invalidar()


class MatrizRevisadaTests(PermissoesTestCase):

    def setUp(self):
        super().setUp()
        liberacao_de_testes(False)
        aplicar_matriz_revisada()

    def test_parcelas_sem_limite_no_comum_e_no_essencial(self):
        for plano in ('COMMON', 'ESSENTIAL'):
            usuario = criar_usuario(f'parc_{plano.lower()}', plan=plano)
            cartao = CreditCard.objects.create(
                user=usuario, name='Card', limit=Decimal('5000.00'), closing_day=10, due_day=20,
            )
            categoria = Category.objects.filter(user=usuario, type='EXPENSE', is_active=True).first()
            self.client.force_authenticate(user=usuario)
            resposta = self.client.post('/api/transactions/credit-card-expense/', {
                'credit_card': cartao.id,
                'category': categoria.id,
                'amount': '1200.00',
                'date': date.today().isoformat(),
                'description': 'Compra 12x',
                'installments': 12,
            }, format='json')
            self.assertEqual(resposta.status_code, status.HTTP_201_CREATED, plano)

    def test_exportacao_xlsx_liberada_em_todos_pagos_e_pdf_no_premium_e_plus(self):
        comum = criar_usuario('exp_common', plan='COMMON')
        essencial = criar_usuario('exp_essential', plan='ESSENTIAL')
        premium = criar_usuario('exp_premium', plan='PREMIUM')
        plus = criar_usuario('exp_plus', plan='PREMIUM_PLUS')

        for usuario, esp_xlsx, esp_pdf in (
            (comum, 403, 403),
            (essencial, 200, 403),
            (premium, 200, 200),
            (plus, 200, 200),
        ):
            self.client.force_authenticate(user=usuario)
            r_xlsx = self.client.get('/api/export/transactions/xls/')
            r_pdf = self.client.get('/api/export/transactions/pdf/')
            self.assertEqual(r_xlsx.status_code, esp_xlsx, usuario.plan)
            self.assertEqual(r_pdf.status_code, esp_pdf, usuario.plan)

    def _csv(self, nome='extrato.csv'):
        return arquivo_csv([['Data', 'Descrição', 'Valor'], ['10/12/2026', 'Mercado', '-50,00']], nome=nome)

    def test_essencial_permite_duas_importacoes_por_mes_e_bloqueia_terceira(self):
        import json

        essencial = criar_usuario('imp_essential', plan='ESSENTIAL')
        conta = Account.objects.filter(user=essencial, is_active=True).first()
        self.client.force_authenticate(user=essencial)

        for rodada in range(2):
            r = self.client.post('/api/import/spreadsheet/', {
                'file': self._csv(f'extrato_{rodada}.csv'),
                'account_id': str(conta.id),
                'import_type': 'INCOME_EXPENSE',
                'mapping': json.dumps(MAPEAMENTO),
            })
            self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)

        self.assertEqual(RegistroDeImportacao.objects.filter(user=essencial).count(), 2)

        r3 = self.client.post('/api/import/spreadsheet/', {
            'file': self._csv('extrato_3.csv'),
            'account_id': str(conta.id),
            'import_type': 'INCOME_EXPENSE',
            'mapping': json.dumps(MAPEAMENTO),
        })
        self.assertEqual(r3.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(r3.data['code'], 'plan_limit_reached')
        self.assertEqual(r3.data['feature'], 'limite_importacoes_mes')
        self.assertEqual(r3.data['limit'], 2)

    def test_partilha_essencial_aceita_apenas_50_30_20(self):
        essencial = criar_usuario('sal_essential', plan='ESSENTIAL')
        conta = Account.objects.filter(user=essencial, is_active=True).first()
        self.client.force_authenticate(user=essencial)

        plano_50_30_20 = {
            'parts': [
                {'name': 'Essenciais', 'rule_type': 'PERCENT', 'value': '50.00', 'destination_type': 'SALARY_ACCOUNT'},
                {'name': 'Dispensáveis', 'rule_type': 'PERCENT', 'value': '30.00', 'destination_type': 'ACCOUNT', 'account': str(conta.id)},
                {'name': 'Guardar', 'rule_type': 'PERCENT', 'value': '20.00', 'destination_type': None},
            ]
        }
        r_ok = self.client.put('/api/salary/plan/', plano_50_30_20, format='json')
        self.assertEqual(r_ok.status_code, status.HTTP_200_OK)

        plano_custom = {
            'parts': [
                {'name': 'Essenciais', 'rule_type': 'PERCENT', 'value': '60.00', 'destination_type': 'SALARY_ACCOUNT'},
                {'name': 'Guardar', 'rule_type': 'PERCENT', 'value': '40.00', 'destination_type': None},
            ]
        }
        r_block = self.client.put('/api/salary/plan/', plano_custom, format='json')
        self.assertEqual(r_block.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(r_block.data['code'], 'plan_locked')
        self.assertEqual(r_block.data['feature'], 'partilha_completa')

        # Premium pode salvar plano personalizado
        premium = criar_usuario('sal_premium', plan='PREMIUM')
        self.client.force_authenticate(user=premium)
        r_prem = self.client.put('/api/salary/plan/', plano_custom, format='json')
        self.assertEqual(r_prem.status_code, status.HTTP_200_OK)

    def test_essencial_bloqueado_no_plano_sob_medida_e_insights_apply(self):
        essencial = criar_usuario('smart_essential', plan='ESSENTIAL')
        self.client.force_authenticate(user=essencial)

        for url, corpo in (
            ('/api/salary/smart-plan/preview/', {}),
            ('/api/salary/smart-plan/apply/', {'pace': 'equilibrado'}),
            ('/api/salary/insights/apply/', {'insight_id': 'x'}),
        ):
            r = self.client.post(url, corpo, format='json')
            self.assertEqual(r.status_code, status.HTTP_403_FORBIDDEN, url)
            self.assertEqual(r.data['code'], 'plan_locked', url)
            self.assertEqual(r.data['feature'], 'partilha_completa', url)

        # Mesmo enviando as partes 50/30/20, plan_origin SMART ou CUSTOM exige partilha_completa
        r_smart_origin = self.client.put('/api/salary/plan/', {
            'plan_origin': 'SMART',
            'parts': [
                {'name': 'Essenciais', 'rule_type': 'PERCENT', 'value': '50.00', 'destination_type': 'SALARY_ACCOUNT'},
                {'name': 'Dispensáveis', 'rule_type': 'PERCENT', 'value': '30.00', 'destination_type': None},
                {'name': 'Guardar', 'rule_type': 'PERCENT', 'value': '20.00', 'destination_type': None},
            ],
        }, format='json')
        self.assertEqual(r_smart_origin.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(r_smart_origin.data['feature'], 'partilha_completa')


class PrecosDePlanoAdminTests(PermissoesTestCase):

    def setUp(self):
        super().setUp()
        aplicar_matriz_revisada()
        self.admin = criar_admin()
        self.comum = criar_usuario('comum_precos')

    def test_apenas_admin_pode_alterar_precos(self):
        payload = {'plan': 'ESSENTIAL', 'monthly_price': '10.90', 'annual_monthly_price': '8.90'}
        # Anônimo -> 401
        self.assertEqual(self.client.patch('/api/admin/plans/', payload, format='json').status_code, 401)
        # Usuário comum -> 403
        self.client.force_authenticate(user=self.comum)
        self.assertEqual(self.client.patch('/api/admin/plans/', payload, format='json').status_code, 403)
        # Admin -> 200
        self.client.force_authenticate(user=self.admin)
        resposta = self.client.patch('/api/admin/plans/', payload, format='json')
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.data['prices']['ESSENTIAL'], {
            'monthly_price': '10.90',
            'annual_monthly_price': '8.90',
            'annual_total': '106.80',
        })

        # Reflete imediatamente em GET /api/plans/ para usuários comuns
        self.client.force_authenticate(user=self.comum)
        publico = self.client.get('/api/plans/')
        self.assertEqual(publico.status_code, 200)
        self.assertEqual(publico.data['prices']['ESSENTIAL']['monthly_price'], '10.90')
        self.assertEqual(publico.data['prices']['ESSENTIAL']['annual_total'], '106.80')

        # Log de auditoria gravado com valores antes e depois
        log = SystemLog.objects.get(action=Acoes.UPDATE_PLAN_PRICE)
        self.assertEqual(log.antes, 'R$ 9.90/mês (anual R$ 7.90/mês)')
        self.assertEqual(log.depois, 'R$ 10.90/mês (anual R$ 8.90/mês)')

    def test_validacoes_de_preco_no_admin(self):
        self.client.force_authenticate(user=self.admin)
        casos = [
            {'plan': 'COMMON', 'monthly_price': '5.00', 'annual_monthly_price': '0.00'},
            {'plan': 'ESSENTIAL', 'monthly_price': '-1.00', 'annual_monthly_price': '0.00'},
            {'plan': 'ESSENTIAL', 'monthly_price': '9.90', 'annual_monthly_price': '12.00'},
            {'plan': 'ESSENTIAL', 'monthly_price': '9.90', 'annual_monthly_price': '7.90', 'enabled': True},
        ]
        for corpo in casos:
            with self.subTest(corpo=corpo):
                self.assertEqual(self.client.patch('/api/admin/plans/', corpo, format='json').status_code, 400)


class WinBackTrialEmailTests(PermissoesTestCase):

    def setUp(self):
        super().setUp()
        liberacao_de_testes(False)
        aplicar_matriz_revisada()

    @mock.patch('api.winback.send_trial_winback_email', return_value=True)
    def test_rotina_winback_envia_email_uma_unica_vez_para_elegiveis(self, enviar):
        agora = timezone.now()
        elegivel = criar_usuario(
            'elegivel', plan='COMMON', trial_ends_at=agora - timedelta(days=2),
        )
        nao_venceu = criar_usuario(
            'ativo', plan='COMMON', trial_ends_at=agora + timedelta(days=5),
        )
        pago = criar_usuario(
            'pagante', plan='ESSENTIAL', trial_ends_at=agora - timedelta(days=2),
        )
        ja_usou = criar_usuario(
            'jausou', plan='COMMON',
            trial_ends_at=agora - timedelta(days=3),
            trial_extensao_usada_em=agora - timedelta(days=20),
        )

        enviados, falhas = enviar_emails_winback_trial(agora=agora)
        self.assertEqual((enviados, falhas), (1, 0))
        self.assertEqual(enviar.call_count, 1)
        self.assertEqual(enviar.call_args.args[0].pk, elegivel.pk)

        elegivel.refresh_from_db()
        self.assertIsNotNone(elegivel.trial_winback_email_enviado_em)
        self.assertEqual(TrialExtensaoToken.objects.filter(user=elegivel).count(), 1)
        self.assertFalse(TrialExtensaoToken.objects.filter(user__in=[nao_venceu, pago, ja_usou]).exists())

        # Segunda execução não reenvia
        enviados2, falhas2 = enviar_emails_winback_trial(agora=agora + timedelta(days=1))
        self.assertEqual((enviados2, falhas2), (0, 0))

    def test_get_valida_sem_consumir_e_post_ativa_16_dias_uma_unica_vez(self):
        agora = timezone.now()
        usuario = criar_usuario(
            'resgate', plan='COMMON', trial_ends_at=agora - timedelta(days=2),
        )
        token = TrialExtensaoToken.objects.create(user=usuario, expires_at=agora + timedelta(days=7))

        # GET apenas valida sem consumir nem estender
        r_get = self.client.get(f'/api/plans/estender-trial/?token={token.token}')
        self.assertEqual(r_get.status_code, 200)
        self.assertEqual(r_get.data, {'valid': True, 'days': 16})
        token.refresh_from_db()
        self.assertFalse(token.used)

        # POST ativa +16 dias e devolve acesso Premium
        r_post = self.client.post('/api/plans/estender-trial/', {'token': str(token.token)}, format='json')
        self.assertEqual(r_post.status_code, 200)
        self.assertIs(r_post.data['activated'], True)
        self.assertEqual(r_post.data['days'], 16)

        usuario.refresh_from_db()
        token.refresh_from_db()
        self.assertTrue(token.used)
        self.assertIsNotNone(usuario.trial_extensao_usada_em)
        self.assertTrue(usuario.trial_ativo)
        self.assertGreaterEqual(travas.acesso(usuario).trial_days_left, 15)
        self.assertTrue(SystemLog.objects.filter(action=Acoes.EXTEND_TRIAL, usuario_ref=usuario.pk).exists())

        # Reuso do mesmo link é bloqueado
        self.assertEqual(self.client.get(f'/api/plans/estender-trial/?token={token.token}').status_code, 400)
        self.assertEqual(
            self.client.post('/api/plans/estender-trial/', {'token': str(token.token)}, format='json').status_code,
            400,
        )
