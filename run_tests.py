"""Запуск комплекта тестов Naviiigo средствами Python."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent
MODULES = (
    'test_validation', 'test_transfer', 'test_database',
    'test_analytics', 'test_operations',
)


def run():
    sys.path.insert(0, str(ROOT / 'application'))
    names = [f'tests.{name}' for name in MODULES]
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    print(f'Naviiigo | Python {sys.version.split()[0]} | unittest', flush=True)
    result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(run())
