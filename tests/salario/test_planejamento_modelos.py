"""
Modelos do planejamento das partes (PLANO-01, PLANO-06 e os Edge Cases de
categoria excluída e da limpeza dos dados, AD-050).
"""
from decimal import Decimal
from unittest import mock

from django.db import IntegrityError, transaction

from api.limpeza import limpar_dados
from salario.models import (
    CategoriaNaParte, GastoPlanejado, GestaoDoSalario, PadraoDeGasto, ParteDoPlano, PlanoDoMes,
    PrevistoAjustado, SugestaoRecusada,
)
from tests.painel_admin.base import DESTRUIR, OK, criar_admin

from .base import SalarioTestCase, categoria


class ModelosDoPlanejamentoTests(SalarioTestCase):

    def setUp(self):
        super().setUp()
        self.gestao = GestaoDoSalario.objects.create(user=self.a.usuario, plano_salvo=True)
        self.essenciais = ParteDoPlano.objects.create(
            gestao=self.gestao, ordem=0, nome='Essenciais', tipo_de_regra='PERCENT', valor=Decimal('50.00'),
        )
        self.dispensaveis = ParteDoPlano.objects.create(
            gestao=self.gestao, ordem=1, nome='Dispensáveis', tipo_de_regra='PERCENT', valor=Decimal('30.00'),
        )
        self.mercado = categoria(self.a, 'Mercado')

    def criar_tudo(self, cat):
        """Padrão, recusa, linha do mapa, ajuste e gasto planejado da categoria `cat`."""
        plano_do_mes = PlanoDoMes.objects.get_or_create(gestao=self.gestao, ano=2026, mes=11)[0]
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=cat, valor=Decimal('400.00'))
        SugestaoRecusada.objects.create(user=self.a.usuario, categoria=cat, media_na_recusa=Decimal('300.00'))
        CategoriaNaParte.objects.create(gestao=self.gestao, categoria=cat, parte=self.essenciais)
        PrevistoAjustado.objects.create(plano=plano_do_mes, categoria=cat, valor=Decimal('450.00'))
        GastoPlanejado.objects.create(plano=plano_do_mes, descricao='Presente', categoria=cat, valor=Decimal('100.00'))
        return plano_do_mes

    # PLANO-01 --------------------------------------------------------------

    def test_a_mesma_categoria_nao_entra_duas_vezes_no_mapa(self):
        CategoriaNaParte.objects.create(gestao=self.gestao, categoria=self.mercado, parte=self.essenciais)

        with self.assertRaises(IntegrityError), transaction.atomic():
            CategoriaNaParte.objects.create(gestao=self.gestao, categoria=self.mercado, parte=self.dispensaveis)

        self.assertEqual(
            list(CategoriaNaParte.objects.filter(categoria=self.mercado).values_list('parte_id', flat=True)),
            [self.essenciais.pk],
        )

    # PLANO-06 --------------------------------------------------------------

    def test_excluir_a_parte_deixa_a_categoria_sem_parte(self):
        linha = CategoriaNaParte.objects.create(gestao=self.gestao, categoria=self.mercado, parte=self.essenciais)

        self.essenciais.delete()

        linha.refresh_from_db()
        self.assertIsNone(linha.parte_id)

    # Edge Cases: categoria excluída ------------------------------------------

    def test_excluir_a_categoria_apaga_padrao_mapa_ajuste_e_gasto_planejado(self):
        plano_do_mes = self.criar_tudo(self.mercado)
        lazer = categoria(self.a, 'Lazer')
        PadraoDeGasto.objects.create(user=self.a.usuario, categoria=lazer, valor=Decimal('200.00'))

        self.mercado.delete()

        self.assertFalse(PadraoDeGasto.objects.filter(categoria_id=self.mercado.pk).exists())
        self.assertFalse(SugestaoRecusada.objects.filter(categoria_id=self.mercado.pk).exists())
        self.assertFalse(CategoriaNaParte.objects.filter(categoria_id=self.mercado.pk).exists())
        self.assertFalse(PrevistoAjustado.objects.filter(categoria_id=self.mercado.pk).exists())
        self.assertFalse(GastoPlanejado.objects.filter(categoria_id=self.mercado.pk).exists())
        # O plano do mês e o padrão de outra categoria continuam
        self.assertTrue(PlanoDoMes.objects.filter(pk=plano_do_mes.pk).exists())
        self.assertTrue(PadraoDeGasto.objects.filter(categoria=lazer).exists())

    # AD-050: limpeza dos dados -------------------------------------------------

    @mock.patch(DESTRUIR, return_value=OK)
    def test_a_limpeza_dos_dados_apaga_os_modelos_do_planejamento(self, destruir):
        self.criar_tudo(self.mercado)
        gestao_b = GestaoDoSalario.objects.create(user=self.b.usuario, plano_salvo=True)
        mercado_b = categoria(self.b, 'Mercado')
        PadraoDeGasto.objects.create(user=self.b.usuario, categoria=mercado_b, valor=Decimal('100.00'))
        PlanoDoMes.objects.create(gestao=gestao_b, ano=2026, mes=11)

        limpar_dados(self.a.usuario, criar_admin())

        usuario = self.a.usuario
        self.assertFalse(PadraoDeGasto.objects.filter(user=usuario).exists())
        self.assertFalse(SugestaoRecusada.objects.filter(user=usuario).exists())
        self.assertFalse(CategoriaNaParte.objects.filter(gestao__user=usuario).exists())
        self.assertFalse(PlanoDoMes.objects.filter(gestao__user=usuario).exists())
        self.assertFalse(PrevistoAjustado.objects.filter(plano__gestao__user=usuario).exists())
        self.assertFalse(GastoPlanejado.objects.filter(plano__gestao__user=usuario).exists())
        # Os do outro usuário ficam
        self.assertTrue(PadraoDeGasto.objects.filter(user=self.b.usuario).exists())
        self.assertTrue(PlanoDoMes.objects.filter(gestao=gestao_b).exists())
