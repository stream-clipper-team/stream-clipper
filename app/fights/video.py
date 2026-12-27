"""Ролики про бои (вертикальные 1080×1920, польский язык):

1. pick   — «KTO WYGRA?»: карточки двух бойцов (страна, рекорд), шансы по коэффициентам, наш тип с раундом и способом.
2. battle — залипалка «Walka kulek»: два шара-бойца в октагоне с полосками здоровья. Столкновения — удары,
            раунды с гонгом, финал как в прогнозе: нокаут, поддание или решение судей.
3. proof  — «TRAFILIŚMY!»: прогноз от такого-то числа и реальный результат.
"""
from __future__ import annotations

import math
import re
import os
import random
import shutil
import tempfile
import unicodedata

import numpy as np
import cv2

from football import zalip as ZL
from .predict import METHOD_PL, pick_text

W, H, FPS = 1080, 1920, 30
SR = ZL.SR
RED, BLUE = (52, 46, 225), (225, 120, 30)        # BGR: czerwony i niebieski narożnik
GOLD = (40, 200, 255)
THEMES = [
    {"name": "oktagon", "bg1": (30, 22, 60), "bg2": (6, 4, 12), "pattern": "hex", "line": (60, 60, 200), "glow": (90, 90, 255)},
    {"name": "noc", "bg1": (45, 25, 20), "bg2": (8, 5, 4), "pattern": "grid", "line": (200, 120, 60), "glow": (255, 170, 90)},
    {"name": "złoto", "bg1": (20, 45, 60), "bg2": (4, 8, 12), "pattern": "rays", "line": (40, 170, 230), "glow": (80, 210, 255)},
    {"name": "grafit", "bg1": (40, 40, 44), "bg2": (10, 10, 12), "pattern": "stars", "line": (180, 180, 190), "glow": (255, 255, 255)},
]

T_PL = {
    "hook": ["KTO WYGRA?", "KTO TO WYGRA?", "TYPUJEMY WALKĘ", "WALKA, KTÓRA ELEKTRYZUJE"],
    "chances": "SZANSE WG BUKMACHERÓW", "chances_rec": "SZANSE WG BILANSU", "odds": "kurs {a}   |   kurs {b}",
    "record": "BILANS", "pick": "NASZ TYP", "cta": ["Twój typ? Pisz w komentarzu!", "Zgadzasz się? Daj znać w komentarzu!",
                                                   "Obserwuj — sprawdzimy wynik po walce!"],
    "v_intro": ["{a} kontra {b}. Kto wygra tę walkę?", "{event}: {a} kontra {b}. Typujemy!",
                "Wielka walka: {a} przeciwko {b}. Sprawdźmy, kto jest faworytem!"],
    "v_odds": ["Bukmacherzy dają {fav} {p} procent szans.", "Faworytem jest {fav}: {p} procent szans według bukmacherów."],
    "v_rec": ["Bilans: {a} {ra}, {b} {rb}."],
    "v_pick": ["Nasz typ: {pick}.", "Stawiamy na to: {pick}.", "Typujemy: {pick}."],
    "v_cta": ["A Ty kogo typujesz? Pisz w komentarzu!", "Zgadzasz się z nami? Daj znać w komentarzu!"],
    # залипалка
    "b_title": "SYMULACJA WALKI", "round": "RUNDA {n}", "ko": "KO!", "tko": "TKO!", "sub": "PODDANIE!", "dec": "DECYZJA SĘDZIÓW",
    "winner": "ZWYCIĘZCA", "by": {"ko": "przez nokaut · runda {r}", "sub": "przez poddanie · runda {r}", "dec": "decyzją sędziów"},
    "b_note": "To nasz typ na {event}. A Twój?",
    "v_b_intro": ["{a} kontra {b}! Symulacja walki — kto wygra?", "Puszczamy symulację: {a} kontra {b}!",
                  "{a} czy {b}? Niech kulki zdecydują!"],
    "v_b_round": "Runda {n}!",
    "v_b_ko": ["Nokaut! {w} wygrywa w {r}. rundzie!", "Koniec! {w} nokautuje w {r}. rundzie!"],
    "v_b_sub": ["Poddanie! {w} kończy walkę w {r}. rundzie!", "Klepie! {w} wygrywa przez poddanie!"],
    "v_b_dec": ["Walka do końca! Sędziowie wskazują: {w}!", "Pełny dystans i decyzja dla {w}!"],
    "v_b_cta": "Tak typujemy tę walkę. A Ty? Pisz w komentarzu!",
    # подтверждение
    "p_top": "Pamiętasz nasz typ?", "p_made": "Typ z {d}", "p_hit": "TRAFILIŚMY!", "p_exact": "TRAFILIŚMY W 100%!",
    "p_real": "WYNIK", "p_rec": "Nasz bilans: {h} trafień na {t} typów",
    "v_p_intro": ["Pamiętasz nasz typ na walkę {a} kontra {b} z {d}?", "{d} typowaliśmy walkę {a} kontra {b}. Sprawdźmy!"],
    "v_p_pick": "Typowaliśmy: {pick}.", "v_p_real": "I wygrał {w}!", "v_p_hit": ["Trafiliśmy!", "Jest! Typ wszedł!"],
    "v_p_exact": ["Trafiliśmy w stu procentach — zwycięzca i sposób!"], "v_p_rec": "Mamy już {h} trafień na {t} typów. Obserwuj!",
    # подписи и мелочи
    "hits": "TRAFIENIA", "gala": "galę", "b_cap": "symulacja walki", "basis": {"kursy bukmacherów": "kursów bukmacherów", "bilans walk": "bilansu walk",
                                                    "brak danych": "naszej oceny", "analiza AI": "analizy"},
    "cap_title": "{a} vs {b} — kto wygra? 🥊 {event}",
    "cap_desc": "Nasz typ: {pick}. Szanse wg {basis}: {a} {pa}% · {b} {pb}%. A Ty kogo typujesz? Pisz w komentarzu 👇",
    "tags": ["mma", "typy", "walka", "sportywalki", "fyp"],
    "p_cap_title": "Trafiliśmy ✅ {a} vs {b}",
    "p_cap_desc": "{d} typowaliśmy: {pick}. Wygrał {w}! Nasz bilans: {h} trafień na {t} typów. Obserwuj!",
    "p_tags": ["mma", "typy", "trafione", "fyp"],
}

T_PT = {
    "hook": ["QUEM VENCE?", "QUEM LEVA ESSA?", "NOSSO PALPITE", "LUTA QUE PROMETE"],
    "chances": "CHANCES PELAS CASAS", "chances_rec": "CHANCES PELO CARTEL", "odds": "odd {a}   |   odd {b}",
    "record": "CARTEL", "pick": "NOSSO PALPITE", "cta": ["Qual o seu palpite? Comenta aí!", "Concorda? Deixa nos comentários!",
                                                         "Segue — a gente confere o resultado depois da luta!"],
    "v_intro": ["{a} contra {b}. Quem vence essa luta?", "{event}: {a} contra {b}. Bora pro palpite!",
                "Lutaço: {a} contra {b}. Vamos ver quem é o favorito!"],
    "v_odds": ["As casas dão {p} por cento de chance para {fav}.", "O favorito é {fav}: {p} por cento de chance pelas casas de apostas."],
    "v_rec": ["Cartel: {a} {ra}, {b} {rb}."],
    "v_pick": ["Nosso palpite: {pick}.", "A gente vai de: {pick}.", "Palpite: {pick}."],
    "v_cta": ["E você, vai de quem? Comenta aí!", "Concorda com a gente? Deixa nos comentários!"],
    "b_title": "SIMULAÇÃO DA LUTA", "round": "ROUND {n}", "ko": "NOCAUTE!", "tko": "TKO!", "sub": "FINALIZOU!", "dec": "DECISÃO DOS JUÍZES",
    "winner": "VENCEDOR", "by": {"ko": "por nocaute · round {r}", "sub": "por finalização · round {r}", "dec": "por decisão dos juízes"},
    "b_note": "Esse é o nosso palpite para o {event}. E o seu?",
    "v_b_intro": ["{a} contra {b}! Simulação da luta — quem vence?", "Bora simular: {a} contra {b}!",
                  "{a} ou {b}? As bolinhas decidem!"],
    "v_b_round": "Round {n}!",
    "v_b_ko": ["Nocaute! {w} vence no {r}º round!", "Acabou! {w} nocauteia no {r}º round!"],
    "v_b_sub": ["Finalizou! {w} encerra a luta no {r}º round!", "Bateu! {w} vence por finalização!"],
    "v_b_dec": ["Luta até o fim! Os juízes apontam: {w}!", "Três rounds de guerra e decisão para {w}!"],
    "v_b_cta": "Esse é o nosso palpite. E o seu? Comenta aí!",
    "p_top": "Lembra do nosso palpite?", "p_made": "Palpite de {d}", "p_hit": "ACERTAMOS!", "p_exact": "ACERTAMOS 100%!",
    "p_real": "RESULTADO", "p_rec": "Nosso histórico: {h} acertos em {t} palpites",
    "v_p_intro": ["Lembra do nosso palpite para {a} contra {b} do dia {d}?", "No dia {d} a gente cravou {a} contra {b}. Vamos conferir!"],
    "v_p_pick": "O palpite foi: {pick}.", "v_p_real": "E deu {w}!", "v_p_hit": ["Acertamos!", "É isso! Palpite certo!"],
    "v_p_exact": ["Acertamos cem por cento — vencedor e método!"], "v_p_rec": "Já são {h} acertos em {t} palpites. Segue a gente!",
    "hits": "GOLPES", "gala": "evento", "b_cap": "simulação da luta", "basis": {"kursy bukmacherów": "as casas de apostas", "bilans walk": "o cartel",
                                                   "brak danych": "nossa análise", "analiza AI": "nossa análise"},
    "cap_title": "{a} vs {b} — quem vence? 🥊 {event}",
    "cap_desc": "Nosso palpite: {pick}. Chances segundo {basis}: {a} {pa}% · {b} {pb}%. E você, vai de quem? Comenta 👇",
    "tags": ["mma", "ufc", "palpites", "luta", "fyp"],
    "p_cap_title": "Acertamos ✅ {a} vs {b}",
    "p_cap_desc": "No dia {d} a gente cravou: {pick}. Deu {w}! Nosso histórico: {h} acertos em {t} palpites. Segue!",
    "p_tags": ["mma", "palpites", "acertamos", "fyp"],
}

T_BY_LANG = {"pl": T_PL, "pt": T_PT}
T = T_PL


def _T(f):
    return T_BY_LANG.get((f or {}).get("lang") or "pl", T_PL)


def ascii_(s):
    s = (s or "").replace("ł", "l").replace("Ł", "L")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def initials(name):
    p = [x for x in ascii_(name).replace("-", " ").split() if x]
    return (p[0][0] + p[-1][0]).upper() if len(p) >= 2 else (p[0][:2].upper() if p else "?")


def surname(name):
    p = (name or "").split()
    return p[-1] if p else name


def _ass_head(styles):
    return ["[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n",
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            *styles, "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]


STYLES = [
    "Style: Pill,Montserrat ExtraBold,34,&H00101010,&H00FFFFFF,&H0000D7FF,&H0000D7FF,0,0,0,0,100,100,1,0,3,12,0,5,10,10,10,1",
    "Style: Hook,Montserrat Black,120,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,9,4,5,40,40,10,1",
    "Style: Name,Montserrat Black,50,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,5,10,10,10,1",
    "Style: Small,Montserrat ExtraBold,32,&H00DDDDDD,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,1,0,1,3,1,5,10,10,10,1",
    "Style: Rec,Montserrat Black,58,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,5,10,10,10,1",
    "Style: VS,Montserrat Black,96,&H0000D7FF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,7,3,5,10,10,10,1",
    "Style: Pct,Montserrat Black,64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,5,10,10,10,1",
    "Style: Lab,Montserrat ExtraBold,34,&H00C8C8C8,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,3,0,1,3,1,5,10,10,10,1",
    "Style: Pick,Montserrat Black,54,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,6,3,5,50,50,10,1",
    "Style: Stamp,Montserrat Black,104,&H0000D7FF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,2,-6,1,9,4,5,10,10,10,1",
    "Style: Big,Montserrat Black,150,&H0000D7FF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,2,0,1,10,5,5,10,10,10,1",
    "Style: Cta,Montserrat ExtraBold,46,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,5,60,60,10,1",
    "Style: Hp,Montserrat Black,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,4,2,5,10,10,10,1",
]


# ---------------------------------------------------------------- звук
def _env(n, a=0.005, d=0.25):
    t = np.arange(n) / SR
    return np.minimum(1, t / a) * np.exp(-t / d)


def snd_hit(rng, big=False):
    n = int(SR * (0.35 if big else 0.18))
    t = np.arange(n) / SR
    f0 = rng.uniform(70, 95) if big else rng.uniform(110, 150)
    body = np.sin(2 * np.pi * f0 * t * (1 - 0.4 * t)) * _env(n, 0.002, 0.12 if big else 0.06)
    noise = np.random.default_rng(rng.randrange(1 << 30)).standard_normal(n) * _env(n, 0.001, 0.03)
    return (body * 0.9 + noise * 0.35) * (1.0 if big else 0.6)


def snd_bell():
    n = int(SR * 1.6)
    t = np.arange(n) / SR
    return (np.sin(2 * np.pi * 880 * t) + 0.6 * np.sin(2 * np.pi * 1320 * t) + 0.3 * np.sin(2 * np.pi * 2210 * t)) * _env(n, 0.002, 0.45) * 0.5


def snd_whoosh(rng):
    n = int(SR * 0.4)
    x = np.random.default_rng(rng.randrange(1 << 30)).standard_normal(n)
    x = np.convolve(x, np.ones(30) / 30, mode="same")
    return x * np.hanning(n) * 0.8


def beat(total, rng, bpm=None):
    """Тяжёлый бит: бочка + хэт + бас. Тихо, под голос."""
    bpm = bpm or rng.choice([88, 92, 96, 100])
    n = int(total * SR) + SR
    out = np.zeros(n, np.float32)
    spb = 60 / bpm
    kick = (np.sin(2 * np.pi * 55 * np.arange(int(SR * .3)) / SR * (1 - .5 * np.arange(int(SR * .3)) / SR / .3)) * _env(int(SR * .3), .002, .12))
    hat = np.random.default_rng(1).standard_normal(int(SR * .05)) * _env(int(SR * .05), .001, .012) * 0.25
    root = rng.choice([41.2, 43.65, 46.25, 49.0])
    k = 0
    while k * spb / 2 < total:
        t = k * spb / 2
        i = int(t * SR)
        if k % 4 in (0, 3) or (k % 8 == 6):
            seg = kick[: max(0, min(len(kick), n - i))]
            out[i:i + len(seg)] += seg * 0.8
        seg = hat[: max(0, min(len(hat), n - i))]
        out[i:i + len(seg)] += seg
        if k % 4 == 0:
            m = int(SR * spb * 1.8)
            tt = np.arange(m) / SR
            b = np.sin(2 * np.pi * root * (1 if (k // 8) % 2 == 0 else 1.189) * tt) * _env(m, .01, .6) * 0.35
            seg = b[: max(0, min(m, n - i))]
            out[i:i + len(seg)] += seg
        k += 1
    return out * 0.55


def put(track, t, clip, gain=1.0):
    i = int(t * SR)
    if i >= len(track) or i < 0:
        return
    j = min(len(track), i + len(clip))
    track[i:j] += clip[: j - i] * gain


def _voice(cfg, text, lang="pl"):
    from football import voice as VC
    clip, words = VC.say(text, cfg, lang)
    return clip, (len(clip) / SR)


# ---------------------------------------------------------------- общее
def _bg(theme, rng):
    return ZL.make_bg(theme, rng)


def _writer(out_path, tmp, quality):
    return ZL._ffmpeg_writer(out_path, tmp, FPS, "a.wav", W, H, quality)


def _finish(p, out_path):
    p.stdin.close()
    err = p.stderr.read()
    p.wait()
    if p.returncode != 0:
        raise RuntimeError("ffmpeg: " + err.decode("utf-8", "replace")[-400:])


def _fit_name(name, maxlen=13):
    n = name or ""
    if len(n) <= maxlen:
        return n, None
    parts = n.split()
    if len(parts) >= 2:
        return " ".join(parts[:-1]), parts[-1]
    return n[:maxlen], None


def _avatar(img, c, r, col, label, alpha=1.0, glow=False, face=None, flash=0.0):
    """Шар-боец: рисуем только в его области кадра (быстро и без размытия всего кадра).
    face — фото-лицо бойца (тогда вместо кружка с инициалами — лицо в неоновом кольце цвета угла);
    flash — 0..1, красная вспышка, когда бойца бьют."""
    if face is not None:
        return _avatar_face(img, c, r, col, face, alpha, glow, flash)
    x, y = int(c[0]), int(c[1])
    pad = int(r * 1.45) + 4
    x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(img.shape[1], x + pad), min(img.shape[0], y + pad)
    if x1 <= x0 or y1 <= y0:
        return
    roi = img[y0:y1, x0:x1]
    cx, cy = x - x0, y - y0
    if glow:
        g = np.zeros_like(roi)
        cv2.circle(g, (cx, cy), int(r * 1.2), col, -1, cv2.LINE_AA)
        g = cv2.GaussianBlur(g, (0, 0), max(4, r * 0.18))
        roi[:] = cv2.add(roi, (g * 0.8).astype(np.uint8))
    ov = roi.copy()
    cv2.circle(ov, (cx, cy), int(r), tuple(int(v * 0.55) for v in col), -1, cv2.LINE_AA)
    hl = np.zeros_like(roi)
    cv2.circle(hl, (cx - int(r * 0.25), cy - int(r * 0.3)), int(r * 0.55), col, -1, cv2.LINE_AA)
    hl = cv2.GaussianBlur(hl, (0, 0), max(2, r * 0.12))
    mask = np.zeros(roi.shape[:2], np.uint8)
    cv2.circle(mask, (cx, cy), int(r), 255, -1, cv2.LINE_AA)
    ov = np.where(mask[..., None] > 0, np.maximum(ov, hl), ov)
    cv2.circle(ov, (cx, cy), int(r), (255, 255, 255), max(3, int(r * 0.06)), cv2.LINE_AA)
    sc = r / 55
    th_ = max(2, int(sc * 2.4))
    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_DUPLEX, sc, th_)
    cv2.putText(ov, label, (cx - tw // 2, cy + th // 2), cv2.FONT_HERSHEY_DUPLEX, sc, (255, 255, 255), th_, cv2.LINE_AA)
    roi[:] = cv2.addWeighted(ov, alpha, roi, 1 - alpha, 0)


def _avatar_face(img, c, r, col, face, alpha=1.0, glow=False, flash=0.0):
    from . import faces as FC
    x, y = int(c[0]), int(c[1])
    ring = max(5, int(r * 0.09))
    pad = int(r * 1.5) + 6
    x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(img.shape[1], x + pad), min(img.shape[0], y + pad)
    if x1 <= x0 or y1 <= y0:
        return
    roi = img[y0:y1, x0:x1]
    cx, cy = x - x0, y - y0
    # неоновое свечение кольца — всегда; у победителя — сильнее
    g = np.zeros_like(roi)
    cv2.circle(g, (cx, cy), int(r + ring), col, max(6, ring * 2), cv2.LINE_AA)
    g = cv2.GaussianBlur(g, (0, 0), max(5, r * (0.22 if glow else 0.12)))
    roi[:] = cv2.add(roi, (g * (1.3 if glow else 0.7) * alpha).astype(np.uint8))
    ov = roi.copy()
    ph = FC.ring_photo(face, r)
    d = ph.shape[0]
    px0, py0 = cx - d // 2, cy - d // 2
    sx0, sy0 = max(0, -px0), max(0, -py0)
    sx1, sy1 = min(d, ov.shape[1] - px0), min(d, ov.shape[0] - py0)
    if sx1 > sx0 and sy1 > sy0:
        mask = np.zeros((d, d), np.uint8)
        cv2.circle(mask, (d // 2, d // 2), d // 2 - 1, 255, -1, cv2.LINE_AA)
        m = (mask[sy0:sy1, sx0:sx1].astype(np.float32) / 255)[..., None]
        part = ph[sy0:sy1, sx0:sx1].astype(np.float32)
        if flash > 0:
            part = part * (1 - 0.55 * flash) + np.array([40, 40, 255], np.float32) * 0.55 * flash
        dst = ov[py0 + sy0:py0 + sy1, px0 + sx0:px0 + sx1]
        dst[:] = (part * m + dst.astype(np.float32) * (1 - m)).astype(np.uint8)
    cv2.circle(ov, (cx, cy), int(r + ring / 2), col, ring, cv2.LINE_AA)
    cv2.circle(ov, (cx, cy), int(r + ring), (255, 255, 255), max(2, ring // 3), cv2.LINE_AA)
    roi[:] = cv2.addWeighted(ov, alpha, roi, 1 - alpha, 0)


def _caption_pick(f, p):
    from football import tags as TG
    from .geos import lang_of
    return TG.apply(_caption_pick0(f, p), "fights", lang_of(f))


def _caption_pick0(f, p):
    a, b = f["a"]["name"], f["b"]["name"]
    tag = lambda s: "".join(ch for ch in ascii_(s).title() if ch.isalnum())
    org = (f.get("org") or "MMA").lower().replace(" ", "")
    st = p.get("story") or {}
    if st.get("title") and st.get("description"):
        hs = [re.sub(r"[^\w]", "", str(h).lstrip("#")) for h in (st.get("hashtags") or [])]
        return {"title": st["title"][:95], "description": st["description"],
                "hashtags": [h for h in hs if h][:12] or [org, "mma", tag(a), tag(b)]}
    T = _T(f)
    return {"title": T["cap_title"].format(a=surname(a), b=surname(b), event=f.get("event") or "").strip(),
            "description": T["cap_desc"].format(pick=pick_text(f, p), basis=T["basis"].get(p["basis"], p["basis"]), a=a, b=b,
                                                pa=round(p["prob_a"] * 100), pb=round((1 - p["prob_a"]) * 100)),
            "hashtags": list(dict.fromkeys([org] + T["tags"][:3] + [tag(a), tag(b)] + T["tags"][3:]))}


# ================================================================ 1. PICK
def make_pick_video(f, p, out_path, voice=None, quality="std", seed=None, progress=None):
    T = _T(f)
    prog = progress or (lambda *_: None)
    rng = random.Random(seed if seed is not None else random.randrange(1 << 30))
    theme = rng.choice(THEMES)
    a, b = f["a"], f["b"]
    win = p["winner"]
    fav = a if p["prob_a"] >= 0.5 else b
    pf = round(max(p["prob_a"], 1 - p["prob_a"]) * 100)
    has_odds = bool((f.get("odds") or {}).get("a"))
    lines = [("intro", rng.choice(T["v_intro"]).format(a=a["name"], b=b["name"], event=f.get("event") or "Gala")),
             ("odds", rng.choice(T["v_odds"]).format(fav=fav["name"], p=pf) if has_odds or p["basis"] != "brak danych"
              else rng.choice(T["v_rec"]).format(a=surname(a["name"]), b=surname(b["name"]), ra=a.get("record") or "?", rb=b.get("record") or "?")),
             ("pick", rng.choice(T["v_pick"]).format(pick=pick_text(f, p))),
             ("cta", rng.choice(T["v_cta"]))]
    st = p.get("story") or {}
    if st.get("v_intro") and st.get("v_analysis") and st.get("v_pick"):      # живой текст от ИИ-агента
        lines = [("intro", st["v_intro"]), ("odds", st["v_analysis"]), ("pick", st["v_pick"]),
                 ("cta", st.get("v_cta") or rng.choice(T["v_cta"]))]
    from football import tags as _TG
    pc = _TG.cta_for(f.get("lang") or "pl")
    if pc:                                          # призыв: «ссылка на легального букмекера — в профиле канала»
        lines[-1] = ("cta", pc["voice"])
    reasons = [r for r in (st.get("reasons") or []) if r][:3]
    beats, clips, t = {}, [], 0.4
    for name, text in lines:
        beats[name] = t
        if voice:
            prog("Озвучка…", 0.05)
            c, d = _voice(voice, lang=(f.get('lang') or 'pl'), text=text)
            clips.append((t, c))
            t += d + (0.35 if name != "cta" else 0.2)
        else:
            t += {"intro": 3.0, "odds": 3.4 + 1.6 * len(reasons), "pick": 3.6, "cta": 2.6}[name]
    total = t + 1.0
    hook_end = min(beats["odds"], 2.4)
    es = ZL._esc
    L = _ass_head(STYLES)

    def ev(t0, t1, st, txt, layer=1):
        L.append(f"Dialogue: {layer},{ZL._ts(t0)},{ZL._ts(t1)},{st},,0,0,0,,{txt}")

    info = " · ".join(x for x in [(f.get("event") or f.get("org") or "").split(":")[0].strip(), f.get("when"), f.get("weight_pl")] if x)
    ev(0, total, "Pill", f"{{\\pos(540,170)\\fad(200,0)}}{es(info.upper())}", 2)
    ev(0.05, hook_end, "Hook", f"{{\\pos(540,330)\\fad(80,120)\\t(0,200,\\fscx112\\fscy112)\\t(200,380,\\fscx100\\fscy100)}}{es(st.get('hook') or rng.choice(T['hook']))}", 5)
    if reasons:                       # 3 причины прогноза — по одной, пока идёт разбор
        span = max(1.2, (beats["pick"] - beats["odds"]) / (len(reasons) + 0.5))
        for i, r_ in enumerate(reasons):
            t0 = beats["odds"] + 0.3 + i * span
            ev(t0, beats["pick"], "Small", f"{{\\pos(540,{262 + i * 62})\\fad(180,0)\\fs40}}{es('• ' + r_)}", 4)
    cards = {"a": 290, "b": 790}
    for side, fx in (("a", a), ("b", b)):
        x = cards[side]
        n1, n2 = _fit_name(fx["name"])
        t0 = 0.25 if side == "a" else 0.45
        ev(t0, total, "Name", f"{{\\pos({x},{930 if n2 else 960})\\fad(200,0)\\fs{46 if len(n1) > 11 else 52}}}{es(n1.upper())}", 3)
        if n2:
            ev(t0, total, "Name", f"{{\\pos({x},990)\\fad(200,0)\\fs{46 if len(n2) > 11 else 52}}}{es(n2.upper())}", 3)
        ev(t0, total, "Small", f"{{\\pos({x},1060)\\fad(200,0)}}{es((fx.get('country_pl') or fx.get('country') or '').upper())}", 3)
        ev(t0, total, "Lab", f"{{\\pos({x},1130)\\fad(200,0)}}{T['record']}", 3)
        ev(t0, total, "Rec", f"{{\\pos({x},1190)\\fad(200,0)}}{es(fx.get('record') or '—')}", 3)
    ev(0.6, total, "VS", "{\\pos(540,700)\\fad(150,0)\\t(0,180,\\fscx130\\fscy130)\\t(180,360,\\fscx100\\fscy100)}VS", 4)
    yb = 1330
    t_odds = beats["odds"]
    ev(t_odds, total, "Lab", f"{{\\pos(540,{yb - 60})\\fad(200,0)}}{T['chances'] if has_odds else T['chances_rec']}", 3)
    pa = round(p["prob_a"] * 100)
    ev(t_odds + 0.5, total, "Pct", f"{{\\pos(150,{yb + 42})\\fad(200,0)}}{pa}%", 4)
    ev(t_odds + 0.5, total, "Pct", f"{{\\pos(930,{yb + 42})\\fad(200,0)}}{100 - pa}%", 4)
    if has_odds:
        ev(t_odds + 0.6, total, "Small", f"{{\\pos(540,{yb + 125})\\fad(200,0)}}{es(T['odds'].format(a=f['odds']['a'], b=f['odds']['b']))}", 3)
    t_pick = beats["pick"]
    ev(t_pick, total, "Stamp", f"{{\\pos(540,1560)\\fad(80,0)\\t(0,160,\\fscx135\\fscy135)\\t(160,380,\\fscx100\\fscy100)}}{T['pick']}", 5)
    pt = pick_text(f, p)
    ev(t_pick + 0.35, total, "Pick", f"{{\\pos(540,1680)\\fad(200,0)\\fs{50 if len(pt) < 42 else 42}}}{es(pt)}", 5)
    if pc:
        ev(beats["cta"], total, "Cta", f"{{\\pos(540,1760)\\fad(200,0)}}{es(pc['screen'] + ((' • ' + pc['sub']) if pc['sub'] else ''))}", 4)
        if pc['small']:
            ev(beats["cta"], total, "Cta", f"{{\\pos(540,1840)\\fad(200,0)\\fs26}}{es(pc['small'])}", 4)
    else:
        ev(beats["cta"], total, "Cta", f"{{\\pos(540,1800)\\fad(200,0)}}{es(rng.choice(T['cta']))}", 4)

    tmp = tempfile.mkdtemp(prefix="fpick_")
    try:
        os.makedirs(os.path.join(tmp, "fonts"), exist_ok=True)
        ZL.copy_fonts(tmp)
        with open(os.path.join(tmp, "over.ass"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(L) + "\n")
        audio = beat(total, rng) * (0.45 if clips else 0.9)
        put(audio, 0.05, snd_whoosh(rng), 0.6)
        put(audio, 0.6, snd_hit(rng, True), 0.7)
        put(audio, t_pick, snd_hit(rng, True), 0.9)
        for t0, c in clips:
            put(audio, t0, c, 1.0)
        audio = audio / (np.max(np.abs(audio)) or 1) * 0.9
        ZL.write_wav(os.path.join(tmp, "a.wav"), audio)
        bg = _bg(theme, rng)
        pw = _writer(out_path, tmp, quality)
        n = int(total * FPS)
        lab = {"a": initials(a["name"]), "b": initials(b["name"])}
        from . import faces as FC
        fc = {"a": FC.get(a, log=prog), "b": FC.get(b, log=prog)}
        for k in range(n):
            t = k / FPS
            img = bg.copy()
            for side, col in (("a", RED), ("b", BLUE)):
                x = cards[side]
                t0 = 0.25 if side == "a" else 0.45
                if t < t0:
                    continue
                e = min(1.0, (t - t0) / 0.35)
                dx = int((1 - e) ** 2 * (-500 if side == "a" else 500))
                ov = img.copy()
                cv2.rectangle(ov, (x - 240 + dx, 470), (x + 240 + dx, 1240), (16, 14, 18), -1)
                cv2.rectangle(ov, (x - 240 + dx, 470), (x + 240 + dx, 482), col, -1)
                img = cv2.addWeighted(ov, 0.78 * e, img, 1 - 0.78 * e, 0)
                chosen = t >= t_pick and side == win
                dim = t >= t_pick and side != win
                r = 150 * (1 + (0.08 * min(1, (t - t_pick) / 0.3) if chosen else 0))
                _avatar(img, (x + dx, 700), r, col, lab[side], alpha=0.45 if dim else 1.0, glow=chosen, face=fc[side])
            if t >= t_odds + 0.2:
                e = min(1.0, (t - t_odds - 0.2) / 0.8)
                x0, x1, y0 = 250, 830, yb + 18
                cv2.rectangle(img, (x0, y0), (x1, y0 + 46), (30, 30, 34), -1, cv2.LINE_AA)
                split = int(x0 + (x1 - x0) * (0.5 + (p["prob_a"] - 0.5) * e))
                cv2.rectangle(img, (x0, y0), (split, y0 + 46), RED, -1)
                cv2.rectangle(img, (split, y0), (x1, y0 + 46), BLUE, -1)
                cv2.rectangle(img, (split - 3, y0 - 6), (split + 3, y0 + 52), (255, 255, 255), -1)
            if t >= t_pick:
                e = min(1.0, (t - t_pick) / 0.25)
                ov = img.copy()
                cv2.rectangle(ov, (60, 1480), (1020, 1740), (14, 14, 16), -1)
                img = cv2.addWeighted(ov, 0.75 * e, img, 1 - 0.75 * e, 0)
                cv2.rectangle(img, (60, 1480), (1020, 1740), RED if win == "a" else BLUE, int(3 + 4 * e), cv2.LINE_AA)
            pw.stdin.write(img.tobytes())
            if k % 30 == 0:
                prog(f"Рендер: {int(100 * k / n)}%", 0.1 + 0.88 * k / n)
        _finish(pw, out_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"file": out_path, "match": f"{a['name']} vs {b['name']}", "kind": "pick", "format_name": "Прогноз — карточки бойцов",
            "score": pick_text(f, p), "duration": round(total, 1), "voice": bool(clips), "caption": _caption_pick(f, p)}


# ================================================================ 2. BATTLE (залипалка)
OCT_C = (540, 1070)
OCT_R = 470


def _octagon(r, c=OCT_C):
    return np.array([(c[0] + r * math.cos(math.pi / 8 + i * math.pi / 4), c[1] + r * math.sin(math.pi / 8 + i * math.pi / 4))
                     for i in range(8)], np.int32)


def _plan(p, rng):
    """Сценарий боя: длительность раундов, момент финиша, кривые здоровья."""
    rt = rng.uniform(8.5, 10.0)                 # «минута» раунда на экране
    brk = 1.6
    rounds = 3                                   # в залипалке всегда показываем максимум 3 раунда
    method = p["method"]
    r_fin = min(rounds, p["round"]) if method != "dec" else rounds
    starts = [2.4 + i * (rt + brk) for i in range(rounds)]
    if method == "dec":
        t_fin = starts[-1] + rt
    else:
        t_fin = starts[r_fin - 1] + rt * rng.uniform(0.5, 0.85)
    return {"rt": rt, "brk": brk, "starts": starts, "r_fin": r_fin, "t_fin": t_fin, "method": method,
            "loser_end": 0.0 if method == "ko" else (rng.uniform(8, 16) if method == "sub" else rng.uniform(22, 38)),
            "winner_end": rng.uniform(38, 62) if method == "dec" else rng.uniform(45, 80)}


def make_battle_video(f, p, out_path, voice=None, quality="std", seed=None, progress=None):
    T = _T(f)
    prog = progress or (lambda *_: None)
    rng = random.Random(seed if seed is not None else random.randrange(1 << 30))
    theme = rng.choice(THEMES)
    a, b = f["a"], f["b"]
    win = p["winner"]
    lose = "b" if win == "a" else "a"
    plan = _plan(p, rng)
    starts, rt, t_fin = plan["starts"], plan["rt"], plan["t_fin"]
    # голос
    vb, clips = {}, []
    lines = [("intro", 0.3, rng.choice(T["v_b_intro"]).format(a=surname(a["name"]), b=surname(b["name"])))]
    for i, s in enumerate(starts[1:plan["r_fin"]] if plan["method"] != "dec" else starts[1:], start=2):
        lines.append((f"r{i}", s - 0.6, T["v_b_round"].format(n=i)))
    key = {"ko": "v_b_ko", "sub": "v_b_sub", "dec": "v_b_dec"}[plan["method"]]
    lines.append(("fin", t_fin + 0.9, rng.choice(T[key]).format(w=f[win]["name"], r=plan["r_fin"])))
    t_end_voice = t_fin + 4.5
    for name, t0, text in lines:
        if voice:
            prog("Озвучка…", 0.03)
            c, d = _voice(voice, lang=(f.get('lang') or 'pl'), text=text)
            clips.append((t0, c))
            vb[name] = (t0, t0 + d)
    cta_t = max(t_fin + 3.2, vb["fin"][1] + 0.2 if "fin" in vb else t_fin + 3.2)
    if voice:
        c, d = _voice(voice, lang=(f.get('lang') or 'pl'), text=T["v_b_cta"])
        clips.append((cta_t, c))
        t_end_voice = cta_t + d
    total = max(t_end_voice + 0.8, cta_t + 3.0)

    # ---- симуляция
    R = 110                    # крупнее — чтобы были видны лица бойцов
    pos = {"a": np.array([OCT_C[0] - 220.0, OCT_C[1] - 60.0]), "b": np.array([OCT_C[0] + 220.0, OCT_C[1] + 60.0])}
    vel = {"a": np.array([260.0, -140.0]), "b": np.array([-260.0, 150.0])}
    hp = {"a": 100.0, "b": 100.0}
    shown = {"a": 100.0, "b": 100.0}
    events, sparks, pops = [], [], []
    dt_ = 1 / FPS
    finished = False
    fin_frame_t = None
    last_hit = -9
    stuck = False
    frames_state = []
    hits_by = {"a": 0, "b": 0}
    n = int(total * FPS)
    for k in range(n):
        t = k / FPS
        in_round = any(s <= t < s + rt for s in starts) and t < t_fin + 0.01
        if not finished and in_round:
            prog_ = (t - starts[0]) / max(1e-3, t_fin - starts[0])
            sub = 2 if t > t_fin - 0.8 else 1
            for _ in range(sub):
                for s_ in ("a", "b"):
                    o = "b" if s_ == "a" else "a"
                    d = pos[o] - pos[s_]
                    dist = np.linalg.norm(d) + 1e-6
                    pull = 640 + 900 * max(0, prog_ - 0.85) / 0.15 if prog_ > 0.85 else 640
                    vel[s_] += d / dist * pull * dt_ / sub
                    sp = np.linalg.norm(vel[s_])
                    tgt = 520 + 110 * math.sin(t * 1.7 + (0 if s_ == "a" else 2))
                    vel[s_] *= (tgt / sp) ** 0.08
                    pos[s_] += vel[s_] * dt_ / sub
                    rc = pos[s_] - np.array(OCT_C)
                    rr = np.linalg.norm(rc)
                    lim = OCT_R * 0.92 - R
                    if rr > lim:
                        nrm = rc / rr
                        pos[s_] = np.array(OCT_C) + nrm * lim
                        vel[s_] -= 2 * np.dot(vel[s_], nrm) * nrm
                        vel[s_] += np.array([rng.uniform(-60, 60), rng.uniform(-60, 60)])
                d = pos["b"] - pos["a"]
                dist = np.linalg.norm(d)
                if dist < 2 * R:
                    nrm = d / (dist + 1e-6)
                    overlap = 2 * R - dist
                    pos["a"] -= nrm * overlap / 2
                    pos["b"] += nrm * overlap / 2
                    rv = np.dot(vel["a"] - vel["b"], nrm)
                    if rv > 0:
                        vel["a"] -= rv * nrm * 1.35          # отскок после удара, чтобы шары разлетались и снова сходились
                        vel["b"] += rv * nrm * 1.35
                        perp = np.array([-nrm[1], nrm[0]]) * rng.uniform(-160, 160)
                        vel["a"] += perp
                        vel["b"] -= perp
                    if t - last_hit > 0.22:
                        last_hit = t
                        # кто получает удар: тот, кто выше своей кривой здоровья
                        tl = max(0.0, min(1.0, (t - starts[0]) / (t_fin - starts[0])))
                        tgt_l = 100 - (100 - plan["loser_end"]) * tl ** 0.85
                        tgt_w = 100 - (100 - plan["winner_end"]) * tl
                        dl, dw = hp[lose] - tgt_l, hp[win] - tgt_w
                        victim = lose if (dl >= dw or rng.random() < 0.25) and rng.random() > 0.12 else win
                        need = max(dl if victim == lose else dw, 0)
                        dmg = max(3.0, min(24.0, need + rng.uniform(2, 7)))
                        if victim == lose and plan["method"] != "dec" and t >= t_fin - 0.35:
                            dmg = hp[lose] - (0 if plan["method"] == "ko" else plan["loser_end"])
                        dmg = min(dmg, hp[victim] - (0.5 if victim == win or plan["method"] == "dec" else 0))
                        if dmg > 0:
                            hp[victim] -= dmg
                            hits_by["b" if victim == "a" else "a"] += 1
                            big = dmg >= 12
                            hit_pt = (pos["a"] + pos["b"]) / 2
                            events.append((t, "hit", big))
                            pops.append([t, hit_pt.copy(), f"-{int(round(dmg))}", victim])
                            for _ in range(18 if big else 9):
                                ang = rng.uniform(0, 2 * math.pi)
                                spd = rng.uniform(200, 700 if big else 420)
                                sparks.append([hit_pt.copy(), np.array([math.cos(ang), math.sin(ang)]) * spd, t, rng.uniform(0.25, 0.6)])
                        if victim == lose and plan["method"] != "dec" and t >= t_fin - 0.35:
                            finished, fin_frame_t = True, t
        if not finished and plan["method"] != "dec" and t >= t_fin + 1.2:
            finished, fin_frame_t = True, t             # страховка: финиш без касания
            hp[lose] = 0 if plan["method"] == "ko" else plan["loser_end"]
        if not finished and plan["method"] == "dec" and t >= t_fin:
            finished, fin_frame_t = True, t
        if finished and plan["method"] == "sub" and not stuck:
            stuck = True
        for s_ in ("a", "b"):
            shown[s_] += (hp[s_] - shown[s_]) * 0.25
        frames_state.append((pos["a"].copy(), pos["b"].copy(), dict(shown), finished, dict(hits_by)))
        if finished and plan["method"] == "ko":
            vel[lose] *= 0.9
            pos[lose] += vel[lose] * dt_ * 0.3
        if finished and plan["method"] == "sub":       # захват: проигравший прижат к победителю
            d = pos[lose] - pos[win]
            dn = d / (np.linalg.norm(d) + 1e-6)
            pos[lose] += (pos[win] + dn * 2 * R * 0.9 - pos[lose]) * 0.25
    fin_t = fin_frame_t or t_fin
    for i, s in enumerate(starts):
        if s < fin_t:
            events.append((s - 0.05, "bell", False))
    events.append((fin_t, "bell", False))

    # ---- текст
    es = ZL._esc
    L = _ass_head(STYLES)

    def ev(t0, t1, st, txt, layer=1):
        L.append(f"Dialogue: {layer},{ZL._ts(t0)},{ZL._ts(t1)},{st},,0,0,0,,{txt}")

    evn = (f.get("event") or f.get("org") or "").split(":")[0].strip()
    info = " · ".join(x for x in [evn, f.get("weight_pl")] if x)
    ev(0, total, "Pill", f"{{\\pos(540,120)\\fad(200,0)}}{es((T['b_title'] + ' · ' + info).upper())}", 2)
    ev(0, total, "Hp", f"{{\\an4\\pos(60,215)}}{es(surname(a['name']).upper()[:14])}", 3)
    ev(0, total, "Hp", f"{{\\an6\\pos(1020,215)}}{es(surname(b['name']).upper()[:14])}", 3)
    for i, s in enumerate(starts):
        if s >= fin_t:
            break
        ev(s - 0.6, s + 1.1, "Big", f"{{\\pos(540,470)\\fad(100,200)\\fs110\\t(0,150,\\fscx120\\fscy120)\\t(150,300,\\fscx100\\fscy100)}}{T['round'].format(n=i + 1)}", 5)
        ev(s, min(s + rt, fin_t), "Small", f"{{\\pos(540,385)}}{T['round'].format(n=i + 1)}", 3)
    big = {"ko": rng.choice([T["ko"], T["tko"]]), "sub": T["sub"], "dec": T["dec"]}[plan["method"]]
    ev(fin_t, fin_t + 2.6, "Big", f"{{\\pos(540,1070)\\fad(60,200)\\fs{150 if plan['method'] != 'dec' else 84}\\t(0,180,\\fscx140\\fscy140)\\t(180,420,\\fscx100\\fscy100)}}{es(big)}", 6)
    t_card = fin_t + 2.4
    ev(starts[0], t_card - 0.2, "Lab", "{\\pos(540,1590)}" + T["hits"], 3)
    wn1, wn2 = _fit_name(f[win]["name"], 16)
    ev(t_card, total, "Lab", f"{{\\pos(540,1520)\\fad(200,0)}}{T['winner']}", 6)
    ev(t_card, total, "Stamp", f"{{\\pos(540,1610)\\fad(150,0)\\fs{96 if len(f[win]['name']) < 16 else 72}}}{es(f[win]['name'].upper())}", 6)
    ev(t_card + 0.3, total, "Pick", f"{{\\pos(540,1712)\\fad(200,0)}}{es(T['by'][plan['method']].format(r=plan['r_fin']))}", 6)
    from football import tags as _TG
    pc = _TG.cta_for(f.get("lang") or "pl")
    if pc:
        ev(t_card + 0.6, total, "Cta", f"{{\\pos(540,1770)\\fad(200,0)}}{es(pc['screen'])}", 6)
        if pc['small']:
            ev(t_card + 0.6, total, "Cta", f"{{\\pos(540,1845)\\fad(200,0)\\fs26}}{es(pc['small'])}", 6)
    else:
        ev(t_card + 0.6, total, "Cta", f"{{\\pos(540,1810)\\fad(200,0)}}{es(T['b_note'].format(event=f.get('event') or T['gala']))}", 6)

    tmp = tempfile.mkdtemp(prefix="fbattle_")
    try:
        os.makedirs(os.path.join(tmp, "fonts"), exist_ok=True)
        ZL.copy_fonts(tmp)
        with open(os.path.join(tmp, "over.ass"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(L) + "\n")
        audio = beat(total, rng) * (0.4 if clips else 0.8)
        for t0, kind, bigh in events:
            if kind == "hit":
                put(audio, t0, snd_hit(rng, bigh), 0.9 if bigh else 0.6)
            elif kind == "bell":
                put(audio, t0, snd_bell(), 0.8)
        put(audio, fin_t, snd_hit(rng, True), 1.2)
        for t0, c in clips:
            put(audio, t0, c, 1.0)
        audio = audio / (np.max(np.abs(audio)) or 1) * 0.9
        ZL.write_wav(os.path.join(tmp, "a.wav"), audio)
        bg = _bg(theme, rng)
        # октагон: пол, сетка, линии
        oct_out, oct_in = _octagon(OCT_R), _octagon(OCT_R * 0.92)
        ov = bg.copy()
        cv2.fillPoly(ov, [oct_out], (28, 28, 34), cv2.LINE_AA)
        bg = cv2.addWeighted(ov, 0.85, bg, 0.15, 0)
        cv2.fillPoly(bg, [oct_in], (42, 44, 52), cv2.LINE_AA)
        for rr in (0.35, 0.65):
            cv2.polylines(bg, [_octagon(OCT_R * rr)], True, (60, 62, 72), 2, cv2.LINE_AA)
        cv2.polylines(bg, [oct_out], True, theme["line"], 10, cv2.LINE_AA)
        cv2.polylines(bg, [oct_in], True, (90, 90, 100), 3, cv2.LINE_AA)
        logo = ascii_(f.get("org") or "MMA").upper()[:8]
        (tw, th), _ = cv2.getTextSize(logo, cv2.FONT_HERSHEY_DUPLEX, 3.2, 8)
        cv2.putText(bg, logo, (OCT_C[0] - tw // 2, OCT_C[1] + th // 2), cv2.FONT_HERSHEY_DUPLEX, 3.2, (54, 56, 66), 8, cv2.LINE_AA)
        lab = {"a": initials(a["name"]), "b": initials(b["name"])}
        from . import faces as FC
        fc = {"a": FC.get(a, log=prog), "b": FC.get(b, log=prog)}
        col = {"a": RED, "b": BLUE}
        pw = _writer(out_path, tmp, quality)
        shake = 0.0
        for k in range(n):
            t = k / FPS
            pa_, pb_, sh, fin, hb = frames_state[k]
            img = bg.copy()
            # тряска на сильных ударах
            for t0, kind, bigh in events:
                if kind == "hit" and bigh and 0 <= t - t0 < 0.02:
                    shake = 14
            shake *= 0.82
            # шары
            for s_, pp in (("a", pa_), ("b", pb_)):
                alpha = 1.0
                r = R
                if fin and s_ == lose and plan["method"] == "ko":
                    alpha = max(0.35, 1 - (t - fin_t) * 0.6)
                if fin and s_ == win:
                    r = R * (1 + 0.12 * min(1, (t - fin_t) / 0.5))
                if fin and plan["method"] == "sub" and s_ == lose:
                    r = R * (1 - 0.12 * abs(math.sin((t - fin_t) * 9))) if t - fin_t < 1.6 else R * 0.88
                fl = max([1 - (t - t0) / 0.18 for t0, _pt, _tx, vic in pops if vic == s_ and 0 <= t - t0 < 0.18] or [0])
                _avatar(img, pp, r, col[s_], lab[s_], alpha=alpha, glow=fin and s_ == win and t > fin_t + 0.4, face=fc[s_], flash=fl)
            # искры
            for sp_ in sparks:
                p0, v0, t0, life = sp_
                age = t - t0
                if 0 <= age < life:
                    q = p0 + v0 * age * (1 - age / life * 0.5)
                    rad = max(1, int(7 * (1 - age / life)))
                    cv2.circle(img, (int(q[0]), int(q[1])), rad, (120, 230, 255), -1, cv2.LINE_AA)
            # всплывающий урон
            for t0, pt, txt, vic in pops:
                age = t - t0
                if 0 <= age < 0.8:
                    y = int(pt[1] - 60 - age * 120)
                    sc = 1.6
                    (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_DUPLEX, sc, 4)
                    cv2.putText(img, txt, (int(pt[0]) - tw // 2, y), cv2.FONT_HERSHEY_DUPLEX, sc, (0, 0, 0), 9, cv2.LINE_AA)
                    cv2.putText(img, txt, (int(pt[0]) - tw // 2, y), cv2.FONT_HERSHEY_DUPLEX, sc, (60, 220, 255), 4, cv2.LINE_AA)
            # полоски здоровья
            for s_, x0, x1 in (("a", 60, 510), ("b", 570, 1020)):
                y0 = 250
                cv2.rectangle(img, (x0, y0), (x1, y0 + 44), (25, 25, 28), -1)
                frac = max(0.0, sh[s_]) / 100
                if s_ == "a":
                    cv2.rectangle(img, (x1 - int((x1 - x0) * frac), y0), (x1, y0 + 44), col[s_], -1)
                else:
                    cv2.rectangle(img, (x0, y0), (x0 + int((x1 - x0) * frac), y0 + 44), col[s_], -1)
                cv2.rectangle(img, (x0, y0), (x1, y0 + 44), (230, 230, 230), 3)
            # счётчик ударов
            if starts[0] <= t < t_card - 0.2:
                for s_, x in (("a", 330), ("b", 750)):
                    txt = str(hb[s_])
                    (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_DUPLEX, 3.0, 7)
                    cv2.circle(img, (x, 1700), 78, col[s_], -1, cv2.LINE_AA)
                    cv2.circle(img, (x, 1700), 78, (240, 240, 240), 4, cv2.LINE_AA)
                    cv2.putText(img, txt, (x - tw // 2, 1700 + th // 2), cv2.FONT_HERSHEY_DUPLEX, 3.0, (255, 255, 255), 7, cv2.LINE_AA)
            # перерыв между раундами — затемнение
            if any(s + rt <= t < s + rt + plan["brk"] for s in starts) and t < fin_t:
                img = cv2.addWeighted(img, 0.6, np.zeros_like(img), 0.4, 0)
            if fin and t > t_card - 0.2:
                e = min(1.0, (t - t_card + 0.2) / 0.3)
                ov = img.copy()
                cv2.rectangle(ov, (40, 1450), (1040, 1860), (12, 12, 14), -1)
                img = cv2.addWeighted(ov, 0.8 * e, img, 1 - 0.8 * e, 0)
                cv2.rectangle(img, (40, 1450), (1040, 1860), col[win], int(2 + 5 * e), cv2.LINE_AA)
            if shake > 1:
                M = np.float32([[1, 0, rng.uniform(-shake, shake)], [0, 1, rng.uniform(-shake, shake)]])
                img = cv2.warpAffine(img, M, (W, H), borderMode=cv2.BORDER_REFLECT)
            pw.stdin.write(img.tobytes())
            if k % 30 == 0:
                prog(f"Рендер боя: {int(100 * k / n)}%", 0.1 + 0.88 * k / n)
        _finish(pw, out_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cap = _caption_pick(f, p)
    cap["title"] = f"{surname(a['name'])} vs {surname(b['name'])}: {T['b_cap']} 🥊"
    return {"hits": hits_by, "file": out_path, "match": f"{a['name']} vs {b['name']}", "kind": "battle", "format_name": "Залипалка — бой шаров",
            "score": pick_text(f, p), "duration": round(total, 1), "voice": bool(clips), "caption": cap}


# ================================================================ 3. PROOF
def make_proof_video(it, stats_, out_path, voice=None, quality="std", seed=None, progress=None):
    prog = progress or (lambda *_: None)
    rng = random.Random(seed if seed is not None else random.randrange(1 << 30))
    theme = rng.choice(THEMES)
    f, p = it["fight"], it["pred"]
    T = _T(f)
    a, b = f["a"], f["b"]
    w = it["real"]["winner"]
    made = it["made_at"][:10]
    d_txt = f"{made[8:10]}.{made[5:7]}"
    kind = "p_exact" if it["status"] == "exact" else "p_hit"
    lines = [("intro", rng.choice(T["v_p_intro"]).format(a=surname(a["name"]), b=surname(b["name"]), d=d_txt)),
             ("pick", T["v_p_pick"].format(pick=pick_text(f, p))), ("real", T["v_p_real"].format(w=f[w]["name"])),
             ("verdict", rng.choice(T["v_" + kind])), ("rec", T["v_p_rec"].format(h=stats_["hits"], t=stats_["total"]))]
    beats, clips, t = {}, [], 0.4
    for name, text in lines:
        beats[name] = t
        if voice:
            c, d = _voice(voice, lang=(f.get('lang') or 'pl'), text=text)
            clips.append((t, c))
            t += d + 0.3
        else:
            t += 2.8
    total = t + 1.0
    es = ZL._esc
    L = _ass_head(STYLES)

    def ev(t0, t1, st, txt, layer=1):
        L.append(f"Dialogue: {layer},{ZL._ts(t0)},{ZL._ts(t1)},{st},,0,0,0,,{txt}")

    ev(0, total, "Hook", f"{{\\pos(540,230)\\fs76\\fad(200,0)}}{es(T['p_top'])}", 3)
    ev(0.2, total, "Pill", f"{{\\pos(540,360)\\fad(200,0)}}{es(T['p_made'].format(d=d_txt + '.' + made[:4]) + ' · ' + (f.get('event') or ''))}", 3)
    for side, x in (("a", 290), ("b", 790)):
        n1, n2 = _fit_name(f[side]["name"])
        ev(0.3, total, "Name", f"{{\\pos({x},{880 if n2 else 900})\\fad(200,0)\\fs48}}{es(n1.upper())}", 3)
        if n2:
            ev(0.3, total, "Name", f"{{\\pos({x},940)\\fad(200,0)\\fs48}}{es(n2.upper())}", 3)
    ev(beats["pick"], total, "Lab", f"{{\\pos(540,1080)\\fad(200,0)}}{T['pick']}", 3)
    ev(beats["pick"], total, "Pick", f"{{\\pos(540,1150)\\fad(200,0)\\fs46}}{es(pick_text(f, p))}", 3)
    ev(beats["real"], total, "Lab", f"{{\\pos(540,1270)\\fad(200,0)}}{T['p_real']}", 3)
    rm = (it["real"].get("method") or "")
    ev(beats["real"] + 0.3, total, "Pick", f"{{\\pos(540,1340)\\fad(150,0)\\fs50}}{es(f[w]['name'] + (' · ' + METHOD_PL[rm] if rm in METHOD_PL else ''))}", 3)
    ev(beats["verdict"], total, "Stamp", f"{{\\pos(540,1530)\\fad(80,0)\\t(0,160,\\fscx140\\fscy140)\\t(160,380,\\fscx100\\fscy100)}}{T[kind]}", 5)
    ev(beats["rec"], total, "Cta", f"{{\\pos(540,1720)\\fad(200,0)}}{es(T['p_rec'].format(h=stats_['hits'], t=stats_['total']))}", 4)
    from football import tags as _TG
    pc = _TG.cta_for(it.get("lang") or "pl")
    if pc:
        ev(beats["rec"] + 0.4, total, "Cta", f"{{\\pos(540,1800)\\fad(200,0)}}{es(pc['screen'])}", 4)
        if pc['small']:
            ev(beats["rec"] + 0.4, total, "Cta", f"{{\\pos(540,1865)\\fad(200,0)\\fs24}}{es(pc['small'])}", 4)
    tmp = tempfile.mkdtemp(prefix="fproof_")
    try:
        os.makedirs(os.path.join(tmp, "fonts"), exist_ok=True)
        ZL.copy_fonts(tmp)
        with open(os.path.join(tmp, "over.ass"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(L) + "\n")
        audio = beat(total, rng) * (0.4 if clips else 0.9)
        put(audio, beats["verdict"], snd_bell(), 0.9)
        for t0, c in clips:
            put(audio, t0, c, 1.0)
        audio = audio / (np.max(np.abs(audio)) or 1) * 0.9
        ZL.write_wav(os.path.join(tmp, "a.wav"), audio)
        bg = _bg(theme, rng)
        pw = _writer(out_path, tmp, quality)
        n = int(total * FPS)
        lab = {"a": initials(a["name"]), "b": initials(b["name"])}
        from . import faces as FC
        fc = {"a": FC.get(a, log=prog), "b": FC.get(b, log=prog)}
        for k in range(n):
            t = k / FPS
            img = bg.copy()
            for side, x, col in (("a", 290, RED), ("b", 790, BLUE)):
                after = t >= beats["real"] + 0.3
                _avatar(img, (x, 620), 150 * (1.08 if after and side == w else 1), col, lab[side],
                        alpha=0.4 if after and side != w else 1.0, glow=after and side == w, face=fc[side])
            if t >= beats["verdict"]:
                e = min(1.0, (t - beats["verdict"]) / 0.25)
                cv2.rectangle(img, (70, 1440), (1010, 1620), (60, 200, 60), int(2 + 6 * e), cv2.LINE_AA)
            pw.stdin.write(img.tobytes())
            if k % 30 == 0:
                prog(f"Рендер подтверждения: {int(100 * k / n)}%", 0.1 + 0.88 * k / n)
        _finish(pw, out_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cap = {"title": T["p_cap_title"].format(a=surname(a["name"]), b=surname(b["name"])),
           "description": T["p_cap_desc"].format(d=d_txt, pick=pick_text(f, p), w=f[w]["name"], h=stats_["hits"], t=stats_["total"]),
           "hashtags": [(f.get("org") or "mma").lower().replace(" ", "")] + T["p_tags"]}
    from football import tags as TG
    TG.apply(cap, "fights", f.get("lang") or "pl")
    return {"file": out_path, "match": f"{a['name']} vs {b['name']}", "kind": "proof", "score": f[w]["name"],
            "duration": round(total, 1), "voice": bool(clips), "caption": cap}
