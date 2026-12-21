"""ИИ-агент боёв (Claude + поиск в интернете). Работает, если в настройках есть ключ Claude.

• analyze(f)  — собирает про бой всё, что есть в сети (рекорды, серии, стиль, коэффициенты польских букмекеров,
                история встречи, контекст гали), ставит прогноз (победитель, способ, раунд) и пишет живой
                польский текст для ролика + заголовок/описание/хэштеги.
• result(f)   — после гали ищет, кто победил и как (для FAME, Prime, бокса и всего, чего нет в Википедии/ESPN).

Без ключа программа работает как раньше (коэффициенты/рекорды + шаблонный текст).
Модель по умолчанию — Sonnet 5.5: разбор одного боя с 3–4 поисками стоит примерно 4–7 центов.
"""
from __future__ import annotations

import datetime as dt
import json
import re

MODEL = "claude-sonnet-5-5"
SEARCH = {"type": "web_search_20250305", "name": "web_search", "max_uses": 4,
          "user_location": {"type": "approximate", "country": "PL", "timezone": "Europe/Warsaw"}}


def _client(key):
    import anthropic
    return anthropic.Anthropic(api_key=key)


def ask(key, prompt, searches=4, model=None, max_tokens=2500, log=print):
    """Один запрос к Claude с поиском. Возвращает dict из JSON-ответа (или None)."""
    cl = _client(key)
    tools = [dict(SEARCH, max_uses=searches)] if searches else []
    msgs = [{"role": "user", "content": prompt}]
    text = ""
    for _ in range(3):      # pause_turn — длинный поиск, продолжаем
        kw = {"model": model or MODEL, "max_tokens": max_tokens, "messages": msgs}
        if tools:
            kw["tools"] = tools
        r = cl.messages.create(**kw)
        text += "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", "") == "text")
        if r.stop_reason != "pause_turn":
            break
        msgs = msgs + [{"role": "assistant", "content": r.content}]
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        log("ИИ не вернул данные")
        return None
    raw = m.group(0)
    for cand in (raw, raw[:raw.rfind("}") + 1]):
        try:
            return json.loads(cand)
        except Exception:
            continue
    log("ИИ вернул неразборчивый ответ")
    return None


ANALYZE = """Jesteś analitykiem MMA/boksu i scenarzystą wiralowego polskiego kanału z typami na walki (TikTok/Reels/Shorts).
Dzisiaj jest {today}. Walka: {a} vs {b} — {event} ({org}), data: {date}, kategoria: {weight}, rund: {rounds}, pozycja na karcie: {slot}.
Znane dane: bilans {a}: {ra}; bilans {b}: {rb}; kursy: {odds}. Dodatkowo: {note}

ZADANIE:
1. Wyszukaj w internecie (po polsku i po angielsku) aktualne informacje: bilanse (W-L-D), serie zwycięstw/porażek, jak kończą walki
   (KO / poddania / decyzje), styl, wiek, zasięg, ostatnie walki, kontuzje, zmiany rywala, ewentualną wcześniejszą walkę tych dwóch,
   kursy polskich bukmacherów (STS, Fortuna, Superbet, Betclic) jeśli są. Nie zgaduj faktów — jeśli czegoś nie znalazłeś, pomiń.
2. Postaw typ: zwycięzca, sposób (ko = KO/TKO, sub = poddanie, dec = decyzja), runda (dla dec = liczba rund), prawdopodobieństwo 0.5-0.85.
   Jeśli są kursy — nie odchodź od nich bez mocnego powodu.
3. Napisz tekst lektora po polsku: mocny hak w pierwszych 2 sekundach (intryga, konflikt, liczba, pytanie), krótkie potoczne zdania
   jak u polskiego komentatora, konkretne fakty z wyszukiwania, zwrot w środku („Ale jest jeden szczegół…”), bez wulgaryzmów,
   bez obietnic pewnej wygranej i bez zachęcania do hazardu.

Odpowiedz WYŁĄCZNIE JSON-em:
{{"winner": "a" lub "b" (a = {a}, b = {b}),
 "prob": 0.5-0.85, "method": "ko"|"sub"|"dec", "round": liczba,
 "record_a": "W-L-D albo pusto", "record_b": "W-L-D albo pusto",
 "country_a": "kraj po polsku albo pusto", "country_b": "kraj po polsku albo pusto",
 "odds": {{"a": kurs dziesiętny albo null, "b": kurs albo null, "bookie": "nazwa albo pusto"}},
 "reasons": ["3 krótkie powody typu na ekran, do 38 znaków każdy"],
 "hook": "napis na ekran, 2-4 słowa WIELKIMI LITERAMI",
 "v_intro": "1-2 zdania haka, do 22 słów",
 "v_analysis": "2-4 zdania analizy z konkretnymi faktami, do 55 słów",
 "v_pick": "zdanie z typem, do 18 słów",
 "v_cta": "pytanie do komentarzy, do 12 słów",
 "title": "tytuł posta do 80 znaków, intrygujący, bez clickbaitu",
 "description": "opis 2-3 zdania z faktami i pytaniem na końcu",
 "hashtags": ["7-9 hashtagów bez #: organizacja, nazwiska, mma, typy, sportywalki"],
 "fight_date": "data walki RRRR-MM-DD jeśli znalazłeś, inaczej pusto",
 "fight_event": "nazwa gali, jeśli znalazłeś, inaczej pusto",
 "summary_ru": "2 zdania po rosyjsku: dlaczego taki typ (dla operatora programu)"}}
"""

RESULT = """Dzisiaj jest {today}. Znajdź w internecie oficjalny wynik walki {a} vs {b} ({event}, {org}, planowana data {date}).
Odpowiedz WYŁĄCZNIE JSON-em:
{{"status": "done" (walka się odbyła) | "pending" (jeszcze nie było / brak wyniku) | "cancelled" (odwołana / zmiana rywala),
 "winner": "a" | "b" | "draw" | "nc" | null   (a = {a}, b = {b}),
 "method": "ko" | "sub" | "dec" | null, "round": liczba albo null, "source": "skąd wynik"}}
Nie zgaduj: jeśli nie ma pewnego wyniku z wiarygodnego źródła, zwróć status "pending".
"""


def _odds_txt(f):
    o = f.get("odds") or {}
    return f"{f['a']['name']} {o['a']}, {f['b']['name']} {o['b']}" if o.get("a") and o.get("b") else "brak"


def analyze(f, key, model=None, log=print):
    js = ask(key, ANALYZE.format(today=dt.date.today().isoformat(), a=f["a"]["name"], b=f["b"]["name"],
                                 event=f.get("event") or "", org=f.get("org") or "", date=(f.get("date") or "")[:10],
                                 weight=f.get("weight") or f.get("weight_pl") or "?", rounds=f.get("rounds") or 3,
                                 slot=f.get("slot") or "", ra=f["a"].get("record") or "?", rb=f["b"].get("record") or "?",
                                 odds=_odds_txt(f), note=f.get("note") or "—"), model=model, log=log)
    if not js or js.get("winner") not in ("a", "b"):
        return None
    js["method"] = js.get("method") if js.get("method") in ("ko", "sub", "dec") else "dec"
    try:
        js["prob"] = max(0.5, min(0.9, float(js.get("prob") or 0.6)))
    except Exception:
        js["prob"] = 0.6
    try:
        js["round"] = int(js.get("round") or 0)
    except Exception:
        js["round"] = 0
    js["reasons"] = [str(x)[:44] for x in (js.get("reasons") or []) if x][:3]
    js["hook"] = (js.get("hook") or "").upper()[:30]
    return js


def apply(f, a, log=print):
    """Дополняет бой данными, которые нашёл агент (рекорды, страны, коэффициенты)."""
    for s in ("a", "b"):
        if a.get(f"record_{s}") and not f[s].get("record"):
            f[s]["record"] = str(a[f"record_{s}"])[:12]
        if a.get(f"country_{s}") and not f[s].get("country_pl"):
            f[s]["country_pl"] = str(a[f"country_{s}"])[:18]
    o = a.get("odds") or {}
    try:
        if not (f.get("odds") or {}).get("a") and o.get("a") and o.get("b") and 1.01 < float(o["a"]) < 30 and 1.01 < float(o["b"]) < 30:
            f["odds"] = {"a": round(float(o["a"]), 2), "b": round(float(o["b"]), 2), "provider": o.get("bookie") or ""}
    except Exception:
        pass
    return f


def to_pred(f, a):
    """Ответ агента → прогноз в формате predict.predict()."""
    rounds = int(f.get("rounds") or 3)
    pw = a["prob"]
    pa = pw if a["winner"] == "a" else 1 - pw
    rnd = rounds if a["method"] == "dec" else max(1, min(rounds, a["round"] or 1))
    conf = "wysoka" if pw >= 0.7 else "średnia" if pw >= 0.57 else "niska"
    return {"winner": a["winner"], "prob": round(pw, 3), "prob_a": round(pa, 3), "method": a["method"], "round": rnd,
            "rounds": rounds, "basis": "analiza AI" + (" + kursy" if (f.get("odds") or {}).get("a") else ""), "confidence": conf,
            "story": {k: a.get(k) for k in ("hook", "v_intro", "v_analysis", "v_pick", "v_cta", "reasons", "title",
                                            "description", "hashtags", "summary_ru")}}


def result(f, key, model=None, log=print):
    js = ask(key, RESULT.format(today=dt.date.today().isoformat(), a=f["a"]["name"], b=f["b"]["name"], event=f.get("event") or "",
                                org=f.get("org") or "", date=(f.get("date") or "")[:10]), searches=3, model=model,
             max_tokens=800, log=log)
    if not js:
        return None
    st = js.get("status")
    if st == "cancelled":
        return {"winner": "void", "method": None}
    if st != "done":
        return None
    w = js.get("winner")
    if w in ("draw", "nc"):
        return {"winner": "void", "method": None}
    if w not in ("a", "b"):
        return None
    return {"winner": w, "method": js.get("method") if js.get("method") in ("ko", "sub", "dec") else None,
            "source": js.get("source")}
