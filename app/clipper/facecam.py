"""Поиск вебкамеры стримера в кадре: находим лицо, затем рамку оверлея вокруг него.

Идея: берём кадры из разных мест стрима. Лицо ищем детектором OpenCV. Рамка камеры — это неподвижный
прямоугольник, поэтому её границы дают сильные перепады яркости, одинаковые во всех кадрах
(а игра под ними всё время меняется). Усредняем перепады по кадрам и ищем такие линии вокруг лица.
"""
import os

import numpy as np

from .utils import log, run_proc, ff_input

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASCADE = os.path.join(APP_DIR, "models", "haar_face.xml")
PROFILE = os.path.join(APP_DIR, "models", "haar_profile.xml")
AW = 1280  # ширина кадров для анализа
EDGE_IN = 0.6  # с какого расстояния от центра лица (в ширинах лица) искать рамку вебки


def top_height(w, h):
    """Высота верхней части (камера) в ролике 1080×1920 по пропорциям рамки камеры."""
    return int(round(min(960, max(560, 1080 * h / max(1, w))) / 2)) * 2


def game_window(amap, frac, cam_cols, cam_rows_frac, exclude=True, extra=()):
    """Куда поставить окно шириной frac (доля ширины кадра) по горизонтали.
    amap — карта активности; cam_cols — (лево, право) камеры в долях ширины.
    exclude=True — камеру в окно не брать (она уже показана сверху);
    exclude=False — камеру не резать пополам: либо целиком, либо совсем без неё.
    Возвращает (центр окна 0..1, доля камеры, попавшая в окно)."""
    prof = amap.sum(axis=0)
    n = len(prof)
    win = max(1, int(round(frac * n)))
    c = np.concatenate([[0.0], np.cumsum(prof)])
    total = c[-1] + 1e-6
    best = (None, -1e9, 0.0)
    for st in range(0, n - win + 1):
        a, b = st / n, (st + win) / n
        center = (a + b) / 2
        score = (c[st + win] - c[st]) / total - 0.10 * abs(center - 0.5)
        ov = 0.0
        if cam_cols:
            l, r = cam_cols
            ov = max(0.0, min(b, r) - max(a, l)) / max(1e-6, r - l)
            if exclude:
                score -= 2.0 * ov * cam_rows_frac
            elif 0.03 < ov < 0.97:
                score -= 1.2 * min(ov, 1 - ov)
        for (l2, r2, rows2) in extra:  # другие вебки (гость и т.п.)
            ov2 = max(0.0, min(b, r2) - max(a, l2)) / max(1e-6, r2 - l2)
            if exclude:
                score -= 2.0 * ov2 * rows2
            elif 0.03 < ov2 < 0.97:
                score -= 1.2 * min(ov2, 1 - ov2)
        if score > best[1]:
            best = (center, score, ov)
    return best[0] if best[0] is not None else 0.5, best[2]


def _grab_frames(media, t0, t1, src_w, src_h, n=6):
    ah = int(round(AW * src_h / src_w / 2)) * 2
    frames = []
    for k in range(n):
        t = t0 + (t1 - t0) * (0.05 + 0.9 * k / max(1, n - 1))
        try:
            raw = run_proc(["ffmpeg", "-v", "error", *ff_input(media["src"], t, media.get("headers"), 4),
                            "-frames:v", "1", "-vf", f"scale={AW}:{ah},format=gray", "-f", "rawvideo", "-"], timeout=60)
        except Exception:
            continue
        if len(raw) >= AW * ah:
            frames.append(np.frombuffer(raw[: AW * ah], dtype=np.uint8).reshape(ah, AW))
    return frames, ah


def _ascii_copy(path):
    """OpenCV на Windows не открывает файлы по пути с русскими буквами (папка «Гемблинг», «КОНТЕНТ ФЕРМА»)."""
    try:
        path.encode("ascii")
        return path
    except UnicodeEncodeError:
        pass
    import shutil
    import tempfile
    for base in (tempfile.gettempdir(), os.environ.get("PUBLIC") or "", "C:\\Users\\Public", os.environ.get("SystemDrive", "C:") + "\\"):
        if not base:
            continue
        try:
            base.encode("ascii")
        except UnicodeEncodeError:
            continue
        try:
            d = os.path.join(base, "contentfarm_models")
            os.makedirs(d, exist_ok=True)
            dst = os.path.join(d, os.path.basename(path))
            if not os.path.isfile(dst) or os.path.getsize(dst) != os.path.getsize(path):
                shutil.copy(path, dst)
            return dst
        except OSError:
            continue
    return path


_CASCADES = {}


def _cascade(path):
    import cv2
    if path not in _CASCADES:
        c = cv2.CascadeClassifier(_ascii_copy(path))
        if c.empty():  # запасной способ — прочитать файл самим и отдать OpenCV из памяти
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    fs = cv2.FileStorage(fh.read(), cv2.FILE_STORAGE_READ | cv2.FILE_STORAGE_MEMORY)
                c = cv2.CascadeClassifier()
                c.read(fs.getFirstTopLevelNode())
            except Exception:
                pass
        _CASCADES[path] = c
    return _CASCADES[path]


def _faces(frames):
    import cv2
    if not os.path.isfile(CASCADE):
        return []
    dets = [_cascade(CASCADE)]
    if os.path.isfile(PROFILE):
        d2 = _cascade(PROFILE)
        if not d2.empty():
            dets.append(d2)
    if dets[0].empty():
        raise RuntimeError("не загрузился детектор лиц")
    out = []
    for i, f in enumerate(frames):
        eq = cv2.equalizeHist(f)
        W = eq.shape[1]
        for d in dets:
            for img, flip in ((eq, False), (cv2.flip(eq, 1), True)):
                if flip and d is dets[0]:
                    continue  # фронтальный детектор симметричен
                found = d.detectMultiScale(img, scaleFactor=1.1, minNeighbors=6, minSize=(30, 30), maxSize=(320, 320))
                for (x, y, w, h) in found:
                    cx = (W - (x + w / 2)) if flip else x + w / 2
                    out.append((i, cx, y + h / 2, w))
    return out


def _cluster(faces, tol):
    """Самая частая позиция лица по кадрам (камера стоит на месте)."""
    best = None
    for _, cx, cy, w in faces:
        near = [f for f in faces if abs(f[1] - cx) < tol and abs(f[2] - cy) < tol]
        frames_hit = len({f[0] for f in near})
        if best is None or frames_hit > best[0]:
            best = (frames_hit, near)
    if not best:
        return None
    near = best[1]
    return best[0], float(np.median([f[1] for f in near])), float(np.median([f[2] for f in near])), float(np.median([f[3] for f in near]))


def _liveness(frames, cx, cy, fw):
    """Насколько лицо «живое»: меняется ли картинка в его квадрате от кадра к кадру.
    У настоящей вебки человек двигается; лицо на баннере/фото в оформлении стрима стоит неподвижно."""
    h, w = frames[0].shape[:2]
    x0, x1 = int(max(0, cx - fw * 0.5)), int(min(w, cx + fw * 0.5))
    y0, y1 = int(max(0, cy - fw * 0.5)), int(min(h, cy + fw * 0.6))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return 0.0
    st = np.stack([f[y0:y1, x0:x1].astype(np.float32) for f in frames])
    return float(st.std(axis=0).mean())


def _pick_live(frames, faces):
    """Из всех устойчивых лиц берём живое (вебку), а не лицо с неподвижной картинки."""
    tol = AW * 0.04
    rest, cands = list(faces), []
    while rest:
        hit, x, y, w = _cluster(rest, tol=tol)
        rest = [f for f in rest if not (abs(f[1] - x) < tol * 1.5 and abs(f[2] - y) < tol * 1.5)]
        if hit >= 2:
            cands.append((hit, x, y, w, _liveness(frames, x, y, w)))
    if not cands:
        return _cluster(faces, tol=tol)
    live = [c for c in cands if c[4] >= 3.0]
    pool = live or cands
    best = max(pool, key=lambda c: (c[0], c[4]))  # чаще всех в кадрах, при равенстве — живее
    return best[0], best[1], best[2], best[3]


def _edge(profile, start, stop, step):
    """Ищем самую сильную устойчивую линию в диапазоне [start, stop) — граница рамки."""
    idx = list(range(int(start), int(stop), step))
    idx = [i for i in idx if 0 <= i < len(profile)]
    if not idx:
        return None
    vals = profile[idx]
    base = np.median(profile) + 1e-6
    top = float(vals.max())
    if top <= base * 3.0:
        return None
    # ближайшая к лицу сильная линия (рамка вебки), а не самая сильная вообще (её часто даёт интерфейс игры рядом)
    thr = max(base * 3.0, top * 0.45)
    for j, v in enumerate(vals):
        if v >= thr and (j + 1 >= len(vals) or v >= vals[j + 1]):
            return idx[j]
    return idx[int(np.argmax(vals))]


def _runs(mask, gap):
    """Сплошные участки True (разрывы короче gap склеиваем) → [(начало, конец)]."""
    runs, st, last = [], None, None
    for i, v in enumerate(mask):
        if v:
            if st is None:
                st = i
            elif i - last > gap:
                runs.append((st, last + 1))
                st = i
            last = i
    if st is not None:
        runs.append((st, last + 1))
    return runs


def game_box_from_frames(frames, ah, src_w, src_h, holes=()):
    """Стример показывает вертикальную игру (телефон, вертикальное окно) посреди кадра 16:9:
    ищем узкую полосу, где картинка меняется, при том что по бокам всё стоит. → (x, y, w, h) в пикселях или None.
    holes — прямоугольники (l, t, r, b) в координатах кадра анализа, которые не считаем (вебки)."""
    if len(frames) < 3:
        return None
    st = np.stack([f.astype(np.float32) for f in frames])
    motion = np.abs(np.diff(st, axis=0)).mean(axis=0)
    for (l, t, r, b) in holes:
        motion[int(max(0, t)):int(b), int(max(0, l)):int(r)] = 0
    W = motion.shape[1]
    moving = (motion > 6).astype(np.float32)        # пиксель «живой», если заметно менялся между кадрами
    prof = moving.mean(axis=0)                       # доля живых пикселей по высоте: у игры почти вся колонка
    k = max(3, W // 100)
    prof = np.convolve(prof, np.ones(k) / k, mode="same")
    top = float(np.percentile(prof, 97))
    if top < 0.35:
        return None  # нет полосы, которая живёт на всю высоту
    runs = _runs(prof > max(0.06, top * 0.2), gap=int(W * 0.02))
    if not runs:
        return None
    a, b = max(runs, key=lambda r: prof[r[0]:r[1]].sum())
    a, b = a + k // 2, b - k // 2  # сглаживание расширило края
    frac = (b - a) / W
    if not (0.15 <= frac <= 0.58):
        return None  # это не вертикальная игра, а обычный широкий кадр
    inside = float(prof[a:b].mean())
    outside = float(np.concatenate([prof[:a], prof[b:]]).mean()) if (a > 0 or b < W) else 0.0
    if outside > inside * 0.3:
        return None  # по бокам тоже всё движется (размытая копия игры и т.п.) — оставляем как есть
    rows = moving[:, a:b].mean(axis=1)
    rows = np.convolve(rows, np.ones(k) / k, mode="same")
    rr = _runs(rows > float(np.percentile(rows, 97)) * 0.2, gap=int(ah * 0.04))
    t0, t1 = (max(rr, key=lambda r: r[1] - r[0]) if rr else (0, ah))
    if (t1 - t0) < ah * 0.5:
        t0, t1 = 0, ah
    pad = 0
    a, b = max(0, a - pad), min(W, b + pad)
    s = src_w / W
    if (b - a) / max(1, (t1 - t0)) > 0.72:
        return None  # не вертикальная игра (обычный слот по центру) — берём кадр целиком, по центру
    return (float(a * s), float(t0 * s), float((b - a) * s), float((t1 - t0) * s))


def detect_game_box(media, t0, t1, src_w, src_h):
    """Без камеры: только поиск вертикальной игры посреди кадра."""
    frames, ah = _grab_frames(media, t0, t1, src_w, src_h)
    box = game_box_from_frames(frames, ah, src_w, src_h)
    if box:
        log(f"Нашла вертикальную игру посреди кадра — беру её крупно ({int(box[2])}×{int(box[3])})")
    return box


def _center_avoiding(frac, cams, center=0.5):
    """Центр окна игры шириной frac (доля кадра): по центру кадра, но так, чтобы не задеть вебки."""
    half = frac / 2
    cx = min(max(center, half), 1 - half)
    for _ in range(3):
        hit = [(l, r) for (l, r) in cams if min(cx + half, r) - max(cx - half, l) > 0.002]
        if not hit:
            break
        l, r = hit[0]
        if (l + r) / 2 < cx:      # вебка слева — сдвигаем игру вправо
            cx = r + 0.004 + half
        else:                      # справа — влево
            cx = l - 0.004 - half
        cx = min(max(cx, half), 1 - half)
    return cx


def detect_facecam(media, t0, t1, src_w, src_h, quiet=False):
    """Ищет камеру в отрезке [t0, t1] (у стримеров камера может переезжать по ходу стрима).
    Возвращает {"rect": (x, y, w, h) в пикселях исходника, "game_cx": 0..1} или None."""
    try:
        import cv2
        if not hasattr(cv2, "CascadeClassifier"):
            raise ImportError("в этой версии OpenCV нет детектора лиц")
    except Exception as e:
        log(f"Поиск камеры недоступен ({e}) — делаю обычный вертикальный формат")
        return None
    frames, ah = _grab_frames(media, t0, t1, src_w, src_h)
    if len(frames) < 3:
        return None
    faces = _faces(frames)
    if not faces:
        return None
    hit, cx, cy, fw = _pick_live(frames, faces)
    if hit < 2:
        return None
    # другие устойчивые лица у краёв кадра — тоже вебки (например, гость стрима)
    others = []
    rest = [f for f in faces if not (abs(f[1] - cx) < AW * 0.06 and abs(f[2] - cy) < AW * 0.06)]
    while rest:
        h2, x2, y2, w2 = _cluster(rest, tol=AW * 0.04)
        rest = [f for f in rest if not (abs(f[1] - x2) < AW * 0.06 and abs(f[2] - y2) < AW * 0.06)]
        if h2 >= max(2, len(frames) // 2) and (x2 < AW * 0.35 or x2 > AW * 0.65):
            others.append((max(0, x2 - w2 * 1.8), max(0, y2 - w2 * 1.4), min(AW, x2 + w2 * 1.8), min(ah, y2 + w2 * 1.7)))

    # неподвижные границы: средний перепад яркости по всем кадрам
    st = np.stack([f.astype(np.float32) for f in frames])
    gx = np.abs(np.diff(st, axis=2)).mean(axis=0)  # вертикальные линии
    gy = np.abs(np.diff(st, axis=1)).mean(axis=0)  # горизонтальные
    # и насколько они постоянны (у игры перепады «плавают»)
    gx = gx / (np.abs(np.diff(st, axis=2)).std(axis=0) + 4)
    gy = gy / (np.abs(np.diff(st, axis=1)).std(axis=0) + 4)
    r0, r1 = int(max(0, cy - fw * 1.2)), int(min(ah, cy + fw * 1.6))
    c0, c1 = int(max(0, cx - fw * 2.2)), int(min(AW, cx + fw * 2.2))
    colp = gx[r0:r1].mean(axis=0)
    rowp = gy[:, c0:c1].mean(axis=1)
    # рамка вебки бывает вплотную к лицу (маленькие вебки в углу) — ищем начиная почти от края лица
    left = _edge(colp, cx - fw * EDGE_IN, cx - fw * 4.0, -1)
    right = _edge(colp, cx + fw * EDGE_IN, cx + fw * 4.0, 1)
    top = _edge(rowp, cy - fw * EDGE_IN, cy - fw * 3.0, -1)
    bottom = _edge(rowp, cy + fw * 0.8, cy + fw * 3.5, 1)

    # чего не нашли — достраиваем вокруг лица
    L = left + 1 if left is not None else cx - fw * 1.9
    R = right + 1 if right is not None else cx + fw * 1.9
    T = top + 1 if top is not None else cy - fw * 1.3
    B = bottom + 1 if bottom is not None else cy + fw * 1.5
    L, R, T, B = max(0, L), min(AW, R), max(0, T), min(ah, B)
    w, h = R - L, B - T
    # не даём камере стать слишком узкой/высокой — максимум квадрат
    if h > w * 1.05:
        extra = h - w * 1.05
        T, B = T + extra / 2, B - extra / 2
        h = B - T
    if (w * h) / (AW * ah) > 0.3:
        return None  # камера на пол-экрана (режим общения) — разделять нечего
    s = src_w / AW
    rect = (L * s, T * s, w * s, h * s)

    # игровая часть снизу: рамку ставим на действие и подальше от камеры (она уже сверху)
    st_f = np.stack([f.astype(np.float32) for f in frames])
    motion = np.abs(np.diff(st_f, axis=0)).mean(axis=0)
    gy2, gx2 = np.gradient(st_f.mean(axis=0))
    detail = np.sqrt(gx2 ** 2 + gy2 ** 2)
    amap = motion / (motion.max() + 1e-6) + 0.3 * detail / (detail.max() + 1e-6)
    amap[int(T):int(B), int(L):int(R)] = 0  # содержимое камеры не считаем
    for (l2, t2, r2, b2) in others:
        amap[int(t2):int(b2), int(l2):int(r2)] = 0
    extra = [(l2 / AW, r2 / AW, (b2 - t2) / ah) for (l2, t2, r2, b2) in others]

    def overlaps(win):
        hits = 0.0
        for (l2, r2, _) in [(L / AW, R / AW, 0)] + extra:
            hits += max(0.0, min(win[1], r2) - max(win[0], l2))
        return hits

    # если игровая рамка задевает вебку — пробуем уменьшить верх, чтобы рамка встала между вебками
    natural = top_height(rect[2], rect[3])
    cam_cols = [(L / AW, R / AW)]

    def clash(cx, fr):
        return any(min(cx + fr / 2, r) - max(cx - fr / 2, l) > 0.002 for (l, r) in cam_cols)
    # 1) игра ровно по центру: если вебка влезает в кадр игры — чуть уменьшаем верхнюю часть (окно игры уже),
    #    пока вебка не уйдёт из кадра. 2) не помогло — сдвигаем игру ровно настолько, чтобы вебку не задеть.
    top_h, game_cx = natural, None
    for th in range(natural, 719, -20):
        fr = min(1.0, (1080 / (1920 - th)) / (src_w / src_h))
        if not clash(0.5, fr):
            top_h, game_cx = th, 0.5
            break
    frac = min(1.0, (1080 / (1920 - top_h)) / (src_w / src_h))
    if game_cx is None:
        game_cx = _center_avoiding(frac, cam_cols)
    masks = []
    found = sum(v is not None for v in (left, right, top, bottom))
    gbox = game_box_from_frames(frames, ah, src_w, src_h, holes=[(L, T, R, B)] + list(others))
    if gbox:
        log(f"Игра вертикальная посреди кадра — беру её по центру ({int(gbox[2])}×{int(gbox[3])})")
    cams = [tuple(float(v) for v in rect)] + [(l2 * s, t2 * s, (r2 - l2) * s, (b2 - t2) * s) for (l2, t2, r2, b2) in others]
    return {"rect": tuple(float(v) for v in rect), "game_cx": float(game_cx), "top_h": int(top_h), "cams": cams,
            "masks": [tuple(float(v) for v in m) for m in masks], "game_box": gbox,
            "by": "frame" if found >= 2 else "face"}
