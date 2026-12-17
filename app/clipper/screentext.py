"""Перевод вшитых субтитров «как есть»: читаем текст, который написан в кадре (а не то, что говорят),
переводим его на язык страны и ставим на то же место с теми же таймингами.

Так сохраняются именно те слова и подача, на которые работает ролик. Нужен ключ Anthropic:
ИИ одновременно читает текст с кадра и переводит его под аудиторию страны."""
import base64
import json
import re

import numpy as np

from .utils import log, run_proc, check_cancel

FPS = 4          # сколько раз в секунду смотрим на полосу субтитров
BATCH = 16       # кадров в одном запросе к ИИ
MAX_SEGS = 160

PROMPT = """You are localizing a short vertical video for viewers in {country}. Each image below is a crop of the
burned-in on-screen caption at a different moment (they are numbered in order).

For every image:
1. Read the caption text exactly as written (ignore watermarks, usernames, UI). If there is no caption, use "".
2. Translate it into natural, native {lang} the way creators in {country} would actually write it:
   keep the meaning, tone, slang level, emojis, punctuation and the hook power. Keep it about as short as the original.
   If the caption is already in {lang}, keep it unchanged.
3. Note the main text colour as a hex RGB (e.g. "FFFFFF", "FFE500") and whether it is written in ALL CAPS.

Answer ONLY with a JSON array, one object per image, in the same order:
[{{"i": 1, "src": "...", "text": "...", "color": "FFFFFF", "caps": false}}]"""


def _band_stream(path, y0, y1, duration, aw=360):
    """Все кадры полосы с частотой FPS одним проходом ffmpeg → (времена, кадры)."""
    from .composer import probe_dims
    w, h = probe_dims(path)
    bh = max(8, int(round(aw * h * (y1 - y0) / w / 2)) * 2)
    raw = run_proc(["ffmpeg", "-v", "error", "-i", path,
                    "-vf", f"fps={FPS},crop=iw:ih*{y1 - y0:.4f}:0:ih*{y0:.4f},scale={aw}:{bh},format=gray",
                    "-f", "rawvideo", "-"], timeout=1800)
    n = len(raw) // (aw * bh)
    frames = np.frombuffer(raw[: n * aw * bh], dtype=np.uint8).reshape(n, bh, aw)
    times = [(k + 0.5) / FPS for k in range(n)]
    return times, frames


def _text_mask(f):
    f = f.astype(np.int16)
    gx = np.abs(np.diff(f, axis=1))
    # буквы: резкий перепад яркости (обводка) рядом со светлыми или насыщенными пикселями
    return (gx > 55) & (np.maximum(f[:, 1:], f[:, :-1]) > 150)


def find_segments(path, band, duration):
    """Делит ролик на отрезки, где в полосе стоит один и тот же текст. → [{start, end, t}]"""
    y0, y1 = max(0.0, band[0] - 0.02), min(1.0, band[1] + 0.02)
    times, frames = _band_stream(path, y0, y1, duration)
    if not len(frames):
        return []
    masks = [_text_mask(f) for f in frames]
    dens = np.array([m.mean() for m in masks])
    on = dens > max(0.004, np.percentile(dens, 90) * 0.15)
    segs, cur = [], None
    for k, m in enumerate(masks):
        if not on[k]:
            if cur:
                segs.append(cur)
                cur = None
            continue
        if cur is not None:
            prev = masks[k - 1]
            union = (m | prev).sum()
            change = (m ^ prev).sum() / max(1, union)
            if change > 0.55:                 # текст сменился
                segs.append(cur)
                cur = None
        if cur is None:
            cur = {"start": times[k] - 0.5 / FPS, "end": times[k] + 0.5 / FPS, "ks": [k]}
        else:
            cur["end"] = times[k] + 0.5 / FPS
            cur["ks"].append(k)
    if cur:
        segs.append(cur)
    segs = [s for s in segs if s["end"] - s["start"] >= 0.3]
    for s in segs:
        # кадр для чтения — где текста больше всего (полностью проявился)
        k = max(s["ks"], key=lambda i: dens[i])
        s["t"] = times[k]
        s["start"] = max(0.0, s["start"])
        s["end"] = min(duration, s["end"])
        del s["ks"]
    if len(segs) > MAX_SEGS:
        log(f"Текстов в кадре очень много ({len(segs)}) — переведу первые {MAX_SEGS}")
        segs = segs[:MAX_SEGS]
    return segs


def _crop_jpeg(path, t, band):
    y0, y1 = max(0.0, band[0] - 0.03), min(1.0, band[1] + 0.03)
    return run_proc(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
                     "-vf", f"crop=iw:ih*{y1 - y0:.4f}:0:ih*{y0:.4f},scale='min(900,iw)':-2",
                     "-q:v", "3", "-f", "image2", "-c:v", "mjpeg", "-"], timeout=60)


def read_and_translate(path, segs, band, country, lang, api_key, model):
    """ИИ читает текст на каждом отрезке и переводит. Дописывает в segs поля src/text/color/caps."""
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    for b0 in range(0, len(segs), BATCH):
        check_cancel()
        part = segs[b0:b0 + BATCH]
        content = []
        for j, s in enumerate(part, 1):
            img = _crop_jpeg(path, s["t"], band)
            content.append({"type": "text", "text": f"Image {j}:"})
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                        "data": base64.b64encode(img).decode()}})
        content.append({"type": "text", "text": PROMPT.format(country=country, lang=lang)})
        log(f"Читаю и перевожу текст с экрана: {b0 + 1}–{b0 + len(part)} из {len(segs)}…")
        msg = client.messages.create(model=model, max_tokens=4000, messages=[{"role": "user", "content": content}])
        raw = "".join(x.text for x in msg.content if getattr(x, "type", "") == "text")
        m = re.search(r"\[.*\]", raw, re.S)
        arr = json.loads(m.group(0)) if m else []
        by_i = {int(a.get("i", 0)): a for a in arr if isinstance(a, dict)}
        for j, s in enumerate(part, 1):
            a = by_i.get(j) or (arr[j - 1] if j - 1 < len(arr) and isinstance(arr[j - 1], dict) else {})
            s["src"] = str(a.get("src") or "").strip()
            s["text"] = str(a.get("text") or "").strip()
            s["color"] = re.sub(r"[^0-9A-Fa-f]", "", str(a.get("color") or ""))[:6].upper() or "FFFFFF"
            s["caps"] = bool(a.get("caps"))
    return segs


def merge_same(segs, gap=0.6):
    """Соседние отрезки с одинаковым текстом (текст не менялся, просто дрогнул фон) — склеиваем."""
    out = []
    for s in segs:
        if not s.get("text"):
            continue
        if out and out[-1]["src"].lower() == s["src"].lower() and s["start"] - out[-1]["end"] <= gap:
            out[-1]["end"] = s["end"]
            continue
        out.append(dict(s))
    return out


def to_words(segs):
    """Отрезки → «слова» для нашего рендера субтитров: каждая надпись — одна строка на всё время отрезка."""
    words = []
    for s in segs:
        toks = s["text"].split()
        if not toks:
            continue
        a, b = s["start"], max(s["end"], s["start"] + 0.4)
        step = (b - a) / len(toks)
        for k, tok in enumerate(toks):
            words.append({"word": " " + tok, "start": round(a + k * step, 3), "end": round(a + (k + 1) * step, 3),
                          "br": k == len(toks) - 1})
    return words


def look_of(segs):
    """Внешний вид как у оригинала: самый частый цвет текста и капс."""
    if not segs:
        return {}
    cols = {}
    for s in segs:
        cols[s.get("color") or "FFFFFF"] = cols.get(s.get("color") or "FFFFFF", 0) + (s["end"] - s["start"])
    caps = sum(1 for s in segs if s.get("caps")) > len(segs) / 2
    return {"color": max(cols, key=cols.get), "upper": caps, "chars": 400, "anchor": True}


def localize_screen_text(path, band, duration, country, lang, api_key, model):
    """Главная функция: → (words, look, segs) или ([], {}, []) если текста не нашлось."""
    segs = find_segments(path, band, duration)
    if not segs:
        return [], {}, []
    log(f"Нашла {len(segs)} смен текста на экране")
    read_and_translate(path, segs, band, country, lang, api_key, model)
    segs = merge_same(segs)
    return to_words(segs), look_of(segs), segs
