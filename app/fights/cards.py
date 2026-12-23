"""Расписание боёв и коэффициенты.

UFC и PFL — автоматически из ESPN (карды, рекорды бойцов, страна, коэффициенты DraftKings).
KSW, FAME MMA, Oktagon, бокс — ESPN их не даёт: программа находит пары в заголовках польских новостей
(«Leśko vs Różański», «X kontra Y» + «KSW 125») и предлагает заполнить бой вручную (коэффициенты — из STS/Fortuna/Superbet).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"}
SB = "https://site.api.espn.com/apis/site/v2/sports/mma/{lg}/scoreboard?dates={a}-{b}"
ODDS = "https://sports.core.api.espn.com/v2/sports/mma/leagues/{lg}/events/{e}/competitions/{c}/odds"
LEAGUES = {"ufc": "UFC", "pfl": "PFL"}

WEIGHT_PL = {"heavyweight": "waga ciężka", "light heavyweight": "waga półciężka", "middleweight": "waga średnia",
             "welterweight": "waga półśrednia", "lightweight": "waga lekka", "featherweight": "waga piórkowa",
             "bantamweight": "waga kogucia", "flyweight": "waga musza", "strawweight": "waga słomkowa",
             "catchweight": "umówiony limit"}
COUNTRY_PL = {"Poland": "Polska", "USA": "USA", "United States": "USA", "Brazil": "Brazylia", "Russia": "Rosja",
              "Mexico": "Meksyk", "England": "Anglia", "United Kingdom": "Wielka Brytania", "Ireland": "Irlandia",
              "France": "Francja", "Germany": "Niemcy", "Australia": "Australia", "New Zealand": "Nowa Zelandia",
              "Canada": "Kanada", "China": "Chiny", "Japan": "Japonia", "Georgia": "Gruzja", "Dagestan": "Dagestan",
              "Kazakhstan": "Kazachstan", "Ukraine": "Ukraina", "Czech Republic": "Czechy", "Czechia": "Czechy",
              "Sweden": "Szwecja", "Netherlands": "Holandia", "Spain": "Hiszpania", "Italy": "Włochy",
              "Nigeria": "Nigeria", "Cameroon": "Kamerun", "South Africa": "RPA", "Argentina": "Argentyna",
              "Chile": "Chile", "Peru": "Peru", "Venezuela": "Wenezuela", "Colombia": "Kolumbia", "Armenia": "Armenia",
              "Azerbaijan": "Azerbejdżan", "Uzbekistan": "Uzbekistan", "Kyrgyzstan": "Kirgistan", "Tajikistan": "Tadżykistan",
              "South Korea": "Korea Płd.", "Scotland": "Szkocja", "Wales": "Walia", "Belgium": "Belgia", "Austria": "Austria",
              "Switzerland": "Szwajcaria", "Lithuania": "Litwa", "Latvia": "Łotwa", "Belarus": "Białoruś", "Moldova": "Mołdawia",
              "Romania": "Rumunia", "Bulgaria": "Bułgaria", "Serbia": "Serbia", "Croatia": "Chorwacja", "Bosnia and Herzegovina": "Bośnia",
              "Turkey": "Turcja", "Iran": "Iran", "Iraq": "Irak", "Morocco": "Maroko", "Tunisia": "Tunezja", "Egypt": "Egipt"}
POLISH_STARS = ["chalidow", "khalidov", "pudzianowski", "błachowicz", "blachowicz", "szpilka", "tybura", "oleksiejczuk",
                "kowalkiewicz", "jędrzejczyk", "jedrzejczyk", "bartosiński", "bartosinski", "parnasse", "materla", "ziółkowski",
                "gamrot", "kuberski", "wrzosek", "różański", "rozanski", "leśko", "lesko", "jóźwiak", "pudzian", "sokołowski",
                "adamek", "wach", "usyk", "fury", "joshua", "masternak", "głowacki", "kownacki", "fame", "prime", "clout"]


def _get(url, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def dec_from_american(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if x == 0:
        return None
    return round(1 + (x / 100 if x > 0 else 100 / -x), 2)


def weight_pl(w):
    w0 = (w or "").lower()
    women = "women" in w0
    for k in sorted(WEIGHT_PL, key=len, reverse=True):
        if k in w0:
            return WEIGHT_PL[k] + (" kobiet" if women else "")
    return w or ""


def _fighter(c):
    a = c.get("athlete") or {}
    rec = next((r.get("summary") for r in c.get("records") or [] if r.get("type") == "total"), "") or ""
    country = (a.get("flag") or {}).get("alt") or ""
    return {"name": a.get("displayName") or a.get("fullName") or "?", "espn_id": str(a.get("id") or ""), "short": a.get("shortName") or a.get("displayName") or "?",
            "country": country, "country_pl": COUNTRY_PL.get(country, country), "record": rec,
            "flag": (a.get("flag") or {}).get("href") or "", "home_away": c.get("homeAway"), "winner": c.get("winner")}


def _is_polish(f):
    return f.get("country") == "Poland" or any(s in (f.get("name") or "").lower() for s in POLISH_STARS)


def _odds(lg, e, c):
    try:
        js = _get(ODDS.format(lg=lg, e=e, c=c), 15)
        it = (js.get("items") or [])[0]
        if "$ref" in it and "awayAthleteOdds" not in it:
            it = _get(it["$ref"].replace("http://", "https://"), 15)
        return {"home": dec_from_american((it.get("homeAthleteOdds") or {}).get("moneyLine")),
                "away": dec_from_american((it.get("awayAthleteOdds") or {}).get("moneyLine")),
                "provider": (it.get("provider") or {}).get("name") or ""}
    except Exception:
        return None


def fetch(days=45, leagues=("ufc", "pfl"), log=print):
    """Ближайшие бои UFC/PFL за days дней. Возвращает список боёв, интересные для Польши — выше."""
    a = dt.date.today()
    b = a + dt.timedelta(days=days)
    fights, todo = [], []
    for lg in leagues:
        try:
            js = _get(SB.format(lg=lg, a=a.strftime("%Y%m%d"), b=b.strftime("%Y%m%d")))
        except Exception as e:
            log(f"{LEAGUES.get(lg, lg)}: расписание не загрузилось ({e})")
            continue
        for ev in js.get("events") or []:
            comps = ev.get("competitions") or []
            for i, c in enumerate(comps):
                st = ((c.get("status") or {}).get("type") or {})
                if st.get("state") == "post":
                    continue
                cs = c.get("competitors") or []
                if len(cs) != 2:
                    continue
                pos = len(comps) - 1 - i      # ESPN: сначала прелимы, последний — главный бой
                slot = "walka wieczoru" if pos == 0 else "co-main event" if pos == 1 else "karta główna" if pos <= 4 else "karta wstępna"
                fa, fb = _fighter(cs[0]), _fighter(cs[1])
                w = (c.get("type") or {}).get("abbreviation") or ""
                rounds = 5 if pos == 0 or "title" in w.lower() else 3
                f = {"id": f"espn:{c.get('id')}", "event_id": ev.get("id"), "comp_id": c.get("id"), "league": lg,
                     "org": LEAGUES.get(lg, lg.upper()), "event": ev.get("name") or "", "date": c.get("date") or ev.get("date"),
                     "weight": w, "weight_pl": weight_pl(w), "slot": slot, "pos": pos, "rounds": rounds, "a": fa, "b": fb,
                     "polish": _is_polish(fa) or _is_polish(fb), "odds": None, "source": "espn"}
                fights.append(f)
                if pos <= 5 or f["polish"]:
                    todo.append(f)
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda f: _odds(f["league"], f["event_id"], f["comp_id"]), todo))
    for f, o in zip(todo, res):
        if o and o.get("home") and o.get("away"):
            ha = {f["a"]["home_away"]: "a", f["b"]["home_away"]: "b"}
            f["odds"] = {ha.get("home", "a"): o["home"], ha.get("away", "b"): o["away"], "provider": o["provider"]}
    for f in fights:
        f["interest"] = interest(f)
        f["when"] = when_pl(f["date"])
    fights.sort(key=lambda f: (-f["interest"], f["date"] or ""))
    return fights


def interest(f):
    s = {0: 10, 1: 7}.get(f.get("pos", 9), 4 if f.get("pos", 9) <= 4 else 1)
    if f.get("polish"):
        s += 12
    o = f.get("odds") or {}
    if o.get("a") and o.get("b"):
        pa, pb = 1 / o["a"], 1 / o["b"]
        if abs(pa - pb) / (pa + pb) < 0.15:
            s += 2           # równa walka — ciekawiej
    if "title" in (f.get("weight") or "").lower():
        s += 3
    return s


def when_pl(iso):
    try:
        d = dt.datetime.fromisoformat((iso or "").replace("Z", "+00:00"))
        try:
            from zoneinfo import ZoneInfo
            d = d.astimezone(ZoneInfo("Europe/Warsaw"))
        except Exception:
            d = d + dt.timedelta(hours=1)
        return d.strftime("%d.%m %H:%M")
    except Exception:
        return ""


# ---------------- пары боёв из заголовков польских новостей (KSW, FAME, Oktagon, бокс) ----------------
_ORG = r"(KSW\s?\d+|FAME\s?(?:MMA\s?)?\d+|PRIME\s?(?:MMA\s?)?\d+|CLOUT\s?(?:MMA\s?)?\d+|OKTAGON\s?\d+|UFC\s?\d+|XTB\s?KSW\s?\d+|HIGH\s?LEAGUE\s?\d*|BABILON\s?\w*|KNOCKOUT\s?BOXING\s?NIGHT\s?\d*)"
_NAME = r"([A-ZŁŚŻŹĆŃÓĘĄ][\w\-’'ąćęłńóśźżÀ-ÿ]+(?:\s[A-ZŁŚŻŹĆŃÓĘĄ][\w\-’'ąćęłńóśźżÀ-ÿ]+)?)"
_VS = re.compile(_NAME + r"\s+(?:vs\.?|kontra|–|-)\s+" + _NAME)


def from_news(items):
    """Ищет в заголовках «Imię Nazwisko vs/kontra Imię Nazwisko» + название гали. Возвращает подсказки для ручного боя."""
    out, seen = [], set()
    for it in items or []:
        t = re.sub(r"[„”“\"]", "", it.get("title") or "")
        org = re.search(_ORG, t, re.I)
        for m in _VS.finditer(t):
            a, b = m.group(1).strip(), m.group(2).strip()
            if a.lower() in ("walka", "gala", "kto", "ksw", "ufc") or b.lower() in ("walka", "gala"):
                continue
            key = tuple(sorted([a.lower(), b.lower()]))
            if key in seen:
                continue
            seen.add(key)
            out.append({"a": a, "b": b, "event": org.group(1).upper() if org else "", "title": it.get("title"),
                        "link": it.get("link"), "source": it.get("source")})
    return out[:20]
