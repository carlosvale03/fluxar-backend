# Generated manually for P0: 14-day trial + launch plan matrix

from django.db import migrations, models


RECURSOS_POR_PLANO = {
    'COMMON': {
        'relatorios_avancados': False,
        'comparacao_mensal': False,
        'analise_por_tag': False,
        'monitor_de_foco': False,
        'calendario': False,
        'orcamentos': True,
        'metas': False,
        'cartoes': True,
        'compras_parceladas': False,
        'transacoes_recorrentes': False,
        'tags': False,
        'importacao_ofx': False,
        'importacao_planilha': False,
        'exportacao_pdf': False,
        'exportacao_xlsx': False,
        'personalizar_dashboard': False,
        'gestao_do_salario': False,
        'vinculos': False,
    },
    'PREMIUM': {
        'relatorios_avancados': False,
        'comparacao_mensal': False,
        'analise_por_tag': False,
        'monitor_de_foco': False,
        'calendario': True,
        'orcamentos': True,
        'metas': True,
        'cartoes': True,
        'compras_parceladas': True,
        'transacoes_recorrentes': True,
        'tags': True,
        'importacao_ofx': True,
        'importacao_planilha': True,
        'exportacao_pdf': False,
        'exportacao_xlsx': False,
        'personalizar_dashboard': False,
        'gestao_do_salario': True,
        'vinculos': True,
    },
    'PREMIUM_PLUS': {
        'relatorios_avancados': True,
        'comparacao_mensal': True,
        'analise_por_tag': True,
        'monitor_de_foco': True,
        'calendario': True,
        'orcamentos': True,
        'metas': True,
        'cartoes': True,
        'compras_parceladas': True,
        'transacoes_recorrentes': True,
        'tags': True,
        'importacao_ofx': True,
        'importacao_planilha': True,
        'exportacao_pdf': True,
        'exportacao_xlsx': True,
        'personalizar_dashboard': True,
        'gestao_do_salario': True,
        'vinculos': True,
    },
}

LIMITES_POR_PLANO = {
    'COMMON': {
        'limite_contas': 1,
        'limite_cartoes': 1,
        'limite_categorias': 3,
        'limite_subcategorias': 3,
        'limite_tags': 0,
        'limite_metas': 0,
    },
    'PREMIUM': {
        'limite_contas': None,
        'limite_cartoes': None,
        'limite_categorias': None,
        'limite_subcategorias': None,
        'limite_tags': None,
        'limite_metas': 3,
    },
    'PREMIUM_PLUS': {
        'limite_contas': None,
        'limite_cartoes': None,
        'limite_categorias': None,
        'limite_subcategorias': None,
        'limite_tags': None,
        'limite_metas': None,
    },
}


def aplicar_matriz_lancamento(apps, schema_editor):
    TravaDePlano = apps.get_model('api', 'TravaDePlano')
    for plano, recursos in RECURSOS_POR_PLANO.items():
        for chave, liberado in recursos.items():
            TravaDePlano.objects.update_or_create(
                chave=chave,
                plano=plano,
                defaults={'liberado': liberado, 'limite': None},
            )
    for plano, limites in LIMITES_POR_PLANO.items():
        for chave, limite in limites.items():
            TravaDePlano.objects.update_or_create(
                chave=chave,
                plano=plano,
                defaults={'liberado': None, 'limite': limite},
            )


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0020_log_de_auditoria_estruturado'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='trial_ends_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(aplicar_matriz_lancamento, migrations.RunPython.noop),
    ]
