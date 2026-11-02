"""
Contas dos potes no plano (AD-066).

A primeira conta do pote é a do destino em conta e recebe as
transferências; as contas a mais (`extra_accounts`) também guardam o
dinheiro dele. Uma conta pertence a um pote só, como primeira ou a mais.
"""
from accounts.models import Account
from salario.models import ContaDoPote, ParteDoPlano

from .base import URL_PLANO, SalarioTestCase, parte

CONTA_NAO_ENCONTRADA = 'Conta não encontrada.'


def com_extras(corpo, *contas):
    return {**corpo, 'extra_accounts': [str(conta.pk) for conta in contas]}


class ContasDosPotesTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        self.vale = Account.objects.create(user=self.a.usuario, name='Vale alimentação A', type='CHECKING')
        self.inter = self.a.poupanca

    def plano(self, *extras_de_necessidades, lazer=None):
        return [
            com_extras(parte('Necessidades', 'PERCENT', '55.00', 'ACCOUNT', account=self.inter), *extras_de_necessidades),
            lazer or parte('Lazer', 'PERCENT', '45.00', 'SALARY_ACCOUNT'),
        ]

    def put(self, partes):
        return self.client.put(URL_PLANO, {'parts': partes}, format='json')

    def test_plano_grava_e_le_as_contas_do_pote_com_a_primeira_marcada(self):
        resposta = self.salvar_plano(self.plano(self.vale))

        necessidades = resposta.data['parts'][0]
        self.assertEqual(necessidades['accounts'], [
            {'id': str(self.inter.pk), 'name': 'Poupança A', 'primary': True},
            {'id': str(self.vale.pk), 'name': 'Vale alimentação A', 'primary': False},
        ])
        self.assertEqual(necessidades['extra_accounts'], [str(self.vale.pk)])
        self.assertEqual(resposta.data['parts'][1]['accounts'], [])
        self.assertEqual(self.client.get(URL_PLANO).data['parts'], resposta.data['parts'])

    def test_salvar_de_novo_mantem_o_id_e_troca_as_contas_a_mais(self):
        primeiro = self.salvar_plano(self.plano(self.vale)).data['parts']
        corpos = [{**corpo, 'id': p['id']} for corpo, p in zip(self.plano(self.a.cofrinho), primeiro)]

        resposta = self.salvar_plano(corpos)

        self.assertEqual([p['id'] for p in resposta.data['parts']], [p['id'] for p in primeiro])
        self.assertEqual(
            [c['name'] for c in resposta.data['parts'][0]['accounts']], ['Poupança A', 'Cofrinho A'],
        )
        self.assertEqual(list(ContaDoPote.objects.values_list('conta_id', flat=True)), [self.a.cofrinho.pk])

    def test_sem_extra_accounts_o_pote_fica_so_com_a_primeira(self):
        self.salvar_plano(self.plano(self.vale))

        resposta = self.salvar_plano([parte('Necessidades', 'PERCENT', '55.00', 'ACCOUNT', account=self.inter)])

        self.assertEqual(len(resposta.data['parts'][0]['accounts']), 1)
        self.assertFalse(ContaDoPote.objects.exists())

    def test_conta_a_mais_que_e_a_primeira_de_outro_pote_recebe_400(self):
        lazer = com_extras(parte('Lazer', 'PERCENT', '45.00', 'ACCOUNT', account=self.vale), self.inter)

        resposta = self.put(self.plano(lazer=lazer))

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data, {'parts': [
            {}, {'extra_accounts': ['A conta Poupança A já está no pote Necessidades.']},
        ]})
        self.assertFalse(ParteDoPlano.objects.exists())

    def test_primeira_conta_que_ja_e_conta_a_mais_de_outro_pote_recebe_400(self):
        lazer = parte('Lazer', 'PERCENT', '45.00', 'ACCOUNT', account=self.vale)

        resposta = self.put(self.plano(self.vale, lazer=lazer))

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data, {'parts': [
            {}, {'account': ['A conta Vale alimentação A já está no pote Necessidades.']},
        ]})

    def test_conta_a_mais_em_dois_potes_recebe_400(self):
        lazer = com_extras(parte('Lazer', 'PERCENT', '45.00', 'ACCOUNT', account=self.a.conta), self.vale)

        resposta = self.put(self.plano(self.vale, lazer=lazer))

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(
            resposta.data['parts'][1], {'extra_accounts': ['A conta Vale alimentação A já está no pote Necessidades.']},
        )

    def test_primeira_conta_repetida_em_dois_potes_recebe_400(self):
        lazer = parte('Lazer', 'PERCENT', '45.00', 'ACCOUNT', account=self.inter)

        resposta = self.put(self.plano(lazer=lazer))

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['parts'][1], {'account': ['A conta Poupança A já está no pote Necessidades.']})

    def test_conta_repetida_no_mesmo_pote_recebe_400(self):
        for extras in ((self.vale, self.vale), (self.inter,)):
            with self.subTest(extras=[c.name for c in extras]):
                resposta = self.put(self.plano(*extras))

                self.assertEqual(resposta.status_code, 400)
                self.assertEqual(
                    resposta.data['parts'][0], {'extra_accounts': [f'A conta {extras[0].name} aparece duas vezes no pote.']},
                )

    def test_conta_de_outro_usuario_recebe_a_mensagem_de_inexistente(self):
        resposta = self.put(self.plano(self.b.conta))

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['parts'][0], {'extra_accounts': [CONTA_NAO_ENCONTRADA]})
        self.assertFalse(ContaDoPote.objects.exists())

    def test_conta_a_mais_inativa_recebe_400(self):
        Account.objects.filter(pk=self.vale.pk).update(is_active=False)

        resposta = self.put(self.plano(self.vale))

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['parts'][0], {'extra_accounts': ['Escolha uma conta ativa ou uma meta ativa.']})

    def test_conta_a_mais_sem_a_primeira_conta_recebe_400(self):
        lazer = com_extras(parte('Lazer', 'PERCENT', '45.00', 'SALARY_ACCOUNT'), self.vale)

        resposta = self.put(self.plano(lazer=lazer))

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(resposta.data['parts'][1], {'extra_accounts': [
            'Escolha a conta que recebe as transferências antes das outras contas do pote.',
        ]})

    def test_conta_excluida_sai_do_pote(self):
        self.salvar_plano(self.plano(self.vale))

        self.vale.delete()

        self.assertEqual(self.client.get(URL_PLANO).data['parts'][0]['extra_accounts'], [])
