"""Карды и результаты KSW и Oktagon из английской Википедии (страницы «2026 in Konfrontacja Sztuk Walki» и т.п.).

Википедия обновляется фанатами в течение пары часов после гали: там и полный кард заранее, и результаты
(«def.», способ, раунд). Этого хватает, чтобы бои KSW/Oktagon появлялись в программе сами и проверялись сами.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.parse
import urllib.request

from .cards import weight_pl, interest, POLISH_STARS

API = "https://en.wikipedia.org/w/api.php?action=parse&page={p}&prop=wikitext&format=json&formatversion=2&redirects=1"
UA = {"User-Agent": "ContentFarm/2 (fight schedule reader; https://github.com/stream-clipper-team)"}
ORGS = {"KSW": "Konfrontacja_Sztuk_Walki", "Oktagon": "Oktagon_MMA"}
_cache = {}
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                       "September", "October", "November", "December"], 1)}


def _page(title, max_age=3 * 3600, force=False):
    hit = _cache.get(title)
    if hit and not force and time.time() - hit[0] < max_age:
        return hit[1]
    url = API.format(p=urllib.parse.quote(title))
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
        js = json.loads(r.read().decode("utf-8"))
    text = (js.get("parse") or {}).get("wikitext") or ""
    _cache[title] = (time.time(), text)
    return text


def _clean(s):
    s = re.sub(r"<ref[^>]*/>", "", s or "")
    s = re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"<[^>]+>", "", s)
    return s.replace("'''", "").replace("''", "").strip()


def _date(s):
    m = re.search(r"([A-Z][a-z]+)\s+(\d{1,2}),\s*(\d{4})", s or "")
    if not m or m.group(1) not in MONTHS:
        return None
    return dt.date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))


def _blocks(text, name):
    """Все {{name ...}} шаблоны (с учётом вложенных {{}}) по порядку."""
    out, i = [], 0
    tag = "{{" + name
    while True:
        i = text.find(tag, i)
        if i < 0:
            return out
        j, depth = i, 0
        while j < len(text):
            if text.startswith("{{", j):
                depth += 1
                j += 2
            elif text.startswith("}}", j):
                depth -= 1
                j += 2
                if depth == 0:
                    break
            else:
                j += 1
        out.append(text[i:j])
        i = j


def _split_params(block):
    body = block[2:-2]
    parts, depth, cur = [], 0, ""
    k = 0
    while k < len(body):
        ch = body[k]
        if body.startswith("{{", k) or body.startswith("[[", k):
            depth += 1
            cur += body[k:k + 2]
            k += 2
            continue
        if body.startswith("}}", k) or body.startswith("]]", k):
            depth -= 1
            cur += body[k:k + 2]
            k += 2
            continue
        if ch == "|" and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
        k += 1
    parts.append(cur)
    return parts[1:]


def _fighter(raw):
    t = _clean(raw)
    champ = bool(re.search(r"\((?:c|ic)\)", t))
    name = re.sub(r"\s*\((?:c|ic)\)\s*", " ", t).strip()
    return {"name": name, "short": name, "country": "", "country_pl": "", "record": "", "flag": "", "champ": champ}


def method_of(s):
    s = (s or "").lower()
    if not s:
        return None
    if "no contest" in s or "draw" in s:
        return "void"
    if "submission" in s:
        return "sub"
    if "decision" in s:
        return "dec"
    if "ko" in s or "knockout" in s or "stoppage" in s or "retirement" in s or "doctor" in s:
        return "ko"
    return None


def events(org="KSW", years=None, force=False, log=print):
    """Все гали организации за годы (по умолчанию — текущий и следующий): название, дата, место, бои."""
    y = dt.date.today().year
    years = years or ([y - 1, y, y + 1] if dt.date.today().month == 1 else [y, y + 1])
    out = []
    for yr in years:
        title = f"{yr} in {ORGS[org]}"
        try:
            text = _page(title, force=force)
        except Exception as e:
            log(f"{org} {yr}: Википедия не ответила ({e})")
            continue
        heads = [(m.start(), _clean(m.group(1))) for m in re.finditer(r"\n==\s*([^=\n].*?)\s*==\s*\n", text)]
        for k, (pos, head) in enumerate(heads):
            if not re.search(r"(KSW|Oktagon)\s*\d+|KSW|Oktagon", head):
                continue
            sec = text[pos:heads[k + 1][0] if k + 1 < len(heads) else len(text)]
            if "MMAevent bout" not in sec:
                continue
            info = _blocks(sec, "Infobox MMA event")
            date = None
            venue = city = ""
            if info:
                for p_ in _split_params(info[0]):
                    if "=" in p_:
                        kk, vv = p_.split("=", 1)
                        kk = kk.strip()
                        if kk == "date":
                            date = _date(_clean(vv)) or _date(vv)
                        elif kk == "venue":
                            venue = _clean(vv)
                        elif kk == "city":
                            city = _clean(vv)
            if not date:
                continue
            bouts = []
            for i, b in enumerate(_blocks(sec, "MMAevent bout")):
                ps = [x.strip() for x in _split_params(b)]
                ps += [""] * (8 - len(ps))
                weight, fa, mid, fb, meth, rnd, tm, note = ps[:8]
                a, bb = _fighter(fa), _fighter(fb)
                if not a["name"] or not bb["name"]:
                    continue
                res = None
                if mid.strip().lower().startswith("def"):
                    m = method_of(meth)
                    res = {"winner": "a", "method": None if m == "void" else m, "round": rnd, "raw": _clean(meth)}
                    if m == "void":
                        res = {"winner": "void", "raw": _clean(meth)}
                elif "draw" in mid.lower() or "nc" == mid.strip().lower() or "no contest" in (meth or "").lower():
                    res = {"winner": "void", "raw": _clean(meth)}
                note_c = _clean(note)
                bouts.append({"weight": _clean(weight), "a": a, "b": bb, "result": res, "title": "championship" in note_c.lower(),
                              "note": note_c, "pos": i})
            out.append({"org": org, "event": head.strip(), "date": date.isoformat(), "venue": venue, "city": city, "bouts": bouts})
    return out


def _polish(name):
    n = name.lower()
    return any(s in n for s in POLISH_STARS) or bool(re.search(r"(ski|cki|dzki|wicz|czyk|niak|szak|ńczak|ł)\b", n)) \
        or any(ch in n for ch in "łśżźćńąę")


def fetch(days=60, orgs=("KSW", "Oktagon"), log=print):
    """Ближайшие бои KSW/Oktagon в том же виде, что бои ESPN (cards.fetch)."""
    today = dt.date.today()
    out = []
    for org in orgs:
        for ev in events(org, log=log):
            d = dt.date.fromisoformat(ev["date"])
            if d < today or d > today + dt.timedelta(days=days):
                continue
            if org == "Oktagon" and "pol" not in (ev["city"] + ev["venue"]).lower() \
                    and not any(_polish(b["a"]["name"]) or _polish(b["b"]["name"]) for b in ev["bouts"]):
                continue
            for b in ev["bouts"]:
                if b["result"]:
                    continue
                pos = b["pos"]
                slot = "walka wieczoru" if pos == 0 else "co-main event" if pos == 1 else "karta główna" if pos <= 5 else "karta wstępna"
                title = b["title"] or b["a"]["champ"] or b["b"]["champ"]
                pol = org == "KSW" or _polish(b["a"]["name"]) or _polish(b["b"]["name"])
                f = {"id": f"wiki:{org}:{ev['date']}:{b['a']['name']}|{b['b']['name']}", "league": org.lower(), "org": org,
                     "event": ev["event"].replace("XTB ", ""), "date": ev["date"] + "T19:00:00+01:00",
                     "weight": b["weight"] + (" title" if title else ""), "weight_pl": weight_pl(b["weight"]),
                     "slot": slot, "pos": pos, "rounds": 5 if title else 3, "a": b["a"], "b": b["b"],
                     "polish": pol, "odds": None, "source": "wiki", "venue": ", ".join(x for x in (ev["venue"], ev["city"]) if x),
                     "note": b["note"]}
                f["interest"] = interest(f) + (3 if org == "KSW" else 0)
                f["when"] = dt.date.fromisoformat(ev["date"]).strftime("%d.%m") + " 20:00"
                out.append(f)
    return out


def _norm(n):
    import unicodedata
    n = unicodedata.normalize("NFKD", n or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", "", n).split()


def _same(x, y):
    a, b = _norm(x), _norm(y)
    return bool(a and b) and (a[-1] == b[-1] or a == b)


def find_result(f, log=print):
    """Результат боя по Википедии: {'winner': 'a'|'b'|'void', 'method': ...} или None (ещё нет)."""
    org = (f.get("org") or "").upper()
    orgs = ["KSW"] if org.startswith("KSW") else ["Oktagon"] if org.startswith("OKTAGON") else ["KSW", "Oktagon"]
    try:
        d = dt.date.fromisoformat((f.get("date") or "")[:10])
    except Exception:
        d = None
    for o in orgs:
        for ev in events(o, years=[d.year] if d else None, force=True, log=log):
            if d and abs((dt.date.fromisoformat(ev["date"]) - d).days) > 3:
                continue
            for b in ev["bouts"]:
                if not b["result"]:
                    continue
                if _same(b["a"]["name"], f["a"]["name"]) and _same(b["b"]["name"], f["b"]["name"]):
                    w = b["result"]["winner"]
                elif _same(b["a"]["name"], f["b"]["name"]) and _same(b["b"]["name"], f["a"]["name"]):
                    w = b["result"]["winner"]
                    w = {"a": "b", "b": "a"}.get(w, w)
                else:
                    continue
                return {"winner": w, "method": b["result"].get("method"), "raw": b["result"].get("raw")}
    return None
