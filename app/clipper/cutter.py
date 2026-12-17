"""Нарезка клипов через ffmpeg: обычный формат или вертикальный 9:16 с размытым фоном + субтитры."""
import os
import shutil
import tempfile
from .utils import log, run, run_proc, ff_input, is_remote
from .meta import meta_args

_encoder = {"name": None}


def _pick_encoder():
    """Кодирование на видеокарте в разы быстрее процессора: NVIDIA (nvenc) или встроенная графика Intel
    (Quick Sync, есть почти в любом ноутбуке). Проверяем один раз; не вышло — libx264 на процессоре."""
    if _encoder["name"] is None:
        _encoder["name"] = "x264"
        for name, args, msg in (("nvenc", ["-c:v", "h264_nvenc"], "Кодирую клипы на видеокарте NVIDIA"),
                                ("qsv", ["-c:v", "h264_qsv", "-pix_fmt", "nv12"], "Кодирую клипы на встроенной графике Intel")):
            try:
                run_proc(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x240:d=0.2",
                          *args, "-f", "null", "-"], timeout=30)
                _encoder["name"] = name
                log(msg)
                break
            except Exception:
                pass
    return _encoder["name"]


def _venc(name, crf, preset):
    if name == "nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", str(crf + 1), "-b:v", "0"]
    if name == "qsv":
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", str(crf + 2)]
    return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]


def venc_cmd(cmd, name, crf, preset):
    """Подставляет кодировщик вместо метки VENC. Quick Sync принимает кадры только в nv12."""
    i = cmd.index("VENC")
    out = cmd[:i] + _venc(name, crf, preset) + cmd[i + 1:]
    if name == "qsv":
        out = ["nv12" if (x == "yuv420p" and k and out[k - 1] == "-pix_fmt") else x for k, x in enumerate(out)]
    return out


def _sub_filter(srt_name, vertical):
    p = srt_name
    size = 13 if vertical else 18
    margin = 70 if vertical else 20  # в единицах libass (высота кадра = 288)
    style = (f"FontName=Arial,FontSize={size},Bold=1,PrimaryColour=&H00FFFFFF,"
             f"OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=0,Alignment=2,MarginV={margin}")
    return f"subtitles='{p}':force_style='{style}'"


def cut_clip(src, start, end, out_path, vertical=False, srt_path=None, crf=22, preset="veryfast",
             audio_src=None, headers=None, audio_headers=None):
    dur = end - start
    if not is_remote(src):
        src = os.path.abspath(src)
    if vertical:
        # фон размываем в маленьком размере и растягиваем — выглядит так же, а считается в ~15 раз быстрее
        vf = ("[0:v]fps=30,split=2[a][b];"
              "[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=8:1,scale=1080:1920[bg];"
              "[b]scale=1080:-2[fg];"
              "[bg][fg]overlay=(W-w)/2:(H-h)/2[v0]")
        last = "v0"
    else:
        vf = "[0:v]null[v0]"
        last = "v0"
    tmp = None
    if srt_path and os.path.exists(srt_path) and os.path.getsize(srt_path) > 0:
        # ffmpeg плохо переваривает пути с кириллицей/двоеточиями в фильтре — кладём субтитры рядом во временную папку
        tmp = tempfile.mkdtemp(prefix="sc_")
        shutil.copy(srt_path, os.path.join(tmp, "subs.srt"))
        vf += f";[{last}]{_sub_filter('subs.srt', vertical)}[v1]"
        last = "v1"

    enc = _pick_encoder()
    cmd = [
        "ffmpeg", "-v", "error", "-y",
        *ff_input(src, start, headers, dur),
        *(ff_input(audio_src, start, audio_headers or headers, dur) if audio_src else []),
        "-t", f"{dur:.2f}",
        "-filter_complex", vf, "-map", f"[{last}]", "-map", "1:a" if audio_src else "0:a?",
        "VENC", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
        *meta_args(), "-movflags", "+faststart", os.path.abspath(out_path),
    ]
    timeout = max(240.0, dur * 12)

    def go(name):
        run_proc(venc_cmd(cmd, name, crf, preset), timeout=timeout, cwd=tmp)

    try:
        try:
            go(enc)
        except RuntimeError:
            if enc == "x264":
                raise
            log("Видеокарта не справилась с кодированием — перехожу на процессор")
            _encoder["name"] = "x264"
            go("x264")
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return out_path


def shrink_for_telegram(path, limit_mb=48):
    """Боты Telegram могут отправить файл до 50 МБ — при необходимости пережимаем."""
    size_mb = os.path.getsize(path) / 1e6
    if size_mb <= limit_mb:
        return path
    from .utils import probe_duration
    dur = probe_duration(path)
    kbps = int(limit_mb * 8000 / dur) - 160
    out = path.replace(".mp4", "_tg.mp4")
    log(f"Пережимаю {os.path.basename(path)} ({size_mb:.0f} МБ) под лимит Telegram…")
    run([
        "ffmpeg", "-v", "error", "-y", "-i", path, "-c:v", "libx264", "-preset", "veryfast",
        "-b:v", f"{max(kbps, 300)}k", "-maxrate", f"{max(kbps, 300)}k", "-bufsize", f"{max(kbps, 300) * 2}k",
        "-c:a", "aac", "-b:a", "128k", *meta_args(), "-movflags", "+faststart", out,
    ])
    return out
