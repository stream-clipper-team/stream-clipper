"""Настройки нарезчика. Всё можно переопределить через CLI или .env."""
from dataclasses import dataclass, field
import os


def _env(name, default, cast=str):
    v = os.getenv(name)
    if v is None or v == "":
        return default
    if cast is bool:
        return v.lower() in ("1", "true", "yes", "on")
    return cast(v)


@dataclass
class Config:
    # --- куда складывать файлы ---
    work_dir: str = field(default_factory=lambda: _env("WORK_DIR", "work"))
    output_dir: str = field(default_factory=lambda: _env("OUTPUT_DIR", "clips"))

    # --- скачивание ---
    max_height: int = field(default_factory=lambda: _env("MAX_HEIGHT", 1080, int))
    download_full: bool = field(default_factory=lambda: _env("DOWNLOAD_FULL", False, bool))  # False = работать по ссылке
    download_chat: bool = field(default_factory=lambda: _env("DOWNLOAD_CHAT", True, bool))

    # --- сколько и каких клипов ---
    num_clips: int = field(default_factory=lambda: _env("NUM_CLIPS", 10, int))
    pre_roll: float = field(default_factory=lambda: _env("PRE_ROLL", 20.0, float))   # сек до пика
    post_roll: float = field(default_factory=lambda: _env("POST_ROLL", 10.0, float))  # сек после пика
    min_gap: float = field(default_factory=lambda: _env("MIN_GAP", 45.0, float))      # мин. расстояние между клипами
    min_score: float = field(default_factory=lambda: _env("MIN_SCORE", 1.0, float))   # порог z-score

    # --- веса сигналов ---
    w_loudness: float = 1.0      # громкость (крики, смех, взрывы)
    w_loud_jump: float = 0.7     # резкий скачок громкости
    w_chat: float = 1.5          # активность чата
    w_emotes: float = 1.0        # «реакционные» сообщения (KEKW, LUL, ахаха, 😂...)
    chat_delay: float = 6.0      # чат реагирует с опозданием — сдвигаем назад
    smooth_window: int = 8       # сглаживание сигналов, сек

    # --- распознавание речи (опционально) ---
    transcribe: bool = field(default_factory=lambda: _env("TRANSCRIBE", True, bool))
    whisper_model: str = field(default_factory=lambda: _env("WHISPER_MODEL", "small"))
    whisper_device: str = field(default_factory=lambda: _env("WHISPER_DEVICE", "auto"))
    language: str | None = field(default_factory=lambda: _env("LANGUAGE", None))

    # --- ИИ-оценка кандидатов (опционально) ---
    use_llm: bool = field(default_factory=lambda: _env("USE_LLM", True, bool))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "claude-sonnet-5-5"))
    candidates_factor: int = 3   # сколько кандидатов на 1 итоговый клип отдать ИИ

    # --- оформление клипа (см. render.DEFAULT_OPTS) ---
    render: dict = field(default_factory=dict)
    hook_mode: str = "off"        # off | ai — текст-хук от ИИ
    manual: list = field(default_factory=list)  # свои таймкоды [(start, end), ...] — без автопоиска

    # --- монтаж ---
    vertical: bool = field(default_factory=lambda: _env("VERTICAL", False, bool))  # 9:16 для Shorts/TikTok/Reels
    burn_subs: bool = field(default_factory=lambda: _env("BURN_SUBS", False, bool))
    crf: int = 22
    preset: str = "veryfast"
