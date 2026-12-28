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


def _hls_feeder(segs, headers, proc_stdin, stats, workers=4):
    """Качаем куски HLS по очереди (несколько сразу), каждый — целиком и с повторами, и отдаём ffmpeg по порядку.
    ffmpeg сам HLS не читает: у Kick обрываются куски и есть ссылки без расширения, новые ffmpeg такие отвергают."""
    import concurrent.futures as cf
    import time
    import urllib.request
    hdr = {k: v for k, v in (headers or {}).items() if k.lower() not in ("accept-encoding",)}
    hdr.setdefault("User-Agent", "Mozilla/5.0")

    def get(u):
        for attempt in range(6):
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers=hdr), timeout=40) as r:
                    want = int(r.headers.get("Content-Length") or 0)
                    data = r.read()
                if want and len(data) < want:
                    raise IOError(f"кусок оборвался ({len(data)} из {want})")
                if data[:1] != b"G" and len(data) < 2000:
                    raise IOError("вместо куска пришла ошибка")
                return data
            except Exception as e:
                err = e
                time.sleep(1.5 * (attempt + 1))
        stats["bad"] += 1
        stats["err"] = str(err)[:120]
        return b""
    try:
        with cf.ThreadPoolExecutor(workers) as ex:
            futs = []
            it = iter(segs)
            for _ in range(workers * 2):
                seg = next(it, None)
                if seg:
                    futs.append(ex.submit(get, seg[2]))
            while futs:
                data = futs.pop(0).result()
                seg = next(it, None)
                if seg:
                    futs.append(ex.submit(get, seg[2]))
                if stats.get("stop"):
                    break
                if data:
                    proc_stdin.write(data)
                stats["done"] += 1
    except (BrokenPipeError, OSError, ValueError):
        pass
    finally:
        try:
            proc_stdin.close()
        except Exception:
            pass


def audio_loudness(video_path: str | None, duration: float, url: str | None = None, direct: dict | None = None) -> np.ndarray:
    """Громкость (dBFS) каждой секунды. Звук читается потоком, поэтому влезают и 10-часовые стримы.
    Если передан url — звук берётся прямо со страницы (yt-dlp → ffmpeg), на диск ничего не пишется."""
    n_sec = int(np.ceil(duration))
    out = np.full(n_sec, -90.0, dtype=np.float32)
    feeder = None
    import tempfile
    errf = tempfile.TemporaryFile()  # что ответил ffmpeg — чтобы при ошибке было видно причину
    net = ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "20", "-rw_timeout", "30000000"]
    hls = None
    if direct and direct.get("url") and ".m3u8" in direct["url"].split("?")[0]:
        from .utils import hls_segments
        segs = hls_segments(direct["url"], direct.get("headers"))
        if not segs:
            raise RuntimeError("пустой плейлист")
        # заставка в начале (у Kick — с другого сервера и с другим звуком) ломает декодер, если склеить её с записью
        from collections import Counter
        from urllib.parse import urlparse
        main_host = Counter(urlparse(x[2]).netloc for x in segs).most_common(1)[0][0]
        lead = 0
        while lead < len(segs) and urlparse(segs[lead][2]).netloc != main_host:
            lead += 1
        start_sec = int(round(segs[lead][0])) if lead < len(segs) else 0
        segs = [x for x in segs if urlparse(x[2]).netloc == main_host]
        log(f"Слушаю звук прямо по ссылке, без скачивания (кусков: {len(segs)})…")
        hls = {"segs": segs, "done": 0, "bad": 0, "err": "", "start": start_sec}
        src = ["-f", "mpegts", "-i", "pipe:0"]
    elif direct and direct.get("url"):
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
        stdin=feeder.stdout if feeder else (-1 if hls else None), stdout=-1, stderr=errf,
    )
    hls_thread = None
    if hls:
        import threading
        hls_thread = threading.Thread(target=_hls_feeder, args=(hls["segs"], direct.get("headers"), proc.stdin, hls), daemon=True)
        hls_thread.start()
    if feeder:
        feeder.stdout.close()  # чтобы feeder получил сигнал, если ffmpeg завершится
    chunk = SR * 2  # 1 секунда s16le
    i = min(n_sec, hls["start"]) if hls else 0  # пропущенная заставка — тишина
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
        if i - last_report >= 300:  # раз в 5 минут звука пишем в журнал, что работа идёт
            log(f"Анализирую звук: {i // 60} из {n_sec // 60} мин", i / n_sec)
            last_report = i
        if i % 60 == 0:
            check_cancel()
    if hls:
        hls["stop"] = True
        if hls["bad"]:
            log(f"Кусков не скачалось: {hls['bad']} из {len(hls['segs'])} ({hls['err']}) — там будет тишина")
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
