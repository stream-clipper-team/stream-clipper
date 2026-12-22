"""Тексты для случайных вариаций: хук в начале (вопрос или интрига) и надпись в конце.
Если есть ключ Anthropic — придумывает ИИ по тексту видео, иначе берёт из готовых наборов.
Языки наборов: португальский, русский, английский, испанский."""
import json
import os
import random
import re

from .utils import log

HOOKS = {
    "pt": [
        "Você esperava por isso?", "Espera até o final…", "Ninguém acreditou nisso", "Olha o que aconteceu aqui",
        "Isso foi real?", "Ele não sabia o que vinha", "Repara no detalhe", "Você faria o mesmo?",
        "O final é surreal", "Como isso aconteceu?", "Ninguém estava preparado", "Isso mudou tudo",
        "Assiste até o fim", "Qual seria sua reação?", "Não pisca", "Foi sorte ou talento?",
        "O momento que ninguém viu", "Isso não é normal…",
    ],
    "ru": [
        "Ты ожидал такого?", "Досмотри до конца…", "Никто в это не поверил", "Смотри, что случилось",
        "Это вообще реально?", "Он не знал, что будет дальше", "Обрати внимание на детали", "А ты бы так смог?",
        "Концовка просто нереальная", "Как это вообще произошло?", "К такому никто не был готов", "Это изменило всё",
        "Смотри до самого конца", "Какой была бы твоя реакция?", "Не моргай", "Удача или талант?",
        "Момент, который никто не заметил", "Это ненормально…",
    ],
    "en": [
        "Did you expect this?", "Wait for the end…", "Nobody believed this", "Look what happened here",
        "Was this even real?", "He had no idea what was coming", "Watch the details", "Would you do the same?",
        "The ending is unreal", "How did this happen?", "No one was ready for this", "This changed everything",
        "Watch till the end", "What would your reaction be?", "Don't blink", "Luck or skill?",
        "The moment nobody noticed", "This isn't normal…",
    ],
    "es": [
        "¿Esperabas esto?", "Espera hasta el final…", "Nadie lo creyó", "Mira lo que pasó aquí",
        "¿Esto fue real?", "No sabía lo que venía", "Fíjate en el detalle", "¿Tú harías lo mismo?",
        "El final es increíble", "¿Cómo pasó esto?", "Nadie estaba preparado", "Esto lo cambió todo",
        "Míralo hasta el final", "¿Cuál sería tu reacción?", "No parpadees", "¿Suerte o talento?",
        "El momento que nadie vio", "Esto no es normal…",
    ],
    "pl": [
        "Spodziewałeś się tego?", "Poczekaj do końca…", "Nikt w to nie uwierzył", "Zobacz, co się tu stało",
        "Czy to w ogóle było prawdziwe?", "Nie wiedział, co go czeka", "Zwróć uwagę na szczegóły", "Zrobiłbyś to samo?",
        "Końcówka jest nierealna", "Jak to się stało?", "Nikt nie był na to gotowy", "To zmieniło wszystko",
        "Obejrzyj do samego końca", "Jaka byłaby twoja reakcja?", "Nie mrugaj", "Szczęście czy talent?",
        "Moment, którego nikt nie zauważył", "To nie jest normalne…",
    ],
}

ENDS = {
    "pt": ["Quer a parte 2?", "Comenta o que achou", "Segue para mais", "Você faria igual?", "Salva para ver de novo",
           "Marca um amigo", "Isso foi épico", "Qual sua nota de 0 a 10?", "Tem mais vindo…", "Concorda?"],
    "ru": ["Хочешь вторую часть?", "Напиши, что думаешь", "Подпишись, будет ещё", "А ты бы так сделал?",
           "Сохрани, чтобы пересмотреть", "Отправь другу", "Это было мощно", "Оценка от 0 до 10?", "Продолжение скоро…",
           "Согласен?"],
    "en": ["Want part 2?", "Tell me what you think", "Follow for more", "Would you do the same?", "Save this one",
           "Send this to a friend", "That was epic", "Rate it 0 to 10", "More coming soon…", "Agree?"],
    "es": ["¿Quieres la parte 2?", "Comenta qué opinas", "Sígueme para más", "¿Harías lo mismo?", "Guárdalo para verlo otra vez",
           "Etiqueta a un amigo", "Eso fue épico", "¿Del 0 al 10?", "Viene más…", "¿Estás de acuerdo?"],
    "pl": ["Chcesz część 2?", "Napisz, co o tym myślisz", "Obserwuj po więcej", "Zrobiłbyś tak samo?", "Zapisz, żeby obejrzeć znowu",
           "Wyślij znajomemu", "To było mocne", "Ocena od 0 do 10?", "Wkrótce więcej…", "Zgadzasz się?"],
}

LANGS = tuple(HOOKS)

_MARKERS = {
    "pt": {"não", "você", "que", "isso", "uma", "muito", "está", "então", "também", "aqui", "cara", "mano", "né", "pra", "tá"},
    "es": {"que", "no", "el", "los", "una", "muy", "está", "pero", "también", "aquí", "qué", "esto", "pues", "hay", "tío"},
    "en": {"the", "and", "you", "that", "what", "this", "is", "it", "was", "oh", "my", "yeah", "like", "just", "dude"},
    "pl": {"jest", "nie", "się", "że", "to", "co", "jak", "tak", "już", "też", "bardzo", "ale", "czy", "tylko", "może",
           "ten", "jestem", "będzie", "kurde", "walka", "wygra", "gala"},
}


def detect_lang(words, fallback="en"):
    """Грубо определяет язык по распознанным словам: кириллица → ru, иначе по частым словам."""
    text = " ".join(w.get("word", "") for w in (words or [])).lower()
    if not text.strip():
        return fallback
    if len(re.findall(r"[а-яё]", text)) > len(text) * 0.2:
        return "ru"
    toks = re.findall(r"[a-zà-ÿąęłńśźżć]+", text)
    if not toks:
        return fallback
    score = {k: sum(1 for t in toks if t in v) for k, v in _MARKERS.items()}
    # «que», «no» есть и в pt, и в es — различаем по особым буквам
    if re.search(r"[ãõç]|ção|ções", text):
        score["pt"] += 5
    if re.search(r"ñ|¿|¡", text):
        score["es"] += 5
    if re.search(r"[ąęłńśźżć]", text):
        score["pl"] += 5
    best = max(score, key=score.get)
    return best if score[best] > 0 else fallback


PROMPT = """Ты придумываешь тексты для коротких вертикальных роликов (TikTok, Reels, Shorts).
Из одного видео делается {n} вариаций, и каждой нужен свой текст. Язык текстов: {lang_name}.

Что говорится в видео:
{transcript}

Придумай:
1) {n} разных хуков для первых 3 секунд — вопрос или интрига, которые заставляют досмотреть.
   До 38 символов, естественно и эстетично, без кликбейта-капса, без хэштегов и эмодзи. Не повторяйся.
2) {n} разных коротких надписей для концовки — вопрос к зрителю или мягкий призыв (до 30 символов),
   без хэштегов и эмодзи.

Ответь ТОЛЬКО JSON: {{"hooks": ["..."], "ends": ["..."]}}"""

LANG_NAMES = {"pt": "португальский (Бразилия)", "ru": "русский", "en": "английский", "es": "испанский", "pl": "польский"}


def _ai_texts(words, n, lang, model):
    if not os.getenv("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic
    except ImportError:
        return None
    transcript = " ".join(w.get("word", "").strip() for w in (words or []))[:3500] or "(речи нет — придумай универсальные тексты)"
    try:
        client = anthropic.Anthropic()
        resp = client.messages.create(model=model, max_tokens=2000, messages=[{"role": "user", "content": PROMPT.format(
            n=n, lang_name=LANG_NAMES.get(lang, lang), transcript=transcript)}])
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        m = re.search(r"\{.*\}", text, re.S)
        data = json.loads(m.group(0)) if m else {}
        hooks = [h.strip() for h in data.get("hooks", []) if isinstance(h, str) and h.strip()][:n]
        ends = [e.strip() for e in data.get("ends", []) if isinstance(e, str) and e.strip()][:n]
        if hooks and ends:
            return hooks, ends
    except Exception as e:  # сеть, лимиты, неожиданный ответ — просто берём готовые наборы
        log(f"ИИ не придумал тексты ({str(e)[:80]}) — беру готовые")
    return None


def _cycle(pool, n, rnd, avoid=None):
    """n фраз без повторов подряд: перемешиваем набор, при нехватке — перемешиваем заново.
    avoid — фразы, уже использованные в других роликах этого запуска: они идут в последнюю очередь."""
    out = []
    avoid = avoid or set()
    while len(out) < n:
        fresh, used = [x for x in pool if x not in avoid], [x for x in pool if x in avoid]
        rnd.shuffle(fresh)
        rnd.shuffle(used)
        p = fresh + used
        avoid = set()
        if out and p and p[0] == out[-1]:
            p.append(p.pop(0))
        out.extend(p)
    return out[:n]


def make_texts(words, n, lang="auto", use_ai=False, model="claude-sonnet-5-5", fallback_lang="en", rnd=None, avoid=None):
    """Возвращает (язык, [хуки], [концовки]) для n вариаций."""
    rnd = rnd or random.Random()
    if lang not in LANGS:
        lang = detect_lang(words, fallback_lang if fallback_lang in LANGS else "en")
    hooks = ends = None
    if use_ai:
        log("Придумываю хуки и концовки с помощью ИИ…")
        res = _ai_texts(words, n, lang, model)
        if res:
            hooks, ends = res
    if not hooks:
        hooks = _cycle(HOOKS[lang], n, rnd, avoid)
    elif len(hooks) < n:
        hooks += _cycle([h for h in HOOKS[lang] if h not in hooks], n - len(hooks), rnd)
    if not ends:
        ends = _cycle(ENDS[lang], n, rnd, avoid)
    elif len(ends) < n:
        ends += _cycle([e for e in ENDS[lang] if e not in ends], n - len(ends), rnd)
    return lang, hooks[:n], ends[:n]
