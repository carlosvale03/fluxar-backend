"""
Testes do Motor do Modelo Personalizado Inteligente ("Sob medida"):
- Elegibilidade por histórico real (>= 2 meses completos; sem inventar dados no 0/1 mês).
- Precisão crescente de 2 a 6 meses fechados (`medium`, `high`, `very_high`).
- Separação automática de gastos fora da curva (ex.: R$ 25.000) e ganhos extras pontuais.
- Cenários reais A/B/C/D, Glide Path, 3 ritmos e piso anti-burnout.
- Conta VOUCHER vinculada via extra_accounts + CategoriaNaParte.conta.
- Meta ativa sem cofrinho (SALARIO-05) e meta com cofrinho.
- Aplicação atômica e recusa com 400 quando histórico for insuficiente.
- Isolamento multi-usuário (AD-010) e copy sem travessão.
"""
from datetime import date
from decimal import Decimal

from accounts.models import Account
from api.models import TravaDePlano
from core import travas
from goals.models import Goal
from salario.models import CategoriaNaParte, ORIGEM_SOB_MEDIDA
from tests.permissoes.base import fechar, liberacao_de_testes
from transactions.models import Category, RecurringTransaction, Transaction

from .base import SalarioTestCase, despesa, hoje_em, receita

URL_PREVIEW = '/api/salary/smart-plan/preview/'
URL_APPLY = '/api/salary/smart-plan/apply/'


def soma_percentuais(parts):
    return sum((Decimal(p['value']) for p in parts if p['rule_type'] == 'PERCENT'), Decimal('0.00'))


class SmartPlanElegibilidadeEOutliersTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.casa = Category.objects.get(user=self.a.usuario, name='Casa', type='EXPENSE', parent__isnull=True)
        self.comida = Category.objects.get(user=self.a.usuario, name='Comida', type='EXPENSE', parent__isnull=True)
        self.lazer = Category.objects.get(user=self.a.usuario, name='Lazer', type='EXPENSE', parent__isnull=True)

    def test_sem_historico_ou_com_apenas_1_mes_nao_libera_e_recusa_apply(self):
        # 0 meses completos -> inelegível, 0 potes, falta 2 meses
        resp0 = self.client.post(URL_PREVIEW, {}, format='json')
        self.assertEqual(resp0.status_code, 200, resp0.data)
        self.assertFalse(resp0.data['eligible'])
        self.assertEqual(resp0.data['min_months_required'], 2)
        self.assertEqual(resp0.data['months_remaining'], 2)
        self.assertEqual(resp0.data['source'], 'insufficient_history')
        self.assertEqual(resp0.data['confidence'], 'insufficient')
        self.assertFalse(resp0.data['needs_cold_start'])
        self.assertEqual(resp0.data['parts'], [])
        for bullet in resp0.data['diagnosis']['bullets']:
            self.assertNotIn('—', bullet)

        # Apply deve recusar com 400 antes de inventar potes
        app0 = self.client.post(URL_APPLY, {'pace': 'equilibrado'}, format='json')
        self.assertEqual(app0.status_code, 400)

        # 1 mês completo -> ainda inelegível (falta 1 mês)
        receita(self.a, '4500.00', date(2026, 10, 5))
        despesa(self.a, '2000.00', date(2026, 10, 10), self.casa)
        resp1 = self.client.post(URL_PREVIEW, {}, format='json')
        self.assertEqual(resp1.status_code, 200, resp1.data)
        self.assertFalse(resp1.data['eligible'])
        self.assertEqual(resp1.data['months_remaining'], 1)
        self.assertEqual(resp1.data['diagnosis']['months_analyzed'], 1)
        self.assertEqual(resp1.data['parts'], [])

    def test_precisao_cresce_de_2_para_3_e_6_meses_de_historico(self):
        for m in (9, 10):
            receita(self.a, '5000.00', date(2026, m, 5))
            despesa(self.a, '2400.00', date(2026, m, 10), self.casa)
            despesa(self.a, '800.00', date(2026, m, 15), self.lazer)

        r2 = self.client.post(URL_PREVIEW, {}, format='json')
        self.assertTrue(r2.data['eligible'])
        self.assertEqual(r2.data['confidence'], 'medium')
        self.assertEqual(r2.data['diagnosis']['months_analyzed'], 2)

        receita(self.a, '5000.00', date(2026, 8, 5))
        despesa(self.a, '2400.00', date(2026, 8, 10), self.casa)
        despesa(self.a, '800.00', date(2026, 8, 15), self.lazer)
        r3 = self.client.post(URL_PREVIEW, {}, format='json')
        self.assertEqual(r3.data['confidence'], 'high')
        self.assertEqual(r3.data['diagnosis']['months_analyzed'], 3)

        for m in (5, 6, 7):
            receita(self.a, '5000.00', date(2026, m, 5))
            despesa(self.a, '2400.00', date(2026, m, 10), self.casa)
            despesa(self.a, '800.00', date(2026, m, 15), self.lazer)
        r6 = self.client.post(URL_PREVIEW, {}, format='json')
        self.assertEqual(r6.data['confidence'], 'very_high')
        self.assertEqual(r6.data['diagnosis']['months_analyzed'], 6)

    def test_ponto_fora_da_curva_25k_e_ganho_extra_nao_distorcem_o_plano(self):
        # 3 meses com rotina de R$ 5.000/mês e gastos normais, mais 1 gasto pontual de R$ 25.000 e 1 bônus de R$ 15.000
        for m in (8, 9, 10):
            receita(self.a, '5000.00', date(2026, m, 5), description=f'Salário {m}')
            despesa(self.a, '2200.00', date(2026, m, 10), self.casa, description=f'Aluguel {m}')
            despesa(self.a, '300.00', date(2026, m, 12), self.comida, description=f'Mercado {m}')
            despesa(self.a, '150.00', date(2026, m, 18), self.lazer, description=f'Lazer 1 {m}')
            despesa(self.a, '50.00', date(2026, m, 22), self.lazer, description=f'Lazer 2 {m}')

        outros_cat = Category.objects.create(user=self.a.usuario, name='Veículos', type='EXPENSE')
        despesa(self.a, '25000.00', date(2026, 10, 25), outros_cat, description='Compra carro à vista')
        receita(self.a, '15000.00', date(2026, 9, 20), description='Bônus anual')

        resp = self.client.post(URL_PREVIEW, {'pace': 'equilibrado'}, format='json')
        self.assertEqual(resp.status_code, 200, resp.data)
        data = resp.data
        self.assertTrue(data['eligible'])
        self.assertEqual(data['diagnosis']['monthly_income'], '5000.00')
        self.assertEqual(data['diagnosis']['income_stability'], 'stable')
        # Não caiu no cenário A de aperto/dívidas por causa da compra pontual de 25k
        nomes = [p['name'] for p in data['parts']]
        self.assertNotIn('Quitar dívidas', nomes)
        self.assertEqual(soma_percentuais(data['parts']), Decimal('100.00'))

        outliers = data['diagnosis']['outliers']
        self.assertEqual(outliers['excluded_expenses_count'], 1)
        self.assertEqual(outliers['excluded_expenses_total'], '25000.00')
        self.assertEqual(outliers['excluded_expenses_sample'][0]['description'], 'Compra carro à vista')
        self.assertEqual(outliers['excluded_incomes_count'], 1)
        self.assertEqual(outliers['excluded_incomes_total'], '15000.00')

    def test_cenarios_reais_deficit_renda_variavel_e_reserva_completa(self):
        # Cenário B: renda variável (jun..out variando >20%)
        rendas_var = [(6, '2200.00'), (7, '5800.00'), (8, '2600.00'), (9, '6200.00'), (10, '3000.00')]
        for m, val in rendas_var:
            receita(self.a, val, date(2026, m, 5))
            despesa(self.a, '1600.00', date(2026, m, 10), self.casa)
            despesa(self.a, '400.00', date(2026, m, 15), self.lazer)

        r_var = self.client.post(URL_PREVIEW, {}, format='json')
        self.assertEqual(r_var.status_code, 200, r_var.data)
        nomes_var = [p['name'] for p in r_var.data['parts']]
        self.assertIn('Colchão de renda', nomes_var)
        self.assertEqual(r_var.data['diagnosis']['emergency_reserve_target_months'], 6)

        # Cenário D: reserva pronta (>= 6 meses mesmo em variável) + conta investimento
        Account.objects.create(user=self.a.usuario, name='XP', type='INVESTMENT', balance=Decimal('1000.00'))
        Account.objects.filter(pk=self.a.poupanca.pk).update(balance=Decimal('40000.00'))
        r_inv = self.client.post(URL_PREVIEW, {}, format='json')
        pote_inv = next(p for p in r_inv.data['parts'] if p['role'] == 'investments')
        self.assertEqual(pote_inv['destination_type'], 'ACCOUNT')
        self.assertEqual(pote_inv['destination_name'], 'XP')

        # Cenário A: déficit recorrente (>= 98% gasto)
        Transaction.objects.filter(user=self.a.usuario).delete()
        Account.objects.filter(pk=self.a.poupanca.pk).update(balance=Decimal('0.00'))
        for m in (8, 9, 10):
            receita(self.a, '4000.00', date(2026, m, 5))
            despesa(self.a, '3100.00', date(2026, m, 10), self.casa)
            despesa(self.a, '900.00', date(2026, m, 15), self.lazer)
        r_def = self.client.post(URL_PREVIEW, {}, format='json')
        nomes_def = [p['name'] for p in r_def.data['parts']]
        self.assertIn('Quitar dívidas', nomes_def)
        self.assertIn('Fôlego inicial', nomes_def)
        pote_dia = next(p for p in r_def.data['parts'] if p['role'] == 'lifestyle')
        self.assertGreaterEqual(Decimal(pote_dia['value']), Decimal('6.00'))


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
        self.assertEqual(pote_ess['name'], 'Compromissos do mês')

    def test_teto_de_reserva_escolha_de_conta_reserva_e_pote_livre(self):
        # Remove meta padrão; cria cofrinho específico com saldo e conta explícita "Reserva de Emergência"
        self.a.viagem.delete()
        Transaction.objects.filter(user=self.a.usuario).delete()
        Account.objects.filter(pk=self.a.cofrinho.pk).update(name='XMeta - Casamento', balance=Decimal('3000.00'))
        Account.objects.filter(pk=self.a.poupanca.pk).update(name='Reserva de Emergência', balance=Decimal('1500.00'))

        # Usuário gasta 60% (33% fixo + 27% variável) e tem 40% de sobra natural, com ~1 mês de reserva
        for m in (8, 9, 10):
            receita(self.a, '6000.00', date(2026, m, 5))
            despesa(self.a, '1980.00', date(2026, m, 10), self.casa, description=f'Aluguel {m}')
            despesa(self.a, '1620.00', date(2026, m, 15), self.lazer, description=f'Dia a dia {m}')
        # Ajusta saldo final líquido para ~1,2 mês de reserva (Cenário C) com Casamento + Reserva de Emergência
        Account.objects.filter(pk=self.a.conta.pk).update(balance=Decimal('0.00'))
        Account.objects.filter(pk=self.a.cofrinho.pk).update(balance=Decimal('2500.00'))
        Account.objects.filter(pk=self.a.poupanca.pk).update(balance=Decimal('2000.00'))

        prev = self.client.post(URL_PREVIEW, {'pace': 'equilibrado'}, format='json')
        self.assertEqual(prev.status_code, 200, prev.data)
        parts = prev.data['parts']
        self.assertEqual(soma_percentuais(parts), Decimal('100.00'))

        pote_res = next(p for p in parts if p['role'] == 'emergency_reserve')
        pote_inv = next(p for p in parts if p['role'] == 'investments')
        pote_livre = next(p for p in parts if p['role'] == 'lifestyle')

        self.assertLessEqual(Decimal(pote_res['value']), Decimal('22.00'))
        self.assertGreaterEqual(Decimal(pote_inv['value']), Decimal('5.00'))
        self.assertEqual(pote_res['destination_name'], 'Reserva de Emergência')
        self.assertEqual(pote_livre['name'], 'Livre para gastar')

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
