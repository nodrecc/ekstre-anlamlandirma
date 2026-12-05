from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import xlrd

from app import write_xls
from statements import Mapping
from storage import Store


SHEET = "Sayfa1"
MOVEMENT_MAPPING = Mapping(
    start=1,
    columns={"date": 0, "description": 1, "amount": 2, "currency": 3},
)


class StorageTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name) / "test.sqlite3")
        self.addCleanup(self.store.db.close)
        with self.store.db:
            self.store.db.executemany(
                "INSERT INTO taxpayer(id, name) VALUES(?, ?)",
                [(1, "Birinci Test Firması"), (2, "İkinci Test Firması")],
            )

    def save_movements(self, rows):
        source, _ = self.store.add_source(1, "ekstre.csv", b"synthetic source")
        self.store.replace_sheet(source, SHEET, rows, MOVEMENT_MAPPING)
        return source

    def codes(self, source):
        return dict(self.store.db.execute(
            "SELECT line, code FROM movement WHERE source=? AND sheet=?",
            (source, SHEET),
        ))

    def test_duplicate_source_is_scoped_to_taxpayer(self):
        content = b"Tarih;Aciklama;Tutar\n01.11.2026;Test;-25,00\n"
        first, first_created = self.store.add_source(1, "ilk.csv", content)
        repeat, repeat_created = self.store.add_source(1, "kopya.csv", content)
        other, other_created = self.store.add_source(2, "ilk.csv", content)

        self.assertTrue(first_created)
        self.assertFalse(repeat_created)
        self.assertTrue(other_created)
        self.assertEqual(repeat, first)
        self.assertNotEqual(other, first)
        sources = self.store.db.execute(
            "SELECT taxpayer, name, original FROM source ORDER BY taxpayer",
        )
        self.assertEqual([tuple(row) for row in sources], [
            (1, "ilk.csv", content),
            (2, "ilk.csv", content),
        ])

    def test_reparsing_preserves_codes_only_for_unchanged_movements(self):
        rows = [
            ("01.11.2026", "Test A", "-25,00", "TRY"),
            ("02.11.2026", "Test B", "20,00", "TRY"),
        ]
        source = self.save_movements(rows)
        with self.store.db:
            self.store.db.executemany(
                "UPDATE movement SET code=? WHERE source=? AND sheet=? AND line=?",
                [("320.01", source, SHEET, 1), ("120.01", source, SHEET, 2)],
            )

        self.save_movements(rows)
        self.assertEqual(self.codes(source), {1: "320.01", 2: "120.01"})

        rows[1] = ("02.11.2026", "Test B", "21,00", "TRY")
        self.save_movements(rows)
        self.assertEqual(self.codes(source), {1: "320.01", 2: ""})

    def test_rule_proposals_respect_scope_and_report_conflicting_codes(self):
        source = self.save_movements([
            ("01.11.2026", "Banka masrafı", "-25,00", "TRY"),
            ("01.11.2026", "Banka masrafı", "25,00", "TRY"),
            ("01.11.2026", "Banka masrafı", "-25,00", "EUR"),
            ("01.11.2026", "Banka masrafı iadesi", "-25,00", "TRY"),
            ("01.11.2026", "Başka işlem", "-25,00", "TRY"),
        ])
        self.store.save_rule(1, "contains", "masrafı", "TRY", -1, "780.01")
        self.store.save_rule(1, "exact", "Banka masrafı", "TRY", -1, "780.01")
        self.store.save_rule(1, "exact", "Banka masrafı iadesi", "TRY", -1, "649.01")
        self.store.save_rule(2, "exact", "Başka işlem", "TRY", -1, "320.01")

        proposals, conflicts = self.store.rule_proposals(1, source, SHEET)
        self.assertEqual([(row["line"], code) for row, code, _ in proposals], [(1, "780.01")])
        self.assertEqual([(row["line"], codes) for row, codes in conflicts], [(4, "649.01, 780.01")])
        self.assertEqual(self.store.rule_proposals(2, source, SHEET), ([], []))

    def test_applying_old_proposals_does_not_overwrite_newer_decisions(self):
        source = self.save_movements([
            ("01.11.2026", "Masraf A", "-25,00", "TRY"),
            ("01.11.2026", "Masraf B", "-25,00", "TRY"),
            ("01.11.2026", "Masraf C", "-25,00", "TRY"),
        ])
        for suffix in ("A", "B", "C"):
            self.store.save_rule(1, "exact", f"Masraf {suffix}", "TRY", -1, "780.01")
        proposals, _ = self.store.rule_proposals(1, source, SHEET)
        self.assertEqual(len(proposals), 3)

        with self.store.db:
            self.store.db.execute(
                "UPDATE movement SET code=? WHERE source=? AND sheet=? AND line=?",
                ("780.99", source, SHEET, 1),
            )
        self.store.save_rule(1, "exact", "Masraf B", "TRY", -1, "780.98")

        self.assertEqual(self.store.apply_rule_proposals(1, source, SHEET, proposals), 1)
        self.assertEqual(self.codes(source), {1: "780.99", 2: "", 3: "780.01"})


class ZirveExportTests(unittest.TestCase):
    def test_xls_preserves_column_layout_dates_amounts_and_text_codes(self):
        rows = [
            {"date": "2026-11-01 15:30:00", "description": "Şirket tahsilatı",
             "amount": "125.50", "code": "120.01.002"},
            {"date": "2026-11-02", "description": "Banka masrafı",
             "amount": "-12.75", "code": "780.01.003"},
        ]
        with TemporaryDirectory() as directory:
            output = Path(directory) / "Zirve_Taslak.xls"
            write_xls(output, rows)
            content = output.read_bytes()

        self.assertEqual(content[:8].hex(), "d0cf11e0a1b11ae1")
        workbook = xlrd.open_workbook(file_contents=content)
        sheet = workbook.sheet_by_name(SHEET)
        self.assertEqual(sheet.nrows, 3)
        self.assertEqual(sheet.row_values(0), [
            "Tarih", "Fiş No", "İşlem Açıklaması", "Borç", "Alacak", "",
            "İşlem Tutarı", "Karşılık Hesap Kodu",
        ])
        self.assertEqual(sheet.row_values(1)[1:], [1, "Şirket tahsilatı", 125.5, 0, "", 125.5, "120.01.002"])
        self.assertEqual(sheet.row_values(2)[1:], [2, "Banka masrafı", 0, 12.75, "", -12.75, "780.01.003"])
        for index in (1, 2):
            with self.subTest(index=index):
                self.assertEqual(sheet.cell_type(index, 0), xlrd.XL_CELL_DATE)
                self.assertEqual(
                    xlrd.xldate_as_datetime(sheet.cell_value(index, 0), workbook.datemode).date(),
                    date(2026, 11, index),
                )
                self.assertEqual(sheet.cell_type(index, 7), xlrd.XL_CELL_TEXT)


if __name__ == "__main__":
    unittest.main()
