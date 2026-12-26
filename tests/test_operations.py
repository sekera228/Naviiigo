"""Интеграционные сценарии с прямым вызовом функций Python."""
from datetime import date
from decimal import Decimal
import subprocess
import sys
from secrets import token_urlsafe

from analytics import Criterion, search_sales
from data_io import export_json, export_sales_csv, import_countries_csv, import_json
from database import Database
from tests.support import APP, DatabaseCase, demo_data
from tests.test_transfer import csv_rows


class OperationsTests(DatabaseCase):
    def test_p01_creation_script_loads_selected_seed(self):
        path = self.work / 'initialized.sqlite3'
        result = subprocess.run(
            [sys.executable, str(APP / 'init_db.py'), '--db', str(path),
             '--seed', str(APP / 'seed_demo.json')],
            cwd=self.work, check=True, capture_output=True, timeout=15,
        )
        actual, expected = Database(path).load(), demo_data()
        passwords = []
        for table in ('clients', 'employees'):
            for account in actual[table]:
                password = account.pop('password')
                passwords.append(password)
                self.assertIn(f"{account['login']}: {password}".encode(), result.stdout)
            for account in expected[table]:
                account.pop('password')
        self.assertEqual(len(set(passwords)), 3)
        self.assertTrue(all(len(password) >= 20 for password in passwords))
        self.assertEqual(actual, expected)

    def test_p02_created_sale_is_found_by_client_and_employee(self):
        client_id = self.repo.add(
            'clients', surname='Контрольная', name='Анна', patronymic='',
            address='Красноярск', phone='89550000001', login='integration', password=token_urlsafe(15),
        )
        sale_id, total = self.repo.create_sale(
            client_id, [{'tour_id': 1, 'weeks': 1}], date.today().isoformat(),
            employee_id=2, discount_ids=[1],
        )
        criteria = [Criterion('Клиент', 'содержит', 'Контрольная'),
                    Criterion('Сотрудник', 'содержит', 'Сотрудник')]
        rows, totals = search_sales(self.repo, criteria)
        self.assertEqual([row['id'] for row in rows], [sale_id])
        self.assertEqual(total, 45000)
        self.assertEqual(totals, dict(deals=1, tickets=1, total=45000, discounts=5000))

    def test_p03_cancellation_updates_export_and_analytics(self):
        sales = self.repo.load()['sales']
        self.assertIn('1', [row['id'] for row in csv_rows(export_sales_csv(sales))])
        self.repo.cancel_sale(1, 1)
        sales = self.repo.load()['sales']
        self.assertEqual([row['id'] for row in csv_rows(export_sales_csv(sales))], ['2'])
        criteria = [Criterion('Статус', '=', 'отменена')]
        rows, totals = search_sales(self.repo, criteria)
        self.assertEqual([row['id'] for row in rows], [3, 1])
        self.assertEqual(totals['total'], 126500)

    def test_p04_country_merge_preserves_search_relationship(self):
        content = 'id;name\n1;Турция (обновлено)\n'.encode('utf-8')
        self.repo.merge_countries(content, import_countries_csv)
        rows, totals = search_sales(self.repo, [Criterion('Страна', '=', 'Турция (обновлено)')])
        self.assertEqual([(row['id'], row['tickets']) for row in rows], [(1, 2)])
        self.assertEqual(totals['total'], 101500)
        rows, _ = search_sales(self.repo, [Criterion('Страна', '=', 'Турция')])
        self.assertEqual(rows, [])

    def test_p05_json_restores_cancelled_sale_and_active_export(self):
        backup = export_json(self.repo.load())
        self.repo.cancel_sale(1, 1)
        path = self.work / 'backup.json'
        path.write_bytes(backup)
        self.repo.replace(import_json(path.read_bytes()))
        restored = self.repo.load()
        self.assertEqual(export_json(restored), backup)
        self.assertEqual([row['id'] for row in csv_rows(export_sales_csv(restored['sales']))],
                         ['1', '2'])

    def test_p06_invalid_seed_does_not_create_database_file(self):
        seed = self.work / 'invalid.json'
        seed.write_bytes(b'{"version":1,"data":{}}')
        path = self.work / 'invalid.sqlite3'
        result = subprocess.run(
            [sys.executable, str(APP / 'init_db.py'), '--db', str(path), '--seed', str(seed)],
            cwd=self.work, capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 1)
        self.assertFalse(path.exists())

    def test_p07_database_rolls_back_whole_invalid_restore(self):
        initial = self.repo.load()
        candidate = demo_data()
        candidate['clients'][0]['surname'] = ''
        self.assertEqual(import_json(export_json(candidate)), candidate)
        with self.assertRaises(ValueError):
            self.repo.replace(candidate)
        self.assertEqual(self.repo.load(), initial)

    def test_p08_summary_includes_rows_beyond_display_limit(self):
        items = [{'tour_id': 4, 'weeks': 1}]
        departure = date.today().isoformat()
        for _ in range(100):
            self.repo.create_sale(1, items, departure)
        rows, totals = search_sales(self.repo, [])
        self.assertEqual(len(rows), 100)
        self.assertEqual(totals, dict(deals=103, tickets=104, total=2671500, discounts=15000))

    def test_p09_rounded_price_persists_in_database_and_csv(self):
        tour = self.repo.add('tours', hotel_id=1, base_price='100.05')
        sale_id, total = self.repo.create_sale(
            1, [{'tour_id': tour, 'weeks': 2}], date.today().isoformat(),
        )
        self.assertEqual(Decimal(str(total)), Decimal('190.10'))
        with self.repo.connect() as conn:
            amount = conn.execute('SELECT total FROM sales WHERE id = ?', (sale_id,)).fetchone()[0]
        self.assertEqual(amount, 19010)
        rows = csv_rows(export_sales_csv(self.repo.load()['sales']))
        exported = next(row for row in rows if int(row['id']) == sale_id)
        self.assertEqual(Decimal(exported['total']), Decimal('190.10'))
