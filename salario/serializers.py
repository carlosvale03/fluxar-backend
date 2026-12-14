"""
Entrada da API da gestão do salário (SALARIO-04 a SALARIO-11, SALARIO-14).

As contas, as metas, as categorias e o recebimento só aceitam objetos do
usuário da requisição; um id de outro usuário recebe a mesma mensagem de um
id inexistente (SALARIO-10, AD-010).

A parte com destino num cofrinho que é a conta de uma única meta ativa vira
uma parte com destino nessa meta, no plano salvo e na simulação, para que o
aporte some no valor da meta (SALARIO-76). Com mais de uma meta ativa no
cofrinho, não há como saber qual, e a parte fica com destino na conta.
"""
from decimal import Decimal

from rest_framework import serializers

from accounts.models import Account
from core.fields import (
    CATEGORIA_NAO_ENCONTRADA, CONTA_NAO_ENCONTRADA, META_NAO_ENCONTRADA, PARTE_NAO_ENCONTRADA,
    RECEBIMENTO_NAO_ENCONTRADO, TRANSACAO_NAO_ENCONTRADA,
    OwnedPrimaryKeyRelatedField,
)
from core.valores import CENTAVO, validar_valor_positivo
from goals.models import Goal
from transactions.models import Category, Transaction

from .calculo import contas_do_pote
from .models import (
    CONTA, CONTA_DO_SALARIO, DISPENSAVEL, ESSENCIAL, FIXO, META, ORIGEM_MODELO, ORIGEM_PERSONALIZADO,
    ORIGEM_SOB_MEDIDA, PERCENTUAL, RITMO_ACELERADO, RITMO_CONFORTAVEL, RITMO_EQUILIBRADO, ParteDoPlano,
)

DESTINO_INDISPONIVEL = 'Escolha uma conta ativa ou uma meta ativa.'
SOMA_ACIMA_DE_100 = 'A soma dos percentuais passa de 100%.'
VALOR_FIXO_MINIMO = 'O valor fixo deve ser de pelo menos R$ 0,01.'
PERCENTUAL_FORA_DO_INTERVALO = 'O percentual deve ficar entre 0,01% e 100%.'
CAMPO_OBRIGATORIO = 'Este campo é obrigatório.'
CEM = Decimal('100')
# Previsto e valor esperado do mês (PLANO-10)
VALOR_FORA_DO_INTERVALO = 'Informe um valor entre zero e R$ 9.999.999.999,99.'
VALOR_MAXIMO = Decimal('9999999999.99')
# Escrita no plano de um mês fora do atual e do seguinte (PLANO-25)
MES_NAO_PLANEJAVEL = 'Só o mês atual e o seguinte podem ser planejados.'
SEM_PLANO_DE_DIVISAO = 'Salve um plano de divisão para planejar as partes.'
# Contas do pote (AD-066)
CONTA_REPETIDA = 'A conta {conta} aparece duas vezes no pote.'
CONTAS_SEM_A_PRIMEIRA = 'Escolha a conta que recebe as transferências antes das outras contas do pote.'
# Conta da categoria no pote (AD-068)
CONTA_FORA_DO_POTE = 'Escolha uma das contas do pote.'
# Destino das entradas do mês (AD-066)
ENTRADA_FORA_DA_ESCOLHA = 'O destino é de uma entrada que não está entre as escolhidas.'


def conta_disponivel(conta):
    """Conta que pode receber uma parte: qualquer conta ativa do usuário, cofrinho inclusive (SALARIO-05)."""
    return conta is not None and conta.is_active


def meta_disponivel(meta):
    """Meta que pode receber uma parte: ativa e com cofrinho ativo (SALARIO-05)."""
    return meta is not None and meta.is_active and meta.account is not None and meta.account.is_active


def meta_do_cofrinho(conta):
    """A única meta ativa que tem a conta como cofrinho, ou `None` (SALARIO-76)."""
    if conta is None or conta.type != 'PIGGY_BANK':
        return None
    metas = list(Goal.objects.filter(account=conta, user_id=conta.user_id, is_active=True)[:2])
    return metas[0] if len(metas) == 1 else None


class PlanPartSerializer(serializers.Serializer):
    """
    Uma parte do plano: nome, regra e destino (SALARIO-04, SALARIO-05). O `id`
    opcional é o de uma parte do plano salvo do próprio usuário, que é
    atualizada no lugar (PLANO-05, AD-059).
    """
    id = OwnedPrimaryKeyRelatedField(
        queryset=ParteDoPlano.objects.all(), owner_field='gestao__user', not_found_message=PARTE_NAO_ENCONTRADA,
        allow_null=True, required=False, default=None,
    )
    name = serializers.CharField(max_length=60)
    rule_type = serializers.ChoiceField(choices=[FIXO, PERCENTUAL])
    value = serializers.DecimalField(max_digits=12, decimal_places=2)
    destination_type = serializers.ChoiceField(
        choices=[CONTA, META, CONTA_DO_SALARIO], allow_null=True, required=False, default=None,
    )
    # Inativas entram no queryset para receber a mensagem do destino (SALARIO-11)
    account = OwnedPrimaryKeyRelatedField(
        queryset=Account.objects.all(), not_found_message=CONTA_NAO_ENCONTRADA,
        allow_null=True, required=False, default=None,
    )
    goal = OwnedPrimaryKeyRelatedField(
        queryset=Goal.objects.all(), not_found_message=META_NAO_ENCONTRADA,
        allow_null=True, required=False, default=None,
    )
    reference = serializers.ChoiceField(
        choices=[ESSENCIAL, DISPENSAVEL, ''], allow_blank=True, required=False, default='',
    )
    # As outras contas do pote, além da primeira em `account` (AD-066)
    extra_accounts = OwnedPrimaryKeyRelatedField(
        many=True, queryset=Account.objects.all(), not_found_message=CONTA_NAO_ENCONTRADA,
        required=False, default=list,
    )

    def validate(self, dados):
        erros = {}
        valor = dados['value']
        if dados['rule_type'] == FIXO and valor < CENTAVO:
            erros['value'] = [VALOR_FIXO_MINIMO]
        if dados['rule_type'] == PERCENTUAL and not (CENTAVO <= valor <= CEM):
            erros['value'] = [PERCENTUAL_FORA_DO_INTERVALO]

        destino = dados.get('destination_type')
        if destino == CONTA:
            dados['goal'] = None
            if dados.get('account') is None:
                erros['account'] = [CAMPO_OBRIGATORIO]
            elif not conta_disponivel(dados['account']):
                erros['account'] = [DESTINO_INDISPONIVEL]
            elif (meta := meta_do_cofrinho(dados['account'])) is not None:
                # O cofrinho de uma meta: a parte vai para a meta (SALARIO-76)
                dados['destination_type'], dados['account'], dados['goal'] = META, None, meta
        elif destino == META:
            dados['account'] = None
            if dados.get('goal') is None:
                erros['goal'] = [CAMPO_OBRIGATORIO]
            elif not meta_disponivel(dados['goal']):
                erros['goal'] = [DESTINO_INDISPONIVEL]
        else:
            dados['account'] = dados['goal'] = None
        extras = dados.get('extra_accounts') or []
        if extras and 'account' not in erros:
            erro_das_extras = self._conferir_extras(dados.get('destination_type'), dados.get('account'), extras)
            if erro_das_extras:
                erros['extra_accounts'] = [erro_das_extras]
        if erros:
            raise serializers.ValidationError(erros)
        return dados

    @staticmethod
    def _conferir_extras(destino, primeira, extras):
        """
        As contas a mais só valem com a primeira conta escolhida, ativas e sem
        repetir no pote (AD-066). Devolve a mensagem do primeiro erro.
        """
        if destino != CONTA:
            return CONTAS_SEM_A_PRIMEIRA
        vistas = {primeira.pk}
        for conta in extras:
            if not conta_disponivel(conta):
                return DESTINO_INDISPONIVEL
            if conta.pk in vistas:
                return CONTA_REPETIDA.format(conta=conta.name)
            vistas.add(conta.pk)
        return None


def soma_dos_percentuais(partes):
    return sum((p['value'] for p in partes if p['rule_type'] == PERCENTUAL), Decimal('0'))


def conferir_soma(partes):
    """Recusa com 400 `{detail}` os percentuais que passam de 100% (SALARIO-08)."""
    if soma_dos_percentuais(partes) > CEM:
        raise serializers.ValidationError({'detail': SOMA_ACIMA_DE_100})


class PlanSerializer(serializers.Serializer):
    """O plano inteiro, com as partes na ordem e as categorias de salário."""
    parts = PlanPartSerializer(many=True)
    # Só categorias de receita ativas do usuário (SALARIO-14)
    salary_categories = OwnedPrimaryKeyRelatedField(
        many=True, queryset=Category.objects.filter(type='INCOME', is_active=True),
        not_found_message=CATEGORIA_NAO_ENCONTRADA, required=False,
    )
    plan_origin = serializers.ChoiceField(
        choices=[ORIGEM_SOB_MEDIDA, ORIGEM_MODELO, ORIGEM_PERSONALIZADO, ''],
        allow_null=True, allow_blank=True, required=False,
    )
    pace = serializers.ChoiceField(
        choices=[RITMO_CONFORTAVEL, RITMO_EQUILIBRADO, RITMO_ACELERADO, ''],
        allow_null=True, allow_blank=True, required=False,
    )


class SalaryCategoriesSerializer(serializers.Serializer):
    """Só as categorias de salário, sem o plano (SALARIO-14)."""
    salary_categories = OwnedPrimaryKeyRelatedField(
        many=True, queryset=Category.objects.filter(type='INCOME', is_active=True),
        not_found_message=CATEGORIA_NAO_ENCONTRADA,
    )

class SimulateSerializer(serializers.Serializer):
    """Simulação: o valor e, opcionalmente, as partes ainda não salvas (SALARIO-13)."""
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, validators=[validar_valor_positivo])
    parts = PlanPartSerializer(many=True, required=False)


class AdjustmentsField(serializers.DictField):
    """`{part_id: valor}` com valores de zero para cima e duas casas (SALARIO-30)."""
    child = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0'))


class OutflowsField(serializers.DictField):
    """
    `{id da saída: id da parte | null | [{"part": id da parte, "amount":
    "400.00"}]}` (SALARIO-66, AD-065). Os ids, os valores e a soma da
    repartição são conferidos contra a lista de saídas e o plano em
    `salario.saidas.escolhidas`, para que um id malformado receba a mesma
    mensagem de um inexistente (SALARIO-69).
    """
    child = serializers.JSONField(allow_null=True)


class DivisionPreviewSerializer(serializers.Serializer):
    """Revisão de um recebimento (SALARIO-29, SALARIO-30, SALARIO-40, SALARIO-64)."""
    receipt = OwnedPrimaryKeyRelatedField(
        queryset=Transaction.objects.all(), not_found_message=RECEBIMENTO_NAO_ENCONTRADO,
    )
    adjustments = AdjustmentsField(required=False, default=dict)
    # Sem `outflows`, nenhuma saída é descontada (a menos que `auto_suggest_outflows=True`)
    outflows = OutflowsField(required=False, allow_null=True, default=dict)
    auto_suggest_outflows = serializers.BooleanField(required=False, default=False)


class DivisionCreateSerializer(DivisionPreviewSerializer):
    """
    Geração: a revisão mais a chave da tentativa (SALARIO-37, AD-007) e,
    opcionalmente, o total mostrado na revisão (SALARIO-74) e `plan_updated_at`.
    """
    idempotency_key = serializers.UUIDField(required=False, allow_null=True, default=None)
    expected_total = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True, default=None,
    )
    plan_updated_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


def campo_de_valor_do_plano(**kwargs):
    """
    Valor de zero a R$ 9.999.999.999,99 com duas casas: o negativo e o que
    passa do limite recebem a mesma mensagem no campo (PLANO-10).
    """
    mensagens = {chave: VALOR_FORA_DO_INTERVALO for chave in ('min_value', 'max_value', 'max_digits', 'max_whole_digits')}
    return serializers.DecimalField(
        max_digits=20, decimal_places=2, min_value=Decimal('0'), max_value=VALOR_MAXIMO,
        error_messages=mensagens, **kwargs,
    )


def campo_de_categoria_do_plano():
    """Uma categoria principal de despesa ativa do usuário (AD-010)."""
    return OwnedPrimaryKeyRelatedField(
        queryset=Category.objects.filter(type='EXPENSE', is_active=True, parent__isnull=True),
        not_found_message=CATEGORIA_NAO_ENCONTRADA,
    )


class CategoryPartSerializer(serializers.Serializer):
    """
    A parte de uma categoria principal de despesa ativa; `part` nulo é "Sem
    parte" (PLANO-04). Categoria e parte só do usuário (AD-010).
    """
    category = campo_de_categoria_do_plano()
    part = OwnedPrimaryKeyRelatedField(
        queryset=ParteDoPlano.objects.all(), owner_field='gestao__user', not_found_message=PARTE_NAO_ENCONTRADA,
        allow_null=True,
    )
    # A conta da categoria no pote (AD-068): opcional; nula é a primeira conta
    account = OwnedPrimaryKeyRelatedField(
        queryset=Account.objects.all(), owner_field='user', not_found_message=CONTA_NAO_ENCONTRADA,
        allow_null=True, required=False,
    )

    def validate(self, attrs):
        conta = attrs.get('account')
        if conta is not None:
            parte = attrs.get('part')
            contas = contas_do_pote(parte) if parte is not None and parte.tipo_de_destino == CONTA else []
            if str(conta.pk) not in contas:
                raise serializers.ValidationError({'account': [CONTA_FORA_DO_POTE]})
        return attrs


class CategoryPartBulkSerializer(serializers.Serializer):
    """Atualização em lote das partes/contas de várias categorias (poucos cliques)."""
    items = CategoryPartSerializer(many=True)
    year = serializers.IntegerField(min_value=2000, max_value=9999, required=False)
    month = serializers.IntegerField(min_value=1, max_value=12, required=False)

    def validate(self, attrs):
        if ('year' in attrs) != ('month' in attrs):
            raise serializers.ValidationError({'detail': 'Informe year e month juntos.'})
        return attrs


class MonthSerializer(serializers.Serializer):
    """O mês de um plano: `year` e `month` (PLANO-25)."""
    year = serializers.IntegerField(min_value=2000, max_value=9999)
    month = serializers.IntegerField(min_value=1, max_value=12)


class MonthQuerySerializer(MonthSerializer):
    """O mês lido pelo `GET`; sem ele, vale o mês atual."""
    year = serializers.IntegerField(min_value=2000, max_value=9999, required=False)
    month = serializers.IntegerField(min_value=1, max_value=12, required=False)


class MonthPlanSerializer(MonthSerializer):
    """O valor esperado do mês, usado como total sem salário nem histórico (PLANO-17); nulo apaga."""
    expected_amount = campo_de_valor_do_plano(allow_null=True)


class MonthIncomesSerializer(MonthSerializer):
    """
    As entradas escolhidas para o mês (PMES-03): só receitas do usuário, sem
    ajuste de saldo; as demais recebem a mensagem de inexistente (AD-010).
    Lista vazia apaga a escolha (Edge Cases).
    """
    transactions = OwnedPrimaryKeyRelatedField(
        many=True, queryset=Transaction.objects.filter(type='INCOME', is_balance_adjustment=False),
        not_found_message=TRANSACAO_NAO_ENCONTRADA,
    )
    # `{id da receita: id do pote | null}`; null é "Dividir entre os potes" (AD-066)
    destinations = serializers.DictField(
        child=serializers.JSONField(allow_null=True), required=False, default=dict,
    )

    def validate(self, dados):
        """
        Cada destino é de uma das receitas enviadas e aponta para um pote do
        plano do usuário ou é nulo (AD-066, AD-010). Devolve em
        `destinations` `{id da receita: ParteDoPlano | None}`.
        """
        enviadas = {str(t.pk) for t in dados['transactions']}
        usuario = self.context['request'].user
        potes = {str(p.pk): p for p in ParteDoPlano.objects.filter(gestao__user=usuario)}
        destinos = {}
        for chave, valor in dados.get('destinations', {}).items():
            if str(chave) not in enviadas:
                raise serializers.ValidationError({'destinations': [ENTRADA_FORA_DA_ESCOLHA]})
            if valor in (None, ''):
                destinos[str(chave)] = None
            elif isinstance(valor, (str, int)) and not isinstance(valor, bool) and str(valor) in potes:
                destinos[str(chave)] = potes[str(valor)]
            else:
                raise serializers.ValidationError({'destinations': [PARTE_NAO_ENCONTRADA]})
        dados['destinations'] = destinos
        return dados


class IncomeDestinationSerializer(MonthSerializer):
    """O destino de uma entrada do mês: um pote do usuário ou nulo, "Dividir entre os potes" (AD-066)."""
    part = OwnedPrimaryKeyRelatedField(
        queryset=ParteDoPlano.objects.all(), owner_field='gestao__user', not_found_message=PARTE_NAO_ENCONTRADA,
        allow_null=True,
    )


class ForecastSerializer(MonthSerializer):
    """O previsto de uma categoria só naquele mês (PLANO-24); no aplicado, o limite da Rota (AD-058)."""
    category = campo_de_categoria_do_plano()
    value = campo_de_valor_do_plano()


class PlannedExpenseSerializer(MonthSerializer):
    """Um gasto que só acontece naquele mês: descrição, categoria e valor maior que zero (PLANO-35, PLANO-36)."""
    description = serializers.CharField(max_length=120, error_messages={'blank': CAMPO_OBRIGATORIO})
    category = campo_de_categoria_do_plano()
    value = serializers.DecimalField(max_digits=12, decimal_places=2, validators=[validar_valor_positivo])


class RepeatSerializer(MonthSerializer):
    """
    "Não repete mais" de um gasto que se repete (AD-069): a chave dele, a
    categoria principal e `repeats` (falso dispensa; verdadeiro desfaz).
    """
    key = serializers.CharField(max_length=255, error_messages={'blank': CAMPO_OBRIGATORIO})
    category = campo_de_categoria_do_plano()
    repeats = serializers.BooleanField()


class MonthAccountsSerializer(MonthSerializer):
    """
    O dinheiro em conta no comprometido (AD-070): `show` liga ou desliga a
    soma; `accounts`, quando vem, são as contas ativas do usuário que entram
    nela (AD-010).
    """
    show = serializers.BooleanField()
    accounts = serializers.ListField(
        child=OwnedPrimaryKeyRelatedField(
            queryset=Account.objects.filter(is_active=True), not_found_message=CONTA_NAO_ENCONTRADA,
        ),
        required=False,
    )


def conferir_mes(dados, planejaveis):
    """Recusa com 400 `{detail}` a escrita num mês que não é o atual nem o seguinte (PLANO-25)."""
    if (dados['year'], dados['month']) not in planejaveis:
        raise serializers.ValidationError({'detail': MES_NAO_PLANEJAVEL})


class ColdStartSerializer(serializers.Serializer):
    """As 3 perguntas rápidas para montar o plano Sob medida sem histórico."""
    priority = serializers.ChoiceField(choices=['debt', 'emergency', 'goals', 'invest'])
    income_stability = serializers.ChoiceField(choices=['stable', 'mixed', 'variable'])
    fixed_weight = serializers.ChoiceField(choices=['low', 'medium', 'high'])


class SmartPlanPreviewSerializer(serializers.Serializer):
    """Entrada do `POST /salary/smart-plan/preview/`."""
    pace = serializers.ChoiceField(
        choices=[RITMO_CONFORTAVEL, RITMO_EQUILIBRADO, RITMO_ACELERADO],
        required=False, default=RITMO_EQUILIBRADO,
    )
    monthly_income = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True, default=None,
        validators=[validar_valor_positivo],
    )
    cold_start = ColdStartSerializer(required=False, allow_null=True, default=None)


class SmartPlanApplySerializer(SmartPlanPreviewSerializer):
    """Entrada do `POST /salary/smart-plan/apply/`."""
    parts_override = PlanPartSerializer(many=True, required=False, allow_null=True, default=None)
    year = serializers.IntegerField(min_value=2000, max_value=9999, required=False)
    month = serializers.IntegerField(min_value=1, max_value=12, required=False)

    def validate(self, attrs):
        if ('year' in attrs) != ('month' in attrs):
            raise serializers.ValidationError({'detail': 'Informe year e month juntos.'})
        return attrs


class InsightApplySerializer(serializers.Serializer):
    """Entrada do `POST /salary/insights/apply/`."""
    insight_id = serializers.CharField(max_length=160)
    scope = serializers.ChoiceField(
        choices=['plan_only', 'plan_and_current_month'],
        required=False, default='plan_and_current_month',
    )
    year = serializers.IntegerField(min_value=2000, max_value=9999, required=False)
    month = serializers.IntegerField(min_value=1, max_value=12, required=False)

    def validate(self, attrs):
        if ('year' in attrs) != ('month' in attrs):
            raise serializers.ValidationError({'detail': 'Informe year e month juntos.'})
        return attrs


class InsightDismissSerializer(serializers.Serializer):
    """Entrada do `POST /salary/insights/dismiss/`."""
    insight_id = serializers.CharField(max_length=160)
