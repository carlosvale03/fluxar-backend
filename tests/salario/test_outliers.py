"""
Testes unitários de separação estatística de pontos fora da curva (outliers) em
despesas e receitas (`salario/outliers.py`).
"""
from datetime import date
from decimal import Decimal
import unittest

from salario.outliers import filtrar_outliers_despesas, filtrar_outliers_receitas


def _desp(idx, valor, desc='Compra', mes=(2026, 10), cat=1, cat_nome='Geral', conta='CHECKING', rec=None, parcela=False):
    return {
        'id': f'd-{idx}',
        'amount': Decimal(valor),
        'description': desc,
        'date': date(mes[0], mes[1], 10),
        'month_key': mes,
        'category_id': cat,
        'category_name': cat_nome,
        'account_type': conta,
        'recurring_source_id': rec,
        'is_installment': parcela,
    }


def _rec(idx, valor, desc='Salário', mes=(2026, 10), cat=10, cat_nome='Salário', rec=None):
    return {
        'id': f'r-{idx}',
        'amount': Decimal(valor),
        'description': desc,
        'date': date(mes[0], mes[1], 5),
        'month_key': mes,
        'category_id': cat,
        'category_name': cat_nome,
        'recurring_source_id': rec,
    }


class OutliersDespesasTests(unittest.TestCase):

    def test_separa_gasto_pontual_de_25k_entre_gastos_de_50_a_300(self):
        txs = [
            _desp(1, '300.00', 'Mercado', mes=(2026, 8), cat=1, cat_nome='Comida'),
            _desp(2, '150.00', 'Farmácia', mes=(2026, 9), cat=2, cat_nome='Saúde'),
            _desp(3, '50.00', 'Lanche', mes=(2026, 9), cat=1, cat_nome='Comida'),
            _desp(4, '200.00', 'Luz', mes=(2026, 10), cat=3, cat_nome='Casa'),
            _desp(5, '120.00', 'Internet', mes=(2026, 10), cat=3, cat_nome='Casa'),
            _desp(6, '25000.00', 'Compra veículo à vista', mes=(2026, 10), cat=99, cat_nome='Veículos'),
        ]
        res = filtrar_outliers_despesas(txs, Decimal('4000.00'))
        self.assertEqual(res['excluded_count'], 1)
        self.assertEqual(res['excluded_total'], '25000.00')
        self.assertEqual(len(res['limpas']), 5)
        self.assertEqual(res['excluded_sample'][0]['description'], 'Compra veículo à vista')
        self.assertIsNotNone(res['expense_cutoff'])

    def test_nao_descarta_gastos_normais_de_500_em_meio_a_compras_pequenas(self):
        txs = [
            _desp(1, '15.00', 'Café', mes=(2026, 9), cat=1, cat_nome='Comida'),
            _desp(2, '25.00', 'Padaria', mes=(2026, 9), cat=1, cat_nome='Comida'),
            _desp(3, '35.00', 'Uber', mes=(2026, 10), cat=2, cat_nome='Transporte'),
            _desp(4, '50.00', 'Lanche', mes=(2026, 10), cat=1, cat_nome='Comida'),
            _desp(5, '60.00', 'Farmácia', mes=(2026, 10), cat=3, cat_nome='Saúde'),
            _desp(6, '549.00', 'Cadeira escritório', mes=(2026, 10), cat=4, cat_nome='Setup'),
            _desp(7, '502.20', 'Bauleto e lavagem', mes=(2026, 10), cat=2, cat_nome='Transporte'),
            _desp(8, '500.00', 'Pagamento de serviço', mes=(2026, 10), cat=5, cat_nome='Serviços'),
            _desp(9, '23223.00', 'Moto', mes=(2026, 10), cat=2, cat_nome='Transporte'),
        ]
        res = filtrar_outliers_despesas(txs, Decimal('6354.04'))
        self.assertEqual(res['excluded_count'], 1)
        self.assertEqual(res['excluded_total'], '23223.00')
        self.assertEqual(res['excluded_sample'][0]['description'], 'Moto')
        self.assertEqual(len(res['limpas']), 8)

    def test_protege_aluguel_repetido_recorrencia_e_parcelamento(self):
        txs = [
            _desp(1, '1800.00', 'Aluguel', mes=(2026, 8), cat=3, cat_nome='Casa'),
            _desp(2, '1800.00', 'Aluguel', mes=(2026, 9), cat=3, cat_nome='Casa'),
            _desp(3, '1800.00', 'Aluguel', mes=(2026, 10), cat=3, cat_nome='Casa'),
            _desp(4, '4500.00', 'Escola anual', mes=(2026, 10), cat=4, cat_nome='Educação', rec='rec-1'),
            _desp(5, '4200.00', 'Notebook 1/3', mes=(2026, 10), cat=5, cat_nome='Eletrônicos', parcela=True),
            _desp(6, '100.00', 'Café', mes=(2026, 10), cat=1, cat_nome='Comida'),
        ]
        res = filtrar_outliers_despesas(txs, Decimal('4000.00'))
        self.assertEqual(res['excluded_count'], 0)
        self.assertEqual(res['excluded_total'], '0.00')
        self.assertEqual(len(res['limpas']), 6)


class OutliersReceitasTests(unittest.TestCase):

    def test_separa_ganho_extra_pontual_em_mes_unico_preservando_salario_estavel(self):
        meses = [(2026, 8), (2026, 9), (2026, 10)]
        txs = [
            _rec(1, '5000.00', 'Salário ago', mes=(2026, 8)),
            _rec(2, '5000.00', 'Salário set', mes=(2026, 9)),
            _rec(3, '5000.00', 'Salário out', mes=(2026, 10)),
            _rec(4, '15000.00', 'Bônus extraordinário', mes=(2026, 10)),
        ]
        res = filtrar_outliers_receitas(txs, meses)
        self.assertEqual(res['base_income'], Decimal('5000.00'))
        self.assertEqual(res['income_stability'], 'stable')
        self.assertEqual(res['excluded_count'], 1)
        self.assertEqual(res['excluded_total'], '15000.00')

    def test_separa_excedente_quando_salario_e_extra_chegam_juntos_em_2_ou_3_meses(self):
        # 2 meses: 5000 e 20000 -> limita mês 2 a 5000 e contabiliza 15000 extra
        res_2 = filtrar_outliers_receitas(
            [_rec(1, '5000.00', 'Salário', mes=(2026, 9)), _rec(2, '20000.00', 'Salário + PLR', mes=(2026, 10))],
            [(2026, 9), (2026, 10)],
        )
        self.assertEqual(res_2['base_income'], Decimal('5000.00'))
        self.assertEqual(res_2['excluded_count'], 1)
        self.assertEqual(res_2['excluded_total'], '15000.00')

        # 3 meses: 5000, 5000, 12000
        res_3 = filtrar_outliers_receitas(
            [
                _rec(1, '5000.00', 'Salário', mes=(2026, 8)),
                _rec(2, '5000.00', 'Salário', mes=(2026, 9)),
                _rec(3, '12000.00', 'Salário + Férias', mes=(2026, 10)),
            ],
            [(2026, 8), (2026, 9), (2026, 10)],
        )
        self.assertEqual(res_3['base_income'], Decimal('5000.00'))
        self.assertEqual(res_3['income_stability'], 'stable')
        self.assertEqual(res_3['excluded_count'], 1)
        self.assertEqual(res_3['excluded_total'], '7000.00')

    def test_mantem_renda_realmente_variavel_como_variable(self):
        meses = [(2026, 7), (2026, 8), (2026, 9), (2026, 10)]
        txs = [
            _rec(1, '2000.00', 'Freela jul', mes=(2026, 7)),
            _rec(2, '5000.00', 'Freela ago', mes=(2026, 8)),
            _rec(3, '3000.00', 'Freela set', mes=(2026, 9)),
            _rec(4, '6500.00', 'Freela out', mes=(2026, 10)),
        ]
        res = filtrar_outliers_receitas(txs, meses)
        self.assertEqual(res['excluded_count'], 0)
        self.assertEqual(res['income_stability'], 'variable')
