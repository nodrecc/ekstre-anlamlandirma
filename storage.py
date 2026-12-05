from dataclasses import asdict
from decimal import Decimal
from hashlib import sha256
import json
import sqlite3

from statements import normalized, parse
from account_catalog import (
    account_name_index, bill_institution_accounts, movement_account_matches, transfer_account_roles,
)
from evren_client import (
    account_type, bill_features, counterparty_choice, local_account_options, masked_features, second_opinion_features,
)


_REVIEW_ACCOUNT_TYPES = {
    "elektrik_hizmeti": {"elektrik_gideri"},
    "telekom_hizmeti": {"haberlesme_gideri"},
    "nakit": {"kasa"},
    "pos": {"pos"},
    "islem_masrafi": {"banka_masrafi"},
    "kredi": {"kredi", "finansman_gideri"},
    "mevduat_faizi": {"faiz_geliri"},
    "kredi_faizi": {"finansman_gideri"},
    "vergi": {"vergi"},
    "sgk": {"sgk"},
    "ucret": {"personel"},
    "cek_tahsili": {"cek_tahsili"},
    "cek_odemesi": {"cek_odemesi"},
}


def matches_pattern(text, pattern, mode):
    return bool(pattern) and (text == pattern or (mode == "contains" and pattern in text))


def movement_direction(amount):
    value = Decimal(amount)
    return (value > 0) - (value < 0)


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS taxpayer (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE
            );
            CREATE TABLE IF NOT EXISTS source (
                id INTEGER PRIMARY KEY, taxpayer INTEGER NOT NULL REFERENCES taxpayer,
                name TEXT NOT NULL, digest TEXT NOT NULL, original BLOB NOT NULL,
                UNIQUE(taxpayer, digest)
            );
            CREATE TABLE IF NOT EXISTS sheet (
                source INTEGER NOT NULL REFERENCES source, name TEXT NOT NULL,
                mapping TEXT, PRIMARY KEY(source, name)
            );
            CREATE TABLE IF NOT EXISTS movement (
                source INTEGER, sheet TEXT, line INTEGER, date TEXT, description TEXT,
                amount TEXT, balance TEXT, currency TEXT, code TEXT NOT NULL DEFAULT '',
                PRIMARY KEY(source, sheet, line),
                FOREIGN KEY(source, sheet) REFERENCES sheet(source, name)
            );
            CREATE TABLE IF NOT EXISTS issue (
                source INTEGER, sheet TEXT, line INTEGER, message TEXT,
                FOREIGN KEY(source, sheet) REFERENCES sheet(source, name)
            );
            CREATE TABLE IF NOT EXISTS profile (
                taxpayer INTEGER REFERENCES taxpayer, signature TEXT, mapping TEXT,
                PRIMARY KEY(taxpayer, signature)
            );
            CREATE TABLE IF NOT EXISTS account_rule (
                taxpayer INTEGER NOT NULL REFERENCES taxpayer,
                mode TEXT NOT NULL CHECK(mode IN ('exact', 'contains')),
                pattern TEXT NOT NULL, label TEXT NOT NULL,
                currency TEXT NOT NULL, direction INTEGER NOT NULL CHECK(direction IN (-1, 1)),
                code TEXT NOT NULL,
                PRIMARY KEY(taxpayer, mode, pattern, currency, direction)
            );
            CREATE TABLE IF NOT EXISTS account_plan (
                taxpayer INTEGER NOT NULL REFERENCES taxpayer,
                code TEXT NOT NULL, name TEXT NOT NULL,
                PRIMARY KEY(taxpayer, code)
            );
        """)

    def accounts(self, taxpayer):
        return dict(self.db.execute(
            "SELECT code,name FROM account_plan WHERE taxpayer=? ORDER BY code", (taxpayer,),
        ))

    def save_accounts(self, taxpayer, entries):
        cleaned = {}
        for code, name in entries:
            code, name = code.strip(), name.strip()
            if not code or not name or any(char.isspace() for char in code):
                raise ValueError("Her satırda boşluksuz hesap kodu ve hesap adı bulunmalı.")
            if code in cleaned and cleaned[code] != name:
                raise ValueError(f"{code} koduna aynı listede birden fazla hesap adı verilmiş.")
            cleaned[code] = name
        with self.db:
            self.db.executemany(
                "INSERT INTO account_plan VALUES(?,?,?) "
                "ON CONFLICT(taxpayer,code) DO UPDATE SET name=excluded.name",
                ((taxpayer, code, name) for code, name in cleaned.items()),
            )
        return len(cleaned)

    def delete_account(self, taxpayer, code):
        self.delete_accounts(taxpayer, (code,))

    def delete_accounts(self, taxpayer, codes):
        with self.db:
            result = self.db.executemany(
                "DELETE FROM account_plan WHERE taxpayer=? AND code=?",
                ((taxpayer, code) for code in codes),
            )
        return result.rowcount

    def account_rules(self, taxpayer):
        return list(self.db.execute(
            "SELECT * FROM account_rule WHERE taxpayer=? ORDER BY label COLLATE NOCASE, currency, direction, mode",
            (taxpayer,),
        ))

    def save_rule(self, taxpayer, mode, label, currency, direction, code):
        pattern = normalized(label)
        if not pattern or not currency or not code.strip():
            raise ValueError("Açıklama, para birimi ve hesap kodu gerekiyor.")
        with self.db:
            self.db.execute(
                "INSERT INTO account_rule VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(taxpayer,mode,pattern,currency,direction) DO UPDATE SET label=excluded.label,code=excluded.code",
                (taxpayer, mode, pattern, label.strip(), currency, direction, code.strip()),
            )

    def update_rule(self, rule, mode, label, currency, direction, code):
        label, currency, code = label.strip(), currency.strip(), code.strip()
        pattern = normalized(label)
        if not pattern or not currency or not code:
            raise ValueError("Açıklama, para birimi ve hesap kodu gerekiyor.")
        if mode not in ("exact", "contains") or direction not in (-1, 1):
            raise ValueError("Eşleşme türünü ve işlem yönünü kontrol edin.")
        keys = ("taxpayer", "mode", "pattern", "currency", "direction", "label", "code")
        try:
            with self.db:
                result = self.db.execute(
                    "UPDATE account_rule SET mode=?, pattern=?, label=?, currency=?, direction=?, code=? "
                    "WHERE taxpayer=? AND mode=? AND pattern=? AND currency=? AND direction=? AND label=? AND code=?",
                    (mode, pattern, label, currency, direction, code, *(rule[key] for key in keys)),
                )
                if not result.rowcount:
                    raise ValueError("Kural değişmiş veya silinmiş. Listeyi yeniden açıp tekrar deneyin.")
        except sqlite3.IntegrityError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY:
                raise ValueError("Bu açıklama kalıbı ve kapsamla başka bir kural zaten var.") from error
            raise

    def save_historical_rules(self, taxpayer, candidates):
        with self.db:
            result = self.db.executemany(
                "INSERT INTO account_rule VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(taxpayer,mode,pattern,currency,direction) DO NOTHING",
                ((taxpayer, rule.mode, normalized(rule.label), rule.label.strip(), rule.currency,
                  rule.direction, rule.code) for rule in candidates),
            )
        return result.rowcount

    def delete_rule(self, rule):
        keys = ("taxpayer", "mode", "pattern", "currency", "direction")
        with self.db:
            self.db.execute(
                "DELETE FROM account_rule WHERE taxpayer=? AND mode=? AND pattern=? AND currency=? AND direction=?",
                tuple(rule[key] for key in keys),
            )

    def delete_rules(self, rules):
        keys = ("taxpayer", "mode", "pattern", "currency", "direction", "label", "code")
        with self.db:
            result = self.db.executemany(
                "DELETE FROM account_rule WHERE taxpayer=? AND mode=? AND pattern=? AND currency=? AND direction=? "
                "AND label=? AND code=?",
                (tuple(rule[key] for key in keys) for rule in rules),
            )
        return result.rowcount

    def movements_in_rule_scope(self, taxpayer, source, sheet, currency, direction):
        rows = self.db.execute(
            "SELECT movement.* FROM movement JOIN source ON source.id=movement.source "
            "WHERE source.taxpayer=? AND movement.source=? AND sheet=? AND currency=? ORDER BY line",
            (taxpayer, source, sheet, currency),
        )
        return [row for row in rows if movement_direction(row["amount"]) == direction]

    def rule_proposals(self, taxpayer, source, sheet):
        matches, conflicts = self.reviewable_rule_proposals(taxpayer, source, sheet)
        return matches, [(row, ", ".join(codes)) for row, codes in conflicts]

    def reviewable_rule_proposals(self, taxpayer, source, sheet, *, include_rule_conflicts=True,
                                  all_transfer_parties=False):
        rules = {}
        for rule in self.account_rules(taxpayer):
            rules.setdefault((rule["currency"], rule["direction"]), []).append(rule)
        plan = self.accounts(taxpayer)
        catalog = account_name_index(plan)
        matches, conflicts = [], []
        rows = self.db.execute(
            "SELECT movement.* FROM movement JOIN source ON source.id=movement.source "
            "WHERE source.taxpayer=? AND movement.source=? AND sheet=? AND code='' ORDER BY line",
            (taxpayer, source, sheet),
        )
        for row in rows:
            direction = movement_direction(row["amount"])
            text = normalized(row["description"])
            hit = [rule for rule in rules.get((row["currency"], direction), [])
                   if matches_pattern(text, rule["pattern"], rule["mode"])]
            codes = {rule["code"] for rule in hit}
            if len(codes) == 1:
                matches.append((row, hit[0]["code"], " / ".join(rule["label"] for rule in hit)))
            elif len(codes) > 1:
                if include_rule_conflicts:
                    conflicts.append((row, tuple(sorted(codes))))
            elif row["currency"] and direction:
                description = row["description"]
                institutions = bill_institution_accounts(description, plan) if bill_features(description, direction) else {}
                accounts = institutions if len(institutions) == 1 else {}
                if not institutions:
                    accounts = movement_account_matches(
                        description, catalog, direction, all_transfer_parties=all_transfer_parties,
                    )
                if len(accounts) == 1:
                    code, name = next(iter(accounts.items()))
                    matches.append((row, code, f"Hesap planı · {name}"))
                elif len(accounts) > 1:
                    conflicts.append((row, tuple(sorted(accounts))))
        return matches, conflicts

    def apply_rule_proposals(self, taxpayer, source, sheet, selected, selected_conflicts=()):
        with self.db:
            # Start a write transaction before checking rules and movements so a
            # concurrent edit cannot change a reviewed proposal between steps.
            self.db.execute("BEGIN IMMEDIATE")
            current, conflicts = self.reviewable_rule_proposals(taxpayer, source, sheet)
            approved = {(tuple(row), code) for row, code, _ in selected}
            updates = [(code, source, sheet, row["line"]) for row, code, _ in current
                       if (tuple(row), code) in approved]
            chosen_codes = {tuple(row): code for row, code in selected_conflicts}
            for row, candidates in conflicts:
                code = chosen_codes.get(tuple(row))
                if code in candidates:
                    updates.append((code, source, sheet, row["line"]))
            result = self.db.executemany(
                "UPDATE movement SET code=? WHERE source=? AND sheet=? AND line=? AND code=''", updates,
            )
        return result.rowcount

    def _evren_review_rows(self, taxpayer, source, sheet):
        return self.db.execute("""
            SELECT movement.* FROM movement JOIN source ON source.id=movement.source
            WHERE source.taxpayer=? AND movement.source=? AND sheet=? AND code='' AND currency<>''
              AND NOT EXISTS (SELECT 1 FROM issue
                  WHERE issue.source=movement.source AND issue.sheet=movement.sheet
                    AND issue.line=movement.line AND issue.message NOT LIKE 'Bilgi:%')
            ORDER BY movement.line
        """, (taxpayer, source, sheet))

    def evren_candidates(self, taxpayer, source, sheet):
        matches, conflicts = self.reviewable_rule_proposals(taxpayer, source, sheet)
        excluded = {row["line"] for row, *_ in matches + conflicts}
        options = local_account_options(self.accounts(taxpayer))
        candidates = []
        for row in self._evren_review_rows(taxpayer, source, sheet):
            direction = movement_direction(row["amount"])
            if row["line"] in excluded or not direction:
                continue
            features = masked_features(row["description"], direction, options)
            if features:
                candidates.append((row, features))
        return candidates, options

    def evren_counterparty_candidates(self, taxpayer, source, sheet, lines=None):
        _, conflicts = self.reviewable_rule_proposals(
            taxpayer, source, sheet, include_rule_conflicts=False, all_transfer_parties=True,
        )
        by_line = {row["line"]: codes for row, codes in conflicts if lines is None or row["line"] in lines}
        if not by_line:
            return []
        catalog = account_name_index(self.accounts(taxpayer))
        candidates = []
        for row in self._evren_review_rows(taxpayer, source, sheet):
            codes = by_line.get(row["line"])
            if not codes:
                continue
            roles = transfer_account_roles(row["description"], catalog)
            direction = movement_direction(row["amount"])
            if roles is None or not direction:
                continue
            options = {f"A{i}": (code,) for i, code in enumerate(codes, 1)}
            features = {
                "yon": "giris" if direction > 0 else "cikis",
                "adaylar": {alias: roles.get(code, "belirsiz") for alias, (code,) in options.items()},
            }
            candidates.append((row, features, options))
        return candidates

    def evren_second_opinions(self, taxpayer, source, sheet, lines=None):
        matches, conflicts = self.reviewable_rule_proposals(taxpayer, source, sheet)
        codes = {row["line"]: code for row, code, _ in matches}
        conflicted = {row["line"] for row, _ in conflicts}
        plan = self.accounts(taxpayer)
        parents = {code[:i] for code in plan for i, char in enumerate(code) if char in ".-"}
        types = {code: account_type(code, name) for code, name in plan.items() if code not in parents}
        candidates = []
        for row in self._evren_review_rows(taxpayer, source, sheet):
            if row["line"] in conflicted or (lines is not None and row["line"] not in lines):
                continue
            masker = second_opinion_features if row["line"] in codes else bill_features
            features = masker(row["description"], movement_direction(row["amount"]))
            if features:
                signals = features["isaretler"]
                allowed = set().union(*(_REVIEW_ACCOUNT_TYPES.get(signal, ()) for signal in signals))
                eligible = {code: name for code, name in types.items() if name in allowed}
                if "fatura" in signals:
                    eligible.update((code, "fatura_kurumu") for code in bill_institution_accounts(row["description"], plan)
                                    if code in types)
                elif "transfer" in signals and (code := codes.get(row["line"])) in types and types[code]:
                    eligible[code] = types[code]
                options = {f"A{i}": (code,) for i, code in enumerate(eligible, 1)}
                if options:
                    features["adaylar"] = {alias: eligible[code] for alias, (code,) in options.items()}
                candidates.append((row, features, options))
        return candidates, codes

    def apply_evren_proposals(self, taxpayer, source, sheet, approved, *, reviewed_conflicts=None):
        approved = tuple(approved)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if reviewed_conflicts is None:
                current, options = self.evren_candidates(taxpayer, source, sheet)
                by_snapshot = {tuple(row): (features, options) for row, features in current}
            else:
                reviewed = {tuple(row): (features, options) for row, features, options in reviewed_conflicts}
                lines = {row["line"] for row, _, _ in approved}
                current = self.evren_counterparty_candidates(taxpayer, source, sheet, lines)
                by_snapshot = {tuple(row): (features, options) for row, features, options in current
                               if reviewed.get(tuple(row)) == (features, options)}
            updates = []
            for row, category, code in approved:
                if tuple(row) not in by_snapshot:
                    continue
                features, options = by_snapshot[tuple(row)]
                if (category in features["adaylar"] and code in options[category]
                        and (reviewed_conflicts is None or category == counterparty_choice(features))):
                    updates.append((code, source, sheet, row["line"]))
            result = self.db.executemany(
                "UPDATE movement SET code=? WHERE source=? AND sheet=? AND line=? AND code=''", updates)
        return result.rowcount

    def add_source(self, taxpayer, name, data):
        digest = sha256(data).hexdigest()
        with self.db:
            cursor = self.db.execute(
                "INSERT OR IGNORE INTO source(taxpayer,name,digest,original) VALUES(?,?,?,?)",
                (taxpayer, name, digest, data),
            )
            if cursor.rowcount:
                return cursor.lastrowid, True
            result = self.db.execute("SELECT id FROM source WHERE taxpayer=? AND digest=?", (taxpayer, digest))
            return result.fetchone()[0], False

    def reset_data(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for table in ("issue", "movement", "sheet", "source",
                          "profile", "account_rule", "account_plan", "taxpayer"):
                self.db.execute(f"DELETE FROM {table}")

    def delete_source(self, taxpayer, source, digest):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            target = self.db.execute(
                "SELECT 1 FROM source WHERE id=? AND taxpayer=? AND digest=?",
                (source, taxpayer, digest),
            ).fetchone()
            if target is None:
                return False
            self.db.execute("DELETE FROM issue WHERE source=?", (source,))
            self.db.execute("DELETE FROM movement WHERE source=?", (source,))
            self.db.execute("DELETE FROM sheet WHERE source=?", (source,))
            self.db.execute("DELETE FROM source WHERE id=?", (source,))
        return True

    def replace_sheet(self, source, sheet, rows, mapping, error=None):
        if mapping:
            movements, issues = parse(rows, mapping)
        else:
            message = error or ("Dosyada okunabilir hareket bulunamadı." if len(rows) <= 1
                                else "Sütunlar tanınmadı. Manuel eşleştirme gerekiyor.")
            movements, issues = [], [(None, message)]
        args = (source, sheet)
        with self.db:
            self.db.execute("INSERT INTO sheet VALUES(?,?,?) ON CONFLICT(source,name) "
                            "DO UPDATE SET mapping=excluded.mapping",
                            (*args, json.dumps(asdict(mapping)) if mapping else None))
            previous = {row[0]: tuple(row[1:]) for row in self.db.execute(
                "SELECT line,date,description,amount,balance,currency,code FROM movement WHERE source=? AND sheet=?", args)}
            self.db.execute("DELETE FROM movement WHERE source=? AND sheet=?", args)
            self.db.execute("DELETE FROM issue WHERE source=? AND sheet=?", args)
            for row in movements:
                old = previous.get(row[0])
                code = old[-1] if old and old[:-1] == row[1:] else ""
                self.db.execute("INSERT INTO movement VALUES(?,?,?,?,?,?,?,?,?)", (*args, *row, code))
            self.db.executemany("INSERT INTO issue VALUES(?,?,?,?)", ((*args, *issue) for issue in issues))
