"""EVREN sees only fixed transaction labels and anonymous request IDs."""

from collections import defaultdict
from http.client import HTTPException
import json
from pathlib import Path
import re
import socket
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import certifi

from account_catalog import NON_COUNTERPARTY_TRANSFERS, TRANSFER_WORDS
from statements import normalized


MODELS = ("qwen3.8-flash-next", "deepseek-v4.1-flash")
BASE_URL = "https://evren-llmapi.ssyz.org.tr/v1"
BATCH_SIZE = 25
MAX_RESPONSE_BYTES = 256 * 1024
REQUEST_TIMEOUT = 60
COUNTERPARTY_ROLES = {"gonderen": "Gönderen", "alici": "Alıcı", "belirsiz": "Belirsiz"}
ACCOUNT_TYPES = {
    "fatura_kurumu": "Unvanı ödeme yapılan kurumla yerelde eşleşen cari hesap",
    "elektrik_gideri": "Elektrik gideri hesabı",
    "haberlesme_gideri": "Telefon veya internet gideri hesabı",
    "guvence_bedeli": "Güvence bedeli veya depozito hesabı",
    "kasa": "Kasa hesabı",
    "cek_tahsili": "Alınan çekler hesabı",
    "cek_odemesi": "Verilen çekler hesabı",
    "pos": "POS tahsilatı hesabı",
    "alici": "Müşteri alacağı hesabı",
    "satici": "Satıcı borcu hesabı",
    "banka_masrafi": "Banka komisyonu veya işlem masrafı hesabı",
    "kredi": "Banka kredisi hesabı",
    "faiz_geliri": "Faiz geliri hesabı",
    "finansman_gideri": "Finansman gideri hesabı",
    "vergi": "Vergi hesabı",
    "sgk": "Sosyal güvenlik primi hesabı",
    "personel": "Personel ücret borcu hesabı",
    "diger_ticari_alacak": "Diğer ticari alacak hesabı",
    "diger_ticari_borc": "Diğer ticari borç hesabı",
    "ortak_borcu": "Ortaklara borç hesabı",
    "cari_hesap": "Diğer cari hesap",
    "gider": "Genel gider hesabı",
}
_ACCOUNT_GROUP_TYPES = {
    "100": "kasa", "101": "cek_tahsili", "103": "cek_odemesi", "108": "pos",
    "120": "alici", "127": "diger_ticari_alacak",
    "131": "cari_hesap", "135": "cari_hesap", "136": "cari_hesap",
    "193": "vergi", "300": "kredi", "320": "satici", "329": "diger_ticari_borc",
    "331": "ortak_borcu", "335": "personel", "336": "cari_hesap",
    "360": "vergi", "361": "sgk", "400": "kredi", "642": "faiz_geliri",
    "780": "finansman_gideri",
}
_EXPENSE_GROUPS = {"730", "740", "750", "760", "770", "780"}
_DEPOSIT_ACCOUNT = re.compile(r"\b(?:guvence bedeli|depozito|teminat)\b")
_COMMUNICATION_EXPENSE = re.compile(r"\b(?:haberlesme|telefon|internet|telekomunikasyon)\b")
_BANK_EXPENSE = re.compile(r"\b(?:banka|eft|havale|pos|islem) (?:masraf\w*|ucret\w*|komisyon\w*)\b")

# Group codes are resolved against the selected taxpayer's local account plan.
CATEGORIES = {
    "kasa": (("100",), "Kasa ile banka arasında nakit hareketi"),
    "pos": (("108",), "POS tahsilatı veya POS iadesi"),
    "banka_masrafi": (("770", "780"), "Banka komisyonu veya işlem masrafı"),
    "kredi": (("300", "400"), "Banka kredisi anapara hareketi"),
    "faiz_geliri": (("642",), "Banka faiz geliri"),
    "finansman_gideri": (("780",), "Kredi faizi veya finansman gideri"),
    "vergi": (("360", "193"), "Vergi ödemesi"),
    "sgk": (("361",), "SGK prim ödemesi"),
    "personel": (("335",), "Personel ücret ödemesi"),
    "cek_tahsili": (("101",), "Alınan çekin banka üzerinden tahsili"),
    "cek_odemesi": (("103",), "Verilen çekin banka üzerinden ödenmesi"),
    "elektrik_faturasi": ((), "Elektrik faturası ödemesi"),
    "telekom_faturasi": ((), "Telefon veya internet faturası ödemesi"),
    "fatura_odemesi": ((), "Hizmet türü belirsiz fatura ödemesi"),
    "para_transferi": ((), "Banka para transferi"),
}

_SIGNALS = (
    (r"\b(?:nakit yatirma|nakit cekme|nakit cekim|atm para yatirma|atm para cekme)\b", 0, "nakit", ("kasa",)),
    (r"\b(?:pos tahsilati|pos satis|pos blokaj|pos iade)\b|(?<![a-z])pesinsatis\b", 0, "pos", ("pos",)),
    (r"\b(?:eft masrafi|havale masrafi|transfer ucreti|banka komisyonu|islem ucreti|pos komisyonu)\b",
     -1, "islem_masrafi", ("banka_masrafi",)),
    (r"\b(?:kredi kullanimi|kredi anapara|kredi taksit|kredi geri odeme)\b",
     0, "kredi", ("kredi", "finansman_gideri")),
    (r"\b(?:mevduat faizi|faiz geliri|faiz tahakkuku)\b", 1, "mevduat_faizi", ("faiz_geliri",)),
    (r"\b(?:kredi faizi|kredi faiz|faiz odemesi)\b", -1, "kredi_faizi", ("finansman_gideri",)),
    (r"\b(?:vergi odemesi|gecici vergi|vergi tahsilati)\b", -1, "vergi", ("vergi",)),
    (r"\b(?:sgk prim|sgk primi|sgk odemesi)\b", -1, "sgk", ("sgk",)),
    (r"\b(?:maas odemesi|personel maas|personel ucret)\b", -1, "ucret", ("personel",)),
    (r"\b(?:cek tahsili|takas tahsili)\b", 1, "cek_tahsili", ("cek_tahsili",)),
    (r"\b(?:cek odemesi|takas odemesi)\b", -1, "cek_odemesi", ("cek_odemesi",)),
)
_SIGNALS = tuple((re.compile(pattern), direction, signal, categories)
                 for pattern, direction, signal, categories in _SIGNALS)
_BILL_PAYMENT = re.compile(r"\b(?:kurum adi|tesisat no|abone no|abonelik|fatura odeme\w*|otomatik odeme\w*|odeme\w*)\b")
_BILL_TYPES = {
    "elektrik_hizmeti": re.compile(r"\b(?:enerjisa|elektrik)\b"),
    "telekom_hizmeti": re.compile(r"\b(?:turk telekom|turktelekom|ttnet|turkcell|vodafone|telekomunikasyon|internet faturasi|telefon faturasi)\b"),
}
_BILL_CATEGORIES = ("elektrik_faturasi", "telekom_faturasi", "fatura_odemesi")
SIGNAL_NAMES = {signal for _, _, signal, _ in _SIGNALS} | _BILL_TYPES.keys() | {"fatura", "transfer"}


def bill_features(description, direction):
    if direction >= 0:
        return None
    text = normalized(description)
    if not _BILL_PAYMENT.search(text):
        return None
    services = [signal for signal, pattern in _BILL_TYPES.items() if pattern.search(text)]
    if not services and not re.search(r"\b(?:fatura odeme\w*|tesisat no|abone no)\b", text):
        return None
    return {"yon": "cikis", "isaretler": ["fatura", *services], "adaylar": list(_BILL_CATEGORIES)}


def account_type(code, name):
    """Translate a local account into a label permitted in the EVREN request."""
    group = re.split(r"[.-]", code, maxsplit=1)[0]
    title = normalized(name)
    if group in {"126", "226"} or _DEPOSIT_ACCOUNT.search(title):
        return "guvence_bedeli"
    if group in _EXPENSE_GROUPS:
        if re.search(r"\belektrik\b", title):
            return "elektrik_gideri"
        if _COMMUNICATION_EXPENSE.search(title):
            return "haberlesme_gideri"
        if _BANK_EXPENSE.search(title):
            return "banka_masrafi"
        return _ACCOUNT_GROUP_TYPES.get(group, "gider")
    return _ACCOUNT_GROUP_TYPES.get(group)


def local_account_options(accounts):
    parents = set()
    for code in accounts:
        parents.update(code[:index] for index, char in enumerate(code) if char in ".-")
    groups = defaultdict(list)
    for code in accounts:
        if code not in parents:
            groups[re.split(r"[.-]", code, maxsplit=1)[0]].append(code)
    return {category: tuple(code for group in prefixes for code in groups[group])
            for category, (prefixes, _) in CATEGORIES.items()}


def masked_features(description, direction, account_options=None):
    description = normalized(description)
    signals, categories = set(), set()
    for pattern, expected, signal, candidates in _SIGNALS:
        if expected in (0, direction) and pattern.search(description):
            signals.add(signal)
            categories.update(category for category in candidates if (account_options is None or account_options.get(category))
                              and (direction < 0 or category != "finansman_gideri"))
    if not categories:
        return None
    return {"yon": "giris" if direction > 0 else "cikis",
            "isaretler": sorted(signals), "adaylar": sorted(categories)}


def second_opinion_features(description, direction):
    if not direction:
        return None
    features = bill_features(description, direction) or masked_features(description, direction)
    text = normalized(description)
    if features is None and TRANSFER_WORDS.search(text) and not NON_COUNTERPARTY_TRANSFERS.search(text):
        return {"yon": "giris" if direction > 0 else "cikis", "isaretler": ["transfer"], "adaylar": ["para_transferi"]}
    return features


def endpoint_url(base_url):
    try:
        parts = urlsplit(base_url.strip())
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise ValueError("EVREN API adresini kontrol edin.") from None
    if (parts.scheme != "https" or host != urlsplit(BASE_URL).hostname
            or parts.username is not None or parts.password is not None or port not in (None, 443)
            or parts.query or parts.fragment):
        raise ValueError(f"API adresi alanına {BASE_URL} yazın.")
    if parts.path.rstrip("/") not in ("", "/v1", "/v1/chat/completions"):
        raise ValueError(f"API adresi alanına {BASE_URL} yazın.")
    return f"{BASE_URL}/chat/completions"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def connection_error(reason):
    if isinstance(reason, ssl.SSLCertVerificationError):
        return "EVREN’in HTTPS sertifikası doğrulanamadı. Bilgisayarın saatini ve ağ ayarlarını kontrol edin."
    if isinstance(reason, TimeoutError):
        return f"EVREN {REQUEST_TIMEOUT} saniye içinde yanıt vermedi. Daha sonra yeniden deneyin."
    if isinstance(reason, socket.gaierror):
        return "EVREN API adresi DNS üzerinden çözümlenemedi. İnternet bağlantısını kontrol edin."
    if isinstance(reason, ssl.SSLError):
        return "EVREN ile HTTPS bağlantısı kurulamadı. TLS görüşmesi tamamlanamadı."
    if isinstance(reason, HTTPException):
        return "EVREN’den gelen HTTP yanıtı tamamlanmadan bağlantı kesildi."
    if isinstance(reason, ConnectionResetError):
        return "EVREN bağlantısı karşı taraf veya ağ tarafından sıfırlandı."
    if isinstance(reason, ConnectionRefusedError):
        return "EVREN API adresi bağlantıyı reddetti."
    code = getattr(reason, "winerror", None) or getattr(reason, "errno", None)
    detail = f" ({type(reason).__name__} {code})" if isinstance(code, int) else f" ({type(reason).__name__})"
    return f"EVREN bağlantısı kurulamadı veya kesildi{detail}. Ağ bağlantısını kontrol edin."


def http_error(error):
    if error.code == 401:
        return "EVREN API anahtarını kabul etmedi (HTTP 401). Anahtarı kontrol edin."
    if error.code == 403:
        try:
            body = json.loads(error.read(4096))
            if body.get("error", {}).get("code") == "terms_not_accepted":
                return "EVREN API kullanım şartları henüz onaylanmamış (HTTP 403). EVREN panelini açın."
        except (OSError, ValueError, AttributeError, HTTPException):
            pass
        return "EVREN bu anahtarla erişime izin vermedi (HTTP 403). Hesap ve model izinlerini kontrol edin."
    return f"EVREN isteği başarısız (HTTP {error.code})."


def validate_request(api_key, model, records):
    api_key = api_key.strip()
    if api_key and not re.fullmatch(r"[!-~]+", api_key):
        raise ValueError("API anahtarında boşluk veya görünmeyen karakter var. Anahtarı EVREN panelinden yeniden kopyalayın.")
    if model not in MODELS or not api_key or not 1 <= len(records) <= BATCH_SIZE:
        raise ValueError("EVREN modeli, API anahtarı veya gönderim listesi geçersiz.")
    return api_key


def classify(base_url, api_key, model, records):
    api_key = validate_request(api_key, model, records)
    safe_records = []
    for idx, record in enumerate(records, 1):
        if (record["id"] != str(idx) or record["yon"] not in ("giris", "cikis")
                or not record["isaretler"] or set(record["isaretler"]) - SIGNAL_NAMES
                or not record["adaylar"] or set(record["adaylar"]) - CATEGORIES.keys()):
            raise ValueError("EVREN gönderiminde tanınmayan alan değeri var.")
        safe_records.append({key: record[key] for key in ("id", "yon", "isaretler", "adaylar")})
    categories = {category: CATEGORIES[category][1] for record in safe_records for category in record["adaylar"]}
    system = (
        'Banka hareketi sınıflandır. Yalnız JSON nesnesi döndür: '
        '{"oneriler":[{"id":"1","kategori":"kasa"}]}. '
        'Her id tam bir kez dönmeli. Yalnız o kaydın adaylarından birini seç. '
        'İşaretler yeterli değilse kategori null olsun. POS satış ve POS komisyonu farklı işlemlerdir.'
    )
    raw = request_suggestions(base_url, api_key, model, system, {"kategoriler": categories, "hareketler": safe_records})
    return parse_response(raw, safe_records)


def counterparty_choice(record):
    expected_role = "gonderen" if record["yon"] == "giris" else "alici"
    candidates = [alias for alias, role in record["adaylar"].items() if role == expected_role]
    return candidates[0] if len(candidates) == 1 else None


def classify_counterparties(base_url, api_key, model, records):
    api_key = validate_request(api_key, model, records)
    safe_records = []
    for idx, record in enumerate(records, 1):
        roles = record.get("adaylar")
        if (record.get("id") != str(idx) or record.get("yon") not in ("giris", "cikis")
                or not isinstance(roles, dict) or len(roles) < 2
                or roles.keys() != {f"A{n}" for n in range(1, len(roles) + 1)}
                or any(not isinstance(role, str) or role not in COUNTERPARTY_ROLES for role in roles.values())):
            raise ValueError("EVREN gönderiminde geçersiz cari aday veya rol var.")
        safe_records.append({"id": str(idx), "yon": record["yon"], "adaylar": dict(roles)})

    system = (
        'Banka transferi için yerel cari hesabın muhatabını seç. Girişte "gonderen", çıkışta "alici" rolünü ara. '
        'Yalnız bu rolde tek aday varsa o adayı öner. Rol belirsizse, aranan rolde aday yoksa veya birden çok aday varsa null dön. '
        'Yalnız JSON nesnesi döndür: {"oneriler":[{"id":"1","aday":"A1"},{"id":"2","aday":null}]}. '
        'Her id tam bir kez dönmeli. Yalnız ilgili hareketin anonim adaylarını kullan.'
    )
    raw = request_suggestions(base_url, api_key, model, system, {"hareketler": safe_records})
    choices = parse_response(raw, safe_records, choice_field="aday")
    for record in safe_records:
        key = record["id"]
        if choices[key] != counterparty_choice(record):
            choices[key] = None
    return choices


def classify_accounts(base_url, api_key, model, records):
    api_key = validate_request(api_key, model, records)
    safe_records = []
    for idx, record in enumerate(records, 1):
        signals = record.get("isaretler")
        candidates = record.get("adaylar")
        if (record.get("id") != str(idx) or record.get("yon") not in ("giris", "cikis")
                or not isinstance(signals, list) or not signals
                or any(not isinstance(signal, str) or signal not in SIGNAL_NAMES for signal in signals)
                or not isinstance(candidates, dict) or not candidates
                or candidates.keys() != {f"A{n}" for n in range(1, len(candidates) + 1)}
                or any(not isinstance(kind, str) or kind not in ACCOUNT_TYPES for kind in candidates.values())):
            raise ValueError("EVREN gönderiminde geçersiz işlem işareti veya maskeli hesap adayı var.")
        safe_records.append({
            "id": str(idx), "yon": record["yon"],
            "isaretler": list(signals), "adaylar": dict(candidates),
        })

    system = (
        'Banka hareketi için verilen maskeli hesap adaylarını değerlendir. '
        'Yalnız bu harekete ait anonim adaylardan birini seç. '
        'Birden fazla aday eşit derecede uygun görünüyorsa veya karar için gereken bilgiler eksikse null dön. '
        'Ödemenin işlem türü, faturanın daha önce kaydedilip kaydedilmediğini tek başına göstermez. '
        'Yalnız JSON nesnesi döndür: {"oneriler":[{"id":"1","aday":"A1"},{"id":"2","aday":null}]}. '
        'Her id tam bir kez dönmeli.'
    )
    labels = {kind: ACCOUNT_TYPES[kind] for record in safe_records for kind in record["adaylar"].values()}
    raw = request_suggestions(base_url, api_key, model, system, {"hesap_turleri": labels, "hareketler": safe_records})
    choices = parse_response(raw, safe_records, choice_field="aday")
    for record in safe_records:
        alias = choices[record["id"]]
        candidates = record["adaylar"]
        if alias is not None and list(candidates.values()).count(candidates[alias]) > 1:
            choices[record["id"]] = None
    return choices


def request_suggestions(base_url, api_key, model, system, data):
    payload = {"model": model, "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
    ]}
    request = Request(endpoint_url(base_url), data=json.dumps(payload).encode("utf-8"),
                      headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
    try:
        tls = ssl.create_default_context()
        if sys.platform != "win32":
            tls.load_verify_locations(cadata=Path(certifi.where()).read_text(encoding="ascii"))
    except OSError as error:
        code = getattr(error, "winerror", None) or error.errno
        detail = f", kod {code}" if code is not None else ""
        raise ValueError(f"EVREN sertifika dosyası yüklenemedi ({type(error).__name__}{detail}).") from None
    try:
        opener = build_opener(HTTPSHandler(context=tls), NoRedirect())
        with opener.open(request, timeout=REQUEST_TIMEOUT) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        raise ValueError(http_error(error)) from None
    except URLError as error:
        raise ValueError(connection_error(error.reason)) from None
    except (OSError, HTTPException) as error:
        raise ValueError(connection_error(error)) from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("EVREN yanıtı boyut sınırını aştı.")
    return raw


def parse_response(raw, records, *, choice_field="kategori"):
    expected = {record["id"]: record["adaylar"] for record in records}
    try:
        content = json.loads(raw)["choices"][0]["message"]["content"]
        suggestions = json.loads(content)["oneriler"]
        if not isinstance(suggestions, list):
            raise ValueError
        result = {}
        for suggestion in suggestions:
            key, category = suggestion["id"], suggestion[choice_field]
            if key not in expected or key in result or (category is not None and category not in expected[key]):
                raise ValueError
            result[key] = category
        if result.keys() != expected.keys():
            raise ValueError
        return result
    except (ValueError, KeyError, IndexError, TypeError):
        raise ValueError("EVREN geçerli bir öneri listesi döndürmedi. Hiçbir kod yazılmadı.") from None
