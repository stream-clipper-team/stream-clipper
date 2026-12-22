"""ИИ-агент боёв (Claude + поиск в интернете). Работает, если в настройках есть ключ Claude.

• analyze(f)  — собирает про бой всё, что есть в сети (рекорды, серии, стиль, коэффициенты польских букмекеров,
                история встречи, контекст гали), ставит прогноз (победитель, способ, раунд) и пишет живой
                польский текст для ролика + заголовок/описание/хэштеги.
• result(f)   — после гали ищет, кто победил и как (для FAME, Prime, бокса и всего, чего нет в Википедии/ESPN).

Без ключа программа работает как раньше (коэффициенты/рекорды + шаблонный текст).
Модель — из настроек программы (по умолчанию Sonnet 5.5): разбор одного боя с 3–4 поисками стоит примерно 4–7 центов.
"""
from __future__ import annotations

import datetime as dt
import json
import re

MODEL = "claude-sonnet-5-5"
MODEL_FAST = "claude-haiku-5-5"     # дешёвая модель для простых задач (переписать текст под другой канал)
ECONOMY = True                      # экономный режим: меньше веб-поиска (каждый поиск — 1 цент + много входного текста)
SEARCH = {"type": "web_search_20250305", "name": "web_search", "max_uses": 4,
      }


def _client(key):
    import anthropic
    return anthropic.Anthropic(api_key=key)


def parse_json(text):
    """Самый большой JSON-объект в тексте ответа (ответ с поиском бывает с пояснениями до и после)."""
    dec = json.JSONDecoder()
    best = None
    for m in re.finditer(r"\{", text or ""):
        try:
            obj, end = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict) and (best is None or len(json.dumps(obj)) > len(json.dumps(best))):
            best = obj
    return best


def ask(key, prompt, searches=4, model=None, max_tokens=2500, log=print, country=None):
    """Один запрос к Claude с поиском. Возвращает dict из JSON-ответа (или None).
    Если ответ оборвался или пришёл без JSON — модель коротко просят выдать только JSON (без нового поиска)."""
    cl = _client(key)
    tools = [dict(SEARCH, max_uses=searches)] if searches else []
    if tools and country:
        tools[0]["user_location"] = {"type": "approximate", "country": country}
    msgs = [{"role": "user", "content": prompt}]
    text, r = "", None
    for _ in range(4):      # pause_turn — длинный поиск, продолжаем
        kw = {"model": model or MODEL, "max_tokens": max_tokens, "messages": msgs}
        if tools:
            kw["tools"] = tools
        r = cl.messages.create(**kw)
        text += "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", "") == "text")
        msgs = msgs + [{"role": "assistant", "content": r.content}]
        if r.stop_reason != "pause_turn":
            break
    js = parse_json(text)
    if js:
        return js
    # вторая попытка: только JSON, без поиска, с запасом по длине
    try:
        if r is not None and r.stop_reason == "max_tokens":
            log("Ответ ИИ оборвался — прошу выдать данные заново")
        follow = msgs + [{"role": "user", "content": "Now output ONLY the final JSON object described in my first message — "
                                                      "no explanations, no markdown, nothing before or after it."}]
        r2 = cl.messages.create(model=model or MODEL, max_tokens=max(max_tokens, 6000), messages=follow)
        js = parse_json("".join(getattr(b, "text", "") for b in r2.content if getattr(b, "type", "") == "text"))
        if js:
            return js
    except Exception as e:
        log(f"Повторный запрос к ИИ не получился: {e}")
    log("ИИ не вернул данные в нужном виде")
    return None


ANALYZE = """You are an MMA/boxing analyst and the scriptwriter of a viral short-video channel (TikTok/Reels/Shorts) with fight picks
for an audience in {country}. Everything the viewer sees or hears must be in {lang_name}.
Today is {today}. Fight: {a} vs {b} — {event} ({org}), date: {date}, weight class: {weight}, rounds: {rounds}, card position: {slot}.
Known data: record of {a}: {ra}; record of {b}: {rb}; odds: {odds}. Extra: {note}

TASK:
1. Search the web (in {lang_name} and in English) for current facts: records (W-L-D), win/loss streaks, how they win (KO / submission /
   decision), style, age, reach, recent fights, injuries, opponent changes, any previous fight between them, and the odds of local
   bookmakers ({bookies}) if available. Do not guess facts — if you did not find something, leave it out.
2. Make the pick: winner, method (ko = KO/TKO, sub = submission, dec = decision), round (for dec = number of rounds), probability 0.5-0.85.
   If there are odds, do not go against them without a strong reason.
3. Write the voice-over in {lang_name}: a strong hook in the first 2 seconds (intrigue, conflict, a number, a question), short spoken
   sentences like a local commentator, concrete facts from your search, a twist in the middle ("but there is one detail..."),
   no profanity, never promise a sure win and never encourage gambling.

Reply ONLY with JSON (all texts in {lang_name}, except summary_ru):
{{"winner": "a" or "b" (a = {a}, b = {b}),
 "prob": 0.5-0.85, "method": "ko"|"sub"|"dec", "round": number,
 "record_a": "W-L-D or empty", "record_b": "W-L-D or empty",
 "country_a": "country name in {lang_name} or empty", "country_b": "country name in {lang_name} or empty",
 "odds": {{"a": decimal odds or null, "b": decimal odds or null, "bookie": "name or empty"}},
 "reasons": ["3 short on-screen reasons for the pick, max 38 characters each"],
 "hook": "on-screen hook, 2-4 words IN CAPITALS",
 "v_intro": "1-2 hook sentences, max 22 words",
 "v_analysis": "2-4 sentences of analysis with concrete facts, max 55 words",
 "v_pick": "one sentence with the pick, max 18 words",
 "v_cta": "question for the comments, max 12 words",
 "title": "post title up to 80 characters, intriguing, no false clickbait",
 "description": "post description, 2-3 sentences with facts, ending with a question",
 "hashtags": ["10-12 hashtags without #, most specific first: event (e.g. ksw105), organisation, fighter names, then mma/picks/local fight hashtags in {lang_name}; no fyp/viral"],
 "fight_date": "fight date YYYY-MM-DD if found, else empty",
 "fight_event": "event name if found, else empty",
 "summary_ru": "2 sentences in Russian: why this pick (for the operator of the program)"}}
"""

RESULT = """Today is {today}. Search the web for the official result of the fight {a} vs {b} ({event}, {org}, scheduled date {date}).
Reply ONLY with JSON:
{{"status": "done" (the fight took place) | "pending" (not yet / no result) | "cancelled" (cancelled / opponent changed),
 "winner": "a" | "b" | "draw" | "nc" | null   (a = {a}, b = {b}),
 "method": "ko" | "sub" | "dec" | null, "round": number or null, "source": "where the result is from"}}
Do not guess: if there is no certain result from a reliable source, return status "pending".
"""


def _odds_txt(f):
    o = f.get("odds") or {}
    return f"{f['a']['name']} {o['a']}, {f['b']['name']} {o['b']}" if o.get("a") and o.get("b") else "brak"


def analyze(f, key, model=None, log=print):
    from .geos import get
    g = get(f.get("geo"))
    js = ask(key, ANALYZE.format(country=g["country"], lang_name=g["lang_name"], bookies=g["bookies"],
                                 today=dt.date.today().isoformat(), a=f["a"]["name"], b=f["b"]["name"],
                                 event=f.get("event") or "", org=f.get("org") or "", date=(f.get("date") or "")[:10],
                                 weight=f.get("weight") or f.get("weight_pl") or "?", rounds=f.get("rounds") or 3,
                                 slot=f.get("slot") or "", ra=f["a"].get("record") or "?", rb=f["b"].get("record") or "?",
                                 odds=_odds_txt(f), note=f.get("note") or "—"), model=model, log=log,
             searches=2 if ECONOMY else 4,
             country={"Poland": "PL", "Brazil": "BR"}.get(g["country"]))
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
            "rounds": rounds, "basis": "analiza AI" + ("" if (f.get("odds") or {}).get("a") else ""), "confidence": conf,
            "story": {k: a.get(k) for k in ("hook", "v_intro", "v_analysis", "v_pick", "v_cta", "reasons", "title",
                                            "description", "hashtags", "summary_ru")}}


def result(f, key, model=None, log=print):
    js = ask(key, RESULT.format(today=dt.date.today().isoformat(), a=f["a"]["name"], b=f["b"]["name"], event=f.get("event") or "",
                                org=f.get("org") or "", date=(f.get("date") or "")[:10]), searches=1 if ECONOMY else 3, model=model,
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


REWRITE = """You adapt a short-video text so the SAME story can be posted as a separate, unique video on ANOTHER channel.
All texts stay in {lang_name}. This is version #{k} — it must clearly differ from the original{avoid_note}:
- a different hook and opening angle, different words in EVERY text (no text may repeat the original);
- a different post title and description (the description may end with a different question);
- lists (e.g. "captions", "reasons") keep the same number of items and the same order of meaning, short on-screen texts;
- keep every fact, number, name and quote exactly true; add NO new facts; keep about the same length.
Return ONLY a JSON object with exactly these keys: {keys}. Keep IN CAPITALS what is in capitals.{scenes_note}
ORIGINAL JSON:
{orig}"""

_SCENES_NOTE = """
"scenes": keep the SAME number of scenes and for each the same "visual", "query", "value", "label", "items", "by" —
rewrite only "text" (the spoken part; scene texts joined with spaces form the whole voice-over) and "caption"
(2-4 words IN CAPITALS). Scene 1 text is the new hook line, the last scene ends with the new question."""


def rewrite(key, obj, keys, lang_name, k, model=None, avoid=None, log=print):
    """Уникальная переписанная версия текста (для ролика на другой канал). Без поиска — дёшево (~1-2 цента).
    Возвращает dict с ключами keys или None."""
    keys = [x for x in keys if x in obj]
    orig = {x: obj[x] for x in keys}
    av = [a for a in (avoid or []) if a]
    js = ask(key, REWRITE.format(lang_name=lang_name, k=k, keys=", ".join(f'"{x}"' for x in keys), orig=json.dumps(orig, ensure_ascii=False),
                                 scenes_note=_SCENES_NOTE if "scenes" in keys else "",
                                 avoid_note=(" and from these hooks of other versions: " + "; ".join(av)) if av else ""),
             searches=0, model=model or MODEL_FAST, max_tokens=5000, log=log)
    if not js:
        return None
    return {x: js[x] for x in keys if js.get(x)}
