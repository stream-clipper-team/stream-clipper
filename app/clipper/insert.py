"""Вставка в готовый ролик (новости, прогнозы, залипалки, массовый прогноз, локализация, бои).

В выбранный момент ролик останавливается (стоп-кадр), поверх него проигрывается вставка — видео или картинка;
если у вставки зелёный/синий фон, он убирается (хромакей). Пока идёт вставка, звук ролика стоит на паузе
и звучит звук вставки. Потом ролик продолжается с того же места.

ins = {"path": файл, "at": секунда | "start" | "middle" | "end", "chroma": bool, "size": 0.3–1.0 (доля ширины),
       "pos": "center" | "top" | "bottom", "dur": сколько секунд показывать картинку (для видео — его длина)}
"""
import json
import os
import shutil
import subprocess
import tempfile

from .utils import log, run_proc

IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


def _probe(path):
    out = run_proc(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                    "-of", "json", path], timeout=60)
    d = json.loads(out.decode("utf-8", "replace") or "{}")
    st = d.get("streams") or []
    v = next((s for s in st if s.get("codec_type") == "video"), {})
    return {"dur": float((d.get("format") or {}).get("duration") or 0), "w": int(v.get("width") or 0),
            "h": int(v.get("height") or 0), "audio": any(s.get("codec_type") == "audio" for s in st)}


def _at(ins, dur):
    at = ins.get("at", "middle")
    if at == "start":
        return 0.0
    if at == "end":
        return max(0.0, dur - 0.05)
    if at in (None, "", "middle"):
        return round(dur / 2, 2)
    try:
        return max(0.0, min(dur - 0.05, float(at)))
    except (TypeError, ValueError):
        return round(dur / 2, 2)


def apply(video, ins, out_path=None):
    """Вставляет ins в video. Если out_path не задан — заменяет исходный файл. Возвращает путь результата."""
    path = (ins or {}).get("path") or ""
    if not path or not os.path.isfile(path):
        raise ValueError("Файл вставки не найден: " + str(path))
    from .render import chroma_filter
    mv = _probe(video)
    if not mv["w"] or not mv["dur"]:
        raise RuntimeError("Не получилось прочитать ролик для вставки")
    W, H = mv["w"] - mv["w"] % 2, mv["h"] - mv["h"] % 2
    is_img = path.lower().endswith(IMG_EXT)
    mi = _probe(path) if not is_img else {"dur": 0, "audio": False}
    D = float(ins.get("dur") or 0) if is_img or not mi["dur"] else mi["dur"]
    if is_img and D <= 0:
        D = 3.0
    D = max(0.5, min(D, 120.0))
    t = _at(ins, mv["dur"])
    size = max(0.2, min(1.0, float(ins.get("size") or (0.9 if ins.get("chroma") else 1.0))))
    iw = int(W * size) // 2 * 2
    pos = ins.get("pos") or "center"
    y = {"top": "H*0.06", "bottom": "H-h-H*0.08"}.get(pos, "(H-h)/2")
    key = chroma_filter({"chroma": {"color": "auto"} if ins.get("chroma") else None}, path, 0.0, None) if not is_img else ""
    if is_img and ins.get("chroma"):
        key = chroma_filter({"chroma": {"color": "auto"}}, path, 0.0, None)

    tmp = tempfile.mkdtemp(prefix="ins_")
    try:
        out = out_path or os.path.join(tmp, "out.mp4")
        inp = ["-i", video]
        inp += (["-loop", "1", "-t", f"{D:.3f}", "-i", path] if is_img else ["-i", path])
        f = []
        # видео: кусок до вставки + стоп-кадр на время вставки, поверх — вставка; потом остаток ролика
        f.append(f"[0:v]scale={W}:{H},setsar=1,split=2[v0][v1]")
        f.append(f"[v0]trim=0:{t:.3f},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={D:.3f}[pa]")
        f.append(f"[1:v]trim=0:{D:.3f},setpts=PTS-STARTPTS+{t:.3f}/TB,{key}scale={iw}:-2:force_original_aspect_ratio=decrease,"
                 f"format=rgba[ins]")
        f.append(f"[pa][ins]overlay=x=(W-w)/2:y={y}:eof_action=pass:enable='between(t,{t:.3f},{t + D:.3f})'[pa2]")
        f.append(f"[v1]trim=start={t:.3f},setpts=PTS-STARTPTS[pb]")
        AF = "aformat=sample_rates=48000:channel_layouts=stereo"
        if mv["audio"]:
            f.append(f"[0:a]{AF},asplit=2[a0][a1]")
            f.append(f"[a0]atrim=0:{t:.3f},asetpts=PTS-STARTPTS[aa]")
            f.append(f"[a1]atrim=start={t:.3f},asetpts=PTS-STARTPTS[ab]")
        else:
            f.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{t:.3f}[aa]")
            f.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{max(0.05, mv['dur'] - t):.3f}[ab]")
        if mi.get("audio") and not ins.get("mute"):
            f.append(f"[1:a]{AF},atrim=0:{D:.3f},asetpts=PTS-STARTPTS,apad=whole_dur={D:.3f}[ai]")
        else:
            f.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{D:.3f}[ai]")
        f.append("[pa2][pb]concat=n=2:v=1:a=0[vx]")
        # звук: [ролик до вставки][звук вставки][ролик после] — пока идёт вставка, звук ролика на паузе
        f.append("[aa][ai][ab]concat=n=3:v=0:a=1[ax]")
        cmd = ["ffmpeg", "-v", "error", "-y", *inp, "-filter_complex", ";".join(f), "-map", "[vx]", "-map", "[ax]",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out]
        log(f"Вставка: {os.path.basename(path)} на {t:.1f} с, {D:.1f} с" + (", без зелёного фона" if ins.get("chroma") else ""))
        run_proc(cmd, timeout=1800)
        if not out_path:
            shutil.move(out, video)
            return video
        return out_path
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def apply_all(video, inserts):
    """Несколько вставок по очереди (с конца ролика к началу, чтобы времена не сдвигались)."""
    good = [i for i in (inserts or []) if i and i.get("path")]
    if not good:
        return video
    dur = _probe(video)["dur"]
    good.sort(key=lambda i: -_at(i, dur))
    for ins in good:
        apply(video, ins)
    return video
