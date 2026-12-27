"""Новостной ролик v2 — монтаж «как у топовых спортивных новостных каналов».

Что делает:
• Сценарий разбит на сцены (их пишет ИИ, без ключа — программа сама): каждая сцена — своя картинка и своя мысль.
• Визуал собирается отовсюду: все фото из статьи, фото из статей других сайтов про ту же новость, скриншот источника,
  стоковое видео по теме (Pexels / Pixabay, если есть ключ), инфографика — крупная цифра, цитата, список фактов, «VS».
• Смена кадра каждые 2–3 секунды (pattern interrupt), разные композиции (во весь экран / карточка / сплит),
  переходы (вспышка, наезд, «свайп», глитч), тряска на ударных моментах, ключевое слово сцены крупно сверху,
  субтитры по словам снизу, полоса прогресса, звук на каждую склейку.
• Первая сцена — хук: самое сильное фото с резким наездом и заголовком; последняя — вопрос в комментарии.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import random
import re
import shutil
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from . import zalip

W, H, FPS = 1080, 1920, 30
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"}
IMG_HEADERS = dict(UA, **{"Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.8"})


def imread_u(path, flags=None):
    """cv2.imread, который понимает русские буквы в пути (на Windows обычный imread их не открывает)."""
    try:
        data = np.fromfile(path, np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR if flags is None else flags) if data.size else None
    except Exception:
        return None


def ascii_path(path):
    """Путь без русских букв для cv2.VideoCapture: если нужно — копия файла во временной папке."""
    if not path or path.isascii():
        return path
    import sys
    import tempfile
    d = tempfile.gettempdir()
    if not d.isascii():
        d = os.path.join(os.path.splitdrive(os.path.abspath(sys.executable))[0] + os.sep, "cf_tmp")
    d = os.path.join(d, "contentfarm_clips")
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, hashlib.md5(path.encode("utf-8")).hexdigest()[:16] + os.path.splitext(path)[1])
    try:
        if not os.path.isfile(out) or os.path.getsize(out) != os.path.getsize(path):
            shutil.copyfile(path, out)
        return out
    except Exception:
        return path
VISUALS = ("photo", "stock", "headline", "number", "quote", "list", "versus")

# ---------------------------------------------------------------- сбор картинок
_BAD_IMG = re.compile(r"/x240/|/top/smart/|thumb|logo|icon|avatar|sprite|placeholder|banner|pixel|1x1|blank|author|favicon|emoji|ads?[/_.-]|"
                      r"advert|promo|badge|flag|button|share|social|whatsapp|facebook|twitter|instagram|/svg|\.svg|\.gif", re.I)


def image_urls(page_html, base, limit=10):
    """Все крупные картинки статьи: og/twitter image + <img> из тела (srcset → самая большая)."""
    out = []

    def add(u):
        u = html.unescape((u or "").strip())
        if not u or u.startswith("data:"):
            return
        u = urllib.parse.urljoin(base, u)
        if _BAD_IMG.search(u) or u in out:
            return
        out.append(u)
    for prop in ("og:image", "twitter:image", "og:image:url"):
        for m in re.finditer(r'<meta[^>]+(?:property|name)=["\']' + re.escape(prop) + r'["\'][^>]*content=["\']([^"\']+)', page_html, re.I):
            add(m.group(1))
    body = re.sub(r"<(script|style|noscript|nav|footer|header|aside)[^>]*>.*?</\1>", " ", page_html, flags=re.S | re.I)
    # только картинки самой статьи: на новостных сайтах всё остальное — превью ДРУГИХ новостей (чужие лица/клубы)
    art = re.search(r"<article\b.*?</article>", body, re.S | re.I)
    body = art.group(0) if art else ""
    for tag in re.findall(r"<img\b[^>]*>", body, re.I):
        ss = re.search(r'(?:data-srcset|srcset)=["\']([^"\']+)', tag, re.I)
        if ss:
            best = max((p.strip().split(" ") for p in ss.group(1).split(",") if p.strip()),
                       key=lambda p: int(re.sub(r"\D", "", p[1]) or 0) if len(p) > 1 else 0, default=None)
            if best:
                add(best[0])
                continue
        m = re.search(r'(?:data-src|data-lazy-src|data-original|src)=["\']([^"\']+)', tag, re.I)
        if m:
            w_ = re.search(r'width=["\']?(\d+)', tag)
            if w_ and int(w_.group(1)) < 300:
                continue
            add(m.group(1))
        if len(out) >= limit * 2:
            break
    return out[:limit * 2]


def _download_img(url, referer=None):
    try:
        req = urllib.request.Request(url, headers=dict(IMG_HEADERS, **({"Referer": referer} if referer else {})))
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(8_000_000)
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return None
        h, w = img.shape[:2]
        if min(h, w) < 360 or not (0.45 < w / h < 2.4):
            return None
        return img
    except Exception:
        return None


def _ahash(img):
    g = cv2.cvtColor(cv2.resize(img, (16, 16), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    return (g > g.mean()).flatten()


def gather_photos(item, art_html, related_htmls=(), limit=8, log=print):
    urls = image_urls(art_html or "", item.get("link") or "", limit)
    for page, link in related_htmls:
        urls += image_urls(page, link, 3)[:2]
    urls = list(dict.fromkeys(urls))[:limit * 2]
    if item.get("image") and item["image"] not in urls:
        urls.insert(0, item["image"])
    ref = item.get("link") or None
    with ThreadPoolExecutor(6) as ex:
        imgs = list(ex.map(lambda u: _download_img(u, ref), urls))
    out, hashes = [], []
    for im in imgs:
        if im is None:
            continue
        h = _ahash(im)
        if any(np.count_nonzero(h != x) < 30 for x in hashes):      # почти такая же картинка
            continue
        hashes.append(h)
        out.append(im)
        if len(out) >= limit:
            break
    log(f"Картинок для ролика: {len(out)} (ссылок {len(urls)})")
    print(f"Новость: фото из статьи {len(out)} из {len(urls)} ссылок")
    return out


# ---------------------------------------------------------------- стоковое видео
def _json_get(url, headers=None):
    req = urllib.request.Request(url, headers=dict({"User-Agent": "ContentFarm/1.0"}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))


def _search_videos(q, pk, xk):
    """Ссылки на клипы по запросу: [(id, url)] — сначала вертикальные."""
    out = []
    if pk:
        try:
            d = _json_get("https://api.pexels.com/videos/search?" + urllib.parse.urlencode({"query": q, "per_page": 10}),
                          {"Authorization": pk})
            for v in d.get("videos") or []:
                fs = [f for f in v.get("video_files") or [] if f.get("link") and (f.get("width") or 0) >= 540]
                fs.sort(key=lambda f: (-(f.get("height", 0) > f.get("width", 0)), abs((f.get("height") or 0) - 1280)))
                if fs and 3 <= (v.get("duration") or 0) <= 60:
                    out.append(("px%s" % v["id"], fs[0]["link"], (fs[0].get("height") or 0) > (fs[0].get("width") or 0)))
        except Exception:
            pass
    if xk and len(out) < 3:
        try:
            d = _json_get("https://pixabay.com/api/videos/?" + urllib.parse.urlencode({"key": xk, "q": q, "per_page": 12, "safesearch": "true"}))
            for h in d.get("hits") or []:
                vv = h.get("videos") or {}
                f = next((vv[k] for k in ("large", "medium", "small") if (vv.get(k) or {}).get("url")), {})
                if f.get("url") and 3 <= (h.get("duration") or 0) <= 60:
                    out.append(("pb%s" % h["id"], f["url"], (f.get("height") or 0) > (f.get("width") or 0)))
        except Exception:
            pass
    out.sort(key=lambda x: not x[2])
    return out


def _search_photos(q, pk, xk):
    """Ссылки на фото по запросу (сначала вертикальные)."""
    out = []
    if pk:
        try:
            d = _json_get("https://api.pexels.com/v1/search?" + urllib.parse.urlencode({"query": q, "per_page": 12, "orientation": "portrait"}),
                          {"Authorization": pk})
            out += [("px%s" % p["id"], (p.get("src") or {}).get("large2x") or (p.get("src") or {}).get("large")) for p in d.get("photos") or []]
        except Exception:
            pass
    if xk and len(out) < 4:
        for orient in ("vertical", "all"):
            try:
                d = _json_get("https://pixabay.com/api/?" + urllib.parse.urlencode(
                    {"key": xk, "q": q, "per_page": 12, "image_type": "photo", "orientation": orient, "safesearch": "true"}))
                out += [("pb%s" % h["id"], h.get("largeImageURL") or h.get("webformatURL")) for h in d.get("hits") or []]
            except Exception:
                pass
            if len(out) >= 4:
                break
    return [x for x in out if x[1]]


def _fetch(link, dst):
    if not os.path.isfile(dst):
        with urllib.request.urlopen(urllib.request.Request(link, headers={"User-Agent": "ContentFarm/1.0"}), timeout=90) as r, \
                open(dst + ".part", "wb") as f:
            shutil.copyfileobj(r, f)
        os.replace(dst + ".part", dst)
    return dst


def stock_for_scenes(scenes, settings, cache_dir, max_clips=8, max_photos=9, log=print, seed=0):
    """Стоковые видео и фото ПО СМЫСЛУ каждой сцены (запрос сцены от ИИ). Возвращает
    {номер сцены: {"clip": путь, "img": картинка}}. Без ключей Pexels/Pixabay — пусто."""
    pk = (settings.get("pexels_key") or "").strip()
    xk = (settings.get("pixabay_key") or "").strip()
    if not (pk or xk):
        return {}
    os.makedirs(cache_dir, exist_ok=True)
    rng = random.Random(seed)
    want = [(k, s["query"]) for k, s in enumerate(scenes) if k > 0 and s.get("query")]
    if not want:
        print("Сток: у сцен нет запросов —", len(scenes), "сцен")
    used_ids = set()
    out = {}

    def one(kq):
        k, q = kq
        res = {}
        try:
            if k > 0 and scenes[k]["visual"] not in ("number", "quote", "versus"):   # живое видео — почти в каждую сцену
                vids = [v for v in _search_videos(q, pk, xk)[:6]]
                rng.shuffle(vids)
                vids.sort(key=lambda x: not x[2])
                res["vids"] = vids
            ph = _search_photos(q, pk, xk)[:8]
            rng.shuffle(ph)
            res["photos"] = ph
        except Exception as e:
            log(f"Сток «{q}»: {e}")
            print(f"Сток «{q}»: {e}")
        return k, q, res
    with ThreadPoolExecutor(4) as ex:
        found = list(ex.map(one, want))
    n_clips = n_ph = 0
    for k, q, res in found:
        slot = {}
        for vid, link, _ in res.get("vids") or []:
            if n_clips >= max_clips or vid in used_ids:
                continue
            try:
                slot["clip"] = _fetch(link, os.path.join(cache_dir, vid + ".mp4"))
                used_ids.add(vid)
                n_clips += 1
                break
            except Exception:
                continue
        for pid, link in res.get("photos") or []:
            if n_ph >= max_photos or pid in used_ids:
                continue
            ext = ".jpg"
            try:
                im = imread_u(_fetch(link, os.path.join(cache_dir, pid + ext)))
            except Exception:
                im = None
            if im is not None and min(im.shape[:2]) >= 400:
                slot["img"] = im
                used_ids.add(pid)
                n_ph += 1
                break
        if slot:
            out[k] = slot
    log(f"Сток по сценам: видео {n_clips}, фото {n_ph}")
    print(f"Новость: сток видео {n_clips}, фото {n_ph}")
    return out


class Clip:
    """Чтение стокового клипа кадр за кадром, сразу под 1080×1920."""

    def __init__(self, path, seed=0, band=False):
        self.band = band
        self.cap = cv2.VideoCapture(ascii_path(path))
        n = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if n > 90:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, random.Random(seed).randint(0, max(0, n - 90)))
        self.last = None

    def frame(self):
        ok, f = self.cap.read()
        if not ok:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, f = self.cap.read()
        if ok:
            fh, fw = f.shape[:2]
            if self.band and fw > fh:                 # горизонтальный клип: полосой по центру на размытом фоне
                bg = cv2.resize(cv2.GaussianBlur(cover(f, W // 4, H // 4), (0, 0), 5), (W, H))
                bg = (bg * 0.55).astype(np.uint8)
                bh = int(W * fh / fw)
                fg = cv2.resize(f, (W, bh), interpolation=cv2.INTER_AREA if fw > W else cv2.INTER_LINEAR)
                y = (H - bh) // 2 - 60
                bg[y:y + bh] = fg
                cv2.rectangle(bg, (0, y - 6), (W, y), (255, 255, 255), -1)
                cv2.rectangle(bg, (0, y + bh), (W, y + bh + 6), (255, 255, 255), -1)
                self.last = bg
            else:
                self.last = cover(f, W, H)
        return self.last

    def close(self):
        self.cap.release()


# ---------------------------------------------------------------- картинка
def cover(img, w, h, z=1.0, fx=0.5, fy=0.5):
    ih, iw = img.shape[:2]
    s = max(w / iw, h / ih) * z
    nw, nh = int(iw * s + 1), int(ih * s + 1)
    r = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR if s > 1 else cv2.INTER_AREA)
    x0 = int((nw - w) * fx)
    y0 = int((nh - h) * fy)
    return r[y0:y0 + h, x0:x0 + w]


def grade(img):
    """Контраст + насыщенность + виньетка — фото выглядят «как в эфире»."""
    f = img.astype(np.float32)
    f = (f - 128) * 1.12 + 128 + 4
    hsv = cv2.cvtColor(np.clip(f, 0, 255).astype(np.uint8), cv2.COLOR_BGR2HSV).astype(np.float32)
    hsv[..., 1] *= 1.15
    out = cv2.cvtColor(np.clip(hsv, 0, 255).astype(np.uint8), cv2.COLOR_HSV2BGR)
    return zalip.vignette(out)


def ken(big, t01, mode):
    """Плавное движение камеры по заранее увеличенной картинке big (на 18% больше кадра)."""
    bh, bw = big.shape[:2]
    if mode == "in":
        z = 1.0 + 0.10 * t01
        fx = fy = 0.5
    elif mode == "out":
        z = 1.10 - 0.10 * t01
        fx = fy = 0.5
    elif mode == "left":
        z, fx, fy = 1.0, 0.85 - 0.7 * t01, 0.5
    else:
        z, fx, fy = 1.0, 0.15 + 0.7 * t01, 0.5
    cw, ch = W / z, H / z
    sx = (bw - cw) * fx
    sy = (bh - ch) * fy
    M = np.float32([[z, 0, -sx * z], [0, z, -sy * z]])
    return cv2.warpAffine(big, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def round_mask(w, h, r=30):
    m = np.zeros((h, w), np.uint8)
    cv2.rectangle(m, (r, 0), (w - r, h), 255, -1)
    cv2.rectangle(m, (0, r), (w, h - r), 255, -1)
    for cx, cy in ((r, r), (w - r, r), (r, h - r), (w - r, h - r)):
        cv2.circle(m, (cx, cy), r, 255, -1, cv2.LINE_AA)
    return m


def paste(dst, src, mask, x, y, shadow=True):
    h, w = src.shape[:2]
    if shadow:
        sh = np.zeros((H // 4, W // 4), np.uint8)
        cv2.rectangle(sh, ((x + 10) // 4, (y + 22) // 4), ((x + w + 10) // 4, (y + h + 22) // 4), 255, -1)
        sh = cv2.resize(cv2.GaussianBlur(sh, (0, 0), 6), (W, H))
        dst[:] = (dst * (1 - sh[..., None] / 255.0 * 0.55)).astype(np.uint8)
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    s = src[y0 - y:y1 - y, x0 - x:x1 - x]
    m = (mask[y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32) / 255)[..., None]
    d = dst[y0:y1, x0:x1]
    dst[y0:y1, x0:x1] = (s * m + d * (1 - m)).astype(np.uint8)


def blur_bg(img):
    b = cover(img, W // 4, H // 4)
    b = cv2.GaussianBlur(b, (0, 0), 6)
    b = cv2.resize(b, (W, H))
    return (b.astype(np.float32) * 0.45).astype(np.uint8)


def bottom_shade(img):
    """Тень снизу и сверху, чтобы субтитры и надписи читались на любом фото."""
    global _SHADE
    if _SHADE is None:
        y = np.linspace(0, 1, H, dtype=np.float32)
        a = np.clip((y - 0.55) / 0.45, 0, 1) ** 1.4 * 0.78 + np.clip((0.22 - y) / 0.22, 0, 1) * 0.45
        _SHADE = (1 - a)[:, None, None]
    return (img * _SHADE).astype(np.uint8)


_SHADE = None


# ---------------------------------------------------------------- сцены
Q_STOCK = {"fights": ["boxing gloves close up", "mma fighter training", "boxing ring lights", "punching bag training",
                          "fight crowd arena", "boxer shadow boxing", "press conference microphones"],
               "football": ["football stadium night", "soccer ball grass", "football fans stadium", "soccer training",
                            "soccer player kicking ball", "stadium crowd celebrating", "press conference microphones"]}


def auto_scenes(sc, has_shot, n_photos, sport="football"):
    """Сцены без ИИ: каждое предложение — сцена, визуал чередуется."""
    text = (sc.get("script") or "").strip()
    sents = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", text) if s.strip()]
    merged = []
    for s in sents:
        if merged and len(merged[-1].split()) < 6:
            merged[-1] += " " + s
        else:
            merged.append(s)
    while len(merged) > 9:
        i = min(range(len(merged) - 1), key=lambda k: len(merged[k].split()) + len(merged[k + 1].split()))
        merged[i:i + 2] = [merged[i] + " " + merged[i + 1]]
    scenes = []
    num = (sc.get("number") or {}).get("value") or ""
    q = (sc.get("quote") or "").strip()
    facts = sc.get("facts") or []
    cycle = ["photo", "stock", "photo"]
    for i, s in enumerate(merged):
        if i == 0:
            v = "photo"
        elif i == 1 and has_shot:
            v = "headline"
        elif i == len(merged) - 1:
            v = "photo"
        elif num and re.search(r"\d", s) and not any(x["visual"] == "number" for x in scenes):
            v = "number"
        elif q and not any(x["visual"] == "quote" for x in scenes) and i >= 2:
            v = "quote"
        elif facts and not any(x["visual"] == "list" for x in scenes) and i >= 3:
            v = "list"
        else:
            v = cycle[i % len(cycle)]
        scenes.append({"text": s, "visual": v, "caption": "", "items": facts[:3] if v == "list" else []})
    q_stock = Q_STOCK[sport]
    for k, s in enumerate(scenes):
        s["query"] = q_stock[k % len(q_stock)]
    return scenes


def clean_scenes(sc, has_shot, sport):
    """Проверка сцен от ИИ; если что-то не так — собираем сами."""
    raw = sc.get("scenes")
    ok = []
    if isinstance(raw, list):
        for s in raw:
            if not isinstance(s, dict) or not str(s.get("text") or "").strip():
                continue
            v = s.get("visual") if s.get("visual") in VISUALS else "photo"
            items = [str(x)[:64] for x in (s.get("items") or []) if str(x).strip()][:3]
            if v in ("list", "versus") and len(items) < 2:
                v = "photo"
            if v == "number" and not str(s.get("value") or "").strip():
                v = "photo"
            ok.append({"text": str(s["text"]).strip(), "visual": v, "caption": str(s.get("caption") or "").upper()[:28],
                       "query": str(s.get("query") or "")[:60], "value": str(s.get("value") or "")[:14],
                       "label": str(s.get("label") or "")[:34], "items": items, "by": str(s.get("by") or "")[:40]})
    if len(ok) >= 4:
        for k, s in enumerate(ok):
            if not s["query"]:
                s["query"] = Q_STOCK[sport][k % len(Q_STOCK[sport])]
        sc["script"] = " ".join(s["text"] for s in ok)
        sc["hook_line"] = ok[0]["text"]
        return ok
    return auto_scenes(sc, has_shot, 0, sport)


def scene_times(scenes, words, lead, total_voice):
    """Начало/конец каждой сцены по таймингу слов озвучки."""
    counts = [max(1, len(s["text"].split())) for s in scenes]
    n = len(words)
    tot = sum(counts)
    starts, acc = [], 0
    for c in counts:
        idx = min(n - 1, int(round(acc * n / tot))) if n else 0
        starts.append(0.0 if not starts else (words[idx]["start"] + lead if n else total_voice * acc / tot))
        acc += c
    ends = starts[1:] + [lead + total_voice]
    return list(zip(starts, ends))


# ---------------------------------------------------------------- переходы
def fx_transition(img, kind, e):
    """e: 0 → 1 за первые ~0.18 с после склейки."""
    if kind == "flash":
        return cv2.add(img, (int(110 * (1 - e)),) * 3 + (0,))
    if kind == "punch":
        s = 1.14 - 0.14 * e
        return cover(img, W, H, s)
    if kind == "whip":
        dx = int((1 - e) ** 2 * W * 0.28)
        k = max(1, int(60 * (1 - e)))
        out = cv2.blur(img, (k | 1, 1)) if k > 2 else img
        M = np.float32([[1, 0, dx], [0, 1, 0]])
        return cv2.warpAffine(out, M, (W, H), borderMode=cv2.BORDER_REFLECT)
    if kind == "glitch":
        d = int(18 * (1 - e))
        if d < 2:
            return img
        b, g, r = cv2.split(img)
        r = np.roll(r, d, axis=1)
        b = np.roll(b, -d, axis=1)
        out = cv2.merge([b, g, r])
        y = random.randint(0, H - 200)
        out[y:y + 60] = np.roll(out[y:y + 60], d * 3, axis=1)
        return out
    return img


def shake(img, amp):
    if amp < 0.5:
        return img
    dx, dy = random.uniform(-amp, amp), random.uniform(-amp, amp)
    M = np.float32([[1.02, 0, dx - W * 0.01], [0, 1.02, dy - H * 0.01]])
    return cv2.warpAffine(img, M, (W, H), borderMode=cv2.BORDER_REFLECT)


# ---------------------------------------------------------------- ролик
STYLES = [
    "Style: Tag,Montserrat Black,54,&H00FFFFFF,&H00FFFFFF,&H001E1ED8,&H001E1ED8,0,0,0,0,100,100,3,0,3,18,0,5,10,10,10,1",
    "Style: HookBig,Montserrat Black,112,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,9,6,5,60,60,10,1",
    "Style: Key,Montserrat Black,70,&H00101010,&H00FFFFFF,&H0000D7FF,&H0000D7FF,0,0,0,0,100,100,1,0,3,22,0,5,70,70,10,1",
    "Style: Pill,Montserrat ExtraBold,32,&H00FFFFFF,&H00FFFFFF,&H00141414,&H00141414,0,0,0,0,100,100,1,0,3,12,0,8,60,60,60,1",
    "Style: Num,Montserrat Black,190,&H0000D7FF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,10,7,5,40,40,10,1",
    "Style: Lab,Montserrat ExtraBold,54,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,6,3,5,80,80,10,1",
    "Style: Quote,Montserrat Black,70,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,6,3,5,90,90,10,1",
    "Style: QMark,Montserrat Black,280,&H0000D7FF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,10,10,10,1",
    "Style: Fact,Montserrat ExtraBold,48,&H00101010,&H00FFFFFF,&H0000D7FF,&H0000D7FF,0,0,0,0,100,100,0,0,3,20,0,5,90,90,10,1",
    "Style: VS,Montserrat Black,170,&H0000D7FF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,9,6,5,10,10,10,1",
    "Style: VName,Montserrat Black,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,7,4,5,20,20,10,1",
    "Style: Cap,Montserrat Black,74,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,9,4,2,60,60,300,1",
    "Style: HeadS,Montserrat Black,38,&H001E1ED8,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,1,0,1,0,0,7,110,110,10,1",
    "Style: HeadT,Montserrat ExtraBold,56,&H00141414,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,110,110,10,1",
    "Style: Ask,Montserrat Black,96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,9,5,5,70,70,10,1",
]


def render(item, sc, out_path, lang, tmp, photos, shot_img, stock, words, vclip, vdur, settings, karaoke, sfx,
           rng, progress):
    """stock: {номер сцены: {"clip": путь, "img": картинка}} — стоковые кадры по смыслу сцен."""
    prog = progress
    lead = 0.15
    tail = 1.4
    total = max(12.0, lead + vdur + tail)
    scenes = sc["scenes"]
    times = scene_times(scenes, words, lead, vdur)
    theme = rng.choice(zalip.THEMES)

    # ---------- ассеты: фото новости + стоковые фото сцен + стоковые клипы сцен ----------
    pool, kinds_ = [], []
    for p_ in photos:
        pool.append(grade(p_))
        kinds_.append("news")
    scene_img, scene_clip, clips = {}, {}, []
    for k, st in sorted((stock or {}).items()):
        if st.get("img") is not None:
            scene_img[k] = len(pool)
            pool.append(grade(st["img"]))
            kinds_.append("stock")
        if st.get("clip"):
            scene_clip[k] = len(clips)
            clips.append(st["clip"])
    if shot_img is not None:
        top = shot_img[: int(shot_img.shape[1] * 1.05)]
        cw = 960
        s_ = cw / top.shape[1]
        shot_card = cv2.resize(top, (cw, int(top.shape[0] * s_)), interpolation=cv2.INTER_AREA)[:1000]
        # скриншот сайта фоном не ставим — это шапка с логотипом, смотрится плохо
    else:
        shot_card = None
    if not pool:
        base = np.zeros((H, W, 3), np.uint8)
        base[:] = theme["bg1"]
        pool.append(base)
        kinds_.append("news")
    bigs = [cover(p_, int(W * 1.18), int(H * 1.18)) for p_ in pool]       # для плавного движения камеры
    blurs = [blur_bg(p_) for p_ in pool]
    cards = []
    for p_ in pool:
        c = cover(p_, 960, 760 if p_.shape[1] >= p_.shape[0] else 1100)
        cards.append((c, round_mask(c.shape[1], c.shape[0])))
    readers = {}
    news_ids = [i for i, k_ in enumerate(kinds_) if k_ == "news"]
    hook_i = news_ids[0] if news_ids else 0
    uses = {i: 0 for i in range(len(pool))}
    uses[hook_i] += 1
    cuse = {i: 0 for i in range(len(clips))}

    def pick_img(k, prev):
        """Картинка для кадра сцены k: своя стоковая → неиспользованное фото новости → наименее показанная."""
        order = []
        if k in scene_img:
            order.append(scene_img[k])
        order += sorted(range(len(pool)), key=lambda i: (uses[i] * 2 + (1 if kinds_[i] == "news" else 0), i))
        for i in order:
            if i != prev and (kinds_[i] != "news" or uses[i] < 3 or len(pool) == 1):
                uses[i] += 1
                return i
        uses[order[0]] += 1
        return order[0]

    # ---------- кадры по сценам: каждые ~1.9 с новая картинка, по смыслу сцены ----------
    shots = []          # (t0, t1, kind, asset_index, mode, scene_index)
    comp_cycle = ["full", "card", "full", "split", "full"]
    ci = 0
    prev = hook_i
    for k, (s, (a, b)) in enumerate(zip(scenes, times)):
        v = s["visual"]
        if k == 0:
            shots.append((a, b, "hook", hook_i, "out", k))
            continue
        if v in ("number", "quote", "list", "versus", "headline"):
            bg = scene_img[k] if k in scene_img else pick_img(k, prev)
            mode_ = rng.choice(["in", "left", "right"])
            if v != "headline" and k in scene_clip:           # живое видео фоном под цифрой/цитатой
                mode_ = ("clip", scene_clip[k])
                cuse[scene_clip[k]] += 1
            if v == "headline" and b - a > 3.6:
                # скриншот источника — максимум ~3 с, дальше сцена продолжается фото/футажами (не висим на статье)
                shots.append((a, a + 3.0, v, bg, mode_, k))
                prev = bg
                a = a + 3.0
            else:
                shots.append((a, b, v, bg, mode_, k))
                prev = bg
                continue
        n = max(1, int(round((b - a) / 1.9)))
        own_clip = scene_clip.get(k)
        for j in range(n):
            t0, t1 = a + (b - a) * j / n, a + (b - a) * (j + 1) / n
            if own_clip is not None and j == 0:
                shots.append((t0, t1, "stock", own_clip, rng.choice(["", "band"]), k))
                cuse[own_clip] += 1
                continue
            if clips and j > 0 and j % 2 == 1 and own_clip is None and v == "stock":
                c_ = min(cuse, key=cuse.get)
                cuse[c_] += 1
                shots.append((t0, t1, "stock", c_, rng.choice(["", "band"]), k))
                continue
            ai = pick_img(k, prev)
            comp = comp_cycle[ci % len(comp_cycle)] if len(pool) > 1 else rng.choice(["full", "card"])
            ci += 1
            shots.append((t0, t1, comp, ai, rng.choice(["in", "out", "left", "right"]), k))
            prev = ai
    cuts = [s_[0] for s_ in shots[1:]]
    trans = {c: rng.choice(["flash", "punch", "whip", "glitch", "punch", "whip"]) for c in cuts}
    end_t = max(times[-1][0], lead + vdur - 2.2)       # вопрос на экране — последние ~2 с голоса и хвост
    # фон финала — последняя КАРТИНКА (у стоковых кадров номер — это номер клипа, а не картинки)
    end_img = next((s_[3] for s_ in reversed(shots) if s_[2] != "stock" and s_[0] <= end_t and 0 <= s_[3] < len(pool)), hook_i)

    # ---------- надписи (ASS) ----------
    ts, es = zalip._ts, zalip._esc
    L = ["[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n",
         "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
         "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
         *STYLES, "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

    def ev(a_, b_, st, txt, layer=0):
        L.append(f"Dialogue: {layer},{ts(a_)},{ts(b_)},{st},,0,0,0,,{txt}")
    pop = "\\t(0,140,\\fscx120\\fscy120)\\t(140,320,\\fscx100\\fscy100)"
    h0, h1 = times[0]
    ev(0, h1, "Tag", f"{{\\pos(540,620){pop}}}{es(sc['tag'])}", 3)
    hook = sc.get("hook") or ""
    hs = 118 if len(hook) <= 18 else 100 if len(hook) <= 30 else 84
    ev(0.05, h1, "HookBig", f"{{\\pos(540,900)\\fs{hs}{pop}}}{es(hook)}", 3)
    src_w = {"pl": "Źródło", "ru": "Источник", "en": "Source"}.get(lang, "Fonte")
    ev(h1, total, "Pill", f"{{\\pos(540,175)\\fad(150,0)}}{es(sc['tag'])} · {src_w}: {es(item['source'])}", 2)
    shake_at = [0.0]
    for k, (s, (a, b)) in enumerate(zip(scenes, times)):
        if k == 0:
            continue
        v = s["visual"]
        if s.get("caption") and v in ("photo", "stock", "headline") and k < len(scenes) - 1:
            ky = 1420 if v == "headline" else 400
            ev(a + 0.05, min(b, a + 2.6), "Key", f"{{\\pos(540,{ky}){pop}}}{es(s['caption'])}", 3)
        if v == "headline" and shot_card is None:
            src_name = (item.get("source") or "").upper()
            ev(a + 0.1, b, "HeadS", f"{{\\pos(110,385)\\fad(150,0)}}{es(src_name)} · {es(time.strftime('%d.%m'))}", 4)
            ttl = item.get("title") or ""
            fs_ = 56 if len(ttl) < 70 else 48 if len(ttl) < 110 else 42
            ev(a + 0.15, b, "HeadT", f"{{\\pos(110,440)\\fad(150,0)\\fs{fs_}}}{es(ttl[:150])}", 4)
        if v == "number":
            val = s.get("value") or (sc.get("number") or {}).get("value") or ""
            m = re.search(r"\d[\d.,]*", val)
            if m and len(m.group(0)) <= 6:
                raw = m.group(0)
                try:
                    target = float(raw.replace(".", "").replace(",", ".")) if "," in raw or raw.count(".") > 1 else float(raw)
                except ValueError:
                    target = None
                if target:
                    for i in range(10):
                        vv = target * (i + 1) / 10
                        shown = (f"{vv:.0f}" if target >= 10 or float(target).is_integer() else f"{vv:.1f}")
                        ev(a + i * 0.05, a + (i + 1) * 0.05, "Num", f"{{\\pos(540,820)}}{es(val.replace(raw, shown))}", 3)
                    ev(a + 0.5, b, "Num", f"{{\\pos(540,820)\\t(0,120,\\fscx115\\fscy115)\\t(120,300,\\fscx100\\fscy100)}}{es(val)}", 3)
                    shake_at.append(a + 0.5)
                else:
                    ev(a, b, "Num", f"{{\\pos(540,820){pop}}}{es(val)}", 3)
            else:
                ev(a, b, "Num", f"{{\\pos(540,820)\\fs120{pop}}}{es(val)}", 3)
            lab = s.get("label") or (sc.get("number") or {}).get("label") or ""
            if lab:
                ev(a + 0.4, b, "Lab", f"{{\\pos(540,1010)\\fad(150,0)}}{es(lab.upper())}", 3)
        elif v == "quote":
            qt = (sc.get("quote") or s["text"]).strip()
            ev(a, b, "QMark", f"{{\\pos(190,560)\\fad(120,0)}}“", 3)
            ev(a + 0.1, b, "Quote", f"{{\\pos(540,800)\\fad(150,0)\\fs{70 if len(qt) < 70 else 58}}}{es(qt)}", 3)
            by = s.get("by") or sc.get("quote_by") or ""
            if by:
                ev(a + 0.4, b, "Lab", f"{{\\pos(540,1090)\\fad(150,0)}}— {es(by)}", 3)
        elif v == "list":
            n_ = len(s["items"])
            per = (b - a) / n_
            for j, it in enumerate(s["items"]):
                ev(a + j * per, b, "Fact", f"{{\\move(780,{560 + j * 170},540,{560 + j * 170},0,200)\\fad(80,0)}}{es(it)}", 3)
        elif v == "versus":
            n1, n2 = s["items"][:2]
            ev(a, b, "VName", f"{{\\pos(540,520)\\fad(120,0)}}{es(n1.upper())}", 3)
            ev(a + 0.15, b, "VS", f"{{\\pos(540,850){pop}}}VS", 4)
            ev(a + 0.3, b, "VName", f"{{\\pos(540,1180)\\fad(120,0)}}{es(n2.upper())}", 3)
            shake_at.append(a + 0.15)
    for a_, b_, txt in karaoke:
        ev(a_, b_, "Cap", txt, 1)
    question = (sc.get("question") or {"pl": "Co o tym myślisz?", "en": "What do you think?"}.get(lang, "O que você acha?")).upper()
    ev(end_t, total, "Ask", f"{{\\pos(540,800){pop}}}{es(question)}", 4)
    from . import tags as _TG
    pc = _TG.cta_for(lang)
    if pc:                                         # призыв перейти по ссылке в профиле канала + обязательные пометки
        ev(end_t + 0.3, total, "Tag", f"{{\\pos(540,1060)\\fad(150,0)\\fs62}}{es(pc['screen'])}", 4)
        if pc["sub"]:
            ev(end_t + 0.6, total, "Tag", f"{{\\pos(540,1170)\\fad(150,0)\\fs44}}{es(pc['sub'])}", 4)
        if pc['small']:
            ev(end_t + 0.3, total, "Tag", f"{{\\pos(540,1800)\\fad(150,0)\\fs30}}{es(pc['small'])}", 4)
    else:
        cta = {"pt": "COMENTA AÍ E SEGUE PRA MAIS", "pl": "SKOMENTUJ I OBSERWUJ", "en": "COMMENT & FOLLOW FOR MORE"}.get(lang, "")
        ev(end_t + 0.4, total, "Tag", f"{{\\pos(540,1060)\\fad(150,0)}}{es(cta)}", 4)
    zalip.copy_fonts(tmp)
    ass = "\n".join(L) + "\n"
    uq = settings.get("_uq") or {}
    if uq:                                  # копия для другого канала: свои цвета, размер и место текста
        ass = ass.replace("00D7FF", uq.get("accent", "00D7FF"))
        ass = ass.replace("Style: Cap,Montserrat Black,74,", f"Style: Cap,{uq.get('cap_font', 'Montserrat Black')},{uq.get('cap_fs', 74)},")
        ass = ass.replace(",60,60,300,1\n", f",60,60,{uq.get('cap_mv', 300)},1\n", 1)
        ass = ass.replace("{\\pos(540,900)\\fs", "{\\pos(540,%d)\\fs" % uq.get("hook_y", 900))
        ass = ass.replace("{\\pos(540,620)", "{\\pos(540,%d)" % (uq.get("hook_y", 900) - 280))
    with open(os.path.join(tmp, "over.ass"), "w", encoding="utf-8") as f:
        f.write(ass)

    # ---------- звук ----------
    SR = zalip.SR
    bed = zalip.synth_audio([], total, rng, [], total + 10, True) * 0.15
    mix = np.zeros(int((total + 1) * SR), np.float32)
    mix[:min(len(mix), len(bed))] += bed[:len(mix)]

    def put(t0, sig, g=1.0):
        i = int(t0 * SR)
        j = min(len(mix), i + len(sig))
        if i < j:
            mix[i:j] += sig[: j - i] * g
    whoosh, boom = sfx
    put(0.0, boom(SR), 0.9)
    for i_, c in enumerate(cuts):
        put(max(0, c - 0.1), whoosh(SR, seed=i_), 0.42 if trans[c] != "punch" else 0.3)
        if trans[c] == "punch":
            put(c, boom(SR, 0.35), 0.35)
    for t_ in shake_at[1:]:
        put(t_, boom(SR, 0.6), 0.5)
    put(end_t - 0.1, whoosh(SR, seed=99), 0.55)
    if vclip is not None:
        put(lead, vclip, 1.0)
    mix = mix[: int(total * SR)]
    mix = mix / (np.max(np.abs(mix)) or 1) * 0.92
    zalip.write_wav(os.path.join(tmp, "a.wav"), mix)

    # ---------- рендер ----------
    prog("Монтаж…", 0.45)
    p = zalip._ffmpeg_writer(out_path, tmp, FPS, "a.wav", W, H, settings.get("quality", "std"), settings.get("_vf", ""),
                             float((settings.get("_uq") or {}).get("speed", 1.0)))
    n = int(total * FPS)
    sh_i = 0
    try:
        for fi in range(n):
            t = fi / FPS
            while sh_i + 1 < len(shots) and t >= shots[sh_i + 1][0]:
                sh_i += 1
            t0, t1, kind, ai, mode, sk = shots[sh_i]
            lt = min(1.0, max(0.0, (t - t0) / max(0.05, t1 - t0)))
            if t >= end_t:                                 # финал: вопрос
                img = ken(bigs[end_img], min(1, lt * 0.5), "in")
                img = (img * 0.45).astype(np.uint8)
            elif kind == "hook":
                e = min(1.0, t / 0.35)
                z = 1.30 - 0.30 * (1 - (1 - e) ** 3)
                img = cover(pool[ai], W, H, z + 0.04 * lt)
                img = (img * 0.62).astype(np.uint8)
                img = shake(img, 14 * max(0.0, 1 - t / 0.5))
            elif kind == "stock":
                key = (ai, round(t0, 2))
                if key not in readers:
                    for k_ in list(readers):
                        readers.pop(k_).close()
                    readers[key] = Clip(clips[ai], seed=int(t0 * 10), band=(mode == "band"))
                fr = readers[key].frame()
                img = grade(fr) if fr is not None else ken(bigs[ai % len(bigs)], lt, "in")
            elif kind == "full":
                img = ken(bigs[ai], lt, mode)
            elif kind == "card":
                img = blurs[ai].copy()
                c, m = cards[ai]
                cz = cover(c, c.shape[1], c.shape[0], 1.0 + 0.06 * lt)
                paste(img, cz, m, (W - c.shape[1]) // 2, 300 + (1250 - c.shape[0]) // 2)
            elif kind == "split":
                a1, a2 = pool[ai], pool[(ai + 1) % len(pool)]
                img = np.vstack([cover(a1, W, H // 2, 1.0 + 0.06 * lt), cover(a2, W, H - H // 2, 1.06 - 0.06 * lt)])
                cv2.rectangle(img, (0, H // 2 - 4), (W, H // 2 + 4), theme["glow"], -1)
            elif kind == "headline" and shot_card is not None:
                img = blurs[ai].copy()
                cz = cover(shot_card, shot_card.shape[1], shot_card.shape[0], 1.0 + 0.10 * lt, 0.5, 0.0)
                paste(img, cz, round_mask(cz.shape[1], cz.shape[0]), (W - cz.shape[1]) // 2, 300)
                hy = 300
                bw_ = int(cz.shape[1] * min(1.0, lt * 2.5))
                ov = img.copy()
                cv2.rectangle(ov, ((W - cz.shape[1]) // 2, hy + 40), ((W - cz.shape[1]) // 2 + bw_, hy + 210), (0, 215, 255), -1)
                img = cv2.addWeighted(ov, 0.22, img, 0.78, 0)
            elif kind == "headline":                       # скриншота нет — карточка-«заголовок» в стиле сайта
                img = blurs[ai].copy()
                ov = img.copy()
                y0c = 330
                cv2.rectangle(ov, (60, y0c), (W - 60, y0c + 560), (250, 250, 250), -1)
                cv2.rectangle(ov, (60, y0c), (W - 60, y0c + 16), theme["glow"], -1)
                ph = cards[hook_i][0]
                pc = cover(ph, W - 160, 230, 1.0 + 0.05 * lt)
                ov[y0c + 300:y0c + 530, 80:W - 80] = pc
                img = ov
                if lt < 0.4:
                    img = cv2.addWeighted(img, 0.5 + lt * 1.25, blurs[ai], 0.5 - lt * 1.25, 0)
            else:                                          # инфографика: тёмный фон из видео или фото
                fr = None
                if isinstance(mode, tuple):
                    key = (mode[1], round(t0, 2))
                    if key not in readers:
                        for k_ in list(readers):
                            readers.pop(k_).close()
                        readers[key] = Clip(clips[mode[1]], seed=int(t0 * 10))
                    fr = readers[key].frame()
                img = grade(fr) if fr is not None else ken(bigs[ai], lt, mode if isinstance(mode, str) else "in")
                img = (img * 0.42).astype(np.uint8)
                if kind == "versus":
                    cv2.line(img, (0, 1000), (W, 700), theme["glow"], 6, cv2.LINE_AA)
            if kind not in ("number", "quote", "list", "versus") and t < end_t:
                img = bottom_shade(img)
            for c in cuts:                                 # переход на склейке
                if c <= t < c + 0.18:
                    img = fx_transition(img, trans[c], (t - c) / 0.18)
                    break
            for s_t in shake_at[1:]:
                if s_t <= t < s_t + 0.3:
                    img = shake(img, 12 * (1 - (t - s_t) / 0.3))
            cv2.rectangle(img, (0, 0), (int(W * t / total), 10), theme["glow"], -1)
            p.stdin.write(np.ascontiguousarray(img).tobytes())
            if fi % 30 == 0:
                prog(f"Рендер новости: {int(100 * fi / n)}%", 0.45 + 0.53 * fi / n)
        p.stdin.close()
        err = p.stderr.read()
        p.wait()
    except BrokenPipeError:
        err = p.stderr.read()
        p.wait()
    except BaseException:
        p.kill()
        p.wait()
        raise
    finally:
        for r in readers.values():
            r.close()
    if p.returncode != 0:
        raise RuntimeError("ffmpeg: " + err.decode("utf-8", "replace")[-400:])
    return total, len(shots)
