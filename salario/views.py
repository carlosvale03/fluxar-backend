"""
Rotas da gestão do salário, todas travadas pelo recurso `gestao_do_salario`
(SALARIO-16, PERM-15). As do planejamento das partes exigem também o recurso
`orcamentos`, porque o plano do mês vira as Rotas (PLANO-31).
"""
import uuid
from types import SimpleNamespace

from django.shortcuts import get_object_or_404
from rest_framework import permissions, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.filtros import ParametrosConhecidosMixin
from core.travas import RecursoLiberado
from core.valores import dinheiro
from reports import regras
from transactions.models import Category

from . import divisao, padroes, planejamento, plano
from .calculo import dividir
from .models import DivisaoDoSalario, GastoPlanejado
from .modelos import MODELOS, REGRA_DOS_MODELOS
from .referencias import referencias
from .serializers import (
    SEM_PLANO_DE_DIVISAO, CategoryPartSerializer, DivisionCreateSerializer, DivisionPreviewSerializer,
    ForecastSerializer, MonthPlanSerializer, MonthQuerySerializer, MonthSerializer, PlannedExpenseSerializer,
    PlanSerializer, SalaryCategoriesSerializer, SimulateSerializer, SpendingPatternSerializer, conferir_mes,
    conferir_soma,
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
        plano.salvar_plano(request.user, dados['parts'], dados.get('salary_categories'))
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
        return Response(divisao.revisar(request.user, dados['receipt'], dados['adjustments'], dados['outflows']))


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
            total_esperado=dados['expected_total'],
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


def categoria_do_endereco(request, category_id):
    """
    A categoria principal de despesa ativa do usuário, pelo endereço; a de
    outro usuário recebe 404, igual a uma inexistente (AD-010).
    """
    return get_object_or_404(
        Category, pk=category_id, user=request.user, type='EXPENSE', parent__isnull=True, is_active=True,
    )


class SpendingPatternsView(ParametrosConhecidosMixin, APIView):
    """`GET /salary/spending-patterns/`: os padrões salvos com a média ao lado e as sugestões (PLANO-07, PLANO-11)."""
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def get(self, request):
        return Response(padroes.padroes_em_json(request.user))


class SpendingPatternView(APIView):
    """
    `PUT /salary/spending-patterns/<category_id>/`: cria ou atualiza o padrão
    da categoria com `{value}` (PLANO-09, PLANO-10). `DELETE` apaga o padrão.
    As duas devolvem os padrões, como o `GET`.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def put(self, request, category_id):
        categoria = categoria_do_endereco(request, category_id)
        dados = validar(SpendingPatternSerializer, request)
        padroes.salvar(request.user, categoria, dados['value'])
        return Response(padroes.padroes_em_json(request.user))

    def delete(self, request, category_id):
        padroes.excluir(request.user, categoria_do_endereco(request, category_id))
        return Response(padroes.padroes_em_json(request.user))


class SpendingPatternDismissView(APIView):
    """`POST /salary/spending-patterns/<category_id>/dismiss/`: recusa a sugestão da categoria (PLANO-12)."""
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def post(self, request, category_id):
        padroes.recusar(request.user, categoria_do_endereco(request, category_id))
        return Response(padroes.padroes_em_json(request.user))


class CategoryPartsView(APIView):
    """
    `PUT /salary/category-parts/`: grava a parte de uma categoria com
    `{category, part}`, `part` nulo para "Sem parte" (PLANO-04). Devolve a
    escolha gravada; o plano do mês recalculado vem do `GET /salary/month-plan/`.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO

    def put(self, request):
        dados = validar(CategoryPartSerializer, request)
        parte = dados['part']
        planejamento.mover(request.user, dados['category'], parte)
        return Response({'category': str(dados['category'].pk), 'part': str(parte.pk) if parte else None})


class MonthPlanView(ParametrosConhecidosMixin, APIView):
    """
    `GET /salary/month-plan/?year=&month=`: o plano de qualquer mês, por
    padrão o atual (PLANO-14 a PLANO-25, PLANO-32 a PLANO-34).

    `PUT /salary/month-plan/`: grava o valor esperado do mês com `{year,
    month, expected_amount}` (PLANO-17), só no mês atual e no seguinte
    (PLANO-25). Devolve o plano do mês, como o `GET`.
    """
    permission_classes = PERMISSOES_DO_PLANEJAMENTO
    parametros_permitidos = frozenset({'year', 'month'})

    def get(self, request):
        serializer = MonthQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        ano, mes = regras.mes_atual()
        ano = serializer.validated_data.get('year', ano)
        mes = serializer.validated_data.get('month', mes)
        return Response(planejamento.montar(request.user, ano, mes))

    def put(self, request):
        dados = validar(MonthPlanSerializer, request)
        conferir_mes(dados, planejamento.meses_planejaveis())
        planejamento.informar_valor_esperado(request.user, dados['year'], dados['month'], dados['expected_amount'])
        return Response(planejamento.montar(request.user, dados['year'], dados['month']))


def mes_planejavel(request, classe):
    """Os dados validados de uma escrita no plano do mês, só no atual e no seguinte (PLANO-25)."""
    dados = validar(classe, request)
    conferir_mes(dados, planejamento.meses_planejaveis())
    return dados


class MonthPlanForecastView(APIView):
    """
    `PUT /salary/month-plan/forecast/`: grava o previsto de uma categoria com
    `{year, month, category, value}` só naquele mês, sem mudar o padrão
    (PLANO-24); no plano aplicado, grava o limite da Rota, e zero exclui a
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
