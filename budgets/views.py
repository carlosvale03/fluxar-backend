from decimal import Decimal, ROUND_HALF_UP
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from django.db import IntegrityError, transaction
from django.db.models import F, Sum
from django.db.models.functions import Coalesce
from .models import Budget
from .serializers import BudgetSerializer
from transactions.models import Category
from core.datas import hoje
from core.filtros import PAGINACAO, ParametrosConhecidosMixin
from core.mixins import UserQuerySetMixin
from core.pagination import PaginacaoOpcional
from core.travas import RecursoLiberado
from core.valores import dinheiro, ler_valor
from reports import regras

class BudgetViewSet(ParametrosConhecidosMixin, UserQuerySetMixin, viewsets.ModelViewSet):
    queryset = Budget.objects.all()
    serializer_class = BudgetSerializer
    # Todas as rotas, inclusive a importação de outro mês (PERM-15)
    permission_classes = [permissions.IsAuthenticated, RecursoLiberado('orcamentos')]
    pagination_class = PaginacaoOpcional
    # Parâmetros conhecidos da lista (CONTRATO-14)
    parametros_permitidos = PAGINACAO | frozenset({
        'month', 'year', 'category', 'start_month', 'start_year', 'end_month', 'end_year',
    })
    parametros_por_acao = {
        'suggestions': frozenset({'month', 'year'}),
    }

    def get_queryset(self):
        # Mixin já filtra por user. 
        # Precisamos filtrar os parametros adicionais sobre o resultado do mixin.
        qs = super().get_queryset()
        
        month = self.request.query_params.get('month')
        year = self.request.query_params.get('year')
        category = self.request.query_params.get('category')
        
        start_month = self.request.query_params.get('start_month')
        start_year = self.request.query_params.get('start_year')
        end_month = self.request.query_params.get('end_month')
        end_year = self.request.query_params.get('end_year')

        if start_month and start_year and end_month and end_year:
            try:
                start_val = int(start_year) * 12 + int(start_month)
                end_val = int(end_year) * 12 + int(end_month)
                # Annotate and filter by period value (year*12 + month)
                qs = qs.annotate(p_val=F('year') * 12 + F('month')).filter(p_val__gte=start_val, p_val__lte=end_val)
            except ValueError:
                pass
        elif month: 
            qs = qs.filter(month=month)
            if year: qs = qs.filter(year=year)
        elif year: 
            qs = qs.filter(year=year)
        
        if category: qs = qs.filter(category_id=category)
        
        return qs.order_by('year', 'month', 'category__name')


    @action(detail=False, methods=['post'])
    def bulk_import(self, request):
        """
        Importa orçamentos selecionados para o mês/ano especificado.
        Esperado no body: { "source_ids": ["uuid", ...], "month": 2, "year": 2026 }
        """
        source_ids = request.data.get('source_ids', [])
        month = request.data.get('month')
        year = request.data.get('year')

        # Erros no formato do DRF, em português (CONTRATO-29)
        if not source_ids or not month or not year:
            raise ValidationError({'detail': 'Parâmetros source_ids, month e year são obrigatórios.'})

        try:
            month = int(month)
            year = int(year)
        except (TypeError, ValueError):
            raise ValidationError({'detail': 'Mês e ano devem ser números inteiros.'})

        # Buscar orçamentos de origem
        source_budgets = Budget.objects.filter(
            user=request.user,
            id__in=source_ids
        )

        if not source_budgets.exists():
            raise NotFound('Nenhum orçamento de origem encontrado.')

        # Identificar quais categorias já têm orçamento no mês atual para evitar duplicatas
        existing_categories = Budget.objects.filter(
            user=request.user,
            month=month,
            year=year
        ).values_list('category_id', flat=True)

        new_budgets = []
        skipped_count = 0
        for budget in source_budgets:
            # Categoria de outro usuário ou categoria-modelo não é copiada (ISOL-01)
            if budget.category.user_id != request.user.id:
                skipped_count += 1
            elif budget.category_id not in existing_categories:
                new_budgets.append(
                    Budget(
                        user=request.user,
                        category=budget.category,
                        month=month,
                        year=year,
                        amount_limit=budget.amount_limit
                    )
                )
            else:
                skipped_count += 1

        if not new_budgets:
            return Response(
                {"message": "Todos os orçamentos selecionados já existem no mês de destino.", "skipped": skipped_count},
                status=status.HTTP_200_OK
            )

        try:
            Budget.objects.bulk_create(new_budgets)
            return Response(
                {
                    "message": f"{len(new_budgets)} orçamentos importados com sucesso!", 
                    "imported_count": len(new_budgets),
                    "skipped_count": skipped_count
                },
                status=status.HTTP_201_CREATED
            )
        except IntegrityError:
            raise ValidationError({'detail': 'Erro de integridade ao criar orçamentos. Verifique se já existem orçamentos para estas categorias.'})

    @action(detail=False, methods=['get'])
    def suggestions(self, request):
        """
        Lista categorias de despesa ativas do usuário com o limite atual do mês
        (se houver) e a média gasta nos últimos 3 meses anteriores.
        """
        data_hoje = hoje()
        try:
            month = int(request.query_params.get('month') or data_hoje.month)
            year = int(request.query_params.get('year') or data_hoje.year)
        except (TypeError, ValueError):
            raise ValidationError({'detail': 'Mês e ano devem ser números inteiros.'})
        if not 1 <= month <= 12:
            raise ValidationError({'detail': 'Mês inválido.'})

        m1, y1 = regras.mes_anterior(month, year)
        m2, y2 = regras.mes_anterior(m1, y1)
        m3, y3 = regras.mes_anterior(m2, y2)
        inicio_3m, _ = regras.limites_do_mes(y3, m3)
        _, fim_3m = regras.limites_do_mes(y1, m1)

        gastos_qs = (
            regras.despesas(request.user.pk, inicio_3m, fim_3m)
            .values('category_id', 'category__parent_id')
            .annotate(total=Coalesce(Sum('amount'), Decimal('0.00')))
        )
        gasto_direto = {}
        gasto_por_pai = {}
        for row in gastos_qs:
            cat_id = row['category_id']
            pai_id = row['category__parent_id']
            tot = row['total'] or Decimal('0.00')
            if cat_id:
                gasto_direto[cat_id] = gasto_direto.get(cat_id, Decimal('0.00')) + tot
            if pai_id:
                gasto_por_pai[pai_id] = gasto_por_pai.get(pai_id, Decimal('0.00')) + tot

        existentes = {
            b.category_id: b
            for b in Budget.objects.filter(user=request.user, month=month, year=year)
        }
        categorias = list(
            Category.objects.filter(user=request.user, type='EXPENSE', is_active=True)
            .select_related('parent')
            .order_by('parent__name', 'name')
        )

        resultado = []
        for cat in categorias:
            total_3m = gasto_direto.get(cat.pk, Decimal('0.00'))
            if cat.parent_id is None:
                total_3m += gasto_por_pai.get(cat.pk, Decimal('0.00'))
            media_3m = (total_3m / Decimal('3')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            orc = existentes.get(cat.pk)
            resultado.append({
                'category_id': str(cat.pk),
                'category_name': cat.name,
                'parent_name': cat.parent.name if cat.parent_id else None,
                'color': cat.color,
                'icon': cat.icon,
                'current_budget_id': str(orc.pk) if orc else None,
                'current_limit': dinheiro(orc.amount_limit) if orc else None,
                'avg_3m': dinheiro(media_3m),
            })

        return Response({'month': month, 'year': year, 'items': resultado})

    @action(detail=False, methods=['post'], url_path='bulk-upsert')
    def bulk_upsert(self, request):
        """
        Cria ou atualiza até 100 rotas de um mesmo mês em uma única transação atômica.
        """
        try:
            month = int(request.data.get('month'))
            year = int(request.data.get('year'))
        except (TypeError, ValueError):
            raise ValidationError({'detail': 'Informe mês e ano válidos.'})
        if not 1 <= month <= 12:
            raise ValidationError({'detail': 'Mês inválido.'})

        items = request.data.get('items')
        if not isinstance(items, list) or not items:
            raise ValidationError({'detail': 'Envie pelo menos uma rota para salvar.'})
        if len(items) > 100:
            raise ValidationError({'detail': 'O limite por envio é de 100 rotas.'})

        cat_ids = []
        parsed_items = []
        vistos = set()
        for item in items:
            if not isinstance(item, dict):
                raise ValidationError({'detail': 'Formato inválido na lista de rotas.'})
            cat_id = str(item.get('category_id') or '').strip()
            if not cat_id:
                raise ValidationError({'detail': 'Selecione a categoria de cada rota.'})
            if cat_id in vistos:
                raise ValidationError({'detail': 'Há categorias repetidas na lista de rotas.'})
            vistos.add(cat_id)
            limite = ler_valor(item.get('amount_limit'))
            cat_ids.append(cat_id)
            parsed_items.append((cat_id, limite))

        with transaction.atomic():
            try:
                cats_map = {
                    str(c.pk): c
                    for c in Category.objects.filter(
                        user=request.user, type='EXPENSE', is_active=True, pk__in=cat_ids
                    )
                }
            except (ValueError, TypeError):
                raise ValidationError({'detail': 'Categoria não encontrada.'})

            if len(cats_map) != len(cat_ids):
                raise ValidationError({'detail': 'Uma ou mais categorias não pertencem a este usuário ou não são de despesa.'})

            created_count = 0
            updated_count = 0
            for cat_id, limite in parsed_items:
                _, created = Budget.objects.update_or_create(
                    user=request.user,
                    category=cats_map[cat_id],
                    month=month,
                    year=year,
                    defaults={'amount_limit': limite},
                )
                if created:
                    created_count += 1
                else:
                    updated_count += 1

        return Response(
            {'created_count': created_count, 'updated_count': updated_count},
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['post'])
    def reallocate(self, request):
        """
        Transfere parte do limite de uma rota com folga (`source_budget_id`)
        para outra rota do mesmo mês (`target_budget_id`).
        """
        src_id = str(request.data.get('source_budget_id') or '').strip()
        tgt_id = str(request.data.get('target_budget_id') or '').strip()
        if not src_id or not tgt_id:
            raise ValidationError({'detail': 'Informe a rota de origem e a rota de destino.'})
        if src_id == tgt_id:
            raise ValidationError({'detail': 'Escolha uma rota de origem diferente da rota de destino.'})

        valor = ler_valor(request.data.get('amount'))

        with transaction.atomic():
            try:
                encontrados = list(
                    Budget.objects.select_for_update()
                    .filter(user=request.user, pk__in=[src_id, tgt_id])
                    .order_by('pk')
                )
            except (ValueError, TypeError):
                raise NotFound('Rota não encontrada.')

            mapa = {str(b.pk): b for b in encontrados}
            origem = mapa.get(src_id)
            destino = mapa.get(tgt_id)
            if origem is None or destino is None:
                raise NotFound('Rota não encontrada.')
            if (origem.month, origem.year) != (destino.month, destino.year):
                raise ValidationError({'detail': 'As duas rotas precisam pertencer ao mesmo mês.'})
            if origem.amount_limit < valor:
                raise ValidationError({'amount': ['O valor excede o limite disponível na rota de origem.']})

            origem.amount_limit -= valor
            destino.amount_limit += valor
            origem.save(update_fields=['amount_limit', 'updated_at'])
            destino.save(update_fields=['amount_limit', 'updated_at'])

        return Response(
            {
                'source_limit': dinheiro(origem.amount_limit),
                'target_limit': dinheiro(destino.amount_limit),
            },
            status=status.HTTP_200_OK,
        )


