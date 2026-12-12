"""
Acesso no /auth/me e página de planos (PERM-17 e PERM-27).

O `/auth/me` informa o plano real, se o usuário é administrador, se a
liberação para testes está ligada, os recursos liberados e, para cada limite,
o valor e o uso atual. `GET /api/plans/` mostra o que cada plano libera e o
plano do usuário; exige login, mas não exige ser administrador.
"""
from datetime import timedelta

from django.utils import timezone
from rest_framework import status

from accounts.models import Account
from api.models import User
from transactions.models import Category

from .base import LIMITES, RECURSOS, PermissoesTestCase, criar_admin, criar_usuario, fechar, liberacao_de_testes

ME = '/api/auth/me/'
PLANOS = '/api/plans/'


class AcessoNoMeTests(PermissoesTestCase):

    def setUp(self):
        super().setUp()
        self.usuario = criar_usuario('comum')
        Account.objects.filter(user=self.usuario).delete()
        Account.objects.create(user=self.usuario, name='Corrente', type='CHECKING')
        self.client.force_authenticate(user=self.usuario)

    def test_comum_com_limite_de_2_contas_e_1_conta(self):
        liberacao_de_testes(False)
        fechar('limite_contas', limite=2)
        fechar('metas')

        access = self.client.get(ME).data['access']

        self.assertEqual(
            {k: access[k] for k in ('is_admin', 'testing_unlock', 'plan')},
            {'is_admin': False, 'testing_unlock': False, 'plan': 'COMMON'},
        )
        self.assertEqual(set(access['features']), set(RECURSOS))
        self.assertIs(access['features']['metas'], False)
        self.assertTrue(all(access['features'][c] is True for c in RECURSOS if c != 'metas'))
        self.assertEqual(set(access['limits']), set(LIMITES))
        self.assertEqual(access['limits']['limite_contas'], {'limit': 2, 'used': 1})
        self.assertEqual(access['limits']['limite_metas'], {'limit': None, 'used': 0})
        categorias = Category.objects.filter(user=self.usuario, is_active=True, parent__isnull=True).count()
        self.assertEqual(access['limits']['limite_categorias'], {'limit': None, 'used': 0})
        # O uso de subcategorias é por categoria-pai e vem na tela de categorias
        self.assertEqual(access['limits']['limite_subcategorias'], {'limit': None})

    def test_com_a_liberacao_ligada_tudo_vem_liberado_com_o_plano_real(self):
        fechar('metas')
        fechar('limite_contas', limite=0)
        liberacao_de_testes(True)

        access = self.client.get(ME).data['access']

        self.assertIs(access['testing_unlock'], True)
        self.assertEqual(access['plan'], 'COMMON')
        self.assertEqual(access['features'], {c: True for c in RECURSOS})
        self.assertEqual(access['limits']['limite_contas'], {'limit': None, 'used': 1})
        self.assertEqual(self.client.get(ME).data['plan'], 'COMMON')

    def test_admin_aparece_como_administrador_com_tudo_liberado(self):
        liberacao_de_testes(False)
        fechar('metas')
        self.client.force_authenticate(user=criar_admin())
        access = self.client.get(ME).data['access']
        self.assertIs(access['is_admin'], True)
        self.assertIs(access['features']['metas'], True)

    def test_mudanca_de_plano_aparece_na_requisicao_seguinte(self):
        liberacao_de_testes(False)
        fechar('metas')
        self.assertIs(self.client.get(ME).data['access']['features']['metas'], False)
        User.objects.filter(pk=self.usuario.pk).update(plan='PREMIUM')
        self.client.force_authenticate(user=User.objects.get(pk=self.usuario.pk))
        access = self.client.get(ME).data['access']
        self.assertEqual(access['plan'], 'PREMIUM')
        self.assertIs(access['features']['metas'], True)

    def test_painel_admin_nao_mostra_o_acesso_do_usuario(self):
        self.client.force_authenticate(user=criar_admin())
        resposta = self.client.get(f'/api/admin/users/{self.usuario.pk}/')
        self.assertEqual(resposta.status_code, status.HTTP_200_OK)
        self.assertNotIn('access', resposta.data)

    def test_trial_de_14_dias_libera_recursos_do_premium_para_usuario_comum(self):
        liberacao_de_testes(False)
        fechar('gestao_do_salario', 'COMMON')
        fechar('exportacao_pdf', 'PREMIUM')
        User.objects.filter(pk=self.usuario.pk).update(trial_ends_at=timezone.now() + timedelta(days=14))
        self.client.force_authenticate(user=User.objects.get(pk=self.usuario.pk))

        access = self.client.get(ME).data['access']

        self.assertEqual(access['plan'], 'COMMON')
        self.assertEqual(access['effective_plan'], 'PREMIUM')
        self.assertIs(access['trial_active'], True)
        self.assertGreaterEqual(access['trial_days_left'], 13)
        self.assertIs(access['features']['gestao_do_salario'], True)
        self.assertIs(access['features']['exportacao_pdf'], False)

    def test_trial_expirado_volta_para_regras_do_comum(self):
        liberacao_de_testes(False)
        fechar('gestao_do_salario', 'COMMON')
        User.objects.filter(pk=self.usuario.pk).update(trial_ends_at=timezone.now() - timedelta(days=1))
        self.client.force_authenticate(user=User.objects.get(pk=self.usuario.pk))

        access = self.client.get(ME).data['access']

        self.assertEqual(access['effective_plan'], 'COMMON')
        self.assertIs(access['trial_active'], False)
        self.assertEqual(access['trial_days_left'], 0)
        self.assertIs(access['features']['gestao_do_salario'], False)


class PaginaDePlanosTests(PermissoesTestCase):

    def test_mostra_as_24_travas_com_os_valores_dos_tres_planos_e_o_plano_do_usuario(self):
        fechar('exportacao_pdf', 'COMMON')
        fechar('limite_contas', 'PREMIUM', limite=5)
        self.client.force_authenticate(user=criar_usuario('premium', plan='PREMIUM'))

        resposta = self.client.get(PLANOS)

        self.assertEqual(resposta.status_code, status.HTTP_200_OK)
        self.assertEqual(resposta.data['plan'], 'PREMIUM')
        catalogo = {t['key']: t for t in resposta.data['catalog']}
        self.assertEqual([t['key'] for t in resposta.data['catalog']], RECURSOS + LIMITES)
        for item in catalogo.values():
            self.assertTrue(item['name'] and item['description'])
            self.assertEqual(set(item['values']), {'COMMON', 'ESSENTIAL', 'PREMIUM', 'PREMIUM_PLUS'})
        self.assertEqual(catalogo['exportacao_pdf']['type'], 'feature')
        self.assertEqual(
            catalogo['exportacao_pdf']['values'],
            {'COMMON': False, 'ESSENTIAL': True, 'PREMIUM': True, 'PREMIUM_PLUS': True},
        )
        self.assertEqual(catalogo['limite_contas']['type'], 'limit')
        self.assertEqual(
            catalogo['limite_contas']['values'],
            {'COMMON': {'limit': None}, 'ESSENTIAL': {'limit': None}, 'PREMIUM': {'limit': 5}, 'PREMIUM_PLUS': {'limit': None}},
        )

    def test_exige_login_mas_nao_exige_admin(self):
        self.assertEqual(self.client.get(PLANOS).status_code, status.HTTP_401_UNAUTHORIZED)
        self.client.force_authenticate(user=criar_usuario('comum'))
        self.assertEqual(self.client.get(PLANOS).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(PLANOS, {'plano': 'x'}).status_code, status.HTTP_400_BAD_REQUEST)


class NovasTravasEAdequacaoTests(PermissoesTestCase):

    def test_comum_permite_carteira_e_conta_corrente_e_bloqueia_poupanca(self):
        liberacao_de_testes(False)
        fechar('contas_avancadas', 'COMMON')
        fechar('limite_contas', 'COMMON', limite=2)
        usuario = criar_usuario('comum_contas', plan='COMMON')
        self.client.force_authenticate(user=usuario)

        # O cadastro já cria 1 WALLET padrão; a 1ª CHECKING deve passar
        r_checking = self.client.post('/api/accounts/', {
            'name': 'Banco X', 'type': 'CHECKING', 'initial_balance': '0.00',
        }, format='json')
        self.assertEqual(r_checking.status_code, status.HTTP_201_CREATED)

        # 2ª CHECKING deve ser bloqueada (limite_contas / regra 1 WALLET + 1 CHECKING)
        r_checking2 = self.client.post('/api/accounts/', {
            'name': 'Banco Y', 'type': 'CHECKING', 'initial_balance': '0.00',
        }, format='json')
        self.assertEqual(r_checking2.status_code, status.HTTP_403_FORBIDDEN)

        # SAVINGS deve ser bloqueada mesmo se ainda houvesse espaço
        r_savings = self.client.post('/api/accounts/', {
            'name': 'Poupança', 'type': 'SAVINGS', 'initial_balance': '0.00',
        }, format='json')
        self.assertEqual(r_savings.status_code, status.HTTP_403_FORBIDDEN)

    def test_comum_bloqueia_categoria_customizada_e_limita_transacoes_e_parcelas(self):
        from datetime import date
        from accounts.models import Account, CreditCard
        from transactions.models import Category

        liberacao_de_testes(False)
        fechar('categorias_customizadas', 'COMMON')
        fechar('limite_transacoes_dia', 'COMMON', limite=5)
        fechar('limite_parcelas', 'COMMON', limite=2)

        usuario = criar_usuario('comum_limites', plan='COMMON')
        self.client.force_authenticate(user=usuario)

        r_cat = self.client.post('/api/categories/', {
            'name': 'Custom', 'type': 'EXPENSE',
        }, format='json')
        self.assertEqual(r_cat.status_code, status.HTTP_403_FORBIDDEN)

        conta = Account.objects.filter(user=usuario, is_active=True).first()
        categoria = Category.objects.filter(user=usuario, type='EXPENSE', is_active=True).first()
        hoje_iso = date.today().isoformat()

        for i in range(5):
            r_tx = self.client.post('/api/transactions/', {
                'account': conta.id,
                'category': categoria.id,
                'type': 'EXPENSE',
                'amount': '10.00',
                'date': hoje_iso,
                'description': f'Tx {i}',
            }, format='json')
            self.assertEqual(r_tx.status_code, status.HTTP_201_CREATED)

        # 6ª transação no mesmo dia deve ser bloqueada
        r_tx6 = self.client.post('/api/transactions/', {
            'account': conta.id,
            'category': categoria.id,
            'type': 'EXPENSE',
            'amount': '10.00',
            'date': hoje_iso,
            'description': 'Tx 6',
        }, format='json')
        self.assertEqual(r_tx6.status_code, status.HTTP_403_FORBIDDEN)

        # Cartão: 2 parcelas OK, 3 parcelas bloqueado (limpa transações para testar parcelas sem bater no limite/dia)
        from transactions.models import Transaction
        Transaction.objects.filter(user=usuario).delete()
        cartao = CreditCard.objects.create(
            user=usuario, name='Card', limit='1000.00', closing_day=10, due_day=20,
        )
        r_2x = self.client.post('/api/transactions/credit-card-expense/', {
            'credit_card': cartao.id,
            'category': categoria.id,
            'amount': '100.00',
            'date': hoje_iso,
            'description': 'Compra 2x',
            'installments': 2,
        }, format='json')
        self.assertEqual(r_2x.status_code, status.HTTP_201_CREATED)

        r_3x = self.client.post('/api/transactions/credit-card-expense/', {
            'credit_card': cartao.id,
            'category': categoria.id,
            'amount': '150.00',
            'date': hoje_iso,
            'description': 'Compra 3x',
            'installments': 3,
        }, format='json')
        self.assertEqual(r_3x.status_code, status.HTTP_403_FORBIDDEN)

    def test_adequacao_pos_trial_mantem_escolhidas_e_desativa_excedentes(self):
        from accounts.models import Account
        from transactions.models import Category

        liberacao_de_testes(False)
        fechar('contas_avancadas', 'COMMON')
        fechar('categorias_customizadas', 'COMMON')
        fechar('limite_contas', 'COMMON', limite=2)

        usuario = criar_usuario('pos_trial', plan='COMMON')
        carteira = Account.objects.filter(user=usuario, type='WALLET').first()
        cc1 = Account.objects.create(user=usuario, name='Nubank', type='CHECKING', balance='0.00')
        cc2 = Account.objects.create(user=usuario, name='Itaú', type='CHECKING', balance='0.00')
        poupanca = Account.objects.create(user=usuario, name='Poupança', type='SAVINGS', balance='0.00')
        cat_custom = Category.objects.create(user=usuario, name='Viagem', type='EXPENSE', is_default=False)

        self.client.force_authenticate(user=usuario)
        r_status = self.client.get('/api/plans/downgrade-status/')
        self.assertEqual(r_status.status_code, status.HTTP_200_OK)
        self.assertTrue(r_status.data['required'])
        self.assertTrue(r_status.data['accounts_required'])
        self.assertEqual(r_status.data['custom_categories_count'], 1)

        # Tentar manter poupança deve falhar
        r_bad = self.client.post('/api/plans/adequar/', {
            'keep_account_ids': [str(carteira.id), str(poupanca.id)],
        }, format='json')
        self.assertEqual(r_bad.status_code, status.HTTP_400_BAD_REQUEST)

        # Manter carteira + cc1
        r_ok = self.client.post('/api/plans/adequar/', {
            'keep_account_ids': [str(carteira.id), str(cc1.id)],
        }, format='json')
        self.assertEqual(r_ok.status_code, status.HTTP_200_OK)
        self.assertFalse(r_ok.data['downgrade_required'])

        carteira.refresh_from_db()
        cc1.refresh_from_db()
        cc2.refresh_from_db()
        poupanca.refresh_from_db()
        cat_custom.refresh_from_db()
        self.assertTrue(carteira.is_active)
        self.assertTrue(cc1.is_active)
        self.assertFalse(cc2.is_active)
        self.assertFalse(poupanca.is_active)
        self.assertFalse(cat_custom.is_active)

        # No plano COMMON não pode reativar cc2 nem poupança
        r_reativar = self.client.post(f'/api/accounts/{cc2.id}/reactivate/')
        self.assertEqual(r_reativar.status_code, status.HTTP_403_FORBIDDEN)

    def test_patch_nao_permite_trocar_tipo_de_conta_para_tipo_bloqueado_no_comum(self):
        liberacao_de_testes(False)
        fechar('contas_avancadas', 'COMMON')
        fechar('limite_contas', 'COMMON', limite=2)
        usuario = criar_usuario('comum_patch', plan='COMMON')
        self.client.force_authenticate(user=usuario)

        r_checking = self.client.post('/api/accounts/', {
            'name': 'Banco X', 'type': 'CHECKING', 'initial_balance': '0.00',
        }, format='json')
        self.assertEqual(r_checking.status_code, status.HTTP_201_CREATED)
        conta_id = r_checking.data['id']

        r_patch_savings = self.client.patch(f'/api/accounts/{conta_id}/', {'type': 'SAVINGS'}, format='json')
        self.assertEqual(r_patch_savings.status_code, status.HTTP_403_FORBIDDEN)

        r_patch_wallet = self.client.patch(f'/api/accounts/{conta_id}/', {'type': 'WALLET'}, format='json')
        self.assertEqual(r_patch_wallet.status_code, status.HTTP_403_FORBIDDEN)

        # Renomear a mesma conta continua liberado
        r_patch_nome = self.client.patch(f'/api/accounts/{conta_id}/', {'name': 'Banco X2'}, format='json')
        self.assertEqual(r_patch_nome.status_code, status.HTTP_200_OK)

    def test_adequacao_pendente_bloqueia_criacao_de_transacao_na_api(self):
        from datetime import date
        from accounts.models import Account
        from transactions.models import Category

        liberacao_de_testes(False)
        fechar('contas_avancadas', 'COMMON')
        fechar('limite_contas', 'COMMON', limite=2)

        usuario = criar_usuario('bloqueio_adequacao', plan='COMMON')
        carteira = Account.objects.filter(user=usuario, type='WALLET').first()
        Account.objects.create(user=usuario, name='Poupança', type='SAVINGS', balance='0.00')
        categoria = Category.objects.filter(user=usuario, type='EXPENSE', is_active=True).first()

        self.client.force_authenticate(user=usuario)
        r_tx = self.client.post('/api/transactions/', {
            'account': carteira.id,
            'category': categoria.id,
            'type': 'EXPENSE',
            'amount': '10.00',
            'date': date.today().isoformat(),
            'description': 'Tentativa antes de adequar',
        }, format='json')
        self.assertEqual(r_tx.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(r_tx.data['code'], 'downgrade_required')

    def test_transferencia_e_compra_parcelada_contam_uma_acao_no_limite_diario(self):
        from datetime import date
        from accounts.models import Account, CreditCard
        from transactions.models import Category

        liberacao_de_testes(False)
        fechar('limite_transacoes_dia', 'COMMON', limite=3)
        fechar('limite_parcelas', 'COMMON', limite=2)

        usuario = criar_usuario('contagem_acoes', plan='COMMON')
        carteira = Account.objects.filter(user=usuario, type='WALLET').first()
        cc = Account.objects.create(user=usuario, name='Banco', type='CHECKING', balance='100.00')
        cartao = CreditCard.objects.create(
            user=usuario, name='Card', limit='1000.00', closing_day=10, due_day=20,
        )
        categoria = Category.objects.filter(user=usuario, type='EXPENSE', is_active=True).first()
        hoje_iso = date.today().isoformat()

        self.client.force_authenticate(user=usuario)
        # 1ª ação: transferência (cria 2 registros, mas conta como 1 ação)
        r1 = self.client.post('/api/transactions/transfer/', {
            'account_from': cc.id,
            'account_to': carteira.id,
            'amount': '20.00',
            'date': hoje_iso,
            'description': 'Saque',
        }, format='json')
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED)

        # 2ª ação: compra parcelada 2x (cria 2 parcelas, mas conta como 1 ação)
        r2 = self.client.post('/api/transactions/credit-card-expense/', {
            'credit_card': cartao.id,
            'category': categoria.id,
            'amount': '100.00',
            'date': hoje_iso,
            'description': 'Compra 2x',
            'installments': 2,
        }, format='json')
        self.assertEqual(r2.status_code, status.HTTP_201_CREATED)

        # 3ª ação: despesa simples deve passar (total 3/3)
        r3 = self.client.post('/api/transactions/', {
            'account': carteira.id,
            'category': categoria.id,
            'type': 'EXPENSE',
            'amount': '10.00',
            'date': hoje_iso,
            'description': 'Café',
        }, format='json')
        self.assertEqual(r3.status_code, status.HTTP_201_CREATED)

        # 4ª ação: deve ser bloqueada (3/3 atingido)
        r4 = self.client.post('/api/transactions/', {
            'account': carteira.id,
            'category': categoria.id,
            'type': 'EXPENSE',
            'amount': '10.00',
            'date': hoje_iso,
            'description': 'Excedente',
        }, format='json')
        self.assertEqual(r4.status_code, status.HTTP_403_FORBIDDEN)
