"""Проверки запросов к аналитическим данным."""
from analytics import Criterion, parse_text_query, search_sales
from tests.support import DatabaseCase


class AnalyticsTests(DatabaseCase):
    def test_a01_aggregate_without_filters(self):
        rows, totals = search_sales(self.repo, [])
        self.assertEqual([row['id'] for row in rows], [3, 2, 1])
        self.assertEqual(totals, dict(deals=3, tickets=4, total=171500, discounts=15000))

    def test_a02_and_filters_on_one_position(self):
        criteria = [Criterion('Страна', '=', 'Турция'),
                    Criterion('Категория отеля', '=', '5'),
                    Criterion('Статус', '=', 'активна')]
        rows, totals = search_sales(self.repo, criteria)
        self.assertEqual([row['id'] for row in rows], [1])
        self.assertEqual(totals, dict(deals=1, tickets=1, total=101500, discounts=15000))

    def test_a03_or_filters_keep_one_row_per_deal(self):
        criteria = [Criterion('Страна', 'содержит', 'турц'),
                    Criterion('Статус', '=', 'отменена')]
        rows, totals = search_sales(self.repo, criteria, mode='any')
        self.assertEqual([row['id'] for row in rows], [3, 1])
        self.assertEqual(totals, dict(deals=2, tickets=3, total=126500, discounts=15000))

    def test_a04_casefold_and_grouped_deal_total(self):
        rows, totals = search_sales(self.repo, [Criterion('Страна', '=', 'ТУРЦИЯ')])
        self.assertEqual([(row['id'], row['tickets']) for row in rows], [(1, 2)])
        self.assertEqual(totals['total'], 101500)

    def test_a05_inclusive_dates_amount_and_status(self):
        criteria = [Criterion('Дата оформления', '≥', '2026-12-02'),
                    Criterion('Дата оформления', '≤', '2026-12-02'),
                    Criterion('Сумма сделки, ₽', '≥', '45 000,00'),
                    Criterion('Статус', '=', 'активна')]
        rows, totals = search_sales(self.repo, criteria)
        self.assertEqual([row['id'] for row in rows], [2])
        self.assertEqual(totals['total'], 45000)

    def test_a06_no_matches_gives_numeric_zeroes(self):
        rows, totals = search_sales(self.repo, [Criterion('Страна', '=', 'Норвегия')])
        self.assertEqual(rows, [])
        self.assertEqual(totals, dict(deals=0, tickets=0, total=0, discounts=0))

    def test_a07_text_query_populates_four_constraints(self):
        rules = parse_text_query('страна Турция; 5 звёзд; до 105000; активна')
        self.assertEqual([rule.field for rule in rules],
                         ['Страна', 'Категория отеля', 'Сумма сделки, ₽', 'Статус'])
        self.assertEqual(search_sales(self.repo, rules)[1]['total'], 101500)
        with self.assertRaisesRegex(ValueError, 'Не распознано'):
            parse_text_query('сравнить все направления за прошлый год')

    def test_a08_invalid_rule_does_not_run_query(self):
        for rule in (Criterion('Дата оформления', '=', '2026-02-30'),
                     Criterion('Страна', '≥', 'Турция'),
                     Criterion('Неизвестное поле', '=', '1'),
                     Criterion('Длительность, недель', '=', 'две')):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                search_sales(self.repo, [rule])
