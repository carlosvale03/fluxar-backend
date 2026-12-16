"""
Testes do Motor de Aprendizado Contínuo (Insights de 1 clique) e Aderência por Pote:
- Aderência no GET /salary/month-plan/ (aligned, tight, slack).
- ?include=undoable_divisions,insights combinável e validação de desconhecidos.
- Os 6 gatilhos: income_drop, rebalance_pair, persistent_overshoot, goal_milestone
  (meta concluída, reserva atingida, nova meta sem pote), chronic_surplus e income_raise.
- Histerese de 2 meses (1 mês atípico não dispara).
- Cooldown de 60 dias no dismiss e reabertura antecipada com agravamento >= +50%.
- Preservação de IDs de ParteDoPlano e CategoriaNaParte no apply + isolamento AD-010.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from accounts.models import Account
from goals.models import Goal
from salario.models import CategoriaNaParte, ParteDoPlano, SugestaoDispensada
from transactions.models import Category

from .base import SalarioTestCase, despesa, distribuir, hoje_em, parte, plano_50_30_20, receita

URL_PLANO_DO_MES = '/api/salary/month-plan/'
URL_INSIGHTS = '/api/salary/insights/'
URL_INSIGHTS_APPLY = '/api/salary/insights/apply/'
URL_INSIGHTS_DISMISS = '/api/salary/insights/dismiss/'


class AderenciaEIncludeTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.casa = Category.objects.get(user=self.a.usuario, name='Casa', type='EXPENSE', parent__isnull=True)
        self.lazer = Category.objects.get(user=self.a.usuario, name='Lazer', type='EXPENSE', parent__isnull=True)
        self.salvar_plano(plano_50_30_20(guardar_na=self.a.viagem))
        distribuir(self.a.usuario)
        receita(self.a, '4000.00', date(2026, 11, 5))
        # Essenciais tem R$ 2000; média real 2500 -> tight
        # Dispensáveis tem R$ 1200; média real 500 -> slack
        for m in (8, 9, 10):
            despesa(self.a, '2500.00', date(2026, m, 10), self.casa, description=f'Casa {m}')
            despesa(self.a, '500.00', date(2026, m, 12), self.lazer, description=f'Lazer {m}')

    def test_aderencia_por_pote_e_include_combinavel_no_month_plan(self):
        resp = self.client.get(URL_PLANO_DO_MES, {
            'year': 2026, 'month': 11, 'include': 'undoable_divisions,insights',
        })
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn('undoable_divisions', resp.data)
        self.assertIn('insights', resp.data)
        por_nome = {p['name']: p for p in resp.data['parts']}
        self.assertEqual(por_nome['Essenciais']['adherence_status'], 'tight')
        self.assertEqual(por_nome['Essenciais']['historical_average'], '2500.00')
        self.assertEqual(por_nome['Essenciais']['adherence_delta'], '-500.00')
        self.assertEqual(por_nome['Dispensáveis']['adherence_status'], 'slack')
        self.assertEqual(por_nome['Dispensáveis']['adherence_delta'], '700.00')
        self.assertIsNone(por_nome['Guardar']['adherence_status'])

        # Valor desconhecido no include responde 400
        err = self.client.get(URL_PLANO_DO_MES, {'year': 2026, 'month': 11, 'include': 'invalido'})
        self.assertEqual(err.status_code, 400)


class InsightsGatilhosECooldownTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 8)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.casa = Category.objects.get(user=self.a.usuario, name='Casa', type='EXPENSE', parent__isnull=True)
        self.lazer = Category.objects.get(user=self.a.usuario, name='Lazer', type='EXPENSE', parent__isnull=True)
        self.salvar_plano(plano_50_30_20(guardar_na=self.a.viagem))
        distribuir(self.a.usuario)

    def test_histerese_1_mes_atipico_nao_dispara_rebalance(self):
        # Só outubro estourou; setembro ficou dentro do plano
        receita(self.a, '4000.00', date(2026, 9, 5))
        despesa(self.a, '1950.00', date(2026, 9, 10), self.casa)
        despesa(self.a, '1150.00', date(2026, 9, 12), self.lazer)

        receita(self.a, '4000.00', date(2026, 10, 5))
        despesa(self.a, '2600.00', date(2026, 10, 10), self.casa)
        despesa(self.a, '400.00', date(2026, 10, 12), self.lazer)

        resp = self.client.get(URL_INSIGHTS)
        self.assertEqual(resp.status_code, 200)
        tipos = [i['type'] for i in resp.data['items']]
        self.assertNotIn('rebalance_pair', tipos)
        self.assertNotIn('persistent_overshoot', tipos)
        self.assertTrue(resp.data['fresh_start_hint'])  # dia 8 <= 10

    def test_rebalance_pair_apply_preserva_ids_e_mapa_de_categorias(self):
        # 2 meses seguidos: Essenciais (alvo 2000) gasta 2400 (+400), Dispensáveis (alvo 1200) gasta 800 (-400)
        for m in (9, 10):
            receita(self.a, '4000.00', date(2026, m, 5))
            despesa(self.a, '2400.00', date(2026, m, 10), self.casa)
            despesa(self.a, '800.00', date(2026, m, 12), self.lazer)

        antes_ids = list(ParteDoPlano.objects.filter(gestao__user=self.a.usuario).values_list('pk', flat=True))
        antes_mapa = dict(CategoriaNaParte.objects.filter(gestao__user=self.a.usuario).values_list('categoria_id', 'parte_id'))

        resp = self.client.get(URL_INSIGHTS)
        self.assertEqual(resp.status_code, 200)
        top = resp.data['top_insight']
        self.assertIsNotNone(top)
        self.assertEqual(top['type'], 'rebalance_pair')
        self.assertFalse(top['supports_scope'])
        self.assertNotIn('—', top['description'])

        app = self.client.post(
            URL_INSIGHTS_APPLY,
            {'insight_id': top['id'], 'scope': 'plan_and_current_month', 'year': 2026, 'month': 11},
            format='json',
        )
        self.assertEqual(app.status_code, 200, app.data)
        self.assertTrue(app.data['applied'])
        self.assertIn('month_plan', app.data)

        # Percentuais ajustados de 50/30 -> 60/20 mantendo 100% e preservando IDs e CategoriaNaParte!
        por_nome = {p['name']: p['value'] for p in app.data['plan']['parts']}
        self.assertEqual(por_nome['Essenciais'], '60.00')
        self.assertEqual(por_nome['Dispensáveis'], '20.00')
        self.assertEqual(por_nome['Guardar'], '20.00')
        self.assertEqual(
            list(ParteDoPlano.objects.filter(gestao__user=self.a.usuario).values_list('pk', flat=True)),
            antes_ids,
        )
        self.assertEqual(
            dict(CategoriaNaParte.objects.filter(gestao__user=self.a.usuario).values_list('categoria_id', 'parte_id')),
            antes_mapa,
        )

    def test_cooldown_60_dias_e_reabertura_com_agravamento_50_porcento(self):
        # Estouro de 400 (20%) em Essenciais sem sobra em Dispensáveis -> persistent_overshoot
        for m in (9, 10):
            receita(self.a, '4000.00', date(2026, m, 5))
            despesa(self.a, '2400.00', date(2026, m, 10), self.casa)
            despesa(self.a, '1150.00', date(2026, m, 12), self.lazer)

        r1 = self.client.get(URL_INSIGHTS)
        top = r1.data['top_insight']
        self.assertEqual(top['type'], 'persistent_overshoot')

        # Dismiss silencia o insight
        dis = self.client.post(URL_INSIGHTS_DISMISS, {'insight_id': top['id']}, format='json')
        self.assertEqual(dis.status_code, 200)
        self.assertEqual(dis.data['cooldown_days'], 60)
        self.assertIsNone(dis.data['insights']['top_insight'])

        # Se o desvio agravar >= +50% (de 400 para 650), reabre antes dos 60 dias!
        for m in (9, 10):
            despesa(self.a, '250.00', date(2026, m, 20), self.casa, description=f'Extra {m}')
        r2 = self.client.get(URL_INSIGHTS)
        self.assertIsNotNone(r2.data['top_insight'])
        self.assertEqual(r2.data['top_insight']['id'], top['id'])

        # Se a dispensa já passou de 60 dias, também reabre normalmente
        self.client.post(URL_INSIGHTS_DISMISS, {'insight_id': top['id']}, format='json')
        SugestaoDispensada.objects.filter(gestao__user=self.a.usuario).update(
            dispensada_em=timezone.now() - timedelta(days=61),
        )
        r3 = self.client.get(URL_INSIGHTS)
        self.assertIsNotNone(r3.data['top_insight'])

    def test_chronic_surplus_income_drop_e_income_raise(self):
        # Sobra crônica em Dispensáveis (gasta 400 vs alvo 1200) sem estouro em Essenciais
        for m in (9, 10):
            receita(self.a, '4000.00', date(2026, m, 5))
            despesa(self.a, '1950.00', date(2026, m, 10), self.casa)
            despesa(self.a, '400.00', date(2026, m, 12), self.lazer)
        r_surp = self.client.get(URL_INSIGHTS)
        self.assertEqual(r_surp.data['top_insight']['type'], 'chronic_surplus')

        # Queda estrutural de renda: jul/ago 6000 -> set/out 4000 (-33%) -> P1 income_drop
        for m in (7, 8):
            receita(self.a, '6000.00', date(2026, m, 5))
        r_drop = self.client.get(URL_INSIGHTS)
        self.assertEqual(r_drop.data['top_insight']['type'], 'income_drop')
        app_drop = self.client.post(URL_INSIGHTS_APPLY, {'insight_id': r_drop.data['top_insight']['id']}, format='json')
        self.assertEqual(app_drop.status_code, 200, app_drop.data)

    def test_income_raise_save_more_tomorrow(self):
        # Alta estrutural de renda: jul/ago 4000 -> set/out 5600 (+40%)
        for m in (7, 8):
            receita(self.a, '4000.00', date(2026, m, 5))
        for m in (9, 10):
            receita(self.a, '5600.00', date(2026, m, 5))
            despesa(self.a, '2700.00', date(2026, m, 10), self.casa)
            despesa(self.a, '1600.00', date(2026, m, 12), self.lazer)
        r_up = self.client.get(URL_INSIGHTS)
        self.assertEqual(r_up.data['top_insight']['type'], 'income_raise')
        app = self.client.post(URL_INSIGHTS_APPLY, {'insight_id': r_up.data['top_insight']['id']}, format='json')
        self.assertEqual(app.status_code, 200, app.data)
        por_nome = {p['name']: Decimal(p['value']) for p in app.data['plan']['parts']}
        self.assertGreater(por_nome['Guardar'], Decimal('20.00'))

    def test_goal_milestone_meta_concluida_e_nova_meta_criando_pote(self):
        # 1. Meta concluída -> sugere redirecionar para Investimentos com before/after_destination
        Account.objects.create(user=self.a.usuario, name='Corretora', type='INVESTMENT')
        Goal.objects.filter(pk=self.a.viagem.pk).update(current_amount=Decimal('6000.00'))
        r1 = self.client.get(URL_INSIGHTS)
        self.assertEqual(r1.data['top_insight']['type'], 'goal_milestone')
        prev1 = r1.data['top_insight']['preview'][0]
        self.assertEqual(prev1['before_destination'], 'Viagem A')
        self.assertEqual(prev1['after_destination'], 'Corretora')
        app1 = self.client.post(URL_INSIGHTS_APPLY, {'insight_id': r1.data['top_insight']['id']}, format='json')
        self.assertEqual(app1.status_code, 200, app1.data)

        # 2. Nova meta com cofrinho sem pote -> cria novo pote (part_id: None)
        cofrinho2 = Account.objects.create(user=self.a.usuario, name='Cofrinho Casa', type='PIGGY_BANK')
        Goal.objects.create(
            user=self.a.usuario, name='Casa Própria', target_amount=Decimal('10000.00'),
            account=cofrinho2, target_date=date(2027, 11, 1),
        )
        r2 = self.client.get(URL_INSIGHTS)
        self.assertEqual(r2.data['top_insight']['type'], 'goal_milestone')
        novo_item = next(p for p in r2.data['top_insight']['preview'] if p['part_id'] is None)
        self.assertEqual(novo_item['name'], 'Casa Própria')
        self.assertEqual(novo_item['after_destination'], 'Casa Própria')
        app2 = self.client.post(URL_INSIGHTS_APPLY, {'insight_id': r2.data['top_insight']['id']}, format='json')
        self.assertEqual(app2.status_code, 200, app2.data)
        self.assertIn('Casa Própria', [p['name'] for p in app2.data['plan']['parts']])

    def test_goal_milestone_reserva_atingida_sugere_redirecionar(self):
        self.salvar_plano([
            parte('Essenciais', 'PERCENT', '60.00', 'SALARY_ACCOUNT', reference='ESSENCIAL'),
            parte('Reserva de emergência', 'PERCENT', '20.00', 'ACCOUNT', account=self.a.poupanca),
            parte('Dia a dia', 'PERCENT', '20.00', 'SALARY_ACCOUNT', reference='DISPENSAVEL'),
        ])
        distribuir(self.a.usuario)
        for m in (8, 9, 10):
            receita(self.a, '4000.00', date(2026, m, 5))
            despesa(self.a, '2000.00', date(2026, m, 10), self.casa)
        # Custo de vida = 2000; poupança com 10000 -> 5 meses >= 3 meses
        Account.objects.filter(pk=self.a.poupanca.pk).update(balance=Decimal('10000.00'))
        Account.objects.create(user=self.a.usuario, name='XP Invest', type='INVESTMENT')
        resp = self.client.get(URL_INSIGHTS)
        self.assertEqual(resp.status_code, 200)
        marcos = [i for i in resp.data['items'] if i['id'].startswith('goal_milestone:reserve:')]
        self.assertEqual(len(marcos), 1)
        app = self.client.post(URL_INSIGHTS_APPLY, {'insight_id': marcos[0]['id']}, format='json')
        self.assertEqual(app.status_code, 200, app.data)

    def test_isolamento_insight_de_outro_usuario_nao_e_aceito(self):
        # B tem meta concluída; A não pode aplicar o insight_id de B
        self.client.force_authenticate(user=self.b.usuario)
        self.client.put('/api/salary/plan/', {'parts': plano_50_30_20(guardar_na=self.b.viagem)}, format='json')
        Goal.objects.filter(pk=self.b.viagem.pk).update(current_amount=Decimal('6000.00'))
        id_de_b = self.client.get(URL_INSIGHTS).data['top_insight']['id']

        self.client.force_authenticate(user=self.a.usuario)
        resp = self.client.post(URL_INSIGHTS_APPLY, {'insight_id': id_de_b}, format='json')
        self.assertEqual(resp.status_code, 400)

    def test_ponto_fora_da_curva_de_25k_nao_dispara_falso_alerta_de_estouro(self):
        # 2 meses equilibrados com gastos normais e 1 compra extraordinária isolada de 25k
        for m in (9, 10):
            receita(self.a, '4000.00', date(2026, m, 5))
            despesa(self.a, '1900.00', date(2026, m, 10), self.casa)
            despesa(self.a, '1100.00', date(2026, m, 12), self.lazer)
        despesa(self.a, '25000.00', date(2026, 10, 20), self.lazer, description='Compra pontual')

        resp = self.client.get(URL_INSIGHTS)
        self.assertEqual(resp.status_code, 200)
        tipos = [i['type'] for i in resp.data['items']]
        self.assertNotIn('persistent_overshoot', tipos)
        self.assertNotIn('rebalance_pair', tipos)
