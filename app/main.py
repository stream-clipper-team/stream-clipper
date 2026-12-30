"""Контент-ферма — оконное приложение.
Запускает локальный сервер и открывает окно (Microsoft Edge в режиме приложения).
"""
import json
import mimetypes
import random
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP_DIR)
DATA = os.path.join(ROOT, "data")
os.makedirs(DATA, exist_ok=True)

# pythonw не имеет консоли — весь вывод в файл
_logf = open(os.path.join(DATA, "log.txt"), "a", encoding="utf-8", buffering=1)
sys.stdout = sys.stderr = _logf
print(f"\n===== запуск {time.strftime('%Y-%m-%d %H:%M:%S')} =====")


def _ffmpeg_dir():
    """Свежий ffmpeg (avcodec-63) импортирует SetThreadDescription из kernel32 — её нет в Windows 10
    до 1703 (сборка 15063), например в LTSB 2016 (1607), и ffmpeg там не запускается.
    Для таких систем в сборке лежит ffmpeg-legacy (7.0.2, gyan.dev): он берёт эту функцию, только если она есть."""
    legacy = os.path.join(ROOT, "ffmpeg-legacy")
    try:
        if sys.platform == "win32" and sys.getwindowsversion().build < 15063 \
                and os.path.isfile(os.path.join(legacy, "ffmpeg.exe")):
            print(f"Windows build {sys.getwindowsversion().build} < 15063 — использую ffmpeg-legacy")
            return legacy
    except Exception:
        pass
    return os.path.join(ROOT, "ffmpeg")


def _lite_pc():
    """Слабый компьютер (старая Windows или 4 потока и меньше): окно без анимаций фона и размытия,
    чтобы процессор доставался сборке видео."""
    try:
        if sys.platform == "win32" and sys.getwindowsversion().build < 15063:
            return True
    except Exception:
        pass
    return (os.cpu_count() or 8) <= 4


LITE_PC = _lite_pc()

# встроенные инструменты: ffmpeg и deno (нужен yt-dlp для YouTube)
os.environ["PATH"] = os.pathsep.join([
    _ffmpeg_dir(),
    os.path.join(ROOT, "runtime", "Scripts"),
    os.environ.get("PATH", ""),
])
os.environ["HF_HOME"] = os.path.join(DATA, "models")
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
# новый способ скачивания Hugging Face (Xet) на части сетей обрывается с «CAS Client Error» —
# качаем модель обычным HTTPS
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ["PYTHONIOENCODING"] = "utf-8"

sys.path.insert(0, APP_DIR)
from clipper import Config, run as run_pipeline  # noqa: E402
from clipper import utils  # noqa: E402
utils.install_ca()
from clipper.downloader import UserFacingError  # noqa: E402
from version import VERSION  # noqa: E402
import update_check  # noqa: E402
import updater  # noqa: E402
SETTINGS_FILE = os.path.join(DATA, "settings.json")
DEFAULTS = {
    "num": 10,
    "vertical": False,
    "subs": False,
    "ai": True,
    "transcribe": True,
    "quality": "small",
    "language": "",
    "pre": 20,
    "post": 10,
    "api_key": "",
    "delete_source": True,
    "download_full": False,
    "output_dir": os.path.join(os.path.expanduser("~"), "Videos", "Content Farm"),
    # оформление
    "format": "",            # horizontal | vertical | facecam ("" — взять из старого «vertical»)
    "subs_style": "",        # off | classic | tiktok | caps ("" — взять из старого «subs»)
    "hook_mode": "off",      # off | ai
    "endcard": "",
    "watermark": "",
    "wm_pos": "tr",
    "zoom": False,
    "jumpcut": False,
    "music": "",
    "music_vol": 0.18,
    "platform": "",          # последний выбранный пресет площадки
    # стиль
    "look": "none",
    "radius": 0,
    "gap": 0,
    "vignette": False,
    "grain": False,
    "strip_meta": True,      # убирать метаданные из готовых клипов
    "cam_pos": "bottom",     # «Камера + игра»: камера стримера снизу (игра сверху) или сверху
    "theme": "jungle",       # оформление: jungle | ocean | space | sunset | graphite
    "eleven_key": "",        # ключ ElevenLabs — для локализации (озвучка тем же голосом на другом языке)
    "deepl_key": "",         # ключ DeepL API (Free) — перевод для локализации
    "openai_key": "",        # ключ OpenAI API — рисовать превью (обложки) для TikTok / YouTube
    "pexels_key": "",        # ключ Pexels API — фон для роликов «Ставки · Бразилия»
    "pixabay_key": "",       # ключ Pixabay API — футаж, если нет Pexels
    "eleven_voice": "",      # голос для дешёвой локализации (id готового голоса ElevenLabs)
    "loc_mode": "tts",       # локализация: tts — текст + готовый голос (дёшево) | dub — дубляж с клоном голоса (дорого)
    "sidebar": "open",       # меню слева: open | mini
    "foot_geo": "BR",        # футбол: выбранная страна
    "news_voice": "",        # футбол: голос новостей (ElevenLabs), пусто — как в локализации
    "news_photo": True,      # футбол: брать фото из статьи
    "foot_voice": True,      # футбол: ролики с голосом (диктор в залипалках, озвучка новостей)
    "foot_voice_quality": "eco",  # eco — Flash v2.5 (дёшево) | hq — Multilingual v2
    "cta": {},                            # призыв «ссылка в профиле канала» по гео (только где реклама ставок легальна)
    "ai_economy": True,                   # экономный режим: Haiku 5.5 и меньше веб-поиска (в 10–20 раз дешевле)
    "claude_model": "claude-sonnet-5-5",  # модель Claude для всех ИИ-задач (тексты, прогнозы, перевод, отбор моментов)
    "fight_geo": "PL",       # бои: выбранная страна
    "ask_no_ai": True,       # спрашивать «сделать без ключа Claude?» перед роликами
}
THEMES = ("jungle", "ocean", "space", "sunset", "graphite")


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            s.update(json.load(f))
    except Exception:
        pass
    if not s.get("format"):
        s["format"] = "vertical" if s.get("vertical") else "horizontal"
    if not s.get("subs_style"):
        s["subs_style"] = "classic" if s.get("subs") else "off"
    return s


def set_thumb_dir(s):
    """Обложки роликов складываем в служебную папку «_work/thumbs», а не рядом с видео."""
    try:
        from clipper import render as _render
        _render.THUMB_DIR = os.path.join(s["output_dir"], "_work", "thumbs")
    except Exception:
        traceback.print_exc()


def apply_env(s):
    """Ключ и модель Claude — в переменные окружения (их читают модули нарезки, перевода и ИИ-агентов)."""
    try:
        from football import tags as _tg
        _tg.CTA = s.get("cta") or {}
    except Exception:
        pass
    eco = bool(s.get("ai_economy", True))
    os.environ["LLM_MODEL"] = "claude-haiku-5-5" if eco else (s.get("claude_model") or "claude-sonnet-5-5")
    try:
        from fights import agent as _ag
        _ag.MODEL = os.environ["LLM_MODEL"]
        _ag.ECONOMY = eco
    except Exception:
        pass


KEY_NAMES = ("api_key", "eleven_key", "deepl_key", "openai_key", "pexels_key", "pixabay_key")


def test_key(name, value=None):
    """Проверка ключа сервиса: работает ли и сколько осталось (где сервис это сообщает)."""
    import urllib.request as UR
    import urllib.error
    k = (value if value is not None else settings.get(name) or "").strip()
    if not k:
        return {"ok": False, "msg": "ключа нет"}

    def get(url, headers=None):
        with UR.urlopen(UR.Request(url, headers=dict({"User-Agent": "ContentFarm"}, **(headers or {}))), timeout=20) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    try:
        if name == "api_key":
            get("https://api.anthropic.com/v1/models?limit=1", {"x-api-key": k, "anthropic-version": "2023-06-01"})
            return {"ok": True, "msg": "работает"}
        if name == "eleven_key":
            try:
                js = get("https://api.elevenlabs.io/v1/user/subscription", {"xi-api-key": k})
                left = int(js.get("character_limit", 0)) - int(js.get("character_count", 0))
                return {"ok": True, "msg": f"работает · осталось {left:,} кредитов (тариф {js.get('tier', '?')})".replace(",", " ")}
            except urllib.error.HTTPError as e:
                if e.code != 401:
                    raise
                get("https://api.elevenlabs.io/v1/voices", {"xi-api-key": k})
                return {"ok": True, "msg": "работает (остаток не виден — у ключа нет права user_read)"}
        if name == "deepl_key":
            host = "api-free.deepl.com" if k.endswith(":fx") else "api.deepl.com"
            js = get(f"https://{host}/v2/usage", {"Authorization": "DeepL-Auth-Key " + k})
            left = int(js.get("character_limit", 0)) - int(js.get("character_count", 0))
            return {"ok": True, "msg": f"работает · осталось {left:,} символов в этом месяце".replace(",", " ")}
        if name == "openai_key":
            get("https://api.openai.com/v1/models", {"Authorization": "Bearer " + k})
            return {"ok": True, "msg": "работает"}
        if name == "pexels_key":
            get("https://api.pexels.com/v1/search?query=city&per_page=1", {"Authorization": k})
            return {"ok": True, "msg": "работает"}
        if name == "pixabay_key":
            get(f"https://pixabay.com/api/?key={urllib.parse.quote(k)}&q=city&per_page=3")
            return {"ok": True, "msg": "работает"}
    except urllib.error.HTTPError as e:
        return {"ok": False, "msg": "ключ не подходит (сервис ответил: неверный ключ)" if e.code in (401, 403)
                else f"сервис ответил ошибкой {e.code}" + (" — закончились деньги/лимит" if e.code in (402, 429, 456) else "")}
    except Exception as e:
        return {"ok": False, "msg": f"не удалось проверить: {e}"}
    return {"ok": False, "msg": "неизвестный ключ"}


_OVR = {}      # временные отключения на одну задачу («сделать без ключа / без голоса»)


def save_settings(s):
    set_thumb_dir(s)
    apply_env(s)
    data = dict(s)
    if _OVR:                       # во время задачи «без ключа» в файл пишем настоящие значения, а не отключённые
        for k in _OVR["keys"]:
            data[k] = _OVR["orig"].get(k)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


settings = load_settings()
set_thumb_dir(settings)
apply_env(settings)
TOKEN = secrets.token_urlsafe(16)

state_lock = threading.Lock()
state = {
    "running": False, "message": "", "progress": None, "log": [], "clips": [],
    "error": None, "out_dir": None, "title": None, "started": None, "finished": None,
    "queue": [], "task": None, "result": None,
}
last_seen = {"t": time.time()}


def _set_progress(progress):
    with state_lock:
        state["progress"] = progress


def _on_log(msg, progress=None):
    with state_lock:
        state["message"] = msg
        state["progress"] = progress
        if not state["log"] or state["log"][-1] != msg:
            # прогресс-строки одного этапа заменяем, чтобы лог не разрастался
            if state["log"] and progress is not None and state["log"][-1].split(":")[0] == msg.split(":")[0]:
                state["log"][-1] = msg
            else:
                state["log"].append(msg)
        state["log"] = state["log"][-300:]


def _on_clip(clip):
    with state_lock:
        state["clips"].append(clip)
    if clip.get("caption"):
        save_captions({"clips": [clip]})  # → Библиотека и «_Описания.txt» в папке с роликами


TC_RE = re.compile(r"(\d+(?::\d{1,2}){0,2}(?:[.,]\d+)?)\s*(?:-|–|—|\s)\s*(\d+(?::\d{1,2}){0,2}(?:[.,]\d+)?)")


def _sec(t):
    parts = t.replace(",", ".").split(":")
    v = 0.0
    for p in parts:
        v = v * 60 + float(p)
    return v


def parse_timecodes(text):
    """«1:12:30-1:13:10», «72:30 – 73:10», «4350 4390» → [(start, end), ...]"""
    out = []
    for line in (text or "").splitlines():
        m = TC_RE.search(line)
        if m:
            a, b = _sec(m.group(1)), _sec(m.group(2))
            if b > a:
                out.append((a, b))
    return out


def make_cfg(s):
    from clipper import meta
    meta.STRIP["on"] = bool(s.get("strip_meta", True))
    cfg = Config()
    cfg.work_dir = os.path.join(DATA, "downloads")
    cfg.output_dir = s["output_dir"]
    cfg.num_clips = max(1, min(100, int(s["num"] or 10)))
    cfg.vertical = s["format"] != "horizontal"
    cfg.burn_subs = False
    cfg.transcribe = bool(s["transcribe"]) or s["subs_style"] != "off"
    cfg.use_llm = bool(s["ai"]) and bool(s["api_key"].strip())
    cfg.whisper_model = s["quality"] if s["quality"] != "off" else "small"
    cfg.language = s["language"] or None
    cfg.download_full = bool(s.get("download_full"))
    cfg.pre_roll = float(s["pre"])
    cfg.post_roll = float(s["post"])
    cfg.hook_mode = s.get("hook_mode", "off")
    cfg.render = {k: s.get(k) for k in ("format", "subs_style", "endcard", "watermark", "wm_pos", "zoom",
                                        "jumpcut", "music", "music_vol", "look", "radius", "gap", "vignette", "grain", "cam_pos")}
    if s["api_key"].strip():
        os.environ["ANTHROPIC_API_KEY"] = s["api_key"].strip()
    else:
        os.environ.pop("ANTHROPIC_API_KEY", None)
    return cfg


_STOP = set("""и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне было вот от меня еще нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до вас нибудь опять уж вам ведь там потом себя ничего ей может они тут где есть надо ней для мы тебя их чем была сам чтоб без будто чего раз тоже себе под будет ж тогда кто этот того потому этого какой совсем ним здесь этом один почти мой тем чтобы нее сейчас были куда зачем всех никогда можно при наконец два об другой хоть после над больше тот через эти нас про всего них какая много разве три эту моя впрочем хорошо свою этой перед иногда лучше чуть том нельзя такой им более всегда конечно всю между это блин короче типа вообще просто очень
the a an and or but is are was were be been to of in on at for with it this that you i me my we our he she they them his her its not no yes so do does did have has had just like what oh okay ok yeah gonna wanna got get go come can will would there here then than from your all out up about one know right really
o a os as um uma de do da dos das em no na nos nas e é que se não sim ao vivo live olha acabou fazer faz fez vamos bora gente aí eu tu ele ela nós vocês eles elas meu minha pra para por com mas mais foi ser tá ta né cara mano isso esse essa aqui lá muito vai vou tem ter já agora então porque quando como mesmo também tudo nada""".split())

_ENG_Q = {
    "pt": ["O que você faria no lugar dele? 👇", "Você esperava por isso? Comenta aí 👇", "Qual foi a melhor parte? 👇",
           "Marca alguém que precisa ver isso 👇", "Isso foi sorte ou habilidade? 👇", "Nota de 0 a 10 pra esse momento? 👇"],
    "en": ["What would you do here? 👇", "Did you see that coming? 👇", "Best part of the stream? 👇",
           "Tag someone who needs to see this 👇", "Luck or skill? 👇", "Rate this moment 0–10 👇"],
    "ru": ["А ты бы что сделал? 👇", "Ожидал такого? Пиши в комменты 👇", "Лучший момент стрима? 👇",
           "Отметь того, кому надо это увидеть 👇", "Повезло или скилл? 👇", "Оцени момент от 0 до 10 👇"],
    "es": ["¿Qué harías tú? 👇", "¿Te lo esperabas? 👇", "¿La mejor parte del directo? 👇",
           "Etiqueta a alguien que tiene que ver esto 👇", "¿Suerte o habilidad? 👇", "Nota del 0 al 10 👇"],
    "pl": ["Co byś zrobił na jego miejscu? 👇", "Spodziewałeś się tego? 👇", "Najlepszy moment streama? 👇",
           "Oznacz kogoś, kto musi to zobaczyć 👇", "Szczęście czy skill? 👇", "Oceń ten moment 0–10 👇"],
}
_GEN_TAGS = {"pt": ["clips", "live", "stream", "cortes", "viral"], "en": ["clips", "stream", "gaming", "streamer", "viral"],
             "ru": ["стрим", "нарезка", "клипы", "стример", "топ"], "es": ["clips", "stream", "directo", "streamer", "viral"],
             "pl": ["klipy", "stream", "streamer", "shoty", "viral"]}


def _guess_lang(text, hint=None):
    h = (hint or "").lower()[:2]
    if h in _ENG_Q:
        return h
    t = (text or "").lower()
    if re.search(r"[а-яё]", t):
        return "ru"
    if re.search(r"[ąęłńśźż]", t):
        return "pl"
    if re.search(r"[ãõç]|\b(não|você|muito|então|ninguém|olha|isso|cara|mano|jogo|jogada|porra|tá)\b", t):
        return "pt"
    if re.search(r"[ñ¿¡]|\b(pero|muy|que es)\b", t):
        return "es"
    return "en"


def _tagify(w):
    return re.sub(r"[^\w]", "", str(w).lower().lstrip("#"), flags=re.U)[:30]


def _cut(t, n):
    t = str(t).strip()
    if len(t) <= n:
        return t
    t = t[:n].rsplit(" ", 1)[0].rstrip(",.;:—-")
    return t + "…"


def _caps_fallback(text, title, vtitle, n, lang):
    words = [w for w in re.findall(r"[\w']+", (text or "") + " " + (title or ""), flags=re.U)]
    cnt = {}
    for w in words:
        lw = w.lower()
        if len(lw) >= 4 and lw not in _STOP and not lw.isdigit():
            cnt[lw] = cnt.get(lw, 0) + 1
    for w in re.findall(r"[\w']+", vtitle or "", flags=re.U):  # имя стримера/игры из названия стрима
        lw = w.lower()
        if len(lw) >= 3 and lw not in _STOP and not lw.isdigit():
            cnt[lw] = cnt.get(lw, 0) + 1
    keys = [k for k, _ in sorted(cnt.items(), key=lambda x: -x[1])]
    gen = _GEN_TAGS.get(lang, _GEN_TAGS["en"])
    sent = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    first = next((x for x in sent if len(x.split()) >= 4), (text or "").strip())[:140]
    qs = _ENG_Q.get(lang, _ENG_Q["en"])
    out = []
    for k in range(n):
        kk = keys[k % max(1, len(keys)):] + keys[:k % max(1, len(keys))] if keys else []
        five = list(dict.fromkeys(kk[:3] + gen[k % 2:] + gen))[:5]
        yt = list(dict.fromkeys(kk[:8] + gen + ["shorts"]))[:12]
        t = _cut(title or first or vtitle or "Clip", 70)
        if k:
            t = (kk[0].capitalize() + " — " if kk else "") + t if k % 2 else t + " 😳"
        out.append({"title": t[:90], "description": (first + " " if first else "") + qs[k % len(qs)],
                    "hashtags": [x for x in dict.fromkeys(_tagify(x) for x in five) if x],
                    "hashtags_yt": [x for x in dict.fromkeys(_tagify(x) for x in yt) if x]})
    return out


def clip_captions(text, title, vtitle, n, lang_hint=None, key=None):
    """n подписей к одному моменту: один смысл, разные слова. Хэштеги — по ключевым словам именно этого отрывка."""
    lang = _guess_lang(text, lang_hint)
    key = key or (settings.get("api_key") or "").strip()
    if key and (text or title):
        try:
            from fights import agent as _ag
            names = {"pt": "português do Brasil", "en": "English", "ru": "русский", "es": "español", "pl": "polski"}
            prompt = (f"Сделай подписи к короткому вертикальному ролику (YouTube Shorts / TikTok / Reels) — это момент из стрима.\n"
                      f"Название стрима: {vtitle or '—'}\nНазвание момента: {title or '—'}\n"
                      f"Что говорят в этом отрывке: {(text or '')[:1800]}\n\n"
                      f"Нужно {n} вариант(ов) подписи к ЭТОМУ ЖЕ моменту: смысл совпадает, но слова и построение фраз у каждого свои.\n"
                      f"Язык подписей: {names.get(lang, 'язык речи в отрывке')}.\n"
                      "Каждый вариант: title — цепляющий заголовок до 70 символов, можно 1 эмодзи; "
                      "description — 1–2 коротких предложения о том, что именно происходит в отрывке, и в конце вопрос зрителю, чтобы писали в комментарии; "
                      "hashtags — ровно 5 тегов без # по ключевым словам ИМЕННО этого отрывка (стример, игра, что случилось) + 1–2 общих; "
                      "hashtags_yt — до 12 тегов для YouTube. Теги в нижнем регистре, без пробелов. Ничего не выдумывай сверх отрывка.\n"
                      'Ответ — только JSON: {"variants":[{"title":"","description":"","hashtags":[],"hashtags_yt":[]}]}')
            js = _ag.ask(key, prompt, searches=0, model=_ag.MODEL_FAST, max_tokens=300 + 260 * n, log=lambda *a: None)
            vs = [v for v in (js or {}).get("variants") or [] if isinstance(v, dict) and v.get("title")]
            if vs:
                for v in vs:
                    v["hashtags"] = [x for x in dict.fromkeys(_tagify(x) for x in v.get("hashtags") or []) if x][:5]
                    v["hashtags_yt"] = [x for x in dict.fromkeys(_tagify(x) for x in v.get("hashtags_yt") or []) if x][:15]
                    v["title"] = str(v["title"])[:100]
                    v["description"] = str(v.get("description") or "")[:600]
                fb = _caps_fallback(text, title, vtitle, n, lang)
                return (vs + fb[len(vs):])[:n]
        except Exception as e:
            print("Подписи от ИИ не получились:", str(e)[:150])
    return _caps_fallback(text, title, vtitle, n, lang)


def make_caption_maker(per):
    """Для нарезки: подписи к каждому моменту и его вариациям (один запрос к ИИ на момент)."""
    cache = {}

    def maker(clip, k, vtitle=""):
        r = clip.get("rank")
        if r not in cache:
            cache[r] = clip_captions(clip.get("transcript") or "", clip.get("title") or "", vtitle, max(1, per), clip.get("lang"))
        lst = cache[r] or [{}]
        return dict(lst[(k - 1) % len(lst)])
    return maker


def make_variant_maker(var):
    """Сколько вариаций на каждый момент нарезки (1 — как раньше). Первая — с твоими настройками, остальные — случайные."""
    import random as _random
    per = max(1, min(MAX_RANDOM, int((var or {}).get("per") or 1)))
    if per <= 1:
        return None
    rnd = _random.Random()
    used = set()

    def maker(base_opts, words, rank):
        base = {"subs_style": base_opts.get("subs_style") or "off", "hook": base_opts.get("hook", ""),
                "endcard": base_opts.get("endcard", "")}
        vs = random_variants(base, per - 1, rnd)
        fill_texts(vs, words, {"rand_hooks": var.get("hooks", True), "rand_ends": var.get("ends", True),
                               "hook_lang": var.get("hook_lang") or "auto", "_used": used})
        skip = {"cover", "inserts", "format", "overlays", "cover_img", "cover_imgs", "cover_pos", "cover_secs"}
        if base_opts.get("format") == "facecam":
            skip.add("subs_y")  # субтитры остаются на линии раздела камеры и игры
        return [{k: v[k] for k in OWN_KEYS if k in v and k not in skip} for v in vs]
    return maker


def job(sources, s, timecodes="", voice_ins=None, var=None):
    """Очередь: ссылки/файлы обрабатываются по очереди."""
    utils.cancel_event.clear()
    utils.add_log_listener(_on_log)
    total_clips, errors = 0, 0
    vprep = None
    try:
        if (voice_ins or {}).get("text"):  # своя фраза голосом — переводим и озвучиваем один раз на все клипы
            from clipper import voiceline
            _on_log("Перевожу и озвучиваю голосовую вставку…")
            try:
                vprep = voiceline.prepare(voice_ins, s, DATA, os.path.join(DATA, "downloads"))
            except Exception as e:
                _on_log(f"⚠ Голосовую вставку не сделала ({str(e)[:150]}) — режу без неё")
        for qi, source in enumerate(sources):
            with state_lock:
                state["queue"][qi]["status"] = "run"
            cfg = make_cfg(s)
            cfg.voice_prep = vprep
            cfg.variant_maker = make_variant_maker(var)
            cfg.variants_per = max(1, min(MAX_RANDOM, int((var or {}).get("per") or 1)))
            cfg.caption_maker = make_caption_maker(cfg.variants_per)
            if timecodes and len(sources) == 1:
                cfg.manual = parse_timecodes(timecodes)
            downloaded = []
            try:
                os.makedirs(cfg.output_dir, exist_ok=True)
                before = set(os.listdir(cfg.work_dir)) if os.path.isdir(cfg.work_dir) else set()
                if len(sources) > 1:
                    _on_log(f"Видео {qi + 1} из {len(sources)}")
                report = run_pipeline(source, cfg, on_clip=_on_clip)
                n = len(report["clips"])
                if os.path.isdir(cfg.work_dir) and n:  # стрим удаляем только когда клипы готовы — иначе он пригодится в следующий раз
                    downloaded = [os.path.join(cfg.work_dir, f) for f in os.listdir(cfg.work_dir) if f not in before]
                    vp = (report.get("video") or {}).get("path")
                    if vp and os.path.dirname(os.path.abspath(vp)) == os.path.abspath(cfg.work_dir) and vp not in downloaded:
                        downloaded.append(vp)  # взятый с диска после прошлой попытки
                elif not n:
                    _on_log("Скачанный стрим оставляю — в следующий раз заново качать не придётся")
                total_clips += n
                seen_add(source, "clip", len({c.get("rank") for c in report["clips"]}), n, (report.get("video") or {}).get("title"))
                with state_lock:
                    state["queue"][qi].update(status="done", clips=n, title=(report.get("video") or {}).get("title"))
                    state["out_dir"] = report.get("out_dir")
                    state["title"] = (report.get("video") or {}).get("title")
            except utils.Cancelled:
                raise
            except Exception as e:
                traceback.print_exc()
                errors += 1
                msg = friendly_error(e)
                print("Ошибка для пользователя:", msg)
                with state_lock:
                    state["queue"][qi].update(status="error", error=msg)
                    if len(sources) == 1:
                        state["error"] = msg
            finally:
                if s.get("delete_source"):
                    for p in downloaded:
                        try:
                            os.remove(p)
                        except OSError:
                            pass
        with state_lock:
            if errors and not total_clips:
                state["message"] = "Ошибка"
                state["progress"] = None
            else:
                tail = f" (с ошибкой: {errors})" if errors else ""
                state["message"] = (f"Готово! Клипов: {total_clips}{tail}" if total_clips
                                    else "Ярких моментов не нашлось. Попробуй увеличить количество клипов.")
                state["progress"] = 1.0
    except utils.Cancelled:
        with state_lock:
            state["message"] = "Остановлено"
            state["progress"] = None
            for q in state["queue"]:
                if q["status"] in ("run", "wait"):
                    q["status"] = "stopped"
    finally:
        utils.remove_log_listener(_on_log)
        with state_lock:
            state["running"] = False
            state["finished"] = time.time()


def strip_job(paths):
    """Чистые копии выбранных видео без метаданных → папка «Без метаданных»."""
    from clipper.meta import strip_file, read_meta
    out_dir = os.path.join(settings["output_dir"], "Без метаданных")
    os.makedirs(out_dir, exist_ok=True)
    done = []
    for k, src in enumerate(paths):
        utils.check_cancel()
        name = os.path.basename(src)
        _on_log(f"Очищаю {k + 1} из {len(paths)}: {name}", k / len(paths))
        try:
            before = read_meta(src)
            keys = sorted({t for tags in before.values() for t in tags
                           if t not in ("major_brand", "minor_version", "compatible_brands", "language", "vendor_id", "handler_name")})
            base, ext = os.path.splitext(name)
            dst = os.path.join(out_dir, f"{base}_clean{ext or '.mp4'}")
            strip_file(src, dst)
            _on_log(f"✓ {name}: убрано тегов — {len(keys)}" + (f" ({', '.join(keys[:8])}{'…' if len(keys) > 8 else ''})" if keys else ""))
            done.append(dst)
        except utils.Cancelled:
            raise
        except Exception as e:
            _on_log(f"⚠ {name}: не получилось ({str(e)[:120]})")
    return {"files": done, "dir": out_dir}


OWN = {"info": None}


def own_analyze_job(path, transcribe):
    from clipper.ownvideo import analyze
    work = os.path.join(settings["output_dir"], "Мои видео", "_work")
    info = analyze(path, work, settings["quality"] if settings["quality"] != "off" else "small",
                   settings["language"] or None, transcribe)
    OWN["info"] = info
    return info


def _safe_name(x, n=48):
    x = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(x)).strip(" .")
    return re.sub(r"\s+", " ", x)[:n].strip(" .") or "видео"


def own_run_dir(has_inserts, label):
    """Отдельная папка на каждый запуск: «Со вставками/007 — 2026-12-10 16-55 — имя»."""
    root = os.path.join(settings["output_dir"], "Со вставками" if has_inserts else "Мои видео")
    os.makedirs(root, exist_ok=True)
    nums = [int(m.group(1)) for d in os.listdir(root) if (m := re.match(r"(\d{3,})\s", d))]
    name = f"{(max(nums) + 1) if nums else 1:03d} — {time.strftime('%Y-%m-%d %H-%M')} — {_safe_name(label, 40)}"
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    return d


def own_file(out_dir, idx, src_path, suffix=""):
    out = os.path.join(out_dir, f"{idx:02d}_{_safe_name(os.path.splitext(os.path.basename(src_path))[0])}{suffix}.mp4")
    k = 2
    while os.path.exists(out):
        out = os.path.join(out_dir, f"{idx:02d}_{_safe_name(os.path.splitext(os.path.basename(src_path))[0])}{suffix}_{k}.mp4")
        k += 1
    return out


def rel_out(d):
    try:
        return os.path.relpath(d, settings["output_dir"]).replace("\\", " / ").replace("/", " / ")
    except ValueError:
        return d


def apply_strip(req):
    """Галочка «Убрать метаданные» в окне сборки; если её не прислали — берём из настроек."""
    from clipper import meta
    v = req.get("strip_meta") if isinstance(req, dict) else None
    meta.STRIP["on"] = bool(settings.get("strip_meta", True)) if v is None else bool(v)


def own_render_job(req):
    from clipper.ownvideo import render_own
    apply_strip(req)
    info = OWN["info"]
    if not info:
        raise RuntimeError("Сначала выбери и проанализируй видео")
    out_dir = own_run_dir(bool(req.get("inserts")), os.path.splitext(os.path.basename(info["path"]))[0])
    out = own_file(out_dir, 1, info["path"])
    with state_lock:
        state["out_dir"] = out_dir
    opts = {k2: req.get(k2) for k2 in ("subs_style", "hook", "endcard", "look", "radius", "gap", "vignette", "grain",
                                        "zoom", "jumpcut", "cover", "logo", "subs_y", "speed", "rotate", "inserts", "tweak",
                                        "cover_img", "cover_imgs", "cover_pos", "cover_secs") if req.get(k2) is not None}
    pick_cover(opts, 0)
    apply_platform(opts, req.get("platform"), info)
    if req.get("use_assets"):
        for k2 in ("watermark", "wm_pos", "music", "music_vol"):
            opts[k2] = settings.get(k2)
    return render_own(info, opts, out, req.get("sub_lines"))


OWN_KEYS = ("subs_style", "hook", "endcard", "look", "radius", "gap", "vignette", "grain", "zoom", "jumpcut",
            "cover", "logo", "subs_y", "speed", "rotate", "inserts", "tweak",
            "hook_style", "hook_pos", "end_style", "accent", "trim_start", "trim_end", "sub_look", "intro",
            "format", "audio", "overlays", "cover_img", "cover_imgs", "cover_pos", "cover_secs")


def pick_cover(o, i):
    """Несколько картинок-превью: i-я вариация получает i-ю картинку (по кругу)."""
    imgs = [x for x in (o.pop("cover_imgs", None) or []) if isinstance(x, str) and x]
    if imgs:
        o["cover_img"] = imgs[i % len(imgs)]


PLATFORM_RU = {"tiktok": "TikTok / Reels / Shorts", "youtube": "YouTube"}


def platform_format(platform, w, h):
    """Под TikTok горизонтальное видео (например, с YouTube) переделываем в вертикальное 9:16 с размытым фоном;
    под YouTube оставляем кадр как есть (обычно 16:9)."""
    return "vertical" if platform == "tiktok" and w and h and w > h * 1.05 else "original"


def apply_platform(opts, platform, info):
    """Ставит формат кадра под площадку и, если кадр стал вертикальным, переносит место субтитров."""
    if platform not in PLATFORM_RU:
        return opts
    w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    fmt = platform_format(platform, w, h)
    opts["format"] = fmt
    if fmt == "vertical" and w and h:
        y = opts.get("subs_y")
        if y is not None and opts.get("cover"):
            # место старых субтитров в исходнике → то же место внутри вертикального кадра
            opts["subs_y"] = round(0.5 + (float(y) - 0.5) * (1080 * h / w) / 1920, 3)
        elif y is not None and float(y) < 0.55:
            opts["subs_y"] = 0.72
    return opts
ACCENTS = ["1b8d69", "1a73c9", "7440e0", "c63f2e", "c9a24d", "0b8c9f", "a8329a", "d0702a"]
MAX_RANDOM = 50


# Оформление субтитров для уникализации: (название, цвет текста, подсветка слова, обводка/плашка, плашка?)
SUB_SCHEMES = [
    ("белые, жёлтая подсветка", "FFFFFF", "FFE500", "000000", False),
    ("жёлтые", "FFE14D", "FFFFFF", "000000", False),
    ("белые, зелёная подсветка", "FFFFFF", "3CFF6B", "000000", False),
    ("белые, голубая подсветка", "FFFFFF", "3DE8FF", "002244", False),
    ("белые, розовая подсветка", "FFFFFF", "FF4FB0", "1A0010", False),
    ("оранжевые", "FFB020", "FFFFFF", "1A0A00", False),
    ("голубые", "9BE7FF", "FFE500", "001A33", False),
    ("чёрные на белой плашке", "111111", "E0201B", "FFFFFF", True),
    ("белые на чёрной плашке", "FFFFFF", "FFE500", "000000", True),
    ("белые на красной плашке", "FFFFFF", "FFE500", "D21F3C", True),
    ("белые на синей плашке", "FFFFFF", "7CF5FF", "1F4FD2", True),
    ("белые на фиолетовой плашке", "FFFFFF", "FFE500", "6A2BD8", True),
]
SUB_POS_RU = {0.45: "по центру", 0.58: "чуть ниже центра", 0.66: "ниже центра", 0.74: "внизу", 0.82: "в самом низу"}
INTRO_RU = {"pulse": "толчок в начале", "flash": "вспышка в начале", "zoom": "старт с отъездом"}


def _deck(items, rnd):
    """Бесконечная колода: перемешанные элементы, без повторов, пока колода не кончится."""
    while True:
        d = list(items)
        rnd.shuffle(d)
        yield from d


def random_variants(base, n, rnd=None, platform=None):
    """n случайных вариаций одного видео — максимально непохожих друг на друга:
    скорость, отражение, цвет, кроп со сдвигом, лёгкий наклон, скругление, виньетка, зерно,
    разное начало (старт, заставка), хук и концовка, и субтитры — свой стиль, цвет, размер и место
    в каждом варианте, а часть вариантов вообще без субтитров.
    Хук, надпись в конце, вставки и водяной знак, если заданы вручную, берутся из base."""
    import random as _random
    rnd = rnd or _random.Random()
    n = max(1, min(MAX_RANDOM, int(n)))
    yt = platform == "youtube"
    subs_on = (base.get("subs_style") or "off") != "off"
    band_y = base.get("subs_y") if base.get("cover") else None   # старые субтитры закрыты — новые на их месте
    # какие варианты без субтитров: при 2+ вариантах хотя бы один, примерно каждый четвёртый
    no_subs = set()
    if subs_on and n >= 2:
        no_subs = set(rnd.sample(range(n), max(1, round(n * 0.25))))
    styles = _deck(["tiktok", "classic", "caps"], rnd)
    schemes = _deck(range(len(SUB_SCHEMES)), rnd)
    places = _deck([0.80, 0.85, 0.89] if yt else list(SUB_POS_RU), rnd)
    sizes = _deck([0.85, 0.95, 1.05, 1.15], rnd)
    intros = _deck(["none", "pulse", "flash", "zoom"], rnd)
    hook_pos = _deck(["top", "upper"] if yt else ["top", "upper", "top", "center"], rnd)
    starts = _deck([0, 0.25, 0.5, 0.8, 1.1, 1.4] if yt else [0, 0.15, 0.3, 0.45, 0.6, 0.8], rnd)
    pitches = _deck([-3.5, -2.5, -1.5, 1.5, 2.5, 3.5], rnd)
    out, seen = [], set()
    tries = 0
    while len(out) < n and tries < n * 50:
        tries += 1
        i = len(out)
        v = dict(base)
        v["speed"] = rnd.choice([0.96, 0.98, 1.0, 1.02, 1.04, 1.06] if yt else [0.9, 0.95, 1.0, 1.05, 1.1, 1.15])
        # вшитый текст, который не закрываем, при отражении стал бы задом наперёд — тогда не отражаем
        v["rotate"] = "none"   # без зеркала: отражённый ролик читается плохо (текст задом наперёд)
        v.pop("no_flip", None)
        v["look"] = rnd.choice(["none", "none", "warm", "cool", "cinema", "vivid", "retro"])
        if yt:
            # на YouTube вместо скругления — рамка: кадр чуть меньше, вокруг размытый фон
            v["gap"] = rnd.choice([0, 0, 18, 30, 44])
            v["radius"] = rnd.choice([0, 0, 14]) if v["gap"] else 0
        else:
            v["radius"] = rnd.choice([0, 0, 0, 16, 24, 36])
        v["vignette"] = rnd.random() < 0.3
        v["grain"] = rnd.random() < 0.35
        v["tweak"] = {"zoom": round(rnd.uniform(1.03, 1.10), 3),
                      "cx": round(rnd.uniform(0.15, 0.85), 2), "cy": round(rnd.uniform(0.15, 0.85), 2),
                      # наклон кадра — самый тяжёлый эффект (до трети времени сборки); на слабом ПК не используем
                      "rot": 0 if LITE_PC else round(rnd.choice([0, 0, 1]) * rnd.uniform(0.6, 1.6) * rnd.choice([-1, 1]), 2),
                      "bri": round(rnd.uniform(-0.03, 0.03), 3), "con": round(rnd.uniform(0.97, 1.06), 3),
                      "sat": round(rnd.uniform(0.94, 1.1), 3), "hue": round(rnd.uniform(-4, 4), 1)}
        # подача хука и концовки + разное начало и финал ролика
        v["hook_style"] = rnd.choice(["box", "clean", "accent", "light"])
        v["hook_pos"] = next(hook_pos)
        v["end_style"] = rnd.choice(["accent", "bottom", "clean"])
        v["accent"] = rnd.choice(ACCENTS)
        v["intro"] = next(intros)
        v["trim_start"] = round(next(starts) + rnd.uniform(0, 0.1), 2)
        v["trim_end"] = round(rnd.choice([0, rnd.uniform(0.2, 1.0), rnd.uniform(0.2, 1.0)]), 2)
        # звук: на YouTube всегда (Content ID сверяет звук), на TikTok — в половине вариантов
        if yt or rnd.random() < 0.5:
            v["audio"] = {"pitch": round(1 + next(pitches) / 100 + rnd.uniform(-0.003, 0.003), 4),
                          "eq": [(rnd.choice([180, 320, 900, 2500, 6000]), round(rnd.uniform(-3, 3), 1))
                                 for _ in range(rnd.choice([1, 2]))],
                          "highpass": rnd.choice([0, 0, 40, 70])}
        # субтитры
        if subs_on and i in no_subs:
            v["subs_style"] = "off"
            v.pop("sub_look", None)
        elif subs_on:
            v["subs_style"] = next(styles)
            name, col, hl, outl, box = SUB_SCHEMES[next(schemes)]
            v["sub_look"] = {"name": name, "color": col, "hl": hl, "outline": outl, "box": box,
                             "size": next(sizes), "chars": rnd.choice([28, 34, 40] if yt else [12, 14, 16, 18]),
                             "upper": None if v["subs_style"] != "classic" else rnd.random() < 0.3,
                             "shadow": rnd.choice([0, 0, 2, 4])}
            if band_y is not None:
                v["subs_y"] = round(float(band_y) + rnd.uniform(-0.015, 0.015), 3)
            else:
                y = next(places)
                if not yt and v["hook_pos"] == "center" and y < 0.6:
                    y = rnd.choice([0.66, 0.74, 0.82])
                v["subs_y"] = round(y + rnd.uniform(-0.012, 0.012), 3)
        sl = v.get("sub_look") or {}
        key = (v["speed"], v["rotate"], v["look"], v["radius"], v.get("gap"), v["vignette"], v["grain"],
               v.get("subs_style"), sl.get("name"), v.get("intro"), (v.get("audio") or {}).get("pitch"))
        if key in seen and tries < n * 25:
            continue
        seen.add(key)
        out.append(v)
    return out
LOOK_RU = {"none": "", "warm": "тёплый", "cool": "холодный", "cinema": "кино", "vivid": "яркий", "retro": "ретро", "bw": "ч/б"}
SUBS_RU = {"off": "без субтитров", "classic": "классика", "tiktok": "TikTok", "caps": "КАПС"}
ROT_RU = {"hflip": "отражение ⇋", "vflip": "отражение ⇵", "cw": "поворот ↻", "ccw": "поворот ↺", "180": "поворот 180°"}


def _lang_from_path(req):
    """Видео, сделанное самой программой, лежит в папке страны — её язык и берём для хуков (надёжнее, чем угадывать по речи)."""
    p_ = (req.get("path") or (OWN.get("info") or {}).get("path") or "").replace("\\", "/").lower()
    for k, lg in (("/польша/", "pl"), ("/бразилия/", "pt"), ("/англия/", "en"), ("/испания/", "es")):
        if k in p_:
            return lg
    return None


def fill_texts(variants, words, req):
    """Случайные вариации: каждой свой хук-вопрос в начале и своя надпись в конце."""
    want_h, want_e = bool(req.get("rand_hooks")), bool(req.get("rand_ends"))
    if not variants or not (want_h or want_e):
        return
    from clipper.hooks import make_texts
    key = (settings.get("api_key") or "").strip()
    if key:
        os.environ["ANTHROPIC_API_KEY"] = key
    lang, hooks, ends = make_texts(words, len(variants), req.get("hook_lang") or _lang_from_path(req) or "auto",
                                   use_ai=bool(key) and bool(req.get("ai_texts", True)), model=Config().llm_model,
                                   fallback_lang=settings.get("language") or "en", avoid=req.get("_used"))
    if isinstance(req.get("_used"), set):
        req["_used"].update(hooks + ends)
    for v, h, e in zip(variants, hooks, ends):
        if want_h:
            v["hook"] = h
        if want_e:
            v["endcard"] = e
    _on_log(f"Хуки и концовки ({lang}): {len(variants)} шт.")


def _load_words(info):
    try:
        with open(info["words_file"], encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return []


def variant_summary(o):
    parts = [SUBS_RU.get(o.get("subs_style", "off"), "")]
    sl = o.get("sub_look") if o.get("subs_style", "off") != "off" else None
    if isinstance(sl, dict) and sl.get("name"):
        parts[0] += f" ({sl['name']}"
        y = o.get("subs_y")
        if y is not None:
            near = min(SUB_POS_RU, key=lambda p: abs(p - float(y)))
            parts[0] += ", " + SUB_POS_RU[near]
        parts[0] += ")"
    if INTRO_RU.get(o.get("intro") or ""):
        parts.append(INTRO_RU[o["intro"]])
    if isinstance(o.get("tweak"), dict) and abs(float(o["tweak"].get("rot") or 0)) > 0.05:
        parts.append(f"наклон {float(o['tweak']['rot']):+g}°")
    if LOOK_RU.get(o.get("look") or "none"):
        parts.append(LOOK_RU[o["look"]])
    if int(o.get("radius") or 0):
        parts.append(f"скругление {int(o['radius'])}")
    if int(o.get("gap") or 0):
        parts.append("рамка с фоном")
    au = o.get("audio") if isinstance(o.get("audio"), dict) else {}
    if abs(float(au.get("pitch") or 1) - 1) > 0.002:
        parts.append(f"тон {(float(au['pitch']) - 1) * 100:+.1f}%")
    if o.get("format") == "vertical":
        parts.append("9:16")
    if float(o.get("speed") or 1) != 1:
        parts.append(f"{float(o['speed']):g}×")
    if ROT_RU.get(o.get("rotate") or ""):
        parts.append(ROT_RU[o["rotate"]])
    if isinstance(o.get("tweak"), dict):
        parts.append(f"кроп {round(float(o['tweak'].get('zoom', 1)) * 100)}%")
    if o.get("vignette"):
        parts.append("виньетка")
    if o.get("grain"):
        parts.append("зерно")
    if o.get("hook"):
        parts.append(f"хук «{o['hook'][:30]}»")
    if o.get("endcard"):
        parts.append(f"финал «{o['endcard'][:24]}»")
    if o.get("inserts"):
        parts.append(f"вставок: {len(o['inserts'])}")
    if o.get("cover_img") and o.get("cover_pos") in ("start", "end", "both"):
        parts.append({"start": "превью в начале", "end": "превью в конце", "both": "превью в начале и в конце"}[o["cover_pos"]]
                     + f" ({os.path.basename(o['cover_img'])})")
    if isinstance(o.get("logo"), dict):
        parts.append("свой логотип" if o["logo"].get("mode") == "replace" else "логотип размыт")
    return ", ".join(p for p in parts if p)


def own_variants_job(req):
    """Несколько вариантов одного видео с разными настройками."""
    from clipper.ownvideo import render_own
    utils.cancel_event.clear()
    utils.add_log_listener(_on_log)
    apply_strip(req)
    info = OWN["info"]
    variants = req.get("variants") or []
    out_dir = own_run_dir(any(v.get("inserts") for v in variants),
                          os.path.splitext(os.path.basename(info["path"]))[0] +
                          (f" — случайных вариаций {len(variants)}" if req.get("random") else f" — вариантов {len(variants)}"))
    ok = 0
    try:
        if req.get("random"):
            fill_texts(variants, _load_words(info), req)
            for v in variants:
                v["random_texts"] = True
        for k, v in enumerate(variants, 1):
            utils.check_cancel()
            with state_lock:
                state["queue"][k - 1]["status"] = "run"
            _on_log(f"Собираю вариант {k} из {len(variants)}", (k - 1) / len(variants))
            opts = {key: v.get(key) for key in OWN_KEYS if v.get(key) is not None}
            pick_cover(opts, k - 1)
            apply_platform(opts, req.get("platform"), info)
            if v.get("use_assets"):
                for key in ("watermark", "wm_pos", "music", "music_vol"):
                    opts[key] = settings.get(key)
            out = own_file(out_dir, k, info["path"], f"_вариант{k}")
            try:
                res = render_own(info, opts, out, req.get("sub_lines"))
                ok += 1
                summ = variant_summary(opts)
                with state_lock:
                    state["queue"][k - 1].update(status="done", title=f"Вариант {k}: {summ}")
                    state["clips"].append({"rank": k, "file": res["file"], "title": f"Вариант {k}", "why": summ,
                                           "timestamp": "", "start": 0, "end": res["duration"], "duration": res["duration"],
                                           "thumb": res.get("thumb"), "kind": "own_var", "format": res.get("format")})
                    state["out_dir"] = out_dir
            except utils.Cancelled:
                raise
            except Exception as e:
                traceback.print_exc()
                with state_lock:
                    state["queue"][k - 1].update(status="error", error=friendly_error(e))
        with state_lock:
            state["message"] = f"Готово! Вариантов: {ok} — выбери лучший. Папка «{rel_out(out_dir)}»"
            state["progress"] = 1.0
    except utils.Cancelled:
        with state_lock:
            state["message"] = "Остановлено"
            state["progress"] = None
    finally:
        utils.remove_log_listener(_on_log)
        with state_lock:
            state["running"] = False
            state["finished"] = time.time()


def localize_job(req):
    """Локализация: тот же голос на языке страны + субтитры на новом языке + N уникальных вариаций."""
    from clipper import localize
    from clipper.ownvideo import analyze, render_own
    utils.cancel_event.clear()
    utils.add_log_listener(_on_log)
    apply_strip(req)
    path = req["path"]
    country = req.get("country") if req.get("country") in localize.COUNTRIES else "BR"
    cname, target, hook_lang = localize.COUNTRIES[country]
    count = max(0, min(MAX_RANDOM, int(req.get("count") or 0)))
    subs = req.get("subs_style") or "tiktok"
    name = os.path.splitext(os.path.basename(path))[0]
    root = os.path.join(settings["output_dir"], "Локализация")
    work = os.path.join(root, "_work")
    os.makedirs(work, exist_ok=True)
    nums = [int(m.group(1)) for d in os.listdir(root) if (m := re.match(r"(\d{3,})\s", d))]
    out_dir = os.path.join(root, f"{(max(nums) + 1) if nums else 1:03d} — {time.strftime('%Y-%m-%d %H-%M')} — "
                                 f"{_safe_name(name, 30)} — {_safe_name(cname, 30)}")
    made = 0
    try:
        with state_lock:
            state["queue"][0]["status"] = "run"
            state["title"] = f"{name} → {cname}"
        _on_log(f"Локализую под страну «{cname}» ({target})…", 0.01)
        ekey = (settings.get("eleven_key") or "").strip()
        dubbed = os.path.join(work, f"{_safe_name(name, 40)}_{target}.mp4")
        if (req.get("mode") or "tts") == "dub":
            flac, vtt = localize.dub(path, target, ekey, work,
                                     source_lang=req.get("source_lang") or None,
                                     cloning_strength=int(req.get("cloning") or 7),
                                     on_progress=lambda p: _on_log(f"Озвучка «{cname}»: ElevenLabs работает…", p * 0.5))
            localize.mux(path, flac, dubbed)
            words = localize.vtt_words(vtt)
        else:
            from clipper import voiceover
            _on_log("Распознаю речь в видео…", 0.02)
            src = analyze(path, work, settings["quality"] if settings.get("quality") not in (None, "", "off") else "small",
                          req.get("source_lang") or None, True)
            engine = req.get("translator") or ("auto" if req.get("ai_translate", True) else "google")
            ai_key = (settings.get("api_key") or "").strip()
            audio, words = voiceover.voiceover(
                path, _load_words(src), target, cname, ekey, work, os.path.join(DATA, "models"),
                voice=req.get("voice") or settings.get("eleven_voice") or None, quality=req.get("tts_quality") or "eco",
                src_lang=req.get("source_lang") or None, ai_key=ai_key or None, ai_model=Config().llm_model,
                keep_bg=req.get("keep_bg", True), engine=engine,
                deepl_key=(settings.get("deepl_key") or "").strip() or None,
                on_progress=lambda p: _set_progress(0.05 + p * 0.45))
            localize.mux(path, audio, dubbed)
        _on_log("Озвучка готова. Готовлю видео…", 0.5)
        info = analyze(dubbed, work, "small", None, False)
        band = info.get("band")
        overlays = []
        from clipper import screentext
        try:
            blocks = screentext.find_text_blocks(path, float(info["duration"]), max_blocks=8)
        except Exception as e:
            blocks = []
            _on_log(f"⚠ Не смогла разобрать текст в кадре ({str(e)[:80]})")
        if blocks:
            # субтитры — тот текст, что меняется; неподвижный заголовок субтитрами не считаем
            band, blocks = screentext.split_blocks(blocks)
        if req.get("overlay_text", True) and blocks:
            ai_key = (settings.get("api_key") or "").strip()
            try:
                _on_log("Перевожу надписи в кадре (заголовки, подписи)" + ("" if ai_key else " — без ИИ: распознавание Windows + переводчик") + "…", 0.5)
                overlays = screentext.translate_overlays(
                    path, float(info["duration"]), blocks, cname, target, ai_key or None, Config().llm_model,
                    src_lang=req.get("source_lang") or None,
                    engine=req.get("translator") or "auto", deepl_key=(settings.get("deepl_key") or "").strip() or None)
                _on_log(f"Надписей переведено: {len(overlays)}" if overlays else "Надписей, кроме субтитров, не нашла")
            except utils.Cancelled:
                raise
            except Exception as e:
                overlays = []
                _on_log(f"⚠ Перевести надписи в кадре не получилось ({str(e)[:160]})")
        screen_look = None
        if band and req.get("sub_text", "speech") == "screen" and req.get("cover_old", True) and subs != "off":
            ai_key = (settings.get("api_key") or "").strip()
            if not ai_key:
                _on_log("⚠ Чтобы перевести тот же текст с экрана, нужен ключ Anthropic в Настройках — "
                        "пока ставлю субтитры по новой озвучке")
            else:
                try:
                    _on_log("Перевожу текст старых субтитров…", 0.5)
                    sw, screen_look, segs = screentext.localize_screen_text(
                        path, band, float(info["duration"]), cname, target, ai_key, Config().llm_model)
                    if sw:
                        words = sw
                        _on_log(f"Готово: {len(segs)} надписей переведены, стоят на своих местах и в своё время")
                    else:
                        screen_look = None
                        _on_log("Текста в полосе не прочитала — ставлю субтитры по новой озвучке")
                except utils.Cancelled:
                    raise
                except Exception as e:
                    screen_look = None
                    _on_log(f"⚠ Перевести текст с экрана не получилось ({str(e)[:120]}) — ставлю субтитры по озвучке")
        with open(info["words_file"], "w", encoding="utf-8") as fh:
            json.dump(words, fh, ensure_ascii=False)
        if not words and subs != "off":
            _on_log("Субтитров на новом языке нет — ролики будут без них")
        os.makedirs(out_dir, exist_ok=True)
        with state_lock:
            state["out_dir"] = out_dir
        base = {"subs_style": subs if words else "off", "hook": "", "endcard": "", "use_assets": bool(req.get("use_assets"))}
        if overlays:
            base["overlays"] = overlays
            base["no_flip"] = True
        if screen_look:
            # переведённые надписи: каждая целиком, на всё своё время, цветом и капсом как в оригинале
            base["subs_style"] = "classic"
            base["sub_look"] = dict(screen_look)
        if band and req.get("cover_old", True):
            base["cover"] = {"y0": band[0], "y1": band[1], "mode": req.get("cover_mode") or "blur"}
            base["subs_y"] = (band[0] + band[1]) / 2
            _on_log("Нашла старые субтитры — закрою их и поставлю новые на том же месте")
        elif band:
            base["no_flip"] = True
            _on_log("⚠ В видео есть вшитые старые субтитры, а закрывать их выключено — они останутся на старом языке. "
                    "Варианты не будут отзеркаливаться, чтобы текст не перевернулся")
        jobs = []
        if req.get("keep_clean", True):
            jobs.append(("clean", dict(base)))
        variants = random_variants(base, count) if count else []
        if variants:
            treq = {**req, "hook_lang": hook_lang or "en", "_used": set()}
            if not hook_lang:
                treq["rand_hooks"] = treq["rand_ends"] = False
            fill_texts(variants, words, treq)
        if screen_look:
            for v in variants:   # в каждом варианте переведённый текст остаётся целиком
                v["subs_style"] = "classic"
                v["sub_look"] = {**(v.get("sub_look") or screen_look), "chars": 400, "anchor": True, "upper": screen_look.get("upper")}
        jobs += [("var", v) for v in variants]
        total = len(jobs)
        for k, (kind, v) in enumerate(jobs, 1):
            utils.check_cancel()
            _on_log(f"Собираю видео {k} из {total}", 0.5 + 0.5 * (k - 1) / max(1, total))
            opts = {key: v.get(key) for key in OWN_KEYS if v.get(key) is not None}
            if v.get("use_assets"):
                for key in ("watermark", "wm_pos", "music", "music_vol"):
                    opts[key] = settings.get(key)
            label = "озвучка" if kind == "clean" else f"вариант{k - (1 if jobs[0][0] == 'clean' else 0)}"
            out = own_file(out_dir, k, path, f"_{country}_{label}")
            try:
                res = render_own(info, opts, out)
                insert_into(res["file"], req, _on_log)
                made += 1
                summ = "без уникализации" if kind == "clean" else variant_summary(opts)
                with state_lock:
                    state["clips"].append({"rank": k, "file": res["file"],
                                           "title": f"{cname}: " + ("чистая озвучка" if kind == "clean" else f"вариант {k - (1 if jobs[0][0] == 'clean' else 0)}"),
                                           "why": summ, "timestamp": "", "start": 0, "end": res["duration"],
                                           "duration": res["duration"], "thumb": res.get("thumb"), "kind": "loc",
                                           "format": res.get("format")})
            except utils.Cancelled:
                raise
            except Exception as e:
                traceback.print_exc()
                _on_log(f"⚠ Видео {k}: не получилось ({friendly_error(e)[:120]})")
        with state_lock:
            state["queue"][0].update(status="done", clips=made)
            state["message"] = f"Готово! «{cname}»: видео {made} → папка «{rel_out(out_dir)}»"
            state["progress"] = 1.0
    except utils.Cancelled:
        with state_lock:
            state["message"] = "Остановлено"
            state["progress"] = None
            state["queue"][0]["status"] = "stopped"
    except Exception as e:
        traceback.print_exc()
        msg = str(e) if e.__class__.__name__ == "DubError" else friendly_error(e)
        with state_lock:
            state["queue"][0].update(status="error", error=msg)
            state["error"] = msg
            state["message"] = "Ошибка"
            state["progress"] = None
    finally:
        utils.remove_log_listener(_on_log)
        with state_lock:
            state["running"] = False
            state["finished"] = time.time()


def inserts_for(inserts, path):
    """Вставки для конкретного видео: у вставки может быть своя секунда для каждого видео пакета."""
    out = []
    for it in inserts or []:
        it = dict(it)
        per = it.pop("at_by_path", None) or {}
        if path in per and per[path] is not None:
            if per[path] == "skip":
                continue
            it["at"] = per[path]
        out.append(it)
    return out


def own_batch_job(paths, req):
    """Пакетная обработка своих видео: в каждом сама находит полосу старых субтитров."""
    from clipper.ownvideo import analyze, render_own
    utils.cancel_event.clear()
    utils.add_log_listener(_on_log)
    apply_strip(req)
    work = os.path.join(settings["output_dir"], "Мои видео", "_work")
    out_dir = own_run_dir(bool(req.get("inserts")), f"пакет {len(paths)} видео" +
                          (f" × {int(req['random'])} случайных" if req.get("random") else
                           f" × {len(req['variants'])} вар." if req.get("variants") else ""))
    with state_lock:
        state["out_dir"] = out_dir
    ok = 0
    try:
        for qi, path in enumerate(paths):
            utils.check_cancel()
            with state_lock:
                state["queue"][qi]["status"] = "run"
            _on_log(f"Видео {qi + 1} из {len(paths)}: {os.path.basename(path)}", qi / len(paths))
            try:
                if req.get("random"):
                    variants = random_variants({k: req.get(k) for k in OWN_KEYS if req.get(k) is not None
                                                and k not in ("cover", "logo", "subs_y", "inserts")} | {"use_assets": req.get("use_assets")},
                                               int(req["random"]), platform=req.get("platform"))
                else:
                    variants = [v for v in (req.get("variants") or []) if isinstance(v, dict)][:5]
                want_subs = any(x.get("subs_style", "off") != "off" for x in (variants or [req]))
                want_words = want_subs or (req.get("random") and (req.get("rand_hooks") or req.get("rand_ends")))
                info = analyze(path, work, settings["quality"] if settings["quality"] != "off" else "small",
                               settings["language"] or None, bool(req.get("transcribe", True)) and bool(want_words))
                if req.get("random"):
                    fill_texts(variants, _load_words(info), req)
                    for v in variants:
                        v["random_texts"] = True
                base_opts = {k: req.get(k) for k in ("subs_style", "hook", "endcard", "look", "radius", "gap", "vignette",
                                                     "grain", "speed", "rotate", "cover_img", "cover_imgs", "cover_pos", "cover_secs")
                             if req.get(k) is not None}
                base_opts["inserts"] = inserts_for(req.get("inserts"), path)
                mode = req.get("cover_mode", "blur")
                band = info.get("band")
                if band and mode == "off":
                    base_opts["no_flip"] = True
                if band and mode != "off":
                    base_opts["cover"] = {"y0": band[0], "y1": band[1], "mode": mode}
                    if req.get("same_place", True):
                        base_opts["subs_y"] = (band[0] + band[1]) / 2
                if req.get("logo_mode") in ("blur", "replace") and info.get("logo"):
                    base_opts["logo"] = dict(info["logo"], mode=req["logo_mode"])
                    if req["logo_mode"] == "replace":
                        base_opts["logo"]["image"] = req.get("logo_image") or ""
                base = os.path.splitext(os.path.basename(path))[0]
                note = "субтитры заменены" if (band and mode != "off") else "старых субтитров не нашла"
                jobs = []
                for vi, v in enumerate(variants or [None]):
                    o = dict(base_opts)
                    use_assets = req.get("use_assets")
                    if v:
                        o.update({k: v[k] for k in OWN_KEYS if k in v and k not in ("cover", "logo", "inserts")
                                  and not (k == "subs_y" and "subs_y" in base_opts)})
                        if base_opts.get("no_flip") and o.get("rotate") == "hflip":
                            o["rotate"] = "none"
                        use_assets = v.get("use_assets", use_assets)
                    o.pop("no_flip", None)
                    pick_cover(o, vi)
                    apply_platform(o, req.get("platform"), info)
                    if use_assets:
                        for k in ("watermark", "wm_pos", "music", "music_vol"):
                            o[k] = settings.get(k)
                    jobs.append((vi + 1, v, o))
                made = 0
                for vk, v, o in jobs:
                    utils.check_cancel()
                    out = own_file(out_dir, qi + 1, path, f"_вариант{vk}" if variants else "")
                    if variants:
                        _on_log(f"Видео {qi + 1} из {len(paths)}, вариант {vk} из {len(jobs)}",
                                (qi + (vk - 1) / len(jobs)) / len(paths))
                    res = render_own(info, o, out)
                    made += 1
                    card = {"rank": vk, "file": res["file"], "timestamp": "", "start": 0, "end": res["duration"],
                            "duration": res["duration"], "thumb": res.get("thumb"), "format": res.get("format")}
                    if variants:
                        card.update(kind="own_var", group=path, title=f"{os.path.basename(path)} · Вариант {vk}",
                                    why=variant_summary(o))
                    else:
                        card.update(kind="own", title=os.path.basename(res["file"]), why=note)
                    with state_lock:
                        state["clips"].append(card)
                        state["out_dir"] = out_dir
                ok += 1
                with state_lock:
                    state["queue"][qi].update(status="done", title=os.path.basename(path) + " — " + note +
                                              (f", вариантов: {made}" if variants else ""))
            except utils.Cancelled:
                raise
            except Exception as e:
                traceback.print_exc()
                with state_lock:
                    state["queue"][qi].update(status="error", error=friendly_error(e))
        with state_lock:
            state["message"] = (f"Готово! Обработано видео: {ok} из {len(paths)} → папка «{rel_out(out_dir)}»" +
                                (" — в каждом выбери лучший вариант" if (req.get("variants") or req.get("random")) else ""))
            state["progress"] = 1.0
    except utils.Cancelled:
        with state_lock:
            state["message"] = "Остановлено"
            state["progress"] = None
            for q in state["queue"]:
                if q["status"] in ("run", "wait"):
                    q["status"] = "stopped"
    finally:
        utils.remove_log_listener(_on_log)
        with state_lock:
            state["running"] = False
            state["finished"] = time.time()


LAYOUT_RU = {"top": "стример сверху", "bottom": "стример снизу", "pip": "стример в окошке"}


def react_job(req):
    """Реакция стримера + свой геймплей: моменты стрима → камера стримера над геймплеем (или окном поверх)
    → на каждый момент несколько случайных вариаций с разными хуками, концовками и уникализацией."""
    import random as _random
    from clipper import react
    from clipper.render import render_clip, make_thumbnail
    utils.cancel_event.clear()
    utils.add_log_listener(_on_log)
    rnd = _random.Random()
    source = req["source"]
    games = [g for g in req["gameplay"] if os.path.isfile(g)]
    per = max(1, min(MAX_RANDOM, int(req.get("per_moment") or 10)))
    layout_mode = req.get("layout") if req.get("layout") in react.LAYOUT_MODES else "top"
    game_vol = max(0.0, min(1.0, float(req.get("game_vol") or 0)))
    subs = req.get("subs_style") or "off"
    s = dict(settings)
    cfg = make_cfg(s)
    apply_strip(req)
    cfg.num_clips = max(1, min(50, int(req.get("moments") or 10)))
    cfg.render = {"format": "vertical", "subs_style": subs}
    cfg.hook_mode = "off"
    wants_lang = (req.get("rand_hooks") or req.get("rand_ends")) and (req.get("hook_lang") or "auto") == "auto"
    cfg.transcribe = subs != "off" or bool(wants_lang) or cfg.use_llm
    cfg.want_words = bool(wants_lang) or bool(req.get("rand_hooks") and cfg.use_llm)
    if cfg.transcribe and settings["quality"] == "off":
        cfg.whisper_model = "small"
    work = os.path.join(settings["output_dir"], "Реакции", "_work")
    os.makedirs(work, exist_ok=True)
    gp_len = {}
    for g in games:
        try:
            gp_len[g] = probe_duration_safe(g)
        except Exception:
            gp_len[g] = 0.0
    ctx = {"dir": None, "made": 0, "moms": 0}
    req["_used"] = set()  # хуки и концовки не повторяются между моментами, пока есть свежие
    vprep = None
    if (req.get("voice_ins") or {}).get("text"):         # своя фраза голосом в нужную секунду (с паузой или поверх)
        from clipper import voiceline
        _on_log("Перевожу и озвучиваю голосовую вставку…")
        vprep = voiceline.prepare(req["voice_ins"], settings, DATA, work)

    def out_dir_for(info):
        if not ctx["dir"]:
            root = os.path.join(settings["output_dir"], "Реакции")
            os.makedirs(root, exist_ok=True)
            nums = [int(m.group(1)) for d in os.listdir(root) if (m := re.match(r"(\d{3,})\s", d))]
            name = f"{(max(nums) + 1) if nums else 1:03d} — {time.strftime('%Y-%m-%d %H-%M')} — {_safe_name(info.get('title') or 'стрим', 40)}"
            ctx["dir"] = os.path.join(root, name)
            os.makedirs(ctx["dir"], exist_ok=True)
            with state_lock:
                state["out_dir"] = ctx["dir"]
                state["title"] = info.get("title")
        return ctx["dir"]

    def on_moment(rank, total, m, md, words, info):
        out_dir = out_dir_for(info)
        ctx["moms"] += 1
        ctx["title"] = info.get("title")
        dur = float(m.end - m.start)
        _on_log(f"Момент {rank} из {total}: ищу камеру стримера…", (rank - 1) / total)
        cam = react.find_cam(md, m.start, m.end)
        _on_log(f"Момент {rank}: " + ("камера стримера найдена" if cam else "камеру не нашла — беру кадр стрима целиком"))
        reaction = os.path.join(work, f"r{rank:02d}_{int(time.time())}.mp4")
        react.extract_reaction(md, m.start, m.end, cam, reaction)
        try:
            rdims = react.probe(reaction)
            rw = react.rel_words(words, m.start, m.end)
            base = {"subs_style": subs, "hook": "", "endcard": "", "use_assets": bool(req.get("use_assets"))}
            variants = random_variants(base, per, rnd)
            fill_texts(variants, rw, req)
            try:
                from clipper.transcribe import words_to_text
                mtext = getattr(m, "transcript", "") or words_to_text(rw)
            except Exception:
                mtext = getattr(m, "transcript", "") or ""
            caps = clip_captions(mtext, m.title or "", info.get("title") or "", per, settings.get("language"))
            first_base = None
            for k, v in enumerate(variants, 1):
                utils.check_cancel()
                _on_log(f"Момент {rank} из {total}, видео {k} из {per}", (rank - 1 + (k - 1) / per) / total)
                g = rnd.choice(games)
                off = rnd.uniform(0, max(0.0, gp_len.get(g, 0) - dur - 1))
                corner = rnd.choice(["tl", "tr", "bl", "br"])
                layout = react.pick_layout(layout_mode, rnd)
                stacked = os.path.join(work, f"s{rank:02d}_{k:03d}_{int(time.time())}.mp4")
                try:
                    _, split = react.stack(reaction, rdims, bool(cam), g, off, dur, stacked, layout, corner, game_vol)
                    opts = {key: v[key] for key in OWN_KEYS if key in v and key not in ("cover", "inserts", "subs_y")}
                    opts["format"] = "original"
                    opts["subs_style"] = v.get("subs_style", subs)
                    if split is not None:
                        opts["subs_y"] = split  # субтитры — на линии раздела стримера и геймплея
                    if v.get("use_assets"):
                        for key in ("watermark", "wm_pos", "music", "music_vol"):
                            opts[key] = settings.get(key)
                    ts = float(opts.pop("trim_start", 0) or 0)
                    te = float(opts.pop("trim_end", 0) or 0)
                    if dur - ts - te < max(3.0, dur * 0.8):
                        ts = te = 0.0
                    media = {"src": stacked, "headers": None, "audio_src": None, "audio_headers": None,
                             "width": 1080, "height": 1920}
                    nm = f"{rank:02d}-{k:03d}_{_safe_name(m.title or info.get('title') or 'реакция', 30)}"
                    if k == 1 or not first_base:
                        first_base = first_base or nm
                        out = os.path.join(out_dir, nm + ".mp4")
                    else:  # остальные вариации момента — в папке с тем же именем, что и первое видео
                        vdir = os.path.join(out_dir, first_base)
                        os.makedirs(vdir, exist_ok=True)
                        out = os.path.join(vdir, nm + ".mp4")
                    res = render_clip(media, ts, dur - te, out, opts, rw, None)
                    if vprep:
                        from clipper import voiceline
                        voiceline.apply(out, vprep)
                        if vprep["pause"]:
                            res["duration"] = res["duration"] + vprep["dur"]
                    thumb = make_thumbnail(out, os.path.splitext(out)[0] + ".jpg")
                    ctx["made"] += 1
                    with state_lock:
                        state["clips"].append({"rank": ctx["made"], "file": out, "title": f"Момент {rank} · видео {k}",
                                               "why": LAYOUT_RU.get(layout, "") + ", " + variant_summary(opts),
                                               "timestamp": "", "start": 0,
                                               "end": res["duration"], "duration": round(res["duration"], 2),
                                               "thumb": thumb, "kind": "react", "format": res.get("format")})
                        state["message"] = f"Готово видео: {ctx['made']}"
                    if caps:
                        save_captions({"file": out, "caption": caps[(k - 1) % len(caps)]})
                except utils.Cancelled:
                    raise
                except Exception as e:
                    traceback.print_exc()
                    _on_log(f"⚠ Момент {rank}, видео {k}: не получилось ({str(e)[:120]})")
                finally:
                    try:
                        os.remove(stacked)
                    except OSError:
                        pass
        finally:
            try:
                os.remove(reaction)
            except OSError:
                pass

    try:
        with state_lock:
            state["queue"][0]["status"] = "run"
        report = run_pipeline(source, cfg, on_moment=on_moment)
        with state_lock:
            state["queue"][0].update(status="done", clips=ctx["made"], title=(report.get("video") or {}).get("title"))
        if ctx["made"]:
            seen_add(source, "react", ctx["moms"], ctx["made"], (report.get("video") or {}).get("title") or ctx.get("title"))
            state["message"] = (f"Готово! Видео: {ctx['made']} → папка «{rel_out(ctx['dir'])}»" if ctx["made"]
                                else "Ярких моментов не нашлось. Попробуй другой стрим или больше моментов.")
            state["progress"] = 1.0
    except utils.Cancelled:
        with state_lock:
            state["message"] = "Остановлено"
            state["progress"] = None
            for q in state["queue"]:
                if q["status"] in ("run", "wait"):
                    q["status"] = "stopped"
    except Exception as e:
        traceback.print_exc()
        msg = friendly_error(e)
        with state_lock:
            state["queue"][0].update(status="error", error=msg)
            state["error"] = msg
            state["message"] = "Ошибка"
            state["progress"] = None
    finally:
        utils.remove_log_listener(_on_log)
        with state_lock:
            state["running"] = False
            state["finished"] = time.time()


def probe_duration_safe(path):
    from clipper.utils import probe_duration
    try:
        return float(probe_duration(path))
    except Exception:
        return 0.0


def task_job(kind, fn, *args):
    """Фоновая задача редактирования (подрезка, склейка): показывает прогресс и результат."""
    utils.cancel_event.clear()
    from clipper import meta
    meta.STRIP["on"] = bool(settings.get("strip_meta", True))
    utils.add_log_listener(_on_log)
    try:
        res = fn(*args)
        save_captions(res)
        with state_lock:
            state["result"] = {"kind": kind, "data": res}
            if kind == "recut":
                state["message"] = "Готово! Клип пересобран"
            elif kind == "own_analyze":
                state["message"] = "Видео готово к обработке — настрой и нажми «Собрать»"
            elif kind == "own_render":
                state["message"] = f"Готово! Сохранено в папку «{rel_out(os.path.dirname(res['file']))}»"
                state["out_dir"] = os.path.dirname(res["file"])
                state["clips"] = [{"rank": 0, "file": res["file"], "title": os.path.basename(res["file"]),
                                   "timestamp": "", "start": 0, "end": res["duration"], "duration": res["duration"],
                                   "thumb": res.get("thumb"), "kind": "own", "format": res.get("format")}]
            elif kind == "previews":
                state["message"] = (f"Готово! Превью: {len(res['files'])} шт. → папка «Превью»"
                                    if res["files"] else "Не получилось нарисовать превью")
                state["out_dir"] = res["dir"]
            elif kind == "music":
                state["message"] = f"Готово! «{os.path.basename(res['file'])}» → папка «Музыка»"
                state["out_dir"] = os.path.dirname(res["file"])
            elif kind == "ytvideo":
                state["message"] = f"Готово! «{os.path.basename(res['file'])}» → папка «YouTube», рядом «Публикация.txt»"
                state["out_dir"] = res["dir"]
            elif kind == "brshort":
                state["message"] = f"Готово! «{os.path.basename(res['file'])}» → папка «Шортсы Бразилия», рядом тексты для публикации"
                state["out_dir"] = res["dir"]
            elif kind == "brauto":
                state["message"] = res["message"]
                state["out_dir"] = res.get("dir")
            elif kind == "strip":
                state["message"] = (f"Готово! Очищено файлов: {len(res['files'])} → папка «Без метаданных»"
                                    if res["files"] else "Ни один файл не удалось очистить")
                state["out_dir"] = res["dir"]
            elif kind == "concat":
                state["message"] = "Готово! Ролик склеен"
                card = {"rank": 0, "file": res["file"], "title": "Склейка: клипы " + ", ".join(f"#{r}" for r in res["ranks"]),
                        "timestamp": "", "start": 0, "end": res["duration"], "duration": res["duration"],
                        "thumb": res.get("thumb"), "kind": "concat"}
                state["clips"] = [card]
            state["progress"] = 1.0
    except utils.Cancelled:
        with state_lock:
            state["message"] = "Остановлено"
            state["progress"] = None
    except Exception as e:
        traceback.print_exc()
        with state_lock:
            state["error"] = friendly_error(e)
            state["message"] = "Ошибка"
            state["progress"] = None
    finally:
        utils.remove_log_listener(_on_log)
        with state_lock:
            state["running"] = False
            state["finished"] = time.time()


def compose_job(req):
    from clipper.composer import compose, SourceCache
    utils.cancel_event.clear()
    utils.add_log_listener(_on_log)
    try:
        d = req["dir"]
        with open(os.path.join(d, "report.json"), encoding="utf-8") as f:
            rep = json.load(f)
        clips = {c["rank"]: c for c in rep["clips"]}
        for c in clips.values():
            c.setdefault("source", rep["video"].get("source"))
            if not os.path.isabs(c["file"]):
                c["file"] = os.path.join(d, os.path.basename(c["file"]))
        targets = list(clips.values()) if req.get("all") else [clips[int(req["rank"])]]
        layout = 3 if int(req.get("layout", 2)) == 3 else 2
        cache = SourceCache()
        done = 0
        for k, target in enumerate(targets):
            slots = []
            for s in req["slots"][:layout]:
                mode = s.get("mode", "auto")
                if s["type"] == "self":
                    slots.append({"type": "clip", "clip": target, "mode": mode})
                elif s["type"] == "clip":
                    slots.append({"type": "clip", "clip": clips[int(s["rank"])], "mode": mode})
                else:
                    if not s.get("path"):
                        raise RuntimeError("Выбери видео с компьютера для каждой части, где стоит «Видео с компьютера»")
                    slots.append({"type": "file", "path": s["path"].strip().strip('"'), "random": bool(s.get("random")), "mode": mode})
            base = os.path.splitext(target["file"])[0]
            out = f"{base}_split{layout}.mp4"
            srt = base + ".srt" if req.get("subs") else None
            _on_log(f"Собираю сплит-экран {k + 1} из {len(targets)}", k / len(targets))
            try:
                ratio = None if req.get("auto_heights", True) else float(req.get("ratio", 0.5))
                style = {k: settings.get(k) for k in ("look", "radius", "gap", "vignette", "grain")}
                compose(slots, out, float(target["end"]) - float(target["start"]), layout,
                        ratio, int(req.get("audio", 0)), srt, cache, style)
            except utils.Cancelled:
                raise
            except Exception as e:
                if len(targets) == 1:
                    raise
                _on_log(f"Клип #{target['rank']} пропущен: {str(e)[:150]}")
                continue
            card = dict(target, file=out, title=f"Сплит {layout}: " + (target.get("title") or f"момент {target['timestamp']}"),
                        why="", vertical=True)
            _on_clip(card)
            done += 1
        with state_lock:
            state["out_dir"] = d
            state["title"] = rep["video"].get("title")
            state["message"] = f"Готово! Сплит-экранов: {done}"
            state["progress"] = 1.0
    except utils.Cancelled:
        with state_lock:
            state["message"] = "Остановлено"
            state["progress"] = None
    except Exception as e:
        traceback.print_exc()
        with state_lock:
            state["error"] = friendly_error(e)
            state["message"] = "Ошибка"
            state["progress"] = None
    finally:
        utils.remove_log_listener(_on_log)
        with state_lock:
            state["running"] = False
            state["finished"] = time.time()


def friendly_error(e):
    t = str(e)
    low = t.lower()
    if isinstance(e, UserFacingError):
        return t
    if "not currently live" in low or "is offline" in low:
        return ("Это ссылка на канал, а не на запись. Открой вкладку «Видео»/«Записи» на канале, "
                "выбери нужный стрим и вставь ссылку на него (например, twitch.tv/videos/…).")
    if "unsupported url" in low:
        return "Этот сайт не поддерживается или ссылка неверная."
    if "confirm your age" in low or "inappropriate for some users" in low:
        from clipper.downloader import LOGIN_HELP
        return LOGIN_HELP
    if "private" in low or "sign in" in low or "login" in low:
        return "Видео закрыто или требует входа в аккаунт."
    if "error opening input" in low and "no such file" in low:
        return "Исходное видео не найдено: его переименовали, переместили или удалили после выбора. Выбери видео заново (кнопка «Выбрать видео»)."
    if "no space" in low or "errno 28" in low:
        return "Закончилось место на диске."
    if "getaddrinfo" in low or "connection" in low or "timed out" in low:
        return "Нет соединения с интернетом или сайт не отвечает. " + t[:200]
    return t[:500] or type(e).__name__


URL_RE = re.compile(r"(https?://[^\s\"'<>]+)", re.I)
BARE_RE = re.compile(r"^(?:www\.)?[\w-]+(?:\.[\w-]+)+/\S*$", re.I)


def normalize_source(raw):
    s = (raw or "").strip().strip('"').strip("'").strip()
    if not s:
        return None
    if os.path.isfile(s):
        return s
    m = URL_RE.search(s)
    if m:
        return m.group(1).rstrip(".,;)")
    first = s.split()[0]
    if BARE_RE.match(first):  # twitch.tv/videos/123 без https://
        return "https://" + first
    return None


class WarmPS:
    """PowerShell, запущенный заранее с загруженным WinForms: окно выбора файла открывается мгновенно."""
    HOST = (
        "Add-Type -AssemblyName System.Windows.Forms\n"
        "[System.Windows.Forms.Application]::EnableVisualStyles()\n"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        "[Console]::Out.WriteLine('<<READY>>'); [Console]::Out.Flush()\n"
        "while (($l = [Console]::In.ReadLine()) -ne $null) {\n"
        "  $global:res = ''\n"
        "  try { $s = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String($l)); . ([scriptblock]::Create($s)) | Out-Null } catch { $global:res = '' }\n"
        "  [Console]::Out.WriteLine('<<R>>' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$global:res)))\n"
        "  [Console]::Out.Flush()\n"
        "}\n")

    def __init__(self):
        self.p = None
        self.lock = threading.Lock()

    def start(self):
        if os.name != "nt" or (self.p and self.p.poll() is None):
            return
        import base64
        enc = base64.b64encode(self.HOST.encode("utf-16-le")).decode()
        try:
            self.p = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      creationflags=0x08000000)
            line = self.p.stdout.readline()
            if b"<<READY>>" not in line:
                raise RuntimeError("нет ответа")
        except Exception as e:
            print("Быстрое окно выбора недоступно:", e)
            self.p = None

    def run(self, script):
        import base64
        # если прошлое окно выбора ещё открыто (например, спряталось за другими окнами) — не ждём его,
        # а открываем новое отдельным процессом
        if not self.lock.acquire(timeout=0.5):
            print("Окно выбора уже открыто — открываю ещё одно отдельно")
            return None
        self.lock.release()
        with self.lock:
            self.start()
            if not self.p:
                return None
            try:
                self.p.stdin.write(base64.b64encode(script.encode("utf-16-le")) + b"\n"); self.p.stdin.flush()
                while True:
                    line = self.p.stdout.readline()
                    if not line:
                        raise RuntimeError("процесс закрылся")
                    if line.startswith(b"<<R>>"):
                        out = base64.b64decode(line[5:].strip()).decode("utf-8", "replace")
                        break
            except Exception as e:
                print("Быстрое окно выбора сломалось:", e)
                try: self.p.kill()
                except Exception: pass
                self.p = None
                return None
        threading.Thread(target=self.start, daemon=True).start()
        return out


WARM_PS = WarmPS()
PICKED = set()          # файлы, выбранные пользователем (их можно показывать в редакторе вставки)


def pick_dialog(kind):
    """Родное окно выбора файла/папки Windows (поверх всех окон)."""
    if os.name != "nt":
        return None
    import base64
    filters = {
        "file": ("Видео и картинки|*.mp4;*.mkv;*.mov;*.avi;*.webm;*.flv;*.ts;*.m4v;*.png;*.jpg;*.jpeg;*.webp;*.gif|Все файлы|*.*", "Выбери видео или картинку"),
        "image": ("Картинки|*.png;*.jpg;*.jpeg;*.webp|Все файлы|*.*", "Выбери логотип (лучше PNG с прозрачным фоном)"),
        "images": ("Картинки|*.png;*.jpg;*.jpeg;*.webp|Все файлы|*.*", "Выбери картинки превью (можно несколько — по одной на вариацию)"),
        "video": ("Видео|*.mp4;*.mkv;*.mov;*.avi;*.webm;*.flv;*.ts;*.m4v|Все файлы|*.*", "Выбери видео"),
        "audio": ("Музыка|*.mp3;*.wav;*.m4a;*.aac;*.ogg;*.flac;*.opus|Все файлы|*.*", "Выбери музыку"),
    }
    multi = kind in ("videos", "images")
    if kind == "videos":
        kind = "video"
    if kind in filters:
        flt, title = filters[kind]
        dlg = ("$d = New-Object System.Windows.Forms.OpenFileDialog\n"
               f"$d.Filter = '{flt}'\n"
               f"$d.Title = '{title}'\n"
               + ("$d.Multiselect = $true\n" if multi else "") +
               "$ok = $d.ShowDialog($owner)\n"
               "if ($ok -eq [System.Windows.Forms.DialogResult]::OK) { $res = ($d.FileNames -join \"`n\") }\n")
    else:
        dlg = ("$d = New-Object System.Windows.Forms.FolderBrowserDialog\n"
               "$d.Description = 'Куда сохранять клипы'\n"
               "$ok = $d.ShowDialog($owner)\n"
               "if ($ok -eq [System.Windows.Forms.DialogResult]::OK) { $res = $d.SelectedPath }\n")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms\n"
        "[System.Windows.Forms.Application]::EnableVisualStyles()\n"
        # невидимое окно-владелец «поверх всех» — иначе диалог открывается за окном программы
        "$owner = New-Object System.Windows.Forms.Form\n"
        "$owner.TopMost = $true; $owner.ShowInTaskbar = $false; $owner.Opacity = 0\n"
        "$owner.StartPosition = 'CenterScreen'; $owner.Width = 10; $owner.Height = 10\n"
        "$owner.Show(); $owner.Activate()\n"
        "$res = ''\n" + dlg +
        "$owner.Close()\n"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        "Write-Output $res\n"
    )
    fast = WARM_PS.run(script.replace("Write-Output $res\n", "$global:res = $res\n")
                       .replace("Add-Type -AssemblyName System.Windows.Forms\n[System.Windows.Forms.Application]::EnableVisualStyles()\n", ""))
    if fast is not None:
        out = fast.strip().splitlines()
        if multi:
            return [x.strip() for x in out if x.strip() and os.path.isfile(x.strip())]
        path = out[-1].strip() if out else ""
        print("Выбрано:", repr(path))
        return path or None
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    try:
        r = utils.run(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                      capture_output=True, check=False, timeout=900)
    except Exception as e:
        print("Окно выбора не открылось:", e)
        return None
    out = r.stdout.decode("utf-8", "replace").strip().splitlines()
    if r.returncode != 0 or r.stderr.strip():
        print("Окно выбора: код", r.returncode, r.stderr.decode("utf-8", "replace")[-500:])
    if multi:
        files = [x.strip() for x in out if x.strip() and os.path.isfile(x.strip())]
        print("Выбраны файлы:", files)
        return files
    path = out[-1].strip() if out else ""
    print("Выбран файл:" if kind == "file" else "Выбрана папка:", repr(path))
    return path or None


def inside(path, base):
    try:
        path, base = os.path.realpath(path), os.path.realpath(base)
        return os.path.commonpath([path, base]) == base
    except ValueError:
        return False


VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".m4v")
LIB_CACHE_FILE = os.path.join(DATA, "library_cache.json")
THUMBS = os.path.join(DATA, "thumbs")
_lib_cache = {}
try:
    with open(LIB_CACHE_FILE, encoding="utf-8") as _f:
        _lib_cache = json.load(_f)
except Exception:
    pass


def _duration_cached(path, mtime):
    key = f"{path}|{int(mtime)}"
    if key in _lib_cache:
        return _lib_cache[key]
    try:
        d = round(utils.probe_duration(path), 1)
    except Exception:
        d = None
    _lib_cache[key] = d
    return d


CAP_FILE = os.path.join(DATA, "captions.json")
SEEN_FILE = os.path.join(DATA, "seen_sources.json")
seen_lock = threading.Lock()


def source_key(src):
    """Одна и та же запись стрима под разными ссылками → один ключ (YouTube/Twitch по id видео, файл — путь + размер).
    Ссылки на эфир канала (twitch.tv/имя, kick.com/имя) не запоминаем: там каждый раз новый эфир."""
    s = (src or "").strip()
    if not s:
        return None
    if os.path.isfile(s):
        try:
            return "file:" + os.path.normcase(os.path.abspath(s)) + "|" + str(os.path.getsize(s))
        except OSError:
            return None
    from urllib.parse import urlparse, parse_qs
    try:
        u = urlparse(s if "://" in s else "https://" + s)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    host = host[2:] if host.startswith("m.") else host
    parts = [x for x in u.path.split("/") if x]
    if host in ("youtube.com", "music.youtube.com", "youtu.be"):
        vid = (parse_qs(u.query).get("v") or [None])[0]
        if host == "youtu.be" and parts:
            vid = parts[0]
        elif not vid and len(parts) >= 2 and parts[0] in ("live", "shorts", "embed", "v"):
            vid = parts[1]
        return "yt:" + vid if vid else None
    if host.endswith("twitch.tv"):
        if len(parts) >= 2 and parts[0] == "videos":
            return "tw:" + parts[1]
        if "clip" in parts or host.startswith("clips."):
            return "twclip:" + parts[-1]
        if len(parts) >= 3 and parts[1] == "clip":
            return "twclip:" + parts[2]
        return None
    if host.endswith("kick.com") and len(parts) <= 1:
        return None
    if not host or not parts:
        return None
    return host + "/" + "/".join(parts).lower()


def _seen_load():
    try:
        with open(SEEN_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def seen_add(src, kind, moments, videos=None, title=None):
    k = source_key(src)
    if not k or not moments:
        return
    with seen_lock:
        _seen_seed()
        d = _seen_load()
        d.setdefault(k, []).append({"date": time.strftime("%Y-%m-%d %H:%M"), "kind": kind, "moments": int(moments),
                                    "videos": int(videos or moments), "title": (title or "")[:120], "src": src[:300]})
        d[k] = d[k][-20:]
        try:
            tmp = SEEN_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            os.replace(tmp, SEEN_FILE)
        except OSError as e:
            print("Не получилось запомнить ссылку:", e)


KIND_RU = {"clip": "нарезка", "react": "реакция + геймплей"}


def _plural(n, one, few, many):
    n = abs(int(n))
    return one if n % 10 == 1 and n % 100 != 11 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def _seen_seed():
    """Первый запуск: подхватить уже сделанные нарезки из папки результатов (report.json), чтобы помнить и старое."""
    if os.path.exists(SEEN_FILE):
        return
    d = {}
    base = settings.get("output_dir") or ""
    try:
        names = os.listdir(base) if os.path.isdir(base) else []
    except OSError:
        names = []
    for name in names:
        rep = os.path.join(base, name, "report.json")
        try:
            with open(rep, encoding="utf-8") as f:
                r = json.load(f)
            v = r.get("video") or {}
            src = v.get("source") or v.get("url") or ""
            k = source_key(src) or source_key(v.get("url") or "")
            n = len({c.get("rank") for c in (r.get("clips") or [])})
            if not k or not n:
                continue
            d.setdefault(k, []).append({"date": time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(rep))),
                                        "kind": "clip", "moments": n, "videos": n, "title": (v.get("title") or "")[:120],
                                        "src": src[:300]})
        except Exception:
            continue
    for k in d:
        d[k].sort(key=lambda h: h["date"])
    try:
        with open(SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        if d:
            print(f"Запомнила старые нарезки, ссылок: {len(d)}")
    except OSError:
        pass


def seen_warning(sources):
    """Текст предупреждения, если что-то из этих ссылок/файлов уже делали; иначе None."""
    with seen_lock:
        _seen_seed()
    d = _seen_load()
    out = []
    for src in sources:
        hist = d.get(source_key(src) or "") or []
        if not hist:
            continue
        name = next((h["title"] for h in reversed(hist) if h.get("title")), "") or src
        lines = []
        for h in hist[-5:]:
            dt = h.get("date", "")
            try:
                dt = time.strftime("%d.%m.%Y", time.strptime(dt[:10], "%Y-%m-%d"))
            except ValueError:
                pass
            m = h.get("moments", 0)
            t = f"• {dt} — {m} {_plural(m, 'момент', 'момента', 'моментов')}"
            if h.get("videos") and h["videos"] != m:
                v = h["videos"]
                t += f", {v} {_plural(v, 'видео', 'видео', 'видео')}"
            t += f" ({KIND_RU.get(h.get('kind'), h.get('kind', ''))})"
            lines.append(t)
        out.append(f"«{name[:80]}» уже делали:\n" + "\n".join(lines))
    if not out:
        return None
    return "\n\n".join(out) + "\n\nТочно сделать нарезку ещё раз? Моменты могут повториться."
_cap_lock = threading.Lock()


def _cap_load():
    try:
        with open(CAP_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_captions(res):
    """Подписи готовых роликов (заголовок, описание, хэштеги) — в data/captions.json, чтобы они остались в Библиотеке
    после ухода со страницы и перезапуска программы."""
    found = []

    def walk(o, depth=0):
        if depth > 6:
            return
        if isinstance(o, dict):
            f = o.get("file")
            c = o.get("caption") if isinstance(o.get("caption"), dict) else o
            if isinstance(f, str) and f.lower().endswith(VIDEO_EXT) and (c.get("title") or c.get("description") or c.get("hashtags")):
                e = {k: c.get(k) for k in ("title", "description", "hashtags", "hashtags_yt") if c.get(k)}
                for k in ("copy", "copies", "source", "link"):
                    if o.get(k):
                        e[k] = o[k]
                found.append((f, e))
            for v in o.values():
                if isinstance(v, (dict, list)):
                    walk(v, depth + 1)
        elif isinstance(o, list):
            for v in o:
                walk(v, depth + 1)
    try:
        walk(res)
        if not found:
            return
        with _cap_lock:
            store = _cap_load()
            for f, e in found:
                e["saved"] = time.strftime("%Y-%m-%d %H:%M")
                store[os.path.normcase(os.path.abspath(f))] = e
            tmp = CAP_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(store, fh, ensure_ascii=False)
            os.replace(tmp, CAP_FILE)
            for d in {os.path.dirname(os.path.abspath(f)) for f, _ in found}:
                write_caption_txt(d, store)
    except Exception:
        traceback.print_exc()


CAP_TXT = "_Описания.txt"


def write_caption_txt(folder, store=None):
    """Текстовик рядом с роликами: имя файла, заголовок, описание, хэштеги — чтобы не искать в программе."""
    store = store if store is not None else _cap_load()
    nf = os.path.normcase(os.path.abspath(folder))
    rows = []
    for f, e in store.items():
        if os.path.dirname(f) == nf and os.path.exists(f):
            rows.append((os.path.basename(f), e))
    if not rows:
        return

    def nat(x):
        return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", x[0])]
    rows.sort(key=nat)
    out = [f"Подписи к роликам в этой папке ({len(rows)}). Скопируй заголовок, описание и хэштеги при заливке.", ""]
    for name, e in rows:
        out.append("═" * 60)
        out.append(f"🎬 {name}")
        out.append("")
        if e.get("title"):
            out += ["ЗАГОЛОВОК:", str(e["title"]), ""]
        if e.get("description"):
            out += ["ОПИСАНИЕ:", str(e["description"]), ""]
        if e.get("hashtags"):
            out += ["ХЭШТЕГИ (TikTok / Reels):", " ".join("#" + str(t).lstrip("#") for t in e["hashtags"]), ""]
        if e.get("hashtags_yt"):
            out += ["ХЭШТЕГИ (YouTube):", " ".join("#" + str(t).lstrip("#") for t in e["hashtags_yt"]), ""]
    try:
        tmp = os.path.join(folder, CAP_TXT + ".tmp")
        with open(tmp, "w", encoding="utf-8-sig") as fh:
            fh.write("\r\n".join(out) + "\r\n")
        os.replace(tmp, os.path.join(folder, CAP_TXT))
    except OSError as ex:
        print("Не получилось записать текстовик с описаниями:", ex)


def library():
    """Все видео в папке клипов с понятными названиями и типами."""
    base = settings["output_dir"]
    items, known = [], {}
    if not os.path.isdir(base):
        return items
    caps = _cap_load()
    caps_by_name = {os.path.basename(k): v for k, v in caps.items()}
    # что известно из отчётов нарезок
    for name in os.listdir(base):
        d = os.path.join(base, name)
        rep = os.path.join(d, "report.json")
        if not os.path.isfile(rep):
            continue
        try:
            with open(rep, encoding="utf-8") as f:
                r = json.load(f)
        except Exception:
            continue
        group = r["video"].get("title") or name
        for c in r.get("clips", []):
            fp = os.path.join(d, os.path.basename(c["file"]))
            known[os.path.normcase(fp)] = {"kind": "clip", "title": c.get("title") or f"Момент {c.get('timestamp', '')}",
                                           "group": group, "dir": d, "rank": c["rank"], "duration": c.get("duration"),
                                           "timestamp": c.get("timestamp"), "hook": c.get("hook"), "format": c.get("format"),
                                           "source_link": c.get("source_link")}
        for c in r.get("compilations", []):
            fp = os.path.join(d, os.path.basename(c["file"]))
            known[os.path.normcase(fp)] = {"kind": "concat", "title": "Склейка: клипы " + ", ".join(f"#{x}" for x in c.get("ranks", [])),
                                           "group": group, "dir": d, "duration": c.get("duration")}
    for root, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if x not in ("_work",) and not x.startswith(".")]
        for fn in files:
            low = fn.lower()
            if not low.endswith(VIDEO_EXT) or ".new." in low or ".clean." in low or ".pause_src." in low:
                continue
            fp = os.path.join(root, fn)
            try:
                st = os.stat(fp)
            except OSError:
                continue
            info = dict(known.get(os.path.normcase(fp)) or {})
            rel = os.path.relpath(root, base)
            if not info:
                folder = os.path.basename(root)
                if "_split" in low:
                    info = {"kind": "split", "title": "Сплит-экран", "group": folder}
                elif folder in ("Мои видео", "Со вставками") or os.path.basename(os.path.dirname(root)) in ("Мои видео", "Со вставками"):
                    top = folder if folder in ("Мои видео", "Со вставками") else os.path.basename(os.path.dirname(root))
                    info = {"kind": "own", "title": os.path.splitext(fn)[0],
                            "group": top if folder == top else f"{top} / {folder}"}
                elif folder == "Локализация" or os.path.basename(os.path.dirname(root)) == "Локализация":
                    info = {"kind": "loc", "title": os.path.splitext(fn)[0],
                            "group": "Локализация" if folder == "Локализация" else f"Локализация / {folder}"}
                elif folder == "Реакции" or os.path.basename(os.path.dirname(root)) == "Реакции":
                    info = {"kind": "react", "title": os.path.splitext(fn)[0],
                            "group": "Реакции" if folder == "Реакции" else f"Реакции / {folder}"}
                elif folder == "Без метаданных":
                    info = {"kind": "clean", "title": os.path.splitext(fn)[0], "group": "Без метаданных"}
                elif low.startswith("склейка_"):
                    info = {"kind": "concat", "title": "Склейка", "group": folder}
                else:
                    info = {"kind": "other", "title": os.path.splitext(fn)[0], "group": folder if rel != "." else ""}
            from clipper.render import thumb_path
            thumb = thumb_path(fp)
            if not (thumb and os.path.isfile(thumb)):
                thumb = os.path.splitext(fp)[0] + ".jpg"   # старые ролики: картинка рядом с видео
            info.update(file=fp, name=fn, size=st.st_size, mtime=st.st_mtime,
                        thumb=thumb if os.path.isfile(thumb) else None)
            top = rel.replace("\\", "/").split("/")[0] if rel != "." else ""
            info["section"] = "fights" if top == "Бои" else "football" if top == "Футбол" else "other"
            if info["section"] != "other" and info.get("kind") == "other":
                parts = rel.replace("\\", "/").split("/")
                sub = parts[3] if len(parts) > 3 else parts[-1]
                info["kind"] = {"Новости": "news", "Прогнозы": "pred", "Массовый прогноз": "pred", "Залипалки": "pred",
                                "Подтверждения": "proof"}.get(sub, "other")
                if len(parts) > 1:
                    info["group"] = parts[1] + (" · " + sub if len(parts) > 3 else "")
            cap = caps.get(os.path.normcase(os.path.abspath(fp))) or caps_by_name.get(os.path.normcase(fn))
            if cap:
                info["cap"] = cap
            if not info.get("duration"):
                info["duration"] = _duration_cached(fp, st.st_mtime)
            items.append(info)
    items.sort(key=lambda x: x["mtime"], reverse=True)
    try:
        with open(LIB_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(_lib_cache, f)
    except Exception:
        pass
    return items


def thumb_for(path):
    """Обложка для видео без своей картинки: кадр с 1-й секунды, кэшируется."""
    import hashlib
    os.makedirs(THUMBS, exist_ok=True)
    st = os.stat(path)
    h = hashlib.md5(f"{path}|{int(st.st_mtime)}".encode("utf-8")).hexdigest()
    out = os.path.join(THUMBS, h + ".jpg")
    if not os.path.isfile(out):
        try:
            d = utils.probe_duration(path)
        except Exception:
            d = 2
        utils.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{min(1.0, d / 3):.2f}", "-i", path, "-frames:v", "1",
                   "-vf", "scale=360:-2", "-q:v", "4", out], check=False, capture_output=True)
    return out if os.path.isfile(out) else None


def delete_videos(paths):
    """Удаляет видео (и их обложки/субтитры) и убирает их из отчётов нарезок."""
    removed = []
    for p in paths:
        if not (p and os.path.isfile(p) and inside(p, settings["output_dir"])):
            continue
        base = os.path.splitext(p)[0]
        try:
            from clipper.render import thumb_path
            tp = thumb_path(p)
            if tp and os.path.isfile(tp):
                os.remove(tp)
        except OSError:
            pass
        svc = os.path.join(os.path.dirname(p), "_служебное", os.path.basename(base) + ".words.json")
        for ext in ("", ".jpg", ".srt", ".words.json", "svc"):
            fp = p if ext == "" else (svc if ext == "svc" else base + ext)
            try:
                if os.path.isfile(fp):
                    os.remove(fp)
            except OSError:
                pass
        removed.append(p)
        rep = os.path.join(os.path.dirname(p), "report.json")
        if os.path.isfile(rep):
            try:
                with open(rep, encoding="utf-8") as f:
                    r = json.load(f)
                nm = os.path.basename(p)
                r["clips"] = [c for c in r.get("clips", []) if os.path.basename(c["file"]) != nm]
                r["compilations"] = [c for c in r.get("compilations", []) if os.path.basename(c["file"]) != nm]
                with open(rep, "w", encoding="utf-8") as f:
                    json.dump(r, f, ensure_ascii=False, indent=2)
            except Exception:
                pass
    return removed


def history():
    out = []
    base = settings["output_dir"]
    if not os.path.isdir(base):
        return out
    for name in os.listdir(base):
        rep = os.path.join(base, name, "report.json")
        if os.path.exists(rep):
            try:
                with open(rep, encoding="utf-8") as f:
                    r = json.load(f)
                out.append({"dir": os.path.join(base, name), "title": r["video"].get("title") or name,
                            "count": len(r["clips"]), "mtime": os.path.getmtime(rep), "clips": r["clips"],
                            "compilations": r.get("compilations", [])})
            except Exception:
                pass
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out[:30]



# ---------- футбол: прогнозы, залипалки, новости, автопилот ----------
def _lg(x):
    from football.leagues import model_league
    return model_league("bra1" if (x or "BR") == "BR" else x)


def football_geos():
    from football.leagues import GEOS, LEAGUES
    from football.zalip import FORMATS
    return {"geos": [{"id": k, "name": v["name"], "flag": v.get("flag", ""), "active": v.get("active", False)} for k, v in GEOS.items()
                     if v.get("sport") != "fights"],
            "leagues": [{"id": k, "name": v["name"], "has_model": "history" in v} for k, v in LEAGUES.items()],
            "geo_leagues": {k: [l for l in v.get("local", []) + v.get("world", []) if "history" in LEAGUES[l]] for k, v in GEOS.items()},
            "formats": FORMATS, "geo": settings.get("foot_geo") or "BR"}


def football_info(league="bra1"):
    from football import get_predictor
    from football.data import display
    from football.leagues import LEAGUES
    lg = _lg(league)
    pr = get_predictor(lg, DATA)
    return {"league": lg, "league_name": LEAGUES[lg]["name"],
            "teams": [{"id": t, "name": display(t)} for t in pr.teams()],
            "table": [dict(r, name=display(r["team"])) for r in pr.table()],
            "data_until": str(pr.matches[-1].date), "source": pr.source, "season": pr.season}


def _odds(odds):
    if not odds:
        return None
    try:
        odds = tuple(float(str(x).replace(",", ".")) for x in odds)
        return odds if len(odds) == 3 and min(odds) > 1.0 else None
    except (TypeError, ValueError):
        return None


def football_predict(req):
    from football import get_predictor
    lg = _lg(req.get("league") or req.get("geo"))
    res = get_predictor(lg, DATA).predict(req.get("home") or "", req.get("away") or "", _odds(req.get("odds")))
    res["league"] = lg
    res["made_at"] = time.strftime("%Y-%m-%d %H:%M")
    if req.get("save"):
        d = os.path.join(settings["output_dir"], "Футбол", "Прогнозы")
        os.makedirs(d, exist_ok=True)
        fn = os.path.join(d, f"{time.strftime('%Y-%m-%d')}_{_safe_name(res['home_name'], 24)}_vs_{_safe_name(res['away_name'], 24)}.json")
        with open(fn, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
        res["saved"] = fn
    return res


def football_backtest(league="bra1"):
    from football import backtest as bt
    from football.data import load_matches
    lg = _lg(league)
    ms, _ = load_matches(lg, DATA)
    seasons = sorted({m.season for m in ms})
    first = 2023 if seasons[0] <= 2019 else seasons[-2]
    rows = bt.run(lg, (first, 2100), DATA)
    ss = sorted({r[0].season for r in rows})
    return {"seasons": [ss[0], ss[-1]], "model": bt.evaluate(rows, use_market=False),
            "with_odds": bt.evaluate(rows, use_market=True), "market": bt.evaluate_market(rows),
            "baseline": bt.baseline(rows)}


FOOT_CACHE = {}


def football_fixtures(geo, days=3, scope="auto"):
    from football import autopilot
    key = (geo, days, scope)
    hit = FOOT_CACHE.get(key)
    if hit and time.time() - hit[0] < 900:
        return hit[1]
    an, note = autopilot.analyze_fixtures(geo, DATA, days, scope, print)
    out = {"matches": an, "note": note, "geo": geo}
    FOOT_CACHE[key] = (time.time(), out)
    return out


def football_job(kind, fn, *args):
    """Фоновая задача раздела «Футбол» (залипалки, новости, автопилот) с прогрессом в общем статусе."""
    global settings
    req = args[0] if args and isinstance(args[0], dict) else {}
    ovr = {}
    if req.get("no_voice"):
        ovr["foot_voice"] = False
    if req.get("no_ai"):
        ovr["api_key"] = ""
    if ovr:
        orig = settings
        _OVR.update(orig=orig, keys=list(ovr))
        settings = dict(orig, **ovr)
        try:
            return _football_job(kind, fn, *args)
        finally:
            for k, v in settings.items():          # что поменяли за время задачи (кроме отключённого) — переносим
                if k not in ovr:
                    orig[k] = v
            settings = orig
            _OVR.clear()
    return _football_job(kind, fn, *args)


def _football_job(kind, fn, *args):
    utils.cancel_event.clear()
    utils.add_log_listener(_on_log)

    def prog(msg, p=None):
        _on_log(msg, p)
        utils.check_cancel()

    try:
        res = fn(prog, *args)
        save_captions(res)
        with state_lock:
            state["result"] = {"kind": kind, "data": res}
            state["message"] = "Готово!"
            state["progress"] = 1.0
            state["out_dir"] = res.get("folder") if isinstance(res, dict) else None
    except utils.Cancelled:
        with state_lock:
            state["message"] = "Остановлено"
            state["progress"] = None
    except Exception as e:
        traceback.print_exc()
        with state_lock:
            state["error"] = friendly_error(e)
            state["message"] = "Ошибка"
            state["progress"] = None
    finally:
        utils.remove_log_listener(_on_log)
        with state_lock:
            state["running"] = False
            state["finished"] = time.time()


_VPREP = {}  # одна озвучка фразы на всю задачу (кредиты ElevenLabs тратятся один раз)


def insert_into(path, req, prog=None):
    """Вставка из формы генерации (если задана): ролик останавливается, играет вставка, ролик продолжается.
    Плюс голосовая вставка: своя фраза голосом (с переводом) в указанную секунду — как в нарезке стримов."""
    ins = (req or {}).get("insert")
    if not (isinstance(ins, dict) and path and os.path.isfile(path)):
        return
    if ins.get("path"):
        if prog:
            prog("Добавляю вставку…")
        from clipper import insert as INS
        INS.apply(path, ins)
    v = ins.get("voice")
    if isinstance(v, dict) and str(v.get("text") or "").strip():
        from clipper import voiceline
        key = (v.get("text"), v.get("lang"), bool(v.get("translate", True)))
        prep = _VPREP.get(key)
        if not prep:
            if prog:
                prog("Перевожу и озвучиваю голосовую вставку…")
            prep = voiceline.prepare(v, settings, DATA, os.path.join(DATA, "downloads"))
            if len(_VPREP) > 20:
                _VPREP.clear()
            _VPREP[key] = prep
        prep = dict(prep, at=max(0.0, float(v.get("at") or 0)), pause=bool(v.get("pause", True)))
        if prog:
            prog("Вставляю фразу голосом…")
        voiceline.apply(path, prep)


def _foot_dir(sub):
    from football.leagues import GEOS
    g = GEOS.get(settings.get("foot_geo") or "BR", GEOS["BR"])
    d = os.path.join(settings["output_dir"], "Футбол", g["name"], time.strftime("%Y-%m-%d"), sub)
    os.makedirs(d, exist_ok=True)
    return d


def zalip_job(prog, req):
    from football import zalip, autopilot
    from football.leagues import GEOS
    m = dict(req["match"])
    geo = req.get("geo") or "BR"
    if req.get("score") in (None, "", "auto"):
        from football import get_predictor
        from football.leagues import LEAGUES
        lg = m.get("league") or "bra1"
        r = get_predictor(lg, DATA).predict(m.get("home_full") or m["home"], m.get("away_full") or m["away"],
                                            _odds(m.get("odds")), newcomer=LEAGUES.get(lg, {}).get("small"))
        score = (r["score_home"], r["score_away"])
        m["probs"] = r["probs"]
    else:
        score = tuple(int(x) for x in req["score"])
    from football import voice as VC
    vcfg = VC.voice_cfg(settings, DATA, required=settings.get("foot_voice", True))
    fmts = list(zalip.FORMATS)
    n = max(1, min(10, int(req.get("variants") or 1)))
    want = req.get("fmt") or "random"
    out_dir = _foot_dir("Залипалки")
    res = []
    random.shuffle(fmts)
    th0 = random.randrange(len(zalip.THEMES))
    for i in range(n):
        f = want if want != "random" else fmts[i % len(fmts)]
        path = autopilot.numbered(out_dir, f"{autopilot.short_name(m['home'], 2)} x {autopilot.short_name(m['away'], 2)}")
        r = zalip.make_video(m, score, path, fmt=f, lang=GEOS[geo]["lang"], quality=req.get("quality", "std"), theme=th0 + i, voice=vcfg,
                             progress=lambda msg, p=None, i=i: prog(f"Ролик {i + 1}/{n}: {msg}", (i + (p or 0)) / n))
        insert_into(path, req, prog)
        try:
            from football import results as RS, made as MD
            RS.record(DATA, dict(m, score_home=score[0], score_away=score[1]), path, geo)
            MD.mark(DATA, "match", MD.match_key(m), "залипалка", f"{m['home']} x {m['away']}")
        except Exception:
            traceback.print_exc()
        r["caption"] = autopilot.zalip_caption(dict(m, score_home=score[0], score_away=score[1],
                                                    probs=m.get("probs") or {"home": 0, "draw": 0, "away": 0},
                                                    league=m.get("league") or "bra1"), r, GEOS[geo]["lang"], k=i)
        res.append(r)
    return {"videos": res, "folder": out_dir}


def bolinha_job(prog, req):
    """«A Bolinha Decide»: несколько матчей тура — шарики катятся по неоновой трассе, проход через GOL = гол."""
    from football import bolinha, autopilot
    from football.leagues import GEOS
    geo = req.get("geo") or "BR"
    matches = [dict(m) for m in (req.get("matches") or [])][:6]
    if len(matches) < 2:
        raise ValueError("Выбери хотя бы 2 матча")
    mode = req.get("mode") or "agent"           # agent — прогноз агента, physics — как решат шарики, manual — свой счёт
    scores = None
    if mode == "manual":
        scores = [(int(m.get("score_home") or 0), int(m.get("score_away") or 0)) for m in matches]
    elif mode == "agent":
        scores = []
        for m in matches:
            if m.get("score_home") is None:
                from football import get_predictor
                from football.leagues import LEAGUES
                lg = m.get("league") or "bra1"
                r = get_predictor(lg, DATA).predict(m.get("home_full") or m["home"], m.get("away_full") or m["away"],
                                                    _odds(m.get("odds")), newcomer=LEAGUES.get(lg, {}).get("small"))
                m["score_home"], m["score_away"], m["probs"] = r["score_home"], r["score_away"], r["probs"]
            scores.append((min(4, int(m["score_home"])), min(4, int(m["score_away"]))))
    n = max(1, min(6, int(req.get("variants") or 1)))
    out_dir = _foot_dir("Массовый прогноз")
    title = (req.get("title") or "").strip() or None
    sub_ = (req.get("subtitle") or "").strip()
    res = []
    for i in range(n):
        path = autopilot.numbered(out_dir, "Массовый прогноз")
        r = bolinha.make_video(matches, path, scores=scores, title=title, subtitle=sub_, lang=GEOS[geo]["lang"],
                               quality=req.get("quality", "std"), music=req.get("music", True),
                               progress=lambda msg, p=None, i=i: prog(f"Ролик {i + 1}/{n}: {msg}", (i + (p or 0)) / n),
                               log=lambda msg: None)
        insert_into(path, req, prog)
        sc = r["scores"]
        r["match"] = (title or "A Bolinha Decide") + (" · " + sub_ if sub_ else "")
        r["score"] = ", ".join(f"{m['home']} {h}x{a} {m['away']}" for m, (h, a) in zip(matches, sc))
        r["caption"] = bolinha.caption(matches, sc, sub_, GEOS[geo]["lang"])
        try:   # учёт: после матчей агент проверит, сколько угадано, и предложит ролик-подтверждение
            from football import results as RS, made as MD
            if i == 0 or mode != "physics":
                g = RS.record_mass(DATA, matches, sc, path, geo, title or "", sub_)
                r["mass_id"] = g["id"]
            for m in matches:
                MD.mark(DATA, "match", MD.match_key(m), "массовый прогноз", f"{m['home']} x {m['away']}")
        except Exception:
            traceback.print_exc()
        res.append(r)
    return {"videos": res, "folder": out_dir}


def news_job(prog, req):
    from football import news
    geo = req.get("geo") or "BR"
    items = req.get("items") or []
    copies = max(1, min(10, int(req.get("copies") or 1)))
    errs = []
    fight_geo = {"PL": "PL", "BRF": "BR"}.get(geo)
    out_dir = _fight_dir("Новости", fight_geo) if fight_geo else _foot_dir("Новости")
    from football import autopilot as AP
    res = []
    for i, it in enumerate(items):
        tmp0 = AP.tmp_out(out_dir)
        paths = [tmp0[:-4] + f" {c}.mp4" for c in range(copies)]
        try:
            rs = news.make_news_videos(it, paths, geo, dict(settings, quality=req.get("quality", "std"), _data_dir=DATA,
                                                            **({"foot_voice": False} if req.get("_no_voice") else {})),
                                       progress=lambda msg, p=None, i=i: prog(f"Новость {i + 1}/{len(items)}: {msg}",
                                                                              (i + (p or 0)) / len(items)))
            base = AP.short_name(rs[0].get("hook") or it["title"])
            for r in rs:
                insert_into(r["file"], req, prog)
                AP.finish_named(r, out_dir, base + (f" канал {r['copy']}" if copies > 1 else ""))
                res.append(r)
            from football import made as MD
            MD.mark(DATA, "news", it.get("link"), "новость" + (f" ×{copies}" if copies > 1 else ""), it.get("title", ""))
        except Exception as e:
            traceback.print_exc()
            for p_ in paths:
                try:
                    if os.path.isfile(p_):
                        os.remove(p_)
                except OSError:
                    pass
            if "ElevenLabs" in str(e):
                raise
            errs.append(str(e))
            prog(f"Новость пропущена: {e}")
    if not res and errs:            # ничего не получилось — показываем ошибку, а не «Готово» с пустым списком
        raise RuntimeError("Ролик не собрался: " + errs[-1][:300])
    return {"videos": res, "folder": out_dir}


def _proof_copies(r, req, out_dir, base_name, lang, prog):
    """Копии ролика-подтверждения для разных каналов (до 10): кадр, цвет, скорость, зерно/виньетка и свой заголовок
    и описание. Делаются из готового ролика через ffmpeg — озвучка та же, кредиты ElevenLabs не тратятся."""
    from football import autopilot as AP, news as NWS
    n = max(1, min(10, int(req.get("copies") or 1)))
    out = [r]
    if n <= 1:
        return out
    src = r["file"]
    r["copy"], r["copies"] = 1, n
    rng = random.Random()
    for k in range(1, n):
        prog(f"Копия для канала {k + 1} из {n}…", k / n)
        dst = AP.numbered(out_dir, f"{base_name} канал {k + 1}")
        vf = NWS._uniq_vf(rng).rstrip(",")
        sp = round(rng.choice([rng.uniform(0.95, 0.98), rng.uniform(1.02, 1.06)]), 3)
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", src, "-vf", f"{vf},setpts=PTS/{sp}", "-af", f"atempo={sp}",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
               "-map_metadata", "-1", dst]
        subprocess.run(cmd, check=True, **({"creationflags": 0x08000000} if os.name == "nt" else {}))
        c = dict(r.get("caption") or {k_: r.get(k_) for k_ in ("title", "description", "hashtags", "hashtags_yt") if r.get(k_)})
        a = NWS._ALT.get(lang) or NWS._ALT["pt"]
        if c.get("title"):
            c["title"] = a["t"][(k - 1) % len(a["t"])].format(t=re.sub(r"\s*[🔥⚡‼️😳🤯👀✅]+\s*", " ", c["title"]).strip())[:95]
        if c.get("description"):
            qs = {"pt": ["Você também acertou? Conta nos comentários!", "Quem acerta o próximo? Deixa seu palpite!",
                         "Próximo palpite já vem aí — comenta o seu!", "Acertou junto com a gente? Comenta aí!"],
                  "pl": ["Też to trafiłeś? Pisz w komentarzu!", "Kto następny? Napisz swój typ!",
                         "Kolejny typ już wkrótce — zostaw swój w komentarzu!", "Typowałeś tak samo? Daj znać!"],
                  "en": ["Did you call it too? Tell us below!", "Who's next? Drop your prediction!",
                         "Next pick coming soon — leave yours in the comments!", "Called it with us? Let us know!"]}.get(lang) or a["q"]
            c["description"] = c["description"].rstrip() + "\n" + qs[(k - 1) % len(qs)]
        rk = dict(r, file=dst, copy=k + 1, copies=n)
        if r.get("caption"):
            rk["caption"] = c
        else:
            rk.update(c)
        out.append(rk)
    return out


def proof_job(prog, req):
    from football import results as RS, autopilot
    items = RS.load(DATA)
    it = next((i for i in items if i["key"] == req.get("key")), None)
    if not it or it["status"] not in ("exact", "outcome"):
        raise ValueError("Этот прогноз не сбылся или ещё не проверен")
    out_dir = _foot_dir("Подтверждения")
    path = autopilot.numbered(out_dir, f"Подтверждение {autopilot.short_name(it['home'], 2)} {autopilot.short_name(it['away'], 2)}")
    r = RS.make_proof_video(it, items, path, dict(settings, quality=req.get("quality", "std")), DATA, progress=prog)
    it["proof"] = path
    RS.save(DATA, items)
    from football.leagues import GEOS as _G
    lang = it.get("lang") or _G.get(it.get("geo") or settings.get("foot_geo") or "BR", _G["BR"]).get("lang", "pt")
    vids = _proof_copies(r, req, out_dir, f"Подтверждение {autopilot.short_name(it['home'], 2)} {autopilot.short_name(it['away'], 2)}", lang, prog)
    return {"videos": vids, "folder": out_dir}


def mass_proof_job(prog, req):
    from football import results as RS
    groups = RS.load_mass(DATA)
    g = next((x for x in groups if x["id"] == req.get("id")), None)
    if not g or g["status"] not in ("hit", "close"):
        raise ValueError("Этот массовый прогноз не сбылся или ещё не проверен")
    out_dir = _foot_dir("Подтверждения")
    path = autopilot.numbered(out_dir, f"Подтверждение массового {g['hits']} из {g['played']}")
    r = RS.make_mass_proof_video(g, path, dict(settings, quality=req.get("quality", "std")), DATA, progress=prog)
    g["proof"] = path
    RS.save_mass(DATA, groups)
    vids = _proof_copies(r, req, out_dir, f"Подтверждение массового {g['hits']} из {g['played']}", g.get("lang") or "pt", prog)
    return {"videos": vids, "folder": out_dir}


def autopilot_job(prog, req):
    from football import autopilot
    geo = req.get("geo") or "BR"
    rep = autopilot.run(geo, settings["output_dir"], DATA, settings, req.get("opts") or {}, log=print, progress=prog)
    if isinstance(req.get("insert"), dict) and req["insert"].get("path"):
        for r in rep.get("predictions", []) + rep.get("news", []):
            insert_into(r.get("file"), req, prog)
    return rep


# ======================================================================
#                      Бои (по странам): прогнозы, залипалки, подтверждения
# ======================================================================
FIGHT_CACHE = {}


def _fgeo(geo=None):
    from fights.geos import FIGHT_GEOS, DEFAULT
    geo = geo or settings.get("fight_geo") or DEFAULT
    return geo if geo in FIGHT_GEOS else DEFAULT


def _fight_dir(sub, geo=None):
    from fights.geos import get
    d = os.path.join(settings["output_dir"], "Бои", get(_fgeo(geo))["folder"], time.strftime("%Y-%m-%d"), sub)
    os.makedirs(d, exist_ok=True)
    return d


def fights_cards(days=60, force=False, geo=None):
    from fights import cards, predict, ledger, wiki
    from fights.geos import get, localize
    from football import made as MD, news
    geo = _fgeo(geo)
    g = get(geo)
    hit = FIGHT_CACHE.get((geo, days))
    if hit and not force and time.time() - hit[0] < 900:
        out = hit[1]
    else:
        notes = []
        fs = cards.fetch(days, leagues=tuple(g["espn"]), log=lambda m: notes.append(m))
        if g["wiki"]:
            try:
                fs += wiki.fetch(days, orgs=tuple(g["wiki"]), log=lambda m: notes.append(m))   # KSW / Oktagon — из Википедии
            except Exception as e:
                notes.append(f"{'/'.join(g['wiki'])} не загрузились: {e}")
        fs = [localize(f, geo) for f in fs]
        for f in fs:
            f["pred"] = predict.predict(f)
            f["pick_text"] = predict.pick_text(f, f["pred"])
        fs.sort(key=lambda f: (-f.get("interest", 0), f.get("date") or ""))
        known = {(f["a"]["name"].split()[-1].lower(), f["b"]["name"].split()[-1].lower()) for f in fs}
        try:
            pairs = [x for x in cards.from_news(news.collect(g["news_geo"]))
                     if (x["a"].split()[-1].lower(), x["b"].split()[-1].lower()) not in known
                     and (x["b"].split()[-1].lower(), x["a"].split()[-1].lower()) not in known]
        except Exception as e:
            pairs, _ = [], notes.append(f"Новости не загрузились: {e}")
        out = {"fights": fs, "pairs": pairs, "notes": notes, "geo": geo}
        FIGHT_CACHE[(geo, days)] = (time.time(), out)
    MD.annotate(DATA, "fight-" + geo, out["fights"], ledger.key_of)
    MD.annotate(DATA, "fight-" + geo, out["pairs"], lambda x: f"{x['a']}|{x['b']}|")
    return out


def _ai_key():
    return (settings.get("api_key") or "").strip()


def fight_prediction(f, req=None, log=print):
    """Прогноз на бой: ИИ-агент (если есть ключ Claude и не выбран победитель вручную), иначе — по коэффициентам/рекордам."""
    from fights import predict, agent
    req = req or {}
    manual = req.get("pick") in ("a", "b") or req.get("method") in ("ko", "sub", "dec")
    if _ai_key() and not manual and req.get("ai", True):
        try:
            log(f"ИИ-агент изучает бой {f['a']['name']} vs {f['b']['name']} (поиск в интернете)…")
            a = agent.analyze(f, _ai_key(), log=log)
            if a:
                agent.apply(f, a)
                p = agent.to_pred(f, a)
                if (a.get("summary_ru") or "").strip():
                    log("Почему так: " + a["summary_ru"].strip())
                return p, a
        except Exception as e:
            log(f"ИИ-агент не сработал ({e}) — прогноз по коэффициентам/рекордам")
    return predict.predict(f, req.get("pick"), req.get("method"), req.get("round")), None


def _fight_norm(f, geo=None):
    """Ручной бой (KSW, FAME, бокс) → тот же вид, что у боёв из ESPN."""
    from fights.geos import get, weight_name, country_name
    geo = _fgeo(geo or f.get("geo"))
    f = dict(f)
    f["geo"], f["lang"] = geo, get(geo)["lang"]
    for s_ in ("a", "b"):
        x = dict(f.get(s_) or {})
        x["name"] = (x.get("name") or "").strip() or ("Zawodnik A" if s_ == "a" else "Zawodnik B")
        if not x.get("country_pl"):
            x["country_pl"] = country_name(x.get("country") or "", f["lang"])
        f[s_] = x
    o = f.get("odds") or {}
    f["odds"] = {"a": float(o["a"]), "b": float(o["b"])} if o.get("a") and o.get("b") else None
    f.setdefault("org", (f.get("event") or "MMA").split()[0].upper() if f.get("event") else "MMA")
    f.setdefault("rounds", 3)
    f["weight_pl"] = f.get("weight_pl") or weight_name(f.get("weight") or "", f["lang"])
    f.setdefault("source", "manual")
    if not f.get("id"):
        f["id"] = None
    return f


def fights_job(prog, req):
    from football import autopilot as AP
    from fights import video as FV, predict, ledger
    from football import made as MD, voice as VC
    geo = _fgeo(req.get("geo"))
    f = _fight_norm(req["fight"], geo)
    p, _ = fight_prediction(f, req, log=lambda m: prog(m))
    kinds = [k for k in (req.get("kinds") or ["pick", "battle"]) if k in ("pick", "battle")] or ["pick"]
    n = max(1, min(10, int(req.get("variants") or 1)))
    vcfg = VC.voice_cfg(settings, DATA, required=True) if settings.get("foot_voice", True) else None
    out_dir = _fight_dir("Прогнозы", geo)
    from fights import geos as FG
    copies, hooks = {0: p}, [(p.get("story") or {}).get("hook")]

    def for_channel(i):
        """Копия i (для другого канала): озвучка та же (кредиты ElevenLabs не тратятся заново — она из кэша),
        ИИ переписывает хук на экране, причины на экране, заголовок и описание; без ИИ — другой заголовок и вопрос."""
        if i in copies:
            return copies[i]
        st = p.get("story") or {}
        q = None
        key = (settings.get("api_key") or "").strip()
        if key and st.get("v_intro"):
            prog(f"ИИ переписывает прогноз для канала {i + 1}…")
            try:
                from fights.agent import rewrite
                rw = rewrite(key, st, ["hook", "reasons", "title", "description"],
                             FG.get(geo).get("lang_name", "polski"), i + 1, avoid=hooks, log=lambda m: prog(m))
                if rw:
                    q = dict(p, story=dict(st, **rw))
                    hooks.append(rw.get("hook"))
            except Exception as e:
                prog(f"Переписать прогноз не вышло: {e}")
        copies[i] = q or p
        return copies[i]
    jobs = [(k, i) for k in kinds for i in range(n)]
    res = []
    name = f"{FV.surname(f['a']['name'])} vs {FV.surname(f['b']['name'])}"
    for j, (k, i) in enumerate(jobs):
        path = AP.numbered(out_dir, f"{name} {'прогноз' if k == 'pick' else 'залипалка'}" + (f" канал {i + 1}" if n > 1 else ""))
        fn = FV.make_pick_video if k == "pick" else FV.make_battle_video
        pc = for_channel(i)
        r = fn(f, pc, path, voice=vcfg, quality=req.get("quality", "std"),
               progress=lambda msg, pp=None, j=j: prog(f"Ролик {j + 1}/{len(jobs)}: {msg}", (j + (pp or 0)) / len(jobs)))
        if i and pc is p and isinstance(r.get("caption"), dict):     # без ИИ — хотя бы другой заголовок и вопрос
            from football.news import _ALT
            a_ = _ALT.get(f.get("lang") or "pl") or _ALT["pl"]
            c_ = r["caption"]
            c_["title"] = a_["t"][(i - 1) % len(a_["t"])].format(t=c_.get("title") or "")[:95]
            c_["description"] = (c_.get("description") or "").rstrip() + " " + a_["q"][(i - 1) % len(a_["q"])]
        if n > 1:
            r["copy"] = i + 1
        insert_into(path, req, prog)
        ledger.record(DATA, f, p, path)
        MD.mark(DATA, "fight-" + geo, ledger.key_of(f), "прогноз" if k == "pick" else "залипалка", name)
        res.append(r)
    return {"videos": res, "folder": out_dir}


def fight_proof_job(prog, req):
    from football import autopilot as AP
    from fights import video as FV, ledger
    from football import voice as VC
    items = ledger.load(DATA)
    it = next((x for x in items if x["key"] == req.get("key")), None)
    if not it or it["status"] not in ("hit", "exact"):
        raise ValueError("Этот прогноз не сбылся или ещё не проверен")
    vcfg = VC.voice_cfg(settings, DATA, required=True) if settings.get("foot_voice", True) and not req.get("_no_voice") else None
    f = it["fight"]
    geo = f.get("geo") or "PL"
    f.setdefault("lang", "pl")
    out_dir = _fight_dir("Подтверждения", geo)
    base = f"{'Acertamos' if f.get('lang') == 'pt' else 'Trafiliśmy'} {FV.surname(f['a']['name'])} {FV.surname(f['b']['name'])}"
    path = AP.numbered(out_dir, base)
    r = FV.make_proof_video(it, ledger.stats(ledger.of_geo(items, geo)), path, voice=vcfg, quality=req.get("quality", "std"), progress=prog)
    insert_into(path, req, prog)
    it["proof"] = path
    ledger.save(DATA, items)
    vids = _proof_copies(r, req, out_dir, base, f.get("lang") or "pl", prog)
    return {"videos": vids, "folder": out_dir}


# ---------------------------------------------------------------- автопилот боёв
FA_DEFAULT = {"enabled": False, "every_hours": 6, "picks": 2, "days_ahead": 7, "kinds": ["pick", "battle"], "news": 2,
              "proofs": True, "pairs": True, "quality": "std"}


def fa_cfg(geo=None):
    geo = _fgeo(geo)
    allc = settings.get("fight_auto") or {}
    if "enabled" in allc:                 # старый формат (одна Польша)
        allc = {"PL": allc}
    c = dict(FA_DEFAULT)
    c.update(allc.get(geo) or {})
    return c


def fa_save_cfg(geo, c):
    allc = settings.get("fight_auto") or {}
    if "enabled" in allc:
        allc = {"PL": allc}
    allc = dict(allc)
    allc[_fgeo(geo)] = c
    settings["fight_auto"] = allc
    save_settings(settings)


def _fa_state_path(geo=None):
    geo = _fgeo(geo)
    return os.path.join(DATA, "fights", "autopilot.json" if geo == "PL" else f"autopilot_{geo}.json")


def fa_state(geo=None):
    try:
        with open(_fa_state_path(geo), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _fa_save(st, geo=None):
    os.makedirs(os.path.dirname(_fa_state_path(geo)), exist_ok=True)
    with open(_fa_state_path(geo), "w", encoding="utf-8") as fh:
        json.dump(st, fh, ensure_ascii=False, indent=1)


def fights_autopilot_job(prog, req):
    """Полный цикл без участия человека: проверить прошедшие бои → подтверждения по угаданным →
    найти ближайшие бои (UFC/PFL — ESPN, KSW/Oktagon — Википедия, FAME/Prime/бокс — из новостей + ИИ) →
    прогноз ИИ-агентом → ролики → свежие новости."""
    from football import autopilot as AP
    from fights import video as FV, ledger, agent, cards
    from football import made as MD, voice as VC, news
    import datetime as _dt
    from fights.geos import get as _gget
    geo = _fgeo(req.get("geo"))
    g = _gget(geo)
    c = dict(fa_cfg(geo), **(req.get("opts") or {}))
    prog(f"Автопилот боёв: {g['flag']} {g['name']}")
    rep = {"checked": [], "proofs": [], "picks": [], "news": [], "skipped": [], "started": time.strftime("%Y-%m-%d %H:%M")}
    videos = []
    has_voice = settings.get("foot_voice", True) and bool((settings.get("eleven_key") or "").strip())
    vcfg = VC.voice_cfg(settings, DATA, required=True) if has_voice else None
    if settings.get("foot_voice", True) and not has_voice:
        prog("Нет ключа ElevenLabs — ролики делаю без голоса")
    q = c.get("quality") or "std"
    ins_req = {"insert": c.get("insert")} if c.get("insert") else {}

    # 1) проверка результатов
    prog("Проверяю прошедшие бои…", 0.02)
    try:
        ch = [x for x in ledger.check(DATA, log=prog, ai_key=_ai_key() or None) if (x["fight"].get("geo") or "PL") == geo]
        rep["checked"] = [f"{x['fight']['a']['name']} vs {x['fight']['b']['name']}: {x['status']}" for x in ch]
    except Exception as e:
        prog(f"Проверка не удалась: {e}")
    # 2) подтверждения по угаданным
    if c.get("proofs"):
        items = ledger.of_geo(ledger.load(DATA), geo)
        for it in [x for x in items if x["status"] in ("hit", "exact") and not x.get("proof")][:3]:
            try:
                r = fight_proof_job(lambda m, p=None: prog("Подтверждение: " + m), {"key": it["key"], "quality": q, "_no_voice": not has_voice, **ins_req})
                videos += r["videos"]
                rep["proofs"].append(f"{it['fight']['a']['name']} vs {it['fight']['b']['name']}")
            except Exception as e:
                prog(f"Подтверждение не получилось: {e}")
    # 3) прогнозы на ближайшие бои
    prog("Ищу ближайшие бои…", 0.15)
    data = fights_cards(max(14, int(c["days_ahead"]) + 7), force=True, geo=geo)
    now = _dt.datetime.now(_dt.timezone.utc)
    horizon = now + _dt.timedelta(days=int(c["days_ahead"]))
    cand = []
    for f in data["fights"]:
        if f.get("made"):
            continue
        try:
            d = _dt.datetime.fromisoformat((f.get("date") or "").replace("Z", "+00:00"))
        except Exception:
            continue
        if now + _dt.timedelta(hours=2) < d <= horizon and (f.get("polish") or f.get("pos", 9) <= 1):
            cand.append(f)
    per_event = {}
    chosen = []
    for f in cand:                      # уже отсортированы по интересу; не больше 2 боёв с одной гали за раз
        if per_event.get(f["event"], 0) >= 2:
            continue
        per_event[f["event"]] = per_event.get(f["event"], 0) + 1
        chosen.append(f)
        if len(chosen) >= int(c["picks"]):
            break
    # бои из новостей (FAME, Prime, бокс…) — только с ИИ: он находит дату, рекорды и коэффициенты
    st = fa_state(geo)
    tried = st.setdefault("pairs_tried", {})
    if c.get("pairs") and _ai_key() and len(chosen) < int(c["picks"]):
        for x in data["pairs"]:
            k = f"{x['a']}|{x['b']}"
            if x.get("made") or k in tried:
                continue
            tried[k] = time.strftime("%Y-%m-%d")
            f = _fight_norm({"a": {"name": x["a"]}, "b": {"name": x["b"]}, "event": x.get("event") or "",
                             "org": (x.get("event") or "MMA").split()[0].upper(), "source": "news"}, geo)
            p, a = fight_prediction(f, {}, log=prog)
            if not a or not a.get("fight_date"):
                rep["skipped"].append(f"{x['a']} vs {x['b']}: дата боя не найдена")
                continue
            try:
                d = _dt.datetime.fromisoformat(a["fight_date"][:10] + "T20:00:00+01:00")
            except Exception:
                continue
            if not (now < d <= horizon + _dt.timedelta(days=7)):
                rep["skipped"].append(f"{x['a']} vs {x['b']}: бой {a['fight_date'][:10]} — не сейчас")
                continue
            f.update(date=d.isoformat(), when=d.strftime("%d.%m %H:%M"), event=a.get("fight_event") or f["event"],
                     id=f"news:{x['a']}|{x['b']}|{a['fight_date'][:10]}")
            f["_pred"] = p
            chosen.append(f)
            if len(chosen) >= int(c["picks"]):
                break
    _fa_save(st, geo)
    for i, f in enumerate(chosen):
        name = f"{FV.surname(f['a']['name'])} vs {FV.surname(f['b']['name'])}"
        prog(f"Бой {i + 1}/{len(chosen)}: {name}", 0.2 + 0.5 * i / max(1, len(chosen)))
        try:
            f = _fight_norm(f, geo) if f.get("source") != "espn" else f
            p = f.pop("_pred", None) or fight_prediction(f, {}, log=prog)[0]
            out_dir = _fight_dir("Прогнозы", geo)
            for k in [k for k in c.get("kinds") or ["pick"] if k in ("pick", "battle")]:
                path = AP.numbered(out_dir, f"{name} {'прогноз' if k == 'pick' else 'залипалка'}")
                fn = FV.make_pick_video if k == "pick" else FV.make_battle_video
                r = fn(f, p, path, voice=vcfg, quality=q, progress=lambda m, pp=None: prog(f"{name}: {m}"))
                insert_into(path, ins_req, prog)
                ledger.record(DATA, f, p, path)
                MD.mark(DATA, "fight-" + geo, ledger.key_of(f), "прогноз" if k == "pick" else "залипалка", name)
                videos.append(r)
            rep["picks"].append(f"{f['a']['name']} vs {f['b']['name']} → {r['score']}")
        except utils.Cancelled:
            raise
        except Exception as e:
            traceback.print_exc()
            rep["skipped"].append(f"{name}: {e}")
    # 4) новости
    if int(c.get("news") or 0) > 0:
        prog("Свежие новости боёв…", 0.75)
        try:
            ranked = [x for x in news.collect(g["news_geo"]) if not MD.is_made(DATA, "news", x.get("link"))]
            top = [x for x in ranked if x["score"] >= 4][:int(c["news"])]
            if top:
                r = news_job(lambda m, p=None: prog("Новости: " + m),
                             {"geo": g["news_geo"], "items": top, "quality": q, **ins_req} if has_voice else
                             {"geo": g["news_geo"], "items": top, "quality": q, **ins_req, "_no_voice": True})
                videos += r["videos"]
                rep["news"] = [x["title"] for x in top]
        except Exception as e:
            prog(f"Новости не получились: {e}")
    st = fa_state(geo)
    st["last_run"] = time.time()
    st["last_report"] = rep
    _fa_save(st, geo)
    return {"videos": videos, "folder": os.path.dirname(_fight_dir("Прогнозы", geo)), "report": rep, "geo": geo}


def fights_autopilot_loop():
    """Фоновый планировщик: пока программа открыта, запускает автопилот боёв раз в N часов — по каждой стране, где он включён."""
    from fights.geos import FIGHT_GEOS
    time.sleep(90)
    while True:
        try:
            for geo in FIGHT_GEOS:
                c = fa_cfg(geo)
                if not c.get("enabled") or state.get("running"):
                    continue
                last = fa_state(geo).get("last_run") or 0
                if time.time() - last >= float(c.get("every_hours") or 6) * 3600:
                    st = fa_state(geo)
                    st["last_run"] = time.time()      # чтобы не перезапускать при ошибке каждую минуту
                    _fa_save(st, geo)
                    _start_foot("fights_auto", fights_autopilot_job, {"geo": geo}, need_voice=False)
                    break
        except Exception:
            traceback.print_exc()
        time.sleep(60)


def br_start(kind, fn):
    """Запуск задачи раздела «Ставки · Бразилия». False — программа занята."""
    with state_lock:
        if state["running"]:
            return False
        state.update(running=True, message="Начинаю…", progress=None, log=[], result=None, clips=[],
                     error=None, out_dir=None, started=time.time(), finished=None, queue=[], task=kind)
    threading.Thread(target=task_job, args=(kind, fn), daemon=True).start()
    return True


_BR = []


def br_auto():
    """Автовыпуск раздела «Ставки · Бразилия» (один на программу)."""
    if not _BR:
        from brshorts.auto import Auto
        _BR.append(Auto(DATA, lambda: settings, lambda: Config().llm_model, br_start))
    return _BR[0]


def _start_foot(kind, fn, req, need_voice=True):
    if need_voice and not req.get("no_voice") and settings.get("foot_voice", True) and not (settings.get("eleven_key") or "").strip():
        return {"error": "Нет ключа ElevenLabs — без него ролики будут без голоса. Добавь ключ в ⚙ Настройках программы "
                         "или сделай ролики без голоса.", "need_key": "eleven_key"}
    with state_lock:
        if state["running"]:
            return {"error": "Дождись окончания текущей обработки"}
        state.update(running=True, message="Начинаю…", progress=None, log=[], result=None, clips=[],
                     error=None, out_dir=None, started=time.time(), finished=None, queue=[], task=kind)
    threading.Thread(target=football_job, args=(kind, fn, req), daemon=True).start()
    return {"ok": True}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _authed(self, qs=None):
        tok = self.headers.get("X-Token") or (qs or {}).get("token", [None])[0]
        return tok == TOKEN

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            with open(os.path.join(APP_DIR, "web", "index.html"), "rb") as f:
                body = f.read().replace(b"__TOKEN__", TOKEN.encode()).replace(
                    b"__THEME__", (settings.get("theme") if settings.get("theme") in THEMES else "jungle").encode()).replace(
                    b"__SIDE__", b"mini" if settings.get("sidebar") == "mini" else b"open").replace(
                    b"__LITE__", b"1" if LITE_PC else b"0")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path == "/nz.mp4":
            return self._media(os.path.join(APP_DIR, "web", "nz.mp4"), trusted=True)
        if u.path == "/br/ui.js":
            from brshorts import api as br
            with open(br.UI, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path in ("/favicon.ico", "/icon.png"):
            fn = os.path.join(APP_DIR, "web", "icon.png" if u.path == "/icon.png" else "favicon.ico")
            with open(fn, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png" if fn.endswith(".png") else "image/x-icon")
            self.send_header("Cache-Control", "max-age=86400")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path == "/api/eleven_voices":
            from clipper import voiceover
            return self._json({"voices": voiceover.list_voices((settings.get("eleven_key") or "").strip()),
                               "voice": settings.get("eleven_voice") or "", "mode": settings.get("loc_mode") or "tts"})

        if u.path == "/api/ping":
            return self._json({"ok": True})
        if not self._authed(qs):
            return self._json({"error": "forbidden"}, 403)
        if u.path == "/api/br/config":
            from brshorts import api as br
            return self._json(br.info(DATA, settings["output_dir"]))
        if u.path == "/api/br/auto":
            return self._json(br_auto().view())
        if u.path == "/api/state":
            last_seen["t"] = time.time()
            with state_lock:
                st = dict(state)
                st["log"] = list(state["log"])
                st["clips"] = list(state["clips"])
            st["settings"] = {k: v for k, v in settings.items()
                              if k not in ("api_key", "eleven_key", "deepl_key", "openai_key", "pexels_key", "pixabay_key")}
            st["settings"]["pexels_key"] = bool((settings.get("pexels_key") or "").strip())
            st["settings"]["pixabay_key"] = bool((settings.get("pixabay_key") or "").strip())
            st["settings"]["openai_key"] = bool((settings.get("openai_key") or "").strip())
            st["settings"]["eleven_key"] = bool((settings.get("eleven_key") or "").strip())  # только «есть ли ключ»
            st["settings"]["deepl_key"] = bool((settings.get("deepl_key") or "").strip())
            st["settings"]["has_ai_key"] = bool((settings.get("api_key") or "").strip())
            st["has_key"] = bool(settings["api_key"].strip())
            st["version"] = VERSION
            st["update"] = {k: v for k, v in update_check.update_info.items() if not k.startswith("zip_")}
            st["update"]["can_auto"] = bool(update_check.update_info.get("zip_url"))
            st["update"]["status"] = dict(updater.status)
            return self._json(st)
        if u.path.startswith("/api/football/"):
            try:
                if u.path == "/api/football/geos":
                    return self._json(football_geos())
                if u.path == "/api/football/info":
                    return self._json(football_info(qs.get("league", ["bra1"])[0]))
                if u.path == "/api/football/fixtures":
                    from football import made as MD
                    out = football_fixtures(qs.get("geo", ["BR"])[0], int(qs.get("days", ["3"])[0]), qs.get("scope", ["auto"])[0])
                    MD.annotate(DATA, "match", out.get("matches"), MD.match_key)
                    return self._json(out)
                if u.path == "/api/football/voice_info":
                    from clipper import voiceover
                    key = (settings.get("eleven_key") or "").strip()
                    return self._json({"has_key": bool(key), "credits": voiceover.credits_left(key) if key else None,
                                       "voices": voiceover.list_voices(key), "voice": settings.get("news_voice") or "",
                                       "on": settings.get("foot_voice", True), "quality": settings.get("foot_voice_quality", "eco")})
                if u.path == "/api/football/ledger":
                    from football import results as RS
                    items = RS.load(DATA)
                    return self._json({"items": items[::-1][:200], "stats": RS.stats(items), "mass": RS.load_mass(DATA)[::-1][:60]})
                if u.path == "/api/football/news":
                    from football import news
                    geo = qs.get("geo", ["BR"])[0]
                    from football import made as MD
                    items = news.collect(geo)
                    MD.annotate(DATA, "news", items, lambda x: x.get("link"))
                    fresh = [x for x in items if not x.get("made")]
                    return self._json({"items": items, "suggest": news.how_many(fresh)})
            except Exception as e:
                traceback.print_exc()
                return self._json({"error": f"Ошибка: {e}"})
        if u.path.startswith("/api/fights/"):
            try:
                fgeo = _fgeo(qs.get("geo", [None])[0])
                if u.path == "/api/fights/geos":
                    from fights.geos import FIGHT_GEOS
                    return self._json({"geos": [{"id": k, "name": v["name"], "flag": v["flag"], "active": v["active"], "news_geo": v["news_geo"], "lang": v["lang"]}
                                                for k, v in FIGHT_GEOS.items()], "geo": _fgeo()})
                if u.path == "/api/fights/cards":
                    return self._json(fights_cards(int(qs.get("days", ["60"])[0]), qs.get("force", ["0"])[0] == "1", fgeo))
                if u.path == "/api/fights/auto":
                    st = fa_state(fgeo)
                    c = fa_cfg(fgeo)
                    nxt = (st.get("last_run") or 0) + float(c["every_hours"]) * 3600 if c["enabled"] else None
                    return self._json({"cfg": c, "last_run": st.get("last_run"), "report": st.get("last_report"),
                                       "next_run": nxt, "has_ai": bool(_ai_key()),
                                       "has_voice": bool((settings.get("eleven_key") or "").strip())})
                if u.path == "/api/fights/ledger":
                    from fights import ledger
                    items = ledger.of_geo(ledger.load(DATA), fgeo)
                    return self._json({"items": items[::-1][:200], "stats": ledger.stats(items)})
            except Exception as e:
                traceback.print_exc()
                return self._json({"error": f"Ошибка: {e}"})
        if u.path == "/api/library":
            return self._json(library())
        if u.path == "/thumb":
            p = qs.get("path", [""])[0]
            if not (p and os.path.isfile(p) and inside(p, settings["output_dir"])):
                return self._json({"error": "not found"}, 404)
            t = thumb_for(p)
            if not t:
                return self._json({"error": "no thumb"}, 404)
            with open(t, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path == "/api/history":
            return self._json(history())
        if u.path == "/media":
            return self._media(qs.get("path", [""])[0], download=qs.get("dl", ["0"])[0] == "1")
        self._json({"error": "not found"}, 404)

    def _media(self, path, download=False, trusted=False):
        if not (path and os.path.isfile(path) and (trusted or inside(path, settings["output_dir"]) or os.path.realpath(path) in PICKED)):
            return self._json({"error": "not found"}, 404)
        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            start = int(a) if a else max(0, size - int(b))
            end = int(b) if (a and b) else size - 1
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        if download:
            fn = os.path.basename(path)
            ascii_fn = fn.encode("ascii", "replace").decode().replace("?", "_").replace('"', "")
            self.send_header("Content-Disposition",
                             f"attachment; filename=\"{ascii_fn}\"; filename*=UTF-8''{urllib.parse.quote(fn)}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, BrokenPipeError):
            pass

    def do_POST(self):
        """Любая ошибка внутри — показываем её в программе, а не оставляем окно висеть на «Начинаю…»."""
        try:
            return self._do_post()
        except Exception as e:
            traceback.print_exc()
            try:
                return self._json({"error": f"Ошибка программы: {type(e).__name__}: {str(e)[:200]}. Перезапусти и напиши разработчику."}, 500)
            except Exception:
                return None

    def _do_post(self):
        u = urllib.parse.urlparse(self.path)
        if not self._authed():
            return self._json({"error": "forbidden"}, 403)
        try:
            data = self._body()
        except Exception:
            return self._json({"error": "bad json"}, 400)

        if u.path == "/api/keys/test":
            return self._json(test_key(data.get("name"), data.get("value")))
        if u.path == "/api/settings":
            for k in DEFAULTS:
                if k in data:
                    settings[k] = data[k].strip() if k in KEY_NAMES and isinstance(data[k], str) else data[k]
                    if _OVR:
                        _OVR["orig"][k] = settings[k]
            if settings.get("theme") not in THEMES:
                settings["theme"] = "jungle"
            save_settings(settings)
            return self._json({"ok": True})

        if u.path.startswith("/api/fights/"):
            try:
                from fights import ledger
                if u.path == "/api/fights/make":
                    return self._json(_start_foot("fights", fights_job, data))
                if u.path == "/api/fights/proof":
                    return self._json(_start_foot("fproof", fight_proof_job, data))
                fgeo = _fgeo(data.get("geo"))
                if u.path == "/api/fights/geo":
                    settings["fight_geo"] = fgeo
                    save_settings(settings)
                    return self._json({"ok": True, "geo": fgeo})
                if u.path == "/api/fights/auto":
                    c = fa_cfg(fgeo)
                    for k_, v_ in (data.get("cfg") or {}).items():
                        if k_ in FA_DEFAULT or k_ == "insert":
                            c[k_] = v_
                    fa_save_cfg(fgeo, c)
                    return self._json({"ok": True, "cfg": c})
                if u.path == "/api/fights/auto_run":
                    return self._json(_start_foot("fights_auto", fights_autopilot_job,
                                                  {"geo": fgeo, "opts": data.get("opts") or {}, "no_ai": data.get("no_ai"),
                                                   "no_voice": data.get("no_voice")}, need_voice=False))
                if u.path == "/api/fights/check":
                    ch = ledger.check(DATA, ai_key=_ai_key() or None)
                    items = ledger.of_geo(ledger.load(DATA), fgeo)
                    return self._json({"changed": len(ch), "items": items[::-1][:200], "stats": ledger.stats(items)})
                if u.path == "/api/fights/result":
                    ledger.set_result(DATA, data.get("key"), data.get("winner"), data.get("method") or None)
                    items = ledger.of_geo(ledger.load(DATA), fgeo)
                    return self._json({"items": items[::-1][:200], "stats": ledger.stats(items)})
            except ValueError as e:
                return self._json({"error": str(e)})
            except Exception as e:
                traceback.print_exc()
                return self._json({"error": f"Ошибка: {e}"})
        if u.path.startswith("/api/football/"):
            try:
                if u.path == "/api/football/predict":
                    return self._json(football_predict(data))
                if u.path == "/api/football/update":
                    from football import get_predictor
                    from football.data import update_matches
                    lg = _lg(data.get("league"))
                    n = update_matches(lg, DATA)
                    get_predictor(lg, DATA, refresh=True)
                    return self._json(dict(football_info(lg), updated=n))
                if u.path == "/api/football/backtest":
                    return self._json(football_backtest(data.get("league") or "bra1"))
                if u.path == "/api/football/voice_test":
                    from football import voice as VC, zalip as ZL
                    cfg = VC.voice_cfg(settings, DATA, required=True)
                    clip, _ = VC.say("Olá! Daqui a pouco tem Flamengo contra Palmeiras. Vamos ver o resultado!", cfg, "pt")
                    d = os.path.join(settings["output_dir"], "Футбол")
                    os.makedirs(d, exist_ok=True)
                    fn = os.path.join(d, "Проба голоса.wav")
                    ZL.write_wav(fn, clip / (abs(clip).max() or 1) * 0.9)
                    return self._json({"file": fn})
                if u.path == "/api/football/check":
                    from football import results as RS
                    ch = RS.check(DATA)
                    chm = RS.check_mass(DATA)
                    items = RS.load(DATA)
                    return self._json({"changed": len(ch) + len(chm), "items": items[::-1][:200], "stats": RS.stats(items),
                                       "mass": RS.load_mass(DATA)[::-1][:60]})
                if u.path == "/api/football/proof":
                    return self._json(_start_foot("proof", proof_job, data))
                if u.path == "/api/football/mass_proof":
                    return self._json(_start_foot("proof", mass_proof_job, data))
                if u.path == "/api/football/zalip":
                    return self._json(_start_foot("zalip", zalip_job, data))
                if u.path == "/api/football/bolinha":
                    return self._json(_start_foot("bolinha", bolinha_job, data, need_voice=False))
                if u.path == "/api/football/news_make":
                    return self._json(_start_foot("news", news_job, data))
                if u.path == "/api/football/autopilot":
                    return self._json(_start_foot("autopilot", autopilot_job, data))
            except ValueError as e:
                return self._json({"error": str(e)})
            except Exception as e:
                traceback.print_exc()
                return self._json({"error": f"Ошибка: {e}"})

        if u.path == "/api/start":
            raw_list = data.get("sources") or [data.get("source") or ""]
            raw_list = [r for r in raw_list if (r or "").strip()]
            srcs = [normalize_source(r) for r in raw_list]
            print("Запрос на нарезку:", repr(raw_list), "->", repr(srcs))
            err = None
            if not raw_list:
                err = "Вставь ссылку или выбери файл"
            elif not all(srcs):
                bad = raw_list[srcs.index(None)]
                err = (f"Не понял ссылку «{bad[:60]}». Скопируй её из адресной строки браузера целиком, например:\n"
                       "https://www.twitch.tv/videos/2300000000 или https://www.youtube.com/watch?v=…")
            elif data.get("timecodes", "").strip() and not parse_timecodes(data["timecodes"]):
                err = "Не понял таймкоды. Пиши по одному на строку, например: 1:12:30 - 1:13:10"
            if err:
                print("Отклонено:", err)
                with state_lock:
                    if not state["running"]:
                        state.update(error=err, message="", progress=None, log=[], started=None, finished=None)
                return self._json({"error": err}, 400)
            if not data.get("force"):
                warn = seen_warning(srcs)
                if warn:
                    return self._json({"seen": warn})
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Уже идёт обработка"}, 409)
                state.update(running=True, message="Начинаю…", progress=None, log=[], clips=[], result=None,
                             error=None, out_dir=None, title=None, started=time.time(), finished=None,
                             queue=[{"source": x, "status": "wait"} for x in srcs], task="clip")
            try:
                threading.Thread(target=job, args=(srcs, dict(settings), data.get("timecodes", ""), data.get("voice_ins"),
                                                   data.get("variants")), daemon=True).start()
            except Exception as e:  # нарезка не запустилась — не оставляем окно висеть на «Начинаю…»
                traceback.print_exc()
                msg = f"Нарезка не запустилась: {type(e).__name__}: {str(e)[:200]}"
                with state_lock:
                    state.update(running=False, error=msg, message="", finished=time.time())
                return self._json({"error": msg}, 500)
            _on_log(f"Запускаю нарезку: {len(srcs)} " + ("ссылка" if len(srcs) == 1 else "ссылок/файлов"))
            return self._json({"ok": True})

        if u.path == "/api/compose":
            d = data.get("dir") or ""
            if not (d and inside(d, settings["output_dir"]) and os.path.isfile(os.path.join(d, "report.json"))):
                return self._json({"error": "Нарезка не найдена"}, 404)
            print("Сплит-экран:", json.dumps(data, ensure_ascii=False)[:500])
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
                state.update(running=True, message="Готовлю сплит-экран…", progress=None, log=[], clips=[],
                             error=None, out_dir=d, title=None, started=time.time(), finished=None)
            threading.Thread(target=compose_job, args=(data,), daemon=True).start()
            return self._json({"ok": True})

        if u.path in ("/api/recut", "/api/concat"):
            d = data.get("dir") or ""
            if not (d and inside(d, settings["output_dir"]) and os.path.isfile(os.path.join(d, "report.json"))):
                return self._json({"error": "Нарезка не найдена"}, 404)
            from clipper import editor
            print(u.path, json.dumps(data, ensure_ascii=False)[:400])
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
                state.update(running=True, message="Начинаю…", progress=None, log=[], result=None,
                             error=None, out_dir=d, started=time.time(), finished=None, queue=[],
                             task=u.path[5:])
                if u.path == "/api/concat":
                    state["clips"] = []
            if u.path == "/api/recut":
                ch = {k: data[k] for k in ("start", "end", "opts", "sub_lines", "title") if k in data}
                args = ("recut", editor.recut, d, int(data["rank"]), ch)
            else:
                args = ("concat", editor.concat, d, data.get("ranks") or [], data.get("transition", "fade"))
            threading.Thread(target=task_job, args=args, daemon=True).start()
            return self._json({"ok": True})

        if u.path == "/api/ytvideo":
            for k in ("eleven_key", "pexels_key", "pixabay_key"):
                v = (data.get(k) or "").strip()
                if v:
                    settings[k] = v
                    save_settings(settings)
            ek = (settings.get("eleven_key") or "").strip()
            if not ek:
                return self._json({"error": "Нет ключа ElevenLabs — добавь его в ⚙ Настройках программы", "need_key": "eleven_key"})
            if not (data.get("voice") or "").strip():
                return self._json({"error": "Укажи голос ElevenLabs (ID голоса)"})
            if not (data.get("topic") or "").strip() and not (data.get("script") or "").strip():
                return self._json({"error": "Напиши тему ролика или вставь готовый текст"})
            ak = (settings.get("api_key") or "").strip()
            if not (data.get("script") or "").strip() and not ak:
                return self._json({"error": "Чтобы ИИ писал текст, вставь ключ Anthropic в настройках (или вставь готовый текст)"})
            pk, xk = (settings.get("pexels_key") or "").strip(), (settings.get("pixabay_key") or "").strip()
            if not (pk or xk or os.path.isdir((data.get("footage_dir") or "").strip())):
                return self._json({"error": "Нужен футаж: вставь ключ Pexels или Pixabay или выбери папку со своими видео"})
            req = {k: data.get(k) for k in ("fmt", "topic", "keys", "script", "lang", "voice", "model", "badge", "color",
                                            "thumb", "music", "footage_dir", "footage", "wish")}
            print("Одиночный ролик:", json.dumps({k: v for k, v in req.items() if k != "script"}, ensure_ascii=False)[:400])

            def yjob(req=req, ak=ak, ek=ek, pk=pk, xk=xk):
                from clipper.ytvideo import make_video
                return make_video(req, settings["output_dir"], ak, Config().llm_model, ek, pk, xk, (settings.get("openai_key") or "").strip())
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
                state.update(running=True, message="Начинаю…", progress=None, log=[], result=None, clips=[],
                             error=None, out_dir=None, started=time.time(), finished=None, queue=[], task="ytvideo")
            threading.Thread(target=task_job, args=("ytvideo", yjob), daemon=True).start()
            return self._json({"ok": True})

        if u.path == "/api/br/config":
            from brshorts import api as br, make as br_make
            br_make.set_config(DATA, data)
            return self._json(br.info(DATA, settings["output_dir"]))

        if u.path == "/api/br/auto":
            from brshorts import api as br
            res, brjob = br.auto(br_auto(), data)
            if brjob is None:
                return self._json(res)
            return self._json({"ok": True} if br_start("brauto", brjob) else {"error": "Дождись окончания текущей обработки"})

        if u.path == "/api/br/make":
            from brshorts import api as br
            err, brjob = br.job(data, DATA, settings, Config().llm_model, br_auto())
            if err:
                return self._json(err)
            if not br_start("brshort", brjob):
                return self._json({"error": "Дождись окончания текущей обработки"}, 409)
            return self._json({"ok": True})

        if u.path in ("/api/previews", "/api/music"):
            if u.path == "/api/previews":
                key = (data.get("openai_key") or "").strip()
                if key:
                    settings["openai_key"] = key
                    save_settings(settings)
                key = key or (settings.get("openai_key") or "").strip()
                if not key:
                    return self._json({"error": "Нет ключа OpenAI — добавь его в ⚙ Настройках программы", "need_key": "openai_key"})
                if not (data.get("prompt") or "").strip():
                    return self._json({"error": "Опиши, что должно быть на превью"})
                pls = [p for p in (data.get("platforms") or ["tiktok"]) if p in ("tiktok", "youtube")] or ["tiktok"]
                n = max(1, min(6, int(data.get("count") or 1)))
                out_dir = os.path.join(settings["output_dir"], "Превью")
                print("Превью:", json.dumps({"prompt": data.get("prompt"), "platforms": pls, "count": n}, ensure_ascii=False))

                def xjob(prompt=data.get("prompt"), pls=pls, n=n, key=key, out_dir=out_dir):
                    from clipper.extras import generate_previews
                    return {"files": generate_previews(prompt, pls, n, key, out_dir), "dir": out_dir}
                args = ("previews", xjob)
            else:
                url = (data.get("url") or "").strip()
                if not re.match(r"^https?://", url):
                    return self._json({"error": "Вставь ссылку на ролик YouTube"})
                print("Музыка:", url)

                def xjob(url=url):
                    from clipper.extras import download_music
                    return download_music(url, os.path.join(settings["output_dir"], "Музыка"))
                args = ("music", xjob)
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
                state.update(running=True, message="Начинаю…", progress=None, log=[], result=None, clips=[],
                             error=None, out_dir=None, started=time.time(), finished=None, queue=[], task=args[0])
            threading.Thread(target=task_job, args=args, daemon=True).start()
            return self._json({"ok": True})

        if u.path == "/api/strip":
            paths = [p for p in (data.get("paths") or []) if os.path.isfile(p)]
            if not paths:
                paths = pick_dialog("videos") or []
            if not paths:
                return self._json({"error": ""})
            print("Убрать метаданные:", paths)
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
                state.update(running=True, message="Начинаю…", progress=None, log=[], result=None, clips=[],
                             error=None, out_dir=None, started=time.time(), finished=None, queue=[], task="strip")
            threading.Thread(target=task_job, args=("strip", strip_job, paths), daemon=True).start()
            return self._json({"ok": True, "count": len(paths)})

        if u.path == "/api/own_variants":
            if not OWN["info"]:
                return self._json({"error": "Сначала выбери видео"})
            if not os.path.isfile(OWN["info"].get("path") or ""):
                return self._json({"error": "Исходное видео не найдено: его переименовали, переместили или удалили после выбора. Выбери видео заново (кнопка «Выбрать видео»)."})
            if data.get("random"):
                base = data.get("base") or {}
                if OWN["info"].get("band") and not base.get("cover"):
                    base = {**base, "no_flip": True}
                vs = random_variants(base, int(data["random"]), platform=data.get("platform"))
            else:
                vs = (data.get("variants") or [])[:5]
            if not vs:
                return self._json({"error": "Нет вариантов"})
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
                state.update(running=True, message="Начинаю…", progress=None, log=[], result=None, clips=[],
                             error=None, out_dir=None, started=time.time(), finished=None, task="own_variants",
                             queue=[{"source": f"Вариант {i + 1}: {variant_summary(v)}", "status": "wait"} for i, v in enumerate(vs)])
            print("Варианты:", json.dumps(vs, ensure_ascii=False)[:500])
            threading.Thread(target=own_variants_job, args=({**data, "variants": vs},), daemon=True).start()
            return self._json({"ok": True})

        if u.path == "/api/localize":
            path = (data.get("path") or "").strip().strip('"')
            if not path or not os.path.isfile(path):
                return self._json({"error": "Выбери видео, которое нужно локализовать"})
            key = (data.get("eleven_key") or "").strip()
            if key:
                settings["eleven_key"] = key
            dk = (data.get("deepl_key") or "").strip()
            if dk:
                settings["deepl_key"] = dk
            if data.get("voice"):
                settings["eleven_voice"] = str(data["voice"])[:64]
            if data.get("mode") in ("tts", "dub"):
                settings["loc_mode"] = data["mode"]
            save_settings(settings)
            if not (settings.get("eleven_key") or "").strip():
                return self._json({"error": "Нет ключа ElevenLabs — без него озвучку не сделать. Добавь его в ⚙ Настройках программы", "need_key": "eleven_key"})
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
                state.update(running=True, message="Начинаю…", progress=None, log=[], result=None, clips=[],
                             error=None, out_dir=None, started=time.time(), finished=None, task="localize",
                             queue=[{"source": os.path.basename(path), "status": "wait"}])
            print("Локализация:", json.dumps({k: v for k, v in data.items() if k not in ("eleven_key", "deepl_key")},
                                             ensure_ascii=False)[:400])
            threading.Thread(target=localize_job, args=({**data, "path": path},), daemon=True).start()
            return self._json({"ok": True})

        if u.path == "/api/react":
            raw = (data.get("source") or "").strip()
            if not raw:
                return self._json({"error": "Вставь ссылку на стрим или выбери файл стрима"})
            source = normalize_source(raw)
            if not source:
                return self._json({"error": "Не понимаю ссылку. Вставь ссылку на стрим (YouTube, Twitch, Kick…) или выбери файл"})
            gameplay = [p.strip().strip('"') for p in (data.get("gameplay") or [])]
            gameplay = [p for p in gameplay if os.path.isfile(p)]
            if not gameplay:
                return self._json({"error": "Выбери хотя бы одно видео с геймплеем"})
            if not data.get("force"):
                warn = seen_warning([source])
                if warn:
                    return self._json({"seen": warn})
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
                state.update(running=True, message="Начинаю…", progress=None, log=[], result=None, clips=[],
                             error=None, out_dir=None, started=time.time(), finished=None, task="react",
                             queue=[{"source": raw, "status": "wait"}])
            print("Реакция + геймплей:", json.dumps({**data, "source": raw}, ensure_ascii=False)[:500])
            threading.Thread(target=react_job, args=({**data, "source": source, "gameplay": gameplay},), daemon=True).start()
            return self._json({"ok": True})

        if u.path == "/api/own_batch":
            paths = [p.strip().strip('"') for p in (data.get("paths") or [])]
            paths = [p for p in paths if os.path.isfile(p)]
            if not paths:
                return self._json({"error": "Выбери хотя бы одно видео"})
            print("Пакетная обработка:", paths)
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
                state.update(running=True, message="Начинаю…", progress=None, log=[], result=None, clips=[],
                             error=None, out_dir=None, started=time.time(), finished=None, task="own_batch",
                             queue=[{"source": os.path.basename(p), "status": "wait"} for p in paths])
            threading.Thread(target=own_batch_job, args=(paths, data), daemon=True).start()
            return self._json({"ok": True})

        if u.path in ("/api/own_analyze", "/api/own_render"):
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
            if u.path == "/api/own_analyze":
                path = (data.get("path") or "").strip().strip('"')
                if not path:
                    path = pick_dialog("file") or ""
                if not path:
                    return self._json({"error": ""})
                if not os.path.isfile(path):
                    return self._json({"error": "Файл не найден: " + path})
                args = ("own_analyze", own_analyze_job, path, bool(data.get("transcribe", True)))
            else:
                if OWN["info"] and not os.path.isfile(OWN["info"].get("path") or ""):
                    return self._json({"error": "Исходное видео не найдено: его переименовали, переместили или удалили после выбора. Выбери видео заново (кнопка «Выбрать видео»)."})
                args = ("own_render", own_render_job, data)
            print(u.path, json.dumps(data, ensure_ascii=False)[:300])
            with state_lock:
                state.update(running=True, message="Начинаю…", progress=None, log=[], result=None, clips=[],
                             error=None, out_dir=None, started=time.time(), finished=None, queue=[], task=u.path[5:])
            threading.Thread(target=task_job, args=args, daemon=True).start()
            return self._json({"ok": True, "path": args[2] if u.path == "/api/own_analyze" else None})

        if u.path == "/api/delete_videos":
            with state_lock:
                if state["running"]:
                    return self._json({"error": "Дождись окончания текущей обработки"}, 409)
            removed = delete_videos(data.get("paths") or [])
            print("Удалено видео:", len(removed))
            return self._json({"ok": True, "removed": len(removed)})

        if u.path == "/api/save_copies":
            paths = [p for p in (data.get("paths") or []) if os.path.isfile(p) and inside(p, settings["output_dir"])]
            if not paths:
                return self._json({"error": "Нечего сохранять"})
            dest = pick_dialog("folder")
            if not dest:
                return self._json({"error": ""})
            n = 0
            for p in paths:
                target = os.path.join(dest, os.path.basename(p))
                k = 2
                while os.path.exists(target):
                    b, e = os.path.splitext(os.path.basename(p))
                    target = os.path.join(dest, f"{b} ({k}){e}")
                    k += 1
                shutil.copy2(p, target)
                n += 1
            return self._json({"ok": True, "copied": n, "dest": dest})

        if u.path == "/api/lines":
            d = data.get("dir") or ""
            if not (d and inside(d, settings["output_dir"])):
                return self._json({"error": "not found"}, 404)
            from clipper import editor
            try:
                return self._json({"lines": editor.clip_lines(d, int(data["rank"]))})
            except Exception as e:
                return self._json({"lines": [], "error": str(e)})

        if u.path == "/api/report":
            d = data.get("dir") or ""
            rep = os.path.join(d, "report.json")
            if not (d and inside(d, settings["output_dir"]) and os.path.isfile(rep)):
                return self._json({"error": "not found"}, 404)
            with open(rep, encoding="utf-8") as f:
                r = json.load(f)
            for c in r["clips"]:
                c["has_srt"] = os.path.isfile(os.path.splitext(c["file"])[0] + ".srt")
            return self._json(r)

        if u.path == "/api/do_update":
            if not update_check.update_info.get("zip_url"):
                return self._json({"error": "Новой версии с архивом не нашлось"})
            with state_lock:
                busy = state["running"]
            if busy and not data.get("force"):
                return self._json({"busy": True})
            updater.start(ROOT, lambda: os._exit(0))
            return self._json({"ok": True})

        if u.path == "/api/open_update":
            # открываем страницу релиза в обычном браузере; адрес берём только из проверки обновлений
            url = update_check.update_info.get("url")
            if not url:
                return self._json({"error": "no update"}, 404)
            import webbrowser
            webbrowser.open(url)
            return self._json({"ok": True})

        if u.path == "/api/cancel":
            utils.cancel_event.set()
            _on_log("Останавливаю…")
            return self._json({"ok": True})

        if u.path == "/api/pick":
            res = pick_dialog(data.get("kind", "file"))
            for x in (res if isinstance(res, list) else [res] if res else []):
                PICKED.add(os.path.realpath(x))
            return self._json({"path": res})

        if u.path == "/api/media_info":
            from clipper.render import _probe_insert
            p = data.get("path") or ""
            info = _probe_insert(p) if os.path.isfile(p) else None
            if info:
                PICKED.add(os.path.realpath(p))
            return self._json(info or {})

        if u.path == "/api/open":
            p = data.get("path") or settings["output_dir"]
            if not inside(p, settings["output_dir"]) and os.path.realpath(p) != os.path.realpath(settings["output_dir"]):
                return self._json({"error": "forbidden"}, 403)
            os.makedirs(settings["output_dir"], exist_ok=True)
            if os.name == "nt":
                if data.get("reveal") and os.path.isfile(p):
                    utils.run(["explorer", "/select,", os.path.normpath(p)], check=False)
                else:
                    os.startfile(os.path.normpath(p))
            return self._json({"ok": True})

        if u.path == "/api/delete-folder":
            p = data.get("path", "")
            if p and inside(p, settings["output_dir"]) and os.path.realpath(p) != os.path.realpath(settings["output_dir"]):
                shutil.rmtree(p, ignore_errors=True)
                return self._json({"ok": True})
            return self._json({"error": "forbidden"}, 403)

        self._json({"error": "not found"}, 404)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def find_browser():
    cands = []
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            cands.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
            cands.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


def open_window(url):
    br = find_browser()
    if br:
        profile = os.path.join(DATA, "window")
        return subprocess.Popen([
            br, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1400,900",
            "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
        ])
    import webbrowser
    webbrowser.open(url)
    return None


def main():
    port = free_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    print("Сервер:", url)
    proc = open_window(url)
    updater.cleanup(ROOT)
    update_check.start()
    threading.Thread(target=WARM_PS.start, daemon=True).start()
    threading.Thread(target=fights_autopilot_loop, daemon=True).start()
    threading.Thread(target=br_auto().loop, daemon=True).start()

    if proc is not None:
        proc.wait()  # окно закрыли
        # Edge иногда передаёт окно другому процессу — тогда ориентируемся на опрос страницы
        if time.time() - last_seen["t"] < 5:
            while time.time() - last_seen["t"] < 20:
                time.sleep(2)
    else:
        while time.time() - last_seen["t"] < 60:
            time.sleep(3)
    utils.cancel_event.set()
    utils.kill_all()
    print("Окно закрыто — выхожу")
    srv.shutdown()
    os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        raise
