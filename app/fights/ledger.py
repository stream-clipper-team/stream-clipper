"""Журнал прогнозов на бои и проверка результатов.

Проверка сама: UFC/PFL — по ESPN, KSW/Oktagon — по Википедии, всё остальное (FAME, Prime, бокс…) — ИИ-агентом
с поиском в интернете (если есть ключ Claude). Ручной ввод результата остался на всякий случай.
Статусы: pending — ждём бой; hit — угадали победителя; exact — угадали победителя и способ (KO/поддание/решение);
miss — мимо; void — бой отменён.
"""
import datetime as dt
import json
import os
import threading

from .cards import SB, _get

_lock = threading.Lock()


def _path(data_dir):
    return os.path.join(data_dir, "fights", "predictions.json")


def load(data_dir):
    try:
        with open(_path(data_dir), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save(data_dir, items):
    p = _path(data_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def key_of(f):
    return f.get("id") or f"{f['a']['name']}|{f['b']['name']}|{(f.get('date') or '')[:10]}"


def record(data_dir, f, pred, video_file):
    with _lock:
        items = load(data_dir)
        k = key_of(f)
        for it in items:
            if it["key"] == k:
                if video_file and video_file not in it["videos"]:
                    it["videos"].append(video_file)
                save(data_dir, items)
                return it
        it = {"key": k, "fight": {x: f.get(x) for x in ("id", "event_id", "comp_id", "league", "org", "event", "date", "when",
                                                        "weight", "weight_pl", "slot", "rounds", "a", "b", "odds", "source",
                                                        "geo", "lang")},
              "pred": pred, "made_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
              "videos": [video_file] if video_file else [], "status": "pending", "real": None, "proof": None}
        items.append(it)
        save(data_dir, items)
        return it


def set_result(data_dir, key, winner, method=None):
    """Ручной результат (KSW, FAME, бокс): winner 'a' | 'b' | 'void'."""
    with _lock:
        items = load(data_dir)
        it = next((x for x in items if x["key"] == key), None)
        if not it:
            raise ValueError("Прогноз не найден")
        _apply(it, winner, method)
        save(data_dir, items)
        return it


def _apply(it, winner, method=None):
    it["checked_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    if winner == "void":
        it["status"], it["real"] = "void", None
        return
    it["real"] = {"winner": winner, "method": method}
    if winner != it["pred"]["winner"]:
        it["status"] = "miss"
    elif method and method == it["pred"]["method"]:
        it["status"] = "exact"
    else:
        it["status"] = "hit"


def _start(f):
    try:
        d = dt.datetime.fromisoformat((f.get("date") or "").replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except Exception:
        return None


def _espn(f, start):
    found = None
    for d in (start.date(), start.date() + dt.timedelta(days=1), start.date() - dt.timedelta(days=1)):
        try:
            js = _get(SB.format(lg=f["league"], a=d.strftime("%Y%m%d"), b=d.strftime("%Y%m%d")))
        except Exception:
            continue
        for ev in js.get("events") or []:
            for c in ev.get("competitions") or []:
                if str(c.get("id")) == str(f.get("comp_id")):
                    found = c
        if found:
            break
    if not found:
        return "missing"
    st = (found.get("status") or {}).get("type") or {}
    if st.get("state") != "post":
        return None
    names = {c.get("athlete", {}).get("displayName"): c for c in found.get("competitors") or []}
    wa = (names.get(f["a"]["name"]) or {}).get("winner")
    wb = (names.get(f["b"]["name"]) or {}).get("winner")
    if not wa and not wb:
        return {"winner": "void"}
    det = (st.get("detail") or st.get("description") or "").lower()
    method = "ko" if "ko" in det or "knockout" in det else "sub" if "sub" in det else "dec" if "dec" in det else None
    return {"winner": "a" if wa else "b", "method": method}


def check(data_dir, log=print, ai_key=None):
    """Проверяет все ждущие прогнозы, у которых бой уже прошёл. Возвращает изменённые записи."""
    from . import wiki
    items = load(data_dir)
    now = dt.datetime.now(dt.timezone.utc)
    changed = []
    for it in items:
        f = it["fight"]
        if it["status"] != "pending":
            continue
        start = _start(f)
        if not start or now < start + dt.timedelta(hours=4):
            continue
        age = now - start
        res, how = None, ""
        try:
            if f.get("source") == "espn":
                res, how = _espn(f, start), "ESPN"
                if res == "missing":
                    res = None
            elif f.get("source") != "espn":
                res, how = wiki.find_result(f, log=log), "Википедия"
        except Exception as e:
            log(f"Проверка {f['a']['name']} vs {f['b']['name']}: {e}")
        if not res and ai_key and age > dt.timedelta(hours=10) and (it.get("ai_checks") or 0) < 6:
            last = it.get("ai_checked_at")
            if not last or (now - dt.datetime.fromisoformat(last)) > dt.timedelta(hours=10):
                try:
                    from . import agent
                    res, how = agent.result(f, ai_key, log=log), "ИИ-поиск"
                except Exception as e:
                    log(f"ИИ-проверка не получилась: {e}")
                it["ai_checks"] = (it.get("ai_checks") or 0) + 1
                it["ai_checked_at"] = now.isoformat()
                changed.append(it)
        if not res:
            if age > dt.timedelta(days=12):
                it["status"] = "void"     # за 12 дней результата так и нет — бой, видимо, отменили
                changed.append(it)
            continue
        _apply(it, res["winner"], res.get("method"))
        it["checked_by"] = how
        if res["winner"] != "void":
            log(f"Бой {f['a']['name']} vs {f['b']['name']}: победил {f[res['winner']]['name']} ({how}) → {it['status']}")
        changed.append(it)
    if changed:
        save(data_dir, items)
    return changed


def of_geo(items, geo):
    """Прогнозы одной страны (старые записи без страны — польские)."""
    return [i for i in items if (i["fight"].get("geo") or "PL") == geo]


def stats(items):
    done = [i for i in items if i["status"] in ("hit", "exact", "miss")]
    hits = [i for i in done if i["status"] in ("hit", "exact")]
    return {"total": len(done), "hits": len(hits), "exact": sum(i["status"] == "exact" for i in done),
            "pending": sum(i["status"] == "pending" for i in items), "rate": round(len(hits) / len(done), 3) if done else None}
