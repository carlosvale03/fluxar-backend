from django.db import transaction
from django.db.models.functions import Coalesce
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from .models import Account, CreditCard, CreditCardInvoice
from .serializers import (
    AccountSerializer, CreditCardSerializer, 
    CreditCardInvoiceSerializer, InvoicePaymentSerializer
)
from .faturas import resposta_do_pagamento
from .saldo import recalcular
from .services import AccountService, CreditCardService
from core.datas import hoje
from core.fields import CONTA_NAO_ENCONTRADA
from core.filtros import PAGINACAO, ParametrosConhecidosMixin
from core.mixins import UserQuerySetMixin
from core.pagination import PaginacaoOpcional
from core.travas import RecursoLiberado, conferir_limite, exigir_adequacao, validar_conta_no_plano
from core.valores import ler_saldo
from goals.models import Goal
from transactions.models import Transaction, data_no_relatorio
from transactions.serializers import TransactionSerializer

# Exclusão de conta (SALDO-32, SALDO-33, AD-003)
SALDO_NAO_ZERADO = 'Zere o saldo antes de excluir a conta: transfira ou ajuste o valor restante.'
COM_PENDENTES = 'Resolva as transações pendentes antes de excluir a conta: efetive, mova ou exclua cada uma.'
SALDO_JA_NESSE_VALOR = 'O saldo já está nesse valor.'

# Inativação de conta (SALDO-49, SALDO-50)
SALDO_NAO_ZERADO_AO_INATIVAR = 'Zere o saldo antes de inativar a conta: transfira ou ajuste o valor restante.'
COM_PENDENTES_AO_INATIVAR = 'Resolva as transações pendentes antes de inativar a conta: efetive, mova ou exclua cada uma.'

# Filtro `status` da lista de contas (SALDO-53)
FILTRO_DE_STATUS = {'active': {'is_active': True}, 'inactive': {'is_active': False}, 'all': {}}
STATUS_INVALIDO = 'Use active, inactive ou all.'

class AccountViewSet(ParametrosConhecidosMixin, UserQuerySetMixin, viewsets.ModelViewSet):
    """
    CRUD de Contas (Checking, Savings, Wallet, Investment).
    """
    queryset = Account.objects.all()
    serializer_class = AccountSerializer
    permission_classes = [permissions.IsAuthenticated]

    pagination_class = PaginacaoOpcional
    parametros_permitidos = PAGINACAO | frozenset({'status'})

    def get_queryset(self):
        qs = super().get_queryset()
        # Inativar e reativar alcançam as contas inativas do usuário; as de
        # outro usuário seguem 404 (SALDO-48, SALDO-51)
        if self.action in ('deactivate', 'reactivate'):
            return qs.select_for_update()
        if self.action == 'list':
            return qs.filter(**self.filtro_de_status()).order_by('name', 'pk')
        return qs.filter(is_active=True)

    def filtro_de_status(self):
        """`status=active|inactive|all` da lista; sem ele, só as ativas (SALDO-53)."""
        valor = self.request.query_params.get('status', 'active')
        if valor not in FILTRO_DE_STATUS:
            raise ValidationError({'status': [STATUS_INVALIDO]})
        return FILTRO_DE_STATUS[valor]

    def recusa_da_saida(self, conta, saldo_nao_zerado, com_pendentes):
        """A recusa de excluir ou inativar a conta, ou `None` (SALDO-32, SALDO-33, SALDO-49, SALDO-50)."""
        if conta.balance != 0:
            return Response({'detail': saldo_nao_zerado}, status=status.HTTP_400_BAD_REQUEST)
        if conta.transactions.filter(status='PENDING').exists():
            return Response({'detail': com_pendentes}, status=status.HTTP_400_BAD_REQUEST)
        return None

    def destroy(self, request, *args, **kwargs):
        """Só exclui a conta com saldo zero e sem transações pendentes."""
        conta = self.get_object()
        recusa = self.recusa_da_saida(conta, SALDO_NAO_ZERADO, COM_PENDENTES)
        if recusa is not None:
            return recusa
        return super().destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        # Soft delete: as transações efetivadas continuam no histórico (SALDO-34)
        instance.is_active = False
        instance.save()

    @action(detail=True, methods=['post'])
    def deactivate(self, request, pk=None):
        """
        Inativa a conta com as regras da exclusão (SALDO-48 a SALDO-50). A
        conta já inativa responde 200 sem mudança.
        """
        conta = self.get_object()
        if conta.is_active:
            recusa = self.recusa_da_saida(conta, SALDO_NAO_ZERADO_AO_INATIVAR, COM_PENDENTES_AO_INATIVAR)
            if recusa is not None:
                return recusa
            self.perform_destroy(conta)
        return Response(self.get_serializer(conta).data)

    @action(detail=True, methods=['post'])
    def reactivate(self, request, pk=None):
        """
        Reativa a conta inativa, dentro do limite `limite_contas` do plano
        (SALDO-51, SALDO-52). A conta já ativa responde 200 sem conferir o
        limite. O cofrinho de uma meta não conta no limite e não o confere.
        """
        conta = self.get_object()
        if not conta.is_active:
            if not Goal.objects.filter(user=request.user, account=conta).exists():
                conferir_limite(request.user, 'limite_contas')
                exigir_adequacao(request.user)
                validar_conta_no_plano(request.user, conta.type)
            conta.is_active = True
            # O post_save recalcula o saldo, que pode estar antigo na conta
            # excluída antes da correção (accounts/signals.py, SALDO-01)
            conta.save()
        return Response(self.get_serializer(conta).data)

    @action(detail=True, methods=['post'], url_path='adjust-balance')
    def adjust_balance(self, request, pk=None):
        """
        Ajuste de saldo (SALDO-40 a SALDO-42): o usuário informa o novo saldo
        e a diferença, em decimal, vira uma transação efetivada com a data de
        hoje. A conta excluída do próprio usuário recebe 400 (SALDO-35); a de
        outro usuário, 404, como um ID inexistente (AD-010).
        """
        novo_saldo = ler_saldo(request.data.get('new_balance'))
        conta = get_object_or_404(
            Account.objects.select_for_update(), pk=pk, user=request.user,
        )
        if not conta.is_active:
            return Response({'detail': CONTA_NAO_ENCONTRADA}, status=status.HTTP_400_BAD_REQUEST)

        diferenca = novo_saldo - conta.balance
        if diferenca == 0:
            return Response({'message': SALDO_JA_NESSE_VALOR})

        Transaction.objects.create(
            user=request.user, account=conta,
            type='INCOME' if diferenca > 0 else 'EXPENSE',
            amount=abs(diferenca), status='COMPLETED', date=hoje(),
            description='Ajuste de saldo', is_balance_adjustment=True,  # Fora de receitas e despesas (REL-03, REL-05)
        )
        conta.refresh_from_db()
        return Response(self.get_serializer(conta).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='bulk-adjust-balance')
    def bulk_adjust_balance(self, request):
        """
        Ajusta o saldo de múltiplas contas ativas em uma única transação
        atômica, criando lançamentos de ajuste de saldo e recalculando 1 vez.
        """
        adjustments = request.data.get('adjustments')
        if not isinstance(adjustments, list) or not adjustments:
            raise ValidationError({'detail': 'Envie pelo menos uma conta para ajustar.'})
        if len(adjustments) > 50:
            raise ValidationError({'detail': 'O limite por envio é de 50 contas.'})

        itens = []
        vistos = set()
        for item in adjustments:
            if not isinstance(item, dict):
                raise ValidationError({'detail': 'Formato inválido na lista de ajustes.'})
            acc_id = str(item.get('account_id') or '').strip()
            if not acc_id:
                raise ValidationError({'detail': CONTA_NAO_ENCONTRADA})
            if acc_id in vistos:
                raise ValidationError({'detail': 'Há contas repetidas na lista de ajustes.'})
            vistos.add(acc_id)
            novo_saldo = ler_saldo(item.get('new_balance'))
            itens.append((acc_id, novo_saldo))

        ids = [acc_id for acc_id, _ in itens]
        data_hoje = hoje()

        with transaction.atomic():
            try:
                contas = list(
                    Account.objects.select_for_update()
                    .filter(user=request.user, is_active=True, pk__in=ids)
                    .order_by('pk')
                )
            except (ValueError, TypeError):
                raise ValidationError({'detail': CONTA_NAO_ENCONTRADA})

            contas_map = {str(c.pk): c for c in contas}
            if len(contas_map) != len(ids):
                raise ValidationError({'detail': CONTA_NAO_ENCONTRADA})

            novas_transacoes = []
            contas_ajustadas = []
            for acc_id, novo_saldo in itens:
                conta = contas_map[acc_id]
                diferenca = novo_saldo - conta.balance
                if diferenca == 0:
                    continue
                tipo = 'INCOME' if diferenca > 0 else 'EXPENSE'
                novas_transacoes.append(
                    Transaction(
                        user=request.user,
                        account=conta,
                        type=tipo,
                        amount=abs(diferenca),
                        status='COMPLETED',
                        date=data_hoje,
                        description='Ajuste de saldo',
                        is_balance_adjustment=True,
                        report_date=data_no_relatorio(tipo, data_hoje, None, None),
                    )
                )
                contas_ajustadas.append(conta.pk)

            if novas_transacoes:
                Transaction.objects.bulk_create(novas_transacoes)
                recalcular(*contas_ajustadas)

        return Response(
            {
                'adjusted_count': len(contas_ajustadas),
                'unchanged_count': len(itens) - len(contas_ajustadas),
            },
            status=status.HTTP_201_CREATED,
        )


class CreditCardViewSet(ParametrosConhecidosMixin, UserQuerySetMixin, viewsets.ModelViewSet):
    """
    CRUD de Cartões de Crédito.
    """
    queryset = CreditCard.objects.all()
    serializer_class = CreditCardSerializer
    pagination_class = PaginacaoOpcional
    parametros_permitidos = PAGINACAO
    parametros_por_acao = {'invoices': PAGINACAO}
    # SPEC_DEVIATION: com `cartoes` travado, a leitura dos cartões (lista e
    # detalhe) e as faturas de um cartão seguem liberadas; só criar, editar e
    # excluir cartão recebem 403 (PERM-15).
    # Reason: a PERM-22 prevalece sobre a lista de rotas da trava: o usuário
    # precisa ler os cartões e as faturas para pagar e estornar as existentes.
    permission_classes = [
        permissions.IsAuthenticated,
        RecursoLiberado('cartoes', acoes={'create', 'update', 'partial_update', 'destroy'}),
    ]

    def get_queryset(self):
        return super().get_queryset().filter(is_active=True).order_by('name', 'pk')

    def perform_destroy(self, instance):
        # Soft delete
        # TODO: Validar se não há faturas abertas com dívida antes de deletar
        instance.is_active = False
        instance.save()

    @action(detail=True, methods=['get'])
    def invoices(self, request, pk=None):
        """
        Lista as faturas de um cartão específico (paginado quando `?page=` é enviado).
        """
        card = self.get_object()
        invoices = CreditCardInvoice.objects.filter(card=card).order_by('-year', '-month')
        paginacao = PaginacaoOpcional()
        pagina = paginacao.paginate_queryset(invoices, request, view=self)
        if pagina is not None:
            return paginacao.get_paginated_response(CreditCardInvoiceSerializer(pagina, many=True).data)
        serializer = CreditCardInvoiceSerializer(invoices, many=True)
        return Response(serializer.data)

class CreditCardInvoiceViewSet(ParametrosConhecidosMixin, UserQuerySetMixin, viewsets.ReadOnlyModelViewSet):
    """
    Leitura das faturas e as ações `pay`, `unpay` e `transactions`. A fatura
    só nasce e muda pelas compras e pelos pagamentos: criar, editar ou
    excluir pela API recebe 405 (FATURA-45).
    """
    queryset = CreditCardInvoice.objects.all()
    serializer_class = CreditCardInvoiceSerializer
    pagination_class = PaginacaoOpcional
    parametros_permitidos = PAGINACAO
    # SPEC_DEVIATION: com `cartoes` travado, só a lista geral recebe 403; o
    # detalhe, as compras da fatura, `pay` e `unpay` seguem liberados.
    # Reason: a PERM-22 prevalece: pagar e estornar faturas existentes
    # continua liberado em qualquer plano.
    permission_classes = [permissions.IsAuthenticated, RecursoLiberado('cartoes', acoes={'list'})]

    def get_queryset(self):
        # Garante que só vê faturas dos seus cartões
        return CreditCardInvoice.objects.filter(card__user=self.request.user).order_by('-year', '-month')

    @action(detail=True, methods=['post'])
    def pay(self, request, pk=None):
        # A fatura paga é recusada dentro do service, sob trava, depois de
        # conferir a chave: a repetição da mesma tentativa recebe a resposta
        # original (FATURA-30, FATURA-33)
        invoice = self.get_object()
        serializer = InvoicePaymentSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        
        # Recusas viram 400 no service; erro inesperado sobe como 500 e o
        # atomic desfaz tudo (FATURA-28)
        pagamento = CreditCardService.pay_invoice(
            user=request.user,
            invoice=invoice,
            account=data['account_id'],
            amount=data['amount'],
            date=data['date'],
            chave=data.get('idempotency_key'),
        )
        return Response(resposta_do_pagamento(pagamento))

    @action(detail=True, methods=['get'])
    def transactions(self, request, pk=None):
        """
        Todas as compras da fatura, sem paginação, em ordem de data da compra
        (FATURA-44); só as do dono do cartão (ISOL-14).
        """
        invoice = self.get_object()
        compras = Transaction.objects.filter(
            invoice=invoice, type='CREDIT_CARD', user_id=invoice.card.user_id,
        ).select_related('account', 'category').prefetch_related('tags').order_by(
            Coalesce('purchase_date', 'date'), 'created_at',
        )
        return Response(TransactionSerializer(compras, many=True, context={'request': request}).data)

    @action(detail=True, methods=['post'])
    def unpay(self, request, pk=None):
        invoice = self.get_object()
        # Recusas viram 400 no service, sob trava (SALDO-27, FATURA-38); erro
        # inesperado sobe como 500 e o atomic desfaz tudo (FATURA-28)
        CreditCardService.unpay_invoice(request.user, invoice)
        return Response({'status': 'Pagamento estornado. Fatura reaberta.'})
