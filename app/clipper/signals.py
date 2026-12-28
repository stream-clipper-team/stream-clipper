"""Посекундные сигналы по ВСЕМУ видео: громкость звука и активность чата."""
import json
import os
import re
import numpy as np
from .utils import log, popen, check_cancel, python_exe

SR = 16000

# Слова/эмоуты, которые обычно означают «что-то произошло»
REACTION_RE = re.compile(
    r"(kekw|lul|lmao|lol|omegalul|pog|poggers|pogchamp|wtf|omg|xd|ахах|хаха|ахаха|ору|жесть|"
    r"кек|лол|пхах|ебать|охуе|капец|вау|wow|clip|клип|😂|🤣|😱|💀|🔥|!!!|\?\?\?)",
    re.IGNORECASE,
)


def _auth_args():
    try:
        from .downloader import cli_auth_args
        return cli_auth_args()
    except Exception:
        return []


def _hdr(headers):
    h = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items() if k.lower() not in ("accept-encoding",))
    return ["-headers", h] if h else []


def audio_loudness(video_path: str | None, duration: float, url: str | None = None, direct: dict | None = None) -> np.ndarray:
    """Громкость (dBFS) каждой секунды. Звук читается потоком, поэтому влезают и 10-часовые стримы.
    Если передан url — звук берётся прямо со страницы (yt-dlp → ffmpeg), на диск ничего не пишется."""
    n_sec = int(np.ceil(duration))
    out = np.full(n_sec, -90.0, dtype=np.float32)
    feeder = None
    import tempfile
    errf = tempfile.TemporaryFile()  # что ответил ffmpeg — чтобы при ошибке было видно причину
    net = ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "20", "-rw_timeout", "30000000"]
    if direct and direct.get("url"):
        log("Слушаю звук прямо по ссылке, без скачивания…")
        src = [*net, *_hdr(direct.get("headers")), "-i", direct["url"]]
    elif url:
        log("Слушаю звук прямо по ссылке (через загрузчик)…")
        feeder = popen(
            [python_exe(), "-m", "yt_dlp", "-f", "wa[vcodec=none]/ba[vcodec=none]/wa/w",
             "-o", "-", "-N", "8", "--quiet", "--no-warnings", "--no-part", "--no-playlist", *_auth_args(), url],
            stdout=-1, stderr=-3,
        )
        src = ["-i", "pipe:0"]
    else:
        log("Анализирую звук по всему видео…")
        if not video_path or not os.path.exists(video_path):
            raise RuntimeError(f"Скачанный файл не найден: {video_path}")
        src = ["-i", video_path]
    proc = popen(
        ["ffmpeg", "-v", "error", "-err_detect", "ignore_err", "-fflags", "+discardcorrupt", *src,
         "-map", "0:a:0?", "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
        stdin=feeder.stdout if feeder else None, stdout=-1, stderr=errf,
    )
    if feeder:
        feeder.stdout.close()  # чтобы feeder получил сигнал, если ffmpeg завершится
    chunk = SR * 2  # 1 секунда s16le
    i = 0
    last_report = 0
    while i < n_sec:
        buf = proc.stdout.read(chunk)
        if not buf:
            break
        if len(buf) < chunk:  # из pipe могут прийти неполные куски — дочитываем
            while len(buf) < chunk:
                more = proc.stdout.read(chunk - len(buf))
                if not more:
                    break
                buf += more
        x = np.frombuffer(buf, dtype=np.int16).astype(np.float32) / 32768.0
        # громкость берём по самым громким 100-мс кускам секунды, а не по среднему — так лучше ловятся крики и взрывы
        frames = x[: len(x) // 1600 * 1600].reshape(-1, 1600) if len(x) >= 1600 else x.reshape(1, -1)
        rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
        out[i] = 20 * np.log10(np.percentile(rms, 90) + 1e-9)
        i += 1
        if i - last_report >= 300:
            log(f"Анализирую звук: {i // 60} из {n_sec // 60} мин", i / n_sec)
        if i % 60 == 0:
            check_cancel()
            last_report = i
    proc.kill()  # остаток звука не нужен
    proc.stdout.close()
    proc.wait()
    if feeder:
        feeder.kill()
        feeder.wait()
    tail = ""
    try:
        errf.seek(0)
        lines = [ln for ln in errf.read().decode("utf-8", "replace").splitlines() if ln.strip()]
        # одинаковые ошибки битых кусков не повторяем
        tail = " | ".join(list(dict.fromkeys(lines))[-3:])[:300]
    except Exception:
        pass
    finally:
        errf.close()
    if (url or direct) and i < n_sec * 0.9:
        raise RuntimeError(f"Звук по ссылке прочитался не полностью ({i // 60} из {n_sec // 60} мин)" + (f": {tail}" if tail else ""))
    if not url and not direct and i < max(10, n_sec * 0.5):
        raise RuntimeError(f"Звук из файла прочитался только на {i // 60} из {n_sec // 60} мин" +
                           (" — в файле нет звуковой дорожки" if (not tail or "does not contain any stream" in tail) else f" (ffmpeg: {tail})"))
    return out


def load_chat(chat_path: str):
    times, texts = [], []
    with open(chat_path, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            times.append(float(d["t"]))
            texts.append(d.get("msg", ""))
    return np.array(times), texts


def chat_signals(chat_path: str, duration: float, delay: float):
    """Возвращает (сообщений в секунду, реакций в секунду, сами сообщения)."""
    times, texts = load_chat(chat_path)
    n_sec = int(np.ceil(duration))
    rate = np.zeros(n_sec, dtype=np.float32)
    react = np.zeros(n_sec, dtype=np.float32)
    shifted = np.clip((times - delay).astype(int), 0, n_sec - 1)
    for s, txt in zip(shifted, texts):
        rate[s] += 1
        hits = len(REACTION_RE.findall(txt))
        if hits:
            react[s] += min(hits, 3)
        # капс тоже считается эмоцией
        letters = [c for c in txt if c.isalpha()]
        if len(letters) >= 4 and sum(c.isupper() for c in letters) / len(letters) > 0.7:
            react[s] += 0.5
    return rate, react, (times, texts)


def chat_snippet(chat, start: float, end: float, limit: int = 40) -> list[str]:
    times, texts = chat
    idx = np.where((times >= start) & (times <= end))[0]
    if len(idx) > limit:
        idx = idx[np.linspace(0, len(idx) - 1, limit).astype(int)]
    return [texts[i] for i in idx]
