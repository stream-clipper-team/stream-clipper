"""Сборка одного шортса: тема → сценарий → голос → фон → кадры → звук → готовый файл и тексты для публикации."""
import itertools
import json
import os
import random
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request

import numpy as np

from clipper.utils import check_cancel, log, run, safe_name

from . import cover, poker, shot, sound, voice, writer
from .more import MORE
from .specs import CHANNELS, DIMS, TEMPLATES

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_VOICE, TAIL = 24.3, .7        # голос вместе с концовкой укладываем в 25 секунд
MIN_VOICE = 19.4
KIT_DAYS = 14        # столько дней храним заготовки для пересъёмки
TPL_VER = 2
BG_MAX = 4         # разных видео на один ролик
SHOT_FIRST, SHOT_MAX = 2.6, 3.8     # картинка не стоит дольше четырёх секунд, а первая сменяется ещё быстрее
PIC = (".jpg", ".jpeg", ".png", ".webp")


# ---------------------------------------------------------------- настройки и память раздела
def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(path, d):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


OUT_DIR = r"Y:\Арбитраж\Исходники\Завтра\YouTube"      # сюда складываются готовые ролики, если папка «Завтра» есть на компьютере


def out_base(chosen, out_root):
    """→ (папка для готовых роликов, замечание). Недоступный диск не должен губить готовый ролик."""
    want, spare = chosen or OUT_DIR, os.path.join(out_root, "YouTube")
    if os.path.isdir(want) or os.path.isdir(os.path.dirname(want.rstrip("\\/"))):
        return want, ""
    return spare, f"Папка {want} недоступна" if chosen else ""


def cfg_path(data):
    return os.path.join(data, "brshorts", "config.json")


def get_config(data):
    c = _load(cfg_path(data), {})
    c.setdefault("channels", json.loads(json.dumps(CHANNELS)))
    if c.setdefault("tpl_ver", 1) < TPL_VER:      # новые шаблоны сами появляются у своих каналов, снятые галочки потом не возвращаются
        new = {x["name"]: x["templates"] for x in CHANNELS}
        for x in c["channels"]:
            x["templates"] = x["templates"] + [t for t in new.get(x["name"], []) if t in MORE and t not in x["templates"]]
        c["tpl_ver"] = TPL_VER
    for k in ("footage_dir", "music", "model", "out_dir"):
        c.setdefault(k, "")
    return c


def set_config(data, new):
    c = get_config(data)
    if isinstance(new.get("channels"), list):
        ch = []
        for x in new["channels"][:20]:
            name = str(x.get("name") or "").strip()[:60]
            if not name:
                continue
            col = [q for q in (x.get("colors") or []) if re.fullmatch(r"#[0-9a-fA-F]{6}", str(q))][:6]
            ch.append({"name": name, "colors": col or ["#FF7A6E"], "templates": [q for q in (x.get("templates") or []) if q in TEMPLATES] or list(TEMPLATES),
                       **{k: str(x.get(k) or "").strip()[:60] for k in ("voice", "voice2", "voice3")}})
        c["channels"] = ch
    for k in ("footage_dir", "music", "model", "out_dir"):
        if k in new:
            c[k] = str(new[k] or "").strip()
    _save(cfg_path(data), c)
    return c


def _fresh(options, used, rng):
    """Вариант, который дольше всего не использовали."""
    options = list(options)
    rng.shuffle(options)
    return min(options, key=lambda o: (used.index(o) * -1 if o in used else -999))


# ---------------------------------------------------------------- фон
def _pixabay(q, key):
    req = urllib.request.Request("https://pixabay.com/api/videos/?" + urllib.parse.urlencode({"key": key, "q": q[:100], "per_page": 30, "safesearch": "true", "video_type": "film"}),
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=40) as r:
        d = json.loads(r.read().decode())
    tall, wide = [], []
    for h in d.get("hits") or []:
        all_ = h.get("videos") or {}
        vs = [v for v in all_.values() if v.get("url") and max(v.get("width") or 0, v.get("height") or 0) >= 1280 and (v.get("size") or 0) < 60_000_000]
        if vs and (h.get("duration") or 0) >= 5:
            v = min(vs, key=lambda x: abs(max(x["width"], x["height"]) - 1920))
            pic = next((all_[k]["thumbnail"] for k in ("small", "tiny", "medium", "large") if (all_.get(k) or {}).get("thumbnail")), "")
            (tall if v["height"] > v["width"] else wide).append((f"pixabay:{h['id']}", v["url"], pic))
    return tall + wide      # вертикальные вперёд, у остальных берём середину кадра


def _load_url(url, limit=0):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=180 if not limit else 25) as r:
        return r.read(limit) if limit else r.read()


def find_video(queries, key, cache, used, about="", api_key="", ai_model=""):
    """→ [(id, путь)], до BG_MAX разных видео. Отбор в два прохода: ИИ смотрит обложки вариантов, потом кадры из начала, середины и конца скачанных."""
    lists = []
    for q in queries:
        try:
            lists.append(_pixabay(q, key)[:8])
        except Exception as e:
            log(f"Pixabay не ответил ({type(e).__name__} {getattr(e, 'code', '')})")      # без адреса: в нём ключ
            break
    pool = {}
    for row in itertools.zip_longest(*lists):       # по одному от каждого запроса: видеоряд получается разным
        for c in row:
            if c:
                pool.setdefault(c[0], c)
    if not pool:
        return []
    ids = list(pool)
    if api_key:
        pics = []
        for i in ids[:20]:
            try:
                pics.append((i, _load_url(pool[i][2], 3_000_000)))
            except Exception:
                continue
        try:
            ids = cover.choose(pics, about, api_key, ai_model) if pics else []
        except Exception as e:
            check_cancel()
            log(f"Фон проверить не вышло ({type(e).__name__})")
            ids = []
        log(f"Фон: по теме подошло видео {len(ids)} из {len(pics)}")
    ids = [i for i in ids if i not in used] + [i for i in ids if i in used]      # что недавно было на канале — в конец
    got = []
    for pid in ids[:BG_MAX * 2]:
        if len(got) > BG_MAX:
            break
        check_cancel()
        path = os.path.join(cache, pid.replace(":", "_") + ".mp4")
        try:
            if not os.path.isfile(path):
                os.makedirs(cache, exist_ok=True)
                with open(path + ".part", "wb") as f:
                    f.write(_load_url(pool[pid][1]))
                os.replace(path + ".part", path)
            got.append((pid, path))
        except Exception as e:
            log(f"Фон не скачался ({type(e).__name__})")
    if got and api_key:
        try:
            ok = cover.vet([(i, _peek(p)) for i, p in got], about, api_key, ai_model)
            log(f"Фон: после просмотра кадров осталось {len(ok)} из {len(got)}")
            got = sorted((g for g in got if g[0] in ok), key=lambda g: ok.index(g[0]))
        except Exception as e:
            check_cancel()
            log(f"Кадры видео проверить не вышло ({type(e).__name__}), верю отбору по обложкам")
    return got[:BG_MAX]


def _length(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], stdout=subprocess.PIPE)
    try:
        return float(r.stdout.decode().strip())
    except ValueError:
        return 0.0


def _peek(path):
    """Три кадра видео: по одной обложке не видно, что через секунду появится чужой флаг или надпись."""
    n, out = _length(path), []
    for k in (.08, .5, .9):
        r = run(["ffmpeg", "-v", "error", "-ss", f"{n * k:.2f}", "-i", path, "-frames:v", "1", "-vf", "scale=512:512:force_original_aspect_ratio=decrease", "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"], stdout=subprocess.PIPE)
        if r.stdout:
            out.append(r.stdout)
    return out


def own_bg(folder, used, rng):
    if folder and os.path.isdir(folder):
        fs = [os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith((".mp4", ".mov", ".webm", ".mkv") + PIC)]
        rng.shuffle(fs)
        fs.sort(key=lambda p: -used.index(p) if p in used else -999)
        return [(p, p) for p in fs[:BG_MAX]]
    return []


def find_bg(sc, t, topic, cfg, keys, ai_model, cache, work, used, rng, wish=""):
    """Видеоряд по теме → [(id, путь)]: видео Pixabay, которые одобрил ИИ → картинка OpenAI под сюжет → своя папка."""
    qs = [q for q in (sc.get("footage") or []) if isinstance(q, str) and q.strip()] + [t["footage"]]
    about = f"Título: {sc.get('title') or topic}\nFala: {' '.join(sc['lines'])[:600]}" + (f"\nPedido do editor sobre a imagem (pode estar em russo): {wish}" if wish else "")
    if keys.get("pixabay_key"):
        got = find_video(qs, keys["pixabay_key"], cache, used, about, keys.get("api_key") or "", ai_model)
        if got:
            return got
    if keys.get("openai_key"):
        log("Подходящего видео нет, рисую фон под тему…")
        try:
            return [("openai", cover.backdrop(str(sc.get("bg_image") or sc.get("cover_image") or "").strip() or f"{t['footage']}, documentary, night", os.path.join(work, "bgpic.jpg"), keys["openai_key"]))]
        except Exception as e:
            check_cancel()
            log(f"⚠ Фон от OpenAI не вышел ({str(e)[:120]})")
    return own_bg(cfg["footage_dir"], used, rng)


def shots(lines, dur):
    """Когда менять картинку: по началу фраз, первый раз быстро, дальше не реже чем раз в SHOT_MAX секунд. → [начало плана]"""
    line = [l["a"] - .08 for l in lines]
    part = [l["w"][i][1] - .05 for l in lines for i in range(1, len(l["w"])) if re.search(r"[,:;.?!]$", l["w"][i - 1][0])]
    word = [x[1] - .03 for l in lines for x in l["w"]]
    out = [0.0]
    while dur - out[-1] > SHOT_MAX:
        a, top = out[-1], SHOT_FIRST if len(out) == 1 else SHOT_MAX
        out.append(next((max(q) for q in ([x for x in c if a + 1.3 <= x <= a + top] for c in (line, part, word)) if q), a + top))
    return [round(x, 3) for x in out]


CROPS = ((1.0, .5, .5), (1.25, .35, .4), (1.12, .65, .5), (1.32, .55, .6))      # крупность и сдвиг: одно и то же видео во второй раз выглядит другим планом


def make_bg(paths, work, dur, cuts=(0.0,), start=0.0):
    """Кадры фона 1080×1920: на каждый план своё видео или другая крупность. → имя файла для каждого кадра ролика."""
    paths = [paths] if isinstance(paths, str) else list(paths or [])
    d = os.path.join(work, "bg")
    os.makedirs(d, exist_ok=True)
    total, names = int(round(dur * shot.FPS)), []
    if not paths:
        run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x141a26:s=1080x1920", "-frames:v", "1", os.path.join(d, "x.jpg")])
        names = ["bg/x.jpg"] * total
    size = {p: 0 if p.lower().endswith(PIC) else _length(p) for p in paths}
    ends = [int(round(c * shot.FPS)) for c in cuts[1:]] + [total]
    for i, end in enumerate(ends if paths else []):
        n, p, again = end - len(names), paths[i % len(paths)], i // len(paths)
        if n <= 0:
            continue
        z, x, y = CROPS[(again + (i if len(paths) == 1 else 0)) % len(CROPS)]
        W, H = int(1080 * z) // 2 * 2, int(1920 * z) // 2 * 2
        vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop=1080:1920:(iw-1080)*{x}:(ih-1920)*{y}"
        out = ["-q:v", "3", os.path.join(d, f"{i:02d}_%04d.jpg")]
        if p.lower().endswith(PIC):
            run(["ffmpeg", "-v", "error", "-y", "-i", p, "-vf", vf, "-frames:v", "1", *out])
        else:
            room = max(0.0, size[p] - n / shot.FPS - .1)
            run(["ffmpeg", "-v", "error", "-y", "-ss", f"{(start + again * 4.3) % room if room > .5 else 0:.2f}", "-i", p, "-an", "-vf", f"{vf},fps={shot.FPS}", "-frames:v", str(n), *out])
        cnt = len([f for f in os.listdir(d) if f.startswith(f"{i:02d}_")])
        if not cnt:
            raise RuntimeError("Не удалось прочитать фоновое видео")
        names += [f"bg/{i:02d}_{shot.bounce(k, cnt) + 1:04d}.jpg" for k in range(n)]
    shutil.copy(os.path.join(work, names[min(len(names) - 1, shot.FPS)]), os.path.join(work, "cover.jpg"))
    return names


# ---------------------------------------------------------------- страница и ролик
def build_page(tpl, data, work, first="cover.jpg"):
    for f in os.listdir(os.path.join(HERE, "assets")):
        if not f.endswith(".txt"):
            shutil.copy(os.path.join(HERE, "assets", f), work)
    with open(os.path.join(HERE, "tpl", tpl + ".html"), encoding="utf-8") as f:
        body, code = f.read().rsplit("<script>", 1)
    js = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    page = os.path.join(work, "index.html")
    with open(page, "w", encoding="utf-8") as f:
        f.write('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><script src="gsap.min.js"></script><link rel="stylesheet" href="core.css"></head>'
                f'<body><div id="root"><img id="bg" src="{first}"><div id="dim"></div>{body}</div><script>window.DATA={js}</script><script>{code}'
                '<script src="core.js"></script></body></html>')
    return "file:///" + urllib.parse.quote(os.path.abspath(page).replace("\\", "/").lstrip("/"), safe="/:")


def assemble(tpl, sc, audio, lines, look, bg_path, work, out, music=None, thumb=""):
    """Готовый сценарий и голос → mp4. Возвращает длительность."""
    dur = round(lines[-1]["b"] + TAIL, 2)
    log("Готовлю фон…", .4)
    cuts = shots(lines, dur)
    bg = make_bg(bg_path, work, dur, cuts, look.get("bg_start", 0))
    data = {k: sc.get(k) for k in ("slots", "question", "pin", "cover")}
    data.update(L=lines, D=dur, B=cuts, accent=look["accent"], dim=look.get("dim"), sub=look.get("sub", 0), badge=look.get("badge") or "")
    if thumb:
        cover.fit(thumb, os.path.join(work, "thumb.jpg"))
        data["thumb"] = True
    page = shot.Page(build_page(tpl, data, work, bg[0]))
    try:
        sfx = json.loads(page.js("JSON.stringify(window.SFX)"))
        log("Рисую ролик…", .45)
        v = os.path.join(work, "v.mp4")
        shot.render(page, dur, bg, v, lambda p: log(f"Рисую ролик… {p * 100:.0f}%", .45 + p * .45))
    finally:
        page.close()
    log("Звук…", .92)
    pcm = os.path.join(work, "mix.f32")
    sound.mix(audio, lines, sfx, dur, pcm, look.get("music", 0), music)
    sound.join(v, pcm, out)
    return dur


def words_for(mine):
    """Сколько слов укладывается в 20–25 секунд. Темп берём с прошлых роликов канала: у каждого голоса он свой."""
    p = sorted(h["pace"] for h in mine if h.get("pace"))
    pace = min(3.6, max(2.1, p[len(p) // 2])) if p else 2.7
    return round(pace * MIN_VOICE), round(pace * MAX_VOICE * 1.06)


def kits(data_dir):
    return os.path.join(data_dir, "brshorts", "kits")


def save_kit(data_dir, d, audio, thumb, bg, work):
    """Текст, озвучка и картинки готового ролика: из них его можно переснять, не платя за всё заново. Лежат две недели."""
    root = kits(data_dir)
    os.makedirs(root, exist_ok=True)
    for x in os.listdir(root):
        if time.time() - os.path.getmtime(os.path.join(root, x)) > KIT_DAYS * 86400:
            shutil.rmtree(os.path.join(root, x), ignore_errors=True)
    name = time.strftime("%Y%m%d_%H%M%S_") + f"{random.randrange(16 ** 4):04x}"
    p = os.path.join(root, name)
    os.makedirs(p)
    np.save(os.path.join(p, "voice.npy"), np.asarray(audio, np.float32))
    if thumb and os.path.isfile(thumb):
        d["thumb"] = "thumb" + os.path.splitext(thumb)[1].lower()
        shutil.copy(thumb, os.path.join(p, d["thumb"]))
    d["bg"] = []
    for i, x in enumerate(bg):
        if os.path.abspath(x).startswith(os.path.abspath(work)):
            n = f"bgpic{i}" + os.path.splitext(x)[1].lower()
            shutil.copy(x, os.path.join(p, n))
            x = n
        d["bg"].append(x)
    with open(os.path.join(p, "kit.json"), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, default=float)
    return name


def load_kit(data_dir, name):
    p = os.path.join(kits(data_dir), os.path.basename(name or "-"))
    d = _load(os.path.join(p, "kit.json"), {})
    if not d or not os.path.isfile(os.path.join(p, "voice.npy")):
        return None
    d["voice"] = os.path.join(p, "voice.npy")
    full = lambda x: x if (x := os.path.join(p, x)) and os.path.isfile(x) else ""       # полный путь join не меняет
    d["thumb"] = full(d["thumb"]) if d.get("thumb") else ""
    bg = d.get("bg") or []
    d["bg"] = [f for x in ([bg] if isinstance(bg, str) else bg) if (f := full(x))]        # в старых заготовках фон один
    return d


def put_away(path, root):
    """Неудачный ролик и файл с его текстами → папка «Неудачные». Возвращает новый путь или "", если ролика на месте нет."""
    if not path or not os.path.isfile(path):
        return ""
    d = os.path.join(root, "Неудачные", time.strftime("%Y-%m-%d"))
    os.makedirs(d, exist_ok=True)
    b, e = os.path.splitext(os.path.basename(path))
    n, k = b, 2
    while os.path.exists(os.path.join(d, n + e)):
        n, k = f"{b} ({k})", k + 1
    shutil.move(path, os.path.join(d, n + e))
    pub = os.path.splitext(path)[0] + " - Публикация.txt"
    if os.path.isfile(pub):
        shutil.move(pub, os.path.join(d, n + " - Публикация.txt"))
    return os.path.join(d, n + e)


def make_short(req, data_dir, out_root, keys, ai_model, speak=None):
    """req: channel, template ('' — по очереди), topic, keys, source, script (готовый JSON),
    again (bg | cover — переснять из kit, меняя только фон или превью), kit, note, old (прошлые реплики), replace (файл неудачного ролика), wish (что показать в ролике, своими словами: только для картинки). keys: api_key, eleven_key, pixabay_key, openai_key."""
    cfg, rng = get_config(data_dir), random.Random()
    ch = next((c for c in cfg["channels"] if c["name"] == req.get("channel")), None) or (cfg["channels"] or [None])[0]
    if not ch:
        raise RuntimeError("Добавь хотя бы один канал")
    hp = os.path.join(data_dir, "brshorts", "history.json")
    hist = _load(hp, [])
    mine = [h for h in hist if h.get("channel") == ch["name"]][:10]   # свежие — в начале
    used = lambda k: [h.get(k) for h in mine]
    used_bg = [x for h in mine for x in (h["bg"] if isinstance(h.get("bg"), list) else [h.get("bg")]) if x]
    topic, src = (req.get("topic") or "").strip(), writer.material(req.get("source"))
    tpl = req.get("template") or ""
    if tpl not in TEMPLATES:
        opts = [t for t in ch["templates"] if src or not TEMPLATES[t]["need_source"]]
        if not opts:
            raise RuntimeError(f"Каналу «{ch['name']}» нужна новость: вставь ссылку или текст статьи")
        tpl = _fresh(opts, used("template"), rng)
    thumb = (req.get("thumb") or "").strip()
    if thumb and not os.path.isfile(thumb):
        raise RuntimeError("Не нашёл картинку превью: " + thumb)
    t = TEMPLATES[tpl]
    again = req.get("again") or ""
    kit = load_kit(data_dir, req.get("kit")) if again else None
    wish = re.sub(r"\s+", " ", str(req.get("wish") or (kit or {}).get("wish") or "")).strip()[:600]
    if again and not kit:
        raise RuntimeError("Текст и озвучка этого ролика не сохранились. Переснять можно с новым текстом")
    if not topic and not src and tpl != "poker" and not req.get("script") and not kit:
        raise RuntimeError("Напиши тему ролика или вставь новость")
    voices = {"n": ch["voice"], "a": ch.get("voice2") or ch["voice"], "b": ch.get("voice3") or ch["voice"]}
    if not kit and not speak and not voices["n"]:
        raise RuntimeError(f"Укажи голос ElevenLabs для канала «{ch['name']}» (ниже, «Каналы»)")
    shot.probe()
    log(f"Шаблон «{t['name']}» · канал «{ch['name']}»", .03)
    sc = kit["sc"] if kit else req.get("script")
    if kit:
        try:
            sc.update(writer.scene(sc, again, req.get("note") or "", keys.get("api_key"), ai_model))
        except Exception as e:
            check_cancel()
            log(f"⚠ ИИ не описал новую картинку ({str(e)[:100]}), беру прежнее описание")
    elif sc:
        e = writer.check(tpl, sc)
        if e:
            raise RuntimeError("Готовый сценарий не подходит шаблону: " + e)
    else:
        log("Пишу сценарий…", .05)
        hand = poker.deal(rng) if tpl == "poker" else None
        sc = writer.write(tpl, topic, (req.get("keys") or "").strip(), ch["name"], src, keys.get("api_key"), ai_model, hand, [h.get("hook") or "" for h in mine], log, words_for(mine), writer.redo_note(req.get("old"), req.get("note") or "") if req.get("replace") is not None else "", "" if tpl == "poker" else (req.get("title") or "").strip()[:95], wish)
    if (req.get("title") or "").strip() and not kit:      # заголовок из утверждённого плана
        sc["title"] = req["title"].strip()[:95]
    nw = req.get("news")
    if nw and tpl == "urgente":     # рубрику по возрасту и надёжности новости ставит программа, а не ИИ
        if nw["kind"] == "rumor":
            sc["slots"]["tag"] = "RUMOR"
        elif nw["age_h"] >= 24 and "URGENTE" in str(sc["slots"]["tag"]).upper():
            sc["slots"]["tag"] = "ATUALIZAÇÃO"
    check_cancel()
    who, pause = t.get("who") or ["n"] * len(sc["lines"]), t.get("pause") or {}
    script = [{"text": re.sub(r"\s+", " ", x).strip(), "who": who[i], "pause": pause.get(i)} for i, x in enumerate(sc["lines"])]
    if kit:
        log("Текст и озвучка прежние", .2)
        audio, lines, raw = np.load(kit["voice"]).astype(np.float64), kit["lines"], kit["raw"]
    else:
        log("Озвучка…", .2)
        audio, lines = (speak or voice.speak)(script, voices, keys.get("eleven_key"), cfg.get("model") or "", log)
        raw = lines[-1]["b"]
        audio, lines = voice.squeeze(audio, lines, MAX_VOICE)
    check_cancel()
    work = os.path.join(out_root, "_work", "brshorts", time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(work, exist_ok=True)
    try:
        log("Ищу фон…", .35)
        if again == "cover" and kit["bg"]:
            bg_id, bg = kit.get("bg_id"), kit["bg"]
        elif req.get("bg"):
            bg_id, bg = "file", [req["bg"]] if isinstance(req["bg"], str) else list(req["bg"])
        else:
            got = find_bg(sc, t, topic, cfg, keys, ai_model, os.path.join(out_root, "_work", "brshorts", "footage"), work, used_bg, rng, wish)
            bg_id, bg = [i for i, _ in got], [p for _, p in got]
        if not bg:
            log("Фон не найден: добавь ключ Pixabay или OpenAI в ⚙ Настройках либо папку с видео. Пока делаю на тёмном фоне")
        look = {"badge": ch["name"], "accent": _fresh(ch["colors"], used("accent"), rng), "sub": _fresh(range(3), used("sub"), rng),
                "music": _fresh(range(len(sound.PRESETS)), used("music"), rng), "dim": _fresh(DIMS, used("dim"), rng)}
        look.update(kit["look"] if kit else req.get("look") or {})
        if again == "bg":
            if not bg:
                raise RuntimeError("Новый фон не нашёлся. Прежний ролик не тронут")
            thumb = thumb or kit["thumb"]
        note = ""
        if not thumb and keys.get("openai_key"):
            log("Рисую превью…", .37)
            try:
                scene = str(sc.get("cover_image") or "").strip() or f"{t['footage']}, tense mood, close-up"
                thumb = cover.draw(sc["cover"], scene, look["accent"], os.path.join(work, "gpt.jpg"), keys["openai_key"], keys.get("api_key") or "", ai_model)
            except Exception as e:
                check_cancel()
                if again == "cover":
                    raise RuntimeError(f"OpenAI не нарисовал превью: {str(e)[:200]}. Прежний ролик не тронут")
                note = str(e)[:200]
                log(f"⚠ Превью от OpenAI не вышло ({note}). Ставлю простое")
        root, dir_note = out_base(cfg["out_dir"], out_root)
        sub = (time.strftime("%Y-%m-%d"), safe_name(ch["name"], 40))
        out_dir = os.path.join(root, *sub)
        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError:
            dir_note, out_dir = f"Папка {root} недоступна", os.path.join(out_root, "YouTube", *sub)
            os.makedirs(out_dir, exist_ok=True)
        if dir_note:
            log(f"⚠ {dir_note}, сохраняю в {out_dir}")
        tmp = os.path.join(work, "out.mp4")
        dur = assemble(tpl, sc, audio, lines, look, bg, work, tmp, sound.pick_track(cfg["music"]), thumb)
        away, bad = "", req.get("replace")
        if bad:
            try:        # прежний ролик убираем, только когда новый готов
                away = put_away(bad, root)
            except OSError as e:
                away = "!"
                log(f"⚠ Прежний ролик не переместился в «Неудачные», он открыт в другой программе? {str(e)[:100]}")
        base = safe_name(sc.get("title") or topic or t["name"], 70) or tpl
        out, k = os.path.join(out_dir, base + ".mp4"), 2
        while os.path.exists(out):
            out, k = os.path.join(out_dir, f"{base} ({k}).mp4"), k + 1
        shutil.move(tmp, out)
        saved = ""
        try:
            saved = save_kit(data_dir, {"tpl": tpl, "sc": sc, "lines": lines, "raw": raw, "look": look, "bg_id": bg_id, "topic": topic, "source": src, "wish": wish, "news": req.get("news")}, audio, thumb, bg, work)
        except OSError as e:
            log(f"⚠ Заготовка для пересъёмки не сохранилась: {str(e)[:100]}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    pub = os.path.splitext(out)[0] + " - Публикация.txt"
    with open(pub, "w", encoding="utf-8") as f:
        f.write(f"Название:\n{sc.get('title') or topic} #shorts\n\nОписание:\n{sc.get('description') or ''}\n\n{sc.get('hashtags') or ''}\n\nТеги:\n{sc.get('tags') or req.get('keys') or ''}\n\n"
                f"Закреплённый комментарий ({sc.get('pin')}):\n{sc.get('pinned') or ''}\n")
    for h in hist:
        if away and away != "!" and h.get("file") == bad:
            h["file"] = away
    hist.insert(0, {"channel": ch["name"], "template": tpl, "bg": bg_id, "hook": sc["lines"][0], "topic": topic, "date": time.strftime("%Y-%m-%d %H:%M"), "file": out, "pace": round(writer.spoken(sc["lines"]) / raw, 3),
                    **{x: look.get(x) for x in ("accent", "sub", "music", "dim")}})
    _save(hp, hist[:400])
    log(f"✓ {os.path.basename(out)} · {dur:.0f} с", 1.0)
    return {"kit": saved, "away": away, "file": out, "dir": out_dir, "pub": pub, "cover_note": note, "dir_note": dir_note, "title": sc.get("title") or base, "duration": dur, "template": t["name"], "channel": ch["name"], "lines": sc["lines"]}
