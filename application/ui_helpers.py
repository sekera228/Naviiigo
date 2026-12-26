"""Общие операции представления данных."""
def find_record(data, table, record_id, default=None):
    return next((row for row in data[table] if row['id'] == record_id), default)

def get_full_name(p): return f"{p['surname']} {p['name']} {p.get('patronymic', '')}".strip() if p else "Удален"
