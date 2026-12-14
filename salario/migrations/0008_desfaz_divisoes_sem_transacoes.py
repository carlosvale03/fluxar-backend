from django.db import migrations
from django.utils import timezone


def desfazer_divisoes_sem_transacoes(apps, schema_editor):
    """
    Desfaz as divisões ativas cujas transações geradas já foram todas
    apagadas fora da Partilha (AD-067), como o sinal passa a fazer daqui em
    diante: grava `desfeita_em` e libera as saídas descontadas.
    """
    DivisaoDoSalario = apps.get_model('salario', 'DivisaoDoSalario')
    SaidaDescontada = apps.get_model('salario', 'SaidaDescontada')
    Transaction = apps.get_model('transactions', 'Transaction')
    agora = timezone.now()
    for divisao in DivisaoDoSalario.objects.filter(desfeita_em__isnull=True):
        if not divisao.itens.filter(transfer_id__isnull=False).exists():
            continue
        if Transaction.objects.filter(divisao_do_salario=divisao.pk).exists():
            continue
        divisao.desfeita_em = agora
        divisao.save(update_fields=['desfeita_em'])
        SaidaDescontada.objects.filter(divisao=divisao, ativa=True).update(ativa=False)


class Migration(migrations.Migration):

    dependencies = [
        ('salario', '0007_contas_dos_potes_e_destinos'),
        ('transactions', '0015_vinculo_entre_transacoes'),
    ]

    operations = [
        migrations.RunPython(desfazer_divisoes_sem_transacoes, migrations.RunPython.noop),
    ]
