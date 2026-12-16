import uuid
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Case, Count, DecimalField, F, Max, Prefetch, Q, Sum, When
from django.db.models.functions import Coalesce
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import Transaction, Category, ClasseDeDespesa, Tag, RecurringTransaction
from .recorrencias import (
    calcular_proxima_data, cancelar_pendente_da_serie,
    gerar_proxima_ocorrencia_agora, materializar_recorrencias,
    valor_mensal_equivalente,
)
from .serializers import (
    TransactionSerializer, CategorySerializer, TagSerializer, ClasseDeDespesaSerializer,
    RecurringTransactionSerializer,
    CLASSE_PADRAO_FIXA, LIMITE_DE_CLASSES, LIMITE_DE_CLASSES_ATINGIDO, NOME_DE_CLASSE_REPETIDO,
    TransferSerializer, CreditCardExpenseSerializer, VinculoSerializer,
    BulkCreateTransactionsSerializer,
    TIPOS_DO_ENDPOINT, TIPO_NAO_ALTERAVEL,
)
from .filtros import filtrar_transacoes
from .services import COMPRA_EM_FATURA_PAGA, TransactionService, em_fatura_paga, grupo_da_compra
from .vinculos import desfazer_vinculos, desvincular, vincular
from core.datas import hoje
from core.filtros import PAGINACAO, ParametrosConhecidosMixin
from core.mixins import UserQuerySetMixin
from core.pagination import PaginacaoOpcional, PaginacaoPadrao
from core.travas import LimiteDoPlano, RecursoLiberado, acesso, conferir_limite, exigir_adequacao, exigir_recurso
from rest_framework.exceptions import ValidationError
from accounts.models import Account
from accounts.saldo import recalcular
from core.fields import (
    get_owned_or_400, CATEGORIA_NAO_ENCONTRADA, CONTA_NAO_ENCONTRADA, TRANSACAO_NAO_ENCONTRADA,
)
from core.valores import dinheiro, ler_valor

class CategoryViewSet(ParametrosConhecidosMixin, UserQuerySetMixin, viewsets.ModelViewSet):
    queryset = Category.objects.filter(is_active=True)
    serializer_class = CategorySerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None  # Remove paginação para retornar árvore completa
    # Parâmetros conhecidos da lista (CONTRATO-14)
    parametros_permitidos = frozenset({'type'})

    def get_queryset(self):
        qs = super().get_queryset()
        
        # Na listagem, retorna apenas as RAÍZES (subcategorias vêm aninhadas pelo serializer)
        if self.action == 'list':
            qs = qs.filter(parent__isnull=True)
        
        # Filtro opcional por tipo
        type_filter = self.request.query_params.get('type')
        if type_filter:
            qs = qs.filter(type=type_filter)
            
        return qs.order_by('name')

    def perform_destroy(self, instance):
        """
        Soft Delete: Apenas marca como inativa para manter histórico e liberar limite.
        """
        instance.is_active = False
        instance.save()

class ClasseDeDespesaViewSet(ParametrosConhecidosMixin, UserQuerySetMixin, viewsets.ModelViewSet):
    """
    Classes de despesa do usuário (CLASSE-02 a CLASSE-12), sem paginação e
    sem trava de plano (CLASSE-13). Nenhum log grava o nome (CLASSE-15).
    Roda dentro da transação da requisição (`ATOMIC_REQUESTS`): uma falha no
    meio da exclusão desfaz tudo (CLASSE-11).
    """
    queryset = ClasseDeDespesa.objects.all()
    serializer_class = ClasseDeDespesaSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None
    http_method_names = ['get', 'post', 'patch', 'put', 'delete', 'head', 'options']

    def get_queryset(self):
        return super().get_queryset().annotate(
            categories_count=Count('categorias', filter=Q(categorias__is_active=True)),
        ).order_by('-padrao', 'criada_em', 'nome')

    def create(self, request, *args, **kwargs):
        usuario = request.user
        # Trava o usuário até o fim da requisição: duas criações simultâneas
        # contam uma depois da outra (CLASSE-12)
        type(usuario).objects.select_for_update().filter(pk=usuario.pk).exists()
        if ClasseDeDespesa.objects.filter(user=usuario).count() >= LIMITE_DE_CLASSES:
            raise ValidationError({'detail': LIMITE_DE_CLASSES_ATINGIDO})
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                serializer.save()
        except IntegrityError:
            # A restrição única do banco recusou o nome (CLASSE-07)
            raise ValidationError({'name': [NOME_DE_CLASSE_REPETIDO]}) from None
        classe = self.get_queryset().get(pk=serializer.instance.pk)
        return Response(self.get_serializer(classe).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        classe = self.get_object()
        if classe.padrao and 'name' in request.data and str(request.data['name']).strip() != classe.nome:
            raise ValidationError({'detail': CLASSE_PADRAO_FIXA})
        serializer = self.get_serializer(classe, data=request.data, partial=kwargs.pop('partial', False))
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                serializer.save()
        except IntegrityError:
            raise ValidationError({'name': [NOME_DE_CLASSE_REPETIDO]}) from None
        return Response(self.get_serializer(self.get_queryset().get(pk=classe.pk)).data)

    def perform_destroy(self, instance):
        if instance.padrao:
            raise ValidationError({'detail': CLASSE_PADRAO_FIXA})
        # As categorias perdem a classe própria e seguem a herança (CLASSE-10)
        Category.objects.filter(classe=instance).update(classe=None)
        instance.delete()


class TagViewSet(ParametrosConhecidosMixin, UserQuerySetMixin, viewsets.ModelViewSet):
    queryset = Tag.objects.all()
    serializer_class = TagSerializer
    permission_classes = [permissions.IsAuthenticated, RecursoLiberado('tags')]
    pagination_class = PaginacaoOpcional
    parametros_permitidos = PAGINACAO | frozenset({'search'})

    def get_queryset(self):
        qs = super().get_queryset()
        search = (self.request.query_params.get('search') or '').strip()
        if search:
            qs = qs.filter(name__icontains=search)
        return qs.order_by('name', 'pk')

    def perform_create(self, serializer):
        conferir_limite(self.request.user, 'limite_tags')
        serializer.save(user=self.request.user)

# Histórico da conta excluída: só leitura (SALDO-36, AD-003)
DE_CONTA_EXCLUIDA = {'detail': 'Esta transação é de uma conta excluída e não pode ser alterada.'}


# Séries recorrentes (SALDO-21, SALDO-22)
SERIE_NAO_ENCONTRADA = 'Série não encontrada.'
SERIE_ENCERRADA = {'detail': 'Esta série foi encerrada e não pode ser alterada.'}


def _envolve_conta_excluida(transacoes):
    """
    Se alguma das transações, ou alguma perna de transferência delas (do mesmo
    usuário), está numa conta excluída.
    """
    filtro = Q()
    for t in transacoes:
        filtro |= Q(pk=t.pk, user_id=t.user_id)
        if t.transfer_id:
            filtro |= Q(transfer_id=t.transfer_id, user_id=t.user_id)
    if not filtro:
        return False
    return Transaction.objects.filter(filtro, account__is_active=False).exists()

# Entradas somam no total do dia; as demais transações subtraem (CONTRATO-09)
TIPOS_DE_ENTRADA = ('INCOME', 'TRANSFER_IN')


def _totais_do_dia(filtradas, datas):
    """
    Para cada data de `datas`, a soma com sinal de todas as transações do
    filtro naquele dia, e não só as da página (CONTRATO-09), como texto com
    duas casas: `{"AAAA-MM-DD": "-123.45"}`.
    """
    if not datas:
        return {}
    linhas = (
        Transaction.objects.filter(pk__in=filtradas.values('pk'), date__in=datas)
        .order_by().values('date')
        .annotate(total=Sum(Case(
            When(type__in=TIPOS_DE_ENTRADA, then=F('amount')),
            default=-F('amount'),
            output_field=DecimalField(max_digits=15, decimal_places=2),
        )))
    )
    return {linha['date'].isoformat(): f"{linha['total']:.2f}" for linha in linhas}


class TransactionViewSet(ParametrosConhecidosMixin, UserQuerySetMixin, viewsets.ModelViewSet):
    queryset = Transaction.objects.all()
    serializer_class = TransactionSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = PaginacaoPadrao
    # Parâmetros conhecidos da lista (CONTRATO-14)
    parametros_permitidos = PAGINACAO | {
        'accountId', 'credit_card', 'invoice', 'month', 'year', 'startDate', 'endDate',
        'type', 'categoryId', 'classId', 'tagIds', 'without_tag', 'date_basis', 'status',
        'search', 'is_recurring', 'transfer_id', 'import_batch', 'suggested_category',
        'principalId', 'linked', 'amount',
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        # O mesmo filtro da exportação (CONTRATO-13), só na lista
        if self.action == 'list':
            queryset = filtrar_transacoes(queryset, self.request.query_params, self.request.user)
        return queryset.order_by('-date', '-created_at')

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        resposta = self.get_paginated_response(self.get_serializer(page, many=True).data)
        resposta.data['day_totals'] = _totais_do_dia(queryset, {t.date for t in page})
        return resposta

    def update(self, request, *args, **kwargs):
        # Vale para PUT e PATCH, antes de validar o corpo
        if _envolve_conta_excluida([self.get_object()]):
            return Response(DE_CONTA_EXCLUIDA, status=status.HTTP_400_BAD_REQUEST)
        return super().update(request, *args, **kwargs)

    def perform_create(self, serializer):
        # Lançar como recorrente e lançar com tags dependem do plano (PERM-15)
        if serializer.validated_data.get('is_recurring'):
            exigir_recurso(self.request.user, 'transacoes_recorrentes')
        if serializer.validated_data.get('tags'):
            exigir_recurso(self.request.user, 'tags')
        # Lançar um gasto relacionado depende do plano (VINCULO-20)
        if serializer.validated_data.get('principal') is not None:
            exigir_recurso(self.request.user, 'vinculos')
        serializer.save()

    def perform_update(self, serializer):
        # Editar uma ocorrência é essencial; mudar as tags depende do plano
        # (PERM-15). Reenviar as tags que ela já tem, ou não enviar o campo,
        # não usa o recurso travado (PERM-21)
        if 'tags' in serializer.validated_data:
            novas = {tag.pk for tag in serializer.validated_data['tags']}
            atuais = set(serializer.instance.tags.values_list('pk', flat=True))
            if novas != atuais:
                exigir_recurso(self.request.user, 'tags')
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        transacao = self.get_object()
        if transacao.type == 'CREDIT_CARD':
            return self._excluir_compra(transacao)
        if _envolve_conta_excluida([transacao]):
            return Response(DE_CONTA_EXCLUIDA, status=status.HTTP_400_BAD_REQUEST)
        return super().destroy(request, *args, **kwargs)

    def _excluir_compra(self, parcela):
        """
        Excluir uma parcela exclui a compra inteira, com todas as parcelas
        (FATURA-20). Se alguma parte está numa fatura paga (FATURA-19) ou numa
        conta excluída (SALDO-36), nada sai. Os totais das faturas seguem os
        signals (FATURA-18).
        """
        grupo = list(grupo_da_compra(parcela))
        if em_fatura_paga(grupo):
            return Response({'detail': COMPRA_EM_FATURA_PAGA}, status=status.HTTP_400_BAD_REQUEST)
        if _envolve_conta_excluida(grupo):
            return Response(DE_CONTA_EXCLUIDA, status=status.HTTP_400_BAD_REQUEST)
        Transaction.objects.filter(pk__in=[p.pk for p in grupo]).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=['post'])
    def transfer(self, request):
        exigir_adequacao(request.user)
        conferir_limite(request.user, 'limite_transacoes_dia')
        serializer = TransferSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data.get('tags'):
            exigir_recurso(request.user, 'tags')

        transfer_uid = TransactionService.create_transfer(
            user=request.user,
            account_from=data['account_from'],
            account_to=data['account_to'],
            amount=data['amount'],
            date=data['date'],
            description=data.get('description', 'Transferência'),
            tags=data.get('tags'),
        )
        tx_out = (
            Transaction.objects.select_related('account', 'category')
            .prefetch_related('tags')
            .get(user=request.user, transfer_id=transfer_uid, type='TRANSFER_OUT')
        )
        return Response(
            TransactionSerializer(tx_out, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=False, methods=['post'], url_path='credit-card-expense',
        permission_classes=[permissions.IsAuthenticated, RecursoLiberado('cartoes')],
    )
    def credit_card_expense(self, request):
        exigir_adequacao(request.user)
        conferir_limite(request.user, 'limite_transacoes_dia')
        serializer = CreditCardExpenseSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        # Parcelar acima de 1x e lançar com tags dependem do plano (PERM-15)
        if data['installments'] > 1:
            exigir_recurso(request.user, 'compras_parceladas')
            limite_p = acesso(request.user).limite('limite_parcelas')
            if limite_p is not None and data['installments'] > limite_p:
                raise LimiteDoPlano('limite_parcelas', limite_p)
        if data.get('tags'):
            exigir_recurso(request.user, 'tags')
        if data.get('principal') is not None:
            exigir_recurso(request.user, 'vinculos')
        
        txs = TransactionService.create_credit_card_expense(
            user=request.user,
            card=data['credit_card'],
            amount=data['amount'],
            date=data['date'],
            description=data['description'],
            category=data['category'],
            tags=data.get('tags'),
            installments=data['installments'],
            principal=data.get('principal'),
        )
        
        # Serializar retorno (pode ser a primeira transação ou lista)
        return Response(
            TransactionSerializer(txs, many=True).data,
            status=status.HTTP_201_CREATED
        )

    @action(detail=False, methods=['post'], url_path='bulk-create')
    def bulk_create(self, request):
        """
        Cria até 100 lançamentos (EXPENSE, INCOME e CREDIT_CARD_EXPENSE) em uma
        única transação atômica com validação em bloco e recálculo agrupado.
        Quando `source='PASTE'`, exige o recurso de importação de planilha e
        registra o lote para histórico e desfazer.
        """
        source = request.data.get('source') if isinstance(request.data, dict) else None
        if source == 'PASTE':
            exigir_recurso(request.user, 'importacao_planilha')

        serializer = BulkCreateTransactionsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        lote = uuid.uuid4() if source == 'PASTE' else None
        with transaction.atomic():
            resultado = TransactionService.bulk_create(
                request.user,
                serializer.validated_data['items'],
                import_batch=lote,
            )
            if lote is not None:
                from data_exchange.models import RegistroDeImportacao

                RegistroDeImportacao.objects.create(
                    user=request.user,
                    tipo='TEXTO',
                    batch_id=lote,
                    nome_arquivo='Extrato colado',
                    total_importado=resultado['transactions_count'],
                )
                resultado['batch_id'] = str(lote)
        return Response(resultado, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post', 'delete'], url_path='link')
    def link(self, request, pk=None):
        """
        `POST {principal}` liga a transação, ou troca a principal dela
        (VINCULO-02, VINCULO-09, VINCULO-10), e depende do recurso `vinculos`
        (VINCULO-20). `DELETE` desfaz o vínculo e fica liberado mesmo com o
        recurso travado (VINCULO-04, VINCULO-21). As duas devolvem a
        transação; a de outro usuário recebe 404 (VINCULO-11).
        """
        if request.method == 'POST':
            exigir_recurso(request.user, 'vinculos')
        transacao = self.get_object()
        if request.method == 'DELETE':
            desvincular(transacao)
        else:
            corpo = VinculoSerializer(data=request.data, context={'request': request})
            corpo.is_valid(raise_exception=True)
            vincular(transacao, corpo.validated_data['principal'])
        transacao = Transaction.objects.get(pk=transacao.pk)
        return Response(self.get_serializer(transacao).data)

    @action(detail=False, methods=['delete'], url_path='bulk-delete')
    def bulk_delete(self, request):
        """
        Exclui uma série (as ocorrências pendentes) ou as pernas de uma transferência.
        """
        recurring_id = request.query_params.get('recurring_source')
        transfer_id = request.query_params.get('transfer_id')
        
        if recurring_id:
            # Excluir a série inteira depende do plano; as pernas de uma
            # transferência seguem liberadas (PERM-15)
            exigir_recurso(request.user, 'transacoes_recorrentes')
            serie = get_owned_or_400(
                RecurringTransaction.objects.all(), request.user, recurring_id,
                'recurring_source', SERIE_NAO_ENCONTRADA,
            )
            scope = (request.query_params.get('scope') or 'PENDING_ONLY').upper()
            if scope not in ('PENDING_ONLY', 'CURRENT_AND_FUTURE', 'ALL'):
                raise ValidationError({
                    'scope': ['Escopo inválido. Use PENDING_ONLY, CURRENT_AND_FUTURE ou ALL.'],
                })

            with transaction.atomic():
                if scope == 'PENDING_ONLY':
                    alvo_qs = Transaction.objects.filter(
                        user=request.user, recurring_source=serie, status='PENDING',
                    )
                elif scope == 'CURRENT_AND_FUTURE':
                    tx_id = request.query_params.get('transaction_id')
                    tx = get_owned_or_400(
                        Transaction.objects.filter(recurring_source=serie),
                        request.user,
                        tx_id,
                        'transaction_id',
                        TRANSACAO_NAO_ENCONTRADA,
                    )
                    alvo_qs = Transaction.objects.filter(
                        user=request.user, recurring_source=serie,
                    ).filter(Q(pk=tx.pk) | Q(date__gt=tx.date))
                else:
                    alvo_qs = Transaction.objects.filter(user=request.user, recurring_source=serie)

                alvos = list(alvo_qs)
                if _envolve_conta_excluida(alvos):
                    return Response(DE_CONTA_EXCLUIDA, status=status.HTTP_400_BAD_REQUEST)
                if em_fatura_paga(alvos):
                    return Response({'detail': COMPRA_EM_FATURA_PAGA}, status=status.HTTP_400_BAD_REQUEST)

                # No Diário de Bordo removemos apenas os lançamentos escolhidos; a regra
                # recorrente segue gerenciada na tela de Recorrentes (is_active / next_due_date intactos).
                deleted_count, _ = alvo_qs.delete()
                ultima_restante = Transaction.objects.filter(
                    user=request.user, recurring_source=serie,
                ).aggregate(Max('date'))['date__max']
                serie.last_processed = ultima_restante
                serie.save(update_fields=['last_processed', 'updated_at'])

            return Response({
                'status': f'{deleted_count} transações removidas.',
                'deleted_count': deleted_count,
            })
            
        if transfer_id:
            pernas = Transaction.objects.filter(
                user=request.user, 
                transfer_id=transfer_id
            )
            if _envolve_conta_excluida(pernas):
                return Response(DE_CONTA_EXCLUIDA, status=status.HTTP_400_BAD_REQUEST)
            deleted_count, _ = pernas.delete()
            return Response({'status': f'{deleted_count} transações removidas.'})
            
        # Erro no formato do DRF, em português (CONTRATO-29)
        raise ValidationError({'detail': 'Informe recurring_source ou transfer_id.'})

    @action(
        detail=False, methods=['patch'], url_path='bulk-update',
        permission_classes=[permissions.IsAuthenticated, RecursoLiberado('transacoes_recorrentes')],
    )
    def bulk_update(self, request):
        """
        Altera todas as ocorrências de uma série (SALDO-21): descrição, valor,
        categoria, conta e tipo valem só para as pendentes e para o modelo da
        série; as efetivadas ficam como estão.
        """
        recurring_id = request.data.get('recurring_source')
        if not recurring_id:
            raise ValidationError({'recurring_source': ['Este campo é obrigatório.']})
        serie = get_owned_or_400(
            RecurringTransaction.objects.all(), request.user, recurring_id,
            'recurring_source', SERIE_NAO_ENCONTRADA,
        )
        if not serie.is_active:
            return Response(SERIE_ENCERRADA, status=status.HTTP_400_BAD_REQUEST)

        update_data = {
            k: v for k, v in request.data.items()
            if k in ['description', 'amount', 'category', 'account', 'type']
        }

        # Tudo é validado antes de alterar qualquer ocorrência
        if 'amount' in update_data:
            update_data['amount'] = ler_valor(update_data['amount'])
        if update_data.get('category') is not None:
            update_data['category'] = get_owned_or_400(
                Category.objects.all(), request.user, update_data['category'],
                'category', CATEGORIA_NAO_ENCONTRADA,
            )
        if 'account' in update_data:
            update_data['account'] = get_owned_or_400(
                Account.objects.filter(is_active=True), request.user, update_data['account'],
                'account', CONTA_NAO_ENCONTRADA,
            )
        if 'type' in update_data and (
            update_data['type'] not in TIPOS_DO_ENDPOINT or serie.type not in TIPOS_DO_ENDPOINT
        ):
            raise ValidationError({'type': [TIPO_NAO_ALTERAVEL]})

        pendentes = Transaction.objects.filter(
            user=request.user, recurring_source=serie, status='PENDING',
        )
        contas = set(pendentes.values_list('account_id', flat=True))
        ids = list(pendentes.values_list('pk', flat=True))
        updated_count = pendentes.update(**update_data)
        # As ocorrências que viram receita perdem os vínculos (VINCULO-16)
        if update_data.get('type') == 'INCOME':
            desfazer_vinculos(ids, request.user.pk)

        for campo, valor in update_data.items():
            setattr(serie, campo, valor)
        serie.save()

        # Pendentes não mudam o saldo, mas quem usa update() recalcula (AD-038)
        recalcular(*contas, serie.account_id)

        return Response({'status': f'{updated_count} transações atualizadas.'})

    @action(detail=False, methods=['post'], url_path='bulk-action')
    def bulk_action(self, request):
        """
        Executa uma ação em lote (`set_category`, `confirm_pending` ou `delete`)
        em até 100 transações do usuário de forma atômica.
        """
        acao = request.data.get('action')
        ids_brutos = request.data.get('transaction_ids')

        if acao not in ('set_category', 'confirm_pending', 'delete'):
            raise ValidationError({'action': ['Ação inválida. Use set_category, confirm_pending ou delete.']})
        if not isinstance(ids_brutos, list) or not ids_brutos:
            raise ValidationError({'transaction_ids': ['Selecione pelo menos um lançamento.']})
        if len(ids_brutos) > 100:
            raise ValidationError({'transaction_ids': ['O limite por ação é de 100 lançamentos.']})

        ids = []
        vistos = set()
        for item in ids_brutos:
            txt = str(item or '').strip()
            if txt and txt not in vistos:
                vistos.add(txt)
                ids.append(txt)

        if not ids:
            raise ValidationError({'transaction_ids': ['Selecione pelo menos um lançamento.']})

        with transaction.atomic():
            try:
                transacoes = list(
                    Transaction.objects.select_related('invoice', 'account')
                    .filter(user=request.user, pk__in=ids)
                )
            except (ValueError, TypeError):
                raise ValidationError({'transaction_ids': ['Um ou mais identificadores são inválidos.']})

            if len(transacoes) != len(ids):
                raise ValidationError({'detail': 'Um ou mais lançamentos não foram encontrados.'})
            if _envolve_conta_excluida(transacoes):
                return Response(DE_CONTA_EXCLUIDA, status=status.HTTP_400_BAD_REQUEST)
            if em_fatura_paga(transacoes):
                return Response({'detail': COMPRA_EM_FATURA_PAGA}, status=status.HTTP_400_BAD_REQUEST)

            if acao == 'set_category':
                cat_id = request.data.get('category_id')
                categoria = get_owned_or_400(
                    Category.objects.filter(is_active=True),
                    request.user,
                    cat_id,
                    'category_id',
                    CATEGORIA_NAO_ENCONTRADA,
                )
                for t in transacoes:
                    if t.type in ('TRANSFER_OUT', 'TRANSFER_IN', 'INVOICE_PAYMENT'):
                        raise ValidationError({
                            'detail': 'Transferências e pagamentos de fatura não aceitam categoria.'
                        })
                    tipo_esperado = 'INCOME' if t.type == 'INCOME' else 'EXPENSE'
                    if categoria.type != tipo_esperado:
                        raise ValidationError({
                            'detail': 'Alguns lançamentos selecionados são incompatíveis com o tipo desta categoria.'
                        })
                affected = Transaction.objects.filter(
                    user=request.user, pk__in=[t.pk for t in transacoes]
                ).update(category=categoria, categoria_sugerida=False)
                return Response({'affected_count': affected}, status=status.HTTP_200_OK)

            if acao == 'confirm_pending':
                pendentes = [
                    t for t in transacoes
                    if t.status == 'PENDING' and t.type in ('EXPENSE', 'INCOME')
                ]
                if not pendentes:
                    return Response({'affected_count': 0}, status=status.HTTP_200_OK)
                pks = [t.pk for t in pendentes]
                contas = {t.account_id for t in pendentes if t.account_id}
                affected = Transaction.objects.filter(user=request.user, pk__in=pks).update(status='COMPLETED')
                if contas:
                    recalcular(*contas)
                return Response({'affected_count': affected}, status=status.HTTP_200_OK)

            # acao == 'delete'
            pks_para_excluir = set()
            transfer_ids = set()
            for t in transacoes:
                if t.type == 'CREDIT_CARD':
                    grupo = list(grupo_da_compra(t))
                    if em_fatura_paga(grupo):
                        return Response({'detail': COMPRA_EM_FATURA_PAGA}, status=status.HTTP_400_BAD_REQUEST)
                    if _envolve_conta_excluida(grupo):
                        return Response(DE_CONTA_EXCLUIDA, status=status.HTTP_400_BAD_REQUEST)
                    for item in grupo:
                        pks_para_excluir.add(item.pk)
                else:
                    pks_para_excluir.add(t.pk)
                    if t.transfer_id:
                        transfer_ids.add(t.transfer_id)

            if transfer_ids:
                parceiras = list(
                    Transaction.objects.filter(user=request.user, transfer_id__in=transfer_ids)
                )
                if _envolve_conta_excluida(parceiras):
                    return Response(DE_CONTA_EXCLUIDA, status=status.HTTP_400_BAD_REQUEST)
                for p in parceiras:
                    pks_para_excluir.add(p.pk)

            deleted_count, _ = Transaction.objects.filter(
                user=request.user, pk__in=pks_para_excluir
            ).delete()
            return Response({'affected_count': deleted_count}, status=status.HTTP_200_OK)


class RecurringTransactionViewSet(ParametrosConhecidosMixin, UserQuerySetMixin, viewsets.ModelViewSet):
    """
    Gestão de séries recorrentes (`/api/recurring/`), paginada por série.
    """
    queryset = RecurringTransaction.objects.all()
    serializer_class = RecurringTransactionSerializer
    permission_classes = [permissions.IsAuthenticated, RecursoLiberado('transacoes_recorrentes')]
    pagination_class = PaginacaoPadrao
    parametros_permitidos = PAGINACAO | frozenset({'type', 'status', 'frequency', 'search'})

    def get_queryset(self):
        usuario = self.request.user
        pendentes_qs = Transaction.objects.filter(
            user=usuario, status='PENDING',
        ).order_by('date', 'created_at')
        qs = (
            super()
            .get_queryset()
            .select_related('account', 'credit_card', 'category', 'category__parent')
            .prefetch_related(
                'tags',
                Prefetch('generated_transactions', queryset=pendentes_qs, to_attr='_prefetched_pendentes'),
            )
            .annotate(
                generated_count_ann=Count(
                    'generated_transactions',
                    filter=Q(generated_transactions__user=usuario),
                    distinct=True,
                ),
                pending_count_ann=Count(
                    'generated_transactions',
                    filter=Q(generated_transactions__user=usuario, generated_transactions__status='PENDING'),
                    distinct=True,
                ),
            )
        )

        if self.action == 'list':
            params = self.request.query_params
            tipo = params.get('type')
            if tipo and tipo != 'ALL':
                if tipo not in TIPOS_DO_ENDPOINT:
                    raise ValidationError({'type': ['Tipo inválido. Use ALL, INCOME ou EXPENSE.']})
                qs = qs.filter(type=tipo)

            status_param = params.get('status')
            if status_param and status_param != 'ALL':
                if status_param == 'ACTIVE':
                    qs = qs.filter(is_active=True)
                elif status_param == 'PAUSED':
                    qs = qs.filter(is_active=False)
                else:
                    raise ValidationError({'status': ['Status inválido. Use ALL, ACTIVE ou PAUSED.']})

            freq = params.get('frequency')
            if freq and freq != 'ALL':
                validas = {c[0] for c in RecurringTransaction.FREQUENCY_CHOICES}
                if freq not in validas:
                    raise ValidationError({'frequency': ['Frequência inválida. Use ALL, DAILY, WEEKLY, MONTHLY ou YEARLY.']})
                qs = qs.filter(frequency=freq)

            search = (params.get('search') or '').strip()
            if search:
                qs = qs.filter(description__icontains=search)

        return qs.order_by('-is_active', F('next_due_date').asc(nulls_last=True), '-created_at')

    def _resumo_das_series(self, usuario):
        todas = list(
            RecurringTransaction.objects.filter(user=usuario)
            .only('type', 'amount', 'frequency', 'is_active')
        )
        ativas = [r for r in todas if r.is_active]
        paused_count = len(todas) - len(ativas)
        entradas = [r for r in ativas if r.type == 'INCOME']
        saidas = [r for r in ativas if r.type != 'INCOME']

        monthly_income = sum(
            (valor_mensal_equivalente(r.amount, r.frequency) for r in entradas),
            Decimal('0.00'),
        )
        monthly_expense = sum(
            (valor_mensal_equivalente(r.amount, r.frequency) for r in saidas),
            Decimal('0.00'),
        )
        pendentes = Transaction.objects.filter(
            user=usuario,
            recurring_source__isnull=False,
            status='PENDING',
            is_balance_adjustment=False,
        ).aggregate(
            qtd=Count('pk'),
            soma=Coalesce(Sum('amount'), Decimal('0.00')),
        )

        return {
            'active_count': len(ativas),
            'paused_count': paused_count,
            'income_count': len(entradas),
            'expense_count': len(saidas),
            'monthly_income': dinheiro(monthly_income),
            'monthly_expense': dinheiro(monthly_expense),
            'monthly_balance': dinheiro(monthly_income - monthly_expense),
            'pending_occurrences_count': pendentes['qtd'],
            'pending_occurrences_amount': dinheiro(pendentes['soma']),
        }

    def list(self, request, *args, **kwargs):
        materializar_recorrencias(usuario=request.user)
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        resposta = self.get_paginated_response(self.get_serializer(page, many=True).data)
        resposta.data['summary'] = self._resumo_das_series(request.user)
        return resposta

    @action(detail=True, methods=['post'])
    def toggle(self, request, pk=None):
        serie = self.get_object()
        if serie.is_active:
            serie.is_active = False
            serie.next_due_date = None
            serie.save(update_fields=['is_active', 'next_due_date', 'updated_at'])
        else:
            if serie.account_id and not serie.account.is_active:
                raise ValidationError({
                    'account': ['A conta vinculada foi excluída. Escolha outra conta antes de reativar.'],
                })
            proxima = calcular_proxima_data(
                serie.start_date,
                serie.frequency,
                depois_de=serie.last_processed,
                referencia=hoje(),
                end_date=serie.end_date,
            )
            if proxima is None:
                raise ValidationError({
                    'end_date': ['O prazo final desta recorrência já passou. Edite a data final antes de reativar.'],
                })
            serie.is_active = True
            serie.next_due_date = proxima
            serie.save(update_fields=['is_active', 'next_due_date', 'updated_at'])
            materializar_recorrencias(usuario=request.user)

        atualizada = self.get_queryset().get(pk=serie.pk)
        return Response(self.get_serializer(atualizada).data)

    @action(detail=True, methods=['post'], url_path='generate-now')
    def generate_now(self, request, pk=None):
        serie = self.get_object()
        if not serie.is_active or serie.next_due_date is None:
            raise ValidationError({'detail': 'Esta recorrência está pausada ou encerrada.'})
        if serie.account_id and not serie.account.is_active:
            raise ValidationError({
                'account': ['A conta vinculada foi excluída. Escolha outra conta.'],
            })

        exigir_adequacao(request.user)
        conferir_limite(request.user, 'limite_transacoes_dia')

        _, nova_tx = gerar_proxima_ocorrencia_agora(serie)
        atualizada = self.get_queryset().get(pk=serie.pk)
        return Response({
            'recurring': self.get_serializer(atualizada).data,
            'transaction': TransactionSerializer(nova_tx, context={'request': request}).data,
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='cancel-pending')
    def cancel_pending(self, request, pk=None):
        serie = self.get_object()
        transaction_id = request.data.get('transaction_id') if isinstance(request.data, dict) else None
        resultado = cancelar_pendente_da_serie(serie, transaction_id=transaction_id)
        if resultado is None:
            raise ValidationError({'detail': 'Nenhum lançamento pendente encontrado para cancelar.'})
        atualizada = self.get_queryset().get(pk=serie.pk)
        return Response(self.get_serializer(atualizada).data, status=status.HTTP_200_OK)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        with transaction.atomic():
            serie = RecurringTransaction.objects.select_for_update().get(pk=instance.pk)
            if Transaction.objects.filter(recurring_source=serie).exists():
                serie.is_active = False
                serie.next_due_date = None
                serie.save(update_fields=['is_active', 'next_due_date', 'updated_at'])
                atualizada = self.get_queryset().get(pk=serie.pk)
                return Response({
                    'action': 'deactivated',
                    'detail': (
                        'Recorrência inativada porque já possui lançamentos vinculados. '
                        'Os lançamentos criados permanecem no Diário de Bordo.'
                    ),
                    'recurring': self.get_serializer(atualizada).data,
                }, status=status.HTTP_200_OK)

            serie.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
