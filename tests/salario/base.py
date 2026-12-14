"""
Base dos testes da gestão do salário.

Cada usuário nasce com o padrão do cadastro (a categoria de receita
"Salário", a Carteira e as classes Essencial e Dispensável) e recebe uma conta
corrente zerada, uma poupança, um cofrinho e a meta "Viagem" nesse cofrinho.
`hoje_em` simula o relógio do Django ao meio-dia de Brasília.
"""
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from rest_framework.test import APITestCase

from accounts.models import Account
from api.models import TravaDePlano, User
from core import travas
from goals.models import Goal
from reports import regras
from salario import padroes, planejamento
from salario.models import CategoriaNaParte, GestaoDoSalario
from transactions.models import Category, Transaction

SENHA = 'senha-de-teste-123'
URL_MODELOS = '/api/salary/models/'
URL_PLANO = '/api/salary/plan/'
URL_SIMULAR = '/api/salary/simulate/'
URL_PENDENTES = '/api/salary/pending/'
URL_REVISAO = '/api/salary/divisions/preview/'
URL_DIVISOES = '/api/salary/divisions/'
URL_REFERENCIAS = '/api/salary/references/'


def url_da_divisao(pk):
    return f'{URL_DIVISOES}{pk}/'


def url_do_desfazer(pk):
    return f'{URL_DIVISOES}{pk}/undo/'


def hoje_em(ano, mes, dia):
    """Simula `timezone.now()` às 15h UTC (12h em Brasília) do dia dado."""
    return mock.patch(
        'django.utils.timezone.now',
        return_value=datetime(ano, mes, dia, 15, 0, tzinfo=dt_timezone.utc),
    )


def criar_dados(letra):
    usuario = User.objects.create_user(
        email=f'salario.{letra.lower()}@teste.fluxar', password=SENHA, name=f'Usuário {letra}',
    )
    conta = Account.objects.create(user=usuario, name=f'Corrente {letra}', type='CHECKING')
    poupanca = Account.objects.create(user=usuario, name=f'Poupança {letra}', type='SAVINGS')
    cofrinho = Account.objects.create(user=usuario, name=f'Cofrinho {letra}', type='PIGGY_BANK')
    viagem = Goal.objects.create(
        user=usuario, name=f'Viagem {letra}', target_amount=Decimal('6000.00'), account=cofrinho,
    )
    salario = Category.objects.get(user=usuario, name='Salário', type='INCOME')
    return SimpleNamespace(
        usuario=usuario, conta=conta, poupanca=poupanca, cofrinho=cofrinho, viagem=viagem, salario=salario,
    )


def receita(d, valor='3000.00', data=date(2026, 10, 5), categoria=None, status='COMPLETED', conta=None, **extra):
    """Uma receita do usuário `d`, por padrão um salário efetivado na conta corrente."""
    return Transaction.objects.create(
        user=d.usuario, type='INCOME', status=status, account=conta or d.conta,
        category=categoria or d.salario, description=extra.pop('description', 'Salário'),
        amount=Decimal(valor), date=data, **extra,
    )


def distribuir(usuario):
    """
    Aceita as sugestões de parte e põe as categorias sem sugestão "Fora dos
    potes": o mapa que valia sem escolha gravada antes da AD-061.
    """
    planejamento.aceitar_sugestoes(usuario)
    gestao = GestaoDoSalario.objects.get(user=usuario)
    CategoriaNaParte.objects.bulk_create(
        [CategoriaNaParte(gestao=gestao, categoria_id=c) for c in planejamento.sugestoes_de_parte(usuario)],
    )


def categoria(d, nome, mae=None, classe=None, tipo='EXPENSE', **extra):
    """Uma categoria do usuário `d`, de despesa por padrão."""
    return Category.objects.create(user=d.usuario, name=nome, type=tipo, parent=mae, classe=classe, **extra)


def despesa(d, valor, data, categoria=None, status='COMPLETED', tipo='EXPENSE', **extra):
    """Uma despesa do usuário `d` na conta corrente, com a `report_date` mantida pelo `save()`."""
    return Transaction.objects.create(
        user=d.usuario, type=tipo, status=status, account=d.conta, category=categoria,
        description=extra.pop('description', 'Despesa'), amount=Decimal(valor), date=data, **extra,
    )


def media_de(d, categoria, valor):
    """
    Um gasto de `valor` em cada mês da janela da média do mês atual, para que
    a média do mês da categoria seja `valor` (PMES-35, AD-063). A descrição
    muda a cada mês para o gasto não virar um que se repete (AD-069).
    """
    for ano, mes in padroes.janela(*regras.mes_atual()):
        despesa(d, valor, date(ano, mes, 10), categoria, description=f'Histórico {mes}')


def parte(nome, regra, valor, destino=None, account=None, goal=None, reference=''):
    """O corpo de uma parte do plano na API."""
    return {
        'name': nome, 'rule_type': regra, 'value': valor, 'destination_type': destino,
        'account': str(account.pk) if account is not None else None,
        'goal': str(goal.pk) if goal is not None else None,
        'reference': reference,
    }


def plano_50_30_20(guardar_na=None):
    """O 50/30/20 com Guardar na meta `guardar_na` (ou sem destino)."""
    return [
        parte('Essenciais', 'PERCENT', '50.00', 'SALARY_ACCOUNT', reference='ESSENCIAL'),
        parte('Dispensáveis', 'PERCENT', '30.00', 'SALARY_ACCOUNT', reference='DISPENSAVEL'),
        parte('Guardar', 'PERCENT', '20.00', 'GOAL' if guardar_na else None, goal=guardar_na),
    ]


class SalarioTestCase(APITestCase):
    """Usuários A (`self.a`) e B (`self.b`), com o cliente autenticado como A."""

    def setUp(self):
        TravaDePlano.objects.all().delete()
        travas.invalidar()
        self.addCleanup(travas.invalidar)
        self.a = criar_dados('A')
        self.b = criar_dados('B')
        self.client.force_authenticate(user=self.a.usuario)

    def salvar_plano(self, partes, **extra):
        resposta = self.client.put(URL_PLANO, {'parts': partes, **extra}, format='json')
        self.assertEqual(resposta.status_code, 200, resposta.data)
        return resposta

    def saldo(self, conta):
        conta.refresh_from_db()
        return conta.balance

    def valor_da_meta(self, meta):
        meta.refresh_from_db()
        return meta.current_amount
