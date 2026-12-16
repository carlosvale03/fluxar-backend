from django.urls import path
from .views import (
    ImportOFXView, ImportSpreadsheetView, ImportSpreadsheetPreflightView,
    ImportacaoAnaliseView, ImportacaoView,
    ImportBatchesListView, ImportBatchUndoView,
    ExportTransactionsPDFView, ExportTransactionsXLSView
)

urlpatterns = [
    path('import/', ImportacaoView.as_view(), name='import'),
    path('import/analise/', ImportacaoAnaliseView.as_view(), name='import_analise'),
    path('import/batches/', ImportBatchesListView.as_view(), name='import_batches'),
    path('import/batches/<uuid:batch_id>/undo/', ImportBatchUndoView.as_view(), name='import_batch_undo'),
    path('import/ofx/', ImportOFXView.as_view(), name='import_ofx'),
    path('import/spreadsheet/', ImportSpreadsheetView.as_view(), name='import_spreadsheet'),
    path('import/spreadsheet/preflight/', ImportSpreadsheetPreflightView.as_view(), name='import_preflight'),
    path('export/transactions/pdf/', ExportTransactionsPDFView.as_view(), name='export_pdf'),
    path('export/transactions/xls/', ExportTransactionsXLSView.as_view(), name='export_xls'),
]
