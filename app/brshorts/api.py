"""Связь раздела с программой: main.py передаёт сюда всё, что начинается с /api/br/."""
import os

from . import make
from .auto import now
from .specs import TEMPLATES

UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui.js")


def info(data_dir, out_root=""):
    c = make.get_config(data_dir)
    c["out_now"] = make.out_base("", out_root)[0]
    c["all_templates"] = [{"id": k, "name": t["name"], "hint": t["hint"], "need_source": t["need_source"]} for k, t in TEMPLATES.items()]
    c["recent"] = [{k: h.get(k) for k in ("date", "channel", "topic", "file")} | {"template": TEMPLATES.get(h.get("template"), {}).get("name", "")}
                   for h in make._load(os.path.join(data_dir, "brshorts", "history.json"), [])[:12]]
    return c


def job(req, data_dir, settings, ai_model, a):
    """→ (ошибка или None, функция задачи)."""
    s = {k: (settings.get(k) or "").strip() for k in ("api_key", "eleven_key", "pixabay_key", "openai_key")}
    if not s["eleven_key"]:
        return {"error": "Нет ключа ElevenLabs — добавь его в ⚙ Настройках программы", "need_key": "eleven_key"}, None
    if not s["api_key"]:
        return {"error": "Нет ключа Claude — добавь его в ⚙ Настройках программы", "need_key": "api_key"}, None
    r = {k: str(req.get(k) or "") for k in ("channel", "template", "topic", "keys", "source", "thumb", "wish")}

    def run():
        res = make.make_short(r, data_dir, settings["output_dir"], s, ai_model)
        res.update(topic=r["topic"], keys=r["keys"], link=r["source"].strip() if r["source"].strip().startswith("http") else "")
        a.record(res, now().date().isoformat(), "вручную")
        return res
    return None, run


def auto(a, d):
    """Команды страницы «Автовыпуск»: a — автовыпуск, d — запрос. Возвращает (ответ, задача или None)."""
    act = d.get("action")
    try:
        if act == "set":
            a.set(d)
        elif act == "connect":
            a.connect(d.get("token"))
        elif act == "sheet":
            a.connect_sheet(d.get("link"))
        elif act == "test":
            if not a.tell("👋 Проверка связи: уведомления работают."):
                return {"error": "Сообщение не ушло: " + (a.note or "Telegram не подключён")}, None
        elif act == "edit":
            a.edit(d.get("items") or [])
        elif act in ("cancel", "restore"):
            a.cancel(str(d.get("id") or ""), act == "cancel")
            if a.gaps():
                a.start("brauto", a.fill)       # занято — заполнит фоновая проверка
        elif act in ("news_add", "news_del", "news_up"):
            {"news_add": a.queue_add, "news_del": a.queue_del, "news_up": a.queue_up}[act](str(d.get("id") or ""))
        elif act == "move":
            a.move(str(d.get("id") or ""), str(d.get("date") or ""), str(d.get("slot") or ""))
        elif act == "clear":
            a.clear()
        elif act == "keys":
            a.set_keys(d.get("text"))
        elif act == "approve":
            a.edit(d.get("items") or [])
            a.approve()
        elif act == "retake":
            k, m = a.keys(), str(d.get("mode") or "")
            if m not in ("text", "template", "topic", "bg", "cover"):
                return {"error": "Выбери, что переснять"}, None
            for f, n in [("api_key", "Claude")] + ([("openai_key", "OpenAI")] if m == "cover" else [] if m == "bg" else [("eleven_key", "ElevenLabs")]):
                if not k[f]:
                    return {"error": f"Нет ключа {n} — добавь его в ⚙ Настройках программы", "need_key": f}, None
            return None, lambda: a.retake(str(d.get("id") or ""), m, str(d.get("note") or ""))
        elif act in ("draft", "redo", "run"):
            k = a.keys()
            if not k["api_key"]:
                return {"error": "Нет ключа Claude — добавь его в ⚙ Настройках программы", "need_key": "api_key"}, None
            if act == "draft":
                return None, a.draft
            if act == "redo":
                return None, lambda: a.redo(ids=set(map(str, d.get("ids") or [])))
            if not k["eleven_key"]:
                return {"error": "Нет ключа ElevenLabs — добавь его в ⚙ Настройках программы", "need_key": "eleven_key"}, None
            day, slot = a.current()
            return None, lambda: a.run_slot(day, slot, force=True)
        else:
            return {"error": "неизвестная команда"}, None
    except RuntimeError as e:
        return {"error": str(e)}, None
    return a.view(), None
