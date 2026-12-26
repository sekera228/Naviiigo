"""Данные и изоляция тестовых запусков."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from init_db import load_seed
from database import Database

APP = Path(__file__).resolve().parents[1] / 'application'


def demo_data():
    return load_seed(APP / 'seed_demo.json')[0]


class DatabaseCase(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix='naviiigo-tests-')
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.repo = Database(self.work / 'test.sqlite3')
        self.repo.initialize(demo_data())
