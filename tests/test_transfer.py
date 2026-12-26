"""Проверки формата файлов, фильтрации выгрузки и восстановления."""
import csv
import io

from data_io import export_countries_csv, export_json, export_sales_csv, import_countries_csv, import_json
from tests.support import DatabaseCase


def csv_rows(content):
    return list(csv.DictReader(io.StringIO(content.decode('utf-8-sig')), delimiter=';'))


class TransferTests(DatabaseCase):
    def test_f01_json_file_round_trip(self):
        source = self.repo.load()
        path = self.work / 'backup.json'
        path.write_bytes(export_json(source))
        self.assertIn('Турция', path.read_text(encoding='utf-8'))
        self.assertDictEqual(import_json(path.read_bytes()), source)

    def test_f02_json_restores_change(self):
        backup = export_json(self.repo.load())
        new_id = self.repo.add('countries', name='Греция')
        self.assertIn(new_id, [row['id'] for row in self.repo.load()['countries']])
        self.repo.replace(import_json(backup))
        self.assertEqual(export_json(self.repo.load()), backup)

    def test_f03_country_csv_preserves_encoding_and_quoting(self):
        data = [{'id': 12, 'name': 'Тест; «Север»'}]
        exported = export_countries_csv(data)
        self.assertTrue(exported.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(csv_rows(exported), [{'id': '12', 'name': data[0]['name']}])
        self.assertEqual(import_countries_csv(exported, []), (data, 1, 0))

    def test_f04_country_csv_merges_and_normalizes(self):
        content = 'id;name\n 1 ; Турция (обновлено) \n7;Греция\n'.encode('utf-8')
        self.assertEqual(self.repo.merge_countries(content, import_countries_csv), (2, 1))
        expected = [{'id': 1, 'name': 'Турция (обновлено)'}, {'id': 2, 'name': 'Египет'},
                    {'id': 7, 'name': 'Греция'}]
        self.assertEqual(self.repo.load()['countries'], expected)
        self.repo.merge_countries(content, import_countries_csv)
        self.assertEqual(self.repo.load()['countries'], expected)

    def test_f05_bad_country_csv_changes_nothing(self):
        initial = self.repo.load()
        for content in (
            'id;name\n7;Греция\n7;Италия\n',
            'id;name\n7;Греция\n8;   \n',
            'id,name\n7,Греция\n',
        ):
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.repo.merge_countries(content.encode('utf-8'), import_countries_csv)
            self.assertEqual(self.repo.load(), initial)

    def test_f06_sales_csv_includes_boundary_and_excludes_cancelled(self):
        exported = export_sales_csv(self.repo.load()['sales'], '2026-12-02', '2026-12-02')
        self.assertEqual([(row['id'], row['total'], row['status']) for row in csv_rows(exported)],
                         [('2', '45000', 'active')])

    def test_f07_empty_period_and_reversed_period(self):
        source = self.repo.load()['sales']
        content = export_sales_csv(source, '2026-11-01', '2026-11-02')
        self.assertTrue(content.decode('utf-8-sig').startswith('id;client_id;'))
        self.assertEqual(csv_rows(content), [])
        with self.assertRaisesRegex(ValueError, 'Начало периода'):
            export_sales_csv(source, '2026-12-02', '2026-12-01')
