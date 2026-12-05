import json
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from statements import ALIASES, normalized, number, parse_date


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_local(path, payload=None, timeout=3):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    request = Request("http://127.0.0.1:11434/api/" + path,
                      data=json.dumps(payload).encode() if payload else None,
                      headers={"Content-Type": "application/json"})
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read(1024 * 1024))


def row_shapes(rows, current):
    indexes = sorted(set(range(min(60, len(rows)))) |
                     set(range(max(current - 8, 0), min(current + 8, len(rows)))))
    aliases = {label: field for field, labels in ALIASES.items() for label in labels}
    shapes = {}
    for index in indexes:
        tags = []
        for value in rows[index][:24]:
            if value is None or not str(value).strip():
                tags.append("_")
            elif normalized(value) in aliases:
                tags.append("header:" + aliases[normalized(value)])
            elif parse_date(value):
                tags.append("date")
            else:
                try:
                    tags.append("number" if number(value) is not None else "_")
                except ValueError:
                    tags.append("text")
        if set(tags) - {"_"}:
            shapes[index + 1] = tags
    return shapes


def suggest_start(shapes, current):
    if not shapes:
        raise ValueError("Öneri için önizlemede dolu satır bulunamadı.")
    try:
        models = request_local("tags").get("models", [])
    except (OSError, URLError, ValueError) as error:
        raise ValueError("Yerel Ollama çalışmıyor. Ollama'yı açıp bir yerel model kurduktan sonra tekrar deneyin.") from error
    names = [item["name"] for item in models if item.get("size", 0) > 0
             and "cloud" not in item.get("name", "").lower()
             and not item.get("remote_host") and item.get("name")]
    if not names:
        raise ValueError("Ollama'da kullanılabilir yerel model bulunamadı.")
    model = next((name for name in names if name.startswith("qwen2.5:3b")), names[0])
    result = request_local("generate", {
        "model": model, "stream": False, "format": "json",
        "options": {"temperature": 0, "num_predict": 64},
        "system": ("Identify the first actual transaction row from spreadsheet cell types. "
                   "Exclude headings and metadata. Answer only with JSON {\"row\": integer}. "
                   "Use zero if evidence is insufficient."),
        "prompt": json.dumps({"automatic_candidate": current, "row_cell_types": shapes}),
    }, timeout=45)
    answer = json.loads(result["response"])
    row = answer.get("row") if isinstance(answer, dict) else None
    if type(row) is not int or row not in shapes:
        raise ValueError("Yerel model geçerli bir başlangıç satırı öneremedi.")
    return row, model
