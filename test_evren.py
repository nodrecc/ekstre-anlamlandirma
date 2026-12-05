from io import BytesIO
import json
import unittest
from unittest.mock import patch

from evren_client import (
    ACCOUNT_TYPES, BASE_URL, MODELS, account_type, classify, classify_accounts, classify_counterparties,
    endpoint_url, parse_response,
)
from statements import Mapping
from storage import Store


def response(suggestions):
    return json.dumps({"choices": [{"message": {
        "content": json.dumps({"oneriler": suggestions})
    }}]}).encode()


class EvrenTests(unittest.TestCase):
    def test_masked_account_request_sends_only_aliases_and_fixed_account_types(self):
        records = [
            {"id": "1", "yon": "cikis", "isaretler": ["fatura", "elektrik_hizmeti"],
             "adaylar": {"A1": "fatura_kurumu", "A2": "guvence_bedeli"},
             "description": "Örnek elektrik şirketi, abone 12345", "code": "329.01"},
            {"id": "2", "yon": "cikis", "isaretler": ["fatura", "elektrik_hizmeti"],
             "adaylar": {"A1": "elektrik_gideri", "A2": "elektrik_gideri"}},
            {"id": "3", "yon": "cikis", "isaretler": ["fatura"], "adaylar": {"A1": "satici"}},
        ]
        with patch("evren_client.build_opener") as opener:
            connection = opener.return_value.open
            connection.return_value = BytesIO(response([
                {"id": "1", "aday": "A1"}, {"id": "2", "aday": "A2"}, {"id": "3", "aday": None},
            ]))
            self.assertEqual(classify_accounts(BASE_URL, "test-key", MODELS[0], records),
                             {"1": "A1", "2": None, "3": None})
            sent = json.loads(json.loads(connection.call_args.args[0].data)["messages"][1]["content"])
            self.assertEqual(sent, {
                "hesap_turleri": {kind: ACCOUNT_TYPES[kind] for kind in
                                 ("fatura_kurumu", "guvence_bedeli", "elektrik_gideri", "satici")},
                "hareketler": [{key: record[key] for key in ("id", "yon", "isaretler", "adaylar")} for record in records],
            })
            for replacement in ({"adaylar": {"329.01": "fatura_kurumu"}},
                                {"adaylar": {"A1": "Örnek şirket hesabı"}},
                                {"isaretler": ["Örnek abone numarası 12345"]}):
                with self.assertRaises(ValueError):
                    classify_accounts(BASE_URL, "test-key", MODELS[0], [{**records[0], **replacement}])
            self.assertEqual(connection.call_count, 1)
            connection.return_value = BytesIO(response([{"id": "1", "aday": "329.01"}]))
            with self.assertRaises(ValueError):
                classify_accounts(BASE_URL, "test-key", MODELS[0], records[:1])

        self.assertEqual(account_type("329.01", "Örnek kurum A.Ş."), "diger_ticari_borc")
        self.assertEqual(account_type("730.18.01", "Elektrik Giderleri"), "elektrik_gideri")
        self.assertEqual(account_type("770.01", "Elektrik Güvence Bedeli"), "guvence_bedeli")
        self.assertEqual(account_type("770.02", "Banka İşlem Masrafları"), "banka_masrafi")

    def test_request_sends_fixed_labels_and_validates_response(self):
        record = {"id": "1", "yon": "giris", "isaretler": ["pos"], "adaylar": ["pos"],
                  "description": "MÜŞTERİ ADI TR00000123"}
        suggestion = {"id": "1", "kategori": "pos"}
        with patch("evren_client.build_opener") as opener:
            connection = opener.return_value.open
            connection.return_value = BytesIO(response([suggestion]))
            self.assertEqual(classify(BASE_URL, "test-key", MODELS[0], [record]),
                             {"1": "pos"})
            request = connection.call_args.args[0]
            payload = json.loads(request.data)
            sent = json.loads(payload["messages"][1]["content"])
            self.assertEqual(sent["hareketler"], [{key: record[key] for key in
                                                   ("id", "yon", "isaretler", "adaylar")}])
        for invalid in ([], [suggestion, suggestion], [{"id": "2", "kategori": "pos"}],
                        [{"id": "1", "kategori": "kasa"}]):
            with self.assertRaises(ValueError):
                parse_response(response(invalid), [record])
        with self.assertRaises(ValueError):
            endpoint_url("https://evren.ssyz.org.tr.example.com/v1")

    def test_queue_and_apply_recheck_local_state(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.execute("INSERT INTO taxpayer(id, name) VALUES(1, 'Test')")
        store.save_accounts(1, [("108", "POS"), ("108.01", "POS detay"), ("120.01", "Test Cari")])
        source, _ = store.add_source(1, "test.csv", b"synthetic")
        store.replace_sheet(source, "CSV", [
            ("01.11.2026", "123PEŞİNSATIŞ MÜŞTERİ ADI", "25", "TRY"),
            ("02.11.2026", "POS tahsilatı kesin", "25", "TRY"),
            ("03.11.2026", "POS tahsilatı çakışma", "25", "TRY"),
            ("04.11.2026", "POS tahsilatı uyarı", "25", "TRY"),
            ("05.11.2026", "Havale MÜŞTERİ ADI", "25", "TRY"),
        ], Mapping(start=1, columns={"date": 0, "description": 1, "amount": 2, "currency": 3}))
        store.save_rule(1, "contains", "kesin", "TRY", 1, "108.01")
        store.save_rule(1, "contains", "çakışma", "TRY", 1, "108.01")
        store.save_rule(1, "exact", "POS tahsilatı çakışma", "TRY", 1, "120.01")
        with store.db:
            store.db.execute("INSERT INTO issue VALUES(?, 'CSV', 4, 'Veri hatası')", (source,))
        candidates, options = store.evren_candidates(1, source, "CSV")
        self.assertEqual([row["line"] for row, _ in candidates], [1])
        self.assertEqual(candidates[0][1], {"yon": "giris", "isaretler": ["pos"], "adaylar": ["pos"]})
        self.assertEqual(options["pos"], ("108.01",))
        row = candidates[0][0]
        self.assertEqual(store.apply_evren_proposals(1, source, "CSV", [(row, "pos", "120.01")]), 0)
        self.assertEqual(store.apply_evren_proposals(1, source, "CSV", [(row, "pos", "108.01")]), 1)
        self.assertEqual(store.apply_evren_proposals(1, source, "CSV", [(row, "pos", "108.01")]), 0)

    def test_counterparty_request_masks_local_data_and_rejects_unsupported_roles(self):
        records = [
            {"id": "1", "yon": "giris", "adaylar": {"A1": "alici", "A2": "gonderen"},
             "description": "Örnek Müşteri TR00000123", "code": "120.555", "amount": "12345"},
            {"id": "2", "yon": "cikis", "adaylar": {"A1": "alici", "A2": "gonderen"}},
            {"id": "3", "yon": "giris", "adaylar": {"A1": "belirsiz", "A2": "alici"}},
            {"id": "4", "yon": "giris", "adaylar": {"A1": "gonderen", "A2": "gonderen"}},
            {"id": "5", "yon": "giris", "adaylar": {"A1": "alici", "A2": "gonderen"}},
        ]
        model_choices = [{"id": str(i), "aday": alias}
                         for i, alias in enumerate(("A2", "A1", "A1", "A1", "A1"), 1)]
        with patch("evren_client.build_opener") as opener:
            connection = opener.return_value.open
            connection.return_value = BytesIO(response(model_choices))
            self.assertEqual(classify_counterparties(BASE_URL, "test-key", MODELS[0], records),
                             {"1": "A2", "2": "A1", "3": None, "4": None, "5": None})
            payload = json.loads(connection.call_args.args[0].data)
            sent = json.loads(payload["messages"][1]["content"])
            self.assertEqual(sent, {"hareketler": [
                {key: record[key] for key in ("id", "yon", "adaylar")} for record in records
            ]})

            for roles in ({"120.555": "gonderen", "A2": "alici"}, {"A1": "Örnek Müşteri", "A2": "alici"}):
                with self.assertRaises(ValueError):
                    classify_counterparties(BASE_URL, "test-key", MODELS[0], [{**records[0], "adaylar": roles}])
            self.assertEqual(connection.call_count, 1)
            connection.return_value = BytesIO(response([{"id": "1", "aday": "A9"}]))
            with self.assertRaises(ValueError):
                classify_counterparties(BASE_URL, "test-key", MODELS[0], records[:1])

    def test_selected_catalog_transfer_conflicts_require_matching_roles_and_fresh_review(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.execute("INSERT INTO taxpayer(id, name) VALUES(1, 'Test')")
        store.save_accounts(1, [
            ("120.01", "Mavi Mobilya Ltd. Şti."),
            ("320.01", "Kuzey Ulaşım Ltd. Şti."),
            ("331.01", "Güneş Tekstil A.Ş."),
        ])
        source, _ = store.add_source(1, "test.csv", b"synthetic-transfer")
        incoming = "Para Transferi, Gönderen Adı: Mavi Mobilya Ltd. Şti., Alıcı Ünvanı: Güneş Tekstil A.Ş."
        outgoing = "Giden EFT / Gönderen: Güneş Tekstil A.Ş. / Alıcı: Kuzey Ulaşım Ltd. Şti."
        ambiguous = "EFT / Gönderen/Alıcı: Mavi Mobilya Ltd. Şti. / Güneş Tekstil A.Ş."
        descriptions = [incoming, outgoing, ambiguous, incoming, incoming + " / kayıtlı kural çakışması",
                        "EFT masrafı / Mavi Mobilya Ltd. Şti. / Güneş Tekstil A.Ş."]
        amounts = ["100", "-120", "150", "50", "60", "-1"]
        store.replace_sheet(source, "CSV", [
            ("01.11.2026", description, amount, "TRY") for description, amount in zip(descriptions, amounts)
        ], Mapping(start=1, columns={"date": 0, "description": 1, "amount": 2, "currency": 3}))
        store.save_rule(1, "contains", "kayıtlı kural çakışması", "TRY", 1, "120.01")
        store.save_rule(1, "contains", "kural çakışması", "TRY", 1, "331.01")
        with store.db:
            store.db.execute("INSERT INTO issue VALUES(?, 'CSV', 4, 'Kontrol gerekiyor')", (source,))

        self.assertEqual(store.evren_candidates(1, source, "CSV")[0], [])
        candidates = store.evren_counterparty_candidates(1, source, "CSV")
        self.assertEqual([(row["line"], features) for row, features, _ in candidates], [
            (1, {"yon": "giris", "adaylar": {"A1": "gonderen", "A2": "alici"}}),
            (2, {"yon": "cikis", "adaylar": {"A1": "alici", "A2": "gonderen"}}),
            (3, {"yon": "giris", "adaylar": {"A1": "belirsiz", "A2": "belirsiz"}}),
        ])
        reviewed = store.evren_counterparty_candidates(1, source, "CSV", {1})
        self.assertEqual(reviewed, candidates[:1])
        row, _, options = reviewed[0]
        self.assertEqual(options, {"A1": ("120.01",), "A2": ("331.01",)})
        self.assertEqual(store.apply_evren_proposals(1, source, "CSV", [(row, "A2", "331.01")],
                                                    reviewed_conflicts=reviewed), 0)
        self.assertEqual(store.apply_evren_proposals(1, source, "CSV", [(candidates[1][0], "A1", "320.01")],
                                                    reviewed_conflicts=reviewed), 0)
        with store.db:
            store.db.execute("INSERT INTO issue VALUES(?, 'CSV', 1, 'Yeni kontrol gerekiyor')", (source,))
        approved = [(row, "A1", "120.01")]
        self.assertEqual(store.apply_evren_proposals(1, source, "CSV", approved, reviewed_conflicts=reviewed), 0)
        with store.db:
            store.db.execute("DELETE FROM issue WHERE source=? AND line=1", (source,))
        self.assertEqual(store.apply_evren_proposals(1, source, "CSV", approved, reviewed_conflicts=reviewed), 1)
        self.assertEqual(store.apply_evren_proposals(1, source, "CSV", approved, reviewed_conflicts=reviewed), 0)

    def test_incoming_uses_sender_and_bills_with_local_suggestions_can_be_reviewed(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.execute("INSERT INTO taxpayer VALUES(1, 'Test')")
        store.save_accounts(1, [
            ("120.01", "Kurmaca Güvenlik Sistemleri Tekstil Ticaret A.Ş."),
            ("331.01", "Örnek Ortak"),
            ("320.01", "Türk Telekom"),
        ])
        source, _ = store.add_source(1, "test.csv", b"synthetic-bills")
        descriptions = [
            "Ödeme - Gönderen:KURMACA GÜV.SİSTEMLERİ TEKS.TİC.A.Ş., Alıcı:Örnek Ortak, FAST Para Transferi",
            "Gönderen:Bilinmeyen Firma, Alıcı:Örnek Ortak, FAST Para Transferi",
            "Yetkili: Başka Kişi, Nakit Yatırma, Adı Soyadı: Örnek Ortak",
            "Gönderen:Örnek Ortak, Alıcı:İşletme Örneği, FAST Para Transferi",
            "Tesisat No:00001,Kurum Adı:Enerjisa",
            "Tesisat No:00002,Kurum Adı:Türk Telekom",
        ]
        store.replace_sheet(source, "CSV", [
            ("01.11.2026", text, "-10" if i >= 4 else "10", "TRY") for i, text in enumerate(descriptions)
        ], Mapping(start=1, columns={"date": 0, "description": 1, "amount": 2, "currency": 3}))
        matches, _ = store.reviewable_rule_proposals(1, source, "CSV")
        self.assertEqual({row["line"]: code for row, code, _ in matches},
                         {1: "120.01", 4: "331.01", 6: "320.01"})
        candidates, codes = store.evren_second_opinions(1, source, "CSV", {1, 5, 6})
        self.assertEqual(codes[6], "320.01")
        self.assertEqual([(row["line"], features["isaretler"]) for row, features, _ in candidates], [
            (1, ["transfer"]), (5, ["fatura", "elektrik_hizmeti"]), (6, ["fatura", "telekom_hizmeti"]),
        ])
        _, features, options = candidates[-1]
        self.assertEqual(features["adaylar"], {"A1": "fatura_kurumu"})
        self.assertEqual(options, {"A1": ("320.01",)})
        with patch("evren_client.build_opener") as opener:
            connection = opener.return_value.open
            connection.return_value = BytesIO(response([{"id": "1", "aday": "A1"}]))
            record = {"id": "1", **features}
            self.assertEqual(classify_accounts(BASE_URL, "test-key", MODELS[0], [record]), {"1": "A1"})
            data = json.loads(connection.call_args.args[0].data)
            self.assertEqual(json.loads(data["messages"][1]["content"])["hareketler"], [record])
