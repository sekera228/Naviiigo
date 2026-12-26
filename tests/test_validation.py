"""Проверки дат, денежных полей и резервных копий."""
from datetime import date
import unittest

from data_io import export_json, import_json, parse_date
from database import price_cents, quote_price, to_cents
from tests.support import demo_data


class ValidationTests(unittest.TestCase):
    def test_v01_canonical_calendar_date(self):
        self.assertEqual(parse_date('2024-02-29'), date(2024, 2, 29))
        for value in ('2026-02-30', '05.12.2026', '20261205', ''):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'Некорректная дата'):
                parse_date(value)

    def test_v02_tour_duration_and_rounding(self):
        self.assertEqual([quote_price(50000, weeks) for weeks in (1, 2, 4)],
                         [50000, 95000, 175000])
        self.assertEqual(price_cents(105, 2), 200)
        for weeks in (0, 3, 5, True):
            with self.subTest(weeks=weeks), self.assertRaisesRegex(ValueError, 'длительность'):
                price_cents(50000, weeks)

    def test_v03_money_validation(self):
        self.assertEqual(to_cents('10.005'), 1001)
        for value in (None, True, '-0.01', 'NaN', 'Infinity', 'нет суммы'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                to_cents(value)

    def test_v04_broken_json_structure_and_version(self):
        for content, message in (
            (b'{"version":1,', 'Некорректный JSON'),
            (b'{"version":2,"data":{}}', 'версия JSON 1'),
            (b'{"version":1,"data":{}}', 'полный набор таблиц'),
            (b'\xff', 'UTF-8'),
        ):
            with self.subTest(content=content), self.assertRaisesRegex(ValueError, message):
                import_json(content)

    def test_v05_orphaned_reference_is_rejected(self):
        data = demo_data()
        data['hotels'][0]['country_id'] = 999
        with self.assertRaisesRegex(ValueError, 'country_id=999 отсутствует в countries'):
            import_json(export_json(data))

    def test_v06_invalid_reference_data_is_rejected(self):
        for table, field, invalid, message in (
            ('hotels', 'stars', 6, 'Категория отеля'),
            ('tours', 'base_price', 0, 'Базовая цена'),
            ('sale_items', 'weeks', 3, 'длительность'),
            ('sales', 'status', 'open', 'статус продажи'),
        ):
            with self.subTest(field=field):
                data = demo_data()
                data[table][0][field] = invalid
                with self.assertRaisesRegex(ValueError, message):
                    import_json(export_json(data))
