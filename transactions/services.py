import uuid
from datetime import date
from decimal import Decimal
from django.db import transaction
from django.db.models import F, Q
from rest_framework.exceptions import ValidationError

from .models import Transaction, Category, data_no_relatorio
from accounts.faturas import alocar_parcelas, colocar, dividir_valor, obter_fatura, recalcular_totais
from accounts.models import Account, CreditCard
from accounts.saldo import recalcular
from core.fields import CONTA_NAO_ENCONTRADA
from core.travas import LimiteDoPlano, acesso, conferir_limite, exigir_adequacao, exigir_recurso

MESMA_CONTA = 'A conta de origem e a de destino devem ser diferentes.'
COMPRA_EM_FATURA_PAGA = 'Estorne o pagamento da fatura antes de alterar esta compra.'


def grupo_da_compra(parcela):
    """
    A compra inteira de uma parcela: a parcela raiz (`parent_transaction`
    nulo) e as que apontam para ela, só do dono da parcela (ISOL-14), em
    ordem de parcela.
    """
    raiz = parcela.parent_transaction_id or parcela.pk
    return Transaction.objects.filter(
        Q(pk=raiz) | Q(parent_transaction_id=raiz), user_id=parcela.user_id,
    ).select_related('invoice').order_by(F('installment_number').asc(nulls_first=True), 'created_at')


def em_fatura_paga(parcelas):
    """Se alguma das parcelas está numa fatura paga."""
    return any(p.invoice_id and p.invoice.status == 'PAID' for p in parcelas)

class TransactionService:
    @staticmethod
    def create_income(user, account, amount, date, description, category, tags=None):
        """
        Cria uma RECEITA e atualiza o saldo da conta (futuro).
        """
        t = Transaction.objects.create(
            user=user,
            type='INCOME',
            account=account,
            amount=amount,
            date=date,
            description=description,
            category=category
        )
        if tags:
            t.tags.set(tags)
        return t

    @staticmethod
    def create_expense(user, account, amount, date, description, category, tags=None):
        """
        Cria uma DESPESA.
        """
        t = Transaction.objects.create(
            user=user,
            type='EXPENSE',
            account=account,
            amount=amount,
            date=date,
            description=description,
            category=category
        )
        if tags:
            t.tags.set(tags)
        return t

    @staticmethod
    @transaction.atomic
    def create_transfer(user, account_from, account_to, amount, date, description="Transferência", tags=None):
        """
        Cria a transferência: a saída na origem e a entrada no destino, no
        mesmo `atomic`, com o mesmo status e a descrição enviada (SALDO-11,
        SALDO-12). Origem igual ao destino recebe 400 (SALDO-17), e conta
        excluída de qualquer lado também (SALDO-35): o aporte e o resgate de
        meta passam por aqui com o cofrinho, que não vem da requisição.
        Devolve o `transfer_id` que liga as duas pernas.
        """
        if account_from.pk == account_to.pk:
            raise ValidationError({'detail': MESMA_CONTA})
        if Account.objects.filter(pk__in=[account_from.pk, account_to.pk], is_active=False).exists():
            raise ValidationError({'detail': CONTA_NAO_ENCONTRADA})

        transfer_uid = uuid.uuid4()
        for tipo, conta in (('TRANSFER_OUT', account_from), ('TRANSFER_IN', account_to)):
            transacao = Transaction.objects.create(
                user=user, type=tipo, status='COMPLETED', account=conta,
                amount=amount, date=date, description=description,
                transfer_id=transfer_uid,
            )
            if tags:
                transacao.tags.set(tags)
        return transfer_uid

    @staticmethod
    @transaction.atomic
    def editar_compra(parcela, dados, escopo='SINGLE'):
        """
        Edita uma parcela de compra no cartão.
        - Parcela em fatura paga não muda (FATURA-19).
        - O `date` enviado é ignorado: ele vem da fatura (AD-039).
        - Data da compra ou cartão diferente vale para a compra inteira: todas
          as parcelas recebem a data e o cartão novos e são realocadas
          (FATURA-17); recusado se alguma parte está em fatura paga. A data
          atual é `purchase_date or date`, para que uma compra antiga salva
          com a data carregada não mude.
        - Valor e categoria seguem o escopo (`SINGLE` ou `ALL_FUTURE`); os
          demais campos valem só para a parcela editada.
        """
        dados = dict(dados)
        dados.pop('date', None)
        dados.pop('type', None)
        nova_data = dados.pop('purchase_date', None)
        novo_cartao = dados.pop('credit_card', None)

        grupo = list(grupo_da_compra(parcela))
        if em_fatura_paga([p for p in grupo if p.pk == parcela.pk]):
            raise ValidationError({'detail': COMPRA_EM_FATURA_PAGA})

        data_atual = parcela.purchase_date or parcela.date
        muda_data = nova_data is not None and nova_data != data_atual
        muda_cartao = novo_cartao is not None and novo_cartao.pk != parcela.credit_card_id
        if muda_data or muda_cartao:
            if em_fatura_paga(grupo):
                raise ValidationError({'detail': COMPRA_EM_FATURA_PAGA})
            cartao = novo_cartao if muda_cartao else parcela.credit_card
            data = nova_data if muda_data else (grupo[0].purchase_date or grupo[0].date)
            for p, fatura in zip(grupo, alocar_parcelas(cartao, data, len(grupo))):
                alvo = parcela if p.pk == parcela.pk else p
                alvo.purchase_date = data
                if muda_cartao:
                    alvo.credit_card = cartao
                    alvo.account = cartao.account
                colocar(alvo, fatura)

        if escopo == 'ALL_FUTURE' and parcela.is_installment:
            futuras = [
                p for p in grupo
                if p.pk != parcela.pk and p.installment_number is not None
                and p.installment_number > parcela.installment_number
            ]
            if em_fatura_paga(futuras):
                raise ValidationError({'detail': COMPRA_EM_FATURA_PAGA})
            for p in futuras:
                # Descrição não propaga, para manter o n/total
                for campo in ('amount', 'category'):
                    if campo in dados:
                        setattr(p, campo, dados[campo])
                p.save()

        for campo, valor in dados.items():
            setattr(parcela, campo, valor)
        parcela.save()
        return parcela

    @staticmethod
    @transaction.atomic
    def editar_transferencia(perna, dados, user):
        """
        Edita uma perna de transferência e mantém a outra igual (SALDO-13 a
        SALDO-15). Valor, data e status valem para as duas pernas; a
        descrição é de cada uma. `account` é a conta da perna editada e
        `target_account_id`, a da outra perna. O tipo não muda. As contas
        antigas e as novas são recalculadas (AD-038).
        """
        from accounts.saldo import recalcular, travar
        from .serializers import TIPO_NAO_ALTERAVEL

        dados = dict(dados)
        tipo = dados.pop('type', perna.type)
        if tipo != perna.type:
            raise ValidationError({'type': [TIPO_NAO_ALTERAVEL]})

        parceira = Transaction.objects.select_for_update().filter(
            transfer_id=perna.transfer_id, user_id=user.pk,
        ).exclude(pk=perna.pk).first()
        contas_antigas = [perna.account_id, parceira.account_id if parceira else None]

        conta_da_outra = dados.pop('target_account_id', None)
        conta = dados.get('account', perna.account)
        if conta is None:
            raise ValidationError({'account': [CONTA_NAO_ENCONTRADA]})
        if parceira is not None:
            conta_da_outra = conta_da_outra or parceira.account
            if conta_da_outra is not None and conta_da_outra.pk == conta.pk:
                raise ValidationError({'detail': MESMA_CONTA})

        # As contas antigas e as novas, em ordem de id, antes da meta ligada
        # à transferência, que os signals travam depois (AD-045)
        travar(*contas_antigas, conta.pk, conta_da_outra.pk if conta_da_outra is not None else None)

        for campo, valor in dados.items():
            setattr(perna, campo, valor)
        perna.save()

        if parceira is not None:
            for campo in ('amount', 'date', 'status'):
                if campo in dados:
                    setattr(parceira, campo, dados[campo])
            parceira.account = conta_da_outra
            parceira.save()

        recalcular(*contas_antigas, perna.account_id, parceira.account_id if parceira else None)
        return perna

    @staticmethod
    @transaction.atomic
    def create_credit_card_expense(
        user, card, amount, date, description, category, tags=None, installments=1, principal=None,
    ):
        """
        Cria despesa de Cartão de Crédito.
        Suporta parcelamento (Installments). Com `principal`, a compra nasce
        como gasto relacionado, ligada pela raiz no mesmo `atomic`; a recusa
        do vínculo desfaz a compra (VINCULO-01, VINCULO-12, VINCULO-18).
        """
        if installments < 1:
            raise ValidationError("Número de parcelas deve ser pelo menos 1.")
        # A compra fica na conta de pagamento do cartão; conta excluída não
        # recebe movimentação nova (SALDO-35, AD-003)
        if card.account_id is not None and not Account.objects.filter(
            pk=card.account_id, is_active=True,
        ).exists():
            raise ValidationError({'detail': CONTA_NAO_ENCONTRADA})

        # Uma parcela por fatura não paga, a partir da fatura da data da
        # compra (FATURA-12, FATURA-15); a diferença do arredondamento fica na
        # primeira (FATURA-13). Cada parcela guarda a data real da compra, e o
        # `date` é o vencimento da fatura, gravado junto com ela como no
        # `colocar` (FATURA-16, AD-039).
        faturas = alocar_parcelas(card, date, installments)
        valores = dividir_valor(amount, installments)
        parcelado = installments > 1

        transactions = []
        parent_txn = None
        for i, (fatura, val) in enumerate(zip(faturas, valores)):
            desc = f"{description} ({i+1}/{installments})" if parcelado else description
            t = Transaction.objects.create(
                user=user,
                type='CREDIT_CARD',
                status='PENDING', # Pendente até o pagamento da fatura
                account=card.account, # Conta de pagamento do cartão
                credit_card=card,
                invoice=fatura,
                date=fatura.due_date,
                amount=val,
                purchase_date=date,
                description=desc,
                category=category,
                is_installment=parcelado,
                installment_number=(i + 1) if parcelado else None,
                installment_total=installments if parcelado else None,
                parent_transaction=parent_txn,
            )

            if tags:
                t.tags.set(tags)
            if i == 0 and parcelado:
                parent_txn = t
            transactions.append(t)

        if principal is not None:
            from .vinculos import vincular
            vincular(transactions[0], principal)
            transactions[0].refresh_from_db(fields=['principal'])

        return transactions

    @staticmethod
    def _get_or_create_invoice(card, month, year):
        """
        A fatura do cartão que vence em `month`/`year`, pela regra única de
        `accounts/faturas.py` (FATURA-01 a FATURA-04, FATURA-07).
        """
        return obter_fatura(card, month, year)

    MAX_BULK_ITEMS = 100

    @staticmethod
    @transaction.atomic
    def bulk_create(user, items, import_batch=None):
        """
        Cria até 100 lançamentos (EXPENSE, INCOME e CREDIT_CARD_EXPENSE) em uma
        única transação atômica, validando contas, cartões e categorias em bloco
        (`pk__in`) e recalculando saldos e faturas 1 vez por destino afetado.
        """
        if not items:
            raise ValidationError({'detail': 'Envie pelo menos um lançamento.'})
        if len(items) > TransactionService.MAX_BULK_ITEMS:
            raise ValidationError({
                'detail': f'O limite por envio é de {TransactionService.MAX_BULK_ITEMS} lançamentos.'
            })

        exigir_adequacao(user)
        conferir_limite(user, 'limite_transacoes_dia', quantidade=len(items))

        usa_cartao = any(item.get('type') == 'CREDIT_CARD_EXPENSE' for item in items)
        if usa_cartao:
            exigir_recurso(user, 'cartoes')

        max_parcelas_lote = max(
            (int(item.get('installments') or 1) for item in items if item.get('type') == 'CREDIT_CARD_EXPENSE'),
            default=1,
        )
        if max_parcelas_lote > 1:
            exigir_recurso(user, 'compras_parceladas')
            limite_p = acesso(user).limite('limite_parcelas')
            if limite_p is not None and max_parcelas_lote > limite_p:
                raise LimiteDoPlano('limite_parcelas', limite_p)

        account_ids = {str(item['account']) for item in items if item.get('account')}
        card_ids = {str(item['credit_card']) for item in items if item.get('credit_card')}
        category_ids = {str(item['category']) for item in items if item.get('category')}

        contas_map = {
            str(a.pk): a
            for a in Account.objects.filter(user=user, is_active=True, pk__in=account_ids)
        }
        cartoes_map = {
            str(c.pk): c
            for c in CreditCard.objects.select_related('account').filter(
                user=user, is_active=True, pk__in=card_ids
            )
        }
        categorias_map = {
            str(c.pk): c
            for c in Category.objects.filter(user=user, is_active=True, pk__in=category_ids)
        }

        item_errors = {}
        itens_validados = []

        for idx, item in enumerate(items):
            tipo = item.get('type')
            descricao = (item.get('description') or '').strip()
            valor = item.get('amount')
            data_item = item.get('date')
            cat_id = str(item.get('category')) if item.get('category') else None

            if tipo not in ('EXPENSE', 'INCOME', 'CREDIT_CARD_EXPENSE'):
                item_errors[str(idx)] = 'Tipo de lançamento inválido.'
                continue
            if len(descricao) < 3:
                item_errors[str(idx)] = 'A descrição deve ter pelo menos 3 caracteres.'
                continue
            if valor is None or valor <= Decimal('0'):
                item_errors[str(idx)] = 'O valor deve ser maior que zero.'
                continue
            if not isinstance(data_item, date):
                item_errors[str(idx)] = 'Informe uma data válida.'
                continue

            categoria = categorias_map.get(cat_id) if cat_id else None
            if categoria is None:
                item_errors[str(idx)] = 'Categoria não encontrada.'
                continue
            tipo_cat_esperado = 'INCOME' if tipo == 'INCOME' else 'EXPENSE'
            if categoria.type != tipo_cat_esperado:
                item_errors[str(idx)] = 'A categoria não corresponde ao tipo do lançamento.'
                continue

            if tipo == 'CREDIT_CARD_EXPENSE':
                card_id = str(item.get('credit_card')) if item.get('credit_card') else None
                cartao = cartoes_map.get(card_id) if card_id else None
                if cartao is None:
                    item_errors[str(idx)] = 'Cartão não encontrado.'
                    continue
                if cartao.account_id is not None and not cartao.account.is_active:
                    item_errors[str(idx)] = CONTA_NAO_ENCONTRADA
                    continue
                parcelas = int(item.get('installments') or 1)
                if parcelas < 1 or parcelas > 99:
                    item_errors[str(idx)] = 'O número de parcelas deve ficar entre 1 e 99.'
                    continue
                itens_validados.append({
                    'tipo': tipo,
                    'descricao': descricao,
                    'valor': valor,
                    'data': data_item,
                    'categoria': categoria,
                    'cartao': cartao,
                    'parcelas': parcelas,
                })
            else:
                acc_id = str(item.get('account')) if item.get('account') else None
                conta = contas_map.get(acc_id) if acc_id else None
                if conta is None:
                    item_errors[str(idx)] = CONTA_NAO_ENCONTRADA
                    continue
                itens_validados.append({
                    'tipo': tipo,
                    'descricao': descricao,
                    'valor': valor,
                    'data': data_item,
                    'categoria': categoria,
                    'conta': conta,
                })

        if item_errors:
            raise ValidationError({
                'detail': 'Revise os lançamentos marcados com erro antes de salvar.',
                'item_errors': item_errors,
            })

        principais = []
        filhas = []
        contas_afetadas = set()
        faturas_afetadas = set()

        for dado in itens_validados:
            if dado['tipo'] == 'CREDIT_CARD_EXPENSE':
                cartao = dado['cartao']
                parcelas = dado['parcelas']
                faturas = alocar_parcelas(cartao, dado['data'], parcelas)
                valores = dividir_valor(dado['valor'], parcelas)
                parcelado = parcelas > 1
                raiz = None

                for i, (fatura, val) in enumerate(zip(faturas, valores)):
                    num_parcela = (i + 1) if parcelado else None
                    desc = f"{dado['descricao']} ({i + 1}/{parcelas})" if parcelado else dado['descricao']
                    tx = Transaction(
                        user=user,
                        type='CREDIT_CARD',
                        status='PENDING',
                        account=cartao.account,
                        credit_card=cartao,
                        invoice=fatura,
                        date=fatura.due_date,
                        purchase_date=dado['data'],
                        amount=val,
                        description=desc,
                        category=dado['categoria'],
                        is_installment=parcelado,
                        installment_number=num_parcela,
                        installment_total=parcelas if parcelado else None,
                        parent_transaction=raiz,
                        import_batch=import_batch,
                        report_date=data_no_relatorio('CREDIT_CARD', fatura.due_date, dado['data'], num_parcela),
                    )
                    if i == 0:
                        raiz = tx
                        principais.append(tx)
                    else:
                        filhas.append(tx)
                    faturas_afetadas.add(fatura.pk)

                if cartao.account_id:
                    contas_afetadas.add(cartao.account_id)
            else:
                conta = dado['conta']
                tx = Transaction(
                    user=user,
                    type=dado['tipo'],
                    status='COMPLETED',
                    account=conta,
                    amount=dado['valor'],
                    date=dado['data'],
                    description=dado['descricao'],
                    category=dado['categoria'],
                    import_batch=import_batch,
                    report_date=data_no_relatorio(dado['tipo'], dado['data'], None, None),
                )
                principais.append(tx)
                contas_afetadas.add(conta.pk)

        if principais:
            Transaction.objects.bulk_create(principais)
        if filhas:
            Transaction.objects.bulk_create(filhas)

        if contas_afetadas:
            recalcular(*contas_afetadas)
        if faturas_afetadas:
            recalcular_totais(*faturas_afetadas)

        return {
            'created_count': len(itens_validados),
            'transactions_count': len(principais) + len(filhas),
        }

class CategoryService:
    @staticmethod
    def clone_templates_to_user(user):
        """
        Copia todas as categorias marcadas como (is_template=True, parent=None) para o novo usuário.
        Também copia suas subcategorias recursivamente (suportando 1 nível).
        """
        templates = Category.objects.filter(is_template=True, parent__isnull=True)
        
        for template in templates:
            # Copiar Raiz
            new_cat = Category.objects.create(
                user=user,
                name=template.name,
                type=template.type,
                icon=template.icon,
                color=template.color,
                is_template=False, # Agora é instância real do user
                parent=None
            )
            
            # Copiar Subcategorias (Nível 1)
            sub_templates = template.subcategories.all()
            for sub in sub_templates:
                Category.objects.create(
                    user=user,
                    name=sub.name,
                    type=sub.type,
                    icon=sub.icon,
                    color=sub.color,
                    is_template=False,
                    parent=new_cat # Vincula à nova raiz do usuário
                )
