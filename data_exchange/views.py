import json
from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse
from rest_framework import views, status, permissions, parsers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from accounts.models import Account
from transactions.classes import mapa_de_classes
from transactions.filtros import filtrar_transacoes
from transactions.models import Transaction
from .importacao import completa
from .importacao.desfazer import desfazer_importacao
from .importacao.gravacao import Gravacao
from .importacao.interpretacao import Interpretador, interpretar_ofx
from .importacao.leitura import contas_da_planilha, ler_ofx, ler_planilha
from .models import RegistroDeImportacao
from .serializers import ler_plano
from .services import ExportService
from core.fields import get_owned_or_400, CONTA_NAO_ENCONTRADA
from core.filtros import PAGINACAO, ParametrosConhecidosMixin
from core.pagination import PaginacaoPadrao
from core.throttles import ExportacaoThrottle, ImportacaoAnaliseThrottle, ImportacaoGravacaoThrottle
from core.travas import RecursoLiberado, acesso, conferir_limite, exigir_adequacao

# Erros no formato do DRF, em português e sem o texto da exceção (CONTRATO-29)
ARQUIVO_NAO_ENVIADO = 'Arquivo não enviado.'


class ImportOFXView(views.APIView):
    permission_classes = [permissions.IsAuthenticated, RecursoLiberado('importacao_ofx')]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser]
    throttle_classes = (ImportacaoGravacaoThrottle,)

    def post(self, request):
        exigir_adequacao(request.user)
        file_obj = request.FILES.get('file')
        account_id = request.data.get('account_id')

        if not file_obj:
            raise ValidationError({'file': [ARQUIVO_NAO_ENVIADO]})

        account = get_owned_or_400(
            Account.objects.all(), request.user, account_id, 'account_id', CONTA_NAO_ENCONTRADA,
        )

        # Sempre 200 com o resumo quando o arquivo é aceito, inclusive com zero
        # gravadas (IMPORT-29, IMPORT-31)
        resultados = [interpretar_ofx(tx, account) for tx in ler_ofx(file_obj)]
        with transaction.atomic():
            resumo = Gravacao(request.user).importar(resultados)
            RegistroDeImportacao.objects.create(
                user=request.user,
                tipo='OFX',
                batch_id=resumo['batch_id'],
                nome_arquivo=(file_obj.name or '')[:255],
                total_importado=resumo['imported'],
            )
        return Response(resumo, status=status.HTTP_200_OK)


class ImportSpreadsheetPreflightView(views.APIView):
    permission_classes = [permissions.IsAuthenticated, RecursoLiberado('importacao_planilha')]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser]
    throttle_classes = (ImportacaoAnaliseThrottle,)

    def post(self, request):
        file_obj = request.FILES.get('file')
        import_type = request.data.get('import_type', 'INCOME_EXPENSE')
        mapping_raw = request.data.get('mapping')

        try:
            mapping = json.loads(mapping_raw) if mapping_raw else {}
        except (TypeError, ValueError):
            raise ValidationError({'mapping': ['Mapeamento inválido: JSON malformado.']}) from None
        if not isinstance(mapping, dict):
            raise ValidationError({'mapping': ['Mapeamento inválido.']})

        if not file_obj:
            raise ValidationError({'file': [ARQUIVO_NAO_ENVIADO]})

        # Mesmos formatos e limites da importação (IMPORT-02, IMPORT-04 a IMPORT-06)
        linhas = ler_planilha(file_obj, mapping, import_type)
        return Response({'accounts': contas_da_planilha(linhas, mapping, import_type)}, status=200)


class ImportSpreadsheetView(views.APIView):
    permission_classes = [permissions.IsAuthenticated, RecursoLiberado('importacao_planilha')]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser]
    throttle_classes = (ImportacaoGravacaoThrottle,)

    def post(self, request):
        exigir_adequacao(request.user)
        file_obj = request.FILES.get('file')
        account_id = request.data.get('account_id')
        import_type = request.data.get('import_type', 'INCOME_EXPENSE')

        # O frontend envia mapping e account_mapping como string JSON
        mapping_raw = request.data.get('mapping')
        account_mapping_raw = request.data.get('account_mapping')

        try:
            mapping = json.loads(mapping_raw) if mapping_raw else {}
        except (TypeError, ValueError):
            raise ValidationError({'mapping': ['Mapeamento inválido: JSON malformado.']}) from None
        if not isinstance(mapping, dict):
            raise ValidationError({'mapping': ['Mapeamento inválido.']})

        try:
            account_mapping = json.loads(account_mapping_raw) if account_mapping_raw else {}
        except (TypeError, ValueError):
            raise ValidationError({'account_mapping': ['Mapeamento de contas inválido: JSON malformado.']}) from None
        if not isinstance(account_mapping, dict):
            raise ValidationError({'account_mapping': ['Mapeamento de contas inválido.']})

        if not file_obj:
            raise ValidationError({'file': [ARQUIVO_NAO_ENVIADO]})

        account = get_owned_or_400(
            Account.objects.all(), request.user, account_id, 'account_id', CONTA_NAO_ENCONTRADA,
        ) if account_id else None

        # Com `tags` travado, a coluna de tags é ignorada e a linha é gravada:
        # um recurso acessório não recusa uma linha válida (PERM-15)
        if not acesso(request.user).recurso_liberado('tags'):
            mapping.pop('tags_column', None)

        linhas = ler_planilha(file_obj, mapping, import_type)
        interpretador = Interpretador(request.user, mapping, import_type, account, account_mapping)
        resultados = [interpretador.planilha(linha) for linha in linhas]
        with transaction.atomic():
            conferir_limite(request.user, 'limite_importacoes_mes')
            resumo = Gravacao(request.user).importar(resultados)
            RegistroDeImportacao.objects.create(
                user=request.user,
                tipo='PLANILHA',
                batch_id=resumo['batch_id'],
                nome_arquivo=(file_obj.name or '')[:255],
                total_importado=resumo['imported'],
            )
        # Sempre 200 com o resumo quando o arquivo é aceito (IMPORT-29, IMPORT-31)
        return Response(resumo, status=status.HTTP_200_OK)


class ImportacaoCompletaMixin:
    """
    Base das rotas da importação completa (AD-055): o arquivo em `file` e o
    plano, opcional, como texto JSON em `plano`. Mesma trava da importação de
    planilha (IMPCOMP-50); com `tags` travado, as tags das colunas e das
    correções ficam de fora (IMPCOMP-51).
    """
    permission_classes = [permissions.IsAuthenticated, RecursoLiberado('importacao_planilha')]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser]

    def entrada(self, request):
        file_obj = request.FILES.get('file')
        if not file_obj:
            raise ValidationError({'file': [ARQUIVO_NAO_ENVIADO]})
        return file_obj, ler_plano(request), acesso(request.user).recurso_liberado('tags')


class ImportacaoAnaliseView(ImportacaoCompletaMixin, views.APIView):
    """`POST /api/import/analise/`: o plano completo, as linhas e o resumo, sem gravar nada (IMPCOMP-13)."""
    throttle_classes = (ImportacaoAnaliseThrottle,)

    def post(self, request):
        file_obj, plano, tags_liberadas = self.entrada(request)
        return Response(completa.analisar(request.user, file_obj, plano, tags_liberadas), status=status.HTTP_200_OK)


class ImportacaoView(ImportacaoCompletaMixin, views.APIView):
    """`POST /api/import/`: cria as contas do plano e grava todas as abas usadas (IMPCOMP-45)."""
    throttle_classes = (ImportacaoGravacaoThrottle,)

    def post(self, request):
        exigir_adequacao(request.user)
        file_obj, plano, tags_liberadas = self.entrada(request)
        with transaction.atomic():
            conferir_limite(request.user, 'limite_importacoes_mes')
            resumo = completa.importar(request.user, file_obj, plano, tags_liberadas)
            RegistroDeImportacao.objects.create(
                user=request.user,
                tipo='COMPLETA',
                batch_id=resumo['batch_id'],
                nome_arquivo=(file_obj.name or '')[:255],
                total_importado=resumo['imported'],
                contas_criadas=[c['id'] for c in resumo.get('accounts_created', [])],
            )
        return Response(resumo, status=status.HTTP_200_OK)


# Parâmetros conhecidos da exportação (CONTRATO-14)
PARAMETROS_DA_EXPORTACAO = frozenset({
    'accountId', 'categoryId', 'classId', 'type', 'startDate', 'endDate', 'tagIds', 'search',
    'without_tag', 'date_basis', 'status',
    # Filtros do vínculo, sem o vínculo no arquivo (VINCULO-33)
    'principalId', 'linked',
    # Valor, como na lista (VINCULO-03, AD-022)
    'amount',
})


class ExportTransactionsPDFView(ParametrosConhecidosMixin, views.APIView):
    permission_classes = [permissions.IsAuthenticated, RecursoLiberado('exportacao_pdf')]
    parametros_permitidos = PARAMETROS_DA_EXPORTACAO
    throttle_classes = (ExportacaoThrottle,)

    def get(self, request):
        # O mesmo filtro da lista de transações (CONTRATO-13)
        qs = filtrar_transacoes(
            Transaction.objects.filter(user=request.user), request.query_params, request.user,
        )
        qs = qs.select_related('account', 'category').order_by('date')

        buffer = ExportService.generate_pdf(qs, request.user)

        response = HttpResponse(buffer, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="relatorio_fluxar.pdf"'
        return response


class ExportTransactionsXLSView(ParametrosConhecidosMixin, views.APIView):
    permission_classes = [permissions.IsAuthenticated, RecursoLiberado('exportacao_xlsx')]
    parametros_permitidos = PARAMETROS_DA_EXPORTACAO
    throttle_classes = (ExportacaoThrottle,)

    def get(self, request):
        # O mesmo filtro da lista de transações (CONTRATO-13)
        qs = filtrar_transacoes(
            Transaction.objects.filter(user=request.user), request.query_params, request.user,
        )
        qs = qs.select_related('account', 'category__parent').prefetch_related('tags').order_by('date')

        buffer = ExportService.generate_xls(qs, mapa_de_classes(request.user))

        response = HttpResponse(buffer, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="relatorio_fluxar.xlsx"'
        return response


class ImportBatchesListView(ParametrosConhecidosMixin, views.APIView):
    """`GET /api/import/batches/`: histórico paginado dos lotes importados pelo usuário."""
    permission_classes = [permissions.IsAuthenticated]
    parametros_permitidos = PAGINACAO

    def get(self, request):
        qs = (
            RegistroDeImportacao.objects
            .filter(user=request.user, batch_id__isnull=False)
            .order_by('-criado_em')
        )
        paginador = PaginacaoPadrao()
        pagina = paginador.paginate_queryset(qs, request, view=self)
        batch_ids = [reg.batch_id for reg in pagina]
        contagens = dict(
            Transaction.objects.filter(user=request.user, import_batch__in=batch_ids)
            .values('import_batch')
            .annotate(total=Count('pk'))
            .values_list('import_batch', 'total')
        ) if batch_ids else {}

        itens = []
        for reg in pagina:
            ativas = contagens.get(reg.batch_id, 0)
            contas_ids = reg.contas_criadas or []
            itens.append({
                'batch_id': str(reg.batch_id),
                'tipo': reg.tipo,
                'nome_arquivo': reg.nome_arquivo,
                'total_importado': reg.total_importado,
                'transacoes_atuais': ativas,
                'contas_criadas_count': len(contas_ids),
                'criado_em': reg.criado_em.isoformat(),
                'desfeita_em': reg.desfeita_em.isoformat() if reg.desfeita_em else None,
                'pode_desfazer': reg.desfeita_em is None and (ativas > 0 or bool(contas_ids)),
            })
        return paginador.get_paginated_response(itens)


class ImportBatchUndoView(views.APIView):
    """`POST /api/import/batches/<batch_id>/undo/`: desfaz um lote importado."""
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = (ImportacaoGravacaoThrottle,)

    def post(self, request, batch_id):
        resultado = desfazer_importacao(request.user, batch_id)
        return Response(resultado, status=status.HTTP_200_OK)
