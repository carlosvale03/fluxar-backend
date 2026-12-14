"""
Testes do Motor do Modelo Personalizado Inteligente ("Sob medida"):
- Cold-start com e sem respostas, e detecção automática de sinais existentes.
- Histórico real (cenários A/B/C/D), Glide Path, 3 ritmos e piso anti-burnout.
- Conta VOUCHER vinculada via extra_accounts + CategoriaNaParte.conta.
- Meta ativa sem cofrinho (SALARIO-05) e meta com cofrinho.
- Aplicação atômica (plano + contas extras + mapa de categorias + origem/ritmo).
- Isolamento multi-usuário (AD-010) e copy sem travessão.
"""
from datetime import date
from decimal import Decimal

from accounts.models import Account
from api.models import TravaDePlano
from core import travas
from goals.models import Goal
from salario.models import CategoriaNaParte, GestaoDoSalario, ORIGEM_SOB_MEDIDA, ParteDoPlano
from tests.permissoes.base import fechar, liberacao_de_testes
from transactions.models import Category, ClasseDeDespesa, RecurringTransaction, Transaction

from .base import SalarioTestCase, despesa, hoje_em, receita

URL_PREVIEW = '/api/salary/smart-plan/preview/'
URL_APPLY = '/api/salary/smart-plan/apply/'
URL_PLANO = '/api/salary/plan/'


def soma_percentuais(parts):
    return sum((Decimal(p['value']) for p in parts if p['rule_type'] == 'PERCENT'), Decimal('0.00'))


class SmartPlanColdStartTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)

    def test_usuario_sem_historico_pede_cold_start_mas_ja_detecta_metas_e_voucher(self):
        Account.objects.create(user=self.a.usuario, name='VA Alelo', type='VOUCHER', balance=Decimal('600.00'))
        Goal.objects.filter(pk=self.a.viagem.pk).update(target_date=date(2027, 5, 15))

        resp = self.client.post(URL_PREVIEW, {}, format='json')
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertEqual(data['source'], 'cold_start')
        self.assertTrue(data['needs_cold_start'])
        self.assertEqual(data['diagnosis']['active_goals_count'], 1)
        self.assertGreater(Decimal(data['diagnosis']['active_goals_monthly_needed']), Decimal('0.00'))
        self.assertEqual(soma_percentuais(data['parts']), Decimal('100.00'))
        self.assertGreaterEqual(len(data['parts']), 3)
        self.assertLessEqual(len(data['parts']), 5)
        # Copy sem travessão (alinhamento #116)
        for bullet in data['diagnosis']['bullets']:
            self.assertNotIn('—', bullet)
        for part in data['parts']:
            self.assertNotIn('—', part['reason'])

    def test_cold_start_cenarios_divida_variavel_e_investimento(self):
        # Cenário A: Dívidas
        r_div = self.client.post(URL_PREVIEW, {
            'monthly_income': '4000.00',
            'cold_start': {'priority': 'debt', 'income_stability': 'stable', 'fixed_weight': 'high'},
        }, format='json')
        self.assertEqual(r_div.status_code, 200, r_div.data)
        nomes_div = [p['name'] for p in r_div.data['parts']]
        self.assertIn('Quitar dívidas', nomes_div)
        self.assertIn('Fôlego inicial', nomes_div)
        self.assertEqual(soma_percentuais(r_div.data['parts']), Decimal('100.00'))
        pote_dia = next(p for p in r_div.data['parts'] if p['role'] == 'lifestyle')
        self.assertGreaterEqual(Decimal(pote_dia['value']), Decimal('6.00'))

        # Cenário B: Renda variável
        r_var = self.client.post(URL_PREVIEW, {
            'monthly_income': '5000.00',
            'cold_start': {'priority': 'emergency', 'income_stability': 'variable', 'fixed_weight': 'low'},
        }, format='json')
        self.assertEqual(r_var.status_code, 200, r_var.data)
        nomes_var = [p['name'] for p in r_var.data['parts']]
        self.assertIn('Colchão de renda', nomes_var)
        self.assertIn('Reserva de emergência', nomes_var)
        self.assertEqual(r_var.data['diagnosis']['emergency_reserve_target_months'], 6)
        self.assertEqual(soma_percentuais(r_var.data['parts']), Decimal('100.00'))

        # Cenário D: Reserva pronta + Investir
        Account.objects.create(user=self.a.usuario, name='XP', type='INVESTMENT', balance=Decimal('1000.00'))
        Account.objects.filter(pk=self.a.poupanca.pk).update(balance=Decimal('30000.00'))
        r_inv = self.client.post(URL_PREVIEW, {
            'monthly_income': '5000.00',
            'cold_start': {'priority': 'invest', 'income_stability': 'stable', 'fixed_weight': 'low'},
        }, format='json')
        self.assertEqual(r_inv.status_code, 200, r_inv.data)
        pote_inv = next(p for p in r_inv.data['parts'] if p['role'] == 'investments')
        self.assertEqual(pote_inv['destination_type'], 'ACCOUNT')
        self.assertEqual(pote_inv['destination_name'], 'XP')
        self.assertEqual(soma_percentuais(r_inv.data['parts']), Decimal('100.00'))


class SmartPlanHistoricoEAplicacaoTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.casa = Category.objects.get(user=self.a.usuario, name='Casa', type='EXPENSE', parent__isnull=True)
        self.comida = Category.objects.get(user=self.a.usuario, name='Comida', type='EXPENSE', parent__isnull=True)
        self.lazer = Category.objects.get(user=self.a.usuario, name='Lazer', type='EXPENSE', parent__isnull=True)
        # 3 meses fechados: ago, set, out de 2026 -> renda 5000, essenciais 3200 (64%), dispensáveis 1200 (24%)
        for m in (8, 9, 10):
            receita(self.a, '5000.00', date(2026, m, 5))
            despesa(self.a, '2400.00', date(2026, m, 10), self.casa, description=f'Aluguel {m}')
            despesa(self.a, '800.00', date(2026, m, 12), self.comida, description=f'Mercado {m}')
            despesa(self.a, '1200.00', date(2026, m, 18), self.lazer, description=f'Lazer {m}')

    def test_historico_glide_path_e_tres_ritmos_crescentes_em_poupanca(self):
        r_conf = self.client.post(URL_PREVIEW, {'pace': 'confortavel'}, format='json')
        r_eq = self.client.post(URL_PREVIEW, {'pace': 'equilibrado'}, format='json')
        r_acel = self.client.post(URL_PREVIEW, {'pace': 'acelerado'}, format='json')
        for r in (r_conf, r_eq, r_acel):
            self.assertEqual(r.status_code, 200, r.data)
            self.assertEqual(r.data['source'], 'history')
            self.assertFalse(r.data['needs_cold_start'])
            self.assertEqual(r.data['confidence'], 'high')
            self.assertEqual(soma_percentuais(r.data['parts']), Decimal('100.00'))

        # Glide path: não força 50% de essenciais para quem gasta 64%!
        ess_eq = next(p for p in r_eq.data['parts'] if p['role'] == 'essential')
        self.assertGreaterEqual(Decimal(ess_eq['value']), Decimal('60.00'))

        # Poupança cresce do Confortável para o Acelerado
        s_conf = r_conf.data['paces_summary']['confortavel']['savings_pct']
        s_eq = r_eq.data['paces_summary']['equilibrado']['savings_pct']
        s_acel = r_acel.data['paces_summary']['acelerado']['savings_pct']
        self.assertLessEqual(s_conf, s_eq)
        self.assertLessEqual(s_eq, s_acel)
        # No acelerado, corte de 24 -> 14 (> 30% em Dia a dia) gera pace_warning explícito
        self.assertIsNotNone(r_acel.data['pace_warning'])
        self.assertIsNone(r_eq.data['pace_warning'])

    def test_voucher_entra_como_conta_extra_e_mapeia_comida_no_apply(self):
        voucher = Account.objects.create(user=self.a.usuario, name='VR Flash', type='VOUCHER', balance=Decimal('800.00'))
        for m in (8, 9, 10):
            receita(self.a, '800.00', date(2026, m, 2), conta=voucher, description=f'Vale {m}')
            Transaction.objects.create(
                user=self.a.usuario, type='EXPENSE', status='COMPLETED', account=voucher,
                category=self.comida, description=f'Almoço {m}', amount=Decimal('700.00'), date=date(2026, m, 15),
            )

        resp = self.client.post(URL_APPLY, {'pace': 'equilibrado', 'year': 2026, 'month': 11}, format='json')
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data['plan']['plan_origin'], ORIGEM_SOB_MEDIDA)
        self.assertEqual(resp.data['plan']['pace'], 'equilibrado')
        self.assertGreater(resp.data['categories_mapped'], 0)
        self.assertIn('month_plan', resp.data)

        # Categoria Comida foi mapeada com a conta VOUCHER (AD-068)
        cat_comida = CategoriaNaParte.objects.get(gestao__user=self.a.usuario, categoria=self.comida)
        self.assertEqual(cat_comida.conta_id, voucher.pk)
        self.assertIn(str(voucher.pk), next(
            p['extra_accounts'] for p in resp.data['plan']['parts'] if p['id'] == str(cat_comida.parte_id)
        ))

    def test_meta_sem_cofrinho_nao_quebra_apply_e_avisa_no_motivo(self):
        # Remove meta padrão com cofrinho e cria uma meta sem cofrinho vinculado (SALARIO-05)
        self.a.viagem.delete()
        Goal.objects.create(
            user=self.a.usuario, name='Carro Novo', target_amount=Decimal('20000.00'), account=None,
        )
        prev = self.client.post(URL_PREVIEW, {'pace': 'equilibrado'}, format='json')
        self.assertEqual(prev.status_code, 200, prev.data)
        pote_meta = next(p for p in prev.data['parts'] if p['role'] == 'goals')
        self.assertEqual(pote_meta['name'], 'Carro Novo')
        self.assertIsNone(pote_meta['destination_type'])
        self.assertIn('cofrinho', pote_meta['reason'].lower())

        # Apply deve funcionar sem erro 400
        app = self.client.post(URL_APPLY, {'pace': 'equilibrado'}, format='json')
        self.assertEqual(app.status_code, 200, app.data)
        self.assertTrue(app.data['plan']['has_plan'])

    def test_multiplas_metas_com_primeira_conta_inativa_nao_falha_no_apply(self):
        # Reprodução do bug #122: metas_dest[0] com conta inativa e metas_dest[1] com cofrinho ativo
        conta_inativa = Account.objects.create(
            user=self.a.usuario, name='Cofrinho Inativo', type='PIGGY_BANK', is_active=False,
        )
        self.a.viagem.account = conta_inativa
        self.a.viagem.target_date = date(2027, 1, 10)
        self.a.viagem.save(update_fields=['account', 'target_date'])
        cofrinho_ativo = Account.objects.create(user=self.a.usuario, name='Cofrinho Ativo', type='PIGGY_BANK')
        Goal.objects.create(
            user=self.a.usuario, name='Intercâmbio', target_amount=Decimal('8000.00'),
            account=cofrinho_ativo, target_date=date(2027, 6, 10),
        )
        prev = self.client.post(URL_PREVIEW, {'pace': 'equilibrado'}, format='json')
        self.assertEqual(prev.status_code, 200, prev.data)
        pote_destinos = next(p for p in prev.data['parts'] if p['role'] == 'goals')
        self.assertIsNone(pote_destinos['destination_type'])
        self.assertIsNone(pote_destinos['account'])

        app = self.client.post(URL_APPLY, {'pace': 'equilibrado'}, format='json')
        self.assertEqual(app.status_code, 200, app.data)

    def test_smart_plan_apply_nao_vaza_month_plan_quando_orcamentos_travado(self):
        liberacao_de_testes(False)
        fechar('orcamentos')
        try:
            resp = self.client.post(URL_APPLY, {'pace': 'equilibrado', 'year': 2026, 'month': 11}, format='json')
        finally:
            TravaDePlano.objects.all().delete()
            travas.invalidar()
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn('plan', resp.data)
        self.assertNotIn('month_plan', resp.data)

    def test_recorrencias_ativas_separam_contas_fixas_de_dia_a_dia(self):
        RecurringTransaction.objects.create(
            user=self.a.usuario, description='Aluguel', amount=Decimal('1800.00'),
            type='EXPENSE', account=self.a.conta, category=self.casa,
            frequency='MONTHLY', start_date=date(2026, 1, 5), is_active=True,
        )
        prev = self.client.post(URL_PREVIEW, {'pace': 'equilibrado'}, format='json')
        self.assertEqual(prev.status_code, 200, prev.data)
        pote_ess = next(p for p in prev.data['parts'] if p['role'] == 'essential')
        self.assertEqual(pote_ess['name'], 'Contas fixas')

    def test_isolamento_multi_usuario_nao_vaza_dados_de_b(self):
        # Usuário B tem renda de 20k e reserva gigante; não pode afetar preview de A
        Account.objects.filter(pk=self.b.poupanca.pk).update(balance=Decimal('200000.00'))
        for m in (8, 9, 10):
            receita(self.b, '20000.00', date(2026, m, 5))
        prev = self.client.post(URL_PREVIEW, {}, format='json')
        self.assertEqual(prev.status_code, 200)
        self.assertEqual(prev.data['diagnosis']['monthly_income'], '5000.00')
        # Saldo real de A = 3 * (5000 - 4400) = 1800.00; os 200k de B não entram
        self.assertEqual(prev.data['diagnosis']['emergency_reserve_amount'], '1800.00')
