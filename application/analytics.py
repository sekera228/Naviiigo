"""Аналитический поиск продаж с комбинируемыми условиями."""

from dataclasses import dataclass
import re

from data_io import parse_date
from database import from_cents, to_cents


COLUMNS = {
    'Страна': ('c.name', 'text'),
    'Отель': ('h.name', 'text'),
    'Климат': ('h.climate', 'text'),
    'Клиент': ("trim(cl.surname || ' ' || cl.name || ' ' || cl.patronymic)", 'text'),
    'Сотрудник': ("COALESCE(e.fio, 'Онлайн')", 'text'),
    'Категория отеля': ('h.stars', 'integer'),
    'Длительность, недель': ('i.weeks', 'integer'),
    'Дата оформления': ('s.date', 'date'),
    'Дата отправления': ('s.dep_date', 'date'),
    'Сумма сделки, ₽': ('s.total', 'money'),
    'Скидка, ₽': ('s.discount_total', 'money'),
    'Статус': ('s.status', 'status'),
}
OPERATORS = {
    'text': ('содержит', '='),
    'integer': ('=', '≠', '≥', '≤', '>', '<'),
    'date': ('=', '≠', '≥', '≤', '>', '<'),
    'money': ('=', '≠', '≥', '≤', '>', '<'),
    'status': ('=', '≠'),
}
SQL_OPERATORS = {'=': '=', '≠': '<>', '≥': '>=', '≤': '<=', '>': '>', '<': '<'}


@dataclass(frozen=True)
class Criterion:
    field: str
    operator: str
    value: str


def _predicate(rule):
    if rule.field not in COLUMNS:
        raise ValueError('Выберите поле поиска.')
    column, kind = COLUMNS[rule.field]
    value = rule.value.strip()
    if not value or rule.operator not in OPERATORS[kind]:
        raise ValueError(f'Проверьте условие «{rule.field}».')
    if kind == 'text':
        if rule.operator == 'содержит':
            return f'INSTR(CASEFOLD({column}), ?) > 0', value.casefold()
        return f'CASEFOLD({column}) = ?', value.casefold()
    if kind == 'date':
        value = parse_date(value).isoformat()
    elif kind == 'integer':
        if not value.isascii() or not value.isdecimal() or len(value) > 3:
            raise ValueError(f'Для поля «{rule.field}» укажите целое число.')
        value = int(value)
    elif kind == 'money':
        value = to_cents(value.replace(' ', '').replace(',', '.'))
    elif kind == 'status':
        value = {'активна': 'active', 'отменена': 'cancelled',
                 'active': 'active', 'cancelled': 'cancelled'}.get(value.casefold())
        if value is None:
            raise ValueError('Укажите статус «активна» или «отменена».')
    return f'{column} {SQL_OPERATORS[rule.operator]} ?', value


def search_sales(database, criteria, *, mode='all'):
    if mode not in ('all', 'any'):
        raise ValueError('Выберите способ объединения условий.')
    parts = [_predicate(rule) for rule in criteria]
    combine = ' AND ' if mode == 'all' else ' OR '
    where = combine.join(sql for sql, _ in parts) or '1'
    values = [value for _, value in parts]
    sql = f"""
        WITH matches AS (
            SELECT s.id, COUNT(*) AS tickets, GROUP_CONCAT(DISTINCT c.name) AS destinations
            FROM sale_items i
            JOIN sales s ON s.id = i.sale_id
            JOIN clients cl ON cl.id = s.client_id
            LEFT JOIN employees e ON e.id = s.employee_id
            JOIN tours t ON t.id = i.tour_id
            JOIN hotels h ON h.id = t.hotel_id
            JOIN countries c ON c.id = h.country_id
            WHERE {where}
            GROUP BY s.id
        )
        SELECT s.id, s.date, s.dep_date, s.total, s.discount_total, s.status,
               m.tickets, m.destinations,
               COUNT(*) OVER () AS deals_all, SUM(m.tickets) OVER () AS tickets_all,
               SUM(s.total) OVER () AS total_all, SUM(s.discount_total) OVER () AS discounts_all
        FROM matches m JOIN sales s ON s.id = m.id
        ORDER BY s.date DESC, s.id DESC LIMIT 100
    """
    with database.connect() as conn:
        result = [dict(row) for row in conn.execute(sql, values)]

    totals = {'deals': 0, 'tickets': 0, 'total': 0, 'discounts': 0}
    if result:
        first = result[0]
        totals = {'deals': first['deals_all'], 'tickets': first['tickets_all'],
                  'total': from_cents(first['total_all']), 'discounts': from_cents(first['discounts_all'])}
    for row in result:
        for key in ('total', 'discount_total'):
            row[key] = from_cents(row[key])
        row['status'] = 'Активна' if row['status'] == 'active' else 'Отменена'
    return result, totals


TEXT_RULES = (
    (r'страна\s+(.+)', 'Страна', 'содержит'),
    (r'отель\s+(.+)', 'Отель', 'содержит'),
    (r'климат\s+(.+)', 'Климат', 'содержит'),
    (r'(\d+)\s*(?:звезд[аы]?|звёзд[аы]?)', 'Категория отеля', '='),
    (r'(\d+)\s*недел(?:я|и|ь)', 'Длительность, недель', '='),
    (r'до\s+([0-9 ]+(?:[,.][0-9]+)?)\s*(?:₽|руб\.?|рублей)?', 'Сумма сделки, ₽', '≤'),
    (r'от\s+([0-9 ]+(?:[,.][0-9]+)?)\s*(?:₽|руб\.?|рублей)?', 'Сумма сделки, ₽', '≥'),
    (r'(активна|отменена)', 'Статус', '='),
)


def parse_text_query(text):
    """Преобразовать поддерживаемые фразы в условия, объединённые по И."""
    criteria = []
    for part in re.split(r',\s+|;', text.casefold().strip()):
        part = part.strip()
        for pattern, field, operator in TEXT_RULES:
            match = re.fullmatch(pattern, part)
            if match:
                criteria.append(Criterion(field, operator, match.group(1).strip()))
                break
        else:
            raise ValueError(f'Не распознано условие «{part}». Например: страна Турция; 5 звёзд; до 100000; активна.')
    return criteria
