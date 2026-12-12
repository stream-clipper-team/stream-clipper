"""Реакция стримера поверх своего геймплея.

Из стрима берём лучшие моменты, вырезаем из них камеру стримера (если камеры нет — кадр стрима целиком)
и ставим над своим геймплеем или маленьким окном поверх него. Звук — со стрима (реакция, голос)."""
import os

from .utils import log, run_proc, ff_input, probe_duration
from .composer import probe_dims

W, H = 1080, 1920
LAYOUTS = ("top", "bottom", "pip")
# режимы выбора в окне: конкретная раскладка или случайная для каждого ролика
LAYOUT_MODES = {"top": ("top",), "bottom": ("bottom",), "pip": ("pip",),
                "random_tb": ("top", "bottom"), "random_all": ("top", "bottom", "pip")}


def pick_layout(mode, rnd):
    return rnd.choice(LAYOUT_MODES.get(mode) or LAYOUT_MODES["top"])


def _even(x):
    return max(2, int(round(float(x) / 2)) * 2)


def extract_reaction(md, start, end, cam_rect, out_path):
    """Кусок стрима [start, end]: только камера стримера (или весь кадр) + звук. Быстро и почти без потерь."""
    dur = float(end - start)
    inputs = [ff_input(md["src"], start, md.get("headers"), dur)]
    amap = "0:a:0?"
    if md.get("audio_src"):
        inputs.append(ff_input(md["audio_src"], start, md.get("audio_headers") or md.get("headers"), dur))
        amap = "1:a:0?"
    vf = "fps=30"
    if cam_rect:
        x, y, w, h = cam_rect
        vf += f",crop={_even(w)}:{_even(h)}:{int(max(0, x))}:{int(max(0, y))}"
    vf += ",scale=1080:-2:flags=lanczos,setsar=1"
    cmd = ["ffmpeg", "-v", "error", "-y"]
    for a in inputs:
        cmd += a
    cmd += ["-t", f"{dur:.3f}", "-map", "0:v:0", "-map", amap, "-vf", vf,
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "15", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", out_path]
    run_proc(cmd, timeout=max(300.0, dur * 10))
    return out_path


def top_height_for(rdims, has_cam):
    """Высота верхней части (реакция) в ролике 1080×1920."""
    rw, rh = rdims
    natural = 1080 * rh / max(1, rw)
    if has_cam:
        return _even(min(900, max(600, natural)))
    return _even(min(860, max(620, natural * 1.15)))  # кадр стрима целиком — чуть крупнее, по центру


def _has_audio(path):
    try:
        out = run_proc(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", path], timeout=30)
        return bool(out.strip())
    except Exception:
        return False


def stack(reaction, rdims, has_cam, gameplay, gp_offset, dur, out_path, layout="top", corner="tr", game_vol=0.0):
    """Собирает кадр 1080×1920: реакция + геймплей. Возвращает (путь, доля высоты линии раздела или None)."""
    gp_len = 0.0
    try:
        gp_len = probe_duration(gameplay)
    except Exception:
        pass
    if gp_len and gp_len > dur + 1:
        gin = ["-ss", f"{max(0.0, gp_offset):.2f}", "-i", gameplay]
    else:
        gin = ["-stream_loop", "-1", "-i", gameplay]
    split = None
    if layout == "pip":
        pw = _even(W * (0.46 if has_cam else 0.66))
        ph = _even(pw * rdims[1] / max(1, rdims[0]))
        b = 8
        m = 44
        x = m if corner in ("tl", "bl") else W - pw - 2 * b - m
        y = 170 if corner in ("tl", "tr") else H - ph - 2 * b - 330
        g = (f"[1:v]fps=30,scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[bg];"
             f"[0:v]scale={pw}:{ph},setsar=1,pad={pw + 2 * b}:{ph + 2 * b}:{b}:{b}:color=white@0.92[pp];"
             f"[bg][pp]overlay={x}:{y}:shortest=0[v]")
    else:
        # реакция стримера сверху (top) или снизу (bottom), геймплей — в оставшейся части
        th = top_height_for(rdims, has_cam)
        bh = H - th
        g = (f"[0:v]scale={W}:{th}:force_original_aspect_ratio=increase,crop={W}:{th},setsar=1[r];"
             f"[1:v]fps=30,scale={W}:{bh}:force_original_aspect_ratio=increase,crop={W}:{bh},setsar=1[g];")
        if layout == "bottom":
            g += "[g][r]vstack=inputs=2[v]"
            split = bh / H
        else:
            g += "[r][g]vstack=inputs=2[v]"
            split = th / H
    amap = ["-map", "0:a?"]
    if game_vol > 0.01 and _has_audio(gameplay):
        g += (f";[0:a]volume=1[ra];[1:a]volume={game_vol:.2f}[ga];"
              f"[ra][ga]amix=inputs=2:duration=first:normalize=0[a]")
        amap = ["-map", "[a]"]
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", reaction, *gin, "-t", f"{dur:.3f}", "-filter_complex", g,
           "-map", "[v]", *amap, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "15", "-pix_fmt", "yuv420p",
           "-r", "30", "-c:a", "aac", "-b:a", "192k", out_path]
    run_proc(cmd, timeout=max(300.0, dur * 10))
    return out_path, split


def find_cam(md, start, end):
    """Камера стримера в моменте: {"rect": ...} или None."""
    from .facecam import detect_facecam
    try:
        fc = detect_facecam(md, start, end, md.get("width") or 1920, md.get("height") or 1080)
    except Exception as e:
        log(f"Поиск камеры не удался ({str(e)[:80]})")
        fc = None
    return fc.get("rect") if fc and fc.get("rect") else None


def rel_words(words, start, end):
    out = []
    for w in words or []:
        if w["end"] <= start or w["start"] >= end:
            continue
        out.append({**w, "start": max(0.0, w["start"] - start), "end": max(0.05, min(end, w["end"]) - start)})
    return out


def probe(path):
    return probe_dims(path)
