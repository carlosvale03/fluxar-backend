"""
Categorias "A distribuir" e "Fora dos potes" (PMES-15 a PMES-18, PMES-20,
PMES-23, PMES-32, AD-061).

O cadastro já traz Casa, Comida e Educação na classe Essencial e Lazer na
Dispensável. Hoje é 01/11/2026.
"""
from datetime import date
from decimal import Decimal

from budgets.models import Budget
from salario import planejamento
from salario.models import CategoriaNaParte, GestaoDoSalario, PadraoDeGasto
from transactions.models import Category

from .base import SalarioTestCase, categoria, hoje_em, plano_50_30_20, receita
from .test_ids_das_partes import seis_potes


class ADistribuirTestCase(SalarioTestCase):

    def setUp(self):
        # O relógio antes do cadastro: as categorias padrão nascem em 01/11 (PMES-23)
        relogio = hoje_em(2026, 11, 1)
        relogio.start()
        self.addCleanup(relogio.stop)
        super().setUp()
        self.salvar_plano(seis_potes())
        receita(self.a, '4000.00', date(2026, 11, 1))
        self.casa = Category.objects.get(user=self.a.usuario, name='Casa', type='EXPENSE', parent__isnull=True)
        self.lazer = Category.objects.get(user=self.a.usuario, name='Lazer', type='EXPENSE')
        self.pets = categoria(self.a, 'Pets')
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=self.casa, valor=Decimal('500.00'))

    def montar(self):
        return planejamento.montar(self.a.usuario, 2026, 11)

    def parte(self, nome):
        return GestaoDoSalario.objects.get(user=self.a.usuario).partes.get(nome=nome)

    @staticmethod
    def a_distribuir(corpo):
        return {c['category_name']: c for c in corpo['to_distribute']}

    @staticmethod
    def nas_partes(corpo):
        return [c['category_name'] for p in corpo['parts'] for c in p['categories']]


class ADistribuirTests(ADistribuirTestCase):

    # PMES-15, PMES-17 --------------------------------------------------------

    def test_categoria_sem_linha_fica_fora_dos_potes_com_a_sugestao(self):
        corpo = self.montar()

        casa = self.a_distribuir(corpo)['Casa']
        self.assertEqual(casa['suggested_part'], {'id': str(self.parte('Necessidades').pk), 'name': 'Necessidades'})
        self.assertEqual((casa['forecast'], casa['part']), ('500.00', None))
        self.assertEqual(next(p for p in corpo['parts'] if p['name'] == 'Necessidades')['forecast_total'], '0.00')
        self.assertNotIn('Casa', self.nas_partes(corpo))
        self.assertNotIn('Casa', [c['category_name'] for c in corpo['unassigned']['categories']])
        # Sem sugestão (PMES-17)
        self.assertIsNone(self.a_distribuir(corpo)['Pets']['suggested_part'])

    # PMES-16 ---------------------------------------------------------------

    def test_as_com_previsto_vem_primeiro(self):
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=self.pets, valor=Decimal('80.00'))

        lista = [c['category_name'] for c in self.montar()['to_distribute']]

        self.assertEqual(lista[:2], ['Casa', 'Pets'])
        self.assertEqual(len(lista), Category.objects.filter(
            user=self.a.usuario, type='EXPENSE', is_active=True, parent__isnull=True,
        ).count())

    # PMES-18 ---------------------------------------------------------------

    def test_aceitar_sugestoes_grava_so_as_que_tem_sugestao(self):
        principais = set(Category.objects.filter(
            user=self.a.usuario, type='EXPENSE', is_active=True, parent__isnull=True,
        ).values_list('pk', flat=True))

        aceitas = planejamento.aceitar_sugestoes(self.a.usuario)

        gravadas = dict(CategoriaNaParte.objects.values_list('categoria_id', 'parte_id'))
        self.assertEqual(aceitas, len(principais) - 1)
        self.assertEqual(set(gravadas), principais - {self.pets.pk})
        self.assertEqual(gravadas[self.casa.pk], self.parte('Necessidades').pk)
        self.assertEqual(gravadas[self.lazer.pk], self.parte('Diversão').pk)
        corpo = self.montar()
        self.assertEqual(list(self.a_distribuir(corpo)), ['Pets'])
        self.assertEqual(next(p for p in corpo['parts'] if p['name'] == 'Necessidades')['forecast_total'], '500.00')
        # Aceitar de novo não muda nada
        self.assertEqual(planejamento.aceitar_sugestoes(self.a.usuario), 0)
        self.assertEqual(CategoriaNaParte.objects.count(), len(principais) - 1)

    # PMES-20, PMES-32 --------------------------------------------------------

    def test_linha_com_parte_nula_vai_para_fora_dos_potes_e_nao_para_a_distribuir(self):
        planejamento.mover(self.a.usuario, self.casa, None)
        planejamento.mover(self.a.usuario, self.lazer, None)

        corpo = self.montar()

        self.assertEqual([c['category_name'] for c in corpo['unassigned']['categories']], ['Casa'])
        self.assertEqual(corpo['unassigned']['forecast_total'], '500.00')
        self.assertEqual([c['category_name'] for c in corpo['unassigned']['without_forecast']], ['Lazer'])
        self.assertNotIn('Casa', self.a_distribuir(corpo))
        self.assertNotIn('Lazer', self.a_distribuir(corpo))
        # A "A distribuir" sem previsto não vai para o grupo "Fora dos potes"
        self.assertIn('Pets', self.a_distribuir(corpo))

    # PMES-23 ---------------------------------------------------------------

    def test_nova_e_so_a_categoria_criada_depois_da_primeira_gravacao(self):
        # Sem nada gravado, nenhuma é nova
        self.assertFalse(any(c['is_new'] for c in self.montar()['to_distribute']))
        planejamento.mover(self.a.usuario, self.lazer, self.parte('Diversão'))
        with hoje_em(2026, 11, 2):
            categoria(self.a, 'Academia')

        lista = self.a_distribuir(self.montar())

        self.assertTrue(lista['Academia']['is_new'])
        self.assertFalse(lista['Pets']['is_new'])
        self.assertFalse(lista['Casa']['is_new'])

    # PLANO-05, AD-059 --------------------------------------------------------

    def test_trocar_o_modelo_devolve_as_categorias_para_a_distribuir(self):
        planejamento.aceitar_sugestoes(self.a.usuario)

        self.salvar_plano(plano_50_30_20())

        corpo = self.montar()
        self.assertFalse(CategoriaNaParte.objects.exists())
        self.assertEqual(self.a_distribuir(corpo)['Casa']['suggested_part']['name'], 'Essenciais')
        self.assertEqual(self.nas_partes(corpo), [])

    # PLANO-26 --------------------------------------------------------------

    def test_aplicar_grava_a_rota_das_categorias_a_distribuir_com_previsto(self):
        planejamento.aplicar(self.a.usuario, 2026, 11)

        self.assertEqual(
            list(Budget.objects.filter(user=self.a.usuario, year=2026, month=11).values_list('category_id', 'amount_limit')),
            [(self.casa.pk, Decimal('500.00'))],
        )
