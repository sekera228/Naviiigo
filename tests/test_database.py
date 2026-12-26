"""Интеграционные проверки SQLite и бизнес-операций."""
from datetime import date, timedelta
import subprocess
import sys
from secrets import token_urlsafe

from database import Database
from tests.support import APP, DatabaseCase


class SalesDatabaseTests(DatabaseCase):
    def test_d01_script_creates_sqlite_and_keeps_initialized_data(self):
        path = self.work / 'created.sqlite3'
        command = [sys.executable, str(APP / 'init_db.py'), '--db', str(path)]
        subprocess.run(command, cwd=self.work, check=True, capture_output=True, timeout=15)
        created = Database(path)
        self.assertEqual(len(created.load()['tours']), 4)
        self.assertEqual(created.load()['sales'], [])
        country_id = created.add('countries', name='Греция')
        subprocess.run(command, cwd=self.work, check=True, capture_output=True, timeout=15)
        self.assertIn(country_id, [row['id'] for row in created.load()['countries']])
        with created.connect() as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_d02_linked_records_cannot_be_deleted(self):
        initial = self.repo.load()
        for table, record_id in [('countries', 1), ('tours', 1), ('clients', 1), ('employees', 2)]:
            with self.subTest(table=table), self.assertRaisesRegex(ValueError, 'Запись связана'):
                self.repo.remove(table, record_id)
        self.assertEqual(self.repo.load(), initial)

    def test_d03_client_crud_and_unique_login(self):
        user_id = self.repo.add('clients', surname='Тестова', name='Анна', patronymic='',
                                address='Красноярск', phone='89550000000', login='anna', password=token_urlsafe(15))
        self.repo.edit_client(user_id, 'Тестова', 'Анна', '89550000001')
        self.assertEqual(self.repo.load()['clients'][-1]['phone'], '89550000001')
        with self.assertRaisesRegex(ValueError, 'Логин занят'):
            self.repo.add('employees', fio='Другой сотрудник', login='anna', password=token_urlsafe(15), role='staff')
        self.repo.remove('clients', user_id)
        self.assertEqual([row['id'] for row in self.repo.load()['clients']], [1])

    def test_d04_two_positions_persist_with_summed_and_largest_fixed_discount(self):
        fixed = self.repo.add('discounts', name='Вторая фиксированная', amount=7000, is_stackable=False)
        items = [{'tour_id': 1, 'weeks': 1}, {'tour_id': 2, 'weeks': 2}]
        departure = (date.today() + timedelta(days=7)).isoformat()
        sale_id, total = self.repo.create_sale(1, items, departure, employee_id=2,
                                              discount_ids=[1, 1, 2, fixed])
        self.assertEqual(total, 101500)
        rows = Database(self.repo.path).load()
        sale = next(row for row in rows['sales'] if row['id'] == sale_id)
        self.assertEqual((sale['total'], sale['discount_total'], sale['employee_id']), (101500, 15000, 2))
        positions = [row for row in rows['sale_items'] if row['sale_id'] == sale_id]
        self.assertEqual([(row['weeks'], row['price']) for row in positions], [(1, 50000), (2, 66500)])

    def test_d05_discount_is_limited_by_subtotal(self):
        discount = self.repo.add('discounts', name='Контрольная скидка', amount=80000, is_stackable=True)
        sale_id, total = self.repo.create_sale(1, [{'tour_id': 4, 'weeks': 1}],
                                              date.today().isoformat(), discount_ids=[discount])
        self.assertEqual(total, 0)
        self.assertEqual(self.repo.load()['sales'][-1]['id'], sale_id)
        self.assertEqual(self.repo.load()['sales'][-1]['discount_total'], 25000)

    def test_d06_invalid_sale_inputs_leave_no_records(self):
        initial = self.repo.load()
        one = [{'tour_id': 1, 'weeks': 1}]
        today = date.today().isoformat()
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        for items, departure in (([], today), (one, yesterday), (one, '2026-02-30'),
                                 (one + [{'tour_id': 999, 'weeks': 1}], today)):
            with self.subTest(items=items, departure=departure), self.assertRaises(ValueError):
                self.repo.create_sale(1, items, departure)
            self.assertEqual(self.repo.load(), initial)

    def test_d07_sqlite_rolls_back_after_second_position_failure(self):
        initial = self.repo.load()
        with self.repo.connect(write=True) as conn:
            conn.execute('''
                CREATE TRIGGER test_abort_second_position BEFORE INSERT ON sale_items
                WHEN NEW.tour_id = 2
                BEGIN SELECT RAISE(ABORT, 'test position write failure'); END
            ''')
        with self.assertRaises(ValueError):
            self.repo.create_sale(1, [{'tour_id': 1, 'weeks': 1}, {'tour_id': 2, 'weeks': 1}],
                                  date.today().isoformat())
        self.assertEqual(self.repo.load(), initial)

    def test_d08_only_owner_can_cancel_and_status_changes_once(self):
        with self.assertRaisesRegex(ValueError, 'Активная продажа'):
            self.repo.cancel_sale(1, 999)
        self.repo.cancel_sale(1, 1)
        with self.assertRaisesRegex(ValueError, 'Активная продажа'):
            self.repo.cancel_sale(1, 1)
        self.assertEqual(self.repo.load()['sales'][0]['status'], 'cancelled')
