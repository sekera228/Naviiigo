"""Создать базу SQLite и загрузить начальный справочник."""
import argparse
import json
from secrets import token_urlsafe
from pathlib import Path

from data_io import import_json, export_json
from database import DATABASE_PATH, PROJECT_DIR, Database


def load_seed(path):
    """Загрузить исходный набор и создать уникальные локальные пароли.

    Шаблоны в репозитории не содержат паролей. Обычные резервные копии
    JSON по-прежнему поддерживаются без изменения формата импорта.
    """
    content = Path(path).read_bytes()
    try:
        snapshot = json.loads(content.decode('utf-8-sig'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return import_json(content), False  # стандартные сообщения об ошибках
    if not isinstance(snapshot, dict) or snapshot.get('seed_template') is not True:
        return import_json(content), False
    if type(snapshot.get('version')) is not int or snapshot['version'] != 1:
        raise ValueError('Поддерживается только версия JSON 1.')
    data = snapshot.get('data')
    if not isinstance(data, dict):
        raise ValueError('В JSON требуется полный набор таблиц приложения.')
    for table in ('clients', 'employees'):
        if not isinstance(data.get(table), list):
            raise ValueError(f'{table}: ожидается список записей.')
        for row in data[table]:
            if not isinstance(row, dict) or 'password' in row:
                raise ValueError(f'{table}: шаблон должен содержать записи без паролей.')
            row['password'] = token_urlsafe(15)
    return import_json(export_json(data)), True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DATABASE_PATH, help='Путь к файлу SQLite')
    parser.add_argument('--seed', type=Path, default=PROJECT_DIR / 'seed.json',
                        help='Начальные данные в формате резервной копии JSON')
    args = parser.parse_args()
    try:
        data, generated = load_seed(args.seed)
        created = Database(args.db).initialize(data)
    except (OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    print(f'{args.db.resolve()} — ' + ('база создана' if created else 'база уже инициализирована'))
    if created and generated:
        print('Сохраните эти локальные демонстрационные данные для входа:')
        for row in data['employees'] + data['clients']:
            print(f"{row['login']}: {row['password']}")


if __name__ == '__main__':
    main()
