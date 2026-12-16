import io
import pandas as pd
from decimal import Decimal
from datetime import datetime
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors

# Coluna "Classe" das despesas e compras no cartão (CLASSE-40)
TIPOS_COM_CLASSE = ('EXPENSE', 'CREDIT_CARD')
SEM_CLASSE = 'Sem classe'


PREFIXOS_FORMULA = ('=', '+', '-', '@', '\t', '\r')


def _sanitizar_celula(valor):
    """Neutraliza Formula Injection em planilhas prefixando apóstrofo em células textuais."""
    if isinstance(valor, str) and valor.startswith(PREFIXOS_FORMULA):
        return f"'{valor}"
    return valor


def _do_dono(tx, relacionado):
    """
    O objeto relacionado (conta, categoria ou tag) se for do dono da
    transação; senão None, como se a transação não tivesse a relação (ISOL-15).
    """
    if relacionado is not None and relacionado.user_id == tx.user_id:
        return relacionado
    return None


class ExportService:
    @staticmethod
    def generate_pdf(queryset, user):
        """
        Gera PDF de transações.
        Retorna bytes buffer.
        """
        buffer = io.BytesIO()
        p = canvas.Canvas(buffer, pagesize=A4)
        width, height = A4
        
        # Cabeçalho
        y = height - 50
        p.setFont("Helvetica-Bold", 16)
        p.drawString(50, y, f"Azimute - Relatório - {user.name or user.email}")
        y -= 25
        p.setFont("Helvetica", 10)
        p.drawString(50, y, f"Gerado em: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
        y -= 30
        
        # Tabela Simples (Cabeçalho)
        headers = ["Data", "Tipo", "Conta", "Categoria", "Valor"]
        x_coords = [50, 130, 180, 300, 450]
        
        p.setFont("Helvetica-Bold", 10)
        for i, h in enumerate(headers):
            p.drawString(x_coords[i], y, h)
            
        y -= 20
        p.line(50, y+15, 550, y+15)
        
        p.setFont("Helvetica", 9)
        total_income = Decimal(0)
        total_expense = Decimal(0)
        
        for tx in queryset:
            if y < 50:
                p.showPage()
                y = height - 50
                p.setFont("Helvetica", 9)

            date = tx.date.strftime("%d/%m/%Y")
            type_ = tx.get_type_display()
            conta = _do_dono(tx, tx.account)
            categoria = _do_dono(tx, tx.category)
            # Sem conta, ou com a conta de outro usuário (ISOL-15), a conta fica
            # em branco e o arquivo é gerado (REL-25, FIN-24)
            account = conta.name[:15] if conta else ""
            category = categoria.name if categoria else "-"
            amount = f"R$ {tx.amount:,.2f}"
            
            if not tx.is_balance_adjustment:
                if tx.type == 'INCOME' and tx.status == 'COMPLETED':
                    total_income += tx.amount
                elif (tx.type == 'EXPENSE' and tx.status == 'COMPLETED') or tx.type == 'CREDIT_CARD':
                    total_expense += tx.amount
                
            p.drawString(x_coords[0], y, date)
            p.drawString(x_coords[1], y, type_[:18]) # Truncate to avoid overlap
            p.drawString(x_coords[2], y, account)
            p.drawString(x_coords[3], y, category[:20])
            p.drawString(x_coords[4], y, amount)
            
            y -= 15
            
        # Resumo
        y -= 20
        p.line(50, y+15, 550, y+15)
        p.setFont("Helvetica-Bold", 10)
        p.drawString(50, y, f"Total Receitas: R$ {total_income:,.2f}")
        y -= 15
        p.drawString(50, y, f"Total Despesas: R$ {total_expense:,.2f}")
        y -= 15
        p.drawString(50, y, f"Saldo no Período: R$ {(total_income - total_expense):,.2f}")
        
        p.showPage()
        p.save()
        buffer.seek(0)
        return buffer

    @staticmethod
    def _linhas_de_transacoes(queryset, mapa):
        """
        As linhas da planilha de transações, uma por transação. `mapa` é o
        `mapa_de_classes` do usuário: a coluna "Classe" traz a classe efetiva
        das despesas e compras no cartão, "Sem classe" quando não houver, e
        fica vazia nas demais transações (CLASSE-40).
        """
        data = []
        for tx in queryset:
            # Format amount with +/- prefix
            sign = "+" if tx.type == 'INCOME' else "-"
            formatted_amount = f"{sign} {tx.amount:.2f}"
            
            conta = _do_dono(tx, tx.account)
            categoria = _do_dono(tx, tx.category)

            # Categoria e Subcategoria
            category_name = categoria.name if categoria else ''
            subcategory_name = ''
            if categoria and _do_dono(tx, categoria.parent): # Check for parent category
                subcategory_name = categoria.name
                category_name = categoria.parent.name

            data.append({
                'Data': tx.date.strftime('%d/%m/%Y'),
                'Descrição': _sanitizar_celula(tx.description),
                'Valor': formatted_amount,
                'Conta': _sanitizar_celula(conta.name if conta else ''),
                'Situação': 'Liquidado' if tx.status == 'COMPLETED' else 'Pendente',
                'Categoria': _sanitizar_celula(category_name),
                'Subcategoria': _sanitizar_celula(subcategory_name),
                'Tags': _sanitizar_celula(', '.join([t.name for t in tx.tags.all() if _do_dono(tx, t)])),
                'Tipo': tx.get_type_display(),
                'Classe': _sanitizar_celula(ExportService._classe(tx, mapa)),
            })
        return data

    @staticmethod
    def _classe(tx, mapa):
        if tx.type not in TIPOS_COM_CLASSE:
            return ''
        classe = mapa.get(tx.category_id) if tx.category_id else None
        return classe.nome if classe is not None else SEM_CLASSE

    @staticmethod
    def generate_xls(queryset, mapa):
        """
        Gera Excel de transações; `mapa` é o `mapa_de_classes` do usuário.
        Retorna bytes buffer.
        """
        df = pd.DataFrame(ExportService._linhas_de_transacoes(queryset, mapa))
        
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Transações')
            
        buffer.seek(0)
        return buffer

    @staticmethod
    def generate_dados_da_conta(user):
        """
        Os dados financeiros do usuário numa planilha, com uma aba por tipo:
        transações, contas, cartões, metas e orçamentos (LGPD-02).
        Retorna bytes buffer.
        """
        from accounts.models import Account, CreditCard
        from budgets.models import Budget
        from goals.models import Goal
        from transactions.classes import mapa_de_classes
        from transactions.models import Transaction

        def dinheiro(valor):
            return f"{valor:.2f}" if valor is not None else ''

        def data(valor):
            return valor.strftime('%d/%m/%Y') if valor else ''

        def sim_ou_nao(valor):
            return 'Sim' if valor else 'Não'

        transacoes = (
            Transaction.objects.filter(user=user)
            .select_related('account', 'category__parent').prefetch_related('tags').order_by('date')
        )
        contas = [{
            'Nome': _sanitizar_celula(conta.name),
            'Tipo': conta.get_type_display(),
            'Saldo inicial': dinheiro(conta.initial_balance),
            'Saldo': dinheiro(conta.balance),
            'Instituição': _sanitizar_celula(conta.institution or ''),
            'Ativa': sim_ou_nao(conta.is_active),
        } for conta in Account.objects.filter(user=user).order_by('name')]
        cartoes = [{
            'Nome': _sanitizar_celula(cartao.name),
            'Limite': dinheiro(cartao.limit),
            'Dia de fechamento': cartao.closing_day,
            'Dia de vencimento': cartao.due_day,
            'Conta de pagamento': _sanitizar_celula(
                cartao.account.name if cartao.account and cartao.account.user_id == user.pk else ''
            ),
            'Ativo': sim_ou_nao(cartao.is_active),
        } for cartao in CreditCard.objects.filter(user=user).select_related('account').order_by('name')]
        metas = [{
            'Nome': _sanitizar_celula(meta.name),
            'Valor alvo': dinheiro(meta.target_amount),
            'Valor atual': dinheiro(meta.current_amount),
            'Data alvo': data(meta.target_date),
            'Conta': _sanitizar_celula(meta.account.name if meta.account and meta.account.user_id == user.pk else ''),
            'Descrição': _sanitizar_celula(meta.description or ''),
            'Ativa': sim_ou_nao(meta.is_active),
        } for meta in Goal.objects.filter(user=user).select_related('account').order_by('name')]
        orcamentos = [{
            'Categoria': _sanitizar_celula(orcamento.category.name if orcamento.category.user_id == user.pk else ''),
            'Mês': orcamento.month,
            'Ano': orcamento.year,
            'Limite': dinheiro(orcamento.amount_limit),
        } for orcamento in Budget.objects.filter(user=user).select_related('category').order_by('year', 'month')]

        abas = [
            ('Transações', ExportService._linhas_de_transacoes(transacoes, mapa_de_classes(user)),
             ['Data', 'Descrição', 'Valor', 'Conta', 'Situação', 'Categoria', 'Subcategoria', 'Tags', 'Tipo',
              'Classe']),
            ('Contas', contas, ['Nome', 'Tipo', 'Saldo inicial', 'Saldo', 'Instituição', 'Ativa']),
            ('Cartões', cartoes,
             ['Nome', 'Limite', 'Dia de fechamento', 'Dia de vencimento', 'Conta de pagamento', 'Ativo']),
            ('Metas', metas, ['Nome', 'Valor alvo', 'Valor atual', 'Data alvo', 'Conta', 'Descrição', 'Ativa']),
            ('Orçamentos', orcamentos, ['Categoria', 'Mês', 'Ano', 'Limite']),
        ]
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
            # Com as colunas mesmo sem linhas, para a aba vazia ter o cabeçalho
            for nome, linhas, colunas in abas:
                pd.DataFrame(linhas, columns=colunas).to_excel(writer, index=False, sheet_name=nome)
        buffer.seek(0)
        return buffer
