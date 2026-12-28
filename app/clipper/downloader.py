"""Скачивание видео (yt-dlp) и чата (chat-downloader)."""
import json
import os
import re
from .utils import log, check_cancel, Cancelled


class UserFacingError(Exception):
    """Ошибка с понятным текстом для пользователя."""


def is_url(s: str) -> bool:
    return bool(re.match(r"^https?://", s.strip()))


_last = {"t": 0}

# ---------------- вход в YouTube для роликов 18+ / «войдите в аккаунт» ----------------
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, "data")
COOKIE_FILES = ("youtube_cookies.txt", "cookies.txt")
BROWSERS = ("firefox", "edge", "chrome", "brave", "opera", "chromium")
_AUTH = {"ok": None}          # какой способ входа уже сработал (чтобы не перебирать каждый раз)
_NEED_LOGIN = re.compile(r"sign in to confirm|confirm your age|age.restricted|inappropriate for some users|"
                         r"login required|members.only|join this channel|sign in to view|use --cookies", re.I)


def needs_login(err) -> bool:
    return bool(_NEED_LOGIN.search(str(err)))


def cookie_files():
    """cookies.txt с YouTube: сначала в папке data, потом свежие выгрузки расширения в «Загрузках»
    (оно сохраняет их как www.youtube.com_cookies.txt) — переносить файл руками не нужно."""
    import glob
    import time
    found = []
    for n in COOKIE_FILES:
        found.append(os.path.join(DATA, n))
    found += glob.glob(os.path.join(DATA, "*cookies*.txt"))
    dl = os.path.join(os.path.expanduser("~"), "Downloads")
    found += sorted(glob.glob(os.path.join(dl, "*cookies*.txt")), key=lambda p: -os.path.getmtime(p))
    out = []
    for p in found:
        try:
            if p in out or not os.path.isfile(p) or os.path.getsize(p) < 50:
                continue
            if time.time() - os.path.getmtime(p) > 180 * 86400 and not p.startswith(DATA):
                continue
            with open(p, encoding="utf-8", errors="ignore") as f:
                head = f.read(200000)
            if "youtube.com" in head:
                out.append(p)
        except OSError:
            pass
    return out


def auth_variants():
    """Способы войти в YouTube: файл cookies.txt в папке data, потом браузеры на этом компьютере."""
    out = []
    for p in cookie_files():
        n = os.path.basename(p)
        out.append(("файл " + n, {"cookiefile": p}, ["--cookies", p]))
    for b in BROWSERS:
        out.append(("браузер " + b.capitalize(), {"cookiesfrombrowser": (b,)}, ["--cookies-from-browser", b]))
    if _AUTH["ok"]:
        out.sort(key=lambda v: v[0] != _AUTH["ok"][0])
    return out


def cli_auth_args():
    """Для запусков yt-dlp из командной строки: тот же вход, что уже сработал."""
    return list(_AUTH["ok"][2]) if _AUTH["ok"] else []


LOGIN_HELP = ("Это видео 18+ (или только для вошедших), и войти в YouTube не получилось. Как исправить:\n"
              "1) Самое надёжное: расширение «Get cookies.txt LOCALLY» в Chrome или Edge → открой youtube.com (войдя в аккаунт "
              "с подтверждённым возрастом) → нажми расширение → Export. Файл сохранится в «Загрузки» — прога найдёт его сама, "
              "просто запусти нарезку ещё раз.\n"
              "2) Или войди в YouTube в Firefox. Chrome и Edge, пока открыты, не отдают вход другим программам "
              "(«Could not copy cookie database») — их надо полностью закрыть.\n"
              "Лучше отдельный Google-аккаунт, не основной.")


def extract_with_login(opts, url, download=False):
    """extract_info; если YouTube просит войти — пробуем вход через cookies-файл/браузеры."""
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=download)
            return info, (ydl.prepare_filename(info) if download else None), opts
    except yt_dlp.utils.DownloadError as e:
        if not needs_login(e):
            raise
        first = e
    for name, extra, _cli in auth_variants():
        check_cancel()
        o = dict(opts, **extra)
        log(f"Видео требует входа в YouTube — пробую войти через {name}…")
        try:
            with yt_dlp.YoutubeDL(o) as ydl:
                info = ydl.extract_info(url, download=download)
                _AUTH["ok"] = (name, extra, _cli)
                log(f"Вошла через {name} ✓")
                return info, (ydl.prepare_filename(info) if download else None), o
        except Cancelled:
            raise
        except Exception as e2:                       # нет браузера, файл блокирован, не вошёл — пробуем следующий
            log(f"  {name}: не вышло ({str(e2).replace('ERROR: ', '')[:90]})")
    raise UserFacingError(LOGIN_HELP) from first


def _hook(d):
    import time
    check_cancel()
    if d.get("status") == "downloading" and time.time() - _last["t"] > 0.7:
        _last["t"] = time.time()
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        done = d.get("downloaded_bytes") or 0
        speed = (d.get("speed") or 0) / 1e6
        if total:
            log(f"Скачиваю видео: {done / 1e6:.0f} из {total / 1e6:.0f} МБ ({speed:.1f} МБ/с)", done / total)
        else:
            log(f"Скачиваю видео: {done / 1e6:.0f} МБ ({speed:.1f} МБ/с)")


def _find_downloaded(work_dir, vid, duration):
    """Готовый файл этого видео в папке загрузок (после прошлой, в т.ч. неудачной, нарезки) — чтобы не качать заново."""
    if not vid or not os.path.isdir(work_dir):
        return None
    best = None
    for f in os.listdir(work_dir):
        if not f.startswith(vid + ".") or f.endswith((".part", ".ytdl", ".jsonl", ".json", ".temp")) or ".part-Frag" in f:
            continue
        if os.path.splitext(f)[1].lower() not in (".mp4", ".mkv", ".webm", ".ts", ".mov"):
            continue
        p = os.path.join(work_dir, f)
        if os.path.getsize(p) < 1_000_000:
            continue
        if duration:
            try:
                from .utils import probe_duration
                if abs(probe_duration(p) - float(duration)) > max(30.0, float(duration) * 0.03):
                    continue  # недокачанный/битый
            except Exception:
                continue
        if not best or os.path.getsize(p) > os.path.getsize(best):
            best = p
    return best


def download_video(url: str, work_dir: str, max_height: int = 1080) -> dict:
    import yt_dlp

    os.makedirs(work_dir, exist_ok=True)
    opts = {
        # если сайт отдаёт видео сразу со звуком (Kick, Twitch) — берём его одним потоком, без второго скачивания звука
        "format": (f"b[height<={max_height}][vcodec!=none][acodec!=none]/bv*[height<={max_height}]+ba/"
                   f"b[height<={max_height}]/b"),
        "merge_output_format": "mp4",
        "outtmpl": os.path.join(work_dir, "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        # Kick/Twitch рвут куски, если тянуть по 8 сразу — берём по 4, с повторами, и не склеиваем видео с дырами
        "concurrent_fragment_downloads": 4,
        "fragment_retries": 30,
        "retries": 15,
        "skip_unavailable_fragments": False,
        "socket_timeout": 40,
        "progress_hooks": [_hook],
        "noprogress": True,
    }
    log("Открываю ссылку…")
    try:
        info, _, opts = extract_with_login(opts, url)
    except yt_dlp.utils.DownloadError as e:
        raise RuntimeError(str(e).replace("ERROR: ", "")) from e
    with yt_dlp.YoutubeDL(opts) as ydl:
        if info.get("_type") in ("playlist", "multi_video"):
            raise UserFacingError("Это ссылка на канал или плейлист. Вставь ссылку на одно конкретное видео или запись стрима.")
        if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
            raise UserFacingError("Этот стрим ещё идёт (или не начался). Дождись окончания и вставь ссылку на запись.")
        vid = str(info.get("id") or "")
        old = _find_downloaded(work_dir, vid, info.get("duration"))
        if old:
            log(f"Это видео уже скачано раньше — беру с диска: {os.path.basename(old)}")
            path = old
        else:
            log(f"Скачиваю: {info.get('title') or url}")
            info = ydl.process_ie_result(info, download=True)
            path = ydl.prepare_filename(info)
            if not os.path.exists(path):
                path = os.path.splitext(path)[0] + ".mp4"
            if not os.path.exists(path):
                path = _find_downloaded(work_dir, vid, None) or path
    if not os.path.exists(path):
        raise RuntimeError(f"Видео скачалось, но файла нет на месте ({os.path.basename(path)}). Попробуй ещё раз.")
    try:
        from .utils import probe_duration
        got, want = probe_duration(path), float(info.get("duration") or 0)
        if want and got < want * 0.9:
            raise RuntimeError(f"Видео скачалось не полностью ({int(got // 60)} из {int(want // 60)} мин) — сайт обрывал загрузку. Попробуй ещё раз.")
    except RuntimeError:
        raise
    except Exception:
        pass
    log(f"Готово: {path}")
    return {
        "path": path,
        "id": info.get("id"),
        "title": info.get("title") or "video",
        "duration": info.get("duration"),
        "url": url,
    }


def _ydl_opts(max_height):
    return {
        # dash-манифесты ffmpeg по кускам читать не умеет — берём обычные http/hls потоки
        "format": (f"bv*[height<={max_height}][protocol!*=dash]+ba[protocol!*=dash]/"
                   f"b[height<={max_height}][protocol!*=dash]/b[protocol!*=dash]/b"),
        "noplaylist": True, "quiet": True, "no_warnings": True,
    }


def resolve_remote(url: str, max_height: int = 1080) -> dict:
    """Узнаёт прямые ссылки на видео- и аудиопоток, ничего не скачивая."""
    import yt_dlp
    try:
        info, _, _o = extract_with_login(_ydl_opts(max_height), url)
    except yt_dlp.utils.DownloadError as e:
        raise RuntimeError(str(e).replace("ERROR: ", "")) from e
    if info.get("_type") in ("playlist", "multi_video"):
        raise UserFacingError("Это ссылка на канал или плейлист. Вставь ссылку на одно конкретное видео или запись стрима.")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise UserFacingError("Этот стрим ещё идёт (или не начался). Дождись окончания и вставь ссылку на запись.")
    fmts = info.get("requested_formats")
    if fmts and len(fmts) >= 2:
        v, a = fmts[0], fmts[1]
        video = {"url": v["url"], "headers": v.get("http_headers") or {}, "width": v.get("width"), "height": v.get("height")}
        audio = {"url": a["url"], "headers": a.get("http_headers") or {}}
    else:
        f = fmts[0] if fmts else info
        if not f.get("url"):
            raise RuntimeError("Не удалось получить прямую ссылку на поток")
        video = {"url": f["url"], "headers": f.get("http_headers") or {}, "width": f.get("width"), "height": f.get("height")}
        audio = None
    proto = (fmts[0] if fmts else info).get("protocol", "")
    if "dash" in proto or "f4m" in proto or "ism" in proto:
        raise RuntimeError(f"Сайт отдаёт поток в формате {proto}, без скачивания с ним не работаю")
    # для поиска моментов по звуку хватит самого лёгкого потока со звуком (у Kick/Twitch звук только внутри видео)
    scan = None
    try:
        cands = [f for f in info.get("formats") or [] if f.get("url") and (f.get("acodec") or "none") != "none"
                 and not any(x in (f.get("protocol") or "") for x in ("dash", "f4m", "ism"))]
        if cands:
            f = min(cands, key=lambda f: ((f.get("vcodec") or "none") != "none", f.get("tbr") or f.get("height") or 1e9))
            scan = {"url": f["url"], "headers": f.get("http_headers") or {}}
    except Exception:
        scan = None
    return {
        "remote": True, "id": info.get("id"), "title": info.get("title") or "video",
        "duration": info.get("duration"), "url": url, "video": video, "audio": audio,
        "audio_scan": scan or audio, "extractor": info.get("extractor_key", ""),
    }


def download_chat(url: str, work_dir: str, video_id: str, duration: float | None = None,
                  stall_timeout: float = 40.0) -> str | None:
    """Чат записи стрима (YouTube и др.). Возвращает путь к .jsonl или None.
    Работает в отдельном потоке: если чат молчит дольше stall_timeout секунд — бросаем его и идём дальше."""
    import threading
    import time

    if "twitch.tv" in url:
        log("Чат Twitch сейчас недоступен — ищу моменты по звуку и речи")
        return None
    out = os.path.join(work_dir, f"{video_id}.chat.jsonl")
    if os.path.exists(out) and os.path.getsize(out) > 0:
        return out
    try:
        from chat_downloader import ChatDownloader
    except ImportError:
        return None

    os.makedirs(work_dir, exist_ok=True)
    st = {"n": 0, "last": time.time(), "done": False, "err": None, "stop": False, "t": 0.0}

    def worker():
        try:
            chat = ChatDownloader().get_chat(url, message_types=["text_message"])
            with open(out, "w", encoding="utf-8") as f:
                for m in chat:
                    if st["stop"]:
                        return
                    t = m.get("time_in_seconds")
                    if t is None or t < 0:
                        continue
                    f.write(json.dumps({"t": t, "msg": m.get("message", "")}, ensure_ascii=False) + "\n")
                    st["n"] += 1
                    st["t"] = t
                    st["last"] = time.time()
        except Exception as e:  # у обычных видео чата нет — это нормально
            st["err"] = e
        finally:
            st["done"] = True

    log("Читаю чат стрима (если он есть)…")
    threading.Thread(target=worker, daemon=True).start()
    shown = 0
    while not st["done"]:
        time.sleep(0.5)
        try:
            check_cancel()
        except Cancelled:
            st["stop"] = True
            raise
        if time.time() - st["last"] > stall_timeout:
            st["stop"] = True
            log("Чат не отвечает — продолжаю без него" if st["n"] == 0
                else f"Чат перестал отвечать — использую {st['n']} сообщений")
            break
        if st["n"] - shown >= 2000:
            shown = st["n"]
            log(f"Читаю чат: {st['n']} сообщений (до {int(st['t'] // 60)} мин)",
                min(1.0, st["t"] / duration) if duration else None)
    if st["err"] is not None and st["n"] == 0:
        log("Чата нет — ищу моменты по звуку и речи")
        return None
    if st["n"]:
        log(f"Сообщений в чате: {st['n']}")
        return out
    return None
