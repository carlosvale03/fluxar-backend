"""
Repartição das saídas descontadas entre os potes (AD-065).

Cria `PartilhaDaSaida` e converte cada `SaidaDescontada` antiga numa
partilha com o item e o valor dela, antes de remover `SaidaDescontada.item`.
O valor da saída na geração (`valor_da_saida`) era o valor descontado.
A volta devolve a cada saída o item da primeira partilha e a soma delas.
"""
import django.db.models.deletion
from django.db import migrations, models


def converter(apps, schema_editor):
    """
    Uma partilha para cada saída descontada, com o item e o valor dela; o
    valor descontado era o da saída inteira.
    """
    SaidaDescontada = apps.get_model('salario', 'SaidaDescontada')
    PartilhaDaSaida = apps.get_model('salario', 'PartilhaDaSaida')
    SaidaDescontada.objects.update(valor_da_saida=models.F('valor'))
    PartilhaDaSaida.objects.bulk_create([
        PartilhaDaSaida(saida_id=saida.pk, item_id=saida.item_id, valor=saida.valor)
        for saida in SaidaDescontada.objects.filter(item__isnull=False, valor__gt=0).order_by('pk')
    ])


def desconverter(apps, schema_editor):
    """Na volta, cada saída fica com o item da primeira partilha e a soma das partilhas."""
    SaidaDescontada = apps.get_model('salario', 'SaidaDescontada')
    for saida in SaidaDescontada.objects.order_by('pk'):
        partilhas = list(saida.partilhas.order_by('pk'))
        if partilhas:
            saida.item_id = partilhas[0].item_id
            saida.valor = sum((p.valor for p in partilhas), start=saida.valor * 0)
            saida.save(update_fields=['item', 'valor'])
        else:
            saida.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('salario', '0005_remove_padroes_salvos'),
    ]

    operations = [
        migrations.CreateModel(
            name='PartilhaDaSaida',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('valor', models.DecimalField(decimal_places=2, max_digits=15)),
                ('item', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='partilhas', to='salario.itemdadivisao')),
                ('saida', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='partilhas', to='salario.saidadescontada')),
            ],
            options={
                'ordering': ['pk'],
                'constraints': [
                    models.UniqueConstraint(fields=('saida', 'item'), name='partilha_uma_por_item'),
                    models.CheckConstraint(condition=models.Q(('valor__gt', 0)), name='partilha_com_valor'),
                ],
            },
        ),
        migrations.AlterField(
            model_name='saidadescontada',
            name='item',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name='saidas', to='salario.itemdadivisao'),
        ),
        migrations.AddField(
            model_name='saidadescontada',
            name='valor_da_saida',
            field=models.DecimalField(decimal_places=2, max_digits=15, null=True),
        ),
        migrations.RunPython(converter, desconverter),
        migrations.AlterField(
            model_name='saidadescontada',
            name='valor_da_saida',
            field=models.DecimalField(decimal_places=2, max_digits=15),
        ),
        migrations.RemoveField(
            model_name='saidadescontada',
            name='item',
        ),
    ]
