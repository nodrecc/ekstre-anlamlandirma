from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook

from statements import Mapping
from storage import Store
from voucher_history import journal_entries, learn_from_voucher


SHEET = "Sayfa1"
BANK_CODE = "102.01"
VOUCHER_ACCOUNT = "320.10"
STATEMENT_NAME = "Kuzeyova Limited İthalat İhracat Şirketi"
CATALOG_NAME = "Kuzeyova Ltd. İth. İhra. Şrk."
DESCRIPTION = f"FAST - {STATEMENT_NAME}"
MAPPING = Mapping(1, {"date": 0, "description": 1, "amount": 2}, "TRY")


class VoucherAccountMatchingTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        with self.store.db:
            self.store.db.executemany(
                "INSERT INTO taxpayer(id, name) VALUES(?, ?)",
                [(1, "Test Mükellefi A"), (2, "Test Mükellefi B")],
            )

    def statement(self, taxpayer, rows):
        name = "Sentetik_Ekstre.xlsx"
        source, _ = self.store.add_source(taxpayer, name, b"synthetic statement")
        self.store.replace_sheet(source, SHEET, rows, MAPPING)
        return source

    def movements(self, source):
        return list(self.store.db.execute(
            "SELECT * FROM movement WHERE source=? AND sheet=? ORDER BY line",
            (source, SHEET),
        ))

    def journal(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "Sentetik_Yevmiye.xlsx"
        book = Workbook()
        sheet = book.active
        memo = f"Banka Ekstresi - 02.11.2026 - {DESCRIPTION}"
        sheet.append(("Madde No: 1",))
        sheet.append(("320", "Satıcılar", None, None, None, None, "125,50"))
        sheet.append((VOUCHER_ACCOUNT, CATALOG_NAME))
        sheet.append((None, None, None, None, memo, "125,50"))
        sheet.append((None, None, "102", "Bankalar", None, None, None, "125,50"))
        sheet.append((None, None, BANK_CODE, "Örnek banka"))
        sheet.append((None, None, None, None, memo, "125,50"))
        book.save(path)
        book.close()
        return list(journal_entries(path))

    def test_approved_journal_rule_has_priority_and_stays_with_its_taxpayer(self):
        rows = [("02.11.2026", DESCRIPTION, "-125,50")]
        source = self.statement(1, rows)
        other_source = self.statement(2, rows)
        self.store.save_accounts(1, [
            (VOUCHER_ACCOUNT, "Önceki Hesap Unvanı"),
            ("320.99", CATALOG_NAME),
        ])
        self.store.save_accounts(2, [("320.20", CATALOG_NAME)])

        proposals, conflicts = self.store.rule_proposals(1, source, SHEET)
        self.assertEqual([code for _, code, _ in proposals], ["320.99"])
        self.assertEqual(conflicts, [])

        entries = self.journal()
        self.assertEqual([(item[0], item[4], item[5]) for item in entries], [
            (VOUCHER_ACCOUNT, Decimal("125.50"), 1),
            (BANK_CODE, Decimal("125.50"), -1),
        ])
        candidates, skipped, paired = learn_from_voucher(
            entries, BANK_CODE, self.movements(source),
        )
        self.assertEqual((paired, skipped), (1, []))
        self.assertEqual(
            [(item.code, item.currency, item.direction, item.count) for item in candidates],
            [(VOUCHER_ACCOUNT, "TRY", -1, 1)],
        )
        self.assertEqual(self.store.save_historical_rules(1, candidates), 1)

        proposals, conflicts = self.store.rule_proposals(1, source, SHEET)
        self.assertEqual([code for _, code, _ in proposals], [VOUCHER_ACCOUNT])
        self.assertEqual(conflicts, [])
        self.assertEqual(self.store.apply_rule_proposals(1, source, SHEET, proposals), 1)
        self.assertEqual(self.movements(source)[0]["code"], VOUCHER_ACCOUNT)

        other_proposals, conflicts = self.store.rule_proposals(2, other_source, SHEET)
        self.assertEqual([code for _, code, _ in other_proposals], ["320.20"])
        self.assertEqual(conflicts, [])
        self.assertEqual(self.movements(other_source)[0]["code"], "")

    def test_journal_does_not_learn_from_multiple_identical_statement_rows(self):
        row = ("02.11.2026", DESCRIPTION, "-125,50")
        source = self.statement(1, [row, row])

        candidates, skipped, paired = learn_from_voucher(
            self.journal(), BANK_CODE, self.movements(source),
        )

        self.assertEqual((candidates, paired), ([], 0))
        self.assertEqual(len(skipped), 1)
        self.assertIn("birden fazla hareket", skipped[0][2])

    def test_equivalent_account_names_with_different_codes_are_a_conflict(self):
        source = self.statement(1, [("02.11.2026", DESCRIPTION, "-125,50")])
        self.store.save_accounts(1, [
            (VOUCHER_ACCOUNT, CATALOG_NAME),
            ("320.20", STATEMENT_NAME),
        ])

        proposals, conflicts = self.store.rule_proposals(1, source, SHEET)

        self.assertEqual(proposals, [])
        self.assertEqual([(row["line"], codes) for row, codes in conflicts], [
            (1, "320.10, 320.20"),
        ])
        self.assertEqual(self.movements(source)[0]["code"], "")


if __name__ == "__main__":
    unittest.main()
