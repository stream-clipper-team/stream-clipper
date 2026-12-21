"""Агент прогноза боя.

Главный сигнал — коэффициенты букмекеров (перевожу в вероятности без маржи). Если коэффициентов нет —
по рекорду бойцов (процент побед, сглаженный). Способ победы и раунд — по весовой категории и перевесу:
в тяжёлых весах и при явном фаворите чаще досрочно, у лёгких и женщин — чаще решение судей.
"""
import hashlib
import random


def _rec(r):
    try:
        w, l, *d = [int(x) for x in str(r or "").split("-")]
        return w, l
    except Exception:
        return None


def probs(f):
    o = f.get("odds") or {}
    if o.get("a") and o.get("b"):
        pa, pb = 1 / float(o["a"]), 1 / float(o["b"])
        return pa / (pa + pb), "kursy bukmacherów"
    ra, rb = _rec(f["a"].get("record")), _rec(f["b"].get("record"))
    if ra and rb:
        wa = (ra[0] + 2) / (sum(ra) + 4)
        wb = (rb[0] + 2) / (sum(rb) + 4)
        exp = min(1.0, (sum(ra) + 1) / (sum(rb) + 1)) * 0.03 if sum(ra) > sum(rb) else -min(1.0, (sum(rb) + 1) / (sum(ra) + 1)) * 0.03
        p = 0.5 + (wa - wb) * 0.9 + exp
        return max(0.2, min(0.8, p)), "bilans walk"
    return 0.5, "brak danych"


def predict(f, pick=None, method=None, rnd=None):
    """pick: None/'auto' | 'a' | 'b'; method: None/'auto' | 'ko' | 'sub' | 'dec'; rnd: номер раунда или None."""
    pa, basis = probs(f)
    win = pick if pick in ("a", "b") else ("a" if pa >= 0.5 else "b")
    pw = pa if win == "a" else 1 - pa
    seed = int(hashlib.md5((f.get("id") or f["a"]["name"] + f["b"]["name"]).encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    w = (f.get("weight") or "").lower()
    if "heavy" in w or "ciężk" in w:
        ko, sub = 0.55, 0.12
    elif "women" in w or "kobiet" in w or "fly" in w or "straw" in w or "musz" in w or "słomk" in w:
        ko, sub = 0.22, 0.2
    elif "bantam" in w or "feather" in w or "kogu" in w or "piórk" in w:
        ko, sub = 0.32, 0.2
    else:
        ko, sub = 0.4, 0.18
    if f.get("org", "").upper().startswith(("FAME", "PRIME", "CLOUT", "HIGH")):
        ko, sub = 0.6, 0.1      # фрик-файты почти всегда заканчиваются досрочно
    if f.get("sport") == "boxing":
        ko, sub = 0.5, 0.0
    if pw > 0.72:
        ko, sub = ko + 0.1, sub + 0.05
    if method not in ("ko", "sub", "dec"):
        x = rng.random()
        method = "ko" if x < ko else "sub" if x < ko + sub else "dec"
    rounds = int(f.get("rounds") or 3)
    if method == "dec":
        rnd_ = rounds
    else:
        rnd_ = int(rnd) if rnd else rng.choice([1, 1, 2, 2, 3] if rounds >= 3 else [1, 2])
        rnd_ = max(1, min(rounds, rnd_))
    conf = "wysoka" if pw >= 0.7 else "średnia" if pw >= 0.57 else "niska"
    return {"winner": win, "prob": round(pw, 3), "prob_a": round(pa, 3), "method": method, "round": rnd_, "rounds": rounds,
            "basis": basis, "confidence": conf}


METHOD_PL = {"ko": "KO/TKO", "sub": "poddanie", "dec": "decyzja sędziów"}
METHOD_RU = {"ko": "нокаут", "sub": "болевой/удушающий", "dec": "решение судей"}


def pick_text(f, p):
    w = f[p["winner"]]["name"]
    lang = f.get("lang") or "pl"
    if lang == "pt":
        if p["method"] == "dec":
            return f"{w} por decisão dos juízes"
        return f"{w} por {'nocaute' if p['method'] == 'ko' else 'finalização'} no {p['round']}º round"
    if p["method"] == "dec":
        return f"{w} przez decyzję sędziów"
    return f"{w} przez {METHOD_PL[p['method']]} w {p['round']}. rundzie"
