"""Сведение сигналов в общую «интересность» и выбор моментов."""
from dataclasses import dataclass, field
import numpy as np


@dataclass
class Moment:
    peak: float
    start: float
    end: float
    score: float
    reasons: list[str] = field(default_factory=list)
    title: str = ""
    transcript: str = ""
    chat: list[str] = field(default_factory=list)
    llm_score: float | None = None
    llm_reason: str = ""
    hook: str = ""

    @property
    def duration(self):
        return self.end - self.start


def smooth(x: np.ndarray, w: int) -> np.ndarray:
    if w <= 1 or len(x) < w:
        return x.astype(np.float32)
    k = np.ones(w, dtype=np.float32) / w
    return np.convolve(x, k, mode="same")


def robust_z(x: np.ndarray) -> np.ndarray:
    """z-оценка через медиану и MAD: длинные тихие/громкие куски не ломают масштаб."""
    med = np.median(x)
    mad = np.median(np.abs(x - med)) * 1.4826
    if mad < 1e-6:
        mad = np.std(x) + 1e-6
    return (x - med) / mad


def local_z(x: np.ndarray, window: int = 600) -> np.ndarray:
    """z-оценка относительно последних ~10 минут: стример мог весь стрим орать, а мог шептать."""
    if len(x) <= window * 2:
        return robust_z(x)
    pad = window // 2
    xp = np.pad(x, pad, mode="reflect")
    step = 30  # медиану считаем каждые 30 с и интерполируем — быстро даже на 12 ч
    centers = np.arange(0, len(x), step)
    meds, mads = [], []
    for c in centers:
        seg = xp[c: c + window]
        m = np.median(seg)
        meds.append(m)
        mads.append(np.median(np.abs(seg - m)) * 1.4826 + 1e-3)
    med = np.interp(np.arange(len(x)), centers, meds)
    mad = np.interp(np.arange(len(x)), centers, mads)
    return (x - med) / mad


def combine(signals: dict[str, tuple[np.ndarray, float]], smooth_w: int) -> tuple[np.ndarray, dict]:
    """signals: имя -> (посекундный массив, вес). Возвращает общий скор и отдельные z-оценки."""
    zs = {}
    total = None
    wsum = 0.0
    for name, (arr, w) in signals.items():
        if arr is None or w <= 0 or np.allclose(arr, arr[0]):
            continue
        z = np.clip(local_z(smooth(arr, smooth_w)), -3, 8)
        zs[name] = z
        total = z * w if total is None else total + z * w
        wsum += w
    if total is None:
        raise RuntimeError("Нет ни одного полезного сигнала (видео без звука и без чата?)")
    return total / wsum, zs


REASON_LABELS = {
    "loudness": "громко",
    "loud_jump": "резкий всплеск звука",
    "chat": "чат взорвался",
    "emotes": "реакции в чате",
}


def pick_moments(score, zs, n, pre, post, min_gap, min_score, duration) -> list[Moment]:
    s = score.copy()
    moments = []
    suppress = int(max(min_gap, pre + post))
    while len(moments) < n:
        i = int(np.argmax(s))
        if s[i] < min_score or s[i] == -np.inf:
            break
        start = max(0.0, i - pre)
        end = min(duration, i + post)
        reasons = [REASON_LABELS.get(k, k) for k, z in zs.items() if z[i] > 1.5]
        moments.append(Moment(peak=float(i), start=start, end=end, score=float(s[i]), reasons=reasons))
        lo, hi = max(0, i - suppress), min(len(s), i + suppress)
        s[lo:hi] = -np.inf
    return moments
