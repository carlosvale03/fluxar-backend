"""
Gastos que se repetem todo mês e o dinheiro comprometido do mês (AD-069).

Hoje é 08/11/2026: a janela dos que se repetem é agosto a outubro.
"""
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal

from salario import planejamento, repetidos
from accounts.models import Account
from salario.models import GestaoDoSalario, RepeticaoDispensada
from transactions.models import ClasseDeDespesa

from .base import SalarioTestCase, categoria, despesa, distribuir, hoje_em, receita
from .test_ids_das_partes import seis_potes

URL_REPETICOES = '/api/salary/month-plan/repeats/'


class ComprometidoTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        relogio = hoje_em(2026, 11, 8)
        relogio.start()
        self.addCleanup(relogio.stop)
        essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.mercado = categoria(self.a, 'Mercado', classe=essencial)
        self.saude = categoria(self.a, 'Saúde', classe=essencial)
        self.lazer = categoria(self.a, 'Lazer')
        self.salvar_plano(seis_potes())
        receita(self.a, '4000.00', date(2026, 11, 5))
        # Mercado e Saúde em Necessidades; Lazer fora dos potes
        distribuir(self.a.usuario)

    def mensal(self, cat, descricoes, valores=('100.00', '100.00', '100.00'), dias=(10, 10, 10), meses=(8, 9, 10)):
        for mes, descricao, valor, dia in zip(meses, descricoes, valores, dias):
            despesa(self.a, valor, date(2026, mes, dia), cat, description=descricao)

    def repetidos(self, ano=2026, mes=11):
        return {
            categoria_id: [(c['description'], c['date'], c['amount']) for c in lista]
            for categoria_id, lista in repetidos.repetidos(self.a.usuario, ano, mes).items()
        }

    def montar(self, ano=2026, mes=11):
        return planejamento.montar(self.a.usuario, ano, mes)

    @staticmethod
    def categoria_no_pote(corpo, pote, nome):
        parte = next(p for p in corpo['parts'] if p['name'] == pote)
        return next(c for c in parte['categories'] if c['category_name'] == nome)


class GastoQueSeRepeteTests(ComprometidoTestCase):

    def test_gasto_uma_vez_por_mes_vira_certo_no_dia_mediano_com_o_ultimo_valor(self):
        self.mensal(self.saude, ['Plano de saúde'] * 3, valores=('300.00', '305.00', '310.00'), dias=(9, 12, 10))

        saude = self.categoria_no_pote(self.montar(), 'Necessidades', 'Saúde')

        self.assertEqual(
            [(c['description'], c['date'], c['amount'], c['origin'], c['key']) for c in saude['certain']],
            [('Plano de saúde', '2026-11-10', '310.00', 'repeat', 'plano de saude')],
        )
        # Média 305 (arredondada para cima), certos 310: o previsto não fica abaixo dos certos
        self.assertEqual((saude['forecast'], saude['forecast_origin']), ('310.00', 'certos'))

    def test_dois_meses_incluindo_o_ultimo_bastam(self):
        self.mensal(self.saude, ['HBO', 'HBO'], meses=(9, 10))

        self.assertEqual(self.repetidos(), {self.saude.pk: [('HBO', '2026-11-10', Decimal('100.00'))]})

    def test_o_que_nao_e_um_gasto_mensal_unico_nao_se_repete(self):
        # Mais de um no mesmo mês
        self.mensal(self.mercado, ['Supermercado'] * 3)
        despesa(self.a, '40.00', date(2026, 10, 25), self.mercado, description='Supermercado')
        # Fora do mês mais recente da janela
        self.mensal(self.saude, ['Academia', 'Academia'], meses=(8, 9))
        # Valor variando mais de 10% do último
        self.mensal(self.saude, ['Farmácia'] * 3, valores=('100.00', '100.00', '120.00'))
        # Um mês só
        self.mensal(self.lazer, ['Show'], meses=(10,))

        self.assertEqual(self.repetidos(), {})

    def test_lancado_no_mes_em_qualquer_status_sai_da_lista(self):
        self.mensal(self.saude, ['Plano de saúde'] * 3)
        self.mensal(self.lazer, ['HBO'] * 3)
        despesa(self.a, '100.00', date(2026, 11, 10), self.saude, status='PENDING', description='PLANO DE SAUDE')
        despesa(self.a, '100.00', date(2026, 11, 3), self.lazer, description='HBO')

        self.assertEqual(self.repetidos(), {})

    def test_parcela_seguinte_leva_o_numero_seguinte_e_a_ultima_para(self):
        self.mensal(self.mercado, ['Cadeira (1/5)', 'Cadeira (2/5)', 'Cadeira (3/5)'])
        self.mensal(self.saude, ['Canal (4/6)', 'Canal (5/6)', 'Canal (6/6)'])

        self.assertEqual(self.repetidos(), {self.mercado.pk: [('Cadeira (4/5)', '2026-11-10', Decimal('100.00'))]})

    def test_no_mes_seguinte_o_ultimo_e_o_lancado_no_mes_atual(self):
        self.mensal(self.mercado, ['Cadeira (1/5)', 'Cadeira (2/5)', 'Cadeira (3/5)'])
        self.mensal(self.saude, ['Canal (3/4)', 'Canal (4/4)'], meses=(9, 10))
        self.mensal(self.lazer, ['Curso (1/4)', 'Curso (2/4)', 'Curso (3/4)'])
        despesa(self.a, '100.00', date(2026, 11, 10), self.mercado, status='PENDING', description='Cadeira (4/5)')
        despesa(self.a, '100.00', date(2026, 11, 10), self.lazer, status='PENDING', description='Curso (4/4)')

        self.assertEqual(self.repetidos(2026, 12), {self.mercado.pk: [('Cadeira (5/5)', '2026-12-10', Decimal('100.00'))]})

    def test_mes_passado_nao_tem_gasto_que_se_repete(self):
        self.mensal(self.saude, ['HBO'] * 3, meses=(7, 8, 9))

        self.assertEqual(self.repetidos(2026, 10), {})


class ComprometidoDoMesTests(ComprometidoTestCase):

    def test_comprometido_junta_certos_repetidos_e_pendentes_sem_categoria_com_a_situacao(self):
        self.mensal(self.saude, ['Plano de saúde'] * 3, valores=('300.00',) * 3, dias=(5, 5, 5))
        self.mensal(self.lazer, ['HBO'] * 3, valores=('50.00',) * 3, dias=(20, 20, 20))
        despesa(self.a, '120.00', date(2026, 11, 3), self.mercado, description='Feira (2/3)', is_installment=True)
        despesa(self.a, '200.00', date(2026, 11, 6), self.mercado, status='PENDING', description='Fatura')
        despesa(self.a, '80.00', date(2026, 11, 15), self.mercado, status='PENDING', description='Gás')
        despesa(self.a, '30.00', date(2026, 11, 12), status='PENDING', description='Sem categoria')

        comprometido = self.montar()['committed']

        self.assertEqual(
            [
                (i['description'], i['date'], i['amount'], i['status'], i['category_name'], i['part'] and i['part']['name'])
                for i in comprometido['items']
            ],
            [
                ('Feira (2/3)', '2026-11-03', '120.00', 'paid', 'Mercado', 'Necessidades'),
                ('Plano de saúde', '2026-11-05', '300.00', 'late', 'Saúde', 'Necessidades'),
                ('Fatura', '2026-11-06', '200.00', 'late', 'Mercado', 'Necessidades'),
                ('Sem categoria', '2026-11-12', '30.00', 'pending', None, None),
                ('Gás', '2026-11-15', '80.00', 'pending', 'Mercado', 'Necessidades'),
                ('HBO', '2026-11-20', '50.00', 'expected', 'Lazer', None),
            ],
        )
        self.assertEqual(
            {k: v for k, v in comprometido.items() if k not in ('items', 'accounts')},
            {
                'total': '780.00', 'paid': '120.00', 'to_pay': '310.00', 'repeats': '350.00',
                'outside': '80.00', 'late_count': 2, 'free': '3220.00',
            },
        )

    def test_cada_pote_traz_o_comprometido_das_categorias_dele(self):
        self.mensal(self.saude, ['Plano de saúde'] * 3, valores=('300.00',) * 3)
        despesa(self.a, '200.00', date(2026, 11, 20), self.mercado, status='PENDING', description='Fatura')
        despesa(self.a, '90.00', date(2026, 11, 20), self.lazer, status='PENDING', description='Show')

        partes = {p['name']: p['committed'] for p in self.montar()['parts']}

        self.assertEqual(partes['Necessidades'], '500.00')
        self.assertEqual(partes['Diversão'], '0.00')

    def test_sem_total_no_mes_o_livre_e_nulo(self):
        self.mensal(self.saude, ['Plano de saúde'] * 3)

        comprometido = self.montar(2026, 12)['committed']

        self.assertEqual((comprometido['total'], comprometido['free']), ('100.00', None))


class NaoRepeteMaisTests(ComprometidoTestCase):

    def corpo(self, repete, **extra):
        return {'year': 2026, 'month': 11, 'key': 'plano de saude', 'category': str(self.saude.pk), 'repeats': repete, **extra}

    def test_nao_repete_mais_tira_o_gasto_e_desfazer_traz_de_volta(self):
        self.mensal(self.saude, ['Plano de saúde'] * 3)

        resposta = self.client.post(URL_REPETICOES, self.corpo(False), format='json')

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual(resposta.data['committed']['items'], [])
        self.assertEqual(self.repetidos(2026, 12), {})

        resposta = self.client.post(URL_REPETICOES, self.corpo(True), format='json')

        self.assertEqual(resposta.status_code, 200, resposta.data)
        self.assertEqual([i['description'] for i in resposta.data['committed']['items']], ['Plano de saúde'])
        self.assertFalse(RepeticaoDispensada.objects.exists())

    def test_gasto_do_grupo_depois_da_dispensa_volta_a_repetir(self):
        self.mensal(self.saude, ['Plano de saúde'] * 3)
        RepeticaoDispensada.objects.create(
            gestao=GestaoDoSalario.objects.get(user=self.a.usuario), chave='plano de saude', categoria=self.saude,
        )
        RepeticaoDispensada.objects.update(dispensada_em=datetime(2026, 9, 15, 15, tzinfo=dt_timezone.utc))

        self.assertEqual(self.repetidos(), {self.saude.pk: [('Plano de saúde', '2026-11-10', Decimal('100.00'))]})

    def test_mes_passado_e_categoria_de_outro_usuario_sao_recusados(self):
        de_b = categoria(self.b, 'Saúde')

        passado = self.client.post(URL_REPETICOES, self.corpo(False, month=10), format='json')
        de_outro = self.client.post(URL_REPETICOES, self.corpo(False, category=str(de_b.pk)), format='json')

        self.assertEqual(passado.status_code, 400)
        self.assertEqual(de_outro.status_code, 400)
        self.assertFalse(RepeticaoDispensada.objects.exists())


URL_CONTAS = '/api/salary/month-plan/accounts/'


class DinheiroEmContaTests(ComprometidoTestCase):
    """
    AD-070. O setUp tem o salário de R$ 4.000 efetivado na Corrente em
    05/11; os saldos são fixados aqui para não depender do cálculo.
    """

    def setUp(self):
        super().setUp()
        self.saldos(conta='4500.00', poupanca='1000.00', cofrinho='300.00')
        # A pagar R$ 200 e se repete R$ 100; o já pago (R$ 50) já saiu das contas
        despesa(self.a, '200.00', date(2026, 11, 20), self.mercado, status='PENDING', description='Fatura')
        despesa(self.a, '50.00', date(2026, 11, 3), self.mercado, description='Feira (2/3)', is_installment=True)
        self.mensal(self.saude, ['Plano de saúde'] * 3)
        self.saldos(conta='4500.00', poupanca='1000.00', cofrinho='300.00')

    def saldos(self, **valores):
        for nome, valor in valores.items():
            Account.objects.filter(pk=getattr(self.a, nome).pk).update(balance=Decimal(valor))

    def contas(self, ano=2026, mes=11):
        return self.montar(ano, mes)['committed']['accounts']

    def test_por_padrao_fica_desligado_com_todas_as_contas_ativas_marcadas(self):
        Account.objects.create(user=self.a.usuario, name='Antiga', balance=Decimal('999.00'), is_active=False)

        contas = self.contas()

        self.assertEqual(
            [(c['name'], c['balance'], c['salary'], c['included']) for c in contas['items']],
            [
                # A Carteira é criada com o usuário
                ('Carteira', '0.00', '0.00', True),
                ('Cofrinho A', '300.00', '0.00', True),
                ('Corrente A', '4500.00', '4000.00', True),
                ('Poupança A', '1000.00', '0.00', True),
            ],
        )
        self.assertEqual(
            {k: v for k, v in contas.items() if k != 'items'},
            {
                'show': False, 'balance': '5800.00', 'salary': '4000.00', 'balance_without_salary': '1800.00',
                # 4000 de salário + 1800 em conta sem o salário - 300 que ainda vão sair
                'free': '5500.00', 'included_count': 4,
            },
        )

    def test_ligar_e_escolher_as_contas_vale_para_os_meses_seguintes(self):
        resposta = self.client.put(
            URL_CONTAS,
            {'year': 2026, 'month': 11, 'show': True, 'accounts': [str(self.a.conta.pk), str(self.a.poupanca.pk)]},
            format='json',
        )

        self.assertEqual(resposta.status_code, 200, resposta.data)
        contas = resposta.data['committed']['accounts']
        self.assertEqual((contas['show'], contas['balance'], contas['included_count']), (True, '5500.00', 2))
        self.assertEqual([c['included'] for c in contas['items']], [False, False, True, True])
        self.assertEqual(self.contas(2026, 12)['included_count'], 2)

    def test_so_ligar_mantem_a_escolha_e_conta_nova_entra_sozinha(self):
        self.client.put(
            URL_CONTAS, {'year': 2026, 'month': 11, 'show': True, 'accounts': [str(self.a.conta.pk)]}, format='json',
        )
        self.client.put(URL_CONTAS, {'year': 2026, 'month': 11, 'show': False}, format='json')
        nova = Account.objects.create(user=self.a.usuario, name='Nova')
        Account.objects.filter(pk=nova.pk).update(balance=Decimal('70.00'))

        contas = self.contas()

        self.assertEqual((contas['show'], contas['balance'], contas['included_count']), (False, '4570.00', 2))

    def test_salario_pendente_nao_sai_do_saldo(self):
        receita(self.a, '500.00', date(2026, 11, 25), status='PENDING', conta=self.a.poupanca)
        self.saldos(conta='4500.00', poupanca='1000.00', cofrinho='300.00')

        contas = self.contas()

        self.assertEqual((contas['salary'], contas['balance_without_salary']), ('4000.00', '1800.00'))
        # O salário do mês sobe para 4500, e a parte pendente ainda vai entrar
        self.assertEqual(contas['free'], '6000.00')

    def test_conta_de_outro_usuario_ou_inativa_e_recusada(self):
        inativa = Account.objects.create(user=self.a.usuario, name='Antiga', is_active=False)

        for conta in (self.b.conta, inativa):
            resposta = self.client.put(
                URL_CONTAS, {'year': 2026, 'month': 11, 'show': True, 'accounts': [str(conta.pk)]}, format='json',
            )
            self.assertEqual(resposta.status_code, 400)
        self.assertFalse(GestaoDoSalario.objects.get(user=self.a.usuario).mostrar_contas)
