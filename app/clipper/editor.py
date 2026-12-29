"""Редактирование готовых клипов: подрезка, смена оформления, правка субтитров, склейка в один ролик."""
import json
import os
import time

from .render import render_clip, make_thumbnail, apply_line_edits, group_lines
from .utils import log, run_proc, probe_duration, fmt_ts, is_remote
from .meta import meta_args

EDIT_CHARS = 30  # по сколько символов показывать строки субтитров для правки


def load_report(d):
    with open(os.path.join(d, "report.json"), encoding="utf-8") as f:
        rep = json.load(f)
    for c in rep["clips"]:
        c.setdefault("source", rep["video"].get("source"))
    return rep


def save_report(d, rep):
    tmp = os.path.join(d, "report.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    os.replace(tmp, os.path.join(d, "report.json"))


def _media(source):
    if is_remote(source):
        from .downloader import resolve_remote
        info = resolve_remote(source)
        v, a = info["video"], info["audio"]
        return {"src": v["url"], "headers": v["headers"], "audio_src": a["url"] if a else None,
                "audio_headers": a["headers"] if a else None, "width": v.get("width") or 1920,
                "height": v.get("height") or 1080}, info.get("duration")
    from .composer import probe_dims
    w, h = probe_dims(source)
    return {"src": source, "headers": None, "audio_src": None, "audio_headers": None, "width": w, "height": h}, probe_duration(source)


def _load_words(clip):
    wf = clip.get("words_file")
    if wf and os.path.isfile(wf):
        with open(wf, encoding="utf-8") as f:
            return json.load(f)
    return []


def clip_lines(d, rank):
    """Строки субтитров клипа для правки."""
    rep = load_report(d)
    clip = next(c for c in rep["clips"] if c["rank"] == int(rank))
    words = [w for w in _load_words(clip) if clip["start"] <= w["start"] < clip["end"]]
    return ["".join(x["word"] for x in g).strip() for g in group_lines(words, EDIT_CHARS)]


def recut(d, rank, changes):
    """changes: start, end (сек. в исходнике), opts (частичные), sub_lines (список строк субтитров)."""
    rep = load_report(d)
    clip = next(c for c in rep["clips"] if c["rank"] == int(rank))
    source = clip.get("source")
    if not source or not (is_remote(source) or os.path.isfile(source)):
        raise RuntimeError("Исходное видео недоступно — подрезать нельзя (файл переместили или удалили)")
    log("Открываю исходное видео…")
    media, total = _media(source)
    start = max(0.0, float(changes.get("start", clip["start"])))
    end = float(changes.get("end", clip["end"]))
    if total:
        end = min(end, float(total))
    if end - start < 1:
        raise RuntimeError("Клип получается короче секунды")

    opts = dict(clip.get("opts") or {})
    opts.pop("facecam", None)
    for k, v in (changes.get("opts") or {}).items():
        opts[k] = v

    words = _load_words(clip)
    need_subs = opts.get("subs_style", "off") != "off"
    covered = bool(words) and min(w["start"] for w in words) <= start + 1 and max(w["end"] for w in words) >= end - 1
    if need_subs and not covered:
        try:
            from .transcribe import transcribe_range
            log("Распознаю речь для нового отрезка…")
            asrc = media["audio_src"] or media["src"]
            hdr = media["audio_headers"] if media["audio_src"] else media["headers"]
            words = transcribe_range(asrc, max(0, start - 5), end + 5, clip.get("whisper") or "small", "auto",
                                     clip.get("lang") or None, headers=hdr)
        except Exception as e:
            log(f"Распознавание речи не удалось ({str(e)[:100]})")
    if changes.get("sub_lines") is not None:
        # строки показывались для старых границ клипа — правки применяем к ним
        o0, o1 = clip["start"], clip["end"]
        inside = [w for w in words if o0 <= w["start"] < o1]
        outside = [w for w in words if not (o0 <= w["start"] < o1)]
        words = sorted(outside + apply_line_edits(inside, changes["sub_lines"], EDIT_CHARS), key=lambda w: w["start"])

    facecam = None
    if opts.get("format") == "facecam":
        old = (clip.get("opts") or {}).get("facecam")
        if old and abs(start - clip["start"]) < 20:
            facecam = old
        else:
            from .facecam import detect_facecam
            log("Ищу камеру стримера…")
            try:
                facecam = detect_facecam(media, start, end, media["width"], media["height"])
            except Exception as fe:
                log(f"Поиск камеры не удался ({str(fe)[:80]}) — делаю обычный вертикальный")
                facecam = None

    peak = clip.get("peak", (start + end) / 2)
    if not (start <= peak <= end):
        peak = (start + end) / 2
    tmp_out = clip["file"] + ".new.mp4"
    log("Пересобираю клип…")
    res = render_clip(media, start, end, tmp_out, opts, words, peak, facecam)
    os.replace(tmp_out, clip["file"])

    if words:
        if not clip.get("words_file"):
            from .utils import service_dir
            clip["words_file"] = os.path.join(service_dir(os.path.dirname(clip["file"])),
                                              os.path.splitext(os.path.basename(clip["file"]))[0] + ".words.json")
        wf = clip["words_file"]
        with open(wf, "w", encoding="utf-8") as f:
            json.dump(words, f, ensure_ascii=False)
        clip["words_file"] = wf
    thumb = os.path.splitext(clip["file"])[0] + ".jpg"
    clip["thumb"] = make_thumbnail(clip["file"], thumb, res.get("peak"))
    if facecam:
        opts["facecam"] = facecam
    clip.update(start=round(start, 2), end=round(end, 2), timestamp=fmt_ts(start), duration=round(res["duration"], 2),
                opts=opts, format=res["format"], hook=opts.get("hook", ""), edited=time.time())
    if changes.get("title") is not None:
        clip["title"] = changes["title"]
    save_report(d, rep)
    return clip


TRANSITIONS = {"fade": "fade", "flash": "fadewhite", "zoom": "zoomin", "slide": "slideleft",
               "wipe": "wiperight", "blur": "hblur", "circle": "circleopen"}


def concat(d, ranks, transition="fade", tdur=0.5):
    """Склеивает клипы нарезки в один ролик (в заданном порядке) с переходами."""
    from .cutter import _pick_encoder, _venc, _encoder, venc_cmd
    from .composer import probe_dims
    rep = load_report(d)
    by = {c["rank"]: c for c in rep["clips"]}
    files = [by[int(r)]["file"] for r in ranks if int(r) in by and os.path.isfile(by[int(r)]["file"])]
    if len(files) < 2:
        raise RuntimeError("Выбери хотя бы два клипа")
    durs = [probe_duration(f) for f in files]
    W, H = probe_dims(files[0])
    W, H = W // 2 * 2, H // 2 * 2
    tr = TRANSITIONS.get(transition)
    tdur = min(tdur, min(durs) / 3) if tr else 0
    f = []
    inputs = []
    for i, p in enumerate(files):
        inputs += ["-i", p]
        f.append(f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,"
                 f"setsar=1,fps=30,format=yuv420p[v{i}]")
        f.append(f"[{i}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a{i}]")
    n = len(files)
    if not tr:
        f.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vo][ao]")
    else:
        last_v, last_a, acc = "v0", "a0", durs[0]
        for i in range(1, n):
            off = acc - tdur
            f.append(f"[{last_v}][v{i}]xfade=transition={tr}:duration={tdur:.2f}:offset={off:.3f}[x{i}]")
            f.append(f"[{last_a}][a{i}]acrossfade=d={tdur:.2f}[y{i}]")
            last_v, last_a = f"x{i}", f"y{i}"
            acc = off + durs[i]
        f.append(f"[{last_v}]null[vo];[{last_a}]anull[ao]")
    name = time.strftime("Склейка_%Y-%m-%d_%H-%M-%S.mp4")
    out = os.path.join(d, name)
    cmd = ["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(f), "-map", "[vo]", "-map", "[ao]",
           "VENC", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", *meta_args(), "-movflags", "+faststart", out]
    total = sum(durs)

    def go(nm):
        run_proc(venc_cmd(cmd, nm, 21, "veryfast"), timeout=max(300.0, total * 6))

    log(f"Склеиваю {n} клипов…")
    enc = _pick_encoder()
    try:
        go(enc)
    except RuntimeError:
        if enc == "x264":
            raise
        _encoder["name"] = "x264"
        go("x264")
    from .meta import finalize
    finalize(out)
    thumb = make_thumbnail(out, os.path.splitext(out)[0] + ".jpg")
    item = {"file": out, "ranks": [int(r) for r in ranks], "transition": transition, "thumb": thumb,
            "duration": round(probe_duration(out), 2), "created": time.time()}
    rep.setdefault("compilations", []).append(item)
    save_report(d, rep)
    return item
