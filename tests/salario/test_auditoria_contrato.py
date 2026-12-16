"""
Testes das correções da auditoria (P0, P1, P2) e dos contratos "poucos cliques".
"""
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from accounts.models import Account
from budgets.models import Budget
from core.datas import BRASILIA
from goals.models import Goal
from salario import divisao, entradas, planejamento
from salario.models import CategoriaNaParte, GestaoDoSalario, ParteDoPlano, RepeticaoDispensada
from transactions.models import Category, ClasseDeDespesa, Transaction

from .base import (
    URL_DIVISOES, URL_PLANO, URL_REVISAO, SalarioTestCase, categoria, despesa, distribuir, hoje_em, media_de, parte,
    plano_50_30_20, receita,
)
from .test_ids_das_partes import seis_potes

URL_PLANO_DO_MES = '/api/salary/month-plan/'
URL_CATEGORIA_PARTE = '/api/salary/category-parts/'
URL_CATEGORIA_PARTE_BULK = '/api/salary/category-parts/bulk/'
URL_ACEITAR = '/api/salary/category-parts/accept-suggestions/'
URL_CONFIRMAR_SUGERIDAS = '/api/salary/month-plan/incomes/confirm-suggested/'


class P0MetaNoCofrinhoTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano([
            parte('Necessidades', 'PERCENT', '50.00', 'SALARY_ACCOUNT'),
            parte('Viagem', 'PERCENT', '50.00', 'GOAL', goal=self.a.viagem),
        ])
        self.entrada_cofrinho = receita(self.a, '1000.00', date(2026, 11, 5), conta=self.a.cofrinho)

    def test_entrada_no_cofrinho_da_meta_fica_ja_no_pote_e_nao_gera_transferencia_circular(self):
        # Na revisão e na geração de entrada dividida, o pote da meta não tenta transferir do cofrinho para ele mesmo
        revisao = self.client.post(URL_REVISAO, {'receipt': str(self.entrada_cofrinho.pk)}, format='json')
        self.assertEqual(revisao.status_code, 200, revisao.data)
        pote_meta = next(i for i in revisao.data['items'] if i['name'] == 'Viagem')
        self.assertFalse(pote_meta['generates_transaction'])

        # Quando o destino da entrada é "Tudo para" o pote da meta, já está no pote (400 na revisão/geração)
        viagem_parte = ParteDoPlano.objects.get(gestao__user=self.a.usuario, nome='Viagem')
        mes = self.client.put(
            '/api/salary/month-plan/incomes/',
            {'year': 2026, 'month': 11, 'transactions': [str(self.entrada_cofrinho.pk)],
             'destinations': {str(self.entrada_cofrinho.pk): str(viagem_parte.pk)}},
            format='json',
        )
        self.assertEqual(mes.status_code, 200, mes.data)
        self.assertEqual(mes.data['incomes'][0]['state'], 'ja_no_pote')

        recusa = self.client.post(URL_DIVISOES, {'receipt': str(self.entrada_cofrinho.pk)}, format='json')
        self.assertEqual(recusa.status_code, 400)
        self.assertEqual(recusa.data, {'receipt': ['Esta entrada já está numa conta do pote.']})


class P0TrocaDeModeloComDivisaoAtivaTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(plano_50_30_20(guardar_na=self.a.viagem))
        self.salario = receita(self.a, '3000.00', date(2026, 11, 5))
        resp = self.client.post(URL_DIVISOES, {'receipt': str(self.salario.pk)}, format='json')
        self.assertEqual(resp.status_code, 201, resp.data)

    def test_trocar_de_modelo_expoe_has_active_divisions_e_unlinked_transferred(self):
        antes = self.client.get(URL_PLANO_DO_MES, {'year': 2026, 'month': 11}).data
        self.assertTrue(antes['has_active_divisions'])
        self.assertEqual(antes['unlinked_transferred'], '0.00')

        # Troca de modelo enviando partes sem id
        self.salvar_plano(seis_potes())

        depois = self.client.get(URL_PLANO_DO_MES, {'year': 2026, 'month': 11}).data
        self.assertTrue(depois['has_active_divisions'])
        self.assertEqual(depois['unlinked_transferred'], '600.00')


class P0MesAplicadoCategoriaNovaTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(seis_potes())
        receita(self.a, '4000.00', date(2026, 11, 5))
        essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.mercado = categoria(self.a, 'Mercado', classe=essencial)
        media_de(self.a, self.mercado, '400.00')
        distribuir(self.a.usuario)
        planejamento.aplicar(self.a.usuario, 2026, 11)

    def test_categoria_movida_depois_de_aplicar_mantem_calculado_e_permite_reaplicar(self):
        # Cria categoria nova após aplicar e com média (ou ceros) e move para um pote
        farmacia = categoria(self.a, 'Farmácia')
        despesa(self.a, '120.00', date(2026, 11, 20), farmacia, status='PENDING')
        necessidades = ParteDoPlano.objects.get(gestao__user=self.a.usuario, nome='Necessidades')
        planejamento.mover(self.a.usuario, farmacia, necessidades)

        # Simula que usuário editou manualmente a Rota de Mercado no módulo Rotas
        Budget.objects.filter(user=self.a.usuario, category=self.mercado, year=2026, month=11).update(
            amount_limit=Decimal('450.00'),
        )

        corpo = planejamento.montar(self.a.usuario, 2026, 11)
        pote = next(p for p in corpo['parts'] if p['name'] == 'Necessidades')
        cat_farmacia = next(c for c in pote['categories'] if c['category_name'] == 'Farmácia')
        self.assertEqual(cat_farmacia['forecast'], '120.00')
        self.assertEqual(cat_farmacia['forecast_origin'], 'certos')
        self.assertTrue(cat_farmacia['without_budget'])
        self.assertEqual(corpo['apply_preview'], {'create': 1, 'update': 1})

        # Reaplicar cria Farmácia e preserva Mercado em 450.00
        aplicado = self.client.post('/api/salary/month-plan/apply/', {'year': 2026, 'month': 11}, format='json')
        self.assertEqual(aplicado.status_code, 200, aplicado.data)
        self.assertEqual(
            dict(Budget.objects.filter(user=self.a.usuario, year=2026, month=11).values_list('category__name', 'amount_limit')),
            {'Mercado': Decimal('450.00'), 'Farmácia': Decimal('120.00')},
        )


class P1ValidacoesETimezoneTests(SalarioTestCase):

    def test_plano_recusa_meta_com_cofrinho_inativo_ou_nulo(self):
        self.a.cofrinho.is_active = False
        self.a.cofrinho.save(update_fields=['is_active'])

        resp = self.client.put(URL_PLANO, {'parts': plano_50_30_20(guardar_na=self.a.viagem)}, format='json')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('goal', resp.data['parts'][2])

        meta_sem_conta = Goal.objects.create(
            user=self.a.usuario, name='Sem cofrinho', target_amount=Decimal('1000.00'), account=None,
        )
        resp2 = self.client.put(URL_PLANO, {'parts': plano_50_30_20(guardar_na=meta_sem_conta)}, format='json')
        self.assertEqual(resp2.status_code, 400)
        self.assertIn('goal', resp2.data['parts'][2])

    def test_is_new_nao_apaga_quando_usuario_move_categorias_depois(self):
        with hoje_em(2026, 11, 1):
            self.salvar_plano(seis_potes())
            casa = Category.objects.get(user=self.a.usuario, name='Casa', type='EXPENSE', parent__isnull=True)
            necessidades = ParteDoPlano.objects.get(gestao__user=self.a.usuario, nome='Necessidades')
            planejamento.mover(self.a.usuario, casa, necessidades)

        with hoje_em(2026, 11, 2):
            academia = categoria(self.a, 'Academia')

        # No dia 5 o usuário move Casa para outro pote; Academia deve continuar com is_new=True
        with hoje_em(2026, 11, 5):
            diversao = ParteDoPlano.objects.get(gestao__user=self.a.usuario, nome='Diversão')
            planejamento.mover(self.a.usuario, casa, diversao)
            corpo = planejamento.montar(self.a.usuario, 2026, 11)

        acad_json = next(c for c in corpo['to_distribute'] if c['category_name'] == 'Academia')
        self.assertTrue(acad_json['is_new'])

    def test_repeticao_dispensada_usa_calendario_de_brasilia(self):
        # 2026-10-31 22:30 BRT == 2026-11-01 01:30 UTC
        self.salvar_plano(seis_potes())
        casa = Category.objects.get(user=self.a.usuario, name='Casa', type='EXPENSE', parent__isnull=True)
        for m in (8, 9, 10):
            despesa(self.a, '100.00', date(2026, m, 10), casa, description='Internet')

        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        disp = RepeticaoDispensada.objects.create(gestao=gestao, chave='internet', categoria=casa)
        dt_utc = datetime(2026, 11, 1, 1, 30, tzinfo=dt_timezone.utc)
        RepeticaoDispensada.objects.filter(pk=disp.pk).update(dispensada_em=dt_utc)

        # Novo gasto no dia 01/11 (após 31/10 BRT) precisa reativar a série para 12/2026
        despesa(self.a, '100.00', date(2026, 11, 1), casa, description='Internet')
        with hoje_em(2026, 12, 5):
            corpo = planejamento.montar(self.a.usuario, 2026, 12)
        pote = next(c for c in corpo['to_distribute'] if c['category_name'] == 'Casa')
        self.assertTrue(any(c['origin'] == 'repeat' for c in pote['certain']))


class P2RaceEMesDaEntradaTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(plano_50_30_20(guardar_na=self.a.viagem))
        self.salario = receita(self.a, '3000.00', date(2026, 10, 5))

    def test_gerar_com_plan_updated_at_desatualizado_responde_409(self):
        rev = self.client.post(URL_REVISAO, {'receipt': str(self.salario.pk)}, format='json')
        self.assertEqual(rev.status_code, 200, rev.data)
        self.assertIsNotNone(rev.data['plan_updated_at'])

        # Salva o plano novamente alterando atualizada_em
        with mock.patch('django.utils.timezone.now', return_value=datetime(2026, 11, 15, 16, 0, tzinfo=dt_timezone.utc)):
            self.salvar_plano(plano_50_30_20(guardar_na=self.a.viagem))

        ger = self.client.post(
            URL_DIVISOES,
            {'receipt': str(self.salario.pk), 'plan_updated_at': rev.data['plan_updated_at']},
            format='json',
        )
        self.assertEqual(ger.status_code, 409)
        self.assertEqual(ger.data['code'], 'plan_changed')

    def test_mes_da_entrada_fora_de_entrada_do_mes_usa_mes_do_recebimento(self):
        self.assertEqual(divisao.mes_da_entrada(self.salario), (2026, 10))


class ContratosPoucosCliquesTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 15)
        relogio.start()
        self.addCleanup(relogio.stop)
        self.salvar_plano(seis_potes())
        self.salario = receita(self.a, '4000.00', date(2026, 11, 5))
        self.casa = Category.objects.get(user=self.a.usuario, name='Casa', type='EXPENSE', parent__isnull=True)
        self.pets = categoria(self.a, 'Pets')

    def test_plano_do_mes_traz_contadores_e_include_undoable_divisions(self):
        # Define destino nas partes sem destino para permitir gerar a divisão
        partes_com_destino = [
            {**p, 'destination_type': 'ACCOUNT', 'account': str(self.a.poupanca.pk)}
            if p['destination_type'] is None else p
            for p in seis_potes()
        ]
        self.salvar_plano(partes_com_destino)
        div = self.client.post(URL_DIVISOES, {'receipt': str(self.salario.pk)}, format='json')
        self.assertEqual(div.status_code, 201, div.data)

        resp = self.client.get(URL_PLANO_DO_MES, {'year': 2026, 'month': 11, 'include': 'undoable_divisions'})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn('suggestions_count', resp.data)
        self.assertGreater(resp.data['suggestions_count'], 0)
        self.assertEqual(resp.data['suggested_income_ids'], [str(self.salario.pk)])
        self.assertEqual(len(resp.data['undoable_divisions']), 1)
        self.assertEqual(resp.data['undoable_divisions'][0]['id'], div.data['id'])

    def test_category_parts_e_accept_suggestions_com_mes_retornam_month_plan(self):
        necessidades = ParteDoPlano.objects.get(gestao__user=self.a.usuario, nome='Necessidades')
        r1 = self.client.put(
            URL_CATEGORIA_PARTE,
            {'category': str(self.pets.pk), 'part': str(necessidades.pk), 'year': 2026, 'month': 11},
            format='json',
        )
        self.assertEqual(r1.status_code, 200, r1.data)
        self.assertIn('month_plan', r1.data)
        self.assertEqual(r1.data['part'], str(necessidades.pk))

        r2 = self.client.post(URL_ACEITAR, {'year': 2026, 'month': 11}, format='json')
        self.assertEqual(r2.status_code, 200, r2.data)
        self.assertGreater(r2.data['accepted'], 0)
        self.assertIn('month_plan', r2.data)

    def test_bulk_category_parts_atualiza_em_lote_e_retorna_month_plan(self):
        necessidades = ParteDoPlano.objects.get(gestao__user=self.a.usuario, nome='Necessidades')
        diversao = ParteDoPlano.objects.get(gestao__user=self.a.usuario, nome='Diversão')

        resp = self.client.put(
            URL_CATEGORIA_PARTE_BULK,
            {
                'year': 2026,
                'month': 11,
                'items': [
                    {'category': str(self.casa.pk), 'part': str(necessidades.pk)},
                    {'category': str(self.pets.pk), 'part': str(diversao.pk)},
                ],
            },
            format='json',
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data['updated'], 2)
        self.assertIn('month_plan', resp.data)

    def test_confirm_suggested_incomes_em_1_clique(self):
        resp = self.client.post(URL_CONFIRMAR_SUGERIDAS, {'year': 2026, 'month': 11}, format='json')
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data['incomes_confirmed'])
        self.assertEqual(resp.data['total'], '4000.00')
        self.assertEqual(resp.data['suggested_income_ids'], [])

    def test_preview_auto_suggest_outflows_e_destination_kind(self):
        desp = despesa(self.a, '100.00', date(2026, 11, 6), self.casa)
        # Transferência para poupança e aporte em meta fora do plano
        poupanca = self.a.poupanca
        from transactions.services import TransactionService
        TransactionService.create_transfer(
            user=self.a.usuario, account_from=self.a.conta, account_to=poupanca,
            amount=Decimal('50.00'), date=date(2026, 11, 6), description='Reserva',
        )

        # Sem auto_suggest_outflows: part_id continua None (retrocompatível)
        r_sem = self.client.post(URL_REVISAO, {'receipt': str(self.salario.pk)}, format='json')
        self.assertEqual(r_sem.status_code, 200, r_sem.data)
        self.assertTrue(all(o['part_id'] is None for o in r_sem.data['outflows']))

        # Com auto_suggest_outflows=True: aplica sugestões no 1º POST
        r_com = self.client.post(
            URL_REVISAO, {'receipt': str(self.salario.pk), 'auto_suggest_outflows': True}, format='json',
        )
        self.assertEqual(r_com.status_code, 200, r_com.data)
        out_desp = next(o for o in r_com.data['outflows'] if o['id'] == str(desp.pk))
        self.assertEqual(out_desp['part_id'], out_desp['suggested_part_id'])
        out_transf = next(o for o in r_com.data['outflows'] if o['type'] == 'TRANSFER_OUT')
        self.assertEqual(out_transf['destination_kind'], 'ACCOUNT')
