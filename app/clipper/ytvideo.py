"""Видео для YouTube по нашему шаблону (лонг 16:9 или шортс 9:16).

Тема и ключи → текст (Claude) → озвучка с таймингом слов (ElevenLabs) → футаж (Pexels / Pixabay / своя папка)
→ монтаж: превью последним кадром, плавные склейки с панорамой, пословные субтитры, инфографика 30–50%
(плашка «COMENTÁRIO FIXADO», цифры, списки, карточки, штамп, финал с колокольчиком), бейдж с таймером,
тихая музыка → готовый ролик без метаданных + «Публикация.txt» (название, описание, хэштеги, теги).
Каналы не зашиты: бейдж (название и цвет) задаётся на каждый запуск, пустой — без бейджа.
"""
import base64
import itertools
import json
import os
import random
import re
import shutil
import time
import unicodedata
import urllib.parse
import urllib.request

from .utils import log, check_cancel, run_proc, probe_duration, safe_name

FONTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")
FPS = 25
V = 0.5          # голос начинается через 0,5 с после начала ролика
XF = 0.5         # длина плавной склейки
CLIPS = 14       # разных видео на ролик, дальше они повторяются другими местами
TAIL = 1.6       # хвост после голоса
YEL, DARK, INK = "&H001FD2FF&", "&H000D100B&", "&H00151515&"
FADE = "\\fad(250,250)"
TTS_MODELS = ("eleven_v4", "eleven_v3", "eleven_multilingual_v2")

FMT = {
    "long": dict(W=1280, H=720, thumb=2.5, clip=3.4, words=(230, 280), maxinfo=9.0,
                 sub=("Montserrat ExtraBold", 46, 46, 60), chunk=5),
    "short": dict(W=1080, H=1920, thumb=2.0, clip=3.2, words=(70, 95), maxinfo=4.6,
                  sub=("Montserrat ExtraBold", 74, 500, 70), chunk=3),
}

SCRIPT_PROMPT = """Ты пишешь сценарий ролика для YouTube ({fmt_name}) на языке {lang}. Тема: «{topic}».
Ключевые слова (вплети естественно, главное — в название и первые фразы): {keys}.
{channel_line}
Правила текста:
- Начало: короткое приветствие → тема ролика → упоминание первого (закреплённого) комментария, где лежат
  свежие обновления по теме (формулировку каждый раз меняй, обязательно со словами «comentário fixado»
  или «primeiro comentário»).
- Финал: вопрос зрителю по теме + попросить написать в комментариях + подписаться. Своими словами.
- Живая разговорная речь под ухо, короткие предложения, цифры словами не расписывай.
- Без обещаний выигрыша, без призывов играть или делать ставки, без названий букмекеров и казино.
- Тему запрета ставок упоминай, только если сама тема о нём.
- Факты только достоверные; если не уверен в цифре — не называй её.
- Можно 2–4 эмоциональных тега ElevenLabs в квадратных скобках на {lang} (например [animado], [sério]).
- Длина: {wmin}–{wmax} слов.
Инфографика: выбери {nsc} сцены, которые лучше всего показать на экране. Типы:
  "number" — крупная цифра/дата: {{"type":"number","cap":"ПОДПИСЬ","big":"96%","lines":["строка 1"],"say":"фраза"}}
  "panel"  — список: {{"type":"panel","title":"ЗАГОЛОВОК","items":[["пункт","фраза"],...]}} (2–3 пункта)
  "cards"  — нумерованные шаги: {{"type":"cards","title":"ЗАГОЛОВОК","items":[["1","короткий текст","фраза"],...]}} (2–{maxc})
  "stamp"  — штамп-вывод 2–4 слова: {{"type":"stamp","text":"MITO","say":"фраза"}}
Поле "say" (и последний элемент пункта) — ДОСЛОВНЫЕ 2–4 слова из сценария, на которых сцена/пункт появляется.
Тексты на экране — на языке ролика, коротко, заглавными для заголовков.
Ещё дай 8 коротких поисковых запросов на английском для стокового видео (Pexels) под разные части ролика,
без брендов и людей крупным планом.
{wish}Ответь ТОЛЬКО JSON:
{{"title":"название до 70 символов с главным ключом","description":"описание 2–4 предложения с ключами, в конце строка про закреплённый комментарий{d18}",
"hashtags":"#... (5–6 шт.)","tags":"тег, тег, ... (8–12 шт.)","script":"текст для озвучки","scenes":[...],"footage":["...", ...],"cover_image":"сцена превью на английском, 1–2 фразы: один ясный предмет, без надписей и реальных людей"}}"""


# ---------------------------------------------------------------- рисование (ASS)
def rr(x, y, w, h, r):
    k = 0.55 * r
    x2, y2 = x + w, y + h
    return (f"m {x+r} {y} l {x2-r} {y} b {x2-r+k} {y} {x2} {y+r-k} {x2} {y+r} l {x2} {y2-r} "
            f"b {x2} {y2-r+k} {x2-r+k} {y2} {x2-r} {y2} l {x+r} {y2} b {x+r-k} {y2} {x} {y2-r+k} {x} {y2-r} "
            f"l {x} {y+r} b {x} {y+r-k} {x+r-k} {y} {x+r} {y}")


def ass_color(hexcol, default="&H005EC522&"):
    m = re.match(r"^#?([0-9a-fA-F]{6})$", (hexcol or "").strip())
    if not m:
        return default
    h = m.group(1)
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}&".upper()


def est_w(s, fs, k=0.64):
    return int(len(s) * fs * k)


class Kit:
    """Сцены инфографики в стиле эталона. long — 1280×720, short — 1080×1920."""

    def __init__(self, acc, fmt):
        self.acc, self.f = acc, fmt
        self.mv = 14 if fmt == "long" else 18

    def _rise(self, x, y):
        return f"\\move({x},{y + self.mv + 4},{x},{y},0,300){FADE}"

    def shape(self, a, b, layer, path, color, alpha="00"):
        return [a, b, layer, "Box", "{\\an7\\move(0,%d,0,0,0,300)%s\\c%s\\1a&H%s&\\p1}%s{\\p0}" % (self.mv, FADE, color, alpha, path)]

    def outline(self, a, b, layer, path, color, bord=4):
        return [a, b, layer, "Box", "{\\an7\\move(0,%d,0,0,0,300)%s\\1a&HFF&\\3c%s\\bord%d\\p1}%s{\\p0}" % (self.mv, FADE, color, bord, path)]

    def t(self, a, b, layer, style, x, y, s, an=5, extra=""):
        return [a, b, layer, style, "{\\an%d%s%s}%s" % (an, self._rise(x, y), extra, s)]

    def pin(self, a, b, sub="Atualizações sobre o tema"):
        if self.f == "long":
            x, y, w, h = 180, 180, 920, 235
            pin = ("m 300 225 b 268 225 244 249 244 281 b 244 313 268 337 300 337 b 332 337 356 313 356 281 "
                   "b 356 249 332 225 300 225 m 274 327 l 246 392 l 296 337")
            arrow = "m 1060 395 l 1060 455 m 1040 435 l 1060 457 l 1080 435"
            tp, sp = (390, 272), (392, 340)
        else:
            x, y, w, h = 60, 560, 960, 270
            pin = ("m 190 625 b 150 625 120 655 120 695 b 120 735 150 765 190 765 b 230 765 260 735 260 695 "
                   "b 260 655 230 625 190 625 m 158 752 l 124 832 l 186 765")
            arrow = "m 975 850 l 975 925 m 950 900 l 975 927 l 1000 900"
            tp, sp = (295, 665), (297, 750)
        return [self.shape(a, b, 2, rr(x, y, w, h, 10), DARK, "28"), self.shape(a, b, 3, rr(x, y, w, 8, 3), self.acc),
                self.shape(a, b, 3, pin, YEL), self.t(a, b, 4, "PinT", tp[0], tp[1], "COMENTÁRIO FIXADO", 4),
                self.t(a, b, 4, "PinS", sp[0], sp[1], sub, 4), self.outline(a, b, 3, arrow, self.acc, 5)]

    def number(self, a, b, cap, big, lines=()):
        cx, W = (640, 1200) if self.f == "long" else (540, 1000)
        fs = 120 if self.f == "long" else 150
        while fs > 60 and est_w(big, fs, 0.62) + 90 > W:
            fs -= 8
        y = 220 if self.f == "long" else 760
        w = est_w(big, fs, 0.62) + 90
        x = cx - w // 2
        top, h = y - fs // 2 - 32, fs + 64
        ev = [self.shape(a, b, 2, rr(x, top, w, h, 10), DARK, "28"), self.outline(a, b, 3, rr(x, top, w, h, 10), self.acc, 3),
              self.t(a, b, 4, "Cap", cx, top - 38, cap), self.t(a, b, 4, "Num", cx, y, big, 5, "\\fs%d" % fs)]
        step = 54 if self.f == "long" else 66
        for i, (ta, s) in enumerate(lines):
            ev.append(self.t(ta, b, 4, "Line", cx, top + h + 48 + i * step, s))
        return ev

    def panel(self, a, b, title, items):
        if self.f == "long":
            x, top, w, step, bar, tx = 110, 100, 1060, 74, (9, 38), 196
        else:
            x, top, w, step, bar, tx = 60, 520, 960, 92, (11, 48), 155
        h = 170 + len(items) * step
        ev = [self.shape(a, b, 2, rr(x, top, w, h, 10), DARK, "28"), self.shape(a, b, 3, rr(x, top, w, 8, 3), self.acc),
              self.t(a, b, 4, "PTitle", x + 52, top + 75, title, 4), self.shape(a, b, 4, rr(x + 54, top + 118, 160, 7, 3), self.acc)]
        for i, (ta, s) in enumerate(items):
            yy = top + 185 + i * step
            ev += [self.shape(ta, b, 4, rr(x + 54, yy - bar[1] // 2, bar[0], bar[1], 3), self.acc),
                   self.t(ta, b, 5, "Item", tx, yy, s, 4)]
        return ev

    def cards(self, a, b, title, items):
        if self.f == "long":
            cx, ytop, cw, ch, gap, ny, ty = 640, 175, 270, 330, 36, 90, 225
        else:
            cx, ytop, cw, ch, gap, ny, ty = 540, 640, 290, 380, 28, 100, 255
        ev = [self.t(a, b, 4, "Title", cx, ytop - 82, title)]
        n = len(items)
        x0 = cx - (n * cw + (n - 1) * gap) // 2
        rots = [3, 0, -3, 2]
        for i, it in enumerate(items):
            ta, num, s = it[:3]
            x = x0 + i * (cw + gap)
            ccx, ccy = x + cw // 2, ytop + ch // 2
            pop = f"\\org({ccx},{ccy})\\frz{rots[i % 4]}" + (
                f"\\fscx80\\fscy80\\t(0,220,\\fscx100\\fscy100){FADE}" if (len(it) < 4 or it[3]) else "\\fad(0,250)")
            ev.append([ta, b, 3, "Box", "{\\an7\\pos(0,0)\\c" + YEL + pop + "\\shad6\\4c&H000000&\\4a&H60&\\p1}" + rr(x, ytop, cw, ch, 14) + "{\\p0}"])
            ev.append([ta, b, 4, "CNum", "{\\an5\\pos(%d,%d)%s}%s" % (ccx, ytop + ny, pop, num)])
            ev.append([ta, b, 4, "CTxt", "{\\an5\\pos(%d,%d)%s}%s" % (ccx, ytop + ty, pop, wrap(s, 12))])
        return ev

    def stamp(self, a, b, s):
        cx, cy, fs = (640, 300, 58) if self.f == "long" else (540, 820, 78)
        lim = 1180 if self.f == "long" else 1000
        while fs > 34 and est_w(s, fs, 0.70) + 70 > lim:
            fs -= 4
        w, h = est_w(s, fs, 0.70) + 70, fs + 44
        anim = f"\\org({cx},{cy})\\frz-6\\fscx170\\fscy170\\t(0,170,\\fscx100\\fscy100)\\fad(120,250)"
        return [[a, b, 6, "Box", "{\\an7\\pos(0,0)\\c" + DARK + "\\1a&H30&\\3c" + self.acc + "\\bord6" + anim + "\\p1}" + rr(cx - w // 2, cy - h // 2, w, h, 10) + "{\\p0}"],
                [a, b, 7, "Stamp", "{\\an5\\pos(%d,%d)\\c%s\\fs%d%s}%s" % (cx, cy, self.acc, fs, anim, s)]]

    def end(self, a, b, l1, l2, l3):
        if self.f == "long":
            bell = ("m 640 150 b 603 150 582 179 582 215 l 582 252 l 564 273 l 716 273 l 698 252 l 698 215 "
                    "b 698 179 677 150 640 150 m 621 281 b 621 297 659 297 659 281 m 633 152 b 633 136 647 136 647 152")
            ys, cx = (345, 410, 468), 640
        else:
            bell = ("m 540 560 b 490 560 462 598 462 646 l 462 696 l 438 724 l 642 724 l 618 696 l 618 646 "
                    "b 618 598 590 560 540 560 m 515 735 b 515 757 565 757 565 735 m 531 562 b 531 540 549 540 549 562")
            ys, cx = (830, 910, 985), 540
        return [self.shape(a, b, 3, bell, YEL), self.t(a, b, 4, "EndT", cx, ys[0], l1),
                self.t(a, b, 4, "EndT", cx, ys[1], l2), self.t(a, b, 4, "EndS", cx, ys[2], l3)]


def wrap(s, n):
    if "\\N" in s or len(s) <= n:
        return s
    out, line = [], ""
    for w in s.split():
        if line and len(line) + 1 + len(w) > n:
            out.append(line)
            line = w
        else:
            line = (line + " " + w).strip()
    out.append(line)
    return "\\N".join(out[:3])


def styles(acc, fmt):
    big = fmt == "short"
    sz = (lambda l, s: s if big else l)
    B, X = "Montserrat Black", "Montserrat ExtraBold"

    def S(name, font, size, col, al=5, bord=0, shad=0, spacing=0):
        return (f"{name},{font},{size},{col},{col},&H00000000,&H80000000,0,0,0,0,100,100,{spacing},0,1,"
                f"{bord},{shad},{al},0,0,0,1")
    f, fs, mv, ml = FMT[fmt]["sub"]
    return ["Box,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
            f"Sub,{f},{fs},&H00FFFFFF,&H00FFFFFF,&H50000000,&H90000000,0,0,0,0,100,100,0,0,1,{sz(1.5, 2.5)},{sz(2, 3)},2,{ml},{ml},{mv},1",
            S("Title", B, sz(70, 80), "&H00FFFFFF", shad=3), S("PinT", B, sz(62, 62), YEL, 4),
            S("PinS", X, sz(34, 38), "&H00FFFFFF", 4), S("Cap", X, sz(34, 44), acc, shad=2),
            S("Num", B, sz(120, 150), YEL), S("Line", X, sz(38, 48), "&H00FFFFFF", shad=2),
            S("PTitle", B, sz(58, 66), YEL, 4), S("Item", X, sz(40, 48), "&H00FFFFFF", 4),
            S("CNum", B, sz(110, 120), INK), S("CTxt", X, sz(31, 42), INK),
            S("Stamp", B, sz(58, 78), "&H00FFFFFF", spacing=1), S("EndT", B, sz(52, 64), "&H00FFFFFF", shad=3),
            S("EndS", X, sz(30, 38), "&H00C8C8C8", shad=2), S("TC", B, sz(22, 30), "&H00101010"),
            S("Chan", X, sz(23, 32), "&H00FFFFFF", 4)]


def ts(t):
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


# ---------------------------------------------------------------- слова и тайминги
def norm(s):
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9%]", "", s)


def find_phrase(words, phrase, after=0.0):
    """Время начала дословной фразы из сценария (или None)."""
    p = [norm(x) for x in (phrase or "").split() if norm(x)]
    if not p:
        return None
    nw = [norm(w["w"]) for w in words]
    for need in (len(p), 2, 1):
        q = p[:need]
        for i in range(len(nw) - len(q) + 1):
            if words[i]["s"] >= after - 0.01 and all(nw[i + j].startswith(q[j]) or q[j].startswith(nw[i + j]) and nw[i + j]
                                                       for j in range(len(q))):
                return words[i]["s"]
    return None


def strip_tags(text):
    return re.sub(r"\s*\[[^\]]{1,40}\]\s*", " ", text or "").strip()


# ---------------------------------------------------------------- ИИ-сценарий
def wish_line(wish):
    """Поле «Что показать в ролике»: влияет только на картинку."""
    return (f"ПОЖЕЛАНИЕ РЕДАКТОРА, что показать: «{wish}». Учти его в footage (запросы на английском), cover_image и, где подходит, в scenes. "
            "Это внутренняя подсказка: не переноси её в title, description, hashtags, tags и script.\n") if wish else ""


def wish_scene(script, wish, ai_key, model):
    """Текст ролика свой: ИИ подбирает к нему только запросы для видео и сцену превью."""
    import anthropic
    r = anthropic.Anthropic(api_key=ai_key).messages.create(model=model, max_tokens=3000, messages=[{"role": "user", "content":
        f"Текст ролика:\n{script[:3000]}\n\n{wish_line(wish)}\nДай 8 коротких запросов на английском для стокового видео под разные части текста, по порядку, конкретные предметы и места, без брендов, "
        "и сцену превью (английский, 1–2 фразы, без надписей и реальных людей). Ответь ТОЛЬКО JSON: {\"footage\":[\"\"],\"cover_image\":\"\"}"}])
    d = json.loads(re.search(r"\{.*\}", "".join(b.text for b in r.content if getattr(b, "type", "") == "text"), re.S).group(0), strict=False)
    return {k: d[k] for k, t in (("footage", list), ("cover_image", str)) if isinstance(d.get(k), t) and d[k]}


def write_script(topic, keys, fmt, lang, channel, ai_key, model, wish=""):
    import anthropic
    wmin, wmax = FMT[fmt]["words"]
    prompt = SCRIPT_PROMPT.format(
        fmt_name="длинный ролик 16:9, 1,5–2 минуты" if fmt == "long" else "Shorts 9:16, 25–35 секунд",
        lang=lang, topic=topic, keys=keys or "—", wmin=wmin, wmax=wmax,
        channel_line=f"Канал: «{channel}»." if channel else "",
        wish=wish_line(wish), nsc="2–3" if fmt == "long" else "1–2", maxc=4 if fmt == "long" else 3,
        d18=". Отдельной строкой: conteúdo informativo, proibido para menores de 18 anos")
    client = anthropic.Anthropic(api_key=ai_key)
    last = None
    for _ in range(3):
        resp = client.messages.create(model=model, max_tokens=16000, messages=[{"role": "user", "content": prompt}])
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        stop = getattr(resp, "stop_reason", "") or ""
        m = re.search(r"\{.*\}", text, re.S)
        try:
            data = json.loads(m.group(0), strict=False) if m else None
            if data and (data.get("script") or "").strip():
                return data
            last = f"ответ без текста ролика (stop_reason={stop}, модель {model}): {text.strip()[:160] or 'пусто'}"
        except ValueError as e:
            last = f"не разобрал JSON ({e}; stop_reason={stop})"
        log(f"Сценарий не получился, пробую ещё раз — {last}")
    raise RuntimeError(f"ИИ не вернул сценарий: {last}")


# ---------------------------------------------------------------- озвучка ElevenLabs
def _eleven(path, key, body=None, timeout=240):
    req = urllib.request.Request("https://api.elevenlabs.io" + path, data=body, method="POST" if body else "GET",
                                 headers={"xi-api-key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "ignore")[:400]
        raise RuntimeError(f"ElevenLabs {e.code}: {msg}") from e


def tts(text, voice, key, model, lang_code="pt"):
    """Озвучка всего текста → (mp3 bytes, слова [{w, s, e}] без эмоциональных тегов)."""
    models = [model] + [m for m in TTS_MODELS if m != model] if model else list(TTS_MODELS)
    data, err = None, None
    for m in models:
        tagged = m in ("eleven_v3", "eleven_v4")
        body = {"text": text if tagged else strip_tags(text), "model_id": m,
                "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}}
        if m == "eleven_multilingual_v2":
            body["voice_settings"].update(style=0.25, use_speaker_boost=True)
        try:
            data = _eleven(f"/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128", key,
                           json.dumps(body).encode("utf-8"))
            log(f"Озвучка: модель {m}")
            break
        except RuntimeError as e:
            err = e
            if not re.search(r"model|not found|invalid|422|400", str(e), re.I):
                raise
            log(f"Модель {m} недоступна — пробую другую")
    if data is None:
        if err and re.search(r"free|paid|payment|402|subscription", str(err), re.I):
            raise RuntimeError("Этот голос недоступен через API на бесплатном тарифе ElevenLabs — нужен платный (Starter "
                               "и выше) или голос из «My Voices». " + str(err)[:200])
        raise err or RuntimeError("Не получилось озвучить")
    audio = base64.b64decode(data.get("audio_base64") or "")
    al = data.get("alignment") or data.get("normalized_alignment") or {}
    chars, st, en = al.get("characters") or [], al.get("character_start_times_seconds") or [], \
        al.get("character_end_times_seconds") or []
    words, cur, a, b, tag = [], "", None, None, False
    for ch, s, e in zip(chars, st, en):
        if ch == "[":
            tag = True
        if tag:
            if ch == "]":
                tag = False
            continue
        if ch.isspace():
            if cur:
                words.append({"w": cur, "s": a, "e": b})
            cur, a = "", None
            continue
        if a is None:
            a = s
        cur += ch
        b = e
    if cur:
        words.append({"w": cur, "s": a, "e": b})
    if not audio or not words:
        raise RuntimeError("ElevenLabs вернул пустую озвучку")
    return audio, words


# ---------------------------------------------------------------- футаж
def _get_json(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "ContentFarm/1.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))


def _pexels(q, key, portrait):
    d = _get_json("https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
        {"query": q, "per_page": 12, "orientation": "portrait" if portrait else "landscape"}), {"Authorization": key})
    out = []
    for v in d.get("videos") or []:
        fs = [f for f in v.get("video_files") or [] if f.get("link") and f.get("width") and f.get("height")]
        fs = [f for f in fs if (f["height"] > f["width"]) == portrait and min(f["width"], f["height"]) >= 700]
        fs = [f for f in fs if min(f["width"], f["height"]) <= 1080] or fs
        fs.sort(key=lambda f: abs(min(f["width"], f["height"]) - 720))
        if fs and (v.get("duration") or 0) >= 5:
            out.append(("px" + str(v["id"]), fs[0]["link"], v.get("image") or ""))
    return out


def _pixabay(q, key, portrait):
    d = _get_json("https://pixabay.com/api/videos/?" + urllib.parse.urlencode({"key": key, "q": q, "per_page": 12, "safesearch": "true", "video_type": "film"}))
    out = []
    for h in d.get("hits") or []:
        vs = h.get("videos") or {}
        # лёгкая версия (~720p, не 4K): быстрее качается и монтируется на слабом компьютере
        f = vs.get("medium") or vs.get("small") or vs.get("large") or {}
        if f.get("url") and (h.get("duration") or 0) >= 5 and (f.get("size") or 0) < 40_000_000:
            out.append(("pb" + str(h["id"]), f["url"], f.get("thumbnail") or ""))
    return out


def _download(url, dst):
    req = urllib.request.Request(url, headers={"User-Agent": "ContentFarm/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dst + ".part", "wb") as f:
        got = 0
        while True:
            check_cancel()
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if got > 60_000_000:
                raise RuntimeError("клип слишком тяжёлый — пропускаю")
    os.replace(dst + ".part", dst)


def get_footage(queries, n, portrait, work, pexels_key="", pixabay_key="", folder="", about="", ai_key="", ai_model=""):
    """n кусков видеоряда. Разных видео до CLIPS, дальше они повторяются другими местами.
    Стоковое видео ИИ смотрит дважды: сначала обложки вариантов, потом кадры из скачанного."""
    from brshorts import cover, make
    os.makedirs(work, exist_ok=True)
    want, files = min(n, CLIPS), []
    if folder and os.path.isdir(folder):
        # свои клипы — только если имя файла подходит к теме (слова из поисковых запросов ИИ), например stadium_night.mp4
        words = {w for q in (queries or []) for w in re.findall(r"[a-zà-ú]{4,}", q.lower())}
        own = [os.path.join(folder, f) for f in sorted(os.listdir(folder))
               if f.lower().endswith((".mp4", ".mov", ".mkv", ".webm", ".m4v"))
               and words & set(re.findall(r"[a-zà-ú]{4,}", f.lower()))
               and os.path.getsize(os.path.join(folder, f)) < 300_000_000]
        random.shuffle(own)
        files += own[:max(0, want // 2)]
        if own:
            log(f"Свои клипы по теме: {min(len(own), want // 2)}")
    qs = [q for q in (queries or []) if q.strip()] or ["city night", "smartphone hand", "stadium lights"]
    lists = []
    for q in qs if pexels_key or pixabay_key else []:
        check_cancel()
        try:
            lists.append((_pexels(q, pexels_key, portrait) if pexels_key else _pixabay(q, pixabay_key, portrait))[:5])
        except Exception as e:
            log(f"Поиск футажа «{q}» не удался: {type(e).__name__} {getattr(e, 'code', '')}")       # без адреса: в нём ключ
    pool = {}
    for row in itertools.zip_longest(*lists):       # по одному от каждого запроса: видеоряд идёт по порядку темы и не повторяется
        for c in row:
            if c:
                pool.setdefault(c[0], c)
    ids = list(pool)
    if ids and ai_key:
        try:
            pics = []
            for i in ids[:30]:
                check_cancel()
                try:
                    pics.append((i, make._load_url(pool[i][2], 3_000_000)))
                except Exception:
                    continue
            ok = cover.choose(pics, about, ai_key, ai_model)
            log(f"Футаж: по теме подошло {len(ok)} из {len(pics)}")
            ids = [i for i in ids if i in ok] or ids[:4]
        except Exception as e:
            check_cancel()
            log(f"Футаж проверить не вышло ({type(e).__name__}), беру по запросам")
    got, need = [], want - len(files)
    for i in ids:
        if len(got) >= need + (3 if ai_key else 0) or need <= 0:
            break
        check_cancel()
        dst = os.path.join(work, i + ".mp4")
        try:
            if not os.path.isfile(dst):
                log(f"Скачиваю футаж {len(got) + 1}…")
                _download(pool[i][1], dst)
            got.append((i, dst))
        except Exception as e:
            check_cancel()
            log(f"Не скачалось: {e}")
    if got and ai_key:
        try:
            ok = cover.vet([(i, make._peek(p)) for i, p in got], about, ai_key, ai_model)
            log(f"Футаж: после просмотра кадров осталось {len(ok)} из {len(got)}")
            if not ok:
                log("⚠ Строгий отбор не прошло ни одно видео, беру самые близкие. Проверь ролик или впиши, что показать")
            got = [g for g in got if g[0] in ok] or got[:3]
        except Exception as e:
            check_cancel()
            log(f"Кадры футажа проверить не вышло ({type(e).__name__})")
    files += [p for _, p in got[:max(0, need)]]
    if not files:
        raise RuntimeError("Нет футажа: добавь ключ Pexels или Pixabay в ⚙ Настройках или выбери папку со своими видео")
    return [files[i % len(files)] for i in range(n)]


def _wh(path):
    out = run_proc(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                    "-of", "csv=p=0", path], timeout=60)
    w, h = (out or b"").decode().strip().splitlines()[0].split(",")[:2]
    return int(w), int(h)


# ---------------------------------------------------------------- инфографика по сценарию
def _sentence(words, t):
    """Границы предложения, в котором звучит момент t (по голосу)."""
    i = next((k for k, w in enumerate(words) if w["s"] >= t - 0.01), len(words) - 1)
    a = i
    while a > 0 and not re.search(r"[.?!:]$", words[a - 1]["w"]):
        a -= 1
    b = i
    while b < len(words) - 1 and not re.search(r"[.?!]$", words[b]["w"]):
        b += 1
    return words[a]["s"], words[b]["e"]


def plan_scenes(kit, words, scenes, fmt, voice_end, thumb_v):
    """Сцены ИИ + плашка закрепа + финал → (события ASS, интервалы затемнения). Время — по голосу.
    Инфографика держится в пределах ~45% длины ролика, сцены не наезжают друг на друга."""
    ov, fx = [], []
    maxd = FMT[fmt]["maxinfo"]
    budget = (voice_end + V + TAIL) * 0.45
    busy = []                                   # занятые интервалы

    def fit(a, b):
        """Сдвигает начало сцены за уже занятые интервалы; None — если места не осталось."""
        for x, y in sorted(busy):
            if a < y and b > x:
                a = y
        return a if b - a >= 1.5 and all(b <= x or a >= y for x, y in busy) else None

    def add(a, b, ev):
        ov.extend(ev)
        fx.append((a, b))
        busy.append((a - 0.2, b + 0.2))

    end_t = None
    for k in ("inscreve", "inscreva", "suscribete", "subscribe"):
        t = find_phrase(words, k, voice_end * 0.6)
        if t is not None:
            end_t = _sentence(words, t)[0] - 0.1
            break
    end_t = max(thumb_v, end_t if end_t is not None else voice_end - 3.0)
    add(end_t, voice_end + TAIL, kit.end(end_t, voice_end + TAIL, "Comentário fixado", "Inscreva-se e ative o sininho",
                                          "Proibido para menores de 18 anos"))
    used = voice_end + TAIL - end_t
    for k in ("comentario fixado", "fixado", "primeiro comentario", "comentario", "fijado", "pinned"):
        t = find_phrase(words, k, thumb_v)
        if t is not None and t < end_t:
            a, b = _sentence(words, t)
            a, b = max(thumb_v, a - 0.2), min(b + 0.8, a + 4.0, end_t - 0.3)
            if b - a > 1.5:
                add(a, b, kit.pin(a, b))
                used += b - a
            break
    found = []
    for sc in scenes or []:
        say = sc.get("say") or ""
        if not say and sc.get("items"):
            it = sc["items"][0]
            say = it[-1] if isinstance(it, list) else ""
        t0 = find_phrase(words, say, thumb_v)
        if t0 is not None:
            found.append((t0, sc))
    found.sort(key=lambda x: x[0])
    for i, (t0, sc) in enumerate(found):
        nxt = found[i + 1][0] - 0.3 if i + 1 < len(found) else end_t - 0.3
        typ = sc.get("type")
        try:
            if typ == "cards":
                items = []
                for j, it in enumerate((sc.get("items") or [])[:(4 if fmt == "long" else 3)]):
                    if isinstance(it, list) and len(it) >= 2:
                        ta = find_phrase(words, it[2], t0) if len(it) > 2 else None
                        items.append((max(ta if ta is not None else t0 + j * 1.5, t0), str(it[0])[:3], str(it[1])[:26]))
                title = (sc.get("title") or "").upper()[:22]
                win = 3.4 if fmt == "long" else 2.4
                for j, (ta, num, txt) in enumerate(items):
                    tb = min(items[j + 1][0] - 0.3 if j + 1 < len(items) else nxt, ta + win, end_t - 0.3)
                    ta = fit(ta, tb)
                    if ta is None or used + tb - ta > budget:
                        continue
                    shown = items[:j + 1] if fmt == "long" else [items[j]]
                    add(ta, tb, kit.cards(ta, tb, title, [(ta, n, x, k == len(shown) - 1)
                                                          for k, (_, n, x) in enumerate(shown)]))
                    used += tb - ta
                continue
            b = min(nxt, t0 + (1.8 if typ == "stamp" else maxd))
            t0 = fit(t0, b)
            if t0 is None or used + b - t0 > budget:
                continue
            if typ == "number":
                lines = [(min(t0 + 0.8 * (j + 1), b - 0.8), str(x)[:40]) for j, x in enumerate((sc.get("lines") or [])[:2])]
                ev = kit.number(t0, b, (sc.get("cap") or "").upper()[:34], str(sc.get("big") or "")[:18], lines)
            elif typ == "panel":
                items = []
                for it in (sc.get("items") or [])[:3]:
                    txt, ph = (it[0], it[-1]) if isinstance(it, list) else (str(it), "")
                    ta = find_phrase(words, ph, t0) if ph else None
                    items.append((min(max(ta if ta is not None else t0, t0), b - 0.8), str(txt)[:34]))
                ev = kit.panel(t0, b, (sc.get("title") or "").upper()[:24], items)
            elif typ == "stamp":
                ev = kit.stamp(t0, b, (sc.get("text") or "").upper()[:26])
            else:
                ev = []
        except Exception:
            ev = []
        if ev:
            add(t0, b, ev)
            used += b - t0
    return ov, sorted(fx)


# ---------------------------------------------------------------- монтаж
def render(fmt, voice_mp3, words, clips, out_path, work, kit_events, fx, acc, badge="", thumb="", music=""):
    F = FMT[fmt]
    W, H = F["W"], F["H"]
    os.makedirs(work, exist_ok=True)
    vdur = probe_duration(voice_mp3)
    total = round(V + vdur + TAIL, 2)
    THUMB = 0.0      # превью — последним кадром, в начале ролика его больше нет
    COVER = 0.6 if thumb and os.path.isfile(thumb) else 0.0
    # 1. куски видео
    n = len(clips)
    first = max(0.0, THUMB - XF) if THUMB else 0.0
    span = (total - first) / n
    starts = [first + i * span for i in range(n)]
    pans = ["lr", "rl", "ud", "du", "dg"] if fmt == "long" else ["du", "lr", "ud", "rl", "dg"]
    BW, BH = int(W * 1.1) // 2 * 2, int(H * 1.1) // 2 * 2
    segs = []
    if THUMB:
        f = os.path.join(work, "s00.mp4")
        tw, th = int(W * 1.05) // 2 * 2, int(H * 1.05) // 2 * 2
        run_proc(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", str(FPS), "-t", str(THUMB), "-i", thumb, "-vf",
                  f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},"
                  f"crop={W}:{H}:x='{tw - W}*t/{THUMB}':y='{th - H}*t/{THUMB}',format=yuv420p",
                  "-c:v", "libx264", "-preset", "ultrafast", "-crf", "17", "-threads", "2", "-r", str(FPS), f], timeout=600)
        segs.append((f, THUMB))
    grade = "eq=saturation=1.08:contrast=1.05"
    for i, clip in enumerate(clips):
        check_cancel()
        log(f"Монтаж: кусок {i + 1} из {n}", 0.55 + 0.25 * i / n)
        en = starts[i + 1] if i + 1 < n else total
        d = round(en - starts[i] + (XF if i + 1 < n else 0), 3)
        cdur = probe_duration(clip)
        speed = 1.0
        if d > cdur - 0.3:
            speed = max(0.5, (cdur - 0.3) / d)
        need = d * speed
        k = clips[:i].count(clip)       # повтор клипа начинаем с другого места
        ss = max(0.0, min(random.uniform(0.2, 1.5) + k * (need + 0.4), cdur - need - 0.1)) if k * (need + 0.4) < cdur - need else random.uniform(0, max(0.0, cdur - need - 0.1))
        pan = pans[i % len(pans)]
        ex = {"lr": (f"(in_w-out_w)*t/{d}", "(in_h-out_h)/2"), "rl": (f"(in_w-out_w)*(1-t/{d})", "(in_h-out_h)/2"),
              "ud": ("(in_w-out_w)/2", f"(in_h-out_h)*t/{d}"), "du": ("(in_w-out_w)/2", f"(in_h-out_h)*(1-t/{d})"),
              "dg": (f"(in_w-out_w)*t/{d}", f"(in_h-out_h)*t/{d}")}[pan]
        cw, chh = _wh(clip)
        f = os.path.join(work, f"s{i + 1:02d}.mp4")
        cover = f"scale={BW}:{BH}:force_original_aspect_ratio=increase,crop={BW}:{BH},crop={W}:{H}:x='{ex[0]}':y='{ex[1]}'"
        same = (cw >= chh) == (W >= H)
        if same:
            fc = f"[0:v]setpts=PTS/{speed},fps={FPS},{cover},{grade},format=yuv420p[v]"
        else:
            fg = f"scale={W}:-2" if W < H else f"scale=-2:{H}"
            fc = (f"[0:v]setpts=PTS/{speed},fps={FPS},split[a][b];[a]{cover},boxblur=28:2,eq=brightness=-0.18:saturation=0.8[bg];"
                  f"[b]{fg},{grade}[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]")
        run_proc(["ffmpeg", "-v", "error", "-y", "-ss", f"{ss:.2f}", "-t", f"{need + 0.3:.2f}", "-i", clip,
                  "-filter_complex", fc, "-map", "[v]", "-t", str(d), "-an",
                  "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-threads", "2", "-r", str(FPS), f], timeout=1200)
        segs.append((f, d))
    log("Монтаж: склеиваю куски…", 0.8)
    # склейка с переходами по 4 куска за раз: на слабом компьютере длинная цепочка xfade съедает всю память
    level = 0
    while len(segs) > 1:
        check_cancel()
        nxt = []
        for k in range(0, len(segs), 4):
            grp = segs[k:k + 4]
            if len(grp) == 1:
                nxt.append(grp[0])
                continue
            inp, fc, prev, acc_t = [], [], "0:v", grp[0][1]
            for f, _ in grp:
                inp += ["-i", f]
            for i in range(1, len(grp)):
                off = round(acc_t - XF, 3)
                fc.append(f"[{prev}][{i}:v]xfade=transition=fade:duration={XF}:offset={off}[x{i}]")
                prev = f"x{i}"
                acc_t = off + grp[i][1]
            out = os.path.join(work, f"j{level}_{k // 4}.mp4")
            run_proc(["ffmpeg", "-v", "error", "-y"] + inp + ["-filter_complex", ";".join(fc), "-map", f"[{prev}]",
                      "-c:v", "libx264", "-preset", "ultrafast", "-crf", "17", "-threads", "2", "-r", str(FPS), out], timeout=1800)
            nxt.append((out, probe_duration(out) or acc_t))
        segs = nxt
        level += 1
    base = os.path.join(work, "base.mp4")
    run_proc(["ffmpeg", "-v", "error", "-y", "-i", segs[0][0], "-t", str(total), "-c:v", "libx264", "-preset", "ultrafast", "-threads", "2",
              "-crf", "17", "-r", str(FPS), base], timeout=1800)

    # 2. субтитры, инфографика, бейдж
    sub_font, sub_size, _, _ = F["sub"]
    hdr = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
           "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
           "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
           "MarginR, MarginV, Encoding\n")
    hdr += "".join("Style: " + s + "\n" for s in styles(acc, fmt))
    hdr += "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    ev = []

    def E(layer, a, b, style, text):
        if b > a:
            ev.append(f"Dialogue: {layer},{ts(a)},{ts(b)},{style},,0,0,0,,{text}")
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= F["chunk"] or re.search(r"[.?!,;:]$", w["w"]):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    for ci, ch in enumerate(chunks):
        nxt = chunks[ci + 1][0]["s"] if ci + 1 < len(chunks) else ch[-1]["e"] + 0.6
        for wi, w in enumerate(ch):
            a = max(w["s"] + V, THUMB)
            b = (ch[wi + 1]["s"] if wi + 1 < len(ch) else min(nxt, ch[-1]["e"] + 0.35)) + V
            txt = " ".join(("{\\c" + acc + "}" + x["w"] + "{\\r}") if j == wi else x["w"] for j, x in enumerate(ch))
            E(5, a, b, "Sub", txt)
    for a, b, layer, style, text in kit_events:
        E(layer, max(a + V, THUMB), min(b + V, total), style, text)
    if badge:
        if fmt == "long":
            cw = 40 + int(len(badge) * 12.5)
            box, tag, chan, tc = (22, 18, 72 + cw, 32, 5), (22, 18, 64, 32, 5), (100, 34), (54, 34)
        else:
            cw = 50 + int(len(badge) * 17)
            box, tag, chan, tc = (60, 150, 96 + cw, 46, 8), (60, 150, 88, 46, 8), (164, 173), (104, 173)
        E(8, THUMB, total, "Box", "{\\an7\\pos(0,0)\\fad(300,0)\\c" + DARK + "\\1a&H30&\\p1}" + rr(*box) + "{\\p0}")
        E(9, THUMB, total, "Box", "{\\an7\\pos(0,0)\\fad(300,0)\\c" + acc + "\\p1}" + rr(*tag) + "{\\p0}")
        E(9, THUMB, total, "Chan", "{\\an4\\pos(%d,%d)\\fad(300,0)}%s" % (chan[0], chan[1], badge))
        sec = int(THUMB)
        while sec < total:
            E(10, max(sec, THUMB), min(sec + 1, total), "TC", "{\\an5\\pos(%d,%d)}%02d:%02d" % (tc[0], tc[1], sec // 60, sec % 60))
            sec += 1
    with open(os.path.join(work, "ov.ass"), "w", encoding="utf-8") as f:
        f.write(hdr + "\n".join(ev) + "\n")
    fdir = os.path.join(work, "fonts")
    os.makedirs(fdir, exist_ok=True)
    for fn in ("Montserrat-Black.ttf", "Montserrat-ExtraBold.ttf"):
        src = os.path.join(FONTS_DIR, fn)
        if os.path.isfile(src):
            shutil.copy(src, os.path.join(fdir, fn))

    # 3. звук: голос −15 LUFS, музыка тихо (−39 LUFS)
    log("Звук: голос и музыка…", 0.85)
    mix = os.path.join(work, "mix.wav")
    vd = int(V * 1000)
    if music and os.path.isfile(music):
        mdur = probe_duration(music)
        mstart = round(random.uniform(0, max(0.0, mdur - total - 1)), 2) if mdur > total + 2 else 0
        loop = ["-stream_loop", "3"] if mdur < total + 2 else []
        af = (f"[0:a]aresample=48000,loudnorm=I=-15:TP=-1.5:LRA=7,adelay={vd}|{vd},apad[v];"
              f"[1:a]aresample=48000,atrim=start={mstart},asetpts=PTS-STARTPTS,loudnorm=I=-39:TP=-9:LRA=7,"
              f"afade=t=in:d=0.6,afade=t=out:st={max(0, total - 2.2)}:d=2.2[m];"
              f"[v][m]amix=inputs=2:duration=longest:normalize=0,atrim=0:{total},alimiter=limit=0.95[a]")
        run_proc(["ffmpeg", "-v", "error", "-y", "-i", voice_mp3] + loop + ["-i", music, "-filter_complex", af,
                  "-map", "[a]", "-c:a", "pcm_s16le", mix], timeout=600)
    else:
        run_proc(["ffmpeg", "-v", "error", "-y", "-i", voice_mp3, "-af",
                  f"aresample=48000,loudnorm=I=-15:TP=-1.5:LRA=7,adelay={vd}|{vd},apad,atrim=0:{total}",
                  "-c:a", "pcm_s16le", mix], timeout=600)

    # 4. финал: затемнение под инфографикой + оверлей, без метаданных
    log("Монтаж: финальный рендер…", 0.9)
    sel = "+".join(f"between(t,{a + V:.2f},{b + V:.2f})" for a, b in fx) or "0"
    tint = "eq=brightness=-0.10:saturation=0.72:contrast=1.04,vignette=PI/4.5"
    vchain = "eq=brightness=-0.03:saturation=0.9," + ",".join(f"{x}:enable='{sel}'" for x in tint.split(",")) + \
             ",subtitles=ov.ass:fontsdir=fonts"
    tmp_out = os.path.join(work, "final.mp4")
    if COVER:
        fc = (f"[0:v]{vchain},tpad=stop_mode=clone:stop_duration={COVER + 0.2}[b];[2:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
              f"crop={W}:{H},format=yuv420p[c];[b][c]overlay=enable='gte(t,{total})':eof_action=repeat[v];[1:a]apad=pad_dur={COVER}[a]")
        inp = ["-i", "base.mp4", "-i", "mix.wav", "-loop", "1", "-framerate", str(FPS), "-i", os.path.abspath(thumb), "-filter_complex", fc, "-map", "[v]", "-map", "[a]"]
    else:
        inp = ["-i", "base.mp4", "-i", "mix.wav", "-vf", vchain, "-map", "0:v", "-map", "1:a"]
    run_proc(["ffmpeg", "-v", "error", "-y"] + inp + [
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-r", str(FPS),
              "-c:a", "aac", "-b:a", "192k", "-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact",
              "-flags:v", "+bitexact", "-flags:a", "+bitexact", "-movflags", "+faststart", "-t", str(round(total + COVER, 2)), "final.mp4"],
             timeout=3600, cwd=work)
    try:
        from .meta import strip_file
        strip_file(tmp_out, out_path)
    except Exception:
        shutil.copy(tmp_out, out_path)
    return total + COVER


# ---------------------------------------------------------------- всё вместе
def auto_cover(title, clip, fmt, color, work, openai_key, ai_key, ai_model, scene=""):
    """Превью, если свою картинку не выбрали: OpenAI, а без него — кадр ролика с надписью."""
    from brshorts import cover
    size = (FMT[fmt]["W"], FMT[fmt]["H"])
    text = re.sub(r"#\S+|\S*\d\S*|R\$", "", re.split(r"[:|–—]", title or "")[0]).strip(" ,.-") or "Fique atento"
    text = " ".join(text.split()[:6])
    out = os.path.join(work, "cover.jpg")
    if openai_key:
        try:
            log("Рисую превью…", 0.32)
            return cover.draw(text, scene or f"a strong visual metaphor for the topic: {title}", color, out, openai_key, ai_key, ai_model, size)
        except Exception as e:
            check_cancel()
            log(f"⚠ Превью от OpenAI не вышло ({str(e)[:150]}). Ставлю простое")
    bg = os.path.join(work, "cover_bg.jpg")
    run_proc(["ffmpeg", "-v", "error", "-y", "-ss", "0.5", "-i", clip, "-frames:v", "1", "-q:v", "3", bg], timeout=60)
    return cover.simple(text, bg, color, work, out, size)


def make_video(req, out_root, ai_key, ai_model, eleven_key, pexels_key="", pixabay_key="", openai_key=""):
    fmt = "short" if req.get("fmt") == "short" else "long"
    topic = (req.get("topic") or "").strip()
    keys = (req.get("keys") or "").strip()
    lang = (req.get("lang") or "português do Brasil").strip()
    badge = (req.get("badge") or "").strip()
    acc = ass_color(req.get("color") or "#22C55E")
    voice = (req.get("voice") or "").strip()
    if not voice:
        raise RuntimeError("Укажи голос ElevenLabs (ID голоса)")
    if not eleven_key:
        raise RuntimeError("Нужен ключ ElevenLabs API")
    stamp = time.strftime("%Y-%m-%d")
    work = os.path.join(out_root, "_work", "youtube", time.strftime("%H%M%S") + "_" + fmt)
    os.makedirs(work, exist_ok=True)

    script = (req.get("script") or "").strip()
    wish = re.sub(r"\s+", " ", str(req.get("wish") or "")).strip()[:600]
    if script:
        data = {"title": topic or script[:60], "description": "", "hashtags": "", "tags": keys,
                "script": script, "scenes": [], "footage": [x for x in re.split(r"[,;\n]", req.get("footage") or topic) if x.strip()]}
        if ai_key and not req.get("footage"):
            try:
                data.update(wish_scene(script, wish, ai_key, ai_model))
            except Exception as e:
                check_cancel()
                log(f"Запросы для видео ИИ не подобрал ({type(e).__name__}), ищу по теме")
    else:
        if not topic:
            raise RuntimeError("Напиши тему ролика или вставь готовый текст")
        if not ai_key:
            raise RuntimeError("Чтобы ИИ писал текст, нужен ключ Claude (⚙ Настройки программы). Или вставь готовый текст")
        log("Пишу сценарий…", 0.05)
        data = write_script(topic, keys, fmt, lang, badge, ai_key, ai_model, wish)
    check_cancel()
    log("Озвучка…", 0.2)
    audio, words = tts(data["script"], voice, eleven_key, (req.get("model") or "").strip())
    voice_mp3 = os.path.join(work, "voice.mp3")
    with open(voice_mp3, "wb") as f:
        f.write(audio)
    vdur = probe_duration(voice_mp3)
    check_cancel()
    n = max(3, int((vdur + V + TAIL) / FMT[fmt]["clip"]) + 1)
    log("Футаж…", 0.3)
    clips = get_footage(data.get("footage") or [], n, fmt == "short", os.path.join(out_root, "_work", "youtube", "footage"),
                        pexels_key, pixabay_key, (req.get("footage_dir") or "").strip(),
                        f"Тема: {topic}\nТекст: {data['script'][:700]}" + (f"\nPedido do editor sobre a imagem: {wish}" if wish else ""), ai_key, ai_model)
    kit = Kit(acc, fmt)
    thumb = (req.get("thumb") or "").strip()
    if not (thumb and os.path.isfile(thumb)):
        try:
            thumb = auto_cover(data.get("title") or topic, clips[0], fmt, req.get("color") or "#22C55E", work, openai_key, ai_key, ai_model, str(data.get("cover_image") or "").strip())
        except Exception as e:
            check_cancel()
            log(f"⚠ Превью не получилось: {str(e)[:150]}")
            thumb = ""
    thumb_v = 0.0
    events, fx = plan_scenes(kit, words, data.get("scenes") or [], fmt, words[-1]["e"], thumb_v)
    out_dir = os.path.join(out_root, "YouTube", stamp)
    os.makedirs(out_dir, exist_ok=True)
    name = safe_name(data.get("title") or topic or "video", 70) or "video"
    out_path = os.path.join(out_dir, f"{name}_{'shorts' if fmt == 'short' else 'youtube'}.mp4")
    music = (req.get("music") or "").strip()
    if music and os.path.isdir(music):
        tracks = [os.path.join(music, f) for f in sorted(os.listdir(music))
                  if f.lower().endswith((".mp3", ".m4a", ".wav", ".ogg", ".aac", ".flac"))]
        music = random.choice(tracks) if tracks else ""
        log(f"Музыка: {os.path.basename(music)}" if music else "В папке с музыкой нет аудиофайлов — ролик без музыки")
    total = render(fmt, voice_mp3, words, clips, out_path, work, events, fx, acc, badge, thumb, music)
    pub = os.path.join(out_dir, "Публикация.txt")
    with open(pub, "a", encoding="utf-8") as f:
        f.write(f"=== {os.path.basename(out_path)} ===\nНазвание: {data.get('title', '')}"
                f"{' #shorts' if fmt == 'short' and '#shorts' not in (data.get('title') or '') else ''}\n\n"
                f"Описание:\n{data.get('description', '')}\n\n{data.get('hashtags', '')}\n\nТеги: {data.get('tags', '')}\n\n"
                f"Текст озвучки:\n{data['script']}\n\n")
    info_share = sum(b - a for a, b in fx) / max(1.0, total)
    log(f"✓ {os.path.basename(out_path)} · {total:.0f} с · инфографика {info_share * 100:.0f}%", 1.0)
    try:
        shutil.rmtree(work, ignore_errors=True)
    except Exception:
        pass
    return {"file": out_path, "dir": out_dir, "title": data.get("title"), "duration": total,
            "chars": len(data["script"]), "pub": pub}
