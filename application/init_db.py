"""Создать базу SQLite и загрузить начальный справочник."""
import argparse
from pathlib import Path

from data_io import import_json
from database import DATABASE_PATH, PROJECT_DIR, Database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DATABASE_PATH, help='Путь к файлу SQLite')
    parser.add_argument('--seed', type=Path, default=PROJECT_DIR / 'seed.json',
                        help='Начальные данные в формате резервной копии JSON')
    args = parser.parse_args()
    try:
        data = import_json(args.seed.read_bytes())
        created = Database(args.db).initialize(data)
    except (OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    print(f'{args.db.resolve()} — ' + ('база создана' if created else 'база уже инициализирована'))


if __name__ == '__main__':
    main()
