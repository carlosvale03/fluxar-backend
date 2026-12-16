"""
Segurança, desempenho, histórico paginado e desfazer importações.
"""
import io
import json
import uuid
import zipfile
from datetime import date
from decimal import Decimal

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook
from rest_framework import status

from accounts.models import Account, CreditCard, CreditCardInvoice
from accounts.saldo import calcular
from core import travas
from data_exchange.models import RegistroDeImportacao
from tests.isolamento.test_exportacao_nomes import texto_do_pdf
from tests.permissoes.base import criar_usuario, liberacao_de_testes
from tests.permissoes.test_revisao_planos_precos_winback import aplicar_matriz_revisada
from transactions.models import Category, Transaction

from .base import (
    MAPEAMENTO, URL_OFX, URL_PLANILHA, URL_PREFLIGHT,
    ImportacaoTestCase, arquivo_csv, arquivo_ofx, transacao_ofx,
)

URL_ANALISE = '/api/import/analise/'
URL_IMPORTACAO = '/api/import/'
URL_BATCHES = '/api/import/batches/'
URL_XLS = '/api/export/transactions/xls/'
URL_PDF = '/api/export/transactions/pdf/'
URL_BULK_CREATE = '/api/transactions/bulk-create/'


def _zip_em_memoria(arquivos):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for nome, conteudo in arquivos.items():
            zf.writestr(nome, conteudo)
    return buf.getvalue()


class SegurancaEDesempenhoImportacaoTests(ImportacaoTestCase):

    def setUp(self):
        super().setUp()
        cache.clear()
        liberacao_de_testes(True)
        self.addCleanup(liberacao_de_testes, True)

    def test_recusa_zip_bomb_xxe_path_traversal_e_csv_com_byte_nulo(self):
        # Zip bomb: ~51 MB descomprimidos em poucas dezenas de KB comprimidos
        zip_bomb = SimpleUploadedFile(
            'bomba.xlsx',
            _zip_em_memoria({'xl/worksheets/sheet1.xml': b'A' * (51 * 1024 * 1024)}),
        )
        self.assertLess(zip_bomb.size, 5 * 1024 * 1024)
        self.assert_recusado(
            self.client.post(URL_ANALISE, {'file': zip_bomb}, format='multipart'),
            'Não foi possível ler o arquivo.',
        )
        self.assert_recusado(self.preflight(zip_bomb), 'Não foi possível ler o arquivo.')

        # Path traversal no ZIP
        traversal = SimpleUploadedFile(
            'traversal.xlsx',
            _zip_em_memoria({'../evil.xml': b'<x/>'}),
        )
        self.assert_recusado(self.preflight(traversal), 'Não foi possível ler o arquivo.')

        # XML com DOCTYPE/ENTITY dentro do XLSX
        xxe_xlsx = SimpleUploadedFile(
            'xxe.xlsx',
            _zip_em_memoria({
                '[Content_Types].xml': b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY x SYSTEM "file:///etc/passwd">]><Types/>',
            }),
        )
        self.assert_recusado(self.preflight(xxe_xlsx), 'Não foi possível ler o arquivo.')

        # OFX com ENTITY/DOCTYPE
        xxe_ofx = SimpleUploadedFile(
            'xxe.ofx',
            b'OFXHEADER:100\n<!DOCTYPE foo [<!ENTITY x SYSTEM "file:///etc/passwd">]>\n<OFX></OFX>',
        )
        r_ofx = self.client.post(
            URL_OFX, {'file': xxe_ofx, 'account_id': str(self.a.conta.pk)}, format='multipart',
        )
        self.assert_recusado(r_ofx, 'Não foi possível ler o arquivo.')

        # CSV com byte nulo
        csv_nulo = SimpleUploadedFile('nulo.csv', b'Data;Descri\xe7\xe3o;Valor\n10/09/2026;Pad\x00aria;-10,00\n')
        self.assert_recusado(self.preflight(csv_nulo), 'Não foi possível ler o arquivo.')

    def test_exportacao_xlsx_neutraliza_formula_injection_preservando_valor(self):
        cat_formula = Category.objects.create(user=self.a.usuario, name='=HYPERLINK("http://x")', type='EXPENSE')
        Transaction.objects.create(
            user=self.a.usuario, type='EXPENSE', status='COMPLETED',
            description='=SUM(A1:A10)', amount=Decimal('15.50'),
            date=date(2026, 9, 10), account=self.a.conta, category=cat_formula,
        )
        Transaction.objects.create(
            user=self.a.usuario, type='EXPENSE', status='COMPLETED',
            description='@cmd|calc', amount=Decimal('20.00'),
            date=date(2026, 9, 11), account=self.a.conta, category=self.a.despesa,
        )

        resp = self.client.get(URL_XLS)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

        wb = load_workbook(io.BytesIO(resp.content))
        ws = wb.active
        linhas = list(ws.iter_rows(values_only=True))
        cabecalho = list(linhas[0])
        col_desc = cabecalho.index('Descrição')
        col_cat = cabecalho.index('Categoria')
        col_val = cabecalho.index('Valor')

        descricoes = {linha[col_desc] for linha in linhas[1:]}
        categorias = {linha[col_cat] for linha in linhas[1:]}
        valores = {linha[col_val] for linha in linhas[1:]}

        self.assertIn("'=SUM(A1:A10)", descricoes)
        self.assertIn("'@cmd|calc", descricoes)
        self.assertIn("'=HYPERLINK(\"http://x\")", categorias)
        self.assertIn('- 15.50', valores)

    def test_exportacao_pdf_nao_tem_n_plus_1_e_usa_marca_azimute(self):
        for i in range(2):
            Transaction.objects.create(
                user=self.a.usuario, type='EXPENSE', status='COMPLETED',
                description=f'Gasto A {i}', amount=Decimal('10.00'),
                date=date(2026, 9, i + 1), account=self.a.conta, category=self.a.despesa,
            )
        # Aquece cache de travas
        self.client.get(URL_PDF)
        with CaptureQueriesContext(connection) as ctx_2:
            r2 = self.client.get(URL_PDF)
        self.assertEqual(r2.status_code, 200)
        self.assertIn('Azimute', texto_do_pdf(r2.content))

        for i in range(2, 20):
            Transaction.objects.create(
                user=self.a.usuario, type='EXPENSE', status='COMPLETED',
                description=f'Gasto B {i}', amount=Decimal('10.00'),
                date=date(2026, 9, i + 1), account=self.a.conta, category=self.a.despesa,
            )
        with CaptureQueriesContext(connection) as ctx_20:
            r20 = self.client.get(URL_PDF)
        self.assertEqual(r20.status_code, 200)
        self.assertEqual(len(ctx_20), len(ctx_2))


class HistoricoEDesfazerImportacaoTests(ImportacaoTestCase):

    def setUp(self):
        super().setUp()
        cache.clear()
        liberacao_de_testes(True)
        self.addCleanup(liberacao_de_testes, True)

    def _desfazer_url(self, batch_id):
        return f'{URL_BATCHES}{batch_id}/undo/'

    def test_historico_paginado_e_isolamento_entre_usuarios(self):
        # OFX para usuário A
        r_ofx = self.client.post(URL_OFX, {
            'file': arquivo_ofx(transacao_ofx('F1', '20260910', '-25.00', memo='Padaria'), nome='nubank.ofx'),
            'account_id': str(self.a.conta.pk),
        }, format='multipart')
        self.assertEqual(r_ofx.status_code, 200, r_ofx.data)
        lote_ofx = r_ofx.data['batch_id']

        # Extrato colado (PASTE) para usuário A
        r_paste = self.client.post(URL_BULK_CREATE, {
            'source': 'PASTE',
            'items': [{
                'type': 'EXPENSE',
                'description': 'Uber Trip',
                'amount': '30.00',
                'date': '2026-09-12',
                'category': str(self.a.despesa.pk),
                'account': str(self.a.conta.pk),
            }],
        }, format='json')
        self.assertEqual(r_paste.status_code, 201, r_paste.data)
        lote_paste = r_paste.data['batch_id']

        # Usuário B importa outro OFX
        self.client.force_authenticate(user=self.b.usuario)
        r_b = self.client.post(URL_OFX, {
            'file': arquivo_ofx(transacao_ofx('FB1', '20260910', '-99.00', memo='Outro'), nome='b.ofx'),
            'account_id': str(self.b.conta.pk),
        }, format='multipart')
        self.assertEqual(r_b.status_code, 200)
        lote_b = r_b.data['batch_id']

        # B tentando desfazer lote de A recebe 404
        self.assertEqual(self.client.post(self._desfazer_url(lote_ofx)).status_code, 404)

        # Histórico de A traz apenas seus 2 lotes paginados, do mais novo para o mais antigo
        self.client.force_authenticate(user=self.a.usuario)
        resp_hist = self.client.get(URL_BATCHES)
        self.assertEqual(resp_hist.status_code, 200, resp_hist.data)
        self.assertEqual(resp_hist.data['count'], 2)
        self.assertEqual([item['batch_id'] for item in resp_hist.data['results']], [lote_paste, lote_ofx])
        self.assertNotIn(lote_b, [item['batch_id'] for item in resp_hist.data['results']])
        self.assertEqual(resp_hist.data['results'][0]['tipo'], 'TEXTO')
        self.assertEqual(resp_hist.data['results'][0]['transacoes_atuais'], 1)
        self.assertTrue(resp_hist.data['results'][0]['pode_desfazer'])

        # Desfazer TEXTO (colado) remove a transação e restaura o saldo
        r_undo_paste = self.client.post(self._desfazer_url(lote_paste))
        self.assertEqual(r_undo_paste.status_code, 200, r_undo_paste.data)
        self.assertEqual(r_undo_paste.data['deleted_transactions'], 1)
        self.assertFalse(Transaction.objects.filter(import_batch=lote_paste).exists())

        # Desfazer pela segunda vez recebe 400
        self.assertEqual(self.client.post(self._desfazer_url(lote_paste)).status_code, 400)

        # Desfazer OFX remove a transação e deixa saldo em 1000.00
        r_undo_ofx = self.client.post(self._desfazer_url(lote_ofx))
        self.assertEqual(r_undo_ofx.status_code, 200)
        conta_a = Account.objects.get(pk=self.a.conta.pk)
        self.assertEqual(conta_a.balance, Decimal('1000.00'))

    def test_desfazer_importacao_completa_apaga_so_contas_criadas_sem_uso_manual(self):
        csv = arquivo_csv([
            ['Data', 'Descrição', 'Valor', 'Conta'],
            ['10/09/2026', 'Mercado', '-100,00', 'Corrente A'],
            ['11/09/2026', 'Padaria', '-40,00', 'Banco Novo'],
            ['12/09/2026', 'Café', '-20,00', 'Carteira Extra'],
        ], nome='lote_completo.csv')
        plano = {
            'contas': {
                'Corrente A': {'acao': 'vincular', 'id': str(self.a.conta.pk)},
                'Banco Novo': {
                    'acao': 'criar', 'nome': 'Banco Novo', 'tipo': 'CHECKING', 'saldo_atual': '500.00',
                },
                'Carteira Extra': {
                    'acao': 'criar', 'nome': 'Carteira Extra', 'tipo': 'WALLET', 'saldo_atual': '80.00',
                },
            }
        }
        resp = self.client.post(URL_IMPORTACAO, {'file': csv, 'plano': json.dumps(plano)}, format='multipart')
        self.assertEqual(resp.status_code, 200, resp.data)
        lote_id = resp.data['batch_id']
        banco_novo_id = next(c['id'] for c in resp.data['accounts_created'] if c['name'] == 'Banco Novo')
        carteira_id = next(c['id'] for c in resp.data['accounts_created'] if c['name'] == 'Carteira Extra')

        # Cria lançamento manual em Carteira Extra após a importação
        carteira = Account.objects.get(pk=carteira_id)
        Transaction.objects.create(
            user=self.a.usuario, type='INCOME', status='COMPLETED',
            description='Troco manual', amount=Decimal('15.00'),
            date=date(2026, 9, 13), account=carteira, category=self.a.receita,
        )

        # Desfaz importação
        r_undo = self.client.post(self._desfazer_url(lote_id))
        self.assertEqual(r_undo.status_code, 200, r_undo.data)
        self.assertEqual(r_undo.data['deleted_transactions'], 3)
        self.assertEqual([c['id'] for c in r_undo.data['deleted_accounts']], [banco_novo_id])
        self.assertEqual([c['id'] for c in r_undo.data['kept_accounts']], [carteira_id])

        # Corrente A pré-existente mantida e saldo restaurado; Banco Novo apagado; Carteira Extra mantida com saldo recalculado
        self.assertTrue(Account.objects.filter(pk=self.a.conta.pk).exists())
        self.assertFalse(Account.objects.filter(pk=banco_novo_id).exists())
        self.assertTrue(Account.objects.filter(pk=carteira_id).exists())
        conta_a = Account.objects.get(pk=self.a.conta.pk)
        self.assertEqual(conta_a.balance, Decimal('1000.00'))
        carteira.refresh_from_db()
        self.assertEqual(carteira.balance, calcular(carteira))

    def test_desfazer_recusa_se_lote_tiver_compra_em_fatura_paga(self):
        lote_id = uuid.uuid4()
        RegistroDeImportacao.objects.create(
            user=self.a.usuario, tipo='TEXTO', batch_id=lote_id, nome_arquivo='Extrato', total_importado=1,
        )
        cartao = CreditCard.objects.create(
            user=self.a.usuario, name='Card A', limit=Decimal('1000.00'),
            closing_day=5, due_day=15, account=self.a.conta,
        )
        fatura = CreditCardInvoice.objects.create(
            card=cartao, month=10, year=2026,
            closing_date=date(2026, 10, 5), due_date=date(2026, 10, 15),
            status='PAID', total_amount=Decimal('50.00'),
        )
        tx = Transaction.objects.create(
            user=self.a.usuario, type='CREDIT_CARD', status='PENDING',
            credit_card=cartao, invoice=fatura, account=self.a.conta,
            amount=Decimal('50.00'), date=date(2026, 10, 15), purchase_date=date(2026, 10, 1),
            description='Compra paga', import_batch=lote_id,
        )

        resp = self.client.post(self._desfazer_url(lote_id))
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(Transaction.objects.filter(pk=tx.pk).exists())

    def test_desfazer_nao_devolve_cota_mensal_de_importacoes(self):
        liberacao_de_testes(False)
        aplicar_matriz_revisada()

        essencial = criar_usuario('undo_essential', plan='ESSENTIAL')
        conta = Account.objects.filter(user=essencial, is_active=True).first()
        self.client.force_authenticate(user=essencial)

        batches = []
        for idx in range(2):
            csv = arquivo_csv(
                [['Data', 'Descrição', 'Valor'], [f'1{idx}/12/2026', f'Item {idx}', '-20,00']],
                nome=f'imp_{idx}.csv',
            )
            r = self.client.post(URL_PLANILHA, {
                'file': csv, 'account_id': str(conta.pk),
                'import_type': 'INCOME_EXPENSE', 'mapping': json.dumps(MAPEAMENTO),
            })
            self.assertEqual(r.status_code, 200, r.data)
            batches.append(r.data['batch_id'])

        # 3ª importação bloqueada
        csv3 = arquivo_csv([['Data', 'Descrição', 'Valor'], ['15/12/2026', 'Item 3', '-20,00']], nome='imp_3.csv')
        r3 = self.client.post(URL_PLANILHA, {
            'file': csv3, 'account_id': str(conta.pk),
            'import_type': 'INCOME_EXPENSE', 'mapping': json.dumps(MAPEAMENTO),
        })
        self.assertEqual(r3.status_code, 403)
        self.assertEqual(r3.data['feature'], 'limite_importacoes_mes')

        # Desfaz 1 importação
        r_undo = self.client.post(self._desfazer_url(batches[0]))
        self.assertEqual(r_undo.status_code, 200, r_undo.data)

        # Cota NÃO foi devolvida: nova tentativa continua bloqueada em 403
        csv4 = arquivo_csv([['Data', 'Descrição', 'Valor'], ['16/12/2026', 'Item 4', '-20,00']], nome='imp_4.csv')
        r4 = self.client.post(URL_PLANILHA, {
            'file': csv4, 'account_id': str(conta.pk),
            'import_type': 'INCOME_EXPENSE', 'mapping': json.dumps(MAPEAMENTO),
        })
        self.assertEqual(r4.status_code, 403)
        self.assertEqual(r4.data['feature'], 'limite_importacoes_mes')
