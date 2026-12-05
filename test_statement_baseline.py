import unittest

from statements import detect, parse, read_sheets


class StatementBaselineTests(unittest.TestCase):
    def test_headerless_bank_layouts(self):
        cases = (
            (
                "Kuveyt Türk TRY.xls",
                [
                    ("01.11.2026", None, "Sentetik giriş", "100,00", "100,00"),
                    ("02.11.2026", None, "Sentetik çıkış", "(12,50)", "87,50"),
                ],
                "TRY",
            ),
            (
                "Ziraat EUR.xls",
                [
                    ("01.11.2026", None, None, "100,00", "100,00", "Sentetik giriş", None, None, None, None, None),
                    ("02.11.2026", None, "-12,50", None, "87,50", "Sentetik çıkış", None, None, None, None, None),
                ],
                "EUR",
            ),
        )
        for filename, rows, currency in cases:
            with self.subTest(filename=filename):
                mapping = detect(rows, filename)
                self.assertIsNotNone(mapping)
                self.assertEqual(mapping.start, 1)
                movements, issues = parse(rows, mapping)
                self.assertEqual(movements, [
                    (1, "2026-11-01 00:00:00", "Sentetik giriş", "100.00", "100.00", currency),
                    (2, "2026-11-02 00:00:00", "Sentetik çıkış", "-12.50", "87.50", currency),
                ])
                self.assertEqual(issues, [])

    def test_repeated_header_and_summaries_preserve_source_line_numbers(self):
        rows = [
            ("Para birimi", "TL"),
            ("Tarih", "Açıklama", "İşlem tutarı", "Bakiye"),
            ("01.11.2026", "Örnek giriş", "100,00", "100,00"),
            ("01.11.2026", "Günsonu Bakiyesi Kullanılabilir", "100,00", "100,00"),
            ("Açıklama", "Bakiye", "Tarih", "İşlem tutarı"),
            ("Örnek çıkış", "88,50", "02.11.2026", "-11,50"),
            ("Devreden bakiye", "88,50", None, None),
        ]
        mapping = detect(rows, "ornek.xlsx")
        self.assertIsNotNone(mapping)
        self.assertTrue(mapping.repeated_headers)
        movements, issues = parse(rows, mapping)
        self.assertEqual(movements, [
            (3, "2026-11-01 00:00:00", "Örnek giriş", "100.00", "100.00", "TRY"),
            (6, "2026-11-02 00:00:00", "Örnek çıkış", "-11.50", "88.50", "TRY"),
        ])
        self.assertEqual([line for line, _ in issues], [4, 5, 7])
        self.assertTrue(all(message.startswith("Bilgi:") for _, message in issues))

    def test_cp1254_csv_reads_direction_and_decimal_amounts(self):
        content = (
            "Tarih;Açıklama;Tutar (TL);B/A;Bakiye (TL)\n"
            "01.11.2026 10:15;Şablon giriş;2.000,20-;A;2.000,20\n"
            "2026-11-02 08:30;Şablon çıkış;1.250,40;B;749,80\n"
        ).encode("cp1254")
        rows = read_sheets(content, "ornek.csv")["CSV"]
        mapping = detect(rows, "ornek.csv")
        self.assertIsNotNone(mapping)
        movements, issues = parse(rows, mapping)
        self.assertEqual(movements, [
            (2, "2026-11-01 10:15:00", "Şablon giriş", "2000.20", "2000.20", "TRY"),
            (3, "2026-11-02 08:30:00", "Şablon çıkış", "-1250.40", "749.80", "TRY"),
        ])
        self.assertEqual(issues, [])

    def test_descending_balances_and_unreadable_values_are_reported(self):
        rows = [
            ("Tarih", "Açıklama", "Tutar", "Bakiye", "Para birimi"),
            ("03.11.2026", "Örnek giriş", "20,00", "111,00", "TRY"),
            ("02.11.2026", "Örnek çıkış", "-10,00", "90,00", "TRY"),
            ("01.11.2026", "Örnek açılış hareketi", "100,00", "100,00", "TRY"),
            ("31.10.2026", "Farklı dövizli örnek", "5,00", "5,00", "EUR"),
            ("30.10.2026", "Bakiye ve döviz belirsiz", "10,00", "okunamıyor", ""),
            ("29.10.2026", "Tutar belirsiz", "okunamıyor", "100,00", "TRY"),
        ]
        mapping = detect(rows, "ornek.xlsx")
        self.assertIsNotNone(mapping)
        movements, issues = parse(rows, mapping)
        self.assertEqual([row[0] for row in movements], [2, 3, 4, 5, 6])
        self.assertEqual(movements[-2][5], "EUR")
        self.assertEqual(movements[-1][3:], ("10.00", None, ""))
        self.assertEqual(issues, [
            (6, "Bakiye okunamadı. Hareket kaydedildi."),
            (6, "Para birimi doğrulanamadı. TL varsayılmadı."),
            (7, "Tutar veya bakiye okunamadı."),
            (2, "Bakiye geçiş farkı 1.00 TRY"),
        ])


if __name__ == "__main__":
    unittest.main()
