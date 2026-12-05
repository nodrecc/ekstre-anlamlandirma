from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re

from pypdf import PdfReader

from statements import cell, normalized, number, parse_date, read_sheets
from storage import matches_pattern, movement_direction


@dataclass(frozen=True)
class RuleCandidate:
    mode: str
    label: str
    currency: str
    direction: int
    code: str
    count: int


LEGAL_SUFFIX_WORDS = {"sanayi", "san", "ticaret", "tic", "ve", "anonim", "limited", "ltd", "sti", "sirketi", "as"}
JOURNAL_REFERENCE = re.compile(r"^\d{5,12} (?=[a-z])")
ATM_CASH = re.compile(r"^atm (?:den|de)\b.*\bnakit (cekme|cekimi|yatirma)\b")


def name_pattern(account_name, description):
    raw_text = normalized(description)
    words = re.findall(r"[^\W\d_]+", account_name, re.UNICODE)
    for index, word in enumerate(words[1:], 1):
        if normalized(word) in LEGAL_SUFFIX_WORDS:
            words = words[:index]
            break
    for length in range(len(words), 1, -1):
        label = " ".join(words[:length])
        if matches_pattern(raw_text, normalized(label), "contains"):
            return "contains", label
    return "exact", description


def voucher_entries(path):
    for page in PdfReader(path).pages:
        columns = None
        for line in page.extract_text(extraction_mode="layout").splitlines():
            if all(label in line for label in ("HESAP ADI", "AÇIKLAMA", "BORÇ", "ALACAK")):
                columns = [line.index(label) for label in ("HESAP ADI", "AÇIKLAMA", "BORÇ", "ALACAK")]
                continue
            if not columns:
                continue
            name_col, desc_col, debit_col, credit_col = columns
            code = re.match(r"\s*([0-9]+(?:[.\-][0-9A-Za-z]+)*)\s{2,}", line)
            movement = re.search(r"Banka\s+Ekstresi\s*-\s*(\d{2}\.\d{2}\.\d{4})\s*-\s*(.+)", line, re.I)
            amount = re.search(r"\s{2,}([\d.]+,\d{2})\s*$", line)
            if not code or not movement or not amount or amount.end(1) < debit_col:
                continue
            when = parse_date(movement[1])
            desc = normalized(line[movement.start(2):amount.start()])
            if not when or not desc:
                continue
            side = -1 if amount.end(1) > credit_col else 1
            yield code[1], line[name_col:desc_col].strip(), when.date().isoformat(), desc, number(amount[1]), side, None


def journal_entries(path):
    for sheet, rows in read_sheets(path.read_bytes(), path.name).items():
        block = None
        side, account = 0, None
        for line, row in enumerate(rows, 1):
            first, second = (str(cell(row, column) or "").strip() for column in (0, 2))
            memo = str(cell(row, 4) or "").strip()
            if normalized(first).startswith("madde no"):
                block = (sheet, line)
                side, account = 0, None
                continue
            if block is None:
                continue
            if first or second:
                account = None
                if first and second:
                    side = 0
                    continue
                code, column, row_side = (first, 0, 1) if first else (second, 2, -1)
                try:
                    debit, credit = number(cell(row, 6)), number(cell(row, 7))
                except ValueError:
                    side = 0
                    continue
                if debit is not None or credit is not None:
                    side = row_side if ((row_side == 1 and debit and not credit)
                                        or (row_side == -1 and credit and not debit)) else 0
                    if side and re.fullmatch(r"\d{3}", code):
                        account = (code, str(cell(row, column + 1) or "").strip())
                elif side == row_side and re.fullmatch(r"\d{3}(?:[.\-][\w]+)+", code):
                    account = (code, str(cell(row, column + 1) or "").strip())
                else:
                    side = 0
                continue
            movement = re.match(r"(?:-8-|Banka\s+Ekstresi\s*-\s*)(\d{2}\.\d{2}\.\d{4})\s*-\s*(.+)", memo, re.I)
            if not movement or not account or not side:
                continue
            when = parse_date(movement[1])
            try:
                amount = number(cell(row, 5))
            except ValueError:
                continue
            if when and amount and amount > 0:
                yield *account, when.date().isoformat(), normalized(movement[2]), amount, side, block


def matches_memo(description, memo):
    if not description or not memo:
        return False
    if description.startswith(memo) or (len(description) >= 18 and memo.startswith(description)):
        return True
    reference = re.match(r"^\d{5,12} (.+)$", memo)
    if not reference or re.match(r"^\d{5,12} ", description):
        return False
    body = reference[1]
    return (len(body) >= 18 and any(char.isalpha() for char in body)
            and (description.startswith(body) or (len(description) >= 18 and body.startswith(description))))


def historical_signatures(description):
    body = JOURNAL_REFERENCE.sub("", description)
    signatures = [("description", body)]
    atm = ATM_CASH.search(body)
    if atm:
        transaction = "deposit" if atm[1] == "yatirma" else "withdrawal"
        signatures.append(("atm", transaction))
    return signatures


def learn_from_voucher(entries, bank_code, movements, history_currency=None):
    groups = defaultdict(list)
    for code, name, when, memo, amount, direction, block in entries:
        groups[block, when, memo, amount].append((code, name, direction))
    if not any(entry[0] == bank_code for entry in entries):
        raise ValueError("Bu banka hesap koduyla okunabilir bir fiş satırı bulunamadı. Dosyayı ve banka hesabını kontrol edin.")

    by_amount = defaultdict(list)
    indexed = [(row, row["date"][:10], normalized(row["description"])) for row in movements]
    if not indexed:
        return [], [], 0
    first_date = min(date for _, date, _ in indexed)
    last_date = max(date for _, date, _ in indexed)
    for row, date, description in indexed:
        by_amount[date, Decimal(row["amount"])].append((row, description))

    observed = defaultdict(list)
    historical_counts = defaultdict(Counter)
    skipped = []
    provisional = []
    for (_, when, memo, amount), group in groups.items():
        if history_currency is not None:
            if when >= first_date:
                continue
        elif not first_date <= when <= last_date:
            continue
        bank_rows = [item for item in group if item[0] == bank_code]
        if not bank_rows:
            continue
        if len(group) != 2 or len(bank_rows) != 1:
            skipped.append((when, str(amount), "Fişte banka ve karşı hesap bire bir ayrıştırılamadı."))
            continue
        other_code, account_name, other_direction = next(item for item in group if item[0] != bank_code)
        direction = bank_rows[0][2]
        if direction == other_direction:
            skipped.append((when, str(amount), "Fiş satırlarının borç ve alacak yönleri eşleşmedi."))
            continue
        if history_currency is not None:
            mode, label = name_pattern(account_name, memo)
            if other_code.split(".")[0].split("-")[0] in {"131", "331"}:
                mode, label = "exact", memo
            key = mode, normalized(label), history_currency, direction
            observed[key].append((other_code, label))
            for signature in historical_signatures(memo):
                historical_counts[direction, signature][other_code] += 1
            continue
        same_amount = by_amount[when, amount * direction]
        if not same_amount:
            skipped.append((when, str(amount), "Ekstrede aynı tarih, tutar ve yönde hareket bulunamadı."))
            continue
        raw_matches = [row for row, description in same_amount if matches_memo(description, memo)]
        if len(raw_matches) != 1:
            message = ("Açıklama da eşleşen birden fazla hareket var." if raw_matches
                       else "Tarih, tutar ve yön bulundu ancak açıklama eşleşmedi.")
            skipped.append((when, str(amount), message))
            continue
        row = raw_matches[0]
        if not row["currency"]:
            skipped.append((when, str(amount), "Ekstre hareketinin para birimi belirsiz."))
            continue
        provisional.append((row, other_code, account_name, when, amount))

    reused = Counter(row["line"] for row, *_ in provisional)
    paired_count = 0
    for row, other_code, account_name, when, amount in provisional:
        if reused[row["line"]] > 1:
            skipped.append((when, str(amount), "Aynı ekstre hareketi birden fazla fiş kaydıyla eşleşiyor."))
            continue
        paired_count += 1
        mode, label = name_pattern(account_name, row["description"])
        key = mode, normalized(label), row["currency"], movement_direction(row["amount"])
        observed[key].append((other_code, label))

    candidates = []
    current_descriptions = defaultdict(set)
    if history_currency is not None:
        for row, _, description in indexed:
            if row["currency"] == history_currency:
                current_descriptions[movement_direction(row["amount"])].add(description)
    for (mode, _, currency, direction), matches in observed.items():
        codes = {code for code, _ in matches}
        if len(codes) != 1:
            skipped.append(("", "", f"{matches[0][1]} kalıbı birden fazla karşı hesaba bağlanıyor."))
            continue
        code, label = matches[0]
        if history_currency is not None:
            descriptions = current_descriptions[direction]
            pattern = normalized(label)
            if mode == "exact":
                applies = pattern in descriptions
            else:
                applies = any(matches_pattern(description, pattern, mode) for description in descriptions)
            if not applies:
                continue
        candidates.append(RuleCandidate(mode, label, currency, direction, code, len(matches)))
    if history_currency is not None:
        conflicted = set()
        for direction, descriptions in current_descriptions.items():
            for description in sorted(descriptions):
                evidence = Counter()
                for signature in historical_signatures(description):
                    evidence |= historical_counts.get((direction, signature), {})
                related = [candidate for candidate in candidates
                           if candidate.direction == direction
                           and matches_pattern(description, normalized(candidate.label), candidate.mode)]
                possible_codes = set(evidence) | {candidate.code for candidate in related}
                if evidence and len(possible_codes) > 1:
                    conflicted.update(related)
                    codes = ", ".join(sorted(possible_codes))
                    skipped.append(("", "", f"Geçmiş hesap kodları çakışıyor ({codes}). {description[:100]}"))
                    continue
                if not evidence or related:
                    continue
                code, count = next(iter(evidence.items()))
                candidates.append(RuleCandidate("exact", description, history_currency, direction, code, count))
        candidates = [candidate for candidate in candidates if candidate not in conflicted]
    return candidates, skipped, paired_count
