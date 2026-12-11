"""Сплит-экран: 2 или 3 видео (или картинки) друг над другом в одном вертикальном ролике 1080×1920.

Режим «авто»:
  • высота частей подбирается по форме каждого видео, чтобы обрезать как можно меньше;
  • рамка кадрирования ставится туда, где движение и детали (персонаж, лицо, действие), а не строго по центру.
"""
import json
import os
import random
import shutil
import tempfile

import numpy as np

from .cutter import _pick_encoder, _venc, _encoder
from .utils import log, run, run_proc, ff_input, probe_duration, is_remote
from .meta import meta_args

W, H = 1080, 1920
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")


def _even(x):
    return max(2, int(round(x / 2)) * 2)


def is_image(path):
    return isinstance(path, str) and path.lower().endswith(IMAGE_EXT)


class SourceCache:
    """Прямые ссылки на исходное видео, чтобы не открывать одну ссылку много раз."""

    def __init__(self):
        self._remote = {}

    def media(self, source):
        if not is_remote(source):
            return {"src": source, "headers": None, "audio_src": None, "audio_headers": None,
                    "width": None, "height": None}
        if source not in self._remote:
            from .downloader import resolve_remote
            log("Открываю исходное видео по ссылке…")
            self._remote[source] = resolve_remote(source)
        info = self._remote[source]
        v, a = info["video"], info["audio"]
        return {"src": v["url"], "headers": v["headers"],
                "audio_src": a["url"] if a else None, "audio_headers": a["headers"] if a else None,
                "width": v.get("width"), "height": v.get("height")}


def probe_dims(path):
    try:
        out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                   "stream=width,height:stream_side_data=rotation", "-of", "json", path],
                  capture_output=True).stdout.decode("utf-8", "replace")
        st = json.loads(out)["streams"][0]
        w, h = int(st["width"]), int(st["height"])
        rot = 0
        for sd in st.get("side_data_list", []) or []:
            rot = abs(int(sd.get("rotation", 0) or 0))
        return (h, w) if rot in (90, 270) else (w, h)
    except Exception:
        return 1920, 1080


def _prepare_slot(slot, dur, cache):
    """Готовит часть: входы ffmpeg, размеры исходника и вход для анализа кадра."""
    kind = slot["type"]
    if kind == "clip":
        clip = slot["clip"]
        source = clip.get("source")
        if source and (is_remote(source) or os.path.isfile(source)):
            md = cache.media(source)
            start = float(clip["start"])
            vin = ff_input(md["src"], start, md["headers"], dur)
            args = [vin]
            if md["audio_src"]:
                args.append(ff_input(md["audio_src"], start, md["audio_headers"], dur))
            if md["width"] and md["height"]:
                w, h = md["width"], md["height"]
            elif not is_remote(md["src"]):
                w, h = probe_dims(md["src"])
            else:
                w, h = 1920, 1080
            def cam(md=md, start=start, w=w, h=h):
                from .facecam import detect_facecam
                return detect_facecam(md, start, start + dur, w, h)
            return {"inputs": args, "sep_audio": bool(md["audio_src"]), "dims": (w, h),
                    "probe": lambda: ff_input(md["src"], start, md["headers"], dur), "image": False, "cam": cam}
        # старые нарезки без ссылки на исходник — берём сам клип
        f = clip["file"]
        return {"inputs": [ff_input(f, 0.0)], "sep_audio": False, "dims": probe_dims(f),
                "probe": lambda: ff_input(f, 0.0), "image": False}

    path = slot["path"]
    if not os.path.isfile(path):
        raise RuntimeError(f"Файл не найден: {path}")
    dims = probe_dims(path)
    if is_image(path):
        args = ["-loop", "1", "-framerate", "30", "-i", path]
        return {"inputs": [args], "sep_audio": False, "dims": dims, "probe": None, "image": True}
    try:
        total = probe_duration(path)
    except Exception:
        total = 0
    if slot.get("random") and total > dur + 2:
        off = random.uniform(0, total - dur - 1)
        vin = ff_input(path, off)
    elif total and total < dur + 0.5:  # короткое видео — зацикливаем
        off = 0.0
        vin = ["-stream_loop", "-1", "-i", path]
    else:
        off = float(slot.get("offset") or 0)
        vin = ff_input(path, off)
    return {"inputs": [vin], "sep_audio": False, "dims": dims,
            "probe": lambda: ff_input(path, off), "image": False}


# ---------------------------------------------------------------- умное кадрирование
def activity_map(input_args, src_w, src_h, dur):
    """Карта «где что происходит»: движение между кадрами + детали. Маленькое разрешение, 2 кадра/с."""
    aw = 160
    ah = _even(aw * src_h / max(1, src_w))
    try:
        raw = run_proc(["ffmpeg", "-v", "error", *input_args, "-t", f"{min(dur, 40):.2f}",
                        "-vf", f"fps=2,scale={aw}:{ah},format=gray", "-f", "rawvideo", "-"],
                       timeout=max(120.0, dur * 4))
    except Exception as e:
        log(f"Не удалось проанализировать кадр ({str(e)[:80]}) — ставлю по центру")
        return None
    frames = np.frombuffer(raw, dtype=np.uint8)
    n = frames.size // (aw * ah)
    if n < 1:
        return None
    f = frames[: n * aw * ah].reshape(n, ah, aw).astype(np.float32)
    gy, gx = np.gradient(f, axis=(1, 2))
    detail = np.sqrt(gx ** 2 + gy ** 2).mean(axis=0)
    if n >= 2:
        motion = np.abs(np.diff(f, axis=0)).mean(axis=0)
        # статичные надписи/оверлеи почти не двигаются — главное движение
        a = motion / (motion.max() + 1e-6) + 0.35 * detail / (detail.max() + 1e-6)
    else:
        a = detail / (detail.max() + 1e-6)
    return a


def best_window(profile, frac):
    """Где поставить окно шириной frac (0..1), чтобы внутрь попало больше всего «активности»."""
    n = len(profile)
    if frac >= 0.999 or n < 4:
        return 0.5
    win = max(1, int(round(frac * n)))
    c = np.concatenate([[0.0], np.cumsum(profile)])
    sums = c[win:] - c[:-win]
    total = c[-1] + 1e-6
    starts = np.arange(len(sums))
    centers = (starts + win / 2) / n
    score = sums / total - 0.12 * np.abs(centers - 0.5)  # лёгкая тяга к центру, чтобы не прыгать в угол без причины
    return float(centers[int(np.argmax(score))])


def auto_heights(dims_list):
    """Высоты частей по форме видео: каждое растягиваем на ширину 1080 и подгоняем общую высоту до 1920."""
    nat = [W * h / max(1, w) for (w, h) in dims_list]
    k = H / sum(nat)
    hs = [max(H * 0.18, x * k) for x in nat]
    s = sum(hs)
    hs = [_even(x * H / s) for x in hs]
    hs[-1] = H - sum(hs[:-1])
    return hs


def manual_heights(layout, ratio):
    if layout == 3:
        return [640, 640, 640]
    top = _even(H * min(0.8, max(0.2, ratio)))
    return [top, H - top]


def _slot_filter(i, vin, w, h, mode, src_dims, center):
    if mode == "fit":
        sw, sh = _even(w / 4), _even(h / 4)
        return (f"[{vin}:v]fps=30,split=2[a{i}][b{i}];"
                f"[a{i}]scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},boxblur=6:1,"
                f"scale={w}:{h},setsar=1[bg{i}];"
                f"[b{i}]scale={w}:{h}:force_original_aspect_ratio=decrease,setsar=1[fg{i}];"
                f"[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2[s{i}]")
    sw0, sh0 = src_dims
    s = max(w / sw0, h / sh0)
    scw, sch = max(w, _even(sw0 * s)), max(h, _even(sh0 * s))
    cx, cy = center
    x = int(min(max(0, cx * scw - w / 2), scw - w))
    y = int(min(max(0, cy * sch - h / 2), sch - h))
    return f"[{vin}:v]fps=30,scale={scw}:{sch},crop={w}:{h}:{x}:{y},setsar=1[s{i}]"


def compose(slots, out_path, duration, layout=2, ratio=None, audio_slot=0, srt_path=None, cache=None, style=None):
    """slots: [{"type": "clip", "clip": {...}, "mode": "auto"|"fill"|"fit"} |
               {"type": "file", "path": ..., "random": bool, "mode": ...}]
    ratio=None — высоты частей подбираются автоматически."""
    cache = cache or SourceCache()
    n = 3 if layout == 3 else 2
    slots = slots[:n]
    if len(slots) != n:
        raise RuntimeError("Нужно выбрать видео для каждой части")

    from .render import LOOKS, write_round_mask
    style = style or {}
    radius, gap = int(style.get("radius") or 0), int(style.get("gap") or 0)
    styled = radius > 0 or gap > 0
    if styled and gap == 0:
        gap = 20
    prepared = [_prepare_slot(s, duration, cache) for s in slots]
    heights = auto_heights([p["dims"] for p in prepared]) if ratio is None else manual_heights(n, ratio)
    tmp = tempfile.mkdtemp(prefix="sc_")

    inputs, slot_v, slot_a, filters = [], [], [], []
    inner_w = W - 2 * gap if styled else W
    inner_h = [(_even(h - gap * (n + 1) / n) if styled else h) for h in heights]
    for i, (s, p, h0) in enumerate(zip(slots, prepared, heights)):
        h = inner_h[i]
        vi = len(inputs)
        inputs += p["inputs"]
        slot_v.append(vi)
        slot_a.append(vi + 1 if p["sep_audio"] else vi)
        mode = s.get("mode", "auto")
        center = (0.5, 0.5)
        if mode == "auto":
            sw0, sh0 = p["dims"]
            frac_w = min(1.0, (inner_w / h) / (sw0 / sh0))   # какая доля ширины влезает
            frac_h = min(1.0, (sw0 / sh0) / (inner_w / h))   # какая доля высоты влезает
            if (frac_w < 0.97 or frac_h < 0.97) and p["probe"] is not None:
                log(f"Ищу главное в кадре для части {i + 1}…")
                amap = activity_map(p["probe"](), sw0, sh0, duration)
                if amap is not None:
                    cx = best_window(amap.sum(axis=0), frac_w)
                    if frac_w < 0.97 and p.get("cam"):
                        # кадр стрима: камеру стримера не режем пополам — берём целиком или не берём
                        try:
                            fc = p["cam"]()
                        except Exception:
                            fc = None
                        if fc:
                            from .facecam import game_window
                            cams = fc.get("cams") or [fc["rect"]]
                            spans = [(x / sw0, (x + cw) / sw0, ch / sh0) for (x, y, cw, ch) in cams]
                            cx, _ = game_window(amap, frac_w, spans[0][:2], spans[0][2], exclude=False, extra=spans[1:])
                            win = (cx - frac_w / 2, cx + frac_w / 2)
                            cut = any(0.03 < max(0.0, min(win[1], r) - max(win[0], l)) / max(1e-6, r - l) < 0.97
                                      for (l, r, _) in spans)
                            if cut:
                                mode = "fit"  # вебку не обойти — показываем кадр целиком, без обрезки
                                log(f"Часть {i + 1}: вебки не обойти — показываю кадр стрима целиком")
                            else:
                                log(f"Часть {i + 1}: учла камеру стримера")
                    center = (cx, best_window(amap.sum(axis=1), frac_h))
            if mode == "auto":
                mode = "fill"
        filters.append(_slot_filter(i, vi, inner_w, h, mode, p["dims"], center))

    if not styled:
        stack = "".join(f"[s{i}]" for i in range(n))
        graph = ";".join(filters) + f";{stack}vstack=inputs={n}[v]"
    else:
        # части со скруглёнными углами и отступами на тёмном фоне
        bg_idx = len(inputs)
        inputs.append(["-f", "lavfi", "-i", f"color=c=0x0d1512:s={W}x{H}:r=30"])
        cur, y = f"{bg_idx}:v", gap
        for i in range(n):
            write_round_mask(inner_w, inner_h[i], radius, os.path.join(tmp, f"m{i}.pgm"))
            mi = len(inputs)
            inputs.append(["-loop", "1", "-i", f"m{i}.pgm"])
            filters.append(f"[{mi}:v]format=gray[mk{i}];[s{i}]format=yuva420p[pa{i}];[pa{i}][mk{i}]alphamerge[r{i}]")
            filters.append(f"[{cur}][r{i}]overlay={gap}:{y}[o{i}]")
            cur, y = f"o{i}", y + inner_h[i] + gap
        graph = ";".join(filters) + f";[{cur}]null[v]"
    last = "v"
    post = []
    if LOOKS.get(style.get("look")):
        post.append(LOOKS[style["look"]])
    if style.get("vignette"):
        post.append("vignette=angle=PI/5")
    if style.get("grain"):
        post.append("noise=alls=7:allf=t+u")
    if post:
        graph += f";[v]{','.join(post)}[vl]"
        last = "vl"

    if srt_path and os.path.isfile(srt_path) and os.path.getsize(srt_path) > 0:
        shutil.copy(srt_path, os.path.join(tmp, "subs.srt"))
        # субтитры — на линии раздела первой и второй части (единицы libass: высота 288)
        boundary = heights[0] / H
        margin = max(4, int(288 * (1 - boundary)) - 14)
        sstyle = (f"FontName=Arial,FontSize=13,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                  f"BorderStyle=1,Outline=3,Shadow=0,Alignment=2,MarginV={margin}")
        graph += f";[{last}]subtitles='subs.srt':force_style='{sstyle}'[vs]"
        last = "vs"

    a_idx = slot_a[min(max(0, int(audio_slot)), n - 1)]
    cmd = ["ffmpeg", "-v", "error", "-y"]
    for a in inputs:
        cmd += a
    cmd += ["-t", f"{duration:.2f}", "-filter_complex", graph, "-map", f"[{last}]", "-map", f"{a_idx}:a?",
            "VENC", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", *meta_args(), "-movflags", "+faststart", os.path.abspath(out_path)]

    def go(name):
        i = cmd.index("VENC")
        run_proc(cmd[:i] + _venc(name, 22, "veryfast") + cmd[i + 1:], timeout=max(300.0, duration * 15), cwd=tmp)

    enc = _pick_encoder()
    try:
        try:
            go(enc)
        except RuntimeError:
            if enc != "nvenc":
                raise
            _encoder["name"] = "x264"
            go("x264")
        from .meta import finalize
        finalize(out_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out_path
