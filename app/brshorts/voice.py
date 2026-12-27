"""Озвучка ElevenLabs построчно со временем каждого слова."""
import base64
import json
import re
import urllib.error
import urllib.request

import numpy as np

from .sound import R, decode

MODELS = ("eleven_v4", "eleven_v3", "eleven_multilingual_v2")


def _call(text, voice, key, model):
    last = None
    for m in [model] + [x for x in MODELS if x != model] if model else MODELS:
        body = {"text": text, "model_id": m, "voice_settings": {"stability": .5, "similarity_boost": .75}}
        req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128",
                                     data=json.dumps(body).encode(), method="POST",
                                     headers={"xi-api-key": key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            last = f"ElevenLabs {e.code}: {e.read().decode('utf-8', 'ignore')[:300]}"
            if e.code in (401, 402, 403, 429) or not re.search(r"model", last, re.I):
                break
    if re.search(r"quota|credit", last or "", re.I):
        raise RuntimeError("В ElevenLabs закончились символы на этот месяц. " + last)
    raise RuntimeError(last or "ElevenLabs не ответил")


def balance(key):
    """Сколько символов озвучки осталось. → {left, limit, reset} или {note}"""
    req = urllib.request.Request("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode())
        return {"left": max(0, int(d.get("character_limit") or 0) - int(d.get("character_count") or 0)), "limit": int(d.get("character_limit") or 0), "reset": int(d.get("next_character_count_reset_unix") or 0)}
    except urllib.error.HTTPError as e:
        return {"note": "остаток не виден: у ключа ElevenLabs нет права «User: Read»" if e.code in (401, 403) else f"ElevenLabs ответил ошибкой {e.code}"}
    except Exception as e:
        return {"note": f"ElevenLabs не ответил ({type(e).__name__})"}


def _words(d):
    al = d.get("alignment") or d.get("normalized_alignment") or {}
    out, cur, a, b = [], "", None, None
    for ch, s, e in zip(al.get("characters") or [], al.get("character_start_times_seconds") or [], al.get("character_end_times_seconds") or []):
        if ch.isspace():
            if cur:
                out.append((cur, a, b))
            cur, a = "", None
            continue
        a = s if a is None else a
        cur, b = cur + ch, e
    if cur:
        out.append((cur, a, b))
    return out


def speak(lines, voices, key, model="", log=print):
    """lines: [{text, who, pause}] → (моно-звук, [{a, b, w:[[слово, время]]}]). Подряд идущие реплики одного голоса — одним запросом."""
    groups = []
    for i, l in enumerate(lines):
        vo = voices.get(l.get("who") or "n") or voices["n"]
        if groups and groups[-1][0] == vo and not lines[i - 1].get("pause"):
            groups[-1][1].append(i)
        else:
            groups.append((vo, [i]))
    parts, out, t = [], [None] * len(lines), 0.0
    for n, (vo, idx) in enumerate(groups):
        log(f"Озвучка: часть {n + 1} из {len(groups)}")
        toks = [lines[i]["text"].split() for i in idx]
        d = _call(" ".join(w for x in toks for w in x), vo, key, model)
        a = decode(None, base64.b64decode(d.get("audio_base64") or ""))
        ws = _words(d)
        need = sum(map(len, toks))
        if not ws or len(a) < R // 4:
            raise RuntimeError("ElevenLabs вернул пустую озвучку")
        if len(ws) != need:  # слова посчитались иначе — раскладываем время пропорционально
            f, e = ws[0][1], ws[-1][2]
            ws = [(None, f + (e - f) * k / need, f + (e - f) * (k + 1) / need) for k in range(need)]
        lead = max(0.0, ws[0][1] - .04)
        a, end = a[int(lead * R):], ws[-1][2] - lead + .12
        a, k = a[:int(end * R)], 0
        for i, tk in zip(idx, toks):
            seg = ws[k:k + len(tk)]
            k += len(tk)
            out[i] = {"a": round(t + seg[0][1] - lead, 3), "b": round(t + seg[-1][2] - lead, 3),
                      "w": [[w, round(t + s[1] - lead, 3)] for w, s in zip(tk, seg)]}
        gap = float(lines[idx[-1]].get("pause") or .16)
        parts += [a, np.zeros(int(gap * R))]
        t += len(a) / R + gap
    return np.concatenate(parts), out


def squeeze(audio, lines, limit):
    """Чуть ускоряем голос, если ролик длиннее нужного (не больше 18%)."""
    end = lines[-1]["b"]
    k = min(1.18, end / limit) if end > limit else 1.0
    if k <= 1.005:
        return audio, lines
    raw = audio.astype(np.float32).tobytes()
    import subprocess
    from clipper.utils import run
    r = run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(R), "-ac", "1", "-i", "pipe:0", "-af", f"atempo={k:.4f}",
             "-f", "f32le", "-ac", "1", "-ar", str(R), "pipe:1"], input=raw, stdout=subprocess.PIPE)
    return np.frombuffer(r.stdout, np.float32).astype(np.float64), [
        {"a": l["a"] / k, "b": l["b"] / k, "w": [[w, s / k] for w, s in l["w"]]} for l in lines]
