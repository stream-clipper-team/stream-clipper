"""Обработка своего готового видео: найти и закрыть старые вшитые субтитры, сделать новые, применить стиль."""
import json
import os

import numpy as np

from .utils import log, run_proc, probe_duration
from .composer import probe_dims


def detect_sub_band(path, duration, w, h, n=14):
    """Ищет горизонтальную полосу со вшитыми субтитрами: яркий текст с контрастным контуром,
    который меняется во времени. Возвращает (y0, y1) в долях высоты или None."""
    aw = 360
    ah = int(round(aw * h / w / 2)) * 2
    frames = []
    for k in range(n):
        t = duration * (0.04 + 0.92 * k / max(1, n - 1))
        try:
            raw = run_proc(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1",
                            "-vf", f"scale={aw}:{ah},format=gray", "-f", "rawvideo", "-"], timeout=60)
        except Exception:
            continue
        if len(raw) >= aw * ah:
            frames.append(np.frombuffer(raw[: aw * ah], dtype=np.uint8).reshape(ah, aw).astype(np.float32))
    if len(frames) < 4:
        return None
    dens = []
    for f in frames:
        gx = np.abs(np.diff(f, axis=1))
        # текст субтитров: очень светлые пиксели рядом с резким перепадом (обводка)
        txt = (f[:, 1:] > 185) & (gx > 60)
        dens.append(txt.mean(axis=1))
    d = np.stack(dens)                      # кадры × строки
    score = d.mean(axis=0) + d.std(axis=0)  # постоянные надписи интерфейса меньше «плавают»
    score = np.convolve(score, np.ones(5) / 5, mode="same")
    lo, hi = int(ah * 0.12), int(ah * 0.97)
    seg = score[lo:hi]
    if seg.size == 0 or seg.max() < 0.012:
        return None
    pk = lo + int(np.argmax(seg))
    thr = score[pk] * 0.3
    a = pk
    while a > lo and score[a - 1] > thr:
        a -= 1
    b = pk
    while b < hi - 1 and score[b + 1] > thr:
        b += 1
    pad = max(3, int((b - a) * 0.25))
    a, b = max(0, a - pad), min(ah, b + pad)
    if (b - a) / ah > 0.35:  # слишком широкая полоса — скорее всего, это не субтитры
        return None
    return round(a / ah, 4), round(b / ah, 4)


def detect_logo(path, duration, w, h, band=None, n=16):
    """Ищет логотип / водяной знак: чёткие контуры, которые стоят на месте во всех кадрах,
    у края кадра. Возвращает {"x0", "y0", "x1", "y1"} в долях кадра или None."""
    import cv2
    aw = 320
    ah = max(2, int(round(aw * h / w / 2)) * 2)
    frames = []
    for k in range(n):
        t = duration * (0.03 + 0.94 * k / max(1, n - 1))
        try:
            raw = run_proc(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1",
                            "-vf", f"scale={aw}:{ah},format=gray", "-f", "rawvideo", "-"], timeout=60)
        except Exception:
            continue
        if len(raw) >= aw * ah:
            frames.append(np.frombuffer(raw[: aw * ah], dtype=np.uint8).reshape(ah, aw).astype(np.int16))
    if len(frames) < 6:
        return None
    pers = np.zeros((ah, aw), np.float32)
    for f in frames:
        gx = np.zeros_like(f)
        gy = np.zeros_like(f)
        gx[:, 1:] = np.abs(np.diff(f, axis=1))
        gy[1:, :] = np.abs(np.diff(f, axis=0))
        pers += (np.maximum(gx, gy) > 28)
    pers /= len(frames)
    stat = pers >= 0.7                       # контур есть почти во всех кадрах
    # сцена почти не меняется (статичный фон) — логотип от фона не отличить
    if stat[int(ah * .3):int(ah * .7), int(aw * .3):int(aw * .7)].mean() > 0.04:
        return None
    zone = np.zeros_like(stat)
    zone[: int(ah * 0.25), :] = True
    zone[int(ah * 0.75):, :] = True
    zone[:, : int(aw * 0.3)] = True
    zone[:, int(aw * 0.7):] = True
    zone[:2, :] = zone[-2:, :] = False       # рамки и чёрные полосы по краю
    zone[:, :2] = zone[:, -2:] = False
    if band:
        zone[max(0, int(band[0] * ah) - 2): int(band[1] * ah) + 2, :] = False
    m = (stat & zone).astype(np.uint8)
    if m.sum() < 20:
        return None
    grp = cv2.dilate(m, np.ones((9, 13), np.uint8))
    cnt, lab, st, _ = cv2.connectedComponentsWithStats(grp, 8)
    # кандидатов может быть несколько (логотип канала, плашка или бегущая строка снизу): логотип —
    # компактный значок с отступом от края, ближе к углу, чаще верхнему. Плашки с текстом дают много
    # контуров, поэтому число точек почти не решает, а длинные полосы и прижатые к краю получают штраф
    best, best_score = None, 0.0
    for i in range(1, cnt):
        x, y, bw, bh, _ = st[i]
        own = (lab == i) & (m > 0)
        px = int(own.sum())
        if px < 20 or bw > aw * 0.5 or bh > ah * 0.3 or bw * bh > aw * ah * 0.12:
            continue
        ys_, xs_ = np.nonzero(own)
        rx0, rx1, ry0, ry1 = xs_.min(), xs_.max() + 1, ys_.min(), ys_.max() + 1
        asp = max(rx1 - rx0, ry1 - ry0) / max(1, min(rx1 - rx0, ry1 - ry0))
        shape = 1.0 if asp <= 4 else (4.0 / asp) ** 2
        cx, cy = (rx0 + rx1) / 2 / aw, (ry0 + ry1) / 2 / ah
        corner = 1.5 - min(np.hypot(cx - a, cy - b) for a in (0, 1) for b in (0, 1))
        edge = 0.5 if (rx0 <= 4 or rx1 >= aw - 4 or ry1 >= ah - 4) else 1.0
        score = px ** 0.3 * shape * corner * edge * (1.3 if cy < 0.5 else 1.0)
        if score > best_score:
            best, best_score = i, score
    if best is None:
        return None
    ys, xs = np.nonzero((lab == best) & (m > 0))
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    px_, py_ = max(4, int((x1 - x0) * 0.25)), max(4, int((y1 - y0) * 0.3))
    x0, x1 = max(0, x0 - px_), min(aw, x1 + px_)
    y0, y1 = max(0, y0 - py_), min(ah, y1 + py_)
    return {"x0": round(float(x0) / aw, 4), "y0": round(float(y0) / ah, 4), "x1": round(float(x1) / aw, 4), "y1": round(float(y1) / ah, 4)}


def analyze(path, work_dir, whisper="small", language=None, transcribe=True):
    """Готовит видео к обработке: размеры, кадр для превью, полоса старых субтитров, распознанная речь."""
    if not os.path.isfile(path):
        raise RuntimeError("Файл не найден")
    if path.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")):
        raise RuntimeError("Это картинка, а не видео. На первом шаге выбери видеофайл (mp4, mov, mkv…). "
                           "Картинку можно добавить ниже как вставку.")
    os.makedirs(work_dir, exist_ok=True)
    dur = probe_duration(path)
    if dur < 0.5:
        raise RuntimeError("Не получилось прочитать длительность видео — похоже, файл повреждён или это не видео")
    w, h = probe_dims(path)
    base = os.path.splitext(os.path.basename(path))[0]
    preview = os.path.join(work_dir, base + "_preview.jpg")
    run_proc(["ffmpeg", "-v", "error", "-y", "-ss", f"{dur * 0.4:.2f}", "-i", path, "-frames:v", "1",
              "-vf", "scale='min(720,iw)':-2", "-q:v", "4", preview], timeout=60)
    log("Ищу старые субтитры в кадре…")
    band = detect_sub_band(path, dur, w, h)
    try:
        # субтитры — это текст, который меняется; неподвижная надпись (заголовок сверху) — не субтитры
        from . import screentext
        blocks = screentext.find_text_blocks(path, dur, max_blocks=8)
        if blocks:
            sb, _ = screentext.split_blocks(blocks)
            if sb:
                band = (round(float(sb[0]), 4), round(float(sb[1]), 4))
            elif band and any(b["change"] < 0.1 and b["score"] >= 0.04 and b["y0"] <= band[1] and b["y1"] >= band[0]
                              for b in blocks):
                band = None   # нашли только заголовок — его не трогаем
    except Exception as e:
        log(f"Уточнить полосу субтитров не удалось ({str(e)[:80]})")
    log("Нашла полосу субтитров" if band else "Вшитых субтитров не нашла — полосу можно указать вручную")
    log("Ищу логотип в кадре…")
    try:
        logo = detect_logo(path, dur, w, h, band)
    except Exception as e:
        logo = None
        log(f"Поиск логотипа не удался ({str(e)[:100]})")
    log("Нашла логотип" if logo else "Логотип не нашла — рамку можно поставить вручную")
    words = []
    if transcribe:
        from .transcribe import transcribe_range
        log("Распознаю речь…")
        try:
            words = transcribe_range(path, 0, dur, whisper, "auto", language)
        except Exception as e:
            log(f"Распознавание речи не удалось ({str(e)[:100]})")
    words_file = os.path.join(work_dir, base + "_words.json")
    with open(words_file, "w", encoding="utf-8") as f:
        json.dump(words, f, ensure_ascii=False)
    from .render import group_lines
    from .editor import EDIT_CHARS
    lines = ["".join(x["word"] for x in g).strip() for g in group_lines(words, EDIT_CHARS)]
    return {"path": path, "width": w, "height": h, "duration": dur, "preview": preview,
            "band": band, "logo": logo, "words_file": words_file, "lines": lines}


def render_own(info, opts, out_path, sub_lines=None):
    from .render import render_clip, apply_line_edits, make_thumbnail
    from .editor import EDIT_CHARS
    # файл с распознанной речью мог пропасть (например, видео заново отправили на анализ, пока шла
    # сборка) — тогда собираем без новых субтитров, а не падаем на каждом варианте
    try:
        with open(info.get("words_file") or "", encoding="utf-8") as f:
            words = json.load(f)
    except (OSError, ValueError):
        words = []
        log("Файл с распознанной речью не найден — собираю без новых субтитров")
    if sub_lines is not None and words:
        words = apply_line_edits(words, sub_lines, EDIT_CHARS)
    media = {"src": info["path"], "headers": None, "audio_src": None, "audio_headers": None,
             "width": info["width"], "height": info["height"]}
    o = dict(opts)
    o.setdefault("format", "original")
    duration = float(info["duration"])
    tmp_src = None
    try:
        if o.get("inserts"):
            o["inserts"], words, tmp_src, duration = _plan_inserts(info, o, words, duration, out_path)
            if tmp_src:
                media["src"] = tmp_src
                o["jumpcut"] = False
        # случайные вариации: чуть другой старт и концовка (только без вставок — у них своя разметка времени)
        ts = max(0.0, float(o.pop("trim_start", 0) or 0))
        te = max(0.0, float(o.pop("trim_end", 0) or 0))
        if o.get("inserts") or duration - ts - te < max(3.0, duration * 0.8):
            ts = te = 0.0
        log("Собираю видео…")
        res = render_clip(media, ts, duration - te, out_path, o, words, None)
    finally:
        if tmp_src:
            try:
                os.remove(tmp_src)
            except OSError:
                pass
    thumb = make_thumbnail(out_path, os.path.splitext(out_path)[0] + ".jpg")
    return {"file": out_path, "thumb": thumb, "duration": round(res["duration"], 2), "format": res["format"]}


def _insert_len(it):
    from .render import _probe_insert, IMG_EXT
    info = _probe_insert(it.get("path") or "") if os.path.isfile(it.get("path") or "") else None
    if not info:
        return 0.0
    is_img = it["path"].lower().endswith(IMG_EXT)
    tin = max(0.0, float(it.get("tin") or 0))
    tout = float(it.get("tout") or 0)
    full = 3.0 if is_img or info["dur"] <= 0 else info["dur"]
    if tout <= tin:
        tout = full
    d = float(it.get("dur") or 0)
    return max(0.3, d if d > 0 else (min(tout, full) - tin if not is_img else full))


def _plan_inserts(info, o, words, duration, out_path):
    """Секунды вставок — по основному видео. Для вставок с паузой основное видео замирает на время вставки:
    собираем временный исходник со «стоп-кадрами» и сдвигаем всё, что идёт после паузы."""
    speed = min(2.0, max(0.5, float(o.get("speed") or 1.0)))
    items = []
    for it in o["inserts"]:
        it = dict(it)
        it["dur"] = _insert_len(it)
        if it["dur"] <= 0:
            continue
        items.append(it)
    items.sort(key=lambda x: float(x.get("at") or 0))
    pauses = [it for it in items if it.get("pause") and float(it.get("at") or 0) * speed < duration - 0.05]
    out_items, shift = [], 0.0
    for it in items:
        at = float(it.get("at") or 0)
        it["at"] = at + shift              # секунда в готовом ролике с учётом предыдущих пауз
        out_items.append(it)
        if it in pauses:
            shift += it["dur"]
    if not pauses:
        return out_items, words, None, duration
    # временный исходник со стоп-кадрами
    from .render import _probe_insert
    has_audio = (_probe_insert(info["path"]) or {}).get("audio")
    cuts = [(float(p["at"]) - sum(q["dur"] for q in pauses[:i])) * speed for i, p in enumerate(pauses)]
    holds = [p["dur"] * speed for p in pauses]
    bounds = [0.0] + cuts + [duration]
    f, n = [], len(bounds) - 1
    inputs = ["-i", info["path"]]
    if not has_audio:
        inputs += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    a_src = "0:a" if has_audio else "1:a"
    for k in range(n):
        a, b = bounds[k], bounds[k + 1]
        v = f"[0:v]trim={a:.3f}:{b:.3f},setpts=PTS-STARTPTS,fps=30"
        au = f"[{a_src}]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,aformat=sample_rates=48000:channel_layouts=stereo"
        if k < len(holds):
            v += f",tpad=stop_mode=clone:stop_duration={holds[k]:.3f}"
            au += f",apad=pad_dur={holds[k]:.3f}"
        f.append(v + f"[v{k}]")
        f.append(au + f"[a{k}]")
    f.append("".join(f"[v{k}][a{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=1[v][a]")
    tmp = os.path.splitext(out_path)[0] + ".pause_src.mp4"
    log(f"Ставлю основное видео на паузу на время вставок ({len(pauses)})…")
    run_proc(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(f), "-map", "[v]", "-map", "[a]",
              "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", tmp],
             timeout=max(300.0, duration * 6))
    new_words = []
    for w in words or []:
        add = sum(h for c, h in zip(cuts, holds) if w["start"] >= c - 1e-3)
        new_words.append({**w, "start": w["start"] + add, "end": w["end"] + add})
    return out_items, new_words, tmp, duration + sum(holds)
