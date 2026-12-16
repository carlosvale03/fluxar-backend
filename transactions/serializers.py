from datetime import timedelta

from rest_framework import serializers
from django.db import transaction
from .models import Transaction, Category, ClasseDeDespesa, Tag, RecurringTransaction, CorrecaoDeCategoria
from accounts.models import Account, CreditCard
from accounts.saldo import recalcular
from .recorrencias import calcular_proxima_data, dias_de_antecedencia
from .services import TransactionService
from .classes import classes_efetivas
from .vinculos import ListaComVinculos, dados_dos_vinculos, desfazer_vinculos, raiz_da_compra, vincular
from core.datas import hoje
from core.fields import (
    OwnedPrimaryKeyRelatedField, CONTA_NAO_ENCONTRADA, CARTAO_NAO_ENCONTRADO,
    CATEGORIA_NAO_ENCONTRADA, TAG_NAO_ENCONTRADA, CLASSE_NAO_ENCONTRADA, TRANSACAO_NAO_ENCONTRADA,
)
from core.travas import conferir_limite, exigir_adequacao, exigir_recurso
from core.valores import dinheiro, validar_valor_positivo
from core.texto import normalizar
from data_exchange.importacao.texto import normalizar_descricao

# Tipos que o endpoint genérico cria e entre os quais troca (SALDO-18, SALDO-19).
# Transferência, compra no cartão e pagamento de fatura nascem só das
# operações próprias (AD-005).
TIPOS_DO_ENDPOINT = ('INCOME', 'EXPENSE')
TIPO_NAO_CRIAVEL = 'Por aqui só é possível criar receitas e despesas.'
TIPO_NAO_ALTERAVEL = 'O tipo só pode ser trocado entre receita e despesa.'
COMPRA_SO_PELA_FATURA = 'Compras no cartão são efetivadas pelo pagamento da fatura.'

# Classes de despesa (CLASSE-04 a CLASSE-08)
LIMITE_DE_CLASSES = 5
LIMITE_DE_CLASSES_ATINGIDO = 'Limite de 5 classes atingido.'
NOME_DE_CLASSE_REPETIDO = 'Já existe uma classe com esse nome.'
CLASSE_PADRAO_FIXA = 'As classes padrão não podem ser excluídas nem renomeadas.'
COR_INVALIDA = 'Informe a cor no formato #RRGGBB.'


class ClasseDeDespesaSerializer(serializers.ModelSerializer):
    """
    `{id, name, color, is_default, categories_count}`. O nome tem de 1 a 30
    caracteres e é único por usuário sem diferença de maiúsculas e acentos
    (CLASSE-06, CLASSE-07). `categories_count` são as categorias ativas com
    essa classe própria (CLASSE-09), anotada pela view.
    """
    name = serializers.CharField(source='nome', max_length=30)
    color = serializers.RegexField(
        r'^#[0-9A-Fa-f]{6}$', source='cor', error_messages={'invalid': COR_INVALIDA},
    )
    is_default = serializers.BooleanField(source='padrao', read_only=True)
    categories_count = serializers.SerializerMethodField()

    class Meta:
        model = ClasseDeDespesa
        fields = ['id', 'name', 'color', 'is_default', 'categories_count']
        read_only_fields = ['id']

    def get_categories_count(self, obj):
        contagem = getattr(obj, 'categories_count', None)
        if contagem is None:
            contagem = obj.categorias.filter(is_active=True).count()
        return contagem

    def validate_name(self, valor):
        repetida = ClasseDeDespesa.objects.filter(
            user=self.context['request'].user, nome_normalizado=normalizar(valor)[:30],
        )
        if self.instance is not None:
            repetida = repetida.exclude(pk=self.instance.pk)
        if repetida.exists():
            raise serializers.ValidationError(NOME_DE_CLASSE_REPETIDO)
        return valor

    def _com_nome_normalizado(self, validated_data):
        if 'nome' in validated_data:
            validated_data['nome_normalizado'] = normalizar(validated_data['nome'])[:30]
        return validated_data

    def create(self, validated_data):
        validated_data['user'] = self.context['request'].user
        return super().create(self._com_nome_normalizado(validated_data))

    def update(self, instance, validated_data):
        return super().update(instance, self._com_nome_normalizado(validated_data))


RECEITA_SEM_CLASSE = 'Categorias de receita não têm classe.'


class CategorySerializer(serializers.ModelSerializer):
    subcategories = serializers.SerializerMethodField()
    parent_name = serializers.ReadOnlyField(source='parent.name')
    parent = OwnedPrimaryKeyRelatedField(
        queryset=Category.objects.all(), not_found_message=CATEGORIA_NAO_ENCONTRADA,
        required=False, allow_null=True,
    )
    # Classe própria da categoria de despesa (CLASSE-17, CLASSE-23)
    expense_class = OwnedPrimaryKeyRelatedField(
        source='classe', queryset=ClasseDeDespesa.objects.all(), not_found_message=CLASSE_NAO_ENCONTRADA,
        required=False, allow_null=True,
    )
    # Classe efetiva e se ela vem da mãe (CLASSE-16, CLASSE-18)
    effective_class = serializers.SerializerMethodField()
    class_inherited = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = [
            'id', 'name', 'icon', 'color', 'type', 'parent', 'parent_name', 'subcategories', 'is_active',
            'expense_class', 'effective_class', 'class_inherited',
        ]
        read_only_fields = ['id', 'subcategories', 'parent_name']

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        # Categoria-pai de outro usuário não aparece (ISOL-15)
        if instance.parent_id and instance.parent.user_id != instance.user_id:
            ret['parent'] = None
            ret['parent_name'] = None
        return ret

    def _classe_efetiva(self, obj):
        """
        `(classe, herdada)` pelo mapa do dono da categoria, guardado no
        contexto para as subcategorias e as demais linhas não repetirem a
        consulta (AD-052).
        """
        mapas = self.context.setdefault('_classes_efetivas', {})
        if obj.user_id not in mapas:
            mapas[obj.user_id] = classes_efetivas(obj.user_id) if obj.user_id else {}
        return mapas[obj.user_id].get(obj.pk, (None, False))

    def get_effective_class(self, obj):
        classe, _ = self._classe_efetiva(obj)
        if classe is None:
            return None
        return {'id': str(classe.pk), 'name': classe.nome, 'color': classe.cor}

    def get_class_inherited(self, obj):
        return self._classe_efetiva(obj)[1]

    def get_subcategories(self, obj):
        # Retorna subcategorias de 1º nível, só as do dono da categoria (ISOL-14)
        subs = obj.subcategories.filter(is_active=True, user_id=obj.user_id)
        return CategorySerializer(subs, many=True, context=self.context).data

    def validate(self, attrs):
        tipo = attrs.get('type', self.instance.type if self.instance else 'EXPENSE')
        if tipo == 'INCOME':
            # Receita não tem classe (CLASSE-21); a despesa que vira receita
            # perde a classe própria (CLASSE-22)
            if attrs.get('classe') is not None:
                raise serializers.ValidationError({'expense_class': [RECEITA_SEM_CLASSE]})
            if self.instance is not None and self.instance.classe_id:
                attrs['classe'] = None
        return attrs

    def create(self, validated_data):
        user = self.context['request'].user
        parent = validated_data.get('parent')
        
        exigir_adequacao(user)
        exigir_recurso(user, 'categorias_customizadas')
        # Categorias principais e subcategorias da mesma categoria (PERM-16)
        if parent:
            conferir_limite(user, 'limite_subcategorias', parent=parent)
        else:
            conferir_limite(user, 'limite_categorias')
        
        validated_data['user'] = user
        return super().create(validated_data)

class TagSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ['id', 'name', 'color']
        read_only_fields = ['id']

class TransactionSerializer(serializers.ModelSerializer):
    account_detail = serializers.SerializerMethodField()
    category_detail = CategorySerializer(source='category', read_only=True)
    tags_detail = TagSerializer(source='tags', many=True, read_only=True)

    # Relações graváveis: só objetos do usuário da requisição (AD-032), e
    # conta excluída não recebe movimentação nova (SALDO-35)
    account = OwnedPrimaryKeyRelatedField(
        queryset=Account.objects.filter(is_active=True), not_found_message=CONTA_NAO_ENCONTRADA,
        required=False, allow_null=True,
    )
    credit_card = OwnedPrimaryKeyRelatedField(
        queryset=CreditCard.objects.all(), not_found_message=CARTAO_NAO_ENCONTRADO,
        required=False, allow_null=True,
    )
    category = OwnedPrimaryKeyRelatedField(
        queryset=Category.objects.all(), not_found_message=CATEGORIA_NAO_ENCONTRADA,
        required=False, allow_null=True,
    )
    tags = OwnedPrimaryKeyRelatedField(
        queryset=Tag.objects.all(), not_found_message=TAG_NAO_ENCONTRADA,
        many=True, required=False,
    )
    
    # Transfer details
    related_transaction = serializers.SerializerMethodField()
    target_account_id = OwnedPrimaryKeyRelatedField(
        queryset=Account.objects.filter(is_active=True),
        not_found_message=CONTA_NAO_ENCONTRADA,
        write_only=True, 
        required=False, 
    )
    signed_amount = serializers.SerializerMethodField()
    update_scope = serializers.ChoiceField(
        choices=['SINGLE', 'ALL_FUTURE'], 
        default='SINGLE', 
        write_only=True
    )
    is_recurring = serializers.BooleanField(write_only=True, default=False)
    frequency = serializers.ChoiceField(
        choices=RecurringTransaction.FREQUENCY_CHOICES, 
        required=False, 
        write_only=True
    )
    recurring_source = serializers.PrimaryKeyRelatedField(read_only=True)
    # Lote da importação e categoria sugerida pelo histórico (IMPORT-45, IMPORT-46)
    category_suggested = serializers.BooleanField(source='categoria_sugerida', read_only=True)
    # A principal da compra, lida da raiz numa parcela (VINCULO-26). Na
    # criação, lança a despesa como gasto relacionado (VINCULO-01); depois,
    # o vínculo muda só pela rota `link`
    principal = OwnedPrimaryKeyRelatedField(
        queryset=Transaction.objects.all(), not_found_message=TRANSACAO_NAO_ENCONTRADA,
        required=False, allow_null=True,
    )

    class Meta:
        model = Transaction
        fields = [
            'id', 'type', 'status', 'description', 'amount', 'signed_amount', 'date', 'purchase_date',
            'account', 'account_detail', 'credit_card', 'invoice', 
            'category', 'category_detail',
            'tags', 'tags_detail',
            'is_installment', 'installment_number', 'installment_total',
            'transfer_id', 'related_transaction', 'target_account_id', 'update_scope',
            'is_recurring', 'frequency', 'recurring_source',
            'import_batch', 'category_suggested', 'principal',
            'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'invoice', 'is_installment', 'installment_number', 'installment_total',
            'transfer_id', 'related_transaction', 'signed_amount', 'recurring_source',
            'import_batch', 'category_suggested',
            'created_at', 'updated_at'
        ]
        # Valor maior que zero, com até duas casas (SALDO-09)
        extra_kwargs = {'amount': {'validators': [validar_valor_positivo]}}
        list_serializer_class = ListaComVinculos

    def to_representation(self, instance):
        """
        Injeta is_recurring e frequency no output baseado no recurring_source.
        """
        representation = super().to_representation(instance)
        # Campos do vínculo, os da compra numa parcela (VINCULO-26, VINCULO-27)
        representation.update(self._vinculo(instance))

        # Conta, categoria e tags de outro usuário não aparecem (ISOL-15)
        dono = instance.user_id
        if instance.account_id and instance.account.user_id != dono:
            representation['account'] = None
            representation['account_detail'] = None
        if instance.category_id and instance.category.user_id != dono:
            representation['category'] = None
            representation['category_detail'] = None
        tags_alheias = {str(tag.id) for tag in instance.tags.all() if tag.user_id != dono}
        if tags_alheias:
            representation['tags'] = [i for i in representation['tags'] if str(i) not in tags_alheias]
            representation['tags_detail'] = [
                tag for tag in representation['tags_detail'] if tag['id'] not in tags_alheias
            ]
        
        # Se tem recurring_source, é recorrente
        has_recurrence = instance.recurring_source is not None
        representation['is_recurring'] = has_recurrence
        
        if has_recurrence:
            representation['frequency'] = instance.recurring_source.frequency
        else:
            representation['frequency'] = None
            
        return representation

    def _vinculo(self, obj):
        """
        `principal`, `principal_detail`, `dependents_count` e `total_cost` da
        compra de `obj`. A lista calcula os de todas as linhas de uma vez em
        `ListaComVinculos`; um objeto sozinho calcula só os dele.
        """
        dados = self.context.setdefault('_vinculos', {})
        raiz = raiz_da_compra(obj)
        if raiz not in dados:
            dados.update(dados_dos_vinculos([obj]))
        return dados[raiz]

    def get_signed_amount(self, obj):
        # Retorna negativo para saídas e positivo para entradas
        # Dinheiro como texto (CONTRATO-16)
        if obj.type in ['EXPENSE', 'TRANSFER_OUT', 'INVOICE_PAYMENT', 'CREDIT_CARD']:
            return dinheiro(-abs(obj.amount))
        return dinheiro(abs(obj.amount))

    def get_account_detail(self, obj):
        if obj.account:
            return {'id': obj.account.id, 'name': obj.account.name}
        return None

    def get_related_transaction(self, obj):
        if obj.transfer_id:
            # Tenta achar a parceira
            # Cachear isso seria bom, mas para detail view ok.
            # Só a parceira do dono da transação, com a conta dele (ISOL-14, ISOL-15)
            qs = Transaction.objects.filter(
                transfer_id=obj.transfer_id, user_id=obj.user_id
            ).exclude(id=obj.id)
            partner = qs.first()
            if partner:
                 conta_do_dono = partner.account if partner.account and partner.account.user_id == obj.user_id else None
                 return {
                     'id': partner.id,
                     'account_name': conta_do_dono.name if conta_do_dono else 'Desconhecida',
                     'amount': partner.amount,
                     'type': partner.type
                 }
        return None

    def validate(self, attrs):
        # Edição de transação ainda ligada a objeto de outro usuário, ou a
        # categoria-modelo, é recusada até o corpo desfazer a ligação (ISOL-02)
        if self.instance is not None:
            dono = self.instance.user_id
            erros = {}
            for campo, mensagem in (
                ('account', CONTA_NAO_ENCONTRADA),
                ('credit_card', CARTAO_NAO_ENCONTRADO),
                ('category', CATEGORIA_NAO_ENCONTRADA),
            ):
                atual = getattr(self.instance, campo)
                if campo not in attrs and atual is not None and atual.user_id != dono:
                    erros[campo] = [mensagem]
            if 'tags' not in attrs and self.instance.tags.exclude(user_id=dono).exists():
                erros['tags'] = [TAG_NAO_ENCONTRADA]
            if erros:
                raise serializers.ValidationError(erros)
        self._validar_tipo_e_status(attrs)
        # A data da compra só existe na compra no cartão (FATURA-16, AD-039)
        if self.instance is None or self.instance.type != 'CREDIT_CARD':
            attrs.pop('purchase_date', None)
        return attrs

    def _validar_tipo_e_status(self, attrs):
        tipo = attrs.get('type')
        if self.instance is None:
            if tipo not in TIPOS_DO_ENDPOINT:
                raise serializers.ValidationError({'type': [TIPO_NAO_CRIAVEL]})
            return
        atual = self.instance.type
        if tipo is not None and tipo != atual and not (tipo in TIPOS_DO_ENDPOINT and atual in TIPOS_DO_ENDPOINT):
            raise serializers.ValidationError({'type': [TIPO_NAO_ALTERAVEL]})
        # Compra no cartão só é efetivada pelo pagamento da fatura (SALDO-46)
        if atual == 'CREDIT_CARD' and attrs.get('status') == 'COMPLETED' and self.instance.status != 'COMPLETED':
            raise serializers.ValidationError({'status': [COMPRA_SO_PELA_FATURA]})

    @transaction.atomic
    def create(self, validated_data):
        user = self.context['request'].user
        exigir_adequacao(user)
        conferir_limite(user, 'limite_transacoes_dia')
        
        # Extrair dados de recorrência
        is_recurring = validated_data.pop('is_recurring', False)
        frequency = validated_data.pop('frequency', None)
        
        # Extrair tags
        tags = validated_data.pop('tags', [])
        principal = validated_data.pop('principal', None)
        
        # Limpar campos virtuais
        validated_data.pop('target_account_id', None)
        validated_data.pop('update_scope', None)
        
        # 1. Criar a Transação base
        validated_data['user'] = user
        transaction = super().create(validated_data)
        
        if tags:
            transaction.tags.set(tags)

        # Gasto relacionado: o vínculo vai no mesmo `atomic`, e a recusa
        # desfaz a criação (VINCULO-01, VINCULO-18). Só esta ocorrência se
        # liga, nunca a série (VINCULO-13)
        if principal is not None:
            transaction.principal = vincular(transaction, principal).principal
            
        # 2. Lógica de Recorrência: cria apenas a série (sem 12 lançamentos antecipados)
        if is_recurring and frequency:
            proxima_data = calcular_proxima_data(
                transaction.date,
                frequency,
                depois_de=transaction.date,
                referencia=hoje(),
            )
            recur = RecurringTransaction.objects.create(
                user=user,
                description=transaction.description,
                amount=transaction.amount,
                type=transaction.type,
                account=transaction.account,
                credit_card=transaction.credit_card,
                category=transaction.category,
                frequency=frequency,
                start_date=transaction.date,
                last_processed=transaction.date,
                next_due_date=proxima_data,
            )
            if tags:
                recur.tags.set(tags)

            # Vincular a transação original ao template
            transaction.recurring_source = recur
            transaction.save(update_fields=['recurring_source'])

        return transaction

    def update(self, instance, validated_data):
        tags = validated_data.pop('tags', None)
        scope = validated_data.pop('update_scope', 'SINGLE')
        validated_data.pop('principal', None)
        for campo in ('is_recurring', 'frequency'):
            validated_data.pop(campo, None)

        # 1. Perna de transferência: as duas pernas mudam juntas (SALDO-13 a SALDO-15)
        if instance.transfer_id:
            t = TransactionService.editar_transferencia(
                instance, validated_data, self.context['request'].user,
            )
            if tags is not None:
                t.tags.set(tags)
            return t
        validated_data.pop('target_account_id', None)

        # Compra no cartão: fatura paga, realocação e escopos (FATURA-17, FATURA-19)
        if instance.type == 'CREDIT_CARD':
            t = TransactionService.editar_compra(instance, validated_data, scope)
            if tags is not None:
                t.tags.set(tags)
            return t

        # 2. Batch Installment Update (ALL_FUTURE)
        if scope == 'ALL_FUTURE' and instance.is_installment:
            from django.db.models import Q
            root_id = instance.parent_transaction_id or instance.id
            
            # Busca parcelas futuras (excluindo a atual, que será atualizada pelo super().update)
            # Só parcelas do dono da transação editada (ISOL-14)
            futures = Transaction.objects.filter(
                Q(id=root_id) | Q(parent_transaction_id=root_id)
            ).filter(
                installment_number__gt=instance.installment_number,
                user_id=instance.user_id,
            )
            
            for txn in futures:
                # Descrição NÃO propaga (para manter n/total)
                if 'amount' in validated_data:
                    txn.amount = validated_data['amount']
                if 'category' in validated_data:
                    txn.category = validated_data['category']
                
                txn.save()

        # 3. Normal Update
        correcao = self._correcao_de_categoria(instance, validated_data)
        if correcao is not None:
            validated_data['categoria_sugerida'] = False
        virou_receita = instance.type != 'INCOME' and validated_data.get('type') == 'INCOME'
        t = super().update(instance, validated_data)
        if correcao is not None:
            correcao.save()
        # Receita não se vincula: a despesa que vira receita perde os vínculos (VINCULO-16)
        if virou_receita:
            desfazer_vinculos([t.pk], t.user_id)
            t.principal = None
        
        if tags is not None:
            t.tags.set(tags)
            
        return t

    def _correcao_de_categoria(self, instance, validated_data):
        """
        A correção a gravar quando a categoria de uma transação importada é
        definida ou trocada, ou `None` (IMPORT-42). Guarda a descrição de
        antes da edição, que é a que volta nas próximas importações
        (IMPORT-43). A correção é sempre do dono da transação (IMPORT-49).
        """
        if instance.import_batch is None or 'category' not in validated_data:
            return None
        depois = validated_data['category']
        if (depois.pk if depois else None) == instance.category_id:
            return None
        return CorrecaoDeCategoria(
            user_id=instance.user_id, transacao=instance,
            descricao=instance.description,
            descricao_normalizada=normalizar_descricao(instance.description),
            conta=validated_data.get('account', instance.account),
            categoria_antes_id=instance.category_id, categoria_depois=depois,
        )

# Serializers Específicos para Ações
class TransferSerializer(serializers.Serializer):
    # Só contas ativas do usuário da requisição (AD-032, SALDO-35)
    account_from = OwnedPrimaryKeyRelatedField(
        queryset=Account.objects.filter(is_active=True), not_found_message=CONTA_NAO_ENCONTRADA,
    )
    account_to = OwnedPrimaryKeyRelatedField(
        queryset=Account.objects.filter(is_active=True), not_found_message=CONTA_NAO_ENCONTRADA,
    )
    amount = serializers.DecimalField(max_digits=15, decimal_places=2, validators=[validar_valor_positivo])
    date = serializers.DateField()
    description = serializers.CharField(max_length=255, required=False, default="Transferência")
    tags = OwnedPrimaryKeyRelatedField(
        queryset=Tag.objects.all(), not_found_message=TAG_NAO_ENCONTRADA,
        many=True, required=False,
    )


class VinculoSerializer(serializers.Serializer):
    """
    Corpo de `POST /transactions/{id}/link/`: a principal, só do usuário da
    requisição; a de outro usuário recebe a mesma mensagem de um id
    inexistente (VINCULO-11, AD-010).
    """
    principal = OwnedPrimaryKeyRelatedField(
        queryset=Transaction.objects.all(), not_found_message=TRANSACAO_NAO_ENCONTRADA,
    )


class CreditCardExpenseSerializer(serializers.Serializer):
    # Cartão excluído não recebe compra nova
    credit_card = OwnedPrimaryKeyRelatedField(
        queryset=CreditCard.objects.filter(is_active=True), not_found_message=CARTAO_NAO_ENCONTRADO,
    )
    amount = serializers.DecimalField(max_digits=15, decimal_places=2, validators=[validar_valor_positivo])
    date = serializers.DateField()
    description = serializers.CharField(max_length=255)
    category = OwnedPrimaryKeyRelatedField(
        queryset=Category.objects.all(), not_found_message=CATEGORIA_NAO_ENCONTRADA,
    )
    installments = serializers.IntegerField(default=1, min_value=1)
    # Gasto relacionado (VINCULO-01)
    principal = OwnedPrimaryKeyRelatedField(
        queryset=Transaction.objects.all(), not_found_message=TRANSACAO_NAO_ENCONTRADA,
        required=False, allow_null=True,
    )
    tags = OwnedPrimaryKeyRelatedField(
        queryset=Tag.objects.all(), not_found_message=TAG_NAO_ENCONTRADA,
        many=True, required=False,
    )


class BulkTransactionItemSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=['EXPENSE', 'INCOME', 'CREDIT_CARD_EXPENSE'])
    description = serializers.CharField(max_length=255, allow_blank=True)
    amount = serializers.DecimalField(max_digits=15, decimal_places=2)
    date = serializers.DateField()
    category = serializers.UUIDField()
    account = serializers.UUIDField(required=False, allow_null=True)
    credit_card = serializers.UUIDField(required=False, allow_null=True)
    installments = serializers.IntegerField(required=False, default=1, min_value=1, max_value=99)


class BulkCreateTransactionsSerializer(serializers.Serializer):
    items = BulkTransactionItemSerializer(
        many=True,
        min_length=1,
        max_length=TransactionService.MAX_BULK_ITEMS,
    )


class RecurringTransactionSerializer(serializers.ModelSerializer):
    """
    Série recorrente (`/api/recurring/`).

    Cada registro representa uma regra contínua que gera transações
    individualmente perto do vencimento, sem criar 12 ocorrências antecipadas.
    """
    account = OwnedPrimaryKeyRelatedField(
        queryset=Account.objects.filter(is_active=True),
        not_found_message=CONTA_NAO_ENCONTRADA,
    )
    account_detail = serializers.SerializerMethodField()
    category = OwnedPrimaryKeyRelatedField(
        queryset=Category.objects.all(),
        not_found_message=CATEGORIA_NAO_ENCONTRADA,
        required=False,
        allow_null=True,
    )
    category_detail = CategorySerializer(source='category', read_only=True)
    tags = OwnedPrimaryKeyRelatedField(
        queryset=Tag.objects.all(),
        not_found_message=TAG_NAO_ENCONTRADA,
        many=True,
        required=False,
    )
    tags_detail = TagSerializer(source='tags', many=True, read_only=True)
    signed_amount = serializers.SerializerMethodField()
    generated_count = serializers.SerializerMethodField()
    pending_count = serializers.SerializerMethodField()
    next_pending_transaction = serializers.SerializerMethodField()
    create_first_now = serializers.BooleanField(write_only=True, required=False, allow_null=True, default=None)
    initial_status = serializers.ChoiceField(
        choices=['COMPLETED', 'PENDING'],
        write_only=True,
        required=False,
        allow_null=True,
        default=None,
    )

    class Meta:
        model = RecurringTransaction
        fields = [
            'id', 'description', 'amount', 'signed_amount', 'type',
            'account', 'account_detail', 'credit_card',
            'category', 'category_detail',
            'tags', 'tags_detail',
            'frequency', 'start_date', 'end_date', 'last_processed', 'next_due_date',
            'is_active', 'generated_count', 'pending_count', 'next_pending_transaction',
            'create_first_now', 'initial_status',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'credit_card', 'last_processed', 'next_due_date',
            'generated_count', 'pending_count', 'next_pending_transaction',
            'created_at', 'updated_at',
        ]
        extra_kwargs = {
            'amount': {'validators': [validar_valor_positivo]},
        }

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        dono = instance.user_id
        if instance.account_id and instance.account.user_id != dono:
            ret['account'] = None
            ret['account_detail'] = None
        if instance.category_id and instance.category.user_id != dono:
            ret['category'] = None
            ret['category_detail'] = None
        tags_alheias = {str(tag.id) for tag in instance.tags.all() if tag.user_id != dono}
        if tags_alheias:
            ret['tags'] = [i for i in ret['tags'] if str(i) not in tags_alheias]
            ret['tags_detail'] = [
                tag for tag in ret['tags_detail'] if tag['id'] not in tags_alheias
            ]
        return ret

    def get_signed_amount(self, obj):
        if obj.type in ['EXPENSE', 'TRANSFER_OUT', 'INVOICE_PAYMENT', 'CREDIT_CARD']:
            return dinheiro(-abs(obj.amount))
        return dinheiro(abs(obj.amount))

    def get_account_detail(self, obj):
        if obj.account_id and obj.account.user_id == obj.user_id:
            return {
                'id': str(obj.account.id),
                'name': obj.account.name,
                'institution': obj.account.institution,
                'color': obj.account.color,
                'type': obj.account.type,
            }
        return None

    def get_generated_count(self, obj):
        contagem = getattr(obj, 'generated_count_ann', None)
        if contagem is not None:
            return contagem
        return obj.generated_transactions.filter(user_id=obj.user_id).count()

    def get_pending_count(self, obj):
        contagem = getattr(obj, 'pending_count_ann', None)
        if contagem is not None:
            return contagem
        return obj.generated_transactions.filter(user_id=obj.user_id, status='PENDING').count()

    def get_next_pending_transaction(self, obj):
        prefetched = getattr(obj, '_prefetched_pendentes', None)
        if prefetched is not None:
            proxima = prefetched[0] if prefetched else None
        else:
            proxima = (
                obj.generated_transactions.filter(user_id=obj.user_id, status='PENDING')
                .order_by('date', 'created_at')
                .first()
            )
        if proxima is None:
            return None
        return {
            'id': str(proxima.pk),
            'date': proxima.date.isoformat(),
            'amount': dinheiro(proxima.amount),
            'status': proxima.status,
        }

    def validate(self, attrs):
        if self.instance is not None:
            dono = self.instance.user_id
            erros = {}
            for campo, mensagem in (
                ('account', CONTA_NAO_ENCONTRADA),
                ('category', CATEGORIA_NAO_ENCONTRADA),
            ):
                atual = getattr(self.instance, campo)
                if campo not in attrs and atual is not None and atual.user_id != dono:
                    erros[campo] = [mensagem]
            if 'tags' not in attrs and self.instance.tags.exclude(user_id=dono).exists():
                erros['tags'] = [TAG_NAO_ENCONTRADA]
            if erros:
                raise serializers.ValidationError(erros)

        tipo = attrs.get('type', self.instance.type if self.instance else None)
        if tipo not in TIPOS_DO_ENDPOINT:
            msg = TIPO_NAO_CRIAVEL if self.instance is None else TIPO_NAO_ALTERAVEL
            raise serializers.ValidationError({'type': [msg]})

        start = attrs.get('start_date', self.instance.start_date if self.instance else None)
        end = attrs.get('end_date', self.instance.end_date if self.instance else None)
        if end is not None and start is not None and end < start:
            raise serializers.ValidationError({
                'end_date': ['A data final deve ser igual ou posterior à data de início.'],
            })

        request = self.context.get('request')
        usuario = getattr(request, 'user', None)
        if usuario is not None and 'tags' in attrs:
            novas = {tag.pk for tag in attrs['tags']}
            if self.instance is None:
                if novas:
                    exigir_recurso(usuario, 'tags')
            else:
                atuais = set(self.instance.tags.values_list('pk', flat=True))
                if novas != atuais:
                    exigir_recurso(usuario, 'tags')

        return attrs

    @transaction.atomic
    def create(self, validated_data):
        user = self.context['request'].user
        exigir_adequacao(user)
        exigir_recurso(user, 'transacoes_recorrentes')

        tags = validated_data.pop('tags', [])
        create_first_now = validated_data.pop('create_first_now', None)
        initial_status = validated_data.pop('initial_status', None)
        validated_data['user'] = user

        data_hoje = hoje()
        start_date = validated_data['start_date']
        end_date = validated_data.get('end_date')
        frequency = validated_data['frequency']
        ativa = validated_data.get('is_active', True)
        janela = data_hoje + timedelta(days=dias_de_antecedencia(frequency))
        deve_criar = ativa and (
            (create_first_now is True)
            or (create_first_now is None and start_date <= janela)
        )

        if deve_criar:
            conferir_limite(user, 'limite_transacoes_dia')
            status_tx = initial_status or ('PENDING' if start_date > data_hoje else 'COMPLETED')
            proxima_data = calcular_proxima_data(
                start_date,
                frequency,
                depois_de=start_date,
                referencia=data_hoje,
                end_date=end_date,
            )
            serie = RecurringTransaction.objects.create(
                last_processed=start_date,
                next_due_date=proxima_data,
                **validated_data,
            )
            if tags:
                serie.tags.set(tags)

            tx = Transaction.objects.create(
                user=user,
                description=serie.description,
                amount=serie.amount,
                type=serie.type,
                account=serie.account,
                category=serie.category,
                date=start_date,
                status=status_tx,
                recurring_source=serie,
            )
            if tags:
                tx.tags.set(tags)
            return serie

        proxima = start_date if ativa else None
        if proxima is not None and end_date is not None and proxima > end_date:
            proxima = None
        serie = RecurringTransaction.objects.create(
            last_processed=None,
            next_due_date=proxima,
            **validated_data,
        )
        if tags:
            serie.tags.set(tags)
        return serie

    @transaction.atomic
    def update(self, instance, validated_data):
        tags = validated_data.pop('tags', None)
        validated_data.pop('create_first_now', None)
        validated_data.pop('initial_status', None)

        era_ativa = instance.is_active
        freq_antes = instance.frequency
        inicio_antes = instance.start_date
        fim_antes = instance.end_date

        campos_propagados = {
            k for k in ('description', 'amount', 'category', 'account', 'type')
            if k in validated_data
        }
        serie = super().update(instance, validated_data)
        if tags is not None:
            serie.tags.set(tags)

        if not serie.is_active:
            serie.next_due_date = None
        elif (
            not era_ativa
            or serie.frequency != freq_antes
            or serie.start_date != inicio_antes
            or serie.end_date != fim_antes
            or serie.next_due_date is None
        ):
            serie.next_due_date = calcular_proxima_data(
                serie.start_date,
                serie.frequency,
                depois_de=serie.last_processed,
                referencia=hoje(),
                end_date=serie.end_date,
            )
        serie.save(update_fields=['next_due_date', 'updated_at'])

        if campos_propagados or tags is not None:
            pendentes = Transaction.objects.filter(
                user_id=serie.user_id,
                recurring_source=serie,
                status='PENDING',
            )
            contas = set(pendentes.values_list('account_id', flat=True))
            ids = list(pendentes.values_list('pk', flat=True))
            if campos_propagados and ids:
                dados_tx = {campo: getattr(serie, campo) for campo in campos_propagados}
                pendentes.update(**dados_tx)
                if dados_tx.get('type') == 'INCOME':
                    desfazer_vinculos(ids, serie.user_id)
            if tags is not None and ids:
                for tx in pendentes:
                    tx.tags.set(tags)
            if ids:
                recalcular(*contas, serie.account_id)

        for attr in ('_prefetched_pendentes', 'generated_count_ann', 'pending_count_ann'):
            serie.__dict__.pop(attr, None)
        return serie
