"""ИИ-оценка кандидатов: читает, что говорили и что писал чат, ставит оценку, придумывает название
и уточняет границы клипа. Нужен ANTHROPIC_API_KEY; без него шаг просто пропускается."""
import json
import os
import re
from .utils import log, fmt_ts

PROMPT = """Ты — опытный клипмейкер стримов. Ниже кандидаты в клипы из одного видео «{title}».
Для каждого есть: время, что говорил стример (расшифровка) и что писал чат.

Оцени каждого кандидата по шкале 1-10: насколько это зайдёт как отдельный короткий клип
(смешно, эпично, неожиданно, эмоционально, кринж, сильная реакция, законченная мысль/история).
Скучные куски, технические паузы, чтение доната без реакции — низкая оценка.

Также:
- придумай короткое цепляющее название клипа (до 60 символов, на языке стрима);
- придумай текст-хук для первых 3 секунд ролика: интригующая фраза до 40 символов на языке стрима
  (например «Он не ожидал такого…»), без хэштегов и эмодзи;
- при необходимости сдвинь границы (start/end в секундах от начала видео) так, чтобы клип
  начинался с завязки и заканчивался после панчлайна/реакции. Держись в пределах окна кандидата.

Ответь ТОЛЬКО JSON-массивом без пояснений:
[{{"id": 0, "score": 7, "title": "...", "hook": "...", "start": 123.0, "end": 160.0, "reason": "кратко почему"}}]

Кандидаты:
{items}
"""


def rerank(moments, video_title, model):
    if not os.getenv("ANTHROPIC_API_KEY"):
        log("ANTHROPIC_API_KEY не задан — ИИ-оценку пропускаю, использую только сигналы")
        return moments
    try:
        import anthropic
    except ImportError:
        log("Пакет anthropic не установлен — ИИ-оценку пропускаю")
        return moments

    items = []
    for i, m in enumerate(moments):
        items.append(
            f"### id={i}  окно {m.start:.0f}–{m.end:.0f} c ({fmt_ts(m.start)}–{fmt_ts(m.end)}), "
            f"сигналы: {', '.join(m.reasons) or 'всплеск'}\n"
            f"Речь: {m.transcript[:1500] or '(нет расшифровки)'}\n"
            f"Чат: {' | '.join(m.chat[:40])[:1200] or '(нет чата)'}\n"
        )
    log(f"Отдаю {len(moments)} кандидатов ИИ на оценку…")
    client = anthropic.Anthropic()
    resp = client.messages.create(
        model=model,
        max_tokens=min(16000, 1200 + 140 * len(moments)),  # 60 кандидатов не влезали в 4000 — ответ обрывался
        messages=[{"role": "user", "content": PROMPT.format(title=video_title, items="\n".join(items))}],
    )
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    data = None
    match = re.search(r"\[.*\]", text, re.S)
    if match:
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            data = None
    if data is None:  # ответ оборвался или с мусором — забираем все целые {…} по отдельности
        data = []
        for obj in re.findall(r"\{[^{}]*\}", text, re.S):
            try:
                data.append(json.loads(obj))
            except json.JSONDecodeError:
                pass
    if not data:
        log("ИИ вернул неожиданный ответ — оставляю порядок по сигналам")
        return moments
    log(f"ИИ оценил кандидатов: {len(data)} из {len(moments)}")

    for d in data:
        i = d.get("id")
        if not isinstance(i, int) or not (0 <= i < len(moments)):
            continue
        m = moments[i]
        m.llm_score = float(d.get("score", 0))
        m.title = (d.get("title") or "").strip()
        m.llm_reason = d.get("reason", "")
        m.hook = (d.get("hook") or "").strip()
        s, e = d.get("start"), d.get("end")
        if isinstance(s, (int, float)) and isinstance(e, (int, float)):
            lo, hi = m.start - 15, m.end + 15  # не даём уехать далеко от окна
            s, e = max(lo, float(s)), min(hi, float(e))
            if 8 <= e - s <= 180:
                m.start, m.end = max(0.0, s), e
    return moments
