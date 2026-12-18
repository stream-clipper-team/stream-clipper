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
4. "overlay": true if it is a caption, title or subtitle that the video editor put on top of the footage;
   false if the text is part of the footage itself (game interface, health bars, scores, signs, logos,
   usernames, watermarks) — such text must stay untouched.

Answer ONLY with a JSON array, one object per image, in the same order:
[{{"i": 1, "src": "...", "text": "...", "color": "FFFFFF", "caps": false, "overlay": true}}]"""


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


def _crop_jpeg(path, t, band, up=False):
    y0, y1 = max(0.0, band[0] - 0.03), min(1.0, band[1] + 0.03)
    if up:   # для распознавания Windows: крупно и без сжатия
        return run_proc(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
                         "-vf", f"crop=iw:ih*{y1 - y0:.4f}:0:ih*{y0:.4f},scale=1600:-2:flags=lanczos",
                         "-f", "image2", "-c:v", "png", "-"], timeout=60)
    return run_proc(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
                     "-vf", f"crop=iw:ih*{y1 - y0:.4f}:0:ih*{y0:.4f},scale='min(900,iw)':-2",
                     "-q:v", "3", "-f", "image2", "-c:v", "mjpeg", "-"], timeout=60)


OCR_PS = r'''
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq "AsTask" -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
if (-not $asTaskGeneric) { Write-Output "NOASYNC"; exit 0 }
function Await($op, $type) {
    $t = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
$eng = $null
foreach ($l in $args[1].Split(",")) {
    if ($l -and -not $eng) { try { $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language $l)) } catch {} } }
if (-not $eng) { $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if (-not $eng) { Write-Output "NOENGINE"; exit 0 }
foreach ($p in (Get-Content -Encoding UTF8 $args[0])) {
    if (-not $p) { continue }
    try {
        $f = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
        $st = Await ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $d = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($st)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $b = Await ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $r = Await ($eng.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
        $line = (($r.Lines | ForEach-Object { $_.Text }) -join " ")
        Write-Output ("@@" + $line)
        $st.Dispose()
    } catch {
        Write-Output ("@@")
        [Console]::Error.WriteLine("ERR: " + $_.Exception.Message)
    }
}
'''


def _ocr_windows(images, langs):
    """Встроенное распознавание текста Windows (без ключей и интернета). images — пути к картинкам."""
    import os
    import subprocess
    import tempfile
    if os.name != "nt":
        raise RuntimeError("распознавание текста без ИИ есть только в Windows")
    tmp = tempfile.mkdtemp(prefix="ocr_")
    ps1 = os.path.join(tmp, "ocr.ps1")
    lst = os.path.join(tmp, "list.txt")
    with open(ps1, "w", encoding="utf-8-sig") as fh:
        fh.write(OCR_PS)
    with open(lst, "w", encoding="utf-8-sig") as fh:
        fh.write("\n".join(os.path.abspath(x) for x in images))
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, lst, ",".join(langs)],
                       capture_output=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = r.stdout.decode("utf-8", "replace")
    err = r.stderr.decode("utf-8", "replace")
    if "NOENGINE" in out:
        raise RuntimeError("в Windows не установлен язык для распознавания текста")
    if "NOASYNC" in out:
        raise RuntimeError("PowerShell не дал доступ к распознаванию Windows")
    res = [ln[2:].strip() for ln in out.splitlines() if ln.startswith("@@")]
    if len(res) != len(images):
        msg = [ln.strip() for ln in err.splitlines() if ln.strip() and not ln.strip().startswith(("+", "~", "At ", "В "))]
        raise RuntimeError("распознавание Windows не сработало: " + (" ".join(msg)[:240] or err[-240:]))
    if not any(res) and "ERR:" in err:
        log("Распознавание Windows: " + err[err.index("ERR:"):][:200])
    return res


def _text_color(img_bytes):
    """Цвет букв на кропе: самые яркие/насыщенные пиксели у резких перепадов."""
    import cv2
    a = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    if a is None:
        return "FFFFFF"
    g = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    m = _text_mask(g)
    px = a[:, 1:][m]
    if len(px) < 20:
        return "FFFFFF"
    br = px.astype(int).sum(axis=1)
    px = px[br >= np.percentile(br, 60)]
    b, gg, r = np.median(px, axis=0).astype(int)
    return "%02X%02X%02X" % (r, gg, b)


def read_local(path, segs, band, country, lang, src_lang=None, engine="auto", deepl_key=None, work=None):
    """Без ключа Anthropic: читает текст распознаванием Windows и переводит DeepL / Google."""
    import os
    import tempfile
    from . import voiceover
    work = work or tempfile.mkdtemp(prefix="st_")
    imgs = []
    for j, sg in enumerate(segs):
        img = _crop_jpeg(path, sg["t"], band, up=True)
        fn = os.path.join(work, f"ocr_{j:03d}.png")
        open(fn, "wb").write(img)
        imgs.append(fn)
        sg["color"] = _text_color(img)
    langs = [x for x in [src_lang, "ru", "uk", "en", "es", "pt"] if x]
    log("Читаю надписи распознаванием Windows…")
    texts = _ocr_windows(imgs, langs)
    srcs = [re.sub(r"\s+", " ", t).strip() for t in texts]
    todo = [t for t in srcs if t]
    tr = dict(zip(todo, voiceover.translate(todo, src_lang, lang, country, None, None,
                                              "google" if engine == "claude" else engine, deepl_key))) if todo else {}
    for sg, src in zip(segs, srcs):
        letters = sum(ch.isalpha() for ch in src)
        sg["src"] = src
        sg["text"] = tr.get(src, "") if letters >= 3 else ""
        sg["caps"] = letters >= 3 and src.upper() == src
        sg["overlay"] = letters >= 3        # «72/100», счёт и т.п. — это игра, не трогаем
    return segs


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
            s["overlay"] = a.get("overlay", True) is not False
    return segs


def _same(a, b):
    import difflib
    a, b = re.sub(r"\W+", "", a.lower()), re.sub(r"\W+", "", b.lower())
    return a == b or (len(a) > 4 and difflib.SequenceMatcher(None, a, b).ratio() > 0.8)


def merge_same(segs, gap=0.6):
    """Соседние отрезки с одинаковым текстом (текст не менялся, просто дрогнул фон) — склеиваем."""
    out = []
    for s in segs:
        if not s.get("text") or not s.get("overlay", True):
            continue
        if out and _same(out[-1]["src"], s["src"]) and s["start"] - out[-1]["end"] <= gap:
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


# ---------------------------------------------------------------------------
# Надписи в кадре (заголовок сверху, подпись в середине и т.п.) — отдельно от полосы субтитров.

def _frames_gray(path, duration, aw=360, n=16):
    from .composer import probe_dims
    w, h = probe_dims(path)
    ah = int(round(aw * h / w / 2)) * 2
    out = []
    for k in range(n):
        t = duration * (0.03 + 0.94 * k / max(1, n - 1))
        try:
            raw = run_proc(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1",
                            "-vf", f"scale={aw}:{ah},format=gray", "-f", "rawvideo", "-"], timeout=60)
        except Exception:
            continue
        if len(raw) >= aw * ah:
            out.append(np.frombuffer(raw[: aw * ah], dtype=np.uint8).reshape(ah, aw))
    return out, w, h


def find_text_blocks(path, duration, exclude=None, max_blocks=6):
    """Горизонтальные блоки, где в кадре есть текст. → [{x0, y0, x1, y1}] в долях кадра."""
    frames, w, h = _frames_gray(path, duration)
    if len(frames) < 4:
        return []
    masks = np.stack([_text_mask(f) for f in frames]).astype(np.float32)   # кадры × строки × столбцы
    ah, aw = masks.shape[1], masks.shape[2]
    rowd = masks.mean(axis=2)                                               # кадры × строки
    cand = (rowd > 0.03).sum(axis=0) >= 2
    blocks, a = [], None
    for r in range(ah + 1):
        on = r < ah and cand[r]
        if on and a is None:
            a = r
        elif not on and a is not None:
            # небольшие разрывы между строками одной надписи склеиваем
            if blocks and a - blocks[-1][1] <= 3:
                blocks[-1][1] = r
            else:
                blocks.append([a, r])
            a = None
    out = []
    for a, b in blocks:
        hh = b - a
        if hh < 5 or hh > ah * 0.22:       # слишком мелко или это уже картинка (текстуры игры), а не текст
            continue
        y0, y1 = a / ah, b / ah
        if exclude and not (y1 < exclude[0] - 0.01 or y0 > exclude[1] + 0.01):
            continue
        cols = masks[:, a:b, :].mean(axis=(0, 1))
        xs = np.where(cols > cols.max() * 0.12)[0]
        if not len(xs):
            continue
        x0, x1 = xs[0] / aw, (xs[-1] + 1) / aw
        if x1 - x0 < 0.08:
            continue
        # как часто текст меняется: субтитры меняются, заголовок стоит на месте
        reg = masks[:, a:b, :] > 0
        dens = reg.mean(axis=(1, 2))
        present = dens > max(0.01, dens.max() * 0.25)
        flips = []
        for k in range(1, len(reg)):
            if present[k] and present[k - 1]:
                flips.append((reg[k] ^ reg[k - 1]).sum() / max(1, (reg[k] | reg[k - 1]).sum()) > 0.5)
            elif present[k] != present[k - 1]:
                flips.append(True)
        change = float(np.mean(flips)) if flips else 0.0
        pad_y, pad_x = hh / ah * 0.35, 0.02
        out.append({"x0": round(float(max(0.0, x0 - pad_x)), 4), "y0": round(float(max(0.0, y0 - pad_y)), 4),
                    "x1": round(float(min(1.0, x1 + pad_x)), 4), "y1": round(float(min(1.0, y1 + pad_y)), 4),
                    "text_h": round(hh / ah, 4), "score": float(rowd[:, a:b].mean()), "change": round(change, 3)})
    out.sort(key=lambda b: -b["score"])
    return out[:max_blocks]


def _box_bg(path, t, box):
    """Фон вокруг надписи: если однотонный (чёрная полоса и т.п.) — его цвет 'RRGGBB', иначе None."""
    try:
        raw = run_proc(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
                        "-vf", f"crop=iw*{box['x1'] - box['x0']:.4f}:ih*{box['y1'] - box['y0']:.4f}:"
                               f"iw*{box['x0']:.4f}:ih*{box['y0']:.4f},scale=200:-2",
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], timeout=60)
    except Exception:
        return None
    a = np.frombuffer(raw, dtype=np.uint8)
    hh = len(a) // (200 * 3)
    if hh < 4:
        return None
    a = a[: hh * 600].reshape(hh, 200, 3).astype(np.int16)
    edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    if edge.std(axis=0).max() > 14:
        return None
    med = np.median(edge, axis=0).astype(int)
    return "%02X%02X%02X" % tuple(med)


def merge_lines(blocks, gap=0.025):
    """Надпись в 2–3 строки даёт несколько соседних блоков — это одна надпись, а не несколько."""
    bs = sorted(blocks, key=lambda b: b["y0"])
    out = []
    for b in bs:
        p = out[-1] if out else None
        if p and b["y0"] - p["y1"] <= gap and abs(b["change"] - p["change"]) < 0.3:
            p.update(x0=min(p["x0"], b["x0"]), x1=max(p["x1"], b["x1"]), y1=max(p["y1"], b["y1"]),
                     text_h=max(p["text_h"], b["text_h"]), score=max(p["score"], b["score"]),
                     lines=p.get("lines", 1) + 1)
        else:
            out.append(dict(b))
    return out


def split_blocks(blocks):
    """Какой блок — субтитры (текст часто меняется), а какие — надписи (заголовок и т.п.).
    → (полоса субтитров (y0, y1) или None, остальные блоки)"""
    subs = [b for b in blocks if b["change"] >= 0.1 and b["score"] >= 0.04]
    if not subs:
        return None, merge_lines(list(blocks))
    sb = max(subs, key=lambda b: (b["change"], b["score"]))
    # субтитры в 2 строки дают 2 соседних блока — объединяем их в одну полосу
    y0, y1, used = sb["y0"], sb["y1"], [sb]
    grown = True
    while grown:
        grown = False
        for b in subs:
            if b not in used and b["y0"] <= y1 + 0.03 and b["y1"] >= y0 - 0.03:
                y0, y1 = min(y0, b["y0"]), max(y1, b["y1"])
                used.append(b)
                grown = True
    return (y0, y1), merge_lines([b for b in blocks if b not in used])


def _grow_to_bar(path, t, box):
    """Надпись на однотонной полосе (чёрная плашка сверху и т.п.): закрываем всю полосу по ширине и высоте,
    чтобы спрятать и анимацию появления (свечение, искры), а не только сами буквы."""
    from .composer import probe_dims
    w, h = probe_dims(path)
    aw = 240
    ah = int(round(aw * h / w / 2)) * 2
    try:
        raw = run_proc(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
                        "-vf", f"scale={aw}:{ah}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], timeout=60)
    except Exception:
        return
    if len(raw) < aw * ah * 3:
        return
    a = np.frombuffer(raw[: aw * ah * 3], dtype=np.uint8).reshape(ah, aw, 3).astype(np.int16)
    bg = np.array([int(box["bg"][i:i + 2], 16) for i in (0, 2, 4)])
    def flat(r):
        return a[r].std(axis=0).max() < 18 and np.abs(a[r].mean(axis=0) - bg).max() < 26
    top, bot = int(box["y0"] * ah), min(ah - 1, int(box["y1"] * ah))
    lim = max(3, int(ah * 0.05))   # свечение/тень букв может заходить за рамку — перешагиваем его
    def walk(r, step):
        k = 0
        while 0 <= r + step < ah and k < lim and not flat(r + step):
            r += step
            k += 1
        if not (0 <= r + step < ah) or not flat(r + step):
            return None
        while 0 <= r + step < ah and flat(r + step):
            r += step
        return r
    t2, b2 = walk(top, -1), walk(bot, 1)
    top = t2 if t2 is not None else top
    bot = b2 if b2 is not None else bot
    inset = 1
    box["text_box"] = [box["x0"], box["y0"], box["x1"], box["y1"]]   # где стояли буквы — там же будет перевод
    box["x0"], box["x1"] = 0.0, 1.0
    box["y0"] = round(max(0.0, (top + inset) / ah), 4) if top > 0 else 0.0
    box["y1"] = round(min(1.0, (bot + 1 - inset) / ah), 4) if bot < ah - 1 else 1.0


def translate_overlays(path, duration, blocks, country, lang, api_key, model,
                       src_lang=None, engine="auto", deepl_key=None):
    """Переводит надписи вне полосы субтитров (заголовки и т.п.) и готовит их к замене.
    С ключом Anthropic читает и переводит ИИ, без него — распознавание Windows + DeepL / Google.
    → [{x0, y0, x1, y1, text_h, bg, items: [{start, end, text, src, color, caps}]}]"""
    res = []
    for b in blocks:
        check_cancel()
        segs = find_segments(path, (b["y0"], b["y1"]), duration)
        if not segs:
            continue
        band = (b["y0"], b["y1"])
        if api_key:
            try:
                read_and_translate(path, segs, band, country, lang, api_key, model)
            except Exception as e:
                log(f"ИИ не прочитал надпись ({str(e)[:90]}) — пробую распознавание Windows")
                read_local(path, segs, band, country, lang, src_lang, engine, deepl_key)
        else:
            read_local(path, segs, band, country, lang, src_lang, engine, deepl_key)
        segs = merge_same(segs)
        if not segs:
            continue
        # заголовок, который висит весь ролик: закрываем и его появление в начале, и самый конец
        intro_end = segs[0]["start"] if 0.3 < segs[0]["start"] <= 5.0 else 0.0
        if segs[0]["start"] <= 5.0:
            segs[0]["start"] = 0.0
        if duration - segs[-1]["end"] <= 1.5:
            segs[-1]["end"] = duration
        b["bg"] = _box_bg(path, segs[0]["t"], b)
        if b["bg"]:
            orig = dict(b)
            _grow_to_bar(path, segs[-1]["t"], b)
            if intro_end:
                # в начале надпись появляется с анимацией, а полоса может быть другой высоты — закрываем и её
                ib = dict(orig)
                _grow_to_bar(path, intro_end * 0.5, ib)
                if ib["y1"] > b["y1"] + 0.005 or ib["y0"] < b["y0"] - 0.005:
                    b["intro_cover"] = {"y0": min(ib["y0"], b["y0"]), "y1": max(ib["y1"], b["y1"]), "end": round(intro_end, 3)}
        b["items"] = [{"start": round(s["start"], 3), "end": round(s["end"], 3), "text": s["text"], "src": s.get("src") or "",
                       "color": s.get("color") or "FFFFFF", "caps": bool(s.get("caps"))} for s in segs]
        res.append(b)
        log("Надпись «" + b["items"][0]["src"][:60] + "» → «" + b["items"][0]["text"][:60] + "»")
    return res
