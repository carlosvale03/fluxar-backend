"""
Rotas da gestão do salário, todas travadas pelo recurso `gestao_do_salario`
(SALARIO-16, PERM-15). As do planejamento das partes exigem também o recurso
`orcamentos`, porque o plano do mês vira as Rotas (PLANO-31).
"""
import uuid
from types import SimpleNamespace

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import permissions, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.filtros import ParametrosConhecidosMixin
from core.travas import RecursoLiberado
from core.valores import dinheiro
from reports import regras

from . import divisao, entradas, insights, inteligencia, padroes, planejamento, plano
from .calculo import dividir
from .models import CategoriaNaParte, DivisaoDoSalario, GastoPlanejado
from .modelos import MODELOS, REGRA_DOS_MODELOS
from .referencias import referencias
from .serializers import (
    SEM_PLANO_DE_DIVISAO, CategoryPartBulkSerializer, CategoryPartSerializer, DivisionCreateSerializer, DivisionPreviewSerializer,
    ForecastSerializer, IncomeDestinationSerializer, InsightApplySerializer, InsightDismissSerializer, MonthIncomesSerializer,
    MonthPlanSerializer, MonthQuerySerializer, MonthSerializer, PlannedExpenseSerializer,
    MonthAccountsSerializer, PlanSerializer, RepeatSerializer, SalaryCategoriesSerializer, SimulateSerializer,
    SmartPlanApplySerializer, SmartPlanPreviewSerializer, conferir_mes, conferir_soma,
)

PERMISSOES = [permissions.IsAuthenticated, RecursoLiberado('gestao_do_salario')]
PERMISSOES_DO_PLANEJAMENTO = PERMISSOES + [RecursoLiberado('orcamentos')]
SO_DESFAZIVEIS = 'Use undoable=true: só as divisões que ainda podem ser desfeitas são listadas.'


def validar(classe, request):
    """
    Valida `request.data` com o serializer e devolve os dados validados. Os
    erros das partes vêm na posição de cada parte, com `{}` nas partes sem
    erro: `{"parts": [{}, {"value": [...]}]}`.
    """
    serializer = classe(data=request.data, context={'request': request})
    if serializer.is_valid():
        return serializer.validated_data
    erros = dict(serializer.errors)
    partes = erros.get('parts')
    if isinstance(partes, dict):
        enviadas = request.data.get('parts') if hasattr(request.data, 'get') else None
        tamanho = len(enviadas) if isinstance(enviadas, list) else max(partes) + 1
        erros['parts'] = [partes.get(posicao, {}) for posicao in range(tamanho)]
    raise ValidationError(erros)


def parte_da_requisicao(dados):
    """Uma parte validada pelo `PlanPartSerializer`, no formato que `dividir` lê."""
    conta, meta = dados.get('account'), dados.get('goal')
    return SimpleNamespace(
        id=None, nome=dados['name'], tipo_de_regra=dados['rule_type'], valor=dados['value'],
        tipo_de_destino=dados.get('destination_type'), conta=conta, meta=meta,
        conta_id=conta.pk if conta is not None else None, meta_id=meta.pk if meta is not None else None,
    )


class SalaryModelsView(APIView):
    """`GET /salary/models/`: os modelos com a obra de origem e as partes (SALARIO-01, SALARIO-02)."""
    permission_classes = PERMISSOES

    def get(self, request):
        return Response([
            {
                'code': modelo.codigo,
                'name': modelo.nome,
                'author': modelo.autor,
                'book': modelo.obra,
                'parts': [
                    {
                        'name': parte.nome,
                        'rule_type': REGRA_DOS_MODELOS,
                        'value': dinheiro(parte.percentual),
                        'destination_type': parte.tipo_de_destino,
                        'reference': parte.referencia,
                    }
                    for parte in modelo.partes
                ],
            }
            for modelo in MODELOS
        ])


class SalaryPlanView(APIView):
    """`GET` e `PUT /salary/plan/`: o plano único do usuário (SALARIO-04 a SALARIO-12, SALARIO-14)."""
    permission_classes = PERMISSOES

    def get(self, request):
        return Response(plano.plano_em_json(request.user))

    def put(self, request):
        dados = validar(PlanSerializer, request)
        conferir_soma(dados['parts'])
        origem = dados.get('plan_origin')
        ritmo = dados.get('pace')
        plano.salvar_plano(
            request.user, dados['parts'], dados.get('salary_categories'),
            origem='' if 'plan_origin' in dados and origem is None else origem,
            ritmo='' if 'pace' in dados and ritmo is None else ritmo,
        )
        return Response(plano.plano_em_json(request.user))



class SalaryCategoriesView(APIView):
    """
    `PUT /salary/categories/`: grava só as categorias de salário, sem mexer no
    plano (SALARIO-14). Devolve o plano, como o `GET /salary/plan/`.
    """
    permission_classes = PERMISSOES

    def put(self, request):
        dados = validar(SalaryCategoriesSerializer, request)
        plano.salvar_categorias(request.user, dados['salary_categories'])
        return Response(plano.plano_em_json(request.user))

class SalarySimulateView(APIView):
    """
    `POST /salary/simulate/`: a divisão de um valor pelas partes enviadas ou
    pelo plano salvo, sem gravar nada (SALARIO-13). Só com `amount`, vale o
    plano salvo como está, sem conferir os destinos: um destino que deixou de
    estar ativo só é recusado na geração (SALARIO-42). As partes enviadas
    passam pelas mesmas validações do plano. A parte que fica na conta do
    salário nunca gera transação (SALARIO-34).
    """
    permission_classes = PERMISSOES

    def post(self, request):
        dados = validar(SimulateSerializer, request)
        valor = dados['amount']
        if 'parts' in dados:
            conferir_soma(dados['parts'])
            partes = [parte_da_requisicao(p) for p in dados['parts']]
        else:
            partes = plano.partes_do_plano(request.user)
        resultado = dividir(valor, partes)
        return Response({
            'amount': dinheiro(valor),
            'items': [plano.item_em_json(item) for item in resultado.itens],
            'total': dinheiro(resultado.total),
            'free': dinheiro(resultado.livre),
        })


class SalaryPendingView(APIView):
    """`GET /salary/pending/`: os salários do mês atual e do anterior ainda não divididos (SALARIO-24)."""
    permission_classes = PERMISSOES

    def get(self, request):
        return Response([divisao.recebimento_em_json(t) for t in divisao.pendentes(request.user)])


class SalaryDivisionPreviewView(APIView):
    """
    `POST /salary/divisions/preview/`: a revisão da divisão, sem gravar nada
    (SALARIO-29, SALARIO-30), com as saídas desde o recebimento e a parte
    sugerida para cada uma (SALARIO-64, SALARIO-65).
    """
    permission_classes = PERMISSOES

    def post(self, request):
        dados = validar(DivisionPreviewSerializer, request)
        return Response(divisao.revisar(
            request.user, dados['receipt'], dados['adjustments'], dados['outflows'],
            auto_suggest_outflows=dados['auto_suggest_outflows'],
        ))


class SalaryDivisionsView(ParametrosConhecidosMixin, APIView):
    """
    `GET /salary/divisions/?undoable=true`: as divisões que ainda podem ser
    desfeitas, da mais recente para a mais antiga, para a tela oferecer o
    desfazer depois de fechado o resultado (SALARIO-45, SALARIO-49). O
    parâmetro é obrigatório: a rota não lista as demais divisões.

    `POST /salary/divisions/`: gera as transações da divisão de uma vez
    (SALARIO-32 a SALARIO-43). A repetição da mesma `idempotency_key`
    devolve a divisão já gravada, também com 201 (SALARIO-37); a de uma
    divisão desfeita recebe 409 (SALARIO-79). Com `expected_total`, o total
    da revisão, um total recalculado diferente recebe 400 (SALARIO-74).
    """
    permission_classes = PERMISSOES
    parametros_permitidos = frozenset({'undoable'})

    def get(self, request):
        if request.query_params.get('undoable') != 'true':
            raise ValidationError({'undoable': [SO_DESFAZIVEIS]})
        return Response([divisao.divisao_em_json(registro) for registro in divisao.desfaziveis(request.user)])

    def post(self, request):
        # A repetição responde antes da validação: o recebimento pode ter
        # sido excluído depois da primeira resposta
        chave = request.data.get('idempotency_key') if hasattr(request.data, 'get') else None
        try:
            chave = uuid.UUID(str(chave)) if chave not in (None, '') else None
        except ValueError:
            chave = None
        if chave is not None:
            anterior = DivisaoDoSalario.objects.filter(user=request.user, chave=chave).first()
            if anterior is not None and str(anterior.recebimento_ref) == str(request.data.get('receipt')):
                # A chave de uma divisão desfeita não a devolve como gerada (SALARIO-79)
                if anterior.desfeita_em is not None:
                    raise divisao.DivisaoDesfeita()
                return Response(divisao.divisao_em_json(anterior), status=status.HTTP_201_CREATED)

        dados = validar(DivisionCreateSerializer, request)
        registro, _ = divisao.gerar(
            request.user, dados['receipt'].pk, dados['idempotency_key'], dados['adjustments'], dados['outflows'],
            total_esperado=dados['expected_total'], plan_updated_at=dados['plan_updated_at'],
        )
        return Response(divisao.divisao_em_json(registro), status=status.HTTP_201_CREATED)


class SalaryDivisionDetailView(APIView):
    """`GET /salary/divisions/<id>/`: a divisão com as transações geradas (SALARIO-44, SALARIO-45)."""
    permission_classes = PERMISSOES

    def get(self, request, pk):
        registro = get_object_or_404(DivisaoDoSalario, pk=pk, user=request.user)
        return Response(divisao.divisao_em_json(registro))


class SalaryReferencesView(APIView):
    """`GET /salary/references/`: o comprometido no mês e as médias do histórico (SALARIO-52, SALARIO-53, SALARIO-56)."""
    permission_classes = PERMISSOES

    def get(self, request):
        return Response(referencias(request.user))


class SalaryDivisionUndoView(APIView):
    """`POST /salary/divisions/<id>/undo/`: desfaz a divisão inteira em até 7 dias (SALARIO-46 a SALARIO-51)."""
    permission_classes = PERMISSOES

    def post(self, request, pk):
        registro = divisao.desfazer(request.user, pk)
        return Response(divisao.divisao_em_json(registro))


def mes_da_consulta(request):
    """`(ano, mes)` de `?year=&month=`; sem eles, o mês atual."""
    serializer = MonthQuerySerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    ano, mes = regras.mes_atual()
    return serializer.validated_data.get('year', ano), serializer.validated_data.get('month', mes)


class SpendingPatternsView(ParametrosConhecidosMixin, APIView):
    """
    `GET /salary/spending-patterns/?year=&month=`: a média de cada categoria
    no mês planejado, com os meses que a formam e o pote, só para consulta
    (PMES-54). Gravar, excluir e recusar padrão não existem mais (PMES-55).
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO
    parametros_permitidos = frozenset({'year', 'month'})

    def get(self, request):
        return Response(padroes.consulta(request.user, *mes_da_consulta(request)))


def _mes_opcional(request):
    """Lê `(year, month)` opcionais do corpo ou da query; `None` se nenhum veio."""
    bruto = {}
    for campo in ('year', 'month'):
        if hasattr(request.data, 'get') and campo in request.data and request.data.get(campo) is not None:
            bruto[campo] = request.data.get(campo)
        elif campo in request.query_params:
            bruto[campo] = request.query_params.get(campo)
    if not bruto:
        return None
    serializer = MonthSerializer(data=bruto)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data['year'], serializer.validated_data['month']


class CategoryPartsView(APIView):
    """
    `PUT /salary/category-parts/`: grava a parte de uma categoria com
    `{category, part}`, `part` nulo para "Fora dos potes"; a escolha vale
    para todos os meses (PLANO-04, PMES-20). O `account` opcional é a conta
    da categoria no pote (AD-068): uma das contas dele, ou nulo para a
    primeira; fora do pote, 400. Sem `account`, mudar de pote zera a conta.
    Com `year` e `month` opcionais, devolve também `month_plan`.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def put(self, request):
        dados = validar(CategoryPartSerializer, request)
        mes = _mes_opcional(request)
        parte = dados['part']
        extra = {'conta': dados['account']} if 'account' in dados else {}
        planejamento.mover(request.user, dados['category'], parte, **extra)
        gravada = CategoriaNaParte.objects.get(gestao__user=request.user, categoria=dados['category'])
        corpo = {
            'category': str(dados['category'].pk), 'part': str(parte.pk) if parte else None,
            'account': str(gravada.conta_id) if gravada.conta_id else None,
        }
        if mes is not None:
            corpo['month_plan'] = planejamento.montar(request.user, *mes)
        return Response(corpo)


class CategoryPartsBulkView(APIView):
    """
    `PUT /salary/category-parts/bulk/`: move várias categorias de uma vez em
    `{items: [{category, part, account?}], year?, month?}` dentro de uma
    transação atômica.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def put(self, request):
        dados = validar(CategoryPartBulkSerializer, request)
        itens = dados['items']
        with transaction.atomic():
            for item in itens:
                extra = {'conta': item['account']} if 'account' in item else {}
                planejamento.mover(request.user, item['category'], item['part'], **extra)
        corpo = {'updated': len(itens)}
        if 'year' in dados and 'month' in dados:
            corpo['month_plan'] = planejamento.montar(request.user, dados['year'], dados['month'])
        return Response(corpo)


class SalaryInsightsView(APIView):
    """`GET /salary/insights/`: sugestões de recalibração aprendidas pelo motor contínuo."""
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def get(self, request):
        return Response(insights.listar_insights(request.user))


class SalaryInsightApplyView(APIView):
    """
    `POST /salary/insights/apply/`: aplica uma sugestão de recalibração em 1 clique,
    recalculada server-side preservando os IDs das partes e o mapa de categorias.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request):
        dados = validar(InsightApplySerializer, request)
        corpo = insights.aplicar_insight(request.user, dados['insight_id'], scope=dados['scope'])
        if 'year' in dados and 'month' in dados:
            mp = planejamento.montar(request.user, dados['year'], dados['month'])
            mp['insights'] = corpo['insights']
            corpo['month_plan'] = mp
        return Response(corpo)


class SalaryInsightDismissView(APIView):
    """`POST /salary/insights/dismiss/`: dispensa uma sugestão com cooldown de 60 dias."""
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request):
        dados = validar(InsightDismissSerializer, request)
        return Response(insights.dispensar_insight(request.user, dados['insight_id']))


class CategoryPartsAcceptSuggestionsView(APIView):
    """
    `POST /salary/category-parts/accept-suggestions/`: grava o pote sugerido
    de todas as categorias "A distribuir" que têm sugestão e devolve
    `{accepted}` (PMES-18). Com `year` e `month` opcionais, inclui `month_plan`.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request):
        mes = _mes_opcional(request)
        aceitas = planejamento.aceitar_sugestoes(request.user)
        corpo = {'accepted': aceitas}
        if mes is not None:
            corpo['month_plan'] = planejamento.montar(request.user, *mes)
        return Response(corpo)


class MonthPlanWizardView(APIView):
    """
    `POST /salary/month-plan/wizard/`: conclui o assistente da primeira vez,
    em "Fazer depois" ou no último passo, e devolve `{first_time: false}`
    (PMES-44, PMES-45).
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request):
        planejamento.concluir_assistente(request.user)
        return Response({'first_time': False})


class MonthPlanView(ParametrosConhecidosMixin, APIView):
    """
    `GET /salary/month-plan/?year=&month=&include=undoable_divisions`: o plano de
    qualquer mês, por padrão o atual (PLANO-14 a PLANO-25, PLANO-32 a PLANO-34).

    `PUT /salary/month-plan/`: grava o valor esperado do mês com `{year,
    month, expected_amount}` (PLANO-17), só no mês atual e no seguinte
    (PLANO-25). Devolve o plano do mês, como o `GET`.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO
    parametros_permitidos = frozenset({'year', 'month', 'include'})

    def get(self, request):
        serializer = MonthQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        incluir_bruto = request.query_params.get('include') or ''
        tokens = [t.strip() for t in incluir_bruto.split(',') if t.strip()]
        permitidos = {'undoable_divisions', 'insights'}
        desconhecidos = [t for t in tokens if t not in permitidos]
        if desconhecidos:
            raise ValidationError({'include': ['Valor inválido. Use undoable_divisions e/ou insights.']})
        incluir = set(tokens)
        ano, mes = regras.mes_atual()
        ano = serializer.validated_data.get('year', ano)
        mes = serializer.validated_data.get('month', mes)
        corpo = planejamento.montar(request.user, ano, mes)
        if 'undoable_divisions' in incluir:
            corpo['undoable_divisions'] = [divisao.divisao_em_json(r) for r in divisao.desfaziveis(request.user)]
        if 'insights' in incluir:
            corpo['insights'] = insights.listar_insights(request.user)
        return Response(corpo)

    def put(self, request):
        dados = validar(MonthPlanSerializer, request)
        conferir_mes(dados, planejamento.meses_planejaveis())
        planejamento.informar_valor_esperado(request.user, dados['year'], dados['month'], dados['expected_amount'])
        return Response(planejamento.montar(request.user, dados['year'], dados['month']))


class MonthPlanIncomesView(ParametrosConhecidosMixin, APIView):
    """
    `GET /salary/month-plan/incomes/?year=&month=`: a janela do mês e as
    receitas dela com `selected`, `suggested` e `used_in`, por padrão do mês
    atual (PMES-01, PMES-04 a PMES-06).

    `PUT /salary/month-plan/incomes/`: confirma as entradas do mês com
    `{year, month, transactions, destinations?}` (PMES-03), só no mês atual
    e no seguinte (PMES-14). A receita que já conta em outro mês recebe 400
    (PMES-04). `destinations` é `{id da receita: id do pote | null}`; a
    entrada fora dele fica com o destino que tinha ou com a sugestão
    (AD-066). Devolve o plano do mês, como o `GET /salary/month-plan/`.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO
    parametros_permitidos = frozenset({'year', 'month'})

    def get(self, request):
        serializer = MonthQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        ano, mes = regras.mes_atual()
        ano = serializer.validated_data.get('year', ano)
        mes = serializer.validated_data.get('month', mes)
        inicio, fim = entradas.janela(ano, mes)
        return Response({
            'window': {'start': inicio.isoformat(), 'end': fim.isoformat()},
            'incomes': entradas.listagem(request.user, ano, mes),
        })

    def put(self, request):
        dados = mes_planejavel(request, MonthIncomesSerializer)
        entradas.confirmar(
            request.user, dados['year'], dados['month'], dados['transactions'], dados['destinations'],
        )
        return Response(planejamento.montar(request.user, dados['year'], dados['month']))


class MonthPlanIncomesConfirmSuggestedView(APIView):
    """
    `POST /salary/month-plan/incomes/confirm-suggested/`: confirma as entradas
    sugeridas do mês com `{year, month}` em 1 clique e devolve o plano do mês.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request):
        dados = mes_planejavel(request, MonthSerializer)
        ano, mes = dados['year'], dados['month']
        if not entradas.escolhidas(request.user, ano, mes):
            sugestoes = entradas.sugeridas(request.user, ano, mes)
            if sugestoes:
                entradas.confirmar(request.user, ano, mes, sugestoes, {})
        return Response(planejamento.montar(request.user, ano, mes))


class MonthPlanIncomeDestinationView(APIView):
    """
    `PUT /salary/month-plan/incomes/<id>/destination/`: troca o destino de
    uma entrada do mês com `{year, month, part}`, `part` nulo para "Dividir
    entre os potes" (AD-066), só no mês atual e no seguinte (PLANO-25). A
    receita que não é entrada do mês recebe 404. Devolve o plano do mês.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def put(self, request, transaction_id):
        dados = mes_planejavel(request, IncomeDestinationSerializer)
        if not entradas.trocar_destino(request.user, dados['year'], dados['month'], transaction_id, dados['part']):
            raise Http404
        return Response(planejamento.montar(request.user, dados['year'], dados['month']))


def mes_planejavel(request, classe):
    """Os dados validados de uma escrita no plano do mês, só no atual e no seguinte (PLANO-25)."""
    dados = validar(classe, request)
    conferir_mes(dados, planejamento.meses_planejaveis())
    return dados


class MonthPlanForecastView(APIView):
    """
    `PUT /salary/month-plan/forecast/`: grava o previsto de uma categoria com
    `{year, month, category, value}` só naquele mês, sem mudar a média dos
    meses seguintes (PLANO-24, PMES-39); no plano aplicado, grava o limite da Rota, e zero exclui a
    Rota (AD-058, PLANO-30). Devolve o plano do mês.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def put(self, request):
        dados = mes_planejavel(request, ForecastSerializer)
        planejamento.ajustar(request.user, dados['year'], dados['month'], dados['category'], dados['value'])
        return Response(planejamento.montar(request.user, dados['year'], dados['month']))


class MonthPlanApplyView(APIView):
    """
    `POST /salary/month-plan/apply/`: grava as Rotas do mês com `{year,
    month}` (PLANO-26 a PLANO-28, PLANO-30). Aplicar de novo deixa as Rotas
    iguais. Sem plano de divisão salvo, 400. Devolve o plano do mês, aplicado.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request):
        dados = mes_planejavel(request, MonthSerializer)
        gestao = plano.gestao_de(request.user)
        if gestao is None or not gestao.plano_salvo:
            raise ValidationError({'detail': SEM_PLANO_DE_DIVISAO})
        planejamento.aplicar(request.user, dados['year'], dados['month'])
        return Response(planejamento.montar(request.user, dados['year'], dados['month']))


class MonthPlanPlannedView(APIView):
    """
    `POST /salary/month-plan/planned/`: inclui um gasto só daquele mês com
    `{year, month, description, category, value}` (PLANO-35, PLANO-36).
    Devolve 201 com o plano do mês.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request):
        dados = mes_planejavel(request, PlannedExpenseSerializer)
        planejamento.incluir_planejado(
            request.user, dados['year'], dados['month'], dados['category'], dados['description'], dados['value'],
        )
        return Response(
            planejamento.montar(request.user, dados['year'], dados['month']), status=status.HTTP_201_CREATED,
        )


class MonthPlanPlannedDetailView(APIView):
    """
    `DELETE /salary/month-plan/planned/<id>/`: exclui o gasto planejado e o
    tira do previsto e, no aplicado, da Rota (PLANO-37). O de outro usuário
    recebe 404 (AD-010). Devolve o plano do mês do gasto.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def delete(self, request, pk):
        gasto = get_object_or_404(GastoPlanejado, pk=pk, plano__gestao__user=request.user)
        ano, mes = gasto.plano.ano, gasto.plano.mes
        conferir_mes({'year': ano, 'month': mes}, planejamento.meses_planejaveis())
        planejamento.excluir_planejado(request.user, gasto)
        return Response(planejamento.montar(request.user, ano, mes))


class MonthPlanRepeatView(APIView):
    """
    `POST /salary/month-plan/repeats/`: marca um gasto que se repete como
    "Não repete mais" com `{year, month, key, category, repeats: false}`, ou
    desfaz com `repeats: true` (AD-069). Devolve o plano do mês.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request):
        dados = mes_planejavel(request, RepeatSerializer)
        planejamento.dispensar_repeticao(request.user, dados['key'], dados['category'], dados['repeats'])
        return Response(planejamento.montar(request.user, dados['year'], dados['month']))


class MonthPlanAccountsView(APIView):
    """
    `PUT /salary/month-plan/accounts/`: liga ou desliga o dinheiro em conta
    no comprometido e, com `accounts`, grava as contas que entram na soma,
    com `{year, month, show, accounts?}` (AD-070). Vale para todos os meses.
    Devolve o plano do mês.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def put(self, request):
        dados = validar(MonthAccountsSerializer, request)
        planejamento.escolher_contas(request.user, dados['show'], dados.get('accounts'))
        return Response(planejamento.montar(request.user, dados['year'], dados['month']))


class SmartPlanPreviewView(APIView):
    """
    `POST /salary/smart-plan/preview/`: calcula o plano Sob medida em tempo real
    (com histórico ou cold-start) sem gravar nada no banco.
    """
    permission_classes = PERMISSOES

    def post(self, request):
        dados = validar(SmartPlanPreviewSerializer, request)
        return Response(inteligencia.previa_em_json(
            request.user,
            pace=dados['pace'],
            monthly_income=dados['monthly_income'],
            cold_start=dados['cold_start'],
        ))


class SmartPlanApplyView(APIView):
    """
    `POST /salary/smart-plan/apply/`: grava o plano Sob medida, vincula contas/metas
    e distribui as categorias em uma única transação atômica.
    """
    permission_classes = PERMISSOES

    def post(self, request):
        dados = validar(SmartPlanApplySerializer, request)
        corpo = inteligencia.aplicar_plano_sob_medida(
            request.user,
            pace=dados['pace'],
            monthly_income=dados['monthly_income'],
            cold_start=dados['cold_start'],
            parts_override=dados['parts_override'],
            request=request,
        )
        if 'year' in dados and 'month' in dados:
            corpo['month_plan'] = planejamento.montar(request.user, dados['year'], dados['month'])
        return Response(corpo)


class SalaryInsightsView(APIView):
    """`GET /salary/insights/`: sugestões de recalibração aprendidas pelo motor contínuo."""
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def get(self, request):
        return Response(insights.listar_insights(request.user))


class SalaryInsightApplyView(APIView):
    """
    `POST /salary/insights/apply/`: aplica uma sugestão de recalibração em 1 clique,
    recalculada server-side preservando os IDs das partes e o mapa de categorias.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request):
        dados = validar(InsightApplySerializer, request)
        corpo = insights.aplicar_insight(request.user, dados['insight_id'], scope=dados['scope'])
        if 'year' in dados and 'month' in dados:
            mp = planejamento.montar(request.user, dados['year'], dados['month'])
            mp['insights'] = corpo['insights']
            corpo['month_plan'] = mp
        return Response(corpo)


class SalaryInsightDismissView(APIView):
    """`POST /salary/insights/dismiss/`: dispensa uma sugestão com cooldown de 60 dias."""
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request):
        dados = validar(InsightDismissSerializer, request)
        return Response(insights.dispensar_insight(request.user, dados['insight_id']))
