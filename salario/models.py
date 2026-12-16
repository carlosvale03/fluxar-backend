"""
Gestão do salário (AD-026, AD-053).

- `GestaoDoSalario`: uma por usuário, com as categorias de salário e o plano.
- `ParteDoPlano`: cada parte do plano, na ordem de prioridade, com a regra e
  o destino; a conta do destino é a primeira conta do pote.
- `ContaDoPote`: as outras contas que guardam o dinheiro de um pote (AD-066).
- `DivisaoDoSalario`: uma por recebimento dividido, com a chave da tentativa
  (AD-007) e a marca de desfeita.
- `ItemDaDivisao`: o que cada parte gerou na divisão.
- `SaidaDescontada`: cada saída da conta do salário descontada na divisão
  (AD-057), com `PartilhaDaSaida` dizendo quanto dela sai de cada parte
  (AD-065).
- `CategoriaNaParte`: o mapa de categorias nas partes do plano (PLANO-01 a
  PLANO-06).
- `PlanoDoMes`, `PrevistoAjustado` e `GastoPlanejado`: o plano de um mês, o
  ajuste do previsto no rascunho e os gastos só daquele mês (PLANO-14 a
  PLANO-37, AD-058).
- `EntradaDoMes`: cada receita escolhida para formar o total de um mês
  (PMES-03, PMES-04, AD-060), com o destino dela (AD-066).
- `RepeticaoDispensada`: o gasto que se repete marcado como "Não repete
  mais" (AD-069).

As transações geradas levam o id da divisão em
`Transaction.divisao_do_salario`, um UUID sem FK, para não criar dependência
circular entre os apps `transactions` e `salario`.
"""
import uuid

from django.conf import settings
from django.db import models

# Regras das partes
FIXO = 'FIXED'
PERCENTUAL = 'PERCENT'
REGRAS = [(FIXO, 'Valor fixo'), (PERCENTUAL, 'Percentual do salário')]

# Destinos das partes; sem destino, o tipo fica nulo
CONTA = 'ACCOUNT'
META = 'GOAL'
CONTA_DO_SALARIO = 'SALARY_ACCOUNT'
DESTINOS = [(CONTA, 'Conta'), (META, 'Meta'), (CONTA_DO_SALARIO, 'Fica na conta do salário')]

# Classe de despesa a que a parte corresponde no histórico (SALARIO-54)
ESSENCIAL = 'ESSENCIAL'
DISPENSAVEL = 'DISPENSAVEL'
REFERENCIAS = [(ESSENCIAL, 'Essencial'), (DISPENSAVEL, 'Dispensável')]

# Origem do plano salvo e ritmo do modelo Sob medida (Partilha Inteligente)
ORIGEM_SOB_MEDIDA = 'SMART'
ORIGEM_MODELO = 'TEMPLATE'
ORIGEM_PERSONALIZADO = 'CUSTOM'
ORIGENS_DO_PLANO = [
    ('', ''),
    (ORIGEM_SOB_MEDIDA, 'Sob medida'),
    (ORIGEM_MODELO, 'Modelo'),
    (ORIGEM_PERSONALIZADO, 'Personalizado'),
]

RITMO_CONFORTAVEL = 'confortavel'
RITMO_EQUILIBRADO = 'equilibrado'
RITMO_ACELERADO = 'acelerado'
RITMOS = [
    ('', ''),
    (RITMO_CONFORTAVEL, 'Confortável'),
    (RITMO_EQUILIBRADO, 'Equilibrado'),
    (RITMO_ACELERADO, 'Acelerado'),
]


class GestaoDoSalario(models.Model):
    """
    A configuração da gestão do salário do usuário. Sem `categorias_configuradas`,
    as categorias de salário são a "Salário" e as subcategorias dela
    (SALARIO-14). `plano_salvo` marca que o usuário já salvou um plano, mesmo
    sem partes (Personalizado).
    """
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gestao_do_salario')
    categorias = models.ManyToManyField('transactions.Category', blank=True, related_name='+')
    categorias_configuradas = models.BooleanField(default=False)
    plano_salvo = models.BooleanField(default=False)
    # "Fazer depois" ou a conclusão do assistente do plano do mês (PMES-40, PMES-44)
    assistente_concluido_em = models.DateTimeField(null=True, blank=True)
    # Marca da primeira gravação do mapa de categorias para detectar categorias novas (PMES-23)
    mapa_iniciado_em = models.DateTimeField(null=True, blank=True)
    # AD-070: somar o dinheiro em conta ao salário no comprometido; as contas
    # fora da soma ficam gravadas, e a conta nova entra sozinha
    mostrar_contas = models.BooleanField(default=False)
    contas_fora_da_soma = models.ManyToManyField('accounts.Account', blank=True, related_name='+')
    origem_do_plano = models.CharField(max_length=20, choices=ORIGENS_DO_PLANO, blank=True, default='')
    ritmo = models.CharField(max_length=15, choices=RITMOS, blank=True, default='')
    perfil_cold_start = models.JSONField(null=True, blank=True)
    atualizada_em = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Gestão do salário {self.pk}'


class ParteDoPlano(models.Model):
    gestao = models.ForeignKey(GestaoDoSalario, on_delete=models.CASCADE, related_name='partes')
    ordem = models.PositiveIntegerField()
    nome = models.CharField(max_length=60)
    tipo_de_regra = models.CharField(max_length=10, choices=REGRAS)
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    tipo_de_destino = models.CharField(max_length=20, choices=DESTINOS, null=True, blank=True)
    conta = models.ForeignKey('accounts.Account', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    meta = models.ForeignKey('goals.Goal', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    referencia = models.CharField(max_length=20, choices=REFERENCIAS, blank=True, default='')

    class Meta:
        ordering = ['ordem', 'pk']

    def __str__(self):
        return f'Parte {self.pk}'


class ContaDoPote(models.Model):
    """
    Uma conta a mais de um pote, além da primeira (`ParteDoPlano.conta`), que
    recebe as transferências (AD-066). A mesma conta pode estar em mais de um
    pote, uma vez em cada; quando a conta decide um pote (sugestão, entrada
    que já está no pote), vale o primeiro na ordem do plano.
    """
    gestao = models.ForeignKey(GestaoDoSalario, on_delete=models.CASCADE, related_name='contas_dos_potes')
    parte = models.ForeignKey(ParteDoPlano, on_delete=models.CASCADE, related_name='contas_extras')
    conta = models.ForeignKey('accounts.Account', on_delete=models.CASCADE, related_name='+')

    class Meta:
        ordering = ['pk']
        constraints = [
            models.UniqueConstraint(fields=['parte', 'conta'], name='conta_uma_vez_no_pote'),
        ]

    def __str__(self):
        return f'Conta do pote {self.pk}'


class DivisaoDoSalario(models.Model):
    """
    Uma divisão de um recebimento (AD-053). `recebimento_ref` guarda o id do
    recebimento mesmo depois de ele ser excluído; a restrição única parcial
    deixa só uma divisão ativa por recebimento (SALARIO-38, SALARIO-39).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='divisoes_do_salario')
    recebimento = models.ForeignKey('transactions.Transaction', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    recebimento_ref = models.UUIDField(db_index=True)
    conta_de_origem = models.ForeignKey('accounts.Account', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    # idempotency_key enviado pela interface (AD-007); sem chave, cada pedido é uma tentativa nova
    chave = models.UUIDField(null=True, blank=True)
    valor_recebido = models.DecimalField(max_digits=12, decimal_places=2)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    livre = models.DecimalField(max_digits=12, decimal_places=2)
    criada_em = models.DateTimeField(auto_now_add=True)
    desfeita_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            # A mesma chave não se repete para o mesmo usuário (SALARIO-37)
            models.UniqueConstraint(
                fields=['user', 'chave'], condition=models.Q(chave__isnull=False),
                name='divisao_chave_unica_por_usuario',
            ),
            # Um recebimento tem no máximo uma divisão ativa (SALARIO-38, SALARIO-39)
            models.UniqueConstraint(
                fields=['recebimento_ref'], condition=models.Q(desfeita_em__isnull=True),
                name='divisao_ativa_unica_por_recebimento',
            ),
        ]

    def __str__(self):
        return f'Divisão {self.pk}'


class ItemDaDivisao(models.Model):
    """
    O que uma parte gerou numa conta na divisão (AD-068: um pote com mais de
    uma conta tem um item por conta que recebe; o da primeira conta leva as
    saídas descontadas e o resto do valor do pote): o valor e, quando gerou
    transação, as duas pernas da transferência ou do aporte (SALARIO-32,
    SALARIO-35). Com saídas descontadas (`partilhas`, AD-065), a transação leva
    o valor menos a soma delas, sem ficar abaixo de zero (SALARIO-66).
    """
    divisao = models.ForeignKey(DivisaoDoSalario, on_delete=models.CASCADE, related_name='itens')
    ordem = models.PositiveIntegerField()
    # O pote do item, para somar o que já chegou às contas dele (AD-066); nulo nas divisões antigas
    parte = models.ForeignKey(ParteDoPlano, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    nome_da_parte = models.CharField(max_length=60)
    # Vazio só na parte sem destino que ficou com valor zero
    tipo_de_destino = models.CharField(max_length=20, choices=DESTINOS, blank=True, default='')
    conta = models.ForeignKey('accounts.Account', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    meta = models.ForeignKey('goals.Goal', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    reduzida = models.BooleanField(default=False)
    transacao_saida = models.ForeignKey('transactions.Transaction', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    transacao_entrada = models.ForeignKey('transactions.Transaction', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    transfer_id = models.UUIDField(null=True, blank=True)

    class Meta:
        ordering = ['ordem', 'pk']

    def __str__(self):
        return f'Item {self.pk}'


class SaidaDescontada(models.Model):
    """
    Uma saída da conta do salário descontada na divisão (SALARIO-66,
    SALARIO-68, AD-057). As partes de onde ela sai e quanto sai de cada uma
    ficam em `PartilhaDaSaida` (AD-065); `valor` é a soma das partilhas, que
    não passa do valor da saída, e `valor_da_saida` é o valor dela na
    geração. `transacao_ref` guarda o id da saída mesmo
    depois de ela ser excluída; a restrição única parcial deixa cada saída em
    no máximo uma divisão ativa, e o desfazer marca `ativa` como falso,
    liberando a saída inteira (SALARIO-70).
    """
    divisao = models.ForeignKey(DivisaoDoSalario, on_delete=models.CASCADE, related_name='saidas')
    transacao = models.ForeignKey('transactions.Transaction', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    transacao_ref = models.UUIDField(db_index=True)
    valor = models.DecimalField(max_digits=15, decimal_places=2)
    # O valor da saída quando ela foi descontada, para saber se ela mudou (SALARIO-77)
    valor_da_saida = models.DecimalField(max_digits=15, decimal_places=2)
    ativa = models.BooleanField(default=True)

    class Meta:
        ordering = ['pk']
        constraints = [
            # Uma saída só é descontada numa divisão ativa (SALARIO-64, SALARIO-68)
            models.UniqueConstraint(
                fields=['transacao_ref'], condition=models.Q(ativa=True), name='saida_descontada_uma_vez',
            ),
        ]

    def __str__(self):
        return f'Saída descontada {self.pk}'


class PartilhaDaSaida(models.Model):
    """
    Quanto de uma saída descontada sai de um item da divisão (AD-065). A
    saída inteira num pote só tem uma partilha com o valor dela; a repartida,
    uma por pote. Sai com a saída descontada, na cascata.
    """
    saida = models.ForeignKey(SaidaDescontada, on_delete=models.CASCADE, related_name='partilhas')
    item = models.ForeignKey(ItemDaDivisao, on_delete=models.CASCADE, related_name='partilhas')
    valor = models.DecimalField(max_digits=15, decimal_places=2)

    class Meta:
        ordering = ['pk']
        constraints = [
            models.UniqueConstraint(fields=['saida', 'item'], name='partilha_uma_por_item'),
            models.CheckConstraint(condition=models.Q(valor__gt=0), name='partilha_com_valor'),
        ]

    def __str__(self):
        return f'Partilha da saída {self.pk}'


class CategoriaNaParte(models.Model):
    """
    A parte escolhida para uma categoria principal de despesa (PLANO-01,
    PLANO-04). `parte` nula é "Fora dos potes", escolhido pelo usuário ou
    deixado pela exclusão da parte (PLANO-06). Sem linha, a categoria está
    "A distribuir" (PMES-15, AD-061). `gravada_em` marca as categorias
    criadas depois como novas (PMES-23). `conta` é a conta do pote de onde a
    categoria é paga, num pote com mais de uma conta; nula é a primeira conta
    do pote (AD-068).
    """
    gestao = models.ForeignKey(GestaoDoSalario, on_delete=models.CASCADE, related_name='categorias_nas_partes')
    categoria = models.ForeignKey('transactions.Category', on_delete=models.CASCADE, related_name='+')
    parte = models.ForeignKey(ParteDoPlano, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    conta = models.ForeignKey('accounts.Account', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    gravada_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            # No máximo uma parte por categoria (PLANO-01)
            models.UniqueConstraint(fields=['gestao', 'categoria'], name='categoria_em_uma_parte_so'),
        ]

    def __str__(self):
        return f'Categoria na parte {self.pk}'


class PlanoDoMes(models.Model):
    """
    O plano de um mês (AD-058): `valor_esperado` é o total informado pelo
    usuário quando o mês não tem entradas (PMES-12), `entradas_confirmadas_em`
    marca a passagem das entradas sugeridas para as confirmadas (AD-060), e
    `aplicado_em` marca a passagem do rascunho para o aplicado, em que a Rota
    é o previsto.
    """
    gestao = models.ForeignKey(GestaoDoSalario, on_delete=models.CASCADE, related_name='planos_do_mes')
    ano = models.PositiveIntegerField()
    mes = models.PositiveSmallIntegerField()
    valor_esperado = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    entradas_confirmadas_em = models.DateTimeField(null=True, blank=True)
    aplicado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['gestao', 'ano', 'mes'], name='plano_do_mes_unico'),
        ]

    def __str__(self):
        return f'Plano do mês {self.pk}'


class PrevistoAjustado(models.Model):
    """O previsto final de uma categoria no rascunho de um mês (PLANO-24)."""
    plano = models.ForeignKey(PlanoDoMes, on_delete=models.CASCADE, related_name='ajustes')
    categoria = models.ForeignKey('transactions.Category', on_delete=models.CASCADE, related_name='+')
    valor = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['plano', 'categoria'], name='previsto_ajustado_unico_por_categoria'),
        ]

    def __str__(self):
        return f'Previsto ajustado {self.pk}'


class GastoPlanejado(models.Model):
    """Um gasto que só acontece naquele mês, somado ao previsto da categoria (PLANO-35)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plano = models.ForeignKey(PlanoDoMes, on_delete=models.CASCADE, related_name='planejados')
    descricao = models.CharField(max_length=120)
    categoria = models.ForeignKey('transactions.Category', on_delete=models.CASCADE, related_name='+')
    valor = models.DecimalField(max_digits=12, decimal_places=2)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['criado_em', 'pk']

    def __str__(self):
        return f'Gasto planejado {self.pk}'


class EntradaDoMes(models.Model):
    """
    Uma receita escolhida para formar o total do mês (PMES-03). O `OneToOne`
    deixa cada receita em um mês só (PMES-04), e a exclusão da receita a tira
    da escolha (PMES-09). O valor é sempre o atual da transação (PMES-10).
    `parte` é o destino (AD-066): nulo é "Dividir entre os potes"; um pote é
    "Tudo para" ele.
    """
    plano = models.ForeignKey(PlanoDoMes, on_delete=models.CASCADE, related_name='entradas')
    transacao = models.OneToOneField('transactions.Transaction', on_delete=models.CASCADE, related_name='entrada_do_mes')
    parte = models.ForeignKey(ParteDoPlano, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    def __str__(self):
        return f'Entrada do mês {self.pk}'


class RepeticaoDispensada(models.Model):
    """
    Um gasto que se repete marcado como "Não repete mais" (AD-069), pela
    chave da descrição e pela categoria principal. Vale até aparecer um gasto
    do grupo depois de `dispensada_em`.
    """
    gestao = models.ForeignKey(GestaoDoSalario, on_delete=models.CASCADE, related_name='repeticoes_dispensadas')
    chave = models.CharField(max_length=255)
    categoria = models.ForeignKey('transactions.Category', on_delete=models.CASCADE, related_name='+')
    dispensada_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['gestao', 'chave', 'categoria'], name='repeticao_dispensada_uma_vez'),
        ]

    def __str__(self):
        return f'Repetição dispensada {self.pk}'


class SugestaoDispensada(models.Model):
    """
    Sugestão de recalibração dispensada pelo usuário ("Agora não") com cooldown
    de 60 dias e reabertura automática se o desvio agravar >= 50%.
    """
    gestao = models.ForeignKey(GestaoDoSalario, on_delete=models.CASCADE, related_name='sugestoes_dispensadas')
    tipo = models.CharField(max_length=30)
    chave_alvo = models.CharField(max_length=120)
    metrica_na_dispensa = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    dispensada_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['gestao', 'tipo', 'chave_alvo'], name='sugestao_dispensada_unica'),
        ]

    def __str__(self):
        return f'Sugestão dispensada {self.pk}'
