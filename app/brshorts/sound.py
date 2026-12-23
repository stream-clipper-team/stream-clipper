"""Звук ролика: голос + звуки точно под анимацию + тихая музыка (своя мелодия или трек из папки)."""
import os
import random
import subprocess

import numpy as np

from clipper.utils import run

R = 44100
PRESETS = [  # темп и четыре аккорда
    (92, [[110, 164.81, 220, 261.63, 329.63], [87.31, 130.81, 174.61, 220, 261.63], [130.81, 196, 261.63, 329.63, 392], [98, 146.83, 196, 246.94, 293.66]]),
    (100, [[110, 164.81, 220, 261.63, 329.63], [87.31, 130.81, 174.61, 220, 261.63], [73.42, 146.83, 174.61, 220, 293.66], [82.41, 123.47, 164.81, 207.65, 246.94]]),
    (108, [[130.81, 196, 246.94, 329.63, 392], [110, 164.81, 196, 261.63, 329.63], [87.31, 130.81, 164.81, 220, 261.63], [98, 146.83, 174.61, 246.94, 293.66]]),
    (84, [[73.42, 110, 146.83, 174.61, 220], [73.42, 116.54, 146.83, 174.61, 233.08], [65.41, 98, 130.81, 155.56, 196], [110, 138.59, 164.81, 220, 277.18]]),
    (96, [[82.41, 123.47, 164.81, 196, 246.94], [98, 146.83, 196, 246.94, 293.66], [73.42, 110, 146.83, 185, 220], [123.47, 155.56, 185, 220, 246.94]]),
    (112, [[87.31, 130.81, 174.61, 207.65, 261.63], [69.3, 103.83, 174.61, 207.65, 277.18], [77.78, 116.54, 155.56, 196, 233.08], [65.41, 98, 164.81, 196, 261.63]]),
]


def decode(src, data=None, tempo=1.0, stereo=False):
    cmd = ["ffmpeg", "-v", "error", "-i", "pipe:0" if data is not None else src]
    if abs(tempo - 1) > .005:
        cmd += ["-af", f"atempo={tempo:.4f}"]
    r = run(cmd + ["-ac", "2" if stereo else "1", "-ar", str(R), "-f", "f32le", "pipe:1"], input=data, stdout=subprocess.PIPE)
    a = np.frombuffer(r.stdout, np.float32).astype(np.float64)
    return a.reshape(-1, 2) if stereo else a


def _sfx(k, g):
    T = lambda d: np.arange(int(d * R)) / R
    if k == "thud":
        t = T(.45)
        return np.sin(2 * np.pi * (55 * t + 3 * (1 - np.exp(-t * 30)))) * np.exp(-t * 11) + g.normal(size=len(t)) * np.exp(-t * 70) * .4
    if k == "tick":
        t = T(.06)
        return (g.normal(size=len(t)) * .6 + np.sin(2 * np.pi * 2100 * t) * .6) * np.exp(-t * 100)
    if k == "pop":
        t = T(.14)
        return np.sin(2 * np.pi * (520 * t + 2200 * t * t)) * np.exp(-t * 26)
    if k == "send":
        t = T(.12)
        return np.sin(2 * np.pi * (900 * t - 1800 * t * t)) * np.exp(-t * 24)
    if k == "buzz":
        t = T(.32)
        return np.sign(np.sin(2 * np.pi * 150 * t)) * .35 * np.sin(np.pi * t / .32) ** .5
    if k == "clock":
        t = T(.12)
        return np.sin(2 * np.pi * 1150 * t) * np.exp(-t * 45)
    t = T(.32)
    return np.convolve(g.normal(size=len(t)), np.ones(16) / 16, "same") * np.sin(np.pi * t / .32) ** 2 * 2.2


def _synth(D, N, preset):
    bpm, C = PRESETS[preset % len(PRESETS)]
    t, mu, bar = np.arange(N) / R, np.zeros((N, 2)), 240 / bpm
    for k in range(int(D / bar) + 1):
        ch, s0 = C[k % 4], k * bar
        i0, i1 = max(0, int(s0 * R)), min(N, int((s0 + bar + .5) * R))
        tt = t[i0:i1]
        e = np.clip((tt - s0) / .6, 0, 1) * np.clip((s0 + bar + .5 - tt) / .7, 0, 1)
        for j, f in enumerate(ch):
            for dt, p in ((-.6, .25), (.6, .75)):
                o = (np.sin(2 * np.pi * (f + dt) * tt) + .25 * np.sin(4 * np.pi * (f + dt) * tt)) * e / (1 + j * .35)
                mu[i0:i1, 0] += o * (1 - p)
                mu[i0:i1, 1] += o * p
        for q in range(8):
            i = int((s0 + q * bar / 8) * R)
            if i >= N:
                break
            z = np.arange(int(.5 * R)) / R
            o = (np.sin(2 * np.pi * ch[2 + [0, 1, 2, 1][q % 4]] * 2 * z) * np.exp(-z * 7) * .55)[:N - i]
            mu[i:i + len(o), q % 2] += o
            mu[i:i + len(o), 1 - q % 2] += o * .4
    return mu


def pick_track(path):
    ext = (".mp3", ".m4a", ".wav", ".ogg", ".aac", ".flac")
    if path and os.path.isdir(path):
        tr = [os.path.join(path, f) for f in os.listdir(path) if f.lower().endswith(ext)]
        return random.choice(tr) if tr else None
    return path if path and os.path.isfile(path) else None


def mix(voice, lines, sfx, D, out, preset=0, music=None):
    N, g = int(D * R), np.random.default_rng(3)
    v = np.zeros(N)
    v[:min(N, len(voice))] = voice[:N]
    for l in lines:  # разные голоса — одна громкость
        a, b = max(0, int((l["a"] - .05) * R)), min(N, int((l["b"] + .1) * R))
        x = v[a:b]
        m = np.abs(x) > .02
        if m.any():
            v[a:b] = x * (.13 / np.sqrt((x[m] ** 2).mean()))
    fx = np.zeros(N)
    for t, k, vol in sfx:
        i = max(0, int(t * R))
        s = _sfx(k, g)[:max(0, N - i)]
        fx[i:i + len(s)] += s * vol
    mu = None
    if music:
        try:
            m = decode(music, stereo=True)
            if len(m) > R:
                m = np.tile(m, (N // len(m) + 1, 1))
                st = int(min(len(m) - N, 8 * R)) if len(m) > N + 8 * R else 0
                mu = m[st:st + N].copy()
        except Exception:
            mu = None
    if mu is None:
        mu = _synth(D, N, preset)
    t = np.arange(N) / R
    mu *= .13 / max(1e-6, np.sqrt((mu ** 2).mean())) * 10 ** (-24 / 20)
    mu *= (np.clip(t / .3, 0, 1) * np.clip((D - t) / .5, 0, 1))[:, None]
    o = np.tanh((v[:, None] + fx[:, None] * .55 + mu) * 1.05) * .92
    with open(out, "wb") as f:
        f.write(o.astype(np.float32).tobytes())


def join(video, pcm, out):
    run(["ffmpeg", "-v", "error", "-y", "-i", video, "-f", "f32le", "-ar", str(R), "-ac", "2", "-i", pcm, "-map", "0:v", "-map", "1:a",
         "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "192k", "-shortest",
         "-map_metadata", "-1", "-movflags", "+faststart", out])
