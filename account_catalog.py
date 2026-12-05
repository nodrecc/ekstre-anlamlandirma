from collections import defaultdict
import re

from statements import cell, normalized, read_sheets


TITLE_ALIASES = {
    "ltd": "limited", "lmtd": "limited", "ldt": "limited",
    "sirketi": "sirket", "sti": "sirket", "srk": "sirket", "srkt": "sirket",
    "ith": "ithalat", "ihr": "ihracat", "ihra": "ihracat",
    "san": "sanayi", "sanayii": "sanayi", "tic": "ticaret", "ins": "insaat",
    "nakl": "nakliyat", "paz": "pazarlama", "turz": "turizm",
    "hiz": "hizmet", "hizm": "hizmet", "hizmetleri": "hizmet",
    "teks": "tekstil", "taah": "taahhut",
    "muh": "muhendislik", "iml": "imalat",
    "guv": "guvenlik", "sistemleri": "sistem",
}
COMBINED_LIMITED_SUFFIXES = {"ltdsti", "lmtdsti", "ldtsti"}
DESCRIPTION_FIELDS = re.compile(r"[/|;\r\n]+")
TRANSFER_WORDS = re.compile(r"\b(?:para transferi|para gonderimi|gelen transfer|giden transfer|eft|havale|fast|swift)\b")
NON_COUNTERPARTY_TRANSFERS = re.compile(
    r"\b(?:virman|hesaplar arasi|kendi hesab\w*|"
    r"(?:eft|havale|fast|swift|transfer|islem) (?:masraf\w*|ucret\w*|komisyon\w*))\b"
)
PARTY_FIELD = re.compile(
    r"\b(?:(?P<gonderen>g[öo]nderen|g[öo]nderici|amir)|(?P<alici>al[ıi]c[ıi]|lehtar))"
    r"(?P<karisik>[ \t]*(?:[/&-]|\bve\b)[ \t]*(?:g[öo]nderen|g[öo]nderici|amir|al[ıi]c[ıi]|lehtar))?"
    r"(?:(?:[ \t]+|[ \t]*/[ \t]*)(?:ad[ıi]?|soyad[ıi]?|[uü]nvan[ıi]?|firma(?:s[ıi])?|hesap|sahibi)){0,4}"
    r"[ \t]*[:=][ \t]*",
    re.IGNORECASE,
)
PARTY_FIELD_END = re.compile(
    r"[,/|;\r\n]|\b(?:a[çc][ıi]klama|referans(?: no)?|hesap no|iban|banka(?: ad[ıi])?|tutar|dekont)\s*[:=]",
    re.IGNORECASE,
)
ANONYM_MARKER = re.compile(
    r"(?<!\w)a\s*(?:\.\s*[sş]|ş)(?!\w)|(?<!\w)as(?=\s*\.?\s*$)",
    re.IGNORECASE,
)
COMPANY_TYPES = {"limited", "anonim"}
LEGAL_WORDS = COMPANY_TYPES | {"sirket"}
ACTIVITY_WORDS = {
    "sanayi", "ticaret", "ithalat", "ihracat", "insaat", "nakliyat",
    "pazarlama", "turizm", "gida", "tekstil", "hizmet", "taahhut", "dis", "ic",
    "muhendislik", "imalat",
}
COUNTERPARTY_GROUPS = {"120", "127", "131", "135", "136", "320", "329", "331", "335", "336"}
BILL_INSTITUTION = re.compile(r"\bkurum\s+ad[ıi]\s*[:=]\s*([^,;|/\r\n]+)", re.IGNORECASE)
BILL_PROVIDER_PREFIXES = ("enerjisa", "turk telekom", "turktelekom", "ttnet", "turkcell", "vodafone")


def read_zirve_accounts(path):
    entries = []
    for rows in read_sheets(path.read_bytes(), path.name).values():
        for index, row in enumerate(rows[:50]):
            columns = {normalized(value): i for i, value in enumerate(row) if value}
            if not {"hesap kodu", "hesap adi", "detay e h"} <= columns.keys():
                continue
            for record in rows[index + 1:]:
                detail = normalized(cell(record, columns["detay e h"]))
                if detail not in {"e", "evet"}:
                    continue
                code = cell(record, columns["hesap kodu"])
                name = cell(record, columns["hesap adi"])
                entries.append((str(code or "").strip(), str(name or "").strip()))
            break
    if not entries:
        raise ValueError("Hesap Kodu, Hesap Adı ve Detay E/H alanları olan Zirve hesap planında detay hesap bulunamadı.")
    return entries


def title_words(text):
    words = normalized(ANONYM_MARKER.sub(" anonim sirket ", str(text or ""))).split()
    result = []
    for word in words:
        if word in COMBINED_LIMITED_SUFFIXES:
            result.extend(("limited", "sirket"))
        elif word != "ve":
            result.append(TITLE_ALIASES.get(word, word))
    return result


def account_name_index(accounts):
    index = defaultdict(list)
    for code, name in accounts.items():
        parts = code.replace("-", ".").split(".", 1)
        if len(parts) != 2 or parts[0] not in COUNTERPARTY_GROUPS:
            continue
        words = title_words(name)
        phrase = tuple(word for word in words if word not in LEGAL_WORDS)
        distinct = set(phrase)
        if len(distinct) >= 2 and distinct - ACTIVITY_WORDS:
            index[phrase[0]].append((phrase, COMPANY_TYPES.intersection(words), code, name))
    return index


def account_matches(text, index):
    candidates = {}
    for field in DESCRIPTION_FIELDS.split(str(text or "")):
        candidates.update(match_title_field(title_words(field), index))
    return candidates


def _account_roles(description, index, fields):
    roles = defaultdict(set)
    for i, field in enumerate(fields):
        if field.group("karisik"):
            continue
        end = fields[i + 1].start() if i + 1 < len(fields) else len(description)
        value = PARTY_FIELD_END.split(description[field.end():end], maxsplit=1)[0]
        role = "gonderen" if field.group("gonderen") else "alici"
        for code in account_matches(value, index):
            roles[code].add(role)
    return {code: next(iter(side)) for code, side in roles.items() if len(side) == 1}


def transfer_account_roles(description, index):
    text = normalized(description)
    if not TRANSFER_WORDS.search(text) or NON_COUNTERPARTY_TRANSFERS.search(text):
        return None
    return _account_roles(description, index, list(PARTY_FIELD.finditer(description)))


def movement_account_matches(description, index, direction, *, all_transfer_parties=False):
    fields = list(PARTY_FIELD.finditer(description))
    if fields:
        roles = _account_roles(description, index, fields)
        accounts = {code: name for entries in index.values() for _, _, code, name in entries if code in roles}
        if all_transfer_parties and transfer_account_roles(description, index) is not None:
            return account_matches(description, index) | accounts
        expected = "gonderen" if direction > 0 else "alici"
        return {code: name for code, name in accounts.items() if roles[code] == expected}
    candidates = account_matches(description, index)
    if all_transfer_parties:
        return candidates
    # A name in an unlabelled description cannot establish a shareholder funding movement.
    return {code: name for code, name in candidates.items() if code.replace("-", ".").split(".", 1)[0] != "331"}


def bill_institution_accounts(description, accounts):
    field = BILL_INSTITUTION.search(description)
    if not field:
        return {}
    institution = " ".join(title_words(field[1]))
    cari = {code: name for code, name in accounts.items()
            if code.replace("-", ".").partition(".")[0] in {"320", "329"} and "." in code.replace("-", ".")}
    matches = account_matches(field[1], account_name_index(cari))
    if matches:
        return matches
    for provider in BILL_PROVIDER_PREFIXES:
        if institution == provider or institution.startswith(provider + " "):
            # A shorter brand-only ledger title is allowed inside this explicit bank field.
            return {code: name for code, name in cari.items()
                    if " ".join(word for word in title_words(name) if word not in LEGAL_WORDS) == provider}
    return matches


def match_title_field(words, index):
    positions = [i for i, word in enumerate(words) if word not in LEGAL_WORDS]
    terms = [words[i] for i in positions]
    candidates = {}
    for offset, word in enumerate(terms):
        scored = []
        for phrase, account_types, code, name in index.get(word, ()):
            length = 0
            for term_position, expected in enumerate(phrase, start=offset):
                if term_position >= len(terms):
                    break
                actual = terms[term_position]
                if actual != expected:
                    break
                if length and "sirket" in words[positions[term_position - 1] + 1:positions[term_position]]:
                    break
                length += 1
            if length < len(phrase) and len(set(phrase[:length]) - ACTIVITY_WORDS) < 2:
                continue
            after = offset + length
            end = positions[after] if after < len(positions) else len(words)
            last_match = positions[after - 1]
            ending = words[last_match + 1:end]
            # If the legal form comes after additional title words, this
            # candidate covers only the beginning of a longer title.
            next_is_activity = after < len(terms) and terms[after] in ACTIVITY_WORDS
            if not LEGAL_WORDS.intersection(ending) and (next_is_activity or LEGAL_WORDS.intersection(words[end:])):
                continue
            statement_types = COMPANY_TYPES.intersection(words[positions[offset]:end])
            if len(statement_types) > 1 or (account_types and statement_types and account_types != statement_types):
                continue
            scored.append((length, code, name))
        best = max((length for length, _, _ in scored), default=0)
        candidates.update((code, name) for length, code, name in scored if length == best)
    return candidates
