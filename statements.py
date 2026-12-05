import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
import re
import unicodedata
from zipfile import BadZipFile, is_zipfile

import openpyxl
import xlrd


FIELDS = {
    "date": "Tarih", "description": "Açıklama", "amount": "İşaretli tutar",
    "credit": "Giriş", "debit": "Çıkış", "balance": "Bakiye",
    "currency": "Para birimi", "direction": "Borç / alacak işareti",
}
ALIASES = {
    "date": ("tarih", "islem tarihi", "islem tarih", "islem zamani", "tarih saat", "islem tarih saat",
             "date", "transaction date"),
    "description": ("aciklama", "islem aciklamasi", "islem aciklama", "detay", "description"),
    "amount": ("tutar", "islem tutari", "hareket tutari", "meblag", "lem tutan", "amount", "transaction amount"),
    "credit": ("alacak", "alacak tutari", "giris", "giris tutari", "credit"),
    "debit": ("borc", "borc tutari", "cikis", "cikis tutari", "debit"),
    "balance": ("bakiye", "islem sonrasi bakiye", "hesap bakiyesi", "islem bakiyesi", "guncel bakiye", "balance"),
    "currency": ("doviz", "para birimi", "doviz cinsi", "pb", "currency"),
    "direction": ("b a", "borc alacak", "islem yonu"),
}
CURRENCIES = {
    "TL": "TRY", "TRY": "TRY", "TRL": "TRY", "₺": "TRY",
    "EUR": "EUR", "EURO": "EUR", "€": "EUR", "USD": "USD",
    "GBP": "GBP", "CHF": "CHF", "JPY": "JPY", "CAD": "CAD",
    "AUD": "AUD", "AED": "AED", "SAR": "SAR",
}


@dataclass
class Mapping:
    start: int
    columns: dict
    currency: str = ""
    end: int = 0
    order: str = "auto"
    repeated_headers: bool = False


def normalized(value):
    value = str(value or "").casefold().replace("ı", "i")
    value = unicodedata.normalize("NFKD", value)
    return " ".join(re.findall("[a-z0-9]+", "".join(c for c in value if not unicodedata.combining(c))))


def read_sheets(data, filename):
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") or data[:2] == b"\x09\x08":
        book = xlrd.open_workbook(file_contents=data)
        return {
            sheet.name: [
                tuple(
                    xlrd.xldate_as_datetime(cell.value, book.datemode)
                    if cell.ctype == xlrd.XL_CELL_DATE else cell.value
                    for cell in sheet.row(index)
                )
                for index in range(sheet.nrows)
            ]
            for sheet in book.sheets()
        }
    is_xlsx = filename.lower().endswith(".xlsx")
    if is_xlsx or is_zipfile(BytesIO(data)):
        try:
            book = openpyxl.load_workbook(BytesIO(data), read_only=True, data_only=True)
        except (BadZipFile, KeyError, OSError) as error:
            raise ValueError("XLSX çalışma kitabı açılamadı. Dosyanın Excel'de açıldığını kontrol edip yeniden XLSX olarak kaydedin.") from error
        try:
            sheets = {}
            for sheet in book.worksheets:
                sheet.reset_dimensions()
                sheets[sheet.title] = list(sheet.values)
            return sheets
        finally:
            book.close()
    if not filename.lower().endswith(".csv"):
        raise ValueError("Excel biçimi tanınmadı. Dosyayı XLS, XLSX veya CSV olarak dışa aktarın.")
    for encoding in ("utf-8-sig", "cp1254"):
        try:
            decoded = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("CSV karakter kodlaması tanınmadı.")
    try:
        dialect = csv.Sniffer().sniff(decoded[:8192], delimiters=";\t,")
    except csv.Error:
        dialect = csv.excel
    return {"CSV": list(csv.reader(StringIO(decoded), dialect))}


def currency_code(value):
    return CURRENCIES.get(str(value or "").strip().upper(), "")


def number(value):
    if value is None or str(value).strip() in ("", "-", "–"):
        return None
    if isinstance(value, bool):
        raise ValueError("Beklenen sayısal değer yerine mantıksal değer var.")
    if isinstance(value, (float, int, Decimal)):
        result = Decimal(str(value))
    else:
        raw = re.sub(r"\s+|₺|€|\b(?:TRY|TL|EUR|USD|GBP|CHF)\b", "", str(value).strip(), flags=re.I)
        raw = raw.replace("−", "-")
        if raw.startswith("(") and raw.endswith(")"):
            raw = "-" + raw[1:-1]
        if raw.endswith("-"):
            raw = "-" + raw[:-1]
        if "," in raw and "." in raw:
            decimal_mark = "," if raw.rfind(",") > raw.rfind(".") else "."
            raw = raw.replace("." if decimal_mark == "," else ",", "").replace(decimal_mark, ".")
        elif "," in raw:
            raw = raw.replace(",", ".")
        elif re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+", raw):
            raw = raw.replace(".", "")
        if not re.fullmatch(r"[+-]?\d+(\.\d+)?", raw):
            raise ValueError("Tutar veya bakiye okunamadı.")
        result = Decimal(raw)
    if not result.is_finite():
        raise ValueError("Sonlu bir tutar bekleniyor.")
    return result


def parse_date(value):
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    raw = str(value or "").strip()
    for pattern in ("%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%y"):
        for suffix in (" %H:%M:%S", "-%H:%M:%S", " %H:%M", ""):
            try:
                return datetime.strptime(raw, pattern + suffix)
            except ValueError:
                pass
    return None


def cell(row, index):
    return row[index] if index is not None and index < len(row) else None


def detect_filename_currency(filename):
    codes = {currency_code(word) for word in re.findall(r"[A-Za-z]+", filename)} - {""}
    return next(iter(codes)) if len(codes) == 1 else ""


def detect(rows, filename):
    for index, row in enumerate(rows[:150]):
        columns = {}
        for col, value in enumerate(row):
            label = normalized(value)
            stem = re.sub(r" (tl|try|eur|usd|gbp)$", "", label)
            for key, aliases in ALIASES.items():
                if stem in aliases:
                    columns.setdefault(key, col)
        if "date" in columns and ("amount" in columns or {"credit", "debit"} <= columns.keys()):
            context = [row[col] for key, col in columns.items() if key in ("amount", "credit", "debit", "balance")]
            context.extend(
                str(value) for meta in rows[:index] for value in meta
                if currency_code(value) or normalized(value).startswith(("para birimi ", "doviz cinsi "))
            )
            context.extend(
                cell(meta, col + 1) for meta in rows[:index] for col, value in enumerate(meta)
                if normalized(value) in ("hesap", "para birimi", "doviz cinsi")
            )
            codes = {detect_filename_currency(str(value)) or currency_code(value) for value in context} - {""}
            fallback = next(iter(codes)) if len(codes) == 1 else ""
            if not codes:
                fallback = detect_filename_currency(filename)
            if "amount" in columns:
                columns.pop("credit", None)
                columns.pop("debit", None)
            else:
                columns.pop("direction", None)
            return Mapping(index + 2, columns, fallback, repeated_headers=True)
    name = normalized(filename)
    if rows and parse_date(cell(rows[0], 0)):
        if name.startswith(("kuveytturk ", "kuveyt turk ")) and len(rows[0]) == 5:
            return Mapping(1, dict(date=0, description=2, amount=3, balance=4), detect_filename_currency(filename))
        if name.startswith("ziraat ") and len(rows[0]) == 11:
            return Mapping(1, dict(date=0, description=5, debit=2, credit=3, balance=4), detect_filename_currency(filename))
    return None


def parse(rows, mapping):
    movements = []
    issues = []
    columns = mapping.columns
    for line, row in enumerate(rows[mapping.start - 1:mapping.end or None], mapping.start):
        if all(value is None or not str(value).strip() for value in row):
            continue
        values = {key: cell(row, index) for key, index in columns.items()}
        description = normalized(values.get("description"))
        if description.startswith(("gunsonu bakiyesi kull", "acilis bakiyesi kull", "kapanis bakiyesi kull")):
            issues.append((line, "Bilgi: Bakiye özet satırı. Hareket toplamına katılmadı."))
            continue
        when = parse_date(values.get("date"))
        if not when:
            if mapping.repeated_headers:
                next_header = detect([row], "")
                if next_header:
                    columns = next_header.columns
                    issues.append((line, "Bilgi: Sayfa içindeki yeni sütun başlığı uygulandı."))
                    continue
            if description == "devreden bakiye" or any(normalized(value) == "genel toplam bakiye durumu" for value in row):
                issues.append((line, "Bilgi: Ekstre özeti. Hareket toplamına katılmadı."))
                continue
            if normalized(values.get("date")) in ALIASES["date"]:
                continue
            issues.append((line, "Tarih okunamadı veya tablo dışı satır. Ham satır korundu."))
            continue
        try:
            if "amount" in columns:
                amount = number(values.get("amount"))
                if amount is None:
                    raise ValueError("İşlem tutarı boş.")
                if "direction" in columns:
                    direction = normalized(values["direction"])
                    if direction in ("b", "borc", "cikis", "d", "debit"):
                        amount = -abs(amount)
                    elif direction in ("a", "alacak", "giris", "c", "credit"):
                        amount = abs(amount)
                    else:
                        raise ValueError("Borç/alacak işareti tanınmadı.")
            else:
                credit, debit = number(values.get("credit")), number(values.get("debit"))
                if credit is None and debit is None:
                    raise ValueError("Giriş ve çıkış tutarları boş.")
                if credit and debit:
                    raise ValueError("Giriş ve çıkış aynı satırda dolu.")
                amount = abs(credit or Decimal(0)) - abs(debit or Decimal(0))
        except ValueError as error:
            issues.append((line, str(error)))
            continue
        try:
            balance = number(values.get("balance"))
        except ValueError:
            balance = None
            issues.append((line, "Bakiye okunamadı. Hareket kaydedildi."))
        raw_currency = values.get("currency")
        currency = currency_code(raw_currency) if str(raw_currency or "").strip() else mapping.currency
        if not currency:
            issues.append((line, "Para birimi doğrulanamadı. TL varsayılmadı."))
        movements.append((line, when.isoformat(sep=" "), str(values.get("description") or ""),
                          str(amount), None if balance is None else str(balance), currency))
    if not movements:
        issues.insert(0, (None, "Dosyada okunabilir hareket bulunamadı."))
    elif "balance" not in columns or sum(row[4] is not None for row in movements) < 2:
        issues.append((None, "Bakiye geçişini kontrol edecek yeterli bakiye yok."))
    else:
        issues.extend(balance_issues(movements, mapping.order))
    return movements, issues


def balance_issues(movements, order):
    pairs = list(zip(movements, movements[1:]))
    eligible = [(first, second) for first, second in pairs
                if first[4] is not None and second[4] is not None and first[5] == second[5]]
    failures = {}
    for reverse in (False, True):
        failures[reverse] = []
        for first, second in eligible:
            previous, current = (second, first) if reverse else (first, second)
            difference = Decimal(current[4]) - Decimal(previous[4]) - Decimal(current[3])
            if abs(difference) > Decimal("0.005"):
                failures[reverse].append((current[0], f"Bakiye geçiş farkı {difference} {current[5]}".strip()))
    if order == "auto":
        ascending = sum(first[1] < second[1] for first, second in pairs)
        descending = sum(first[1] > second[1] for first, second in pairs)
        reverse = descending > ascending if ascending != descending else len(failures[True]) < len(failures[False])
    else:
        reverse = order == "desc"
    return failures[reverse]
