"""
Contas dos potes e destino das entradas (AD-066).

Cria `ContaDoPote` (as contas a mais de cada pote), o destino de cada
`EntradaDoMes` (nulo é "Dividir entre os potes") e o pote de cada
`ItemDaDivisao`. Os itens antigos ganham o pote do mesmo nome no plano do
usuário, quando ele ainda existe; a volta não precisa desfazer nada.
"""
import django.db.models.deletion
from django.db import migrations, models


def ligar_itens_aos_potes(apps, schema_editor):
    """O pote de cada item antigo, pelo nome da parte no plano do dono da divisão."""
    ItemDaDivisao = apps.get_model('salario', 'ItemDaDivisao')
    ParteDoPlano = apps.get_model('salario', 'ParteDoPlano')
    potes = {}
    for parte in ParteDoPlano.objects.order_by('ordem', 'pk').values('pk', 'nome', 'gestao__user_id'):
        potes.setdefault((parte['gestao__user_id'], parte['nome']), parte['pk'])
    for item in ItemDaDivisao.objects.filter(parte__isnull=True).values('pk', 'nome_da_parte', 'divisao__user_id'):
        pote = potes.get((item['divisao__user_id'], item['nome_da_parte']))
        if pote is not None:
            ItemDaDivisao.objects.filter(pk=item['pk']).update(parte_id=pote)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0006_corrige_faturas'),
        ('salario', '0006_partilha_da_saida'),
    ]

    operations = [
        migrations.AddField(
            model_name='entradadomes',
            name='parte',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='salario.partedoplano'),
        ),
        migrations.AddField(
            model_name='itemdadivisao',
            name='parte',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='salario.partedoplano'),
        ),
        migrations.CreateModel(
            name='ContaDoPote',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('conta', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='accounts.account')),
                ('gestao', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='contas_dos_potes', to='salario.gestaodosalario')),
                ('parte', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='contas_extras', to='salario.partedoplano')),
            ],
            options={
                'ordering': ['pk'],
                'constraints': [models.UniqueConstraint(fields=('parte', 'conta'), name='conta_uma_vez_no_pote')],
            },
        ),
        migrations.RunPython(ligar_itens_aos_potes, migrations.RunPython.noop),
    ]
