"""
Mapa de categorias nas partes (PLANO-01 a PLANO-04). Desde a AD-061, a
sugestão inicial (PLANO-02, PLANO-03) só vale para as categorias "A
distribuir", em `sugestoes_de_parte`; o mapa traz só a escolha gravada.

O cadastro já traz as categorias padrão, como Comida, Transporte e Educação
na classe Essencial e Lazer e Doação na Dispensável.
"""
from salario import planejamento
from salario.models import CategoriaNaParte, GestaoDoSalario
from transactions.models import Category, ClasseDeDespesa

from .base import SalarioTestCase, categoria, parte, plano_50_30_20
from .test_ids_das_partes import seis_potes


class MapaTestCase(SalarioTestCase):

    def setUp(self):
        super().setUp()
        self.essencial = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Essencial')
        self.dispensavel = ClasseDeDespesa.objects.get(user=self.a.usuario, nome='Dispensável')
        self.mercado = categoria(self.a, 'Mercado', classe=self.essencial)
        self.lazer = Category.objects.get(user=self.a.usuario, name='Lazer', type='EXPENSE')
        self.educacao = Category.objects.get(user=self.a.usuario, name='Educação', type='EXPENSE')

    def partes(self):
        return {p.nome: p.pk for p in GestaoDoSalario.objects.get(user=self.a.usuario).partes.all()}

    def mapa(self):
        return planejamento.mapa(self.a.usuario)

    def sugestoes(self):
        return planejamento.sugestoes_de_parte(self.a.usuario)


class SugestaoInicialTests(MapaTestCase):

    # PLANO-02 --------------------------------------------------------------

    def test_no_50_30_20_essencial_vai_para_essenciais_e_dispensavel_para_dispensaveis(self):
        self.salvar_plano(plano_50_30_20())
        partes = self.partes()

        mapa = self.sugestoes()

        self.assertEqual(mapa[self.mercado.pk], partes['Essenciais'])
        self.assertEqual(mapa[self.lazer.pk], partes['Dispensáveis'])
        self.assertEqual(mapa[self.educacao.pk], partes['Essenciais'])
        self.assertFalse(CategoriaNaParte.objects.exists())

    def test_nos_seis_potes_o_nome_da_parte_vale_sobre_a_classe(self):
        self.salvar_plano(seis_potes())
        partes = self.partes()

        mapa = self.sugestoes()

        self.assertEqual(mapa[self.educacao.pk], partes['Educação'])
        self.assertEqual(mapa[self.mercado.pk], partes['Necessidades'])
        self.assertEqual(mapa[self.lazer.pk], partes['Diversão'])

    def test_nome_igual_sem_acento_e_sem_caixa(self):
        self.salvar_plano(seis_potes())
        doacoes = categoria(self.a, 'DOACOES')

        self.assertEqual(self.sugestoes()[doacoes.pk], self.partes()['Doações'])

    def test_classe_sem_parte_correspondente_fica_sem_parte(self):
        self.salvar_plano([parte('Guardar', 'PERCENT', '10.00')])
        propria = ClasseDeDespesa.objects.create(
            user=self.a.usuario, nome='Pets', nome_normalizado='pets', cor='#000000',
        )
        pets = categoria(self.a, 'Ração', classe=propria)
        sem_classe = categoria(self.a, 'Diversos')

        mapa = self.sugestoes()

        self.assertIsNone(mapa[self.mercado.pk])
        self.assertIsNone(mapa[self.lazer.pk])
        self.assertIsNone(mapa[pets.pk])
        self.assertIsNone(mapa[sem_classe.pk])

    def test_classe_propria_nao_padrao_nao_vai_para_a_parte_de_referencia(self):
        self.salvar_plano(plano_50_30_20())
        propria = ClasseDeDespesa.objects.create(
            user=self.a.usuario, nome='Pets', nome_normalizado='pets', cor='#000000',
        )
        pets = categoria(self.a, 'Ração', classe=propria)

        self.assertIsNone(self.sugestoes()[pets.pk])

    # PLANO-03 --------------------------------------------------------------

    def test_classe_com_duas_partes_vai_para_a_primeira_na_ordem(self):
        self.salvar_plano([
            parte('Guardar', 'PERCENT', '10.00'),
            parte('Casa e comida', 'PERCENT', '40.00', 'SALARY_ACCOUNT', reference='ESSENCIAL'),
            parte('Contas', 'PERCENT', '20.00', 'SALARY_ACCOUNT', reference='ESSENCIAL'),
        ])

        self.assertEqual(self.sugestoes()[self.mercado.pk], self.partes()['Casa e comida'])

    # PLANO-01 --------------------------------------------------------------

    def test_so_categorias_principais_de_despesa_ativas_entram(self):
        self.salvar_plano(plano_50_30_20())
        feira = categoria(self.a, 'Feira', mae=self.mercado)
        inativa = categoria(self.a, 'Antiga', classe=self.essencial, is_active=False)

        mapa = self.mapa()

        self.assertNotIn(feira.pk, mapa)
        self.assertNotIn(inativa.pk, mapa)
        self.assertNotIn(self.a.salario.pk, mapa)
        self.assertEqual(
            set(mapa),
            set(Category.objects.filter(
                user=self.a.usuario, type='EXPENSE', is_active=True, parent__isnull=True,
            ).values_list('pk', flat=True)),
        )
        # Nada do outro usuário
        self.assertFalse(set(mapa) & set(Category.objects.filter(user=self.b.usuario).values_list('pk', flat=True)))


class MoverTests(MapaTestCase):

    def setUp(self):
        super().setUp()
        self.salvar_plano(plano_50_30_20())

    # PLANO-04 --------------------------------------------------------------

    def test_mover_grava_e_o_mapa_devolve_a_escolha(self):
        partes = self.partes()

        planejamento.mover(self.a.usuario, self.mercado, GestaoDoSalario.objects.get(
            user=self.a.usuario).partes.get(nome='Dispensáveis'))

        self.assertEqual(self.mapa()[self.mercado.pk], partes['Dispensáveis'])
        self.assertEqual(
            list(CategoriaNaParte.objects.values_list('categoria_id', 'parte_id')),
            [(self.mercado.pk, partes['Dispensáveis'])],
        )
        # As demais ficam "A distribuir", com a sugestão só para aceitar (AD-061)
        self.assertIsNone(self.mapa()[self.lazer.pk])
        self.assertIsNone(self.mapa()[self.educacao.pk])
        self.assertEqual(self.sugestoes()[self.lazer.pk], partes['Dispensáveis'])
        self.assertEqual(self.sugestoes()[self.educacao.pk], partes['Essenciais'])
        self.assertNotIn(self.mercado.pk, self.sugestoes())

    def test_mover_para_sem_parte_vale_sobre_a_sugestao(self):
        planejamento.mover(self.a.usuario, self.mercado, None)

        # "Fora dos potes", não "A distribuir" (PMES-20, AD-061)
        self.assertEqual(self.mapa()[self.mercado.pk], planejamento.FORA)
        self.assertNotIn(self.mercado.pk, self.sugestoes())

    def test_mover_de_novo_troca_a_mesma_linha(self):
        gestao = GestaoDoSalario.objects.get(user=self.a.usuario)
        planejamento.mover(self.a.usuario, self.mercado, None)

        planejamento.mover(self.a.usuario, self.mercado, gestao.partes.get(nome='Guardar'))

        self.assertEqual(CategoriaNaParte.objects.filter(categoria=self.mercado).count(), 1)
        self.assertEqual(self.mapa()[self.mercado.pk], self.partes()['Guardar'])
