"""Распознавание речи через faster-whisper. Используется для субтитров и для ИИ-оценки."""
import numpy as np
from .utils import log, run_proc, ff_input

_model = None


def _stub_av():
    """faster-whisper при импорте тянет PyAV, а его ffmpeg не запускается на Windows 10 до 1703
    (нет SetThreadDescription в kernel32). Звук мы декодируем сами через ffmpeg, PyAV не нужен —
    если он не грузится, подставляем пустой модуль."""
    import sys
    if "av" in sys.modules:
        return
    try:
        import av  # noqa: F401
    except Exception as e:
        import types
        sys.modules["av"] = types.ModuleType("av")
        log(f"PyAV не загрузился ({str(e)[:80]}) — распознаю без него")


def _model_cached(name):
    """Скачана ли уже модель faster-whisper в кэш Hugging Face (data\\models)."""
    import os
    hub = os.path.join(os.environ.get("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface"), "hub")
    snaps = os.path.join(hub, f"models--Systran--faster-whisper-{name}", "snapshots")
    try:
        return any(os.path.isfile(os.path.join(snaps, d, "model.bin")) for d in os.listdir(snaps))
    except OSError:
        return False


ON_CPU = False  # распознавание идёт на процессоре (медленно) — тогда расшифровываем меньше кандидатов


def _get_model(name, device):
    global _model
    if _model is None:
        _stub_av()
        from faster_whisper import WhisperModel
        if device == "auto":
            try:
                import ctranslate2
                device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
            except Exception:
                device = "cpu"
        compute = "float16" if device == "cuda" else "int8"
        where = "видеокарта" if device == "cuda" else "процессор"
        if _model_cached(name):
            log(f"Загружаю модель распознавания речи «{name}» ({where}) — она уже скачана")
        else:
            log(f"Скачиваю модель распознавания речи «{name}» ({where}) — это один раз, около 500 МБ, "
                "дальше она будет браться с диска…")
        try:
            _model = WhisperModel(name, device=device, compute_type=compute)
            global ON_CPU
            ON_CPU = device != "cuda"
        except Exception as e:
            if device != "cuda":
                raise
            log(f"Видеокарта не подошла ({type(e).__name__}) — распознаю на процессоре")
            _model = WhisperModel(name, device="cpu", compute_type="int8")
            ON_CPU = True
    return _model


def transcribe_range(video_path, start, end, model="small", device="auto", language=None, headers=None):
    """Возвращает список слов [{start, end, word}] с временем относительно начала видео."""
    m = _get_model(model, device)
    # декодируем звук сами через ffmpeg и передаём массивом — так не нужен PyAV
    raw = run_proc(
        ["ffmpeg", "-v", "error", *ff_input(video_path, start, headers, end - start), "-t", f"{end - start:.2f}",
         "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
        timeout=max(180.0, (end - start) * 6),
    )
    audio = np.frombuffer(raw, dtype=np.float32).copy()
    if audio.size < 16000:
        return []
    if True:
        def _do(model):
            segs, _ = model.transcribe(audio, language=language, word_timestamps=True, vad_filter=True)
            out = []
            for seg in segs:
                for w in seg.words or []:
                    out.append({"start": w.start + start, "end": w.end + start, "word": w.word})
            return out
        try:
            words = _do(m)
        except Exception as e:
            if "cu" not in str(e).lower() and "dll" not in str(e).lower():
                raise
            global _model
            from faster_whisper import WhisperModel
            log("Видеокарта не подошла — распознаю на процессоре")
            _model = WhisperModel(model, device="cpu", compute_type="int8")
            global ON_CPU
            ON_CPU = True
            words = _do(_model)
    return words


def words_to_text(words):
    return "".join(w["word"] for w in words).strip()


def words_to_srt(words, clip_start, path, max_chars=32):
    """SRT для клипа: короткие строки по 2-5 слов — как в шортсах."""
    def ts(t):
        t = max(0.0, t)
        h, r = divmod(t, 3600)
        m, s = divmod(r, 60)
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"

    lines, cur = [], []
    for w in words:
        cur.append(w)
        text = "".join(x["word"] for x in cur).strip()
        if len(text) >= max_chars or w["word"].strip().endswith((".", "!", "?")):
            lines.append(cur)
            cur = []
    if cur:
        lines.append(cur)
    with open(path, "w", encoding="utf-8") as f:
        for i, grp in enumerate(lines, 1):
            a = grp[0]["start"] - clip_start
            b = grp[-1]["end"] - clip_start
            f.write(f"{i}\n{ts(a)} --> {ts(b)}\n{''.join(x['word'] for x in grp).strip()}\n\n")
