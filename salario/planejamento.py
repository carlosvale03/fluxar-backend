"""
Planejamento das partes da Partilha (spec `planejamento-das-partes`).

Mapa de categorias nas partes (PLANO-01 a PLANO-04):

- Cada categoria principal de despesa ativa fica em no máximo uma parte do
  plano salvo; a linha gravada em `CategoriaNaParte` vale, inclusive com a
  parte nula ("Sem parte").
- Sem linha gravada, vale a sugestão inicial (PLANO-02): a parte com o mesmo
  nome da categoria, sem acento e sem caixa; senão, a primeira parte, na
  ordem do plano, com a referência da classe efetiva da categoria (AD-052,
  PLANO-03); senão, "Sem parte".
"""
import logging

from core.texto import normalizar
from transactions.classes import mapa_de_classes

from . import plano
from .models import CategoriaNaParte, GestaoDoSalario
from .padroes import categorias_principais
from .referencias import referencia_da_classe

logger = logging.getLogger(__name__)


def sugestao_inicial(categoria, classe, partes):
    """O id da parte sugerida para a categoria, ou `None` (PLANO-02, PLANO-03)."""
    nome = normalizar(categoria.name)
    for parte in partes:
        if normalizar(parte.nome) == nome:
            return parte.pk
    referencia = referencia_da_classe(classe)
    if referencia:
        for parte in partes:
            if parte.referencia == referencia:
                return parte.pk
    return None


def mapa(usuario, gestao=None, partes=None):
    """
    `{id da categoria: id da parte | None}` para cada categoria principal de
    despesa ativa: a escolha gravada ou a sugestão inicial (PLANO-01, PLANO-02).
    """
    gestao = gestao if gestao is not None else plano.gestao_de(usuario)
    partes = partes if partes is not None else plano.partes_do_plano(usuario, gestao)
    gravadas = {}
    if gestao is not None:
        gravadas = dict(CategoriaNaParte.objects.filter(gestao=gestao).values_list('categoria_id', 'parte_id'))
    classes = None
    resultado = {}
    for categoria in categorias_principais(usuario):
        if categoria.pk in gravadas:
            resultado[categoria.pk] = gravadas[categoria.pk]
            continue
        if classes is None:
            classes = mapa_de_classes(usuario)
        resultado[categoria.pk] = sugestao_inicial(categoria, classes.get(categoria.pk), partes)
    return resultado


def mover(usuario, categoria, parte):
    """Grava a parte da categoria; `parte` nula é "Sem parte" (PLANO-04)."""
    gestao, _ = GestaoDoSalario.objects.get_or_create(user=usuario)
    CategoriaNaParte.objects.update_or_create(gestao=gestao, categoria=categoria, defaults={'parte': parte})
    # Só ids (AD-019)
    logger.info('Categoria movida de parte usuario=%s categoria=%s', usuario.pk, categoria.pk)
