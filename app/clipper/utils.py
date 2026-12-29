import json
import os
import re
import subprocess
import sys
import threading
import time

_t0 = time.time()
_listeners = []
cancel_event = threading.Event()


class Cancelled(Exception):
    pass


def check_cancel():
    if cancel_event.is_set():
        raise Cancelled("Остановлено пользователем")


def add_log_listener(fn):
    _listeners.append(fn)


def remove_log_listener(fn):
    if fn in _listeners:
        _listeners.remove(fn)


def log(msg: str, progress: float | None = None):
    """msg — текст для пользователя; progress — 0..1 для текущего этапа (необязательно)."""
    line = f"[{time.time() - _t0:7.1f}s] {msg}"
    try:
        print(line, file=sys.stderr, flush=True)
    except Exception:
        pass
    for fn in list(_listeners):
        try:
            fn(msg, progress)
        except TypeError:
            fn(msg)
        except Exception:
            pass
    check_cancel()


def _no_window():
    return {"creationflags": 0x08000000} if os.name == "nt" else {}  # CREATE_NO_WINDOW


def run(cmd, **kw):
    kw.setdefault("check", True)
    return subprocess.run(cmd, **_no_window(), **kw)


def popen(cmd, **kw):
    p = subprocess.Popen(cmd, **_no_window(), **kw)
    _active.add(p)
    return p


_active = set()


def kill_all():
    """Добить все запущенные ffmpeg/yt-dlp (при закрытии окна)."""
    for p in list(_active):
        try:
            p.kill()
        except Exception:
            pass


def run_proc(cmd, timeout=None, cwd=None):
    """Запуск ffmpeg с ограничением по времени и реакцией на «Стоп». Возвращает stdout (bytes).
    Бросает TimeoutError, если процесс завис, и RuntimeError с текстом ошибки ffmpeg."""
    import time
    p = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd)
    t0 = time.time()
    try:
        while True:
            try:
                out, err = p.communicate(timeout=1)
                break
            except subprocess.TimeoutExpired:
                if cancel_event.is_set():
                    p.kill()
                    p.communicate()
                    raise Cancelled("Остановлено пользователем")
                if timeout and time.time() - t0 > timeout:
                    p.kill()
                    p.communicate()
                    raise TimeoutError(f"процесс не ответил за {int(timeout)} с")
    finally:
        _active.discard(p)
    if p.returncode != 0:
        raise RuntimeError("ffmpeg: " + (err or b"").decode("utf-8", "replace")[-400:])
    return out


def python_exe() -> str:
    """Консольный python рядом с текущим (pythonw не годится для передачи данных через pipe)."""
    d = os.path.dirname(sys.executable)
    for n in ("python.exe", "python3", "python"):
        p = os.path.join(d, n)
        if os.path.isfile(p):
            return p
    return sys.executable


def install_ca():
    """Добавляет сертификаты certifi к системным: на некоторых Windows без этого Python не может
    проверить сертификат GitHub (CERTIFICATE_VERIFY_FAILED), хотя браузер открывает его нормально."""
    import ssl
    try:
        import certifi
    except ImportError:
        return
    base = ssl.create_default_context

    def ctx(*a, **k):
        c = base(*a, **k)
        try:
            c.load_verify_locations(certifi.where())
        except Exception:
            pass
        return c
    ssl._create_default_https_context = ctx


def is_remote(src) -> bool:
    return isinstance(src, str) and src.startswith(("http://", "https://"))


_HLS_CACHE = {}


def _fetch_text(url, headers=None):
    import urllib.request
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def hls_segments(url, headers=None):
    """Куски HLS-записи: [(начало, длительность, абсолютная ссылка)]."""
    from urllib.parse import urljoin
    text = _fetch_text(url, headers)
    base = url
    if "#EXT-X-STREAM-INF" in text:
        lines = text.splitlines()
        best = None
        for i, ln in enumerate(lines):  # самый лёгкий вариант
            if ln.startswith("#EXT-X-STREAM-INF") and i + 1 < len(lines):
                import re
                m = re.search(r"BANDWIDTH=(\d+)", ln)
                bw = int(m.group(1)) if m else 1 << 40
                if best is None or bw < best[0]:
                    best = (bw, urljoin(url, lines[i + 1].strip()))
        if best:
            base = best[1]
            text = _fetch_text(base, headers)
    segs, t, d = [], 0.0, 0.0
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith("#EXTINF"):
            try:
                d = float(ln.split(":", 1)[1].split(",")[0])
            except ValueError:
                d = 0.0
        elif ln and not ln.startswith("#"):
            segs.append((t, d, urljoin(base, ln).replace("-unmuted.", "-muted.")))
            t += d
    return segs


def hls_window(url, start, dur, headers=None):
    """HLS (Twitch, Kick…): вместо перемотки внутри потока собираем маленький плейлист только из
    нужных кусков. Возвращает (путь к локальному .m3u8, сдвиг внутри первого куска)."""
    import tempfile
    from urllib.parse import urljoin
    text = _HLS_CACHE.get(url)
    if text is None:
        text = _fetch_text(url, headers)
        url_base = url
        if "#EXT-X-STREAM-INF" in text:  # мастер-плейлист — берём первый вариант
            lines = text.splitlines()
            for i, ln in enumerate(lines):
                if ln.startswith("#EXT-X-STREAM-INF") and i + 1 < len(lines):
                    sub_url = urljoin(url, lines[i + 1].strip())
                    text = _fetch_text(sub_url, headers)
                    url_base = sub_url
                    break
        _HLS_CACHE[url] = text
        _HLS_CACHE[url + "#base"] = url_base
    base = _HLS_CACHE[url + "#base"]

    def absolute(u):
        u = urljoin(base, u.strip())
        return u.replace("-unmuted.", "-muted.")  # заглушённые Twitch куски

    header, segs, t, pending, pending_d = [], [], 0.0, [], 0.0
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        if ln.startswith("#EXT-X-MAP") or ln.startswith("#EXT-X-KEY"):
            import re
            ln = re.sub(r'URI="([^"]+)"', lambda m: f'URI="{absolute(m.group(1))}"', ln)
            (header if not segs else pending).append(ln)
        elif ln.startswith("#EXTINF"):
            d = float(ln.split(":", 1)[1].split(",")[0])
            pending.append(ln)
            pending_d = d
        elif ln.startswith("#EXT-X-ENDLIST") or ln.startswith("#EXT-X-PROGRAM-DATE-TIME") or ln.startswith("#EXT-X-DISCONTINUITY-SEQ"):
            continue
        elif ln.startswith("#"):
            if not segs and not pending:
                header.append(ln)
        else:
            segs.append((t, pending_d, pending + [absolute(ln)]))
            t += pending_d
            pending = []
    if not segs:
        raise RuntimeError("Пустой HLS-плейлист")
    end = start + dur
    chosen = [s for s in segs if s[0] + s[1] > start and s[0] < end]
    if not chosen:
        chosen = segs[-1:]
    first_t = chosen[0][0]
    hdr = [h for h in header if not h.startswith("#EXT-X-MEDIA-SEQUENCE") and not h.startswith("#EXT-X-PLAYLIST-TYPE")]
    out = ["#EXTM3U"] + [h for h in hdr if h != "#EXTM3U"] + ["#EXT-X-PLAYLIST-TYPE:VOD", "#EXT-X-MEDIA-SEQUENCE:0"]
    for _, _, lines in chosen:
        out += lines
    out.append("#EXT-X-ENDLIST")
    fd, path = tempfile.mkstemp(prefix="sc_", suffix=".m3u8")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    return path, max(0.0, start - first_t)


_HLS_EXTRA = None


def hls_extra_args() -> list:
    """Новые ffmpeg (7.1+) отказываются брать HLS-куски без «правильного» расширения (у Kick такие есть) — разрешаем."""
    global _HLS_EXTRA
    if _HLS_EXTRA is None:
        _HLS_EXTRA = []
        try:
            h = run(["ffmpeg", "-hide_banner", "-h", "demuxer=hls"], capture_output=True, timeout=20).stdout.decode("utf-8", "replace")
            if "allowed_segment_extensions" in h:
                _HLS_EXTRA += ["-allowed_segment_extensions", "ALL"]
            if "extension_picky" in h:
                _HLS_EXTRA += ["-extension_picky", "0"]
        except Exception:
            pass
    return list(_HLS_EXTRA)


_SEG_CACHE = {}   # url плейлиста → (время, куски)
_WIN_CACHE = {}   # (плейлист, первый, последний кусок) → локальный .ts


def _hls_dir():
    import tempfile
    d = os.path.join(tempfile.gettempdir(), "contentfarm_hls")
    os.makedirs(d, exist_ok=True)
    return d


def hls_cleanup():
    """Удалить куски прошлых нарезок (вызывается в начале новой)."""
    import shutil
    _WIN_CACHE.clear()
    _SEG_CACHE.clear()
    shutil.rmtree(_hls_dir(), ignore_errors=True)


def _fetch_seg(u, headers=None):
    import time
    import urllib.request
    hdr = {k: v for k, v in (headers or {}).items() if k.lower() not in ("accept-encoding",)}
    hdr.setdefault("User-Agent", "Mozilla/5.0")
    err = None
    for attempt in range(8):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=hdr), timeout=40) as r:
                want = int(r.headers.get("Content-Length") or 0)
                data = r.read()
            if want and len(data) < want:
                raise IOError(f"кусок оборвался ({len(data)} из {want})")
            if len(data) < 2000 and data[:1] != b"G":
                raise IOError("вместо куска пришла ошибка")
            return data
        except Exception as e:
            err = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Не скачался кусок видео: {str(err)[:120]}")


def hls_local_window(url, start, dur, headers=None):
    """Нужный отрезок HLS-записи (Kick, Twitch) скачиваем сами — целыми кусками, с повторами — в локальный .ts.
    Так не мешают ни обрывы на CDN, ни заставка с другого сервера, ни строгость новых ffmpeg к ссылкам.
    Возвращает (путь, сдвиг от начала файла) или None, если поток так не взять (шифрованный/fMP4)."""
    import concurrent.futures as cf
    import time
    from collections import Counter
    from urllib.parse import urlparse
    c = _SEG_CACHE.get(url)
    if not c or time.time() - c[0] > 1800:
        text = _fetch_text(url, headers)
        if "#EXT-X-KEY" in text or "#EXT-X-MAP" in text:
            _SEG_CACHE[url] = (time.time(), None)
        else:
            _SEG_CACHE[url] = (time.time(), hls_segments(url, headers) if "#EXT-X-STREAM-INF" in text else _parse_media(url, text))
        c = _SEG_CACHE[url]
    segs = c[1]
    if not segs:
        return None
    main_host = Counter(urlparse(x[2]).netloc for x in segs).most_common(1)[0][0]
    end = start + dur
    idx = [k for k, x in enumerate(segs) if x[0] + x[1] > start and x[0] < end and urlparse(x[2]).netloc == main_host]
    if not idx:
        idx = [k for k, x in enumerate(segs) if urlparse(x[2]).netloc == main_host][-1:]
    key = (url.split("?")[0], idx[0], idx[-1])
    path = _WIN_CACHE.get(key)
    if not path or not os.path.exists(path):
        with cf.ThreadPoolExecutor(4) as ex:
            parts = list(ex.map(lambda k: _fetch_seg(segs[k][2], headers), idx))
        import tempfile
        fd, path = tempfile.mkstemp(prefix="win_", suffix=".ts", dir=_hls_dir())
        with os.fdopen(fd, "wb") as f:
            for p_ in parts:
                f.write(p_)
        _WIN_CACHE[key] = path
    return path, max(0.0, start - segs[idx[0]][0])


def _parse_media(url, text):
    from urllib.parse import urljoin
    segs, t, d = [], 0.0, 0.0
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith("#EXTINF"):
            try:
                d = float(ln.split(":", 1)[1].split(",")[0])
            except ValueError:
                d = 0.0
        elif ln and not ln.startswith("#"):
            segs.append((t, d, urljoin(url, ln).replace("-unmuted.", "-muted.")))
            t += d
    return segs


def ff_input(src, start=None, headers=None, dur=None) -> list:
    """Аргументы ffmpeg для одного входа: локальный файл или ссылка (с переподключением и заголовками)."""
    args = []
    if is_remote(src) and ".m3u8" in src.split("?")[0] and start is not None and dur:
        try:
            got = hls_local_window(src, start, dur, headers)
        except Exception as e:
            log(f"Куски видео не скачались сами ({str(e)[:100]}) — пробую через ffmpeg")
            got = None
        if got:
            return ["-ss", f"{got[1]:.2f}", "-i", got[0]]
        local, offset = hls_window(src, start, dur, headers)
        # куски берёт вложенный http-клиент ffmpeg; CDN Twitch/Kick заголовков не требуют
        return ["-protocol_whitelist", "file,http,https,tcp,tls,crypto", *hls_extra_args(), "-ss", f"{offset:.2f}", "-i", local]
    if is_remote(src):
        args += ["-reconnect", "1", "-reconnect_on_network_error", "1", "-reconnect_delay_max", "5",
                 "-rw_timeout", "30000000"]
        if headers:
            args += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
    if start is not None:
        args += ["-ss", f"{max(0.0, start):.2f}"]
    return args + ["-i", src]


def probe_duration(path: str) -> float:
    out = run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
        capture_output=True,
    ).stdout.decode("utf-8", "replace")
    return float(json.loads(out)["format"]["duration"])


def fmt_ts(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 3600:d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def safe_name(s: str, maxlen: int = 60) -> str:
    s = re.sub(r"[^\w\s\-]", "", s, flags=re.UNICODE).strip()
    s = re.sub(r"\s+", "_", s)
    return s[:maxlen] or "clip"


def service_dir(folder):
    """Скрытая папка «_служебное» рядом с роликами: тексты субтитров для правки клипа и т.п. — чтобы не мешали в папке."""
    d = os.path.join(folder, "_служебное")
    new = not os.path.isdir(d)
    os.makedirs(d, exist_ok=True)
    if new and os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(d, 0x2)  # скрытая
        except Exception:
            pass
    return d
