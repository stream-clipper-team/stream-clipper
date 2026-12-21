"""Что уже сделано: матчи, новости, массовые прогнозы, бои.

Каждый выпущенный ролик отмечается здесь с датой — в списках программы у такого матча или новости
появляется пометка «✅ сделано 21.12.2026 · залипалка», чтобы случайно не наделать копий.
Файл: data/football/made.json  {"<тип>:<ключ>": {"date": "2026-12-21 13:40", "what": ["залипалка", ...], "title": "..."}}
"""
import datetime as dt
import json
import os
import threading

_lock = threading.Lock()


def _path(data_dir):
    return os.path.join(data_dir, "football", "made.json")


def load(data_dir):
    try:
        with open(_path(data_dir), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def match_key(m):
    return str(m.get("id") or f"{m.get('home')}|{m.get('away')}|{(m.get('date') or '')[:10]}")


def mark(data_dir, kind, key, what, title=""):
    """kind: match | news | fight; what: что сделано (залипалка, массовый прогноз, новость, прогноз боя…)."""
    if not key:
        return
    with _lock:
        d = load(data_dir)
        k = f"{kind}:{key}"
        it = d.get(k) or {"what": [], "title": title}
        it["date"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        it.setdefault("first", it["date"])
        if what and what not in it["what"]:
            it["what"].append(what)
        if title:
            it["title"] = title
        d[k] = it
        p = _path(data_dir)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(p + ".tmp", p)


def _badge(it):
    if not it:
        return None
    d = it.get("date") or ""
    return {"date": f"{d[8:10]}.{d[5:7]}.{d[:4]}" if len(d) >= 10 else d, "what": it.get("what") or []}


def annotate(data_dir, kind, items, key_fn):
    d = load(data_dir)
    for x in items or []:
        x["made"] = _badge(d.get(f"{kind}:{key_fn(x)}"))
    return items


def is_made(data_dir, kind, key):
    return f"{kind}:{key}" in load(data_dir)
