"""Импорт и экспорт данных приложения «Туристическая фирма»."""

import csv
from datetime import date
import io
import json
import math


FIELDS = {
    'clients': dict(id=int, surname=str, name=str, patronymic=str, address=str,
                    phone=str, login=str, password=str),
    'employees': dict(id=int, fio=str, login=str, password=str, role=str),
    'countries': dict(id=int, name=str),
    'hotels': dict(id=int, country_id=int, name=str, stars=int, address=str, climate=str),
    'tours': dict(id=int, hotel_id=int, base_price='money'),
    'discounts': dict(id=int, name=str, amount='money', is_stackable=bool),
    'sales': dict(id=int, client_id=int, date=str, dep_date=str, total='money',
                  discount_total='money', status=str, employee_id='optional_id'),
    'sale_items': dict(id=int, sale_id=int, tour_id=int, weeks=int, price='money'),
}
COUNTRY_FIELDS = ('id', 'name')


def parse_date(value):
    """Проверить календарную дату в формате ГГГГ-ММ-ДД."""
    try:
        result = date.fromisoformat(value)
        if result.isoformat() == value:
            return result
    except (TypeError, ValueError):
        pass
    raise ValueError(f'Некорректная дата «{value}». Ожидается ГГГГ-ММ-ДД.')


def _valid_value(value, expected):
    if expected == 'money':
        return (
            (type(value) is int or (type(value) is float and math.isfinite(value)))
            and 0 <= value
        )
    if expected == 'optional_id':
        return value is None or type(value) is int
    return type(value) is expected


def validate_database(data):
    """Проверить структуру, диапазоны значений и ссылки между таблицами."""
    if not isinstance(data, dict) or set(data) != set(FIELDS):
        raise ValueError('В JSON требуется полный набор таблиц приложения.')

    ids = {}
    for table, fields in FIELDS.items():
        rows = data[table]
        if not isinstance(rows, list):
            raise ValueError(f'{table}: ожидается список записей.')
        ids[table] = set()
        for index, row in enumerate(rows, 1):
            location = f'{table}, запись {index}'
            if not isinstance(row, dict) or not fields.keys() <= row.keys():
                raise ValueError(f'{location}: отсутствуют обязательные поля.')
            for key, expected in fields.items():
                if not _valid_value(row[key], expected):
                    raise ValueError(f'{location}: недопустимое значение поля {key}.')
            if row['id'] <= 0 or row['id'] in ids[table]:
                raise ValueError(f'{location}: неположительный или повторяющийся id.')
            ids[table].add(row['id'])

    logins = set()
    for account in data['clients'] + data['employees']:
        if not account['login'].strip() or not account['password'] or account['login'] in logins:
            raise ValueError('Пустой или повторяющийся логин либо пустой пароль.')
        logins.add(account['login'])

    roles = {row['role'] for row in data['employees']}
    if 'admin' not in roles or roles - {'admin', 'staff'}:
        raise ValueError('Нужен администратор. Допустимые роли — admin и staff.')
    if any(not row['name'].strip() for row in data['countries']):
        raise ValueError('Название страны должно быть заполнено.')
    if any(not 1 <= row['stars'] <= 5 for row in data['hotels']):
        raise ValueError('Категория отеля должна составлять от 1 до 5 звёзд.')
    if any(row['base_price'] <= 0 for row in data['tours']):
        raise ValueError('Базовая цена тура должна быть положительной.')
    if any(row['weeks'] not in (1, 2, 4) for row in data['sale_items']):
        raise ValueError('Допустимая длительность тура — 1, 2 или 4 недели.')
    for sale in data['sales']:
        parse_date(sale['date'])
        parse_date(sale['dep_date'])
        if sale['status'] not in ('active', 'cancelled'):
            raise ValueError('Недопустимый статус продажи.')

    references = (
        ('hotels', 'country_id', 'countries'),
        ('tours', 'hotel_id', 'hotels'),
        ('sales', 'client_id', 'clients'),
        ('sales', 'employee_id', 'employees'),
        ('sale_items', 'sale_id', 'sales'),
        ('sale_items', 'tour_id', 'tours'),
    )
    for table, field, target in references:
        for row in data[table]:
            value = row[field]
            if field == 'employee_id' and value is None:
                continue
            if value not in ids[target]:
                raise ValueError(f'{table}, id {row["id"]}: {field}={value} отсутствует в {target}.')


def _decode(content):
    try:
        return content.decode('utf-8-sig')
    except UnicodeDecodeError as error:
        raise ValueError('Ожидается файл в кодировке UTF-8.') from error


def export_json(data):
    """Сформировать полный снимок текущего хранилища."""
    return json.dumps({'version': 1, 'data': data}, ensure_ascii=False, indent=2,
                      allow_nan=False).encode('utf-8')


def import_json(content):
    """Прочитать и проверить снимок, не изменяя рабочее хранилище."""
    try:
        snapshot = json.loads(_decode(content))
    except json.JSONDecodeError as error:
        raise ValueError(f'Некорректный JSON, строка {error.lineno}.') from error
    if not isinstance(snapshot, dict) or type(snapshot.get('version')) is not int or snapshot['version'] != 1:
        raise ValueError('Поддерживается только версия JSON 1.')
    data = snapshot.get('data')
    validate_database(data)
    return data


def _csv_bytes(fields, rows):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=fields, delimiter=';', extrasaction='ignore')
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode('utf-8-sig')


def export_countries_csv(countries):
    """Выгрузить справочник стран."""
    return _csv_bytes(COUNTRY_FIELDS, countries)


def import_countries_csv(content, countries):
    """Добавить или обновить страны по id после проверки всего файла."""
    reader = csv.reader(io.StringIO(_decode(content), newline=''), delimiter=';', strict=True)
    updated = {row['id']: row.copy() for row in countries}
    seen = set()
    fixes = 0
    try:
        if next(reader, None) != list(COUNTRY_FIELDS):
            raise ValueError('Ожидается заголовок id;name.')
        for record in reader:
            if not record:
                continue
            line = reader.line_num
            if len(record) != 2:
                raise ValueError(f'Строка {line}: ожидаются два поля.')
            raw_id, raw_name = record
            id_text, name = raw_id.strip(), raw_name.strip()
            if not id_text.isascii() or not id_text.isdecimal() or len(id_text) > 15:
                raise ValueError(f'Строка {line}: id должен быть положительным целым числом.')
            country_id = int(id_text)
            if country_id <= 0 or country_id in seen:
                raise ValueError(f'Строка {line}: неположительный или повторяющийся id.')
            if not name or '\n' in name or '\r' in name:
                raise ValueError(f'Строка {line}: заполните название страны в одну строку.')
            fixes += (id_text != raw_id or name != raw_name)
            seen.add(country_id)
            updated.setdefault(country_id, {'id': country_id})['name'] = name
    except csv.Error as error:
        raise ValueError(f'Строка {reader.line_num}: нарушен формат CSV.') from error
    return list(updated.values()), len(seen), fixes


def select_sales(sales, start='', end=''):
    """Выбрать активные продажи за период с включёнными границами."""
    start_date = parse_date(start) if start else None
    end_date = parse_date(end) if end else None
    if start_date and end_date and start_date > end_date:
        raise ValueError('Начало периода должно быть раньше окончания или совпадать с ним.')
    return [sale for sale in sales if sale['status'] == 'active'
            and (not start_date or sale['date'] >= start)
            and (not end_date or sale['date'] <= end)]


def export_sales_csv(sales, start='', end=''):
    """Выгрузить активные продажи за выбранный период."""
    return _csv_bytes(tuple(FIELDS['sales']), select_sales(sales, start, end))


def next_ids(data):
    """Вычислить следующий свободный идентификатор каждой таблицы."""
    return {table: max((row['id'] for row in rows), default=0) + 1
            for table, rows in data.items()}
