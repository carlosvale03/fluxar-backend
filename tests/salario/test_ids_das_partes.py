"""
Salvar o plano mantendo os ids das partes (PLANO-05, PLANO-06, AD-059).

Com `id`, a parte é atualizada no lugar e mantém as categorias dela; sem
nenhum id antigo entre as partes enviadas (troca de modelo), o mapa de
categorias volta para a sugestão inicial, e os padrões de valor ficam.
"""
from decimal import Decimal

from salario.models import CategoriaNaParte, GestaoDoSalario, PadraoDeGasto, ParteDoPlano

from .base import URL_PLANO, SalarioTestCase, categoria, parte, plano_50_30_20

PARTE_NAO_ENCONTRADA = 'Parte não encontrada.'


def seis_potes():
    return [
        parte('Necessidades', 'PERCENT', '55.00', 'SALARY_ACCOUNT', reference='ESSENCIAL'),
        parte('Liberdade financeira', 'PERCENT', '10.00'),
        parte('Poupança para gastos futuros', 'PERCENT', '10.00'),
        parte('Educação', 'PERCENT', '10.00', 'SALARY_ACCOUNT'),
        parte('Diversão', 'PERCENT', '10.00', 'SALARY_ACCOUNT', reference='DISPENSAVEL'),
        parte('Doações', 'PERCENT', '5.00', 'SALARY_ACCOUNT'),
    ]


class IdsDasPartesTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        self.salvar_plano(plano_50_30_20())
        self.gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        self.partes = list(self.gestao.partes.order_by('ordem'))
        self.mercado = categoria(self.a, 'Mercado')
        self.lazer = categoria(self.a, 'Lazer')
        CategoriaNaParte.objects.create(gestao=self.gestao, categoria=self.mercado, parte=self.partes[0])
        CategoriaNaParte.objects.create(gestao=self.gestao, categoria=self.lazer, parte=self.partes[1])

    def com_ids(self, corpos, partes):
        return [{**corpo, 'id': str(p.pk)} for corpo, p in zip(corpos, partes)]

    def mapa(self):
        return dict(CategoriaNaParte.objects.filter(gestao=self.gestao).values_list('categoria_id', 'parte_id'))

    def test_salvar_com_os_mesmos_ids_mantem_os_ids_e_o_mapa(self):
        corpos = plano_50_30_20()
        corpos[0]['value'] = '60.00'
        corpos[1]['value'] = '20.00'

        resposta = self.salvar_plano(self.com_ids(corpos, self.partes))

        self.assertEqual([p['id'] for p in resposta.data['parts']], [str(p.pk) for p in self.partes])
        self.assertEqual([p['value'] for p in resposta.data['parts']], ['60.00', '20.00', '20.00'])
        self.assertEqual(self.mapa(), {self.mercado.pk: self.partes[0].pk, self.lazer.pk: self.partes[1].pk})

    def test_parte_nova_sem_id_e_criada_e_as_antigas_continuam(self):
        corpos = self.com_ids(plano_50_30_20(), self.partes)
        corpos[2]['value'] = '10.00'
        corpos.append(parte('Viagem', 'PERCENT', '10.00'))

        resposta = self.salvar_plano(corpos)

        ids = [p['id'] for p in resposta.data['parts']]
        self.assertEqual(ids[:3], [str(p.pk) for p in self.partes])
        self.assertNotIn(ids[3], ids[:3])
        self.assertEqual(ParteDoPlano.objects.filter(gestao=self.gestao).count(), 4)
        self.assertEqual(self.mapa(), {self.mercado.pk: self.partes[0].pk, self.lazer.pk: self.partes[1].pk})

    # PLANO-05 --------------------------------------------------------------

    def test_trocar_de_modelo_sem_nenhum_id_antigo_apaga_o_mapa_e_mantem_os_padroes(self):
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=self.mercado, valor=Decimal('400.00'))

        resposta = self.salvar_plano(seis_potes())

        self.assertEqual(len(resposta.data['parts']), 6)
        self.assertFalse(ParteDoPlano.objects.filter(pk__in=[p.pk for p in self.partes]).exists())
        self.assertEqual(self.mapa(), {})
        self.assertEqual(
            list(PadraoDeGasto.objects.filter(user=self.a.usuario).values_list('categoria_id', 'valor')),
            [(self.mercado.pk, Decimal('400.00'))],
        )

    # PLANO-06 --------------------------------------------------------------

    def test_salvar_sem_uma_das_partes_deixa_as_categorias_dela_sem_parte(self):
        corpos = self.com_ids(plano_50_30_20(), self.partes)
        sem_dispensaveis = [corpos[0], corpos[2]]

        resposta = self.salvar_plano(sem_dispensaveis)

        self.assertEqual([p['id'] for p in resposta.data['parts']], [str(self.partes[0].pk), str(self.partes[2].pk)])
        self.assertFalse(ParteDoPlano.objects.filter(pk=self.partes[1].pk).exists())
        self.assertEqual(self.mapa(), {self.mercado.pk: self.partes[0].pk, self.lazer.pk: None})

    # AD-010 ----------------------------------------------------------------

    def test_id_de_parte_de_outro_usuario_responde_400_igual_a_inexistente(self):
        self.client.force_authenticate(user=self.b.usuario)
        self.salvar_plano(plano_50_30_20())
        parte_de_b = GestaoDoSalario.objects.get(user=self.b.usuario).partes.first()
        self.client.force_authenticate(user=self.a.usuario)

        respostas = []
        inexistente = ParteDoPlano.objects.order_by('-pk').first().pk + 1000
        for pk in (parte_de_b.pk, inexistente):
            corpos = self.com_ids(plano_50_30_20(), self.partes)
            corpos[1]['id'] = str(pk)
            respostas.append(self.client.put(URL_PLANO, {'parts': corpos}, format='json'))

        for resposta in respostas:
            self.assertEqual(resposta.status_code, 400)
            self.assertEqual(resposta.data['parts'][1], {'id': [PARTE_NAO_ENCONTRADA]})
        self.assertEqual(respostas[0].data, respostas[1].data)
        # Nada mudou nos dois planos
        self.assertEqual(ParteDoPlano.objects.get(pk=parte_de_b.pk).gestao.user_id, self.b.usuario.pk)
        self.assertEqual(self.mapa(), {self.mercado.pk: self.partes[0].pk, self.lazer.pk: self.partes[1].pk})
