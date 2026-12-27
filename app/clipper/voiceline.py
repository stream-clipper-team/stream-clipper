"""Голосовая вставка в нарезку («Реакция + геймплей»): своя фраза-призыв голосом ElevenLabs в нужную секунду.

vi = {"text": "Оставь свой комментарий!", "lang": "pt-BR", "at": 10, "pause": True, "translate": True}

prepare() один раз переводит фразу на выбранный язык (DeepL → Claude → Google, что подключено) и озвучивает её
(озвучка кэшируется — повторные ролики кредиты не тратят). apply() вставляет её в каждый готовый ролик:
  pause=True  — в эту секунду кадр замирает, звучит фраза, потом ролик продолжается с того же места;
  pause=False — фраза звучит поверх ролика, звук ролика на это время приглушается.
"""
import os
import shutil
import subprocess
import tempfile

from .utils import log, run_proc

LANGS = {"pt-BR": "Português (Brasil)", "en": "English", "es-ES": "Español", "pl": "Polski", "ru": "Русский",
         "de": "Deutsch", "fr": "Français", "it": "Italiano", "tr": "Türkçe"}


def _base(lang):
    return (lang or "pt-BR").split("-")[0].lower()


def prepare(vi, settings, data_dir, work_dir):
    """→ {"wav", "dur", "at", "pause", "text"} или None (если фразы нет). Ошибки озвучки поднимаются наружу."""
    text = str((vi or {}).get("text") or "").strip()
    if not text:
        return None
    lang = vi.get("lang") if vi.get("lang") in LANGS else "pt-BR"
    if vi.get("translate", True):
        from . import voiceover as vo
        country = {"pt-BR": "Бразилия", "pl": "Польша", "en": "США", "es-ES": "Испания", "ru": "Россия", "de": "Германия",
                   "fr": "Франция", "it": "Италия", "tr": "Турция"}.get(lang, lang)
        try:
            text = vo.translate([text], None, lang, country, ai_key=(settings.get("api_key") or "").strip() or None,
                                ai_model=os.environ.get("LLM_MODEL"), deepl_key=(settings.get("deepl_key") or "").strip() or None)[0] or text
        except Exception as e:
            log(f"Перевод фразы не получился ({str(e)[:80]}) — озвучу как написано")
    from football import voice as VC
    from football.zalip import write_wav
    cfg = VC.voice_cfg(settings, data_dir, required=True)
    if not cfg:
        raise RuntimeError("Для голосовой вставки нужен ключ ElevenLabs — добавь его в ⚙ Настройках")
    clip, _w = VC.say(text, cfg, _base(lang))
    os.makedirs(work_dir, exist_ok=True)
    wav = os.path.join(work_dir, f"voiceline_{abs(hash((text, lang))) % 10 ** 8}.wav")
    write_wav(wav, clip)
    dur = len(clip) / VC.SR
    log(f"Голосовая вставка: «{text}» ({dur:.1f} с)")
    try:
        at = max(0.0, float(vi.get("at") or 0))
    except (TypeError, ValueError):
        at = 0.0
    return {"wav": wav, "dur": dur, "at": at, "pause": bool(vi.get("pause", True)), "text": text}


def _probe(path):
    from .insert import _probe as p
    return p(path)


def apply(video, prep, out_path=None):
    """Вставляет фразу в готовый ролик. Без out_path заменяет исходный файл."""
    if not prep:
        return video
    mv = _probe(video)
    if not mv["dur"]:
        raise RuntimeError("Не получилось прочитать ролик для голосовой вставки")
    D = float(prep["dur"])
    t = max(0.0, min(float(prep["at"]), max(0.0, mv["dur"] - 0.3)))
    W, H = mv["w"] - mv["w"] % 2, mv["h"] - mv["h"] % 2
    AF = "aformat=sample_rates=48000:channel_layouts=stereo"
    tmp = tempfile.mkdtemp(prefix="vl_")
    try:
        out = out_path or os.path.join(tmp, "out.mp4")
        f = []
        if prep["pause"]:
            # кадр замирает на время фразы: [видео до t + стоп-кадр D][видео после t]; звук: [до][фраза][после]
            f.append(f"[0:v]scale={W}:{H},setsar=1,split=2[v0][v1]")
            f.append(f"[v0]trim=0:{t:.3f},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={D:.3f}[pa]")
            f.append(f"[v1]trim=start={t:.3f},setpts=PTS-STARTPTS[pb]")
            f.append("[pa][pb]concat=n=2:v=1:a=0[vx]")
            if mv["audio"]:
                f.append(f"[0:a]{AF},asplit=2[a0][a1]")
                f.append(f"[a0]atrim=0:{t:.3f},asetpts=PTS-STARTPTS[aa]")
                f.append(f"[a1]atrim=start={t:.3f},asetpts=PTS-STARTPTS[ab]")
            else:
                f.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{t:.3f}[aa]")
                f.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{max(0.05, mv['dur'] - t):.3f}[ab]")
            f.append(f"[1:a]{AF},volume=1.6,asetpts=PTS-STARTPTS[ai]")
            f.append("[aa][ai][ab]concat=n=3:v=0:a=1[ax]")
            maps = ["-map", "[vx]", "-map", "[ax]"]
            vcodec = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p"]
        else:
            # поверх: звук ролика на время фразы тише, фраза громко
            ms = int(t * 1000)
            f.append(f"[1:a]{AF},volume=1.6,adelay={ms}|{ms},apad[vo]")
            if mv["audio"]:
                f.append(f"[0:a]{AF},volume='if(between(t,{t:.3f},{t + D:.3f}),0.25,1)':eval=frame[bg]")
            else:
                f.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{mv['dur']:.3f}[bg]")
            f.append("[bg][vo]amix=inputs=2:duration=first:normalize=0[ax]")
            maps = ["-map", "0:v", "-map", "[ax]"]
            vcodec = ["-c:v", "copy"]
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", video, "-i", prep["wav"], "-filter_complex", ";".join(f), *maps,
               *vcodec, "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out]
        run_proc(cmd, timeout=1800)
        log(f"Голосовая вставка на {t:.1f} с" + (" с паузой видео" if prep["pause"] else " поверх видео"))
        if not out_path:
            shutil.move(out, video)
            return video
        return out_path
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
