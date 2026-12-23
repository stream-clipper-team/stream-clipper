"""Лица бойцов для залипалок и прогнозов (вместо кружков с инициалами).

Откуда берём фото:
  1) ESPN — официальное фото бойца из карточки UFC/ESPN (если в карточке есть номер бойца);
  2) Sherdog — фото профиля бойца (база MMA: KSW, Oktagon, FAME, UFC…);
  3) Википедия (en / pl / pt) — главное фото статьи о бойце.
Лицо находим детектором OpenCV и вырезаем квадрат; если лицо не нашлось — верх фото по центру (там обычно голова).
Всё кэшируется в data/fights/faces, так что каждое фото качается один раз. Не нашли — рисуем прежний кружок.
"""
import json
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import cv2
import numpy as np

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(os.path.dirname(APP_DIR), "data", "fights", "faces")
UA = {"User-Agent": "ContentFarm/1.0 (https://github.com/stream-clipper-team/stream-clipper) python-urllib"}
SIZE = 420
_lock = threading.Lock()
_mem = {}
_cascade = None
_FIGHT_WORDS = re.compile(r"mma|fighter|boxer|kickbox|martial|wrestler|ufc|ksw|zawodnik|bokser|sztuk walki|lutador|pugilista|"
                          r"freak|youtuber|influenc|celebryt|strongman|siłacz", re.I)


def slug(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60] or "x"


def _get(url, timeout=15):
    for i in range(3):                      # Википедия иногда просит подождать (429) — пробуем ещё раз
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or i == 2:
                raise
            time.sleep(1.5 * (i + 1))


def _decode(data):
    try:
        im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    except Exception:
        return None
    if im is None:
        return None
    if im.ndim == 2:
        im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    elif im.shape[2] == 4:                      # PNG с прозрачностью (ESPN) — кладём на тёмный фон
        a = im[..., 3:4].astype(np.float32) / 255
        im = (im[..., :3].astype(np.float32) * a + np.array([40, 34, 30], np.float32) * (1 - a)).astype(np.uint8)
    return im


def _detector():
    global _cascade
    if _cascade is None:
        _cascade = False
        try:
            src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "haarcascade_frontalface_default.xml")
            if not os.path.isfile(src):
                src = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
            try:
                from football.newsvid import ascii_path     # путь с русскими буквами OpenCV не открывает
                src = ascii_path(src)
            except Exception:
                pass
            c = cv2.CascadeClassifier(src)
            _cascade = c if not c.empty() else False
        except Exception:
            _cascade = False
    return _cascade or None


def crop_face(im):
    """Квадрат с лицом (голова + немного плеч)."""
    h, w = im.shape[:2]
    det = _detector()
    box = None
    if det is not None:
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        sc = 640 / max(h, w) if max(h, w) > 640 else 1.0
        gs = cv2.resize(g, (int(w * sc), int(h * sc))) if sc != 1.0 else g
        faces = det.detectMultiScale(gs, 1.1, 6, minSize=(int(40 * sc) or 20, int(40 * sc) or 20))
        # голова на фото бойца почти всегда в верхней части — ложные «лица» внизу (логотипы, перчатки) отбрасываем
        faces = [f for f in faces if (f[1] + f[3] / 2) < gs.shape[0] * 0.6 and f[2] >= gs.shape[1] * 0.06]
        if len(faces):
            x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3])
            box = (x / sc, y / sc, fw / sc, fh / sc)
    if box:
        x, y, fw, fh = box
        side = min(max(fw, fh) * 2.1, w, h)
        cx, cy = x + fw / 2, y + fh * 0.62
    elif h > w * 1.2:                            # лицо не нашли, фото вертикальное (профиль бойца) — голова вверху
        side = w * 0.72
        cx, cy = w / 2, side * 0.58
    else:                                        # лицо не нашли — верх по центру
        side = min(w, h)
        cx, cy = w / 2, side / 2 + (h - side) * 0.08
    x0 = int(min(max(0, cx - side / 2), w - side))
    y0 = int(min(max(0, cy - side / 2), h - side))
    sq = im[y0:y0 + int(side), x0:x0 + int(side)]
    if sq.size == 0:
        return None
    return cv2.resize(sq, (SIZE, SIZE), interpolation=cv2.INTER_AREA)


def _wiki_photo(name):
    sur = (name.split() or [""])[-1].lower()
    for lang in ("en", "pl", "pt"):
        q = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search", "gsrsearch": name,
                                    "gsrlimit": 4, "prop": "pageimages|description", "piprop": "thumbnail",
                                    "pithumbsize": 700, "redirects": 1})
        try:
            pages = (json.loads(_get(f"https://{lang}.wikipedia.org/w/api.php?{q}")).get("query") or {}).get("pages") or {}
        except Exception:
            continue
        for p in sorted(pages.values(), key=lambda p: p.get("index", 99)):
            t = (p.get("title") or "").lower()
            th = (p.get("thumbnail") or {}).get("source")
            if not th or sur not in unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode() + t:
                continue
            if p.get("description") and not _FIGHT_WORDS.search(p["description"]):
                continue
            try:
                im = _decode(_get(th))
            except Exception:
                im = None
            if im is not None and min(im.shape[:2]) >= 120:
                return im
    return None


_BUA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"}


def _sherdog_photo(name):
    """Sherdog — большая база бойцов MMA с фото профиля (есть почти у всех из KSW, Oktagon, FAME и т.д.)."""
    parts = slug(name).split("-")
    if not parts or not parts[-1]:
        return None
    want = set(parts)
    for q in (name, parts[-1]):
        try:
            html = urllib.request.urlopen(urllib.request.Request(
                "https://www.sherdog.com/stats/fightfinder?" + urllib.parse.urlencode({"SearchTxt": q}), headers=_BUA),
                timeout=15).read().decode("utf-8", "replace")
        except Exception:
            continue
        for href in dict.fromkeys(re.findall(r'href="(/fighter/[^"]+)"', html)):
            hs = set(slug(re.sub(r"-\d+$", "", href.rsplit("/", 1)[-1])).split("-"))
            if not want <= hs and not (parts[0] in hs and parts[-1] in hs):
                continue
            try:
                page = urllib.request.urlopen(urllib.request.Request("https://www.sherdog.com" + href, headers=_BUA),
                                              timeout=15).read().decode("utf-8", "replace")
            except Exception:
                return None
            m = re.search(r'itemprop="image"\s+src="([^"]+)"', page) or re.search(r'property="og:image"\s+content="([^"]+)"', page)
            if not m or "default" in m.group(1).lower():
                return None
            src = m.group(1)
            src = re.sub(r"/image_crop/\d+/\d+/", "/image_crop/400/600/", src)
            for u in ("https://www.sherdog.com" + src if src.startswith("/") else src,
                      "https://www.sherdog.com" + m.group(1) if m.group(1).startswith("/") else m.group(1)):
                try:
                    im = _decode(urllib.request.urlopen(urllib.request.Request(u, headers=_BUA), timeout=15).read())
                except Exception:
                    im = None
                if im is not None and min(im.shape[:2]) >= 120:
                    return im
            return None
    return None


def _espn_photo(fid):
    for u in (f"https://a.espncdn.com/i/headshots/mma/players/full/{fid}.png",
              f"https://a.espncdn.com/combiner/i?img=/i/headshots/mma/players/full/{fid}.png&w=600&h=436"):
        try:
            im = _decode(_get(u))
        except Exception:
            im = None
        if im is not None and min(im.shape[:2]) >= 120:
            return im
    return None


def _read(path):
    try:
        return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def get(fighter, log=None):
    """Квадратное фото-лицо бойца (BGR, SIZE×SIZE) или None."""
    name = (fighter or {}).get("name") or ""
    if not name or name == "?":
        return None
    key = slug(name)
    if key in _mem:
        return _mem[key]
    with _lock:
        os.makedirs(CACHE_DIR, exist_ok=True)
        jpg, miss = os.path.join(CACHE_DIR, key + ".jpg"), os.path.join(CACHE_DIR, key + ".miss2")
        face = _read(jpg) if os.path.isfile(jpg) else None
        if face is None and not (os.path.isfile(miss) and time.time() - os.path.getmtime(miss) < 5 * 86400):
            im = _espn_photo(fighter["espn_id"]) if fighter.get("espn_id") else None
            if im is None:
                try:
                    im = _sherdog_photo(name)
                except Exception:
                    im = None
            if im is None:
                im = _wiki_photo(name)
            face = crop_face(im) if im is not None else None
            try:
                if face is not None:
                    ok, buf = cv2.imencode(".jpg", face, [cv2.IMWRITE_JPEG_QUALITY, 92])
                    if ok:
                        buf.tofile(jpg)
                else:
                    open(miss, "w").close()
            except Exception:
                pass
            if log:
                log(f"Фото бойца {name}: {'есть' if face is not None else 'не нашлось — будет кружок'}")
        _mem[key] = face
        return face


def ring_photo(face, r):
    """Фото, вписанное в круг радиуса r (кэш по размеру)."""
    d = max(8, int(r * 2))
    k = (id(face), d)
    if k not in _mem:
        _mem[k] = cv2.resize(face, (d, d), interpolation=cv2.INTER_AREA)
        if len(_mem) > 400:
            for kk in [x for x in _mem if isinstance(x, tuple)][:200]:
                _mem.pop(kk, None)
    return _mem[k]
