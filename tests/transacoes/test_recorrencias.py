from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.db.models import ProtectedError
from rest_framework import status

from accounts.models import Account
from core.datas import hoje
from reports.action_center import construir_action_center
from salario import planejamento, referencias
from tests.permissoes.base import liberacao_de_testes
from tests.saldo.base import SaldoTestCase
from transactions.models import Category, RecurringTransaction, Tag, Transaction
from transactions.recorrencias import materializar_recorrencias

URL_RECURRING = '/api/recurring/'
URL_TRANSACTIONS = '/api/transactions/'


class RecorrenciasFluxoPorSerieTests(SaldoTestCase):

    def setUp(self):
        super().setUp()
        liberacao_de_testes(True)

    def tearDown(self):
        liberacao_de_testes(True)
        super().tearDown()

    def _criar_via_recurring(self, **extra):
        corpo = {
            'type': 'EXPENSE',
            'description': 'HBO Max',
            'amount': '10.00',
            'frequency': 'MONTHLY',
            'start_date': hoje().isoformat(),
            'account': str(self.a.conta.pk),
            'category': str(self.a.despesa.pk),
        }
        corpo.update(extra)
        return self.cliente.post(URL_RECURRING, corpo, format='json')

    def test_lancamento_com_is_recurring_cria_uma_serie_e_apenas_uma_transacao(self):
        tag = Tag.objects.create(user=self.a.usuario, name='Streaming', color='#EAB308')
        data_inicio = hoje()
        resp = self.cliente.post(URL_TRANSACTIONS, {
            'type': 'EXPENSE',
            'status': 'COMPLETED',
            'description': 'HBO',
            'amount': '10.00',
            'date': data_inicio.isoformat(),
            'account': str(self.a.conta.pk),
            'category': str(self.a.despesa.pk),
            'is_recurring': True,
            'frequency': 'MONTHLY',
            'tags': [str(tag.pk)],
        }, format='json')

        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.assertEqual(RecurringTransaction.objects.filter(user=self.a.usuario).count(), 1)
        self.assertEqual(Transaction.objects.filter(user=self.a.usuario).count(), 1)

        serie = RecurringTransaction.objects.get(user=self.a.usuario)
        self.assertEqual(serie.last_processed, data_inicio)
        self.assertIsNotNone(serie.next_due_date)
        self.assertGreater(serie.next_due_date, data_inicio)
        self.assertEqual(list(serie.tags.values_list('pk', flat=True)), [tag.pk])

    def test_post_recurring_data_futura_alem_janela_cria_so_serie_sem_transacao(self):
        inicio_futuro = hoje() + timedelta(days=20)
        resp = self._criar_via_recurring(start_date=inicio_futuro.isoformat())

        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.assertEqual(Transaction.objects.filter(user=self.a.usuario).count(), 0)
        self.assertEqual(resp.data['next_due_date'], inicio_futuro.isoformat())
        self.assertIsNone(resp.data['last_processed'])
        self.assertEqual(resp.data['generated_count'], 0)
        self.assertEqual(resp.data['pending_count'], 0)

    def test_post_recurring_data_hoje_cria_primeira_transacao(self):
        resp = self._criar_via_recurring(start_date=hoje().isoformat())

        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.assertEqual(Transaction.objects.filter(user=self.a.usuario).count(), 1)
        self.assertEqual(resp.data['generated_count'], 1)
        tx = Transaction.objects.get(user=self.a.usuario)
        self.assertEqual(tx.status, 'COMPLETED')

    def test_motor_respeita_antecedencia_ancora_dia31_tags_idempotencia_e_end_date(self):
        tag = Tag.objects.create(user=self.a.usuario, name='Fixa', color='#22C55E')
        # Antecedências: DAILY=0, WEEKLY=2, MONTHLY=5, YEARLY=7
        mensal = RecurringTransaction.objects.create(
            user=self.a.usuario, description='Aluguel 31', amount=Decimal('1000.00'), type='EXPENSE',
            account=self.a.conta, category=self.a.despesa, frequency='MONTHLY',
            start_date=date(2026, 1, 31), last_processed=date(2026, 1, 31),
            next_due_date=date(2026, 2, 28),
        )
        mensal.tags.add(tag)

        diaria = RecurringTransaction.objects.create(
            user=self.a.usuario, description='Café', amount=Decimal('10.00'), type='EXPENSE',
            account=self.a.conta, category=self.a.despesa, frequency='DAILY',
            start_date=date(2026, 2, 25), next_due_date=date(2026, 2, 25),
        )
        semanal = RecurringTransaction.objects.create(
            user=self.a.usuario, description='Feira', amount=Decimal('80.00'), type='EXPENSE',
            account=self.a.conta, category=self.a.despesa, frequency='WEEKLY',
            start_date=date(2026, 2, 26), next_due_date=date(2026, 2, 26),
        )
        anual = RecurringTransaction.objects.create(
            user=self.a.usuario, description='IPTU', amount=Decimal('500.00'), type='EXPENSE',
            account=self.a.conta, category=self.a.despesa, frequency='YEARLY',
            start_date=date(2026, 3, 1), next_due_date=date(2026, 3, 1),
            end_date=date(2026, 3, 1),
        )
        pausada = RecurringTransaction.objects.create(
            user=self.a.usuario, description='Pausada', amount=Decimal('50.00'), type='EXPENSE',
            account=self.a.conta, category=self.a.despesa, frequency='MONTHLY',
            start_date=date(2026, 2, 24), next_due_date=date(2026, 2, 24), is_active=False,
        )

        # Em 2026-02-23: mensal (+5=28 -> gera 28/02 e avança para 31/03!), anual (+7=02/03 -> gera 01/03 e encerra por end_date),
        # semanal (26 > 23+2=25 -> NÃO gera ainda), diaria (25 > 23+0=23 -> NÃO gera ainda), pausada -> NÃO gera.
        geradas, falhas = materializar_recorrencias(usuario=self.a.usuario, data_hoje=date(2026, 2, 23))
        self.assertEqual((geradas, falhas), (2, 0))

        mensal.refresh_from_db()
        self.assertEqual(mensal.last_processed, date(2026, 2, 28))
        self.assertEqual(mensal.next_due_date, date(2026, 3, 31))
        tx_mensal = Transaction.objects.get(recurring_source=mensal)
        self.assertEqual(tx_mensal.status, 'PENDING')
        self.assertEqual(list(tx_mensal.tags.values_list('pk', flat=True)), [tag.pk])

        anual.refresh_from_db()
        self.assertFalse(anual.is_active)
        self.assertIsNone(anual.next_due_date)
        self.assertTrue(Transaction.objects.filter(recurring_source=anual, date=date(2026, 3, 1)).exists())

        self.assertFalse(Transaction.objects.filter(recurring_source=semanal).exists())
        self.assertFalse(Transaction.objects.filter(recurring_source=diaria).exists())
        self.assertFalse(Transaction.objects.filter(recurring_source=pausada).exists())

        # Idempotência na segunda execução no mesmo dia
        geradas_2, falhas_2 = materializar_recorrencias(usuario=self.a.usuario, data_hoje=date(2026, 2, 23))
        self.assertEqual((geradas_2, falhas_2), (0, 0))

    def test_motor_pausa_serie_quando_conta_esta_inativa(self):
        conta_inativa = Account.objects.create(
            user=self.a.usuario, name='Antiga', type='CHECKING', is_active=False,
        )
        serie = RecurringTransaction.objects.create(
            user=self.a.usuario, description='Seguro', amount=Decimal('90.00'), type='EXPENSE',
            account=conta_inativa, frequency='MONTHLY',
            start_date=hoje(), next_due_date=hoje(),
        )
        geradas, falhas = materializar_recorrencias(usuario=self.a.usuario)
        self.assertEqual((geradas, falhas), (0, 0))
        serie.refresh_from_db()
        self.assertFalse(serie.is_active)
        self.assertIsNone(serie.next_due_date)
        self.assertFalse(Transaction.objects.filter(recurring_source=serie).exists())

    def test_crud_filtros_summary_toggle_generate_now_e_exclusao(self):
        futuro = hoje() + timedelta(days=20)
        self._criar_via_recurring(
            type='INCOME', description='Salário', amount='3000.00',
            frequency='MONTHLY', start_date=futuro.isoformat(),
            category=str(self.a.receita.pk),
        )
        r_desp = self._criar_via_recurring(
            type='EXPENSE', description='Seguro anual', amount='1200.00',
            frequency='YEARLY', start_date=futuro.isoformat(),
        )
        self.assertEqual(r_desp.status_code, status.HTTP_201_CREATED, r_desp.data)
        serie_id = r_desp.data['id']

        # Listagem paginada com summary normalizado (1200 / 12 = 100.00/mês)
        resp_lista = self.cliente.get(URL_RECURRING)
        self.assertEqual(resp_lista.status_code, status.HTTP_200_OK, resp_lista.data)
        self.assertEqual(resp_lista.data['count'], 2)
        summary = resp_lista.data['summary']
        self.assertEqual(summary['active_count'], 2)
        self.assertEqual(summary['paused_count'], 0)
        self.assertEqual(summary['monthly_income'], '3000.00')
        self.assertEqual(summary['monthly_expense'], '100.00')
        self.assertEqual(summary['monthly_balance'], '2900.00')
        self.assertEqual(summary['pending_occurrences_count'], 0)

        # Filtros válidos e inválidos
        self.assertEqual(self.cliente.get(URL_RECURRING, {'type': 'INCOME'}).data['count'], 1)
        self.assertEqual(self.cliente.get(URL_RECURRING, {'frequency': 'YEARLY'}).data['count'], 1)
        self.assertEqual(self.cliente.get(URL_RECURRING, {'search': 'Seguro'}).data['count'], 1)
        self.assertEqual(self.cliente.get(URL_RECURRING, {'status': 'INVALIDO'}).status_code, 400)

        # Generate-now + edição propagando pendente mas mantendo concluída
        r_gen1 = self.cliente.post(f'{URL_RECURRING}{serie_id}/generate-now/', format='json')
        self.assertEqual(r_gen1.status_code, status.HTTP_201_CREATED, r_gen1.data)
        tx1_id = r_gen1.data['transaction']['id']
        self.cliente.patch(f'{URL_TRANSACTIONS}{tx1_id}/', {'status': 'COMPLETED'}, format='json')

        r_gen2 = self.cliente.post(f'{URL_RECURRING}{serie_id}/generate-now/', format='json')
        self.assertEqual(r_gen2.status_code, status.HTTP_201_CREATED, r_gen2.data)
        tx2_id = r_gen2.data['transaction']['id']

        r_patch = self.cliente.patch(f'{URL_RECURRING}{serie_id}/', {'amount': '1500.00'}, format='json')
        self.assertEqual(r_patch.status_code, status.HTTP_200_OK, r_patch.data)
        self.assertEqual(Transaction.objects.get(pk=tx1_id).amount, Decimal('1200.00'))
        self.assertEqual(Transaction.objects.get(pk=tx2_id).amount, Decimal('1500.00'))

        # Toggle: pausa e retoma sem gerar retroativos
        r_pause = self.cliente.post(f'{URL_RECURRING}{serie_id}/toggle/', format='json')
        self.assertEqual(r_pause.status_code, status.HTTP_200_OK)
        self.assertFalse(r_pause.data['is_active'])
        self.assertIsNone(r_pause.data['next_due_date'])

        r_resume = self.cliente.post(f'{URL_RECURRING}{serie_id}/toggle/', format='json')
        self.assertEqual(r_resume.status_code, status.HTTP_200_OK)
        self.assertTrue(r_resume.data['is_active'])
        self.assertIsNotNone(r_resume.data['next_due_date'])

        # Exclusão com lançamentos vinculados: inativa a regra e mantém todos os lançamentos (efetivados e pendentes)
        r_del = self.cliente.delete(f'{URL_RECURRING}{serie_id}/')
        self.assertEqual(r_del.status_code, status.HTTP_200_OK, r_del.data)
        self.assertEqual(r_del.data['action'], 'deactivated')
        serie_obj = RecurringTransaction.objects.get(pk=serie_id)
        self.assertFalse(serie_obj.is_active)
        self.assertIsNone(serie_obj.next_due_date)
        tx1 = Transaction.objects.get(pk=tx1_id)
        tx2 = Transaction.objects.get(pk=tx2_id)
        self.assertEqual(tx1.recurring_source_id, serie_obj.pk)
        self.assertEqual(tx1.status, 'COMPLETED')
        self.assertEqual(tx2.recurring_source_id, serie_obj.pk)
        self.assertEqual(tx2.status, 'PENDING')

        # Banco bloqueia apagar a regra enquanto houver transação vinculada
        with self.assertRaises(ProtectedError):
            serie_obj.delete()

        # Série sem lançamentos (ex.: após remover tudo no Diário de Bordo) é apagada de fato (204)
        Transaction.objects.filter(recurring_source=serie_obj).delete()
        r_del_limpa = self.cliente.delete(f'{URL_RECURRING}{serie_id}/')
        self.assertEqual(r_del_limpa.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(RecurringTransaction.objects.filter(pk=serie_id).exists())

    def test_toggle_recusa_quando_prazo_final_venceu_ou_conta_excluida(self):
        serie_vencida = RecurringTransaction.objects.create(
            user=self.a.usuario, description='Curso', amount=Decimal('100.00'), type='EXPENSE',
            account=self.a.conta, frequency='MONTHLY',
            start_date=hoje() - timedelta(days=60), end_date=hoje() - timedelta(days=5),
            is_active=False,
        )
        r_venc = self.cliente.post(f'{URL_RECURRING}{serie_vencida.pk}/toggle/', format='json')
        self.assertEqual(r_venc.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('end_date', r_venc.data)

    def test_isolamento_e_trava_do_plano(self):
        serie_b = RecurringTransaction.objects.create(
            user=self.b.usuario, description='Plano B', amount=Decimal('99.00'), type='EXPENSE',
            account=self.b.conta, frequency='MONTHLY', start_date=hoje(), next_due_date=hoje(),
        )
        self.assertEqual(self.cliente.get(f'{URL_RECURRING}{serie_b.pk}/').status_code, 404)
        self.assertEqual(self.cliente.post(f'{URL_RECURRING}{serie_b.pk}/toggle/').status_code, 404)
        self.assertEqual(self.cliente.delete(f'{URL_RECURRING}{serie_b.pk}/').status_code, 404)

        resp_conta_b = self._criar_via_recurring(account=str(self.b.conta.pk))
        self.assertEqual(resp_conta_b.status_code, 400)
        self.assertIn('account', resp_conta_b.data)

        liberacao_de_testes(False)
        self.assertEqual(self.cliente.get(URL_RECURRING).status_code, 403)
        self.assertEqual(self._criar_via_recurring().status_code, 403)

    def test_action_center_materializa_recorrente_proximo_e_inclui_no_total(self):
        em_3_dias = hoje() + timedelta(days=3)
        RecurringTransaction.objects.create(
            user=self.a.usuario, description='Internet fibra', amount=Decimal('120.00'),
            type='EXPENSE', account=self.a.conta, category=self.a.despesa,
            frequency='MONTHLY', start_date=em_3_dias, next_due_date=em_3_dias,
        )

        dados = construir_action_center(self.a.usuario)
        self.assertEqual(dados['upcoming_recurring']['count'], 1)
        self.assertEqual(dados['upcoming_recurring']['total_amount'], '120.00')
        item = dados['upcoming_recurring']['items'][0]
        self.assertEqual(item['description'], 'Internet fibra')
        self.assertEqual(item['days_until'], 3)
        self.assertGreaterEqual(dados['total_actions'], 1)

    def test_partilha_comprometido_e_certos_projetam_serie_ativa_sem_duplicar(self):
        # Fixamos data de referência em 2026-09-10 para ter projeção no mês atual e próximo
        ref = date(2026, 9, 10)
        with patch('reports.regras.hoje', return_value=ref), patch('core.datas.hoje', return_value=ref):
            # Recorrente de todo dia 20 ainda não materializada (10 dias antes da data -> fora janela 5d)
            serie = RecurringTransaction.objects.create(
                user=self.a.usuario, description='Academia', amount=Decimal('150.00'),
                type='EXPENSE', account=self.a.conta, category=self.a.despesa,
                frequency='MONTHLY', start_date=date(2026, 8, 20),
                last_processed=date(2026, 8, 20), next_due_date=date(2026, 9, 20),
            )
            # Lançamento do mês anterior (08/20) efetivado para checar se não duplica
            self.lancar(
                self.a.conta, 'EXPENSE', '150.00', status='COMPLETED',
                date=date(2026, 8, 20), category=self.a.despesa,
                description='Academia', recurring_source=serie,
            )

            comp = referencias.comprometido(self.a.usuario)
            self.assertEqual(comp['recurring_pending'], '150.00')

            certos_set = planejamento.certos(self.a.usuario, 2026, 9)
            itens_cat = certos_set.get(self.a.despesa.pk, [])
            self.assertEqual(len(itens_cat), 1)
            self.assertEqual(itens_cat[0]['description'], 'Academia')
            self.assertEqual(itens_cat[0]['status'], 'PROJECTED')
            self.assertEqual(itens_cat[0]['date'], '2026-09-20')

            # Se materializar o mês atual, não deve duplicar
            self.lancar(
                self.a.conta, 'EXPENSE', '150.00', status='PENDING',
                date=date(2026, 9, 20), category=self.a.despesa,
                description='Academia', recurring_source=serie,
            )
            comp2 = referencias.comprometido(self.a.usuario)
            self.assertEqual(comp2['recurring_pending'], '150.00')
            certos_set2 = planejamento.certos(self.a.usuario, 2026, 9)
            self.assertEqual(len(certos_set2.get(self.a.despesa.pk, [])), 1)
            self.assertEqual(certos_set2[self.a.despesa.pk][0]['status'], 'PENDING')

            # Próximo mês (outubro/2026) projeta normalmente mesmo sem transação criada
            certos_out = planejamento.certos(self.a.usuario, 2026, 10)
            self.assertEqual(len(certos_out.get(self.a.despesa.pk, [])), 1)
            self.assertEqual(certos_out[self.a.despesa.pk][0]['date'], '2026-10-20')

    def test_cancel_pending_reverte_antecipacao_fora_da_janela(self):
        inicio = hoje()
        r = self._criar_via_recurring(start_date=inicio.isoformat())
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        serie_id = r.data['id']
        proxima_original = r.data['next_due_date']

        # Antecipa o próximo ciclo (que está ~1 mês à frente, fora da janela de 5d)
        r_gen = self.cliente.post(f'{URL_RECURRING}{serie_id}/generate-now/', format='json')
        self.assertEqual(r_gen.status_code, status.HTTP_201_CREATED, r_gen.data)
        tx_id = r_gen.data['transaction']['id']
        self.assertGreater(r_gen.data['recurring']['next_due_date'], proxima_original)

        # Desfaz o pendente gerado
        r_cancel = self.cliente.post(
            f'{URL_RECURRING}{serie_id}/cancel-pending/',
            {'transaction_id': tx_id},
            format='json',
        )
        self.assertEqual(r_cancel.status_code, status.HTTP_200_OK, r_cancel.data)
        self.assertFalse(Transaction.objects.filter(pk=tx_id).exists())
        self.assertEqual(r_cancel.data['last_processed'], inicio.isoformat())
        self.assertEqual(r_cancel.data['next_due_date'], proxima_original)
        self.assertIsNone(r_cancel.data['next_pending_transaction'])

        # Motor não recria porque está fora da janela
        geradas, falhas = materializar_recorrencias(usuario=self.a.usuario)
        self.assertEqual((geradas, falhas), (0, 0))
        self.assertEqual(Transaction.objects.filter(recurring_source_id=serie_id).count(), 1)

    def test_cancel_pending_dentro_da_janela_nao_recria_nem_recusa_sem_pendente(self):
        em_2_dias = hoje() + timedelta(days=2)
        serie = RecurringTransaction.objects.create(
            user=self.a.usuario, description='Luz', amount=Decimal('180.00'),
            type='EXPENSE', account=self.a.conta, category=self.a.despesa,
            frequency='MONTHLY', start_date=em_2_dias, next_due_date=em_2_dias,
        )
        materializar_recorrencias(usuario=self.a.usuario)
        tx_pendente = Transaction.objects.get(recurring_source=serie, status='PENDING')

        r_cancel = self.cliente.post(
            f'{URL_RECURRING}{serie.pk}/cancel-pending/',
            {'transaction_id': str(tx_pendente.pk)},
            format='json',
        )
        self.assertEqual(r_cancel.status_code, status.HTTP_200_OK, r_cancel.data)
        self.assertFalse(Transaction.objects.filter(pk=tx_pendente.pk).exists())
        self.assertGreater(r_cancel.data['next_due_date'], em_2_dias.isoformat())

        # Rodar motor de novo não recria o ciclo cancelado
        geradas, _ = materializar_recorrencias(usuario=self.a.usuario)
        self.assertEqual(geradas, 0)

        # Sem pendente retorna 400
        r_vazio = self.cliente.post(f'{URL_RECURRING}{serie.pk}/cancel-pending/', format='json')
        self.assertEqual(r_vazio.status_code, status.HTTP_400_BAD_REQUEST)

        # Isolamento: outro usuário recebe 404
        serie_b = RecurringTransaction.objects.create(
            user=self.b.usuario, description='Alheia', amount=Decimal('10.00'),
            type='EXPENSE', account=self.b.conta, frequency='MONTHLY',
            start_date=hoje(), next_due_date=hoje(),
        )
        self.assertEqual(
            self.cliente.post(f'{URL_RECURRING}{serie_b.pk}/cancel-pending/', format='json').status_code,
            404,
        )

    def test_bulk_delete_escopo_current_and_future_e_all(self):
        saldo_inicial = self.saldo(self.a.conta)
        serie = RecurringTransaction.objects.create(
            user=self.a.usuario, description='Aluguel', amount=Decimal('500.00'),
            type='EXPENSE', account=self.a.conta, category=self.a.despesa,
            frequency='MONTHLY', start_date=date(2026, 8, 10),
            last_processed=date(2026, 10, 10), next_due_date=date(2026, 11, 10),
        )
        t_ago = self.lancar(
            self.a.conta, 'EXPENSE', '500.00', status='COMPLETED',
            date=date(2026, 8, 10), category=self.a.despesa, description='Aluguel', recurring_source=serie,
        )
        t_set = self.lancar(
            self.a.conta, 'EXPENSE', '500.00', status='COMPLETED',
            date=date(2026, 9, 10), category=self.a.despesa, description='Aluguel', recurring_source=serie,
        )
        t_out = self.lancar(
            self.a.conta, 'EXPENSE', '500.00', status='PENDING',
            date=date(2026, 10, 10), category=self.a.despesa, description='Aluguel', recurring_source=serie,
        )
        self.assertEqual(self.saldo(self.a.conta), saldo_inicial - Decimal('1000.00'))

        # CURRENT_AND_FUTURE a partir de t_set: remove apenas t_set e t_out, recalcula saldo
        # e mantém t_ago + regra ativa (regra só é gerenciada em Recorrentes)
        r_cf = self.cliente.delete(
            f'{URL_TRANSACTIONS}bulk-delete/?recurring_source={serie.pk}&scope=CURRENT_AND_FUTURE&transaction_id={t_set.pk}'
        )
        self.assertEqual(r_cf.status_code, status.HTTP_200_OK, r_cf.data)
        self.assertEqual(r_cf.data['deleted_count'], 2)
        self.assertEqual(
            list(Transaction.objects.filter(recurring_source=serie).values_list('pk', flat=True)),
            [t_ago.pk],
        )
        self.assertEqual(self.saldo(self.a.conta), saldo_inicial - Decimal('500.00'))
        serie.refresh_from_db()
        self.assertTrue(serie.is_active)
        self.assertEqual(serie.next_due_date, date(2026, 11, 10))
        self.assertEqual(serie.last_processed, date(2026, 8, 10))

        # Escopo ALL em outra série remove todas as transações (efetivadas + pendentes),
        # mas mantém a regra recorrente intacta e ativa
        serie2 = RecurringTransaction.objects.create(
            user=self.a.usuario, description='Seguro', amount=Decimal('200.00'),
            type='EXPENSE', account=self.a.conta, category=self.a.despesa,
            frequency='MONTHLY', start_date=date(2026, 8, 5),
            last_processed=date(2026, 9, 5), next_due_date=date(2026, 10, 5),
        )
        self.lancar(
            self.a.conta, 'EXPENSE', '200.00', status='COMPLETED',
            date=date(2026, 8, 5), category=self.a.despesa, description='Seguro', recurring_source=serie2,
        )
        self.lancar(
            self.a.conta, 'EXPENSE', '200.00', status='PENDING',
            date=date(2026, 9, 5), category=self.a.despesa, description='Seguro', recurring_source=serie2,
        )
        r_all = self.cliente.delete(
            f'{URL_TRANSACTIONS}bulk-delete/?recurring_source={serie2.pk}&scope=ALL'
        )
        self.assertEqual(r_all.status_code, status.HTTP_200_OK, r_all.data)
        self.assertEqual(r_all.data['deleted_count'], 2)
        self.assertFalse(Transaction.objects.filter(recurring_source=serie2).exists())
        serie2.refresh_from_db()
        self.assertTrue(serie2.is_active)
        self.assertEqual(serie2.next_due_date, date(2026, 10, 5))
        self.assertIsNone(serie2.last_processed)
        self.assertEqual(self.saldo(self.a.conta), saldo_inicial - Decimal('500.00'))

        # Escopo inválido / transaction_id inexistente ou conta excluída recebem 400
        self.assertEqual(
            self.cliente.delete(f'{URL_TRANSACTIONS}bulk-delete/?recurring_source={serie.pk}&scope=NOPE').status_code,
            400,
        )
        self.assertEqual(
            self.cliente.delete(
                f'{URL_TRANSACTIONS}bulk-delete/?recurring_source={serie.pk}&scope=CURRENT_AND_FUTURE'
            ).status_code,
            400,
        )
