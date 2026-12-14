from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from transactions.models import Transaction


@receiver(post_delete, sender=Transaction)
def desfazer_divisao_sem_transacoes(sender, instance, **kwargs):
    """
    Uma transação gerada por uma divisão foi apagada: depois do commit,
    a divisão que ficou sem nenhuma transação é desfeita (AD-067). O desfazer
    da Partilha grava `desfeita_em` antes do commit, então não muda nada.
    """
    if instance.divisao_do_salario is None:
        return
    from .divisao import desfazer_se_sem_transacoes

    divisao_id = instance.divisao_do_salario
    transaction.on_commit(lambda: desfazer_se_sem_transacoes(divisao_id))
