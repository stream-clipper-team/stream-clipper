"""Telegram: только уведомления и кнопки утверждения плана. Ролики остаются в папке на компьютере."""
import json
import urllib.error
import urllib.request


class TgError(RuntimeError):
    pass


def call(token, method, timeout=60, **p):
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = json.dumps(p, ensure_ascii=False).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}), timeout=timeout) as r:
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
