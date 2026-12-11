"""Метаданные видео: посмотреть и убрать (без перекодирования, качество не меняется)."""
import json
import os

from .utils import run, run_proc

# Что убираем у готовых клипов: теги контейнера и дорожек, главы, «подпись» кодировщика.
STRIP = {"on": True}


def meta_args(codec="h264"):
    if not STRIP["on"]:
        return []
    args = ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact",
            "-flags:v", "+bitexact", "-flags:a", "+bitexact",
            "-metadata:s:v", "handler_name=", "-metadata:s:a", "handler_name=",
            "-metadata:s:v", "encoder=", "-metadata:s:a", "encoder="]
    bsf = {"h264": "filter_units=remove_types=6", "hevc": "filter_units=remove_types=39|40"}.get(codec)
    if bsf:
        args += ["-bsf:v", bsf]  # служебные SEI-блоки с названием и настройками кодировщика
    return args


def read_meta(path):
    """Все теги файла: {"Файл": {...}, "Видео 1": {...}, ...}"""
    out = run(["ffprobe", "-v", "error", "-show_entries", "format_tags:stream_tags:stream=codec_type,codec_name",
               "-of", "json", path], capture_output=True).stdout.decode("utf-8", "replace")
    j = json.loads(out or "{}")
    res = {}
    if (j.get("format") or {}).get("tags"):
        res["Файл"] = j["format"]["tags"]
    for i, s in enumerate(j.get("streams", [])):
        if s.get("tags"):
            kind = {"video": "Видео", "audio": "Звук", "data": "Данные"}.get(s.get("codec_type"), s.get("codec_type"))
            res[f"{kind} {i + 1}"] = s["tags"]
    return res


def _vcodec(path):
    out = run(["ffprobe", "-v", "error", "-select_streams", "V:0", "-show_entries", "stream=codec_name",
               "-of", "csv=p=0", path], capture_output=True, check=False).stdout.decode().strip()
    return out.splitlines()[0] if out else ""


def strip_file(src, dst):
    """Чистая копия без метаданных: только видео и звук, без глав, служебных дорожек (GPS у экшн-камер) и обложек."""
    codec = _vcodec(src)
    ext = os.path.splitext(dst)[1].lower()
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", src, "-map", "0:V?", "-map", "0:a?", "-c", "copy",
           "-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact",
           "-metadata:s:v", "handler_name=", "-metadata:s:a", "handler_name="]
    bsf = {"h264": "filter_units=remove_types=6", "hevc": "filter_units=remove_types=39|40"}.get(codec)
    if bsf:
        cmd += ["-bsf:v", bsf]
    if ext in (".mp4", ".mov", ".m4v"):
        cmd += ["-movflags", "+faststart"]
    cmd.append(dst)
    try:
        run_proc(cmd, timeout=3600)
    except RuntimeError:
        if not bsf:
            raise
        cmd.remove("-bsf:v")
        cmd.remove(bsf)
        run_proc(cmd, timeout=3600)
    return dst


def finalize(path):
    """После кодирования: чистая перепаковка без метаданных (быстро, без потери качества)."""
    if not STRIP["on"] or not os.path.isfile(path):
        return path
    tmp = path + ".clean" + os.path.splitext(path)[1]
    try:
        strip_file(path, tmp)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return path
