"""
Leitura do arquivo de importação (IMPORT-01 a IMPORT-08, IMPORT-11,
IMPORT-14, IMPORT-32).

Confere a extensão e o tamanho, lê OFX, CSV ou XLSX e devolve as linhas
brutas com o número de cada uma no arquivo. Nada é gravado aqui. Uma falha
do arquivo inteiro levanta `ValidationError` no campo `file` (HTTP 400).
"""
import csv
import io
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd  # noqa: F401 - mantido para compatibilidade de patches em testes
from ofxparse import OfxParser
from openpyxl import load_workbook
from rest_framework.exceptions import ValidationError

FORMATO_NAO_SUPORTADO = 'Formato não suportado. Envie um arquivo OFX, CSV ou XLSX.'
ARQUIVO_GRANDE_DEMAIS = 'O arquivo passa do limite de 5 MB.'
LINHAS_DEMAIS = 'O arquivo passa do limite de 10.000 linhas.'
ARQUIVO_ILEGIVEL = 'Não foi possível ler o arquivo.'
COLUNAS_NAO_ENCONTRADAS = 'Colunas não encontradas no arquivo: {colunas}.'
MAIS_DE_UMA_CONTA = 'O arquivo tem mais de uma conta. Exporte um arquivo por conta.'
COLUNAS_OBRIGATORIAS = 'Colunas obrigatórias não informadas para o tipo de importação.'

LIMITE_DE_BYTES = 5 * 1024 * 1024
LIMITE_DESCOMPRIMIDO_BYTES = 50 * 1024 * 1024
LIMITE_ENTRADAS_ZIP = 200
LIMITE_ABAS = 30
LIMITE_COLUNAS = 100
LIMITE_DE_LINHAS = 10_000

# Colunas do mapeamento lidas em cada tipo de importação; as obrigatórias
# precisam estar mapeadas. Toda coluna mapeada precisa existir no arquivo.
COLUNAS_DO_TIPO = {
    'INCOME_EXPENSE': (
        'date_column', 'amount_column', 'description_column', 'type_column', 'status_column',
        'category_column', 'subcategory_column', 'tags_column', 'account_column',
    ),
    # A descrição também é lida na transferência e precisa existir (IMPCOMP-22)
    'TRANSFER': (
        'date_column', 'amount_column', 'description_column', 'source_account_column',
        'dest_account_column', 'tags_column',
    ),
}
OBRIGATORIAS_DO_TIPO = {
    'INCOME_EXPENSE': ('date_column', 'amount_column', 'description_column'),
    'TRANSFER': ('date_column', 'amount_column', 'source_account_column', 'dest_account_column'),
}


@dataclass(frozen=True)
class LinhaBruta:
    """
    Uma linha da planilha: o número dela no arquivo (cabeçalho = 1) e os
    valores por coluna. `resumo` marca a candidata a linha de resumo, cuja
    primeira célula começa com "Total"; a interpretação decide pelas colunas
    de descrição e de conta (IMPCOMP-15).
    """
    numero: int
    valores: dict
    resumo: bool = False


@dataclass(frozen=True)
class Aba:
    """Uma aba do arquivo: o nome, o cabeçalho e as linhas de dados não vazias (IMPCOMP-01)."""
    nome: str
    cabecalho: list
    linhas: list


@dataclass(frozen=True)
class TransacaoOfx:
    """Uma transação do OFX, com a posição dela no extrato a partir de 1."""
    numero: int
    data: date
    valor: Decimal
    memo: str
    favorecido: str
    fitid: str | None


def recusar(mensagem):
    raise ValidationError({'file': [mensagem]})


def tipo_da_importacao(import_type):
    return 'TRANSFER' if import_type == 'TRANSFER' else 'INCOME_EXPENSE'


def conferir_arquivo(arquivo, extensoes):
    """Extensão entre `extensoes` (IMPORT-02) e até 5 MB, antes de ler (IMPORT-04)."""
    if Path(arquivo.name or '').suffix.lower() not in extensoes:
        recusar(FORMATO_NAO_SUPORTADO)
    if arquivo.size > LIMITE_DE_BYTES:
        recusar(ARQUIVO_GRANDE_DEMAIS)
    return Path(arquivo.name).suffix.lower()


def vazio(valor):
    return valor is None or (isinstance(valor, str) and not valor.strip())


def colunas_mapeadas(mapeamento, import_type):
    """As colunas do arquivo que o mapeamento usa, na ordem dos campos e sem repetir."""
    tipo = tipo_da_importacao(import_type)
    if not all(mapeamento.get(campo) for campo in OBRIGATORIAS_DO_TIPO[tipo]):
        raise ValidationError({'mapping': [COLUNAS_OBRIGATORIAS]})
    colunas = []
    for campo in COLUNAS_DO_TIPO[tipo]:
        coluna = mapeamento.get(campo)
        if coluna and coluna not in colunas:
            colunas.append(coluna)
    return colunas


def conferir_colunas(cabecalho, colunas):
    """Recusa o arquivo sem alguma coluna mapeada, citando as que faltam (IMPORT-06)."""
    faltando = [c for c in colunas if c not in cabecalho]
    if faltando:
        recusar(COLUNAS_NAO_ENCONTRADAS.format(colunas=', '.join(faltando)))


def ler_planilha(arquivo, mapeamento, import_type):
    """
    Lê um CSV ou XLSX e devolve as linhas de dados não vazias como
    `LinhaBruta` (IMPORT-30, IMPORT-32). Mais de 10.000 linhas de dados
    recusa o arquivo (IMPORT-05).
    """
    extensao = conferir_arquivo(arquivo, {'.csv', '.xlsx'})
    linhas = ler_csv(arquivo) if extensao == '.csv' else ler_xlsx(arquivo)

    cabecalho = next(linhas)
    conferir_colunas(cabecalho, colunas_mapeadas(mapeamento, import_type))
    resultado = []
    for numero, valores in linhas:
        if all(vazio(v) for v in valores):
            continue
        if len(resultado) == LIMITE_DE_LINHAS:
            recusar(LINHAS_DEMAIS)
        resultado.append(LinhaBruta(numero, dict(zip(cabecalho, valores))))
    return resultado


def _ler_bytes(arquivo):
    if hasattr(arquivo, 'seek'):
        try:
            arquivo.seek(0)
        except Exception:  # noqa: BLE001
            pass
    conteudo = arquivo.read()
    if len(conteudo) > LIMITE_DE_BYTES:
        recusar(ARQUIVO_GRANDE_DEMAIS)
    return conteudo


def _conter_xml_perigoso(conteudo):
    amostra = conteudo.lower()
    return b'<!doctype' in amostra or b'<!entity' in amostra


def _validar_zip_xlsx(conteudo):
    """Recusa XLSX que não seja ZIP válido, zip bomb, path traversal ou XML com DTD/ENTITY."""
    if not conteudo.startswith((b'PK\x03\x04', b'PK\x05\x06')):
        recusar(ARQUIVO_ILEGIVEL)
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo)) as zf:
            infos = zf.infolist()
            if len(infos) > LIMITE_ENTRADAS_ZIP:
                recusar(ARQUIVO_ILEGIVEL)
            total_declarado = 0
            for info in infos:
                nome = info.filename
                if nome.startswith(('/', '\\')) or '..' in Path(nome).parts:
                    recusar(ARQUIVO_ILEGIVEL)
                total_declarado += info.file_size
                if total_declarado > LIMITE_DESCOMPRIMIDO_BYTES:
                    recusar(ARQUIVO_ILEGIVEL)
            lidos = 0
            for info in infos:
                if info.filename.lower().endswith(('.xml', '.rels')):
                    with zf.open(info, 'r') as entrada:
                        chunk = entrada.read(LIMITE_DESCOMPRIMIDO_BYTES - lidos + 1)
                        lidos += len(chunk)
                        if lidos > LIMITE_DESCOMPRIMIDO_BYTES or _conter_xml_perigoso(chunk):
                            recusar(ARQUIVO_ILEGIVEL)
    except ValidationError:
        raise
    except Exception:  # noqa: BLE001 - ZIP inválido ou corrompido
        recusar(ARQUIVO_ILEGIVEL)


def _decodificar_csv(conteudo):
    if b'\x00' in conteudo:
        recusar(ARQUIVO_ILEGIVEL)
    try:
        return conteudo.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            return conteudo.decode('cp1252')
        except UnicodeDecodeError:
            recusar(ARQUIVO_ILEGIVEL)


def _detectar_separador(primeira_linha):
    try:
        return csv.Sniffer().sniff(primeira_linha, delimiters=';,').delimiter
    except csv.Error:
        return ','


def ler_csv(arquivo):
    """
    O cabeçalho e depois `(número, valores)` de cada linha, tudo como texto
    para a interpretação aplicar AD-009. Codificação UTF-8 (com ou sem BOM)
    ou Windows-1252, separador `;` ou `,` pela primeira linha (IMPORT-08).
    Leitura via `csv.reader` em streaming para baixo consumo de memória.
    """
    texto = _decodificar_csv(_ler_bytes(arquivo))
    if not texto.strip():
        recusar(ARQUIVO_ILEGIVEL)
    primeira_linha = texto.split('\n', 1)[0]
    separador = _detectar_separador(primeira_linha)
    reader = csv.reader(io.StringIO(texto), delimiter=separador)
    try:
        cabecalho = next(reader, None)
        if cabecalho is None or len(cabecalho) > LIMITE_COLUNAS:
            recusar(ARQUIVO_ILEGIVEL)
        yield cabecalho
        n_cols = len(cabecalho)
        for numero, valores in enumerate(reader, start=2):
            if len(valores) > LIMITE_COLUNAS:
                recusar(ARQUIVO_ILEGIVEL)
            if valores and len(valores) < n_cols:
                valores = valores + [''] * (n_cols - len(valores))
            yield numero, valores
    except csv.Error:
        recusar(ARQUIVO_ILEGIVEL)


def ler_xlsx(arquivo):
    """
    O cabeçalho e depois `(número, valores)` de cada linha da primeira aba,
    em streaming e validado contra zip bomb e XML perigoso.
    """
    conteudo = _ler_bytes(arquivo)
    _validar_zip_xlsx(conteudo)
    try:
        planilha = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - arquivo que o openpyxl não abre é ilegível
        recusar(ARQUIVO_ILEGIVEL)
    try:
        if not planilha.worksheets or len(planilha.worksheets) > LIMITE_ABAS:
            recusar(ARQUIVO_ILEGIVEL)
        iterador = planilha.worksheets[0].iter_rows(values_only=True)
        primeira = next(iterador, None)
        if primeira is None:
            recusar(ARQUIVO_ILEGIVEL)
        if len(primeira) > LIMITE_COLUNAS and not all(vazio(v) for v in primeira[LIMITE_COLUNAS:]):
            recusar(ARQUIVO_ILEGIVEL)
        cabecalho = list(primeira[:LIMITE_COLUNAS])
        yield [str(c) if c is not None else '' for c in cabecalho]
        for numero, valores in enumerate(iterador, start=2):
            if len(valores) > LIMITE_COLUNAS and not all(vazio(v) for v in valores[LIMITE_COLUNAS:]):
                recusar(ARQUIVO_ILEGIVEL)
            yield numero, list(valores[:LIMITE_COLUNAS])
    except ValidationError:
        raise
    except Exception:  # noqa: BLE001 - planilha corrompida durante iteração
        recusar(ARQUIVO_ILEGIVEL)
    finally:
        planilha.close()


def ler_abas(arquivo):
    """
    Lê todas as abas de um XLSX, ou o CSV como uma aba única com o nome do
    arquivo (IMPCOMP-01, IMPCOMP-02). O cabeçalho de cada aba é a primeira
    linha não vazia; as linhas vazias são puladas sem mudar a numeração
    (IMPORT-30, IMPORT-32). Mais de 10.000 linhas de dados na soma das abas
    recusa o arquivo (IMPCOMP-03). O limite de 5 MB vale antes da leitura.
    """
    extensao = conferir_arquivo(arquivo, {'.csv', '.xlsx'})
    brutas = (
        [(Path(arquivo.name).name, linhas_do_csv(arquivo))]
        if extensao == '.csv'
        else abas_do_xlsx(arquivo)
    )

    abas = []
    lidas = 0
    for nome, linhas in brutas:
        cabecalho = None
        dados = []
        for numero, valores in linhas:
            if all(vazio(v) for v in valores):
                continue
            if cabecalho is None:
                if len(valores) > LIMITE_COLUNAS and not all(vazio(v) for v in valores[LIMITE_COLUNAS:]):
                    recusar(ARQUIVO_ILEGIVEL)
                cabecalho = [str(c) if c is not None else '' for c in valores[:LIMITE_COLUNAS]]
                continue
            if lidas == LIMITE_DE_LINHAS:
                recusar(LINHAS_DEMAIS)
            lidas += 1
            dados.append(LinhaBruta(numero, dict(zip(cabecalho, valores)), candidata_a_resumo(valores)))
        abas.append(Aba(nome, cabecalho or [], dados))
    return abas


COLUNAS_DO_RESUMO = ('description_column', 'account_column', 'source_account_column', 'dest_account_column')


def linha_de_resumo(linha, colunas):
    """
    A linha é o rodapé de resumo: a primeira célula começa com "Total" e as
    colunas mapeadas de descrição e de conta estão vazias (IMPCOMP-15). Um
    lançamento chamado "Total", com conta, é uma linha comum.
    """
    return linha.resumo and all(
        vazio(linha.valores.get(colunas[campo])) for campo in COLUNAS_DO_RESUMO if colunas.get(campo)
    )


def candidata_a_resumo(valores):
    """A primeira célula começa com "Total", como no rodapé das exportações (IMPCOMP-15)."""
    primeira = valores[0] if valores else None
    return isinstance(primeira, str) and primeira.strip().lower().startswith('total')


def linhas_do_csv(arquivo):
    """
    `(número, valores)` de todas as linhas do CSV, a partir da linha 1, com a
    mesma codificação e o mesmo separador de `ler_csv` (IMPORT-08), em streaming.
    """
    texto = _decodificar_csv(_ler_bytes(arquivo))
    if not texto.strip():
        return
    primeira_linha = next((linha for linha in texto.splitlines() if linha.strip()), '')
    separador = _detectar_separador(primeira_linha)
    reader = csv.reader(io.StringIO(texto), delimiter=separador)
    try:
        for numero, valores in enumerate(reader, start=1):
            if len(valores) > LIMITE_COLUNAS:
                recusar(ARQUIVO_ILEGIVEL)
            yield numero, valores
    except csv.Error:
        recusar(ARQUIVO_ILEGIVEL)


def abas_do_xlsx(arquivo):
    """`(nome, iterador)` de cada aba do XLSX em streaming, fechando ao final."""
    conteudo = _ler_bytes(arquivo)
    _validar_zip_xlsx(conteudo)
    try:
        planilha = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - arquivo que o openpyxl não abre é ilegível
        recusar(ARQUIVO_ILEGIVEL)
    try:
        if len(planilha.worksheets) > LIMITE_ABAS:
            recusar(ARQUIVO_ILEGIVEL)
        for aba in planilha.worksheets:
            def _iterar(folha=aba):
                for numero, valores in enumerate(folha.iter_rows(values_only=True), start=1):
                    if len(valores) > LIMITE_COLUNAS and not all(vazio(v) for v in valores[LIMITE_COLUNAS:]):
                        recusar(ARQUIVO_ILEGIVEL)
                    yield numero, list(valores[:LIMITE_COLUNAS])

            yield aba.title, _iterar()
    except ValidationError:
        raise
    except Exception:  # noqa: BLE001
        recusar(ARQUIVO_ILEGIVEL)
    finally:
        planilha.close()


def ler_ofx(arquivo):
    """
    Lê um OFX de uma única conta (IMPORT-07) e devolve as transações com a
    posição de cada uma no extrato. Mais de 10.000 transações recusa o
    arquivo (IMPORT-05). Bloqueia DTD/ENTITY no conteúdo XML.
    """
    conferir_arquivo(arquivo, {'.ofx'})
    conteudo = _ler_bytes(arquivo)
    if _conter_xml_perigoso(conteudo):
        recusar(ARQUIVO_ILEGIVEL)
    inicio = conteudo[:8192].lower()
    if b'ofxheader' not in inicio and b'<ofx' not in inicio:
        recusar(ARQUIVO_ILEGIVEL)
    try:
        ofx = OfxParser.parse(io.BytesIO(conteudo))
    except Exception:  # noqa: BLE001 - OFX que o ofxparse não lê é ilegível
        recusar(ARQUIVO_ILEGIVEL)
    if len(ofx.accounts) > 1:
        recusar(MAIS_DE_UMA_CONTA)
    if not ofx.accounts or ofx.accounts[0].statement is None:
        recusar(ARQUIVO_ILEGIVEL)

    transacoes = ofx.accounts[0].statement.transactions
    if len(transacoes) > LIMITE_DE_LINHAS:
        recusar(LINHAS_DEMAIS)
    return [
        TransacaoOfx(
            numero=numero, data=tx.date.date(), valor=Decimal(str(tx.amount)),
            memo=(tx.memo or '').strip(), favorecido=(tx.payee or '').strip(),
            fitid=(tx.id or '').strip() or None,
        )
        for numero, tx in enumerate(transacoes, start=1)
    ]


def contas_da_planilha(linhas, mapeamento, import_type):
    """Os nomes de conta da planilha, sem repetir e em ordem, para a etapa de mapeamento."""
    if tipo_da_importacao(import_type) == 'TRANSFER':
        campos = ('source_account_column', 'dest_account_column')
    else:
        campos = ('account_column',)
    colunas = [mapeamento[c] for c in campos if mapeamento.get(c)]
    nomes = {
        str(linha.valores.get(coluna)).strip()
        for linha in linhas for coluna in colunas
        if not vazio(linha.valores.get(coluna))
    }
    return sorted(nomes)
