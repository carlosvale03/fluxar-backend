"""
Desfazimento de um lote de importação (extratos OFX, planilhas ou texto).

Remove os lançamentos ainda existentes do lote, recalcula saldos e faturas
afetadas, remove apenas contas criadas exclusivamente pela própria importação
(quando não possuem vínculos manuais posteriores) e marca `desfeita_em`.
A cota mensal de importações (`limite_importacoes_mes`) permanece contabilizada.
"""
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from accounts.faturas import recalcular_totais
from accounts.models import Account, CreditCard, PagamentoDeFatura
from accounts.saldo import recalcular
from data_exchange.models import RegistroDeImportacao
from goals.models import Goal
from salario.models import ContaDoPote
from transactions.models import RecurringTransaction, Transaction
from transactions.services import COMPRA_EM_FATURA_PAGA, em_fatura_paga

DE_CONTA_EXCLUIDA = {
    'detail': 'Esta importação contém lançamentos em conta excluída e não pode ser desfeita.'
}
LOTE_NAO_ENCONTRADO = 'Importação não encontrada.'
LOTE_JA_DESFEITO = 'Esta importação já foi desfeita.'


def _conta_tem_vinculo_externo(conta):
    return (
        Transaction.objects.filter(account=conta).exists()
        or CreditCard.objects.filter(account=conta).exists()
        or Goal.objects.filter(account=conta).exists()
        or RecurringTransaction.objects.filter(account=conta).exists()
        or PagamentoDeFatura.objects.filter(conta=conta).exists()
        or ContaDoPote.objects.filter(conta=conta).exists()
    )


def desfazer_importacao(usuario, batch_id):
    """
    Desfaz a importação `batch_id` pertencente a `usuario`.
    Retorna resumo com quantidades removidas/mantidas.
    """
    with transaction.atomic():
        registro = (
            RegistroDeImportacao.objects.select_for_update()
            .filter(user=usuario, batch_id=batch_id)
            .first()
        )
        if registro is None:
            raise NotFound(LOTE_NAO_ENCONTRADO)
        if registro.desfeita_em is not None:
            raise ValidationError({'detail': LOTE_JA_DESFEITO})

        criadas_ids = {str(cid) for cid in (registro.contas_criadas or []) if cid}
        txs = list(
            Transaction.objects.select_related('invoice', 'account')
            .filter(user=usuario, import_batch=registro.batch_id)
        )

        if em_fatura_paga(txs):
            raise ValidationError({'detail': COMPRA_EM_FATURA_PAGA})

        for tx in txs:
            if (
                tx.account_id
                and tx.account is not None
                and not tx.account.is_active
                and str(tx.account_id) not in criadas_ids
            ):
                raise ValidationError(DE_CONTA_EXCLUIDA)

        contas_afetadas = {tx.account_id for tx in txs if tx.account_id}
        faturas_afetadas = {tx.invoice_id for tx in txs if tx.invoice_id}
        ids_para_travar = {str(cid) for cid in contas_afetadas} | criadas_ids
        if ids_para_travar:
            list(
                Account.objects.select_for_update()
                .filter(user=usuario, pk__in=ids_para_travar)
                .order_by('pk')
            )

        deleted_count, _ = Transaction.objects.filter(
            user=usuario, import_batch=registro.batch_id,
        ).delete()

        if faturas_afetadas:
            recalcular_totais(*faturas_afetadas)

        contas_removidas = []
        contas_mantidas = []
        for cid in registro.contas_criadas or []:
            conta = Account.objects.filter(user=usuario, pk=cid).first()
            if conta is None:
                continue
            if _conta_tem_vinculo_externo(conta):
                contas_mantidas.append({'id': str(conta.pk), 'name': conta.name})
                contas_afetadas.add(conta.pk)
            else:
                nome = conta.name
                conta_pk = conta.pk
                conta.delete()
                contas_removidas.append({'id': str(conta_pk), 'name': nome})
                contas_afetadas.discard(conta_pk)

        if contas_afetadas:
            recalcular(*contas_afetadas)

        registro.desfeita_em = timezone.now()
        registro.save(update_fields=['desfeita_em'])

        return {
            'batch_id': str(registro.batch_id),
            'deleted_transactions': deleted_count,
            'deleted_accounts': contas_removidas,
            'kept_accounts': contas_mantidas,
            'desfeita_em': registro.desfeita_em.isoformat(),
        }
