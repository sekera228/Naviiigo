"""Доступ к SQLite и операции, изменяющие состояние системы."""

from contextlib import contextmanager
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import sqlite3

from data_io import FIELDS, parse_date, validate_database
from constants import TOUR_WEEKS

PROJECT_DIR = Path(__file__).resolve().parent
DATABASE_PATH = PROJECT_DIR / 'travel.sqlite3'


def to_cents(value):
    if value is None or isinstance(value, bool):
        raise ValueError('Укажите денежную сумму.')
    try:
        number = Decimal(str(value))
        if not number.is_finite() or not 0 <= number <= 10**13:
            raise ValueError('Сумма должна быть неотрицательной и не больше 10¹³ ₽.')
        return int((number * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except InvalidOperation as error:
        raise ValueError('Укажите корректную денежную сумму.') from error


def from_cents(value):
    return value // 100 if value % 100 == 0 else value / 100


def price_cents(base_cents, weeks):
    if type(weeks) is not int or weeks not in TOUR_WEEKS:
        raise ValueError('Допустимая длительность — 1, 2 или 4 недели.')
    return (base_cents * {1: 10, 2: 19, 4: 35}[weeks] + 5) // 10


def quote_price(base_rub, weeks):
    return from_cents(price_cents(to_cents(base_rub), weeks))


class Database:
    def __init__(self, path=DATABASE_PATH):
        self.path = Path(path)

    @contextmanager
    def connect(self, *, write=False, create=False):
        if not create and not self.path.is_file():
            raise ValueError('База не найдена. Сначала выполните python init_db.py.')
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        conn.create_function('CASEFOLD', 1, lambda value: value.casefold() if value else '')
        try:
            if write:
                conn.execute('BEGIN IMMEDIATE')
            else:
                conn.execute('BEGIN')
            yield conn
            conn.commit()
        except sqlite3.IntegrityError as error:
            conn.rollback()
            if 'FOREIGN KEY' in str(error):
                raise ValueError('Запись связана с другими данными или выбранная запись уже удалена.') from error
            if 'UNIQUE' in str(error):
                raise ValueError('Этот идентификатор или логин уже используется.') from error
            raise ValueError('Одно из полей не заполнено или имеет недопустимое значение.') from error
        except sqlite3.OperationalError as error:
            conn.rollback()
            raise ValueError('Операция SQLite не выполнена. Проверьте доступность базы и повторите попытку.') from error
        finally:
            conn.close()

    def load(self):
        with self.connect() as conn:
            data = {table: [dict(row) for row in conn.execute(f'SELECT * FROM {table} ORDER BY id')]
                    for table in FIELDS}
        for table, rows in data.items():
            for row in rows:
                for key, kind in FIELDS[table].items():
                    if kind == 'money':
                        row[key] = from_cents(row[key])
                    elif kind is bool:
                        row[key] = bool(row[key])
        return data

    @staticmethod
    def _insert(conn, table, row, *, cents=False):
        fields = [key for key in FIELDS[table] if key in row]
        values = [to_cents(row[key]) if not cents and FIELDS[table][key] == 'money'
                  else row[key] for key in fields]
        placeholders = ', '.join('?' for _ in fields)
        return conn.execute(
            f'INSERT INTO {table} ({", ".join(fields)}) VALUES ({placeholders})', values
        ).lastrowid

    def initialize(self, data):
        validate_database(data)
        schema = (PROJECT_DIR / 'schema.sql').read_text(encoding='utf-8')
        with self.connect(create=True) as conn:
            conn.executescript(schema)
        with self.connect(write=True) as conn:
            if conn.execute('SELECT 1 FROM employees LIMIT 1').fetchone():
                return False
            self._replace(conn, data)
        return True

    def replace(self, data):
        validate_database(data)
        with self.connect(write=True) as conn:
            self._replace(conn, data)

    def _replace(self, conn, data):
        for table in reversed(FIELDS):
            conn.execute(f'DELETE FROM {table}')
        for table in FIELDS:
            for row in data[table]:
                self._insert(conn, table, row)

    def add(self, table, **fields):
        with self.connect(write=True) as conn:
            if table in ('clients', 'employees'):
                login = fields['login'].strip()
                if conn.execute(
                    'SELECT login FROM clients WHERE login = ? UNION ALL '
                    'SELECT login FROM employees WHERE login = ?', (login, login)
                ).fetchone():
                    raise ValueError('Логин занят.')
                fields['login'] = login
            return self._insert(conn, table, fields)

    def remove(self, table, record_id):
        if table not in ('clients', 'employees', 'countries', 'hotels', 'tours', 'discounts'):
            raise ValueError('Удаление записи этой таблицы недоступно.')
        with self.connect(write=True) as conn:
            if table == 'employees':
                conn.execute("DELETE FROM employees WHERE id = ? AND role = 'staff'", (record_id,))
            else:
                conn.execute(f'DELETE FROM {table} WHERE id = ?', (record_id,))

    def edit_client(self, client_id, surname, name, phone):
        if not (surname.strip() and name.strip() and phone.strip()):
            raise ValueError('Заполните фамилию, имя и телефон.')
        with self.connect(write=True) as conn:
            conn.execute('UPDATE clients SET surname = ?, name = ?, phone = ? WHERE id = ?',
                         (surname.strip(), name.strip(), phone.strip(), client_id))

    def merge_countries(self, content, parser):
        with self.connect(write=True) as conn:
            countries = [dict(row) for row in conn.execute('SELECT * FROM countries ORDER BY id')]
            merged, count, fixes = parser(content, countries)
            conn.executemany(
                'INSERT INTO countries (id, name) VALUES (?, ?) '
                'ON CONFLICT(id) DO UPDATE SET name = excluded.name WHERE name <> excluded.name',
                [(row['id'], row['name']) for row in merged],
            )
            return count, fixes

    @staticmethod
    def _calculate_discount(conn, discount_ids, subtotal):
        """Сумма применимых скидок, ограниченная стоимостью сделки."""
        stackable = fixed = 0
        for discount_id in set(discount_ids):
            row = conn.execute('SELECT * FROM discounts WHERE id = ?', (discount_id,)).fetchone()
            if row is None:
                raise ValueError('Одна из скидок больше недоступна.')
            if row['is_stackable']:
                stackable += row['amount']
            else:
                fixed = max(fixed, row['amount'])

        return min(subtotal, stackable + fixed)

    def create_sale(self, client_id, items, departure, *, employee_id=None, discount_ids=()):
        today = date.today()
        if parse_date(departure) < today:
            raise ValueError('Дата отправления не может быть раньше даты оформления.')
        if not items:
            raise ValueError('Добавьте путёвку в корзину.')
        with self.connect(write=True) as conn:
            prices = []
            for item in items:
                tour = conn.execute('SELECT base_price FROM tours WHERE id = ?', (item['tour_id'],)).fetchone()
                if tour is None:
                    raise ValueError('Один из туров больше недоступен.')
                prices.append(price_cents(tour['base_price'], item['weeks']))

            subtotal = sum(prices)
            applied = self._calculate_discount(conn, discount_ids, subtotal)
            sale_id = self._insert(conn, 'sales', {
                'client_id': client_id, 'date': today.isoformat(), 'dep_date': departure,
                'total': subtotal - applied, 'discount_total': applied, 'status': 'active',
                'employee_id': employee_id,
            }, cents=True)
            for item, price in zip(items, prices):
                self._insert(conn, 'sale_items', {'sale_id': sale_id, 'price': price, **item}, cents=True)
        return sale_id, from_cents(subtotal - applied)

    def cancel_sale(self, sale_id, client_id):
        with self.connect(write=True) as conn:
            updated = conn.execute(
                "UPDATE sales SET status = 'cancelled' WHERE id = ? AND client_id = ? AND status = 'active'",
                (sale_id, client_id),
            ).rowcount
            if not updated:
                raise ValueError('Активная продажа для этого клиента не найдена.')
