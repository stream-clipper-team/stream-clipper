"""Дополнительные инструменты раздела «Обработка»:
- превью (обложки) для TikTok / YouTube по описанию — генерация картинок через OpenAI (GPT Image);
- музыка из ролика YouTube в MP3 (yt-dlp + ffmpeg).
"""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.request

from .utils import log, check_cancel, run_proc

# сначала новая модель, если на ключе её нет — предыдущая
IMAGE_MODELS = ("gpt-image-1.5", "gpt-image-1")
# площадка → (размер, который просим у модели, итоговый размер кадра, подсказка к описанию)
PLATFORMS = {
    "tiktok": ("1024x1536", (1080, 1920),
               "Vertical 9:16 cover image for a TikTok / Reels / Shorts video. Keep the main subject and any text "
               "in the central area, away from the top and bottom edges."),
    "youtube": ("1536x1024", (1280, 720),
                "Horizontal 16:9 YouTube video thumbnail. Bold, high-contrast, eye-catching, readable at small size."),
}


def _safe_name(s, n=40):
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", s or "").strip()
    s = re.sub(r"\s+", " ", s)
    return (s[:n].rstrip() or "preview")


def _openai_image(key, model, prompt, size):
    body = json.dumps({"model": model, "prompt": prompt, "size": size, "n": 1, "quality": "medium"}).encode()
    req = urllib.request.Request("https://api.openai.com/v1/images/generations", data=body, method="POST",
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("error", {}).get("message") or str(e)
        except Exception:
            msg = str(e)
        raise RuntimeError(f"OpenAI: {msg}") from e
    item = (data.get("data") or [{}])[0]
    if item.get("b64_json"):
        return base64.b64decode(item["b64_json"])
    if item.get("url"):
        with urllib.request.urlopen(item["url"], timeout=120) as r:
            return r.read()
    raise RuntimeError("OpenAI не вернул картинку")


def generate_previews(prompt, platforms, count, key, out_dir):
    """Генерирует count картинок для каждой площадки и подгоняет их точно под кадр (1080×1920 / 1280×720).
    Возвращает список {"file", "platform"}."""
    key = (key or "").strip()
    if not key:
        raise RuntimeError("Нужен ключ OpenAI API (platform.openai.com → API keys)")
    prompt = (prompt or "").strip()
    if not prompt:
        raise RuntimeError("Опиши, что должно быть на превью")
    os.makedirs(out_dir, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H-%M")
    base = _safe_name(prompt)
    files, total, k = [], len(platforms) * count, 0
    model_ok = None
    for pl in platforms:
        size, (w, h), hint = PLATFORMS[pl]
        for i in range(count):
            check_cancel()
            k += 1
            log(f"Рисую превью {k} из {total} ({'TikTok 9:16' if pl == 'tiktok' else 'YouTube 16:9'})…", (k - 1) / total)
            full = f"{hint}\n\n{prompt}"
            if count > 1:
                full += f"\n\n(Variant {i + 1} of {count}: make the composition clearly different from the other variants.)"
            png = None
            for model in ([model_ok] if model_ok else IMAGE_MODELS):
                try:
                    png = _openai_image(key, model, full, size)
                    model_ok = model
                    break
                except RuntimeError as e:
                    # нет доступа к модели — пробуем следующую; остальные ошибки сразу показываем
                    if model != IMAGE_MODELS[-1] and re.search(r"model|not found|does not exist|access", str(e), re.I):
                        log(f"Модель {model} недоступна на этом ключе — пробую другую")
                        continue
                    raise
            raw = os.path.join(out_dir, f".raw_{pl}_{i}.png")
            with open(raw, "wb") as f:
                f.write(png)
            dst = os.path.join(out_dir, f"{stamp} {base} — {'TikTok' if pl == 'tiktok' else 'YouTube'} {i + 1}.png")
            # заполнить кадр целиком (обрезая лишнее по краям), чтобы картинка встала в ролик без полей
            run_proc(["ffmpeg", "-v", "error", "-y", "-i", raw, "-vf",
                      f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", "-frames:v", "1", dst],
                     timeout=60)
            try:
                os.remove(raw)
            except OSError:
                pass
            files.append({"file": dst, "platform": pl})
            log(f"✓ {os.path.basename(dst)}")
    return files


def download_music(url, out_dir):
    """Скачивает звук из ролика (YouTube и другие сайты, которые понимает yt-dlp) в MP3 192 кбит/с."""
    import yt_dlp

    url = (url or "").strip()
    if not re.match(r"^https?://", url):
        raise RuntimeError("Вставь ссылку на ролик (https://…)")
    os.makedirs(out_dir, exist_ok=True)
    last = {"t": 0}

    def hook(d):
        check_cancel()
        if d.get("status") == "downloading" and time.time() - last["t"] > 0.7:
            last["t"] = time.time()
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            log(f"Скачиваю звук: {done / 1e6:.1f}" + (f" из {total / 1e6:.1f} МБ" if total else " МБ"),
                done / total if total else None)

    opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(out_dir, "%(title).120B.%(ext)s"),
        "noplaylist": True, "quiet": True, "no_warnings": True, "noprogress": True,
        "progress_hooks": [hook],
        "windowsfilenames": True,
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}],
    }
    log("Открываю ссылку…")
    from .downloader import extract_with_login
    try:
        info, _, opts = extract_with_login(opts, url)
    except yt_dlp.utils.DownloadError as e:
        raise RuntimeError(str(e).replace("ERROR: ", "")) from e
    with yt_dlp.YoutubeDL(opts) as ydl:
        if info.get("_type") in ("playlist", "multi_video"):
            raise RuntimeError("Это ссылка на плейлист или канал — вставь ссылку на одно видео")
        log(f"Скачиваю: {info.get('title') or url}")
        info = ydl.process_ie_result(info, download=True)
        path = os.path.splitext(ydl.prepare_filename(info))[0] + ".mp3"
    if not os.path.isfile(path):
        raise RuntimeError("Не получилось сохранить MP3")
    log("Готово: " + os.path.basename(path))
    return {"file": path, "title": info.get("title") or os.path.basename(path), "duration": info.get("duration")}
