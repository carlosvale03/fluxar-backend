"""
Travas dos planos: catálogo, configuração e decisão de acesso (AD-044).

O `CATALOGO` tem as chaves que um plano pode travar: recursos, ligados ou
desligados por plano, e limites, com um número por plano ou sem limite. Os
recursos essenciais da spec não entram no catálogo e, por isso, nunca travam
(PERM-14).

A configuração fica na tabela `TravaDePlano` e na `GlobalSetting`
`testing_unlock`. Cada processo lê as duas no máximo uma vez a cada 30
segundos, no mesmo padrão de `core/manutencao.py` (PERM-11, PERM-24);
`invalidar()` descarta o valor guardado. Linha ausente vale liberado e sem
limite, e a liberação sem a chave vale ligada (PERM-28).

`acesso(usuario)` é a única decisão: o administrador e a liberação para
testes liberam tudo; senão vale a configuração do plano atual do usuário,
lido do banco a cada requisição (PERM-04, PERM-09, PERM-23, PERM-26).
"""
import math
import time
from dataclasses import dataclass, field
from datetime import datetime, time as dt_time, timedelta
from decimal import Decimal
from typing import Callable, Optional

from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.permissions import BasePermission

from accounts.models import Account, CreditCard
from core.datas import BRASILIA, hoje
from api.models import GlobalSetting, PrecoDePlano, TravaDePlano
from data_exchange.models import RegistroDeImportacao
from goals.models import Goal
from transactions.models import Category, Tag, Transaction

PLANOS = ('COMMON', 'ESSENTIAL', 'PREMIUM', 'PREMIUM_PLUS')
RECURSO = 'recurso'
LIMITE = 'limite'
TTL = 30
PRECOS_PADRAO = {
    'COMMON': (Decimal('0.00'), Decimal('0.00')),
    'ESSENTIAL': (Decimal('9.90'), Decimal('7.90')),
    'PREMIUM': (Decimal('14.90'), Decimal('11.90')),
    'PREMIUM_PLUS': (Decimal('24.90'), Decimal('19.90')),
}


# Contagem do uso de cada limite --------------------------------------------

def _contar_contas(usuario, **contexto):
    """Contas ativas, sem os cofrinhos criados por metas."""
    cofrinhos_de_metas = Goal.objects.filter(user=usuario).values('account_id')
    return (
        Account.objects.filter(user=usuario, is_active=True)
        .exclude(Q(type='PIGGY_BANK') & Q(pk__in=cofrinhos_de_metas))
        .count()
    )


def _contar_cartoes(usuario, **contexto):
    return CreditCard.objects.filter(user=usuario, is_active=True).count()


def _contar_categorias(usuario, **contexto):
    return Category.objects.filter(user=usuario, is_active=True, parent__isnull=True, is_default=False).count()


def _contar_subcategorias(usuario, parent=None, **contexto):
    """Subcategorias ativas da categoria-pai informada."""
    return Category.objects.filter(user=usuario, is_active=True, parent=parent, is_default=False).count()


def _contar_tags(usuario, **contexto):
    return Tag.objects.filter(user=usuario).count()


def _contar_metas(usuario, **contexto):
    return Goal.objects.filter(user=usuario, is_active=True).count()


def _contar_transacoes_hoje(usuario, **contexto):
    inicio = datetime.combine(hoje(), dt_time.min, tzinfo=BRASILIA)
    fim = inicio + timedelta(days=1)
    return (
        Transaction.objects.filter(
            user=usuario,
            created_at__gte=inicio,
            created_at__lt=fim,
            is_balance_adjustment=False,
        )
        .exclude(type='TRANSFER_IN')
        .filter(Q(installment_number__isnull=True) | Q(installment_number=1))
        .count()
    )


def _contar_importacoes_mes(usuario, **contexto):
    """Importações de arquivo realizadas pelo usuário no mês corrente (fuso de Brasília)."""
    dia = hoje()
    inicio = datetime(dia.year, dia.month, 1, tzinfo=BRASILIA)
    if dia.month == 12:
        fim = datetime(dia.year + 1, 1, 1, tzinfo=BRASILIA)
    else:
        fim = datetime(dia.year, dia.month + 1, 1, tzinfo=BRASILIA)
    return RegistroDeImportacao.objects.filter(
        user=usuario,
        tipo__in=('PLANILHA', 'COMPLETA'),
        criado_em__gte=inicio,
        criado_em__lt=fim,
    ).count()


# Catálogo ------------------------------------------------------------------

@dataclass(frozen=True)
class Trava:
    chave: str
    tipo: str
    nome: str
    descricao: str
    contar: Optional[Callable] = None


def _recurso(chave, nome, descricao):
    return Trava(chave, RECURSO, nome, descricao)


def _limite(chave, nome, descricao, contar):
    return Trava(chave, LIMITE, nome, descricao, contar)


CATALOGO = {trava.chave: trava for trava in (
    _recurso('relatorios_avancados', 'Relatórios avançados', 'Aba "Avançados" da tela Relatórios.'),
    _recurso('comparacao_mensal', 'Comparação mensal', 'Gráfico de comparação mensal no dashboard e nos relatórios.'),
    _recurso('analise_por_tag', 'Análise por tag', 'Análise e distribuição por tag nos relatórios.'),
    _recurso('monitor_de_foco', 'Monitor de foco', 'Monitor de foco nos relatórios.'),
    _recurso('calendario', 'Calendário', 'Tela Calendário.'),
    _recurso('orcamentos', 'Orçamentos', 'Tela Orçamentos, inclusive a importação de orçamentos de outro mês.'),
    _recurso('metas', 'Metas', 'Tela Metas: metas, aportes, resgates, histórico e cofrinho de arredondamento.'),
    _recurso(
        'cartoes', 'Cartões',
        'Telas Cartões e detalhe do cartão, e compras no cartão. Pagar e estornar faturas existentes continua liberado.',
    ),
    _recurso('compras_parceladas', 'Compras parceladas', 'Parcelamento acima de 1x na compra no cartão.'),
    _recurso(
        'transacoes_recorrentes', 'Transações recorrentes',
        'Opção "recorrente" ao lançar, e edição e exclusão de séries inteiras.',
    ),
    _recurso('tags', 'Tags', 'Tela Tags e campo de tags nos lançamentos.'),
    _recurso('importacao_ofx', 'Importação de OFX', 'Importação de extratos em OFX.'),
    _recurso('importacao_planilha', 'Importação de planilha', 'Importação de CSV e XLSX, inclusive de transferências.'),
    _recurso('exportacao_pdf', 'Exportação em PDF', 'Exportação de transações em PDF.'),
    _recurso('exportacao_xlsx', 'Exportação em XLSX', 'Exportação de transações em XLSX.'),
    _recurso('personalizar_dashboard', 'Personalizar o dashboard', 'Personalização do layout do dashboard.'),
    _recurso(
        'gestao_do_salario', 'Gestão do salário',
        'Tela Gestão do salário: plano de divisão, simulação, divisão, desfazer e o aviso ao lançar o salário.',
    ),
    _recurso(
        'partilha_completa', 'Partilha completa',
        'Modelos adicionais, plano personalizado e plano sob medida na Partilha.',
    ),
    _recurso(
        'vinculos', 'Vínculos entre transações',
        'Criar e trocar vínculos entre transações, filtro de vinculadas e relatório de gastos puxados.',
    ),
    _recurso(
        'contas_avancadas', 'Contas avançadas',
        'Contas de Poupança, Investimento e múltiplas contas além de 1 Carteira e 1 Conta Corrente.',
    ),
    _recurso(
        'categorias_customizadas', 'Categorias personalizadas',
        'Criar categorias e subcategorias além das padrão do sistema.',
    ),
    _limite('limite_contas', 'Contas', 'Contas ativas, sem contar os cofrinhos criados por metas.', _contar_contas),
    _limite('limite_cartoes', 'Cartões', 'Cartões ativos.', _contar_cartoes),
    _limite('limite_categorias', 'Categorias', 'Categorias principais personalizadas ativas.', _contar_categorias),
    _limite(
        'limite_subcategorias', 'Subcategorias', 'Subcategorias personalizadas ativas de uma mesma categoria.', _contar_subcategorias,
    ),
    _limite('limite_tags', 'Tags', 'Tags.', _contar_tags),
    _limite('limite_metas', 'Metas', 'Metas ativas.', _contar_metas),
    _limite('limite_transacoes_dia', 'Transações por dia', 'Lançamentos criados no mesmo dia.', _contar_transacoes_hoje),
    _limite('limite_importacoes_mes', 'Importações por mês', 'Importações de arquivo (CSV/XLSX) realizadas no mês atual.', _contar_importacoes_mes),
    _limite('limite_parcelas', 'Parcelas no cartão', 'Máximo de parcelas por compra no cartão.', lambda *_a, **_kw: 0),
)}


# Configuração em cache -----------------------------------------------------

@dataclass(frozen=True)
class Configuracao:
    testing_unlock: bool
    # (chave, plano) -> TravaDePlano.liberado ou TravaDePlano.limite
    valores: dict
    precos: dict = field(default_factory=lambda: dict(PRECOS_PADRAO))


_configuracao = None
_lido_em = None


def liberacao_ligada(valor):
    """O texto da `GlobalSetting`; sem a chave, a liberação vale ligada, como antes da feature (PERM-28)."""
    return valor is None or valor.lower() == 'true'


def ler_configuracao():
    """A configuração atual do banco, sem o cache."""
    liberacao = GlobalSetting.objects.filter(key='testing_unlock').values_list('value', flat=True).first()
    valores = {}
    for chave, plano, liberado, limite in TravaDePlano.objects.values_list('chave', 'plano', 'liberado', 'limite'):
        trava = CATALOGO.get(chave)
        if trava is not None:
            valores[(chave, plano)] = limite if trava.tipo == LIMITE else liberado
    precos = dict(PRECOS_PADRAO)
    for plano, valor_mensal, valor_anual_mensal in PrecoDePlano.objects.values_list(
        'plano', 'valor_mensal', 'valor_anual_mensal',
    ):
        if plano in precos:
            precos[plano] = (Decimal(valor_mensal), Decimal(valor_anual_mensal))
    return Configuracao(testing_unlock=liberacao_ligada(liberacao), valores=valores, precos=precos)


def precos_na_api(config):
    """Valores mensais e anuais dos planos formatados para a API."""
    saida = {}
    for plano in PLANOS:
        mensal, anual = config.precos.get(plano, PRECOS_PADRAO[plano])
        saida[plano] = {
            'monthly_price': f'{mensal:.2f}',
            'annual_monthly_price': f'{anual:.2f}',
            'annual_total': f'{(anual * 12):.2f}',
        }
    return saida


def configuracao():
    """A configuração das travas, lida do banco no máximo uma vez a cada 30 s."""
    global _configuracao, _lido_em
    agora = time.monotonic()
    if _lido_em is None or agora - _lido_em >= TTL:
        _configuracao = ler_configuracao()
        _lido_em = agora
    return _configuracao


def invalidar():
    """Faz a próxima chamada ler o banco de novo."""
    global _lido_em
    _lido_em = None


def valor_configurado(config, chave, plano):
    """
    O valor da trava no plano: `True`/`False` para recurso e o número ou
    `None` (sem limite) para limite. Sem a linha, liberado e sem limite.
    """
    valor = config.valores.get((chave, plano))
    if CATALOGO[chave].tipo == RECURSO:
        return valor is not False
    return valor


TIPOS_NA_API = {RECURSO: 'feature', LIMITE: 'limit'}


def valor_na_api(chave, valor):
    """`true`/`false` para recurso e `{limit: int | null}` para limite."""
    return valor if CATALOGO[chave].tipo == RECURSO else {'limit': valor}


def catalogo_com_valores(config):
    """
    Cada trava do catálogo, na ordem da spec, com o valor dos três planos
    (PERM-10, PERM-27).
    """
    return [
        {
            'key': trava.chave,
            'type': TIPOS_NA_API[trava.tipo],
            'name': trava.nome,
            'description': trava.descricao,
            'values': {
                plano: valor_na_api(trava.chave, valor_configurado(config, trava.chave, plano))
                for plano in PLANOS
            },
        }
        for trava in CATALOGO.values()
    ]


# Decisão por usuário -------------------------------------------------------

@dataclass(frozen=True)
class Acesso:
    plano: str
    plano_efetivo: str
    is_admin: bool
    testing_unlock: bool
    trial_active: bool
    trial_ends_at: Optional[object]
    _config: Configuracao

    @property
    def livre(self):
        """Administrador e liberação para testes: tudo liberado, sem limite (PERM-09, PERM-23)."""
        return self.is_admin or self.testing_unlock

    @property
    def trial_days_left(self):
        if not self.trial_active or self.trial_ends_at is None:
            return 0
        restante = (self.trial_ends_at - timezone.now()).total_seconds()
        return max(0, math.ceil(restante / 86400))

    def recurso_liberado(self, chave):
        assert CATALOGO[chave].tipo == RECURSO, chave
        return self.livre or valor_configurado(self._config, chave, self.plano_efetivo)

    def limite(self, chave):
        """O limite da trava para o usuário; `None` é sem limite."""
        assert CATALOGO[chave].tipo == LIMITE, chave
        if self.livre:
            return None
        return valor_configurado(self._config, chave, self.plano_efetivo)


def acesso(usuario):
    config = configuracao()
    em_trial = bool(getattr(usuario, 'trial_ativo', False))
    plano_efetivo = 'PREMIUM' if em_trial else usuario.plan
    return Acesso(
        plano=usuario.plan,
        plano_efetivo=plano_efetivo,
        is_admin=bool(usuario.is_active and usuario.role == 'ADMIN'),
        testing_unlock=config.testing_unlock,
        trial_active=em_trial,
        trial_ends_at=getattr(usuario, 'trial_ends_at', None),
        _config=config,
    )


def uso(usuario, chave, **contexto):
    """Quantos itens o usuário já tem para o limite `chave`."""
    return CATALOGO[chave].contar(usuario, **contexto)


# Bloqueio nas rotas --------------------------------------------------------

class PlanoBloqueado(APIException):
    """
    HTTP 403 `{detail, code: "plan_locked", feature}` para um recurso
    bloqueado no plano do usuário (PERM-15). O handler de
    `core/exceptions.py` acrescenta os `extras` ao corpo.
    """
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = 'Este recurso não está disponível no seu plano.'
    default_code = 'plan_locked'

    def __init__(self, chave):
        super().__init__()
        self.extras = {'feature': chave}


def exigir_recurso(usuario, chave):
    """Levanta `PlanoBloqueado` se o recurso `chave` está bloqueado para o usuário."""
    if not acesso(usuario).recurso_liberado(chave):
        raise PlanoBloqueado(chave)


def RecursoLiberado(chave, acoes=None):
    """
    Permissão do DRF que exige o recurso `chave` do catálogo. Com `acoes`,
    vale só para essas ações do ViewSet; as outras seguem liberadas.
    Depois de `IsAuthenticated`, para o anônimo receber 401.
    """
    class _RecursoLiberado(BasePermission):
        def has_permission(self, request, view):
            if not (request.user and request.user.is_authenticated):
                return False
            if acoes is None or getattr(view, 'action', None) in acoes:
                exigir_recurso(request.user, chave)
            return True

    _RecursoLiberado.__name__ = f'RecursoLiberado_{chave}'
    return _RecursoLiberado


class LimiteDoPlano(APIException):
    """
    HTTP 403 `{detail, code: "plan_limit_reached", feature, limit}` para a
    criação além do limite do plano (PERM-16).
    """
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = 'Você atingiu o limite do seu plano.'
    default_code = 'plan_limit_reached'

    def __init__(self, chave, limite):
        super().__init__()
        self.extras = {'feature': chave, 'limit': limite}


def conferir_limite(usuario, chave, quantidade=1, **contexto):
    """
    Chamada na criação de itens: recusa quando o uso atual mais a
    `quantidade` a criar passa do limite do plano; com um item, quando o uso
    já é maior ou igual ao limite. Os itens existentes nunca são apagados nem
    bloqueados por limite (PERM-16, PERM-21). `contexto` leva o que a contagem
    precisa, como o `parent` das subcategorias. A importação completa confere
    as N contas a criar de uma vez (IMPCOMP-27).
    """
    if quantidade <= 0:
        return
    limite = acesso(usuario).limite(chave)
    if limite is None:
        return
    # Trava o usuário até o fim da requisição, para duas criações simultâneas
    # não passarem juntas do limite
    type(usuario).objects.select_for_update().filter(pk=usuario.pk).exists()
    if uso(usuario, chave, **contexto) + quantidade > limite:
        raise LimiteDoPlano(chave, limite)


# Acesso informado ao frontend ----------------------------------------------

# Limites cujo uso depende de um contexto; o /auth/me informa só o limite
LIMITES_POR_CONTEXTO = frozenset({'limite_subcategorias', 'limite_parcelas'})


def contas_ativas_do_plano(usuario):
    """Contas ativas do usuário excluindo cofrinhos de metas."""
    cofrinhos_de_metas = Goal.objects.filter(user=usuario).values('account_id')
    return Account.objects.filter(user=usuario, is_active=True).exclude(
        Q(type='PIGGY_BANK') & Q(pk__in=cofrinhos_de_metas)
    )


class AdequacaoPendente(APIException):
    """HTTP 403 quando o usuário precisa adequar contas/categorias após o trial."""
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = 'Adeque suas contas e categorias ao seu plano atual antes de criar novos registros.'
    default_code = 'downgrade_required'


def exigir_adequacao(usuario):
    if adequacao_necessaria(usuario)['required']:
        raise AdequacaoPendente()


def validar_conta_no_plano(usuario, tipo_conta, ignorar_conta_id=None):
    """
    No plano Comum (`contas_avancadas` desligado), o usuário só pode manter
    1 Carteira (`WALLET`) e 1 Conta Corrente (`CHECKING`), sem outros tipos.
    """
    decisao = acesso(usuario)
    if decisao.livre or decisao.recurso_liberado('contas_avancadas'):
        return
    if tipo_conta not in ('WALLET', 'CHECKING'):
        raise PlanoBloqueado('contas_avancadas')
    qs = contas_ativas_do_plano(usuario).filter(type=tipo_conta)
    if ignorar_conta_id is not None:
        qs = qs.exclude(pk=ignorar_conta_id)
    if qs.exists():
        raise LimiteDoPlano('limite_contas', 1)


def adequacao_necessaria(usuario):
    """
    Verifica se o usuário (ex.: após fim do trial de 14 dias) possui contas ou
    categorias personalizadas ativas acima do permitido no plano atual.
    """
    decisao = acesso(usuario)
    if decisao.livre:
        return {
            'required': False,
            'accounts_required': False,
            'categories_required': False,
            'active_accounts': [],
            'custom_categories_count': 0,
        }

    contas = list(contas_ativas_do_plano(usuario).order_by('created_at'))
    accounts_required = False
    if not decisao.recurso_liberado('contas_avancadas'):
        wallets = sum(1 for c in contas if c.type == 'WALLET')
        checkings = sum(1 for c in contas if c.type == 'CHECKING')
        outros = any(c.type not in ('WALLET', 'CHECKING') for c in contas)
        accounts_required = wallets > 1 or checkings > 1 or outros

    custom_categories_count = 0
    categories_required = False
    if not decisao.recurso_liberado('categorias_customizadas'):
        custom_categories_count = Category.objects.filter(
            user=usuario, is_active=True, is_default=False,
        ).count()
        categories_required = custom_categories_count > 0

    return {
        'required': accounts_required or categories_required,
        'accounts_required': accounts_required,
        'categories_required': categories_required,
        'active_accounts': [
            {'id': str(c.id), 'name': c.name, 'type': c.type, 'balance': str(c.balance)}
            for c in contas
        ] if accounts_required else [],
        'custom_categories_count': custom_categories_count,
    }


def acesso_na_api(usuario):
    """
    O `access` do `/auth/me` (PERM-17): `{is_admin, testing_unlock, plan,
    features: {chave: bool}, limits: {chave: {limit, used}}}`. O frontend
    decide só por ele (PERM-18).
    """
    decisao = acesso(usuario)
    limites = {}
    for trava in CATALOGO.values():
        if trava.tipo != LIMITE:
            continue
        item = {'limit': decisao.limite(trava.chave)}
        if trava.chave not in LIMITES_POR_CONTEXTO:
            item['used'] = uso(usuario, trava.chave)
        limites[trava.chave] = item
    return {
        'is_admin': decisao.is_admin,
        'testing_unlock': decisao.testing_unlock,
        'plan': decisao.plano,
        'effective_plan': decisao.plano_efetivo,
        'trial_active': decisao.trial_active,
        'trial_days_left': decisao.trial_days_left,
        'trial_ends_at': decisao.trial_ends_at.isoformat() if decisao.trial_ends_at else None,
        'downgrade_required': adequacao_necessaria(usuario)['required'],
        'features': {
            trava.chave: decisao.recurso_liberado(trava.chave)
            for trava in CATALOGO.values() if trava.tipo == RECURSO
        },
        'limits': limites,
    }
