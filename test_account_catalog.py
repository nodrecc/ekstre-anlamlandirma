from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook

from account_catalog import account_matches, account_name_index, bill_institution_accounts, read_zirve_accounts


def find_accounts(description, accounts):
    return account_matches(description, account_name_index(accounts))


class AccountCatalogTests(unittest.TestCase):
    def test_explicit_bill_institution_matches_short_provider_without_deposit_account(self):
        accounts = {"329.01": "ENERJİSA A.Ş", "770.00.06": "Enerjisa Güvence Bedeli",
                    "730.18.01": "Elektrik Giderleri"}
        description = "Tesisat No:00001,Kurum Adı:Enerjisa Toroslar, Elektrik Fatura Ödemesi"
        self.assertEqual(bill_institution_accounts(description, accounts), {"329.01": "ENERJİSA A.Ş"})
        self.assertEqual(bill_institution_accounts("Enerjisa Toroslar, Elektrik Fatura Ödemesi", accounts), {})

    def test_imported_zirve_account_matches_expanded_statement_name(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Hesap_Plani.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(("Hesap Kodu", "Hesap Adı", "Detay E/H"))
            sheet.append(("320", "Satıcılar", "H"))
            sheet.append(("320.10", "ÖRNEK LTD. İTH. İHRA. ŞRK.", "E"))
            workbook.save(path)
            accounts = dict(read_zirve_accounts(path))

        self.assertEqual(
            find_accounts("Giden EFT / ÖRNEK LİMİTED İTHALAT İHRACAT ŞİRKETİ / FATURA", accounts),
            {"320.10": "ÖRNEK LTD. İTH. İHRA. ŞRK."},
        )

    def test_dotted_aliases_match_in_both_directions(self):
        cases = [
            ("Örnek İthalat İhracat Limited Şirketi", "ÖRNEK.İTH.İHR.LMTD.ŞRKT."),
            ("Pınar Yapı Anonim Şirketi", "PINAR YAPI A.Ş."),
            ("İnci İnşaat Sanayi ve Ticaret Limited Şirketi", "İNCİ İNŞ.SAN.VE TİC.LDT.ŞTİ."),
            ("Poyraz Tekstil Hizmetleri Limited Şirketi", "POYRAZ TEKS.HİZM.LTD.ŞTİ."),
            ("Poyraz Mühendislik İmalat Sanayii ve Ticaret Limited Şirketi", "POYRAZ MÜH.İML.SAN.TİC.LTDŞTİ"),
        ]
        for full, abbreviated in cases:
            with self.subTest(full=full):
                self.assertEqual(find_accounts(full, {"320.10": abbreviated}), {"320.10": abbreviated})
                self.assertEqual(find_accounts(abbreviated, {"320.10": full}), {"320.10": full})

    def test_company_type_disambiguates_similar_accounts(self):
        accounts = {"320.10": "Örnek Gıda Ltd. Şti.", "320.20": "Örnek Gıda A.Ş."}
        self.assertEqual(
            find_accounts("FAST ÖRNEK GIDA ANONİM ŞİRKETİ", accounts),
            {"320.20": "Örnek Gıda A.Ş."},
        )
        self.assertEqual(find_accounts("FAST ÖRNEK GIDA", accounts), accounts)
        self.assertEqual(find_accounts("FAST ÖRNEK GIDA LİMİTED ŞİRKETİ", {"320.20": accounts["320.20"]}), {})
        self.assertEqual(find_accounts("FAST / ÖRNEK GIDA AS / FATURA", accounts), {"320.20": accounts["320.20"]})

    def test_separate_description_fields_do_not_form_a_title(self):
        accounts = {"320.10": "Mavi Yel Ltd. Şti."}
        self.assertEqual(find_accounts("FAST / MAVİ / YEL / FATURA", accounts), {})

    def test_company_suffix_prevents_matching_words_from_the_memo(self):
        accounts = {"320.10": "Örnek Gıda İhracat Ltd. Şti."}
        self.assertEqual(find_accounts("EFT ÖRNEK GIDA LTDŞTİ İHRACAT FATURASI", accounts), {})

    def test_longer_explicit_title_does_not_match_shorter_account(self):
        accounts = {"320.10": "Örnek Gıda Ltd. Şti."}
        self.assertEqual(find_accounts("EFT ÖRNEK GIDA BİLİŞİM LİMİTED ŞİRKETİ", accounts), {})
        self.assertEqual(find_accounts("EFT ÖRNEK GIDA LTD. ŞTİ. BİLİŞİM FATURASI", accounts), accounts)

    def test_equivalent_titles_with_different_codes_remain_candidates(self):
        accounts = {"120.01": "Örnek Gıda Sanayii A.Ş.", "320.10": "ÖRNEK GIDA SAN. AŞ"}
        self.assertEqual(find_accounts("FAST / ÖRNEK GIDA SANAYİ ANONİM ŞİRKETİ / FATURA", accounts), accounts)

    def test_abbreviated_activity_words_and_repeated_bank_title(self):
        accounts = {"120.01": "Mavi Tekstil Tic. Paz. AŞ"}
        title = "MAVİ TEKSTİL TİCARET PAZARLAMA ANONİM ŞİRKETİ"
        self.assertEqual(find_accounts(f"{title} GÖNDEREN {title}", accounts), accounts)
        longer = "MAVİ TEKSTİL TİCARET PAZARLAMA KONFEKSİYON ANONİM ŞİRKETİ"
        self.assertEqual(find_accounts(f"{longer} GÖNDEREN {longer}", accounts), {})

    def test_single_common_name_or_generic_terms_are_insufficient(self):
        accounts = {"320.10": "Örnek Ltd. Şti.", "320.20": "İthalat İhracat Ltd. Şti."}
        self.assertEqual(find_accounts("Örnek Limited Şirketi", accounts), {})
        self.assertEqual(find_accounts("İthalat İhracat Limited Şirketi", accounts), {})
        self.assertEqual(find_accounts("Dış Ticaret Limited Şirketi", {"320.30": "Dış Tic. Ltd. Şti."}), {})
        self.assertEqual(find_accounts("Örnek Gıda İhracat AŞ", {"320.10": "Örnek Gıda İth. Ltd. Şti."}), {})

    def test_incomplete_evidence_does_not_choose_the_shorter_title(self):
        accounts = {"320.10": "Mavi Yel Ltd. Şti.", "320.20": "Mavi Yel Bilişim Ltd. Şti."}
        self.assertEqual(find_accounts("EFT MAVİ YEL", accounts), accounts)
        self.assertEqual(
            find_accounts("Örnek Gıda İhracat A.Ş.", {"320.10": "Örnek Gıda Ltd. Şti."}), {},
        )

    def test_initials_at_the_start_of_a_title_are_preserved(self):
        accounts = {"320.10": "A S Endüstriyel Yapılar Ltd. Şti."}
        self.assertEqual(find_accounts("EFT A S ENDÜSTRİYEL YAPILAR LİMİTED ŞİRKETİ", accounts), accounts)
        self.assertEqual(find_accounts("EFT ENDÜSTRİYEL YAPILAR LİMİTED ŞİRKETİ", accounts), {})


if __name__ == "__main__":
    unittest.main()
