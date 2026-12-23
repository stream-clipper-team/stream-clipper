"""Telegram: уведомления, готовые ролики и кнопки утверждения плана."""
import json
import os
import urllib.error
import urllib.request
import uuid


class TgError(RuntimeError):
    pass


def call(token, method, timeout=60, files=None, **p):
    url = f"https://api.telegram.org/bot{token}/{method}"
    if files:
        b, body = uuid.uuid4().hex, b""
        for k, v in p.items():
            body += f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}\r\n".encode()
        for k, path in files.items():
            with open(path, "rb") as f:
                body += f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"video.mp4\"\r\nContent-Type: video/mp4\r\n\r\n".encode() + f.read() + b"\r\n"
        body, ct = body + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"
    else:
        body, ct = json.dumps(p, ensure_ascii=False).encode(), "application/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers={"Content-Type": ct}), timeout=timeout) as r:
            return json.loads(r.read().decode())["result"]
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("description", "")
        except ValueError:
            msg = ""
        raise TgError(f"Telegram {e.code}: {msg}") from None   # адрес с токеном в журнал не попадает
    except Exception as e:
        raise TgError(f"Telegram недоступен: {type(e).__name__}") from None


def text(cfg, s, buttons=None):
    if not (cfg.get("tg_token") and cfg.get("tg_chat")):
        return False
    p = {"chat_id": cfg["tg_chat"], "text": s[:4000], "disable_web_page_preview": True}
    if buttons:
        p["reply_markup"] = {"inline_keyboard": buttons}
    call(cfg["tg_token"], "sendMessage", **p)
    return True


def video(cfg, path, caption):
    if not (cfg.get("tg_token") and cfg.get("tg_chat")):
        return False
    if os.path.getsize(path) > 49 * 1024 * 1024:   # предел Telegram для ботов — 50 МБ
        return text(cfg, caption + "\n\nФайл больше 50 МБ, он лежит на компьютере:\n" + path)
    call(cfg["tg_token"], "sendVideo", timeout=600, files={"video": path}, chat_id=str(cfg["tg_chat"]), caption=caption[:1000], supports_streaming="true", width="1080", height="1920")
    return True
