"""Google Таблица: план и готовые ролики. Правки, сделанные в таблице руками, программа забирает к себе."""
import json
import re
import urllib.error
import urllib.request

FIELDS = ("date", "slot", "channel", "template", "topic", "title", "keys", "volume", "status", "link", "id")


class SheetError(RuntimeError):
    pass


def parse(s):
    m = re.fullmatch(r"\s*(https://script\.google\.com/(?:a/macros/[\w.-]+|macros)/s/[\w-]+/exec)#([0-9a-f]{32})\s*", s or "")
    if not m:
        raise SheetError("Это не строка подключения. В таблице открой меню «Контент-ферма» → «Строка подключения» и скопируй её целиком")
    return m.group(1), m.group(2)


def call(link, op, **kw):
    url, key = parse(link)
    req = urllib.request.Request(url, data=json.dumps({"key": key, "op": op, **kw}, ensure_ascii=False).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:      # Google отвечает переадресацией, urllib проходит её сам
            d = json.loads(r.read().decode())
    except ValueError:
        raise SheetError("Таблица ответила не то: проверь, что веб-приложение открыто для «Все»") from None
    except Exception as e:
        raise SheetError(f"Google Таблица недоступна: {type(e).__name__}{' ' + str(e.code) if isinstance(e, urllib.error.HTTPError) else ''}") from None
    if d.get("error"):
        raise SheetError("Ключ таблицы не подошёл: скопируй строку подключения заново" if d["error"] == "key" else "Таблица: " + str(d["error"])[:100])
    return d
