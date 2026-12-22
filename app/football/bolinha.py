"""«A Bolinha Decide» — несколько матчей тура в одном залипательном ролике.

Шарики всех команд (по два на матч) падают по длинной неоновой трассе: поле штырьков, ряды
с лунками «GOL» / «FORA», наклонные рампы, вращающиеся крестовины («moinho»), отбойники.
Шарик прошёл через лунку «GOL» — гол его команде. Сверху табло тура с минутой матча,
снизу комментарии, в конце — карточка «A Bolinha decidiu» с итогами и призыв написать свой счёт.

Счёт может быть честным (как решит физика) или заданным (прогноз агента / свой): тогда перед
каждым рядом лунок шарик слегка «подруливает» к нужной лунке, а ролик пересчитывается с новыми
случайностями, пока физика не даст нужный итог. В ролик попадает только просчитанный вариант.
"""
from __future__ import annotations

import math
import os
import random
import shutil
import tempfile

import numpy as np
import cv2

from . import zalip as Z

W, H = 1080, 1920
FPS = 30
SUB = 8                      # шагов физики на кадр
DT = 1.0 / (FPS * SUB)
G = 1150.0
R_BALL = 21
PANEL_H = 330                # табло сверху
WALL_L, WALL_R = 46, W - 46

# ----------------------------------------------------------------------------------------------
TXT = {
    "pt": {
        "title": "A BOLINHA DECIDE", "decided": "A BOLINHA DECIDIU",
        "rule_a": "PASSOU NO", "rule_b": "= GOL DO TIME", "go": "VALENDO!", "goal": "GOL!",
        "intro": "{n} bolinhas, {m} jogos{lg}. Passou no gol, é gol!",
        "h1": "1º TEMPO", "h2": "2º TEMPO", "extra": "ACRÉSCIMOS",
        "first": ["Gol do {t}! Saiu na frente!", "{t} abre o placar!", "É do {t}! Primeiro gol!"],
        "equal": ["{t} empata!", "Deixa tudo igual o {t}!", "Empate! {t} reage!"],
        "ahead": ["{t} vira o jogo!", "Virada do {t}!"],
        "more": ["{t} amplia!", "Mais um do {t}!", "{t} não para!"],
        "multi": ["Gol pra todo lado!", "Chuva de gols!"],
        "ramps": ["Tá embolado, tá embolado!", "Tudo junto e misturado!"],
        "spin": ["Cuidado com o moinho!", "Olha o moinho!"],
        "bump": ["Pinball liberado!", "Bate e volta!"],
        "pegs2": ["Começa o segundo tempo!", "Bola rolando no segundo tempo!"],
        "extra_cap": ["Acréscimos! Agora é tudo ou nada!", "Acréscimos! Última chance!"],
        "late_eq": "{t} empata no finalzinho!", "late_win": "{t} decide no finalzinho!",
        "zebra_cap": "Zebra do {t}!", "tag_zebra": "ZEBRA!", "tag_late": "NO FINALZINHO!",
        "cta1": "E VOCÊ? CONCORDA", "cta2": "COM A BOLINHA?", "cta3": "CRAVA TEU PLACAR AQUI",
        "x": "x", "out": "FORA",
    },
    "en": {
        "title": "THE BALL DECIDES", "decided": "THE BALL HAS DECIDED",
        "rule_a": "THROUGH", "rule_b": "= TEAM SCORES", "go": "GO!", "goal": "GOAL!",
        "intro": "{n} balls, {m} matches{lg}. Through the goal means a goal!",
        "h1": "1ST HALF", "h2": "2ND HALF", "extra": "STOPPAGE",
        "first": ["{t} scores first!", "{t} opens the scoring!"], "equal": ["{t} equalizes!", "{t} levels it!"],
        "ahead": ["{t} turns it around!"], "more": ["{t} extends the lead!", "Another one for {t}!"],
        "multi": ["Goals everywhere!"], "ramps": ["It's a scramble!"], "spin": ["Watch out for the windmill!"],
        "bump": ["Pinball time!"], "pegs2": ["Second half underway!"], "extra_cap": ["Stoppage time! All or nothing!"],
        "late_eq": "{t} equalizes at the death!", "late_win": "{t} wins it at the death!",
        "zebra_cap": "Upset by {t}!", "tag_zebra": "UPSET!", "tag_late": "LATE DRAMA!",
        "cta1": "DO YOU AGREE", "cta2": "WITH THE BALL?", "cta3": "DROP YOUR SCORE HERE", "x": "x", "out": "OUT",
    },
    "ru": {
        "title": "РЕШАЕТ ШАРИК", "decided": "ШАРИК РЕШИЛ",
        "rule_a": "ПРОШЁЛ В", "rule_b": "= ГОЛ КОМАНДЫ", "go": "ПОЕХАЛИ!", "goal": "ГОЛ!",
        "intro": "{n} шариков, {m} матча{lg}. Прошёл в «гол» — это гол!",
        "h1": "1-Й ТАЙМ", "h2": "2-Й ТАЙМ", "extra": "КОМПЕНСАЦИЯ",
        "first": ["Гол! {t} открывает счёт!", "{t} выходит вперёд!"], "equal": ["{t} сравнивает!", "Ничья! {t} отыгрывается!"],
        "ahead": ["{t} разворачивает игру!"], "more": ["{t} увеличивает отрыв!", "Ещё один у {t}!"],
        "multi": ["Голы сыплются отовсюду!"], "ramps": ["Всё смешалось!"], "spin": ["Осторожно, мельница!"],
        "bump": ["Пинбол!"], "pegs2": ["Начинается второй тайм!"], "extra_cap": ["Компенсация! Всё или ничего!"],
        "late_eq": "{t} спасается в концовке!", "late_win": "{t} вырывает победу в концовке!",
        "zebra_cap": "Сенсация от {t}!", "tag_zebra": "СЕНСАЦИЯ!", "tag_late": "В КОНЦОВКЕ!",
        "cta1": "А ТЫ СОГЛАСЕН", "cta2": "С ШАРИКОМ?", "cta3": "ПИШИ СВОЙ СЧЁТ ТУТ", "x": "x", "out": "МИМО",
    },
}

THEMES = [
    {"name": "neon azul", "bg": (40, 18, 10), "bg2": (16, 8, 4), "grid": (70, 40, 22), "line": (255, 210, 90), "spin": (40, 170, 255),
     "bump": (220, 90, 255), "peg": (255, 255, 255)},
    {"name": "neon rosa", "bg": (45, 12, 34), "bg2": (16, 4, 12), "grid": (80, 30, 64), "line": (230, 110, 255), "spin": (60, 230, 255),
     "bump": (120, 255, 160), "peg": (255, 240, 255)},
    {"name": "neon verde", "bg": (22, 30, 10), "bg2": (6, 12, 4), "grid": (40, 64, 24), "line": (140, 255, 120), "spin": (40, 200, 255),
     "bump": (255, 120, 220), "peg": (240, 255, 240)},
    {"name": "neon laranja", "bg": (18, 16, 36), "bg2": (6, 6, 14), "grid": (34, 34, 70), "line": (60, 180, 255), "spin": (255, 220, 80),
     "bump": (255, 110, 200), "peg": (240, 250, 255)},
]  # BGR


# ================================================================================================
#                                          ТРАССА
# ================================================================================================
class Course:
    def __init__(self, rng: random.Random, n_balls: int, theme: dict):
        self.rng = rng
        self.th = theme
        self.segs = []          # (x1, y1, x2, y2, thick, e, kind)
        self.circles = []       # (x, y, r, e, kind)  kind: peg | bump
        self.spinners = []      # (cx, cy, L, w, phase)
        self.rows = []          # ряды лунок: {"gate": y, "top": y, "slots": [(x0, x1, is_goal)], "minute": m}
        self.labels = []        # (text, x, y, size, color)
        self.events = []        # (y, kind) — места, где сменяется комментарий
        self.marks = []         # (y, minute) — минута матча по высоте трассы
        self.n = n_balls
        self.y = 0.0
        self.obst_end = 0.0
        self._build()

    # --- детали ---
    def seg(self, x1, y1, x2, y2, thick=7, e=0.32, kind="line"):
        self.segs.append((x1, y1, x2, y2, thick, e, kind))

    def walls(self, y0, y1):
        self.seg(WALL_L, y0, WALL_L, y1, 8, 0.45, "wall")
        self.seg(WALL_R, y0, WALL_R, y1, 8, 0.45, "wall")

    def start(self):
        y0 = self.y
        self.start_y = y0 + 760
        xs = np.linspace(WALL_L + 70, WALL_R - 70, self.n)
        self.start_x = [float(x) for x in xs]
        self.y += 860
        self.walls(y0, self.y)
        self.obst_end = self.y

    def pegs(self, label=None, rows=None):
        rng = self.rng
        y0 = self.y
        rows = rows or rng.randint(9, 11)
        dx = rng.choice([108, 116, 124])
        dy = rng.choice([88, 96])
        for i in range(rows):
            off = dx / 2 if i % 2 else 0
            x = WALL_L + 40 + off
            while x < WALL_R - 30:
                self.circles.append((x, y0 + 60 + i * dy, 7, 0.5, "peg"))
                x += dx
        if label:
            self.labels.append((label, W / 2, y0 + 20, 44, "faint"))
        self.y += 60 + rows * dy + 40
        self.walls(y0, self.y)

    def goal_row(self):
        rng = self.rng
        if self.y - self.obst_end < 300:        # после препятствия — короткий подход из штырьков
            self.pegs(rows=4)
        y0 = self.y
        k = rng.choice([6, 7])
        xs = np.linspace(WALL_L, WALL_R, k + 1)
        n_goal = 2 if k == 6 else rng.choice([2, 3])
        goals = sorted(rng.sample(range(k), n_goal))
        slots = []
        top, gate = y0 + 40, y0 + 210
        for i in range(k):
            slots.append((float(xs[i]), float(xs[i + 1]), i in goals))
        for x in xs[1:-1]:
            self.seg(float(x), top, float(x), gate, 6, 0.35, "div")
        for (a, b, g) in slots:
            self.labels.append(("GOL" if g else "OUT", (a + b) / 2, (top + gate) / 2 - 40, 36 if g else 24, "goal" if g else "out"))
        self.rows.append({"top": top, "gate": gate, "slots": slots, "steer": max(top - 700, self.obst_end + 30)})
        self.obst_end = gate + 40
        self.y = gate + 120
        self.walls(y0, self.y)

    def ramps(self):
        rng = self.rng
        y0 = self.y
        self.events.append((y0, "ramps"))
        n = rng.randint(3, 4)
        gap = rng.choice([130, 150])
        slope = rng.uniform(0.36, 0.46)
        side = rng.choice([0, 1])
        y = y0 + 80
        for i in range(n):
            if side == 0:
                x1, x2 = WALL_L, WALL_R - gap
                self.seg(x1, y, x2, y + (x2 - x1) * slope, 8, 0.25, "ramp")
            else:
                x1, x2 = WALL_L + gap, WALL_R
                self.seg(x2, y, x1, y + (x2 - x1) * slope, 8, 0.25, "ramp")
            y += (WALL_R - WALL_L - gap) * slope + 130
            side ^= 1
        self.y = y + 160
        self.walls(y0, self.y)
        self.obst_end = self.y

    def spinners_block(self):
        rng = self.rng
        y0 = self.y
        self.events.append((y0, "spin"))
        L = rng.choice([150, 170])
        cy = y0 + 260
        w = rng.uniform(1.8, 2.6)
        self.spinners.append((W * 0.31, cy, L, w, rng.uniform(0, math.pi)))
        self.spinners.append((W * 0.69, cy, L, -w, rng.uniform(0, math.pi)))
        # штырьки по краям, чтобы шарики не проскакивали вдоль стен
        for x in (WALL_L + 40, WALL_R - 40):
            self.circles.append((x, cy - 120, 8, 0.5, "peg"))
            self.circles.append((x, cy + 120, 8, 0.5, "peg"))
        self.y = cy + L + 160
        self.walls(y0, self.y)
        self.obst_end = self.y

    def bumpers(self, label=None):
        rng = self.rng
        y0 = self.y
        self.events.append((y0, "bump"))
        if label:
            self.labels.append((label, W / 2, y0 + 20, 44, "faint"))
        pts = []
        tries = 0
        while len(pts) < rng.randint(6, 8) and tries < 400:
            tries += 1
            p = (rng.uniform(WALL_L + 90, WALL_R - 90), rng.uniform(y0 + 120, y0 + 620))
            if all(math.hypot(p[0] - q[0], p[1] - q[1]) > 150 for q in pts):
                pts.append(p)
        for x, y in pts:
            self.circles.append((x, y, 24, 1.0, "bump"))
        self.y = y0 + 720
        self.walls(y0, self.y)
        self.obst_end = self.y

    def funnel(self):
        y0 = self.y
        self.events.append((y0, "end"))
        mid = W / 2
        self.seg(WALL_L, y0 + 40, mid - 46, y0 + 460, 8, 0.25, "ramp")
        self.seg(WALL_R, y0 + 40, mid + 46, y0 + 460, 8, 0.25, "ramp")
        self.seg(mid - 46, y0 + 460, mid - 46, y0 + 1500, 7, 0.3, "wall")
        self.seg(mid + 46, y0 + 460, mid + 46, y0 + 1500, 7, 0.3, "wall")
        self.end_y = y0 + 520
        self.walls(y0, y0 + 60)
        self.y = y0 + 1500

    def _build(self):
        rng = self.rng
        T = _CUR_T
        self.start()
        self.marks.append((self.y, 0))
        # 1º тайм
        self.pegs(T["h1"])
        self.goal_row()
        self.marks.append((self.y, 18))
        pool = ["ramps", "spin", "bump"]
        mids = []
        while len(mids) < 4:
            c_ = rng.choice(pool)
            if not mids or mids[-1] != c_:
                mids.append(c_)
        run = lambda k: getattr(self, {"ramps": "ramps", "spin": "spinners_block", "bump": "bumpers"}[k])()
        run(mids[0])
        self.goal_row()
        run(mids[1])
        self.marks.append((self.y, 45))
        # 2º тайм
        self.events.append((self.y, "pegs2"))
        self.pegs(T["h2"], rows=rng.randint(8, 10))
        self.goal_row()
        self.marks.append((self.y, 64))
        run(mids[2])
        self.goal_row()
        self.marks.append((self.y, 90))
        # компенсация
        self.events.append((self.y, "extra"))
        if mids[3] == "bump":
            self.bumpers(T["extra"])
        else:
            self.labels.append((T["extra"], W / 2, self.y + 20, 44, "faint"))
            run(mids[3])
        self.pegs(rows=6)
        self.goal_row()
        self.marks.append((self.y, 97))
        self.funnel()
        self.total_h = self.y
        self._arrays()

    def _arrays(self):
        s = np.array([x[:6] for x in self.segs], np.float64)
        self.sA = s[:, 0:2]
        self.sB = s[:, 2:4]
        self.sT = s[:, 4]
        self.sE = s[:, 5]
        self.sYmin = np.minimum(s[:, 1], s[:, 3]) - s[:, 4] - 40
        self.sYmax = np.maximum(s[:, 1], s[:, 3]) + s[:, 4] + 40
        c = np.array([x[:4] for x in self.circles], np.float64) if self.circles else np.zeros((0, 4))
        self.cP, self.cR, self.cE = c[:, 0:2], c[:, 2], c[:, 3]
        self.cBump = np.array([x[4] == "bump" for x in self.circles], bool)

    def minute_at(self, y):
        ys = [m[0] for m in self.marks]
        ms = [m[1] for m in self.marks]
        return float(np.interp(y, ys, ms))

    def spin_segs(self, t):
        out = []
        for cx, cy, L, w, ph in self.spinners:
            a = ph + w * t
            for k in range(2):
                ang = a + k * math.pi / 2
                dx, dy = math.cos(ang) * L, math.sin(ang) * L
                out.append((cx - dx, cy - dy, cx + dx, cy + dy, cx, cy, w))
        return out


_CUR_T = TXT["pt"]


# ================================================================================================
#                                          ФИЗИКА
# ================================================================================================
class Sim:
    def __init__(self, course: Course, rng: random.Random, plan=None):
        self.c = course
        self.rng = rng
        n = course.n
        self.P = np.array([[x, course.start_y] for x in course.start_x], np.float64)
        self.V = np.zeros((n, 2))
        self.held = True
        self.t = 0.0
        self.still = np.zeros(n)
        self.scored = [set() for _ in range(n)]      # ряды, где шарик уже забил
        self.plan = plan                              # plan[ball] = set(rows) где должен забить (или None)
        self.target_slot = {}                         # (ball, row) -> x
        self.events = []                              # (t, ("peg"|"wall"|"hit", сила))
        self.goals = []                               # (t, ball, row, x, y)
        self.done_t = None

    def release(self):
        self.held = False
        for i in range(len(self.V)):
            self.V[i] = (self.rng.uniform(-60, 60), self.rng.uniform(0, 40))

    def _steer(self, i, acc):
        if self.plan is None:
            return
        x, y = self.P[i]
        for r, row in enumerate(self.c.rows):
            if row["steer"] < y < row["top"] + 10:
                key = (i, r)
                if key not in self.target_slot:
                    want_goal = r in self.plan[i]
                    cands = [s for s in row["slots"] if s[2] == want_goal]
                    best = min(cands, key=lambda s: abs((s[0] + s[1]) / 2 - x))
                    self.target_slot[key] = (best[0] + best[1]) / 2
                tx = self.target_slot[key]
                k = min(1.0, (y - row["steer"]) / 200)
                acc[0] += float(np.clip((tx - x) * 14.0, -1500, 1500)) * k
                if y > row["top"] - 260:            # у самого ряда гасим лишний боковой разгон
                    self.V[i, 0] = self.V[i, 0] * 0.96 + (tx - x) * 0.04 * 4
                return

    def step(self):
        c = self.c
        P, V = self.P, self.V
        n = len(P)
        t = self.t
        if self.held:
            self.t += DT
            return
        prevY = P[:, 1].copy()
        acc = np.zeros((n, 2))
        acc[:, 1] = G
        for i in range(n):
            self._steer(i, acc[i])
        V += acc * DT
        sp = np.hypot(V[:, 0], V[:, 1])
        cap = 980.0
        k = np.where(sp > cap, cap / np.maximum(sp, 1e-6), 1.0)
        V *= k[:, None]
        P += V * DT
        r = R_BALL
        y_lo, y_hi = P[:, 1].min() - 60, P[:, 1].max() + 60
        # --- отрезки (неподвижные + крестовины) ---
        m = (c.sYmax >= y_lo) & (c.sYmin <= y_hi)
        A, B, T, E = c.sA[m], c.sB[m], c.sT[m], c.sE[m]
        SV = np.zeros_like(A)
        sp_segs = c.spin_segs(t)
        if sp_segs:
            ss = np.array(sp_segs)
            near = (ss[:, 5] > y_lo - 200) & (ss[:, 5] < y_hi + 200)
            ss = ss[near]
            if len(ss):
                A = np.vstack([A, ss[:, 0:2]])
                B = np.vstack([B, ss[:, 2:4]])
                T = np.concatenate([T, np.full(len(ss), 9.0)])
                E = np.concatenate([E, np.full(len(ss), 0.5)])
                SV = np.vstack([SV, np.zeros((len(ss), 2))])
                spin_c = ss[:, 4:6]
                spin_w = ss[:, 6]
        else:
            ss = np.zeros((0, 7))
        if len(A):
            AB = B - A
            L2 = np.maximum((AB ** 2).sum(1), 1e-9)
            AP = P[:, None, :] - A[None, :, :]
            tt = np.clip((AP * AB[None]).sum(2) / L2[None], 0, 1)
            C = A[None] + tt[..., None] * AB[None]
            D = P[:, None, :] - C
            dist = np.hypot(D[..., 0], D[..., 1])
            pen = r + T[None] - dist
            hit = pen > 0
            if hit.any():
                for i, j in zip(*np.nonzero(hit)):
                    d = dist[i, j]
                    nrm = D[i, j] / d if d > 1e-6 else np.array([0.0, -1.0])
                    P[i] += nrm * pen[i, j]
                    vs = np.zeros(2)
                    js = j - (len(A) - len(ss))
                    if js >= 0:
                        cx, cy = spin_c[js]
                        w = spin_w[js]
                        q = C[i, j]
                        vs = np.array([-(q[1] - cy) * w, (q[0] - cx) * w])
                    rel = V[i] - vs
                    vn = rel @ nrm
                    if vn < 0:
                        e = E[j]
                        rel = rel - (1 + e) * vn * nrm
                        tng = rel - (rel @ nrm) * nrm
                        rel = rel - tng * 0.0015
                        V[i] = rel + vs
                        if -vn > 160:
                            self.events.append((t, ("wall", min(1.0, -vn / 900))))
        # --- круги (штырьки, отбойники) ---
        if len(c.cP):
            mc = (c.cP[:, 1] > y_lo - 40) & (c.cP[:, 1] < y_hi + 40)
            if mc.any():
                CP, CR, CE, CB = c.cP[mc], c.cR[mc], c.cE[mc], c.cBump[mc]
                D = P[:, None, :] - CP[None]
                dist = np.hypot(D[..., 0], D[..., 1])
                pen = r + CR[None] - dist
                for i, j in zip(*np.nonzero(pen > 0)):
                    d = max(dist[i, j], 1e-6)
                    nrm = D[i, j] / d
                    P[i] += nrm * pen[i, j]
                    vn = V[i] @ nrm
                    if vn < 0:
                        if CB[j]:
                            V[i] = V[i] - vn * nrm + nrm * max(-vn * 1.05, 620)
                            self.events.append((t, ("hit", 0.9)))
                        else:
                            V[i] = V[i] - (1 + CE[j]) * vn * nrm
                            V[i, 0] += self.rng.uniform(-14, 14)
                            if -vn > 120:
                                self.events.append((t, ("peg", min(1.0, -vn / 800))))
        # --- шарик о шарик ---
        for a in range(n):
            for b in range(a + 1, n):
                d = P[b] - P[a]
                dd = math.hypot(d[0], d[1])
                if dd < 2 * r and dd > 1e-6:
                    nrm = d / dd
                    ov = 2 * r - dd
                    P[a] -= nrm * ov / 2
                    P[b] += nrm * ov / 2
                    rv = (V[b] - V[a]) @ nrm
                    if rv < 0:
                        imp = -(1 + 0.55) * rv / 2
                        V[a] -= imp * nrm
                        V[b] += imp * nrm
        # --- голы ---
        for ri, row in enumerate(c.rows):
            g = row["gate"]
            cross = (prevY < g) & (P[:, 1] >= g)
            for i in np.nonzero(cross)[0]:
                if ri in self.scored[i]:
                    continue
                x = P[i, 0]
                for a_, b_, isg in row["slots"]:
                    if a_ <= x < b_ and isg:
                        self.scored[i].add(ri)
                        self.goals.append((t, int(i), ri, float(x), float(g)))
                        break
        # --- застрял → лёгкий толчок ---
        spd = np.hypot(V[:, 0], V[:, 1])
        self.still = np.where(spd < 30, self.still + DT, 0)
        for i in np.nonzero(self.still > 0.8)[0]:
            V[i] += (self.rng.uniform(-220, 220), -self.rng.uniform(80, 200))
            self.still[i] = 0
        self.t += DT

    def catch_up(self, cam_y):
        """Отставшие (выше кадра) догоняют, чтобы никто не терялся надолго."""
        top = cam_y + PANEL_H
        for i in range(len(self.P)):
            if self.P[i, 1] < top - 40:
                self.V[i, 1] = max(self.V[i, 1], 500 + (top - self.P[i, 1]) * 1.2)


# ================================================================================================
#                                   ПЛАН И ПРОСЧЁТ СЦЕНАРИЯ
# ================================================================================================
def plan_rows(score, n_rows, rng):
    """Для каждого шарика — ряды лунок, где он должен забить."""
    plan = []
    for gh, ga in score:
        for g in (gh, ga):
            g = max(0, min(n_rows, int(g)))
            plan.append(set(rng.sample(range(n_rows), g)))
    return plan


def simulate(course, rng, plan, max_t=48.0, t_release=2.6, log=None):
    sim = Sim(course, rng, plan)
    frames = []            # (positions copy, cam_y, t)
    cam = 0.0
    n_frames_max = int(max_t * FPS)
    for f in range(n_frames_max):
        t = f / FPS
        if sim.held and t >= t_release:
            sim.release()
        for _ in range(SUB):
            sim.step()
        ys = np.sort(sim.P[:, 1])
        lead = ys[int(len(ys) * 0.7)]
        target = lead - (PANEL_H + (H - PANEL_H) * 0.5)
        target = max(0.0, min(target, course.total_h - H))
        cam = max(cam, cam + (target - cam) * 0.08)
        if not sim.held:
            sim.catch_up(cam)
        frames.append((sim.P.copy(), cam, t))
        if sim.done_t is None and np.median(sim.P[:, 1]) > course.end_y:
            sim.done_t = t
        if sim.done_t is not None and t > sim.done_t + 1.2:
            break
    if sim.done_t is None:
        sim.done_t = frames[-1][2]
    return sim, frames


def score_of(sim, n_matches):
    sc = [[0, 0] for _ in range(n_matches)]
    for _, b, _, _, _ in sim.goals:
        sc[b // 2][b % 2] += 1
    return [tuple(s) for s in sc]


# ================================================================================================
#                                          РИСОВАНИЕ
# ================================================================================================
def _glow_line(img, glow, p1, p2, col, thick):
    p1 = (int(p1[0]), int(p1[1]))
    p2 = (int(p2[0]), int(p2[1]))
    cv2.line(glow, p1, p2, col, thick * 3 + 8, cv2.LINE_AA)
    cv2.line(img, p1, p2, col, thick, cv2.LINE_AA)
    cv2.line(img, p1, p2, (255, 255, 255), max(1, thick // 3), cv2.LINE_AA)


def build_world(course: Course, theme):
    """Вся трасса одной высокой картинкой: фон, сетка, линии с неоновым свечением, штырьки, лунки, подписи."""
    Hh = int(course.total_h + H)
    img = np.zeros((Hh, W, 3), np.uint8)
    # фон: вертикальный градиент + сетка
    bg1, bg2 = np.array(theme["bg"], np.float32), np.array(theme["bg2"], np.float32)
    col = (bg1[None, :] * 0.6 + bg2[None, :] * 0.4)
    img[:] = col.astype(np.uint8)
    xs = np.arange(W, dtype=np.float32)
    vign = (1 - 0.55 * np.abs(xs - W / 2) / (W / 2))[None, :, None]
    img = (img.astype(np.float32) * (0.55 + 0.45 * vign)).astype(np.uint8)
    for x in range(0, W, 54):
        cv2.line(img, (x, 0), (x, Hh), theme["grid"], 1)
    for y in range(0, Hh, 54):
        cv2.line(img, (0, y), (W, y), theme["grid"], 1)
    glow = np.zeros_like(img)
    lc = theme["line"]
    # лунки: подсветка
    for row in course.rows:
        top, gate = int(row["top"]), int(row["gate"])
        for a, b, g in row["slots"]:
            a, b = int(a), int(b)
            if g:
                ov = img[top:gate, a:b].astype(np.float32)
                img[top:gate, a:b] = (ov * 0.55 + np.array((60, 150, 40)) * 0.45).astype(np.uint8)
                for yy in range(top, gate, 14):
                    cv2.line(img, (a, yy), (b, yy), (90, 200, 80), 1, cv2.LINE_AA)
                for xx in range(a, b, 14):
                    cv2.line(img, (xx, top), (xx, gate), (90, 200, 80), 1, cv2.LINE_AA)
                cv2.rectangle(glow, (a, top), (b, gate), (60, 200, 60), 6)
            else:
                ov = img[top:gate, a:b].astype(np.float32)
                img[top:gate, a:b] = (ov * 0.7 + np.array((40, 30, 90)) * 0.3).astype(np.uint8)
    for x1, y1, x2, y2, th, e, kind in course.segs:
        if kind == "div":
            _glow_line(img, glow, (x1, y1), (x2, y2), (255, 255, 255), 6)
        elif kind == "wall":
            _glow_line(img, glow, (x1, y1), (x2, y2), lc, 6)
        else:
            _glow_line(img, glow, (x1, y1), (x2, y2), lc, 8)
    for x, y, r, e, kind in course.circles:
        if kind == "bump":
            cv2.circle(glow, (int(x), int(y)), int(r), theme["bump"], 14, cv2.LINE_AA)
            cv2.circle(img, (int(x), int(y)), int(r), theme["bump"], 4, cv2.LINE_AA)
        else:
            cv2.circle(glow, (int(x), int(y)), int(r) + 6, theme["peg"], -1, cv2.LINE_AA)
            cv2.circle(img, (int(x), int(y)), int(r), theme["peg"], -1, cv2.LINE_AA)
    # свечение: размытие в четверть размера
    small = cv2.resize(glow, (W // 4, Hh // 4), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), 5)
    gl = cv2.resize(small, (W, Hh), interpolation=cv2.INTER_LINEAR)
    img = cv2.add(img, cv2.convertScaleAbs(gl, alpha=0.9))
    # подписи
    for text, x, y, size, kind in course.labels:
        if kind == "goal":
            spr = Z.text_sprite(text, size, (255, 255, 255), border=4, border_color=(40, 120, 30))
        elif kind == "out":
            spr = Z.text_sprite(_CUR_T["out"], size, (150, 150, 200), border=0)
        else:
            spr = Z.text_sprite(text, size, tuple(int(c * 0.55) for c in theme["line"]), border=0)
        if spr is not None:
            Z.blit(img, spr, x, y, 0.95 if kind != "faint" else 0.6)
    return img


def draw_spinners(img, course, t, cam, theme):
    for x1, y1, x2, y2, cx, cy, w in course.spin_segs(t):
        p1, p2 = (int(x1), int(y1 - cam)), (int(x2), int(y2 - cam))
        if max(p1[1], p2[1]) < 0 or min(p1[1], p2[1]) > H:
            continue
        cv2.line(img, p1, p2, tuple(int(c * 0.35) for c in theme["spin"]), 30, cv2.LINE_AA)
        cv2.line(img, p1, p2, theme["spin"], 14, cv2.LINE_AA)
        cv2.line(img, p1, p2, (255, 255, 255), 4, cv2.LINE_AA)
    for cx, cy, L, w, ph in course.spinners:
        c = (int(cx), int(cy - cam))
        if -50 < c[1] < H + 50:
            cv2.circle(img, c, 9, (255, 255, 255), -1, cv2.LINE_AA)


def panel_base(matches, colors, labels, theme):
    pan = np.zeros((PANEL_H, W, 3), np.uint8)
    pan[:] = (34, 20, 12)
    cv2.rectangle(pan, (16, 14), (W - 16, PANEL_H - 10), (60, 40, 26), -1, cv2.LINE_AA)
    cv2.rectangle(pan, (16, 14), (W - 16, PANEL_H - 10), tuple(int(c * 0.7) for c in theme["line"]), 2, cv2.LINE_AA)
    cv2.rectangle(pan, (W - 200, 32), (W - 40, 76), (52, 40, 225), -1, cv2.LINE_AA)
    return pan


def row_y(i, n):
    top, bot = 120, PANEL_H - 34
    return int(top + (bot - top) * (i + 0.5) / n)


# ================================================================================================
#                                         ТЕКСТ (ASS)
# ================================================================================================
def _c(bgr):
    return Z._ass_col(bgr)


def build_ass(info, matches, timeline, minute_tl, goals, captions, t_game_end, t_end, popups, final, T):
    L = ["[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n",
         "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
         "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
         "MarginL, MarginR, MarginV, Encoding",
         "Style: T,Montserrat Black,40,&H0000D7FF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,10,10,10,1",
         "Style: S,Montserrat ExtraBold,22,&H00B4B4B4,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,1,0,1,0,0,7,10,10,10,1",
         "Style: N,Montserrat Black,30,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,4,10,10,10,1",
         "Style: Sc,Montserrat Black,34,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,10,10,10,1",
         "Style: Min,Montserrat Black,32,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,10,10,10,1",
         "Style: Big,Montserrat Black,118,&H0000D7FF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,8,4,5,10,10,10,1",
         "Style: Cap,Montserrat Black,50,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,6,3,2,70,70,10,1",
         "Style: Pop,Montserrat Black,92,&H0000D7FF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,7,3,5,10,10,10,1",
         "Style: PopN,Montserrat Black,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,5,10,10,10,1",
         "Style: FT,Montserrat Black,58,&H0000D7FF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,10,10,10,1",
         "Style: FN,Montserrat Black,34,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,10,10,10,1",
         "Style: FS,Montserrat Black,52,&H0000D7FF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,10,10,10,1",
         "Style: Tag,Montserrat Black,22,&H00FFFFFF,&H00FFFFFF,&H003C3CE6,&H003C3CE6,0,0,0,0,100,100,0,0,3,7,0,5,10,10,10,1",
         "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    ts, esc = Z._ts, Z._esc

    def ev(a, b, st, text, layer=0):
        if b > a:
            L.append(f"Dialogue: {layer},{ts(a)},{ts(b)},{st},,0,0,0,,{text}")

    n = len(matches)
    tg = t_game_end
    # --- табло ---
    ev(0, tg + 0.6, "T", f"{{\\pos(36,30)}}{esc(T['title'])}")
    ev(0, tg + 0.6, "S", f"{{\\pos(38,80)}}{esc(info['subtitle'].upper())}")
    for a, b, txt in minute_tl:
        ev(a, min(b, tg + 0.6), "Min", f"{{\\pos({W - 120},54)}}{txt}", 1)
    for i, m in enumerate(matches):
        y = row_y(i, n)
        fs = 30 if n <= 4 else 26
        for side, x, al in ((0, 110, 4), (1, W - 110, 6)):
            nm = m["home" if side == 0 else "away"].upper()
            f2 = fs if len(nm) <= 12 else int(fs * 0.82)
            ev(0, tg + 0.6, "N", f"{{\\an{al}\\pos({x},{y})\\fs{f2}}}{esc(nm[:16])}")
        changes = timeline[i]   # [(t, h, a)]
        for k, (t0, h, a) in enumerate(changes):
            t1 = changes[k + 1][0] if k + 1 < len(changes) else tg + 0.6
            pop = "{\\t(0,120,\\fscx135\\fscy135)\\t(120,360,\\fscx100\\fscy100)}" if k else ""
            ev(t0, t1, "Sc", f"{{\\pos({W // 2},{y})}}{pop}{h}  {T['x']}  {a}", 1)
    # --- заставка ---
    t_rel = info["t_release"]
    ev(0, t_rel, "Big", f"{{\\pos(540,560)\\fad(0,200)}}{esc(info['title_l1'])}")
    ev(0, t_rel, "Big", f"{{\\pos(540,690)\\c&HFFFFFF&\\fad(0,200)}}{esc(info['title_l2'])}")
    ev(0.4, t_rel, "Cap", f"{{\\an5\\pos(540,1180)\\fs40\\fad(150,150)}}{esc(T['rule_a'])}   {{\\c&H3CC83C&}}GOL{{\\c&HFFFFFF&}}   {esc(T['rule_b'])}")
    ev(t_rel, t_rel + 1.0, "Big", f"{{\\pos(540,900)\\c&H4848FF&\\fad(0,250)\\t(0,160,\\fscx125\\fscy125)\\t(160,360,\\fscx100\\fscy100)}}{esc(T['go'])}", 2)
    # --- комментарии ---
    for k, (t0, txt) in enumerate(captions):
        t1 = captions[k + 1][0] if k + 1 < len(captions) else tg + 0.6
        ev(t0, t1, "Cap", f"{{\\pos(540,1800)\\fad(120,80)}}{esc(txt.upper())}", 3)
    # --- «GOL!» над лункой ---
    placed = []
    for t0, x, y, name, col in popups:
        x = max(190, min(W - 190, x))
        y = max(PANEL_H + 120, min(H - 360, y))
        # одновременные голы рядом — разносим по вертикали, чтобы надписи не слипались
        for (pt, px, py) in placed:
            if abs(pt - t0) < 1.2 and abs(px - x) < 330 and abs(py - y) < 170:
                y = py - 175 if py - 175 > PANEL_H + 120 else py + 175
        placed.append((t0, x, y))
        b_, g_, r_ = [int(v) for v in col[:3]]
        if 0.11 * b_ + 0.59 * g_ + 0.3 * r_ > 150:
            ncol = f"\\1c{_c(col)}\\3c&H00101010&"
        else:
            ncol = f"\\1c&H00FFFFFF&\\3c{_c(col)}"
        ev(t0, t0 + 1.3, "Pop", f"{{\\pos({int(x)},{int(y)})\\fad(60,250)\\t(0,160,\\fscx130\\fscy130)\\t(160,380,\\fscx100\\fscy100)}}{esc(T['goal'])}", 4)
        ev(t0 + 0.08, t0 + 1.3, "PopN", f"{{\\pos({int(x)},{int(y) + 72})\\fad(60,250){ncol}}}{esc(name.upper()[:16])}", 4)
    # --- итоговая карточка ---
    tf = final["t"]
    cy0, step = final["y0"], final["step"]
    ev(tf + 0.2, t_end, "FT", f"{{\\pos(540,{cy0 - 70})\\fad(250,0)}}{esc(T['decided'])}", 5)
    ev(tf + 0.3, t_end, "S", f"{{\\an5\\pos(540,{cy0 - 18})\\fs26\\fad(250,0)}}{esc(info['subtitle'].upper())}", 5)
    for i, (m, (h, a), tags) in enumerate(zip(matches, final["scores"], final["tags"])):
        y = cy0 + 60 + i * step
        d = tf + 0.45 + i * 0.35
        ev(d, t_end, "FN", f"{{\\an4\\pos(150,{y})\\fad(200,0)}}{esc(m['home'].upper()[:16])}", 5)
        ev(d, t_end, "FN", f"{{\\an6\\pos(930,{y})\\fad(200,0)}}{esc(m['away'].upper()[:16])}", 5)
        ev(d + 0.1, t_end, "FS", f"{{\\pos(540,{y + 56})\\fad(200,0)\\t(0,150,\\fscx125\\fscy125)\\t(150,330,\\fscx100\\fscy100)}}{h} {T['x']} {a}", 5)
        for j, tag in enumerate(tags):
            ev(d + 0.25, t_end, "Tag", f"{{\\an6\\pos(930,{y - 40 - j * 34})\\fad(150,0)}}{esc(tag)}", 6)
    tc = tf + 0.6 + n * 0.35 + 0.8
    ev(tc, t_end, "FT", f"{{\\pos(540,{final['cta_y']})\\c&HFFFFFF&\\fs52\\fad(200,0)}}{esc(T['cta1'])}", 5)
    ev(tc, t_end, "FT", f"{{\\pos(540,{final['cta_y'] + 64})\\fs52\\fad(200,0)}}{esc(T['cta2'])}", 5)
    ev(tc + 0.3, t_end, "FN", f"{{\\pos(540,{final['cta_y'] + 134})\\fs30\\fad(200,0)}}{esc(T['cta3'])}", 5)
    ev(tc + 0.5, t_end, "FT", f"{{\\pos(540,{final['cta_y'] + 196})\\fs44\\fad(200,0)\\t(0,500,\\frx0)\\move(540,{final['cta_y'] + 190},540,{final['cta_y'] + 206},0,500)}}▼", 5)
    return "\n".join(L) + "\n"


# ================================================================================================
#                                        СБОРКА РОЛИКА
# ================================================================================================
def _short(m, side):
    ab = m.get(side + "_abbr") or m[side][:3]
    return ab.upper()[:4]


def _colors(m):
    (ha, hb), (aa, ab) = Z.team_colors(m)
    return (ha, hb), (aa, ab)


def make_video(matches, out_path, scores=None, title=None, subtitle="", lang="pt", seed=None, music=True,
               quality="std", progress=None, max_tries=24, log=print):
    """matches: [{home, away, *_abbr, *_color, *_color2, *_logo, probs?}] (2–6 матчей).
    scores: None — как решит физика; иначе [(голы хозяев, голы гостей), ...] — к чему вести сценарий."""
    global _CUR_T
    prog = progress or (lambda *_: None)
    T = TXT.get(lang, TXT["pt"])
    _CUR_T = T
    matches = [dict(m) for m in matches][:6]
    if len(matches) < 1:
        raise ValueError("Нужен хотя бы один матч")
    nm = len(matches)
    seed = seed if seed is not None else random.randrange(1 << 30)
    rng0 = random.Random(seed)
    theme = rng0.choice(THEMES)
    tmp = tempfile.mkdtemp(prefix="bolinha_")
    try:
        os.makedirs(os.path.join(tmp, "fonts"), exist_ok=True)
        Z.copy_fonts(tmp)
        Z._CTX["tmp"], Z._CTX["cache"], Z._CTX["logos"] = tmp, {}, {}
        for m in matches:
            for side in ("home", "away"):
                lg = Z.load_logo(m.get(side + "_logo"))
                if lg is not None:
                    Z._CTX["logos"][_short(m, side)] = lg
        # ---- просчёт сценария ----
        best = None
        want = [tuple(int(x) for x in s) for s in scores] if scores else None
        honest = want is None
        if honest:
            # «честный» режим: голая физика даёт 3:4 почти в каждом матче — берём случайный, но футбольный счёт
            dist = [0] * 30 + [1] * 34 + [2] * 22 + [3] * 10 + [4] * 4
            want = [(rng0.choice(dist), rng0.choice(dist)) for _ in range(nm)]
        for attempt in range(max_tries):
            rng = random.Random(seed + attempt * 7919)
            course = Course(rng, nm * 2, theme)
            plan = plan_rows(want, len(course.rows), rng) if want else None
            prog(f"Просчитываю трассу (попытка {attempt + 1})…", 0.02 + 0.03 * attempt / max(1, max_tries))
            sim, frames = simulate(course, rng, plan)
            got = score_of(sim, nm)
            diff = sum(abs(a - b) for g, w_ in zip(got, want or got) for a, b in zip(g, w_))
            if best is None or diff < best[0]:
                best = (diff, course, sim, frames, got)
            if diff == 0:
                break
        diff, course, sim, frames, got = best
        if want and diff:
            log(f"Болинья: точный счёт не сошёлся, в ролике {got} вместо {want}")
        # ---- таймлайн табло и комментариев ----
        t_rel = 2.6
        t_game_end = sim.done_t + 0.6
        n_fr = len(frames)
        final_len = 7.5
        t_end = t_game_end + final_len
        n_total = int(t_end * FPS)
        cols = [_colors(m) for m in matches]
        names = []
        for m in matches:
            names += [m["home"], m["away"]]
        ball_col = []
        for (h1, h2), (a1, a2) in cols:
            ball_col += [(h1, h2), (a1, a2)]
        labels = []
        for m in matches:
            labels += [_short(m, "home"), _short(m, "away")]
        timeline = [[(0.0, 0, 0)] for _ in range(nm)]
        sc = [[0, 0] for _ in range(nm)]
        captions = [(0.3, T["intro"].format(n=nm * 2, m=nm, lg=(" do " + info_lg(matches, subtitle)) if lang == "pt" and info_lg(matches, subtitle) else ""))]
        popups = []
        opp_led = [[False, False] for _ in range(nm)]
        goal_ts = []
        goal_list = sorted(sim.goals)
        last_goal_t = {}
        flash = {}
        k = 0
        while k < len(goal_list):
            t0 = goal_list[k][0]
            batch = [g for g in goal_list[k:] if g[0] - t0 < 0.9]
            k += len(batch)
            for (tg, b, ri, x, y) in batch:
                mi, side = b // 2, b % 2
                before = tuple(sc[mi])
                sc[mi][side] += 1
                timeline[mi].append((tg, sc[mi][0], sc[mi][1]))
                if sc[mi][0] > sc[mi][1]:
                    opp_led[mi][1] = True
                elif sc[mi][1] > sc[mi][0]:
                    opp_led[mi][0] = True
                last_goal_t[mi] = tg
                flash.setdefault(mi, []).append(tg)
                fr_i = min(n_fr - 1, int(tg * FPS))
                cam = frames[fr_i][1]
                popups.append((tg, x, y - cam - 150 - 150 * len([p for p in popups if abs(p[0] - tg) < 1.0]), names[b], ball_col[b][0]))
                goal_ts.append(tg)
            if len(batch) >= 3:
                captions.append((t0, rng0.choice(T["multi"])))
            else:
                tg, b, *_ = batch[-1]
                mi, side = b // 2, b % 2
                h, a = sc[mi]
                mine, other = (h, a) if side == 0 else (a, h)
                lead_before = (before[0] - before[1]) * (1 if side == 0 else -1)
                if h + a == 1:
                    key = "first"
                elif mine == other:
                    key = "equal"
                elif lead_before == 0 and opp_led[mi][side]:
                    key = "ahead"
                else:
                    key = "more"
                captions.append((tg, rng0.choice(T[key]).format(t=names[b])))
        # события трассы (по камере)
        cam_at = lambda yy: next((fr[2] for fr in frames if fr[1] + H * 0.55 > yy), None)
        for yy, kind in course.events:
            t0 = cam_at(yy)
            if t0 is None:
                continue
            key = {"ramps": "ramps", "spin": "spin", "bump": "bump", "pegs2": "pegs2", "extra": "extra_cap"}.get(kind)
            if key and not any(abs(t0 - c0) < 1.6 for c0, _ in captions):
                captions.append((t0, rng0.choice(T[key])))
        captions.sort(key=lambda c: c[0])
        # итоговые теги
        final_scores = [tuple(s) for s in sc]
        tags = []
        late_from = None
        for fr in frames:
            if course.minute_at(fr[1] + H * 0.55) >= 85:
                late_from = fr[2]
                break
        late_mi = max(last_goal_t, key=last_goal_t.get) if last_goal_t else None   # «в концовке» — только самый поздний гол
        for mi, m in enumerate(matches):
            tg_ = []
            h, a = final_scores[mi]
            p = m.get("probs") or {}
            if h != a and p:
                win_p = p.get("home" if h > a else "away", 0.5)
                if win_p and win_p < 0.3:
                    tg_.append(T["tag_zebra"])
            if late_from is not None and last_goal_t.get(mi, -1) >= late_from and mi == late_mi:
                tg_.append(T["tag_late"])
            tags.append(tg_)
        # последний комментарий: драма в концовке или зебра
        for mi, tg_ in enumerate(tags):
            h, a = final_scores[mi]
            if T["tag_late"] in tg_:
                b = mi * 2 + (0 if any(g[1] == mi * 2 and g[0] == last_goal_t[mi] for g in goal_list) else 1)
                captions.append((t_game_end - 1.6, (T["late_eq"] if h == a else T["late_win"]).format(t=names[b])))
                break
            if T["tag_zebra"] in tg_:
                captions.append((t_game_end - 1.6, T["zebra_cap"].format(t=matches[mi]["home" if h > a else "away"])))
                break
        captions = [c for c in sorted(captions, key=lambda c: c[0]) if c[0] < t_game_end]
        # минута
        minute_tl = []
        cur = None
        mx = 0.0
        for fr in frames:
            mnt = course.minute_at(fr[1] + H * 0.55) if fr[2] >= t_rel else 0
            mx = max(mx, mnt)
            m_ = int(mx)
            txt = f"{m_}'" if m_ <= 90 else f"90+{m_ - 90}'"
            if txt != cur:
                if minute_tl:
                    minute_tl[-1][1] = fr[2]
                minute_tl.append([fr[2], t_game_end + 0.6, txt])
                cur = txt
        # ---- звук ----
        prog("Звук…", 0.1)
        evs = [(t, e) for t, e in sim.events]
        audio = Z.synth_audio(evs, t_end, rng0, goal_ts, t_rel, music)
        Z.write_wav(os.path.join(tmp, "a.wav"), audio * 0.9)
        # ---- итоговая карточка ----
        step = 150 if nm <= 4 else 120
        card_h = 170 + nm * step
        cy0 = int(H * 0.42 - card_h / 2 + 150)
        final = {"t": t_game_end, "y0": cy0, "step": step, "scores": final_scores, "tags": tags,
                 "cta_y": cy0 - 160 + card_h + 120}
        info = {"subtitle": subtitle or "", "t_release": t_rel,
                "title_l1": (title or T["title"]).split(" ", 1)[0] if " " in (title or T["title"]) else (title or T["title"]),
                "title_l2": (title or T["title"]).split(" ", 1)[1] if " " in (title or T["title"]) else ""}
        if len((title or T["title"]).split()) == 3:
            w3 = (title or T["title"]).split()
            info["title_l1"], info["title_l2"] = " ".join(w3[:2]), w3[2]
        ass = build_ass(info, matches, timeline, minute_tl, goal_ts, captions, t_game_end, t_end, popups, final, T)
        with open(os.path.join(tmp, "over.ass"), "w", encoding="utf-8") as fh:
            fh.write(ass)
        # ---- картинка ----
        prog("Рисую трассу…", 0.12)
        world = build_world(course, theme)
        pan0 = panel_base(matches, cols, labels, theme)
        for i, m in enumerate(matches):
            y = row_y(i, nm)
            for side, x in ((0, 70), (1, W - 70)):
                c1, c2 = cols[i][side]
                Z.blit(pan0, Z.ball_sprite(15, c1, c2, labels[i * 2 + side]), x, y)
        p = Z._ffmpeg_writer(out_path, tmp, FPS, "a.wav", W, H, quality)
        parts = []   # частицы в координатах трассы: [x, y, vx, vy, life, col]
        rings = []   # (t0, x, y, col)
        gfx = {}
        for (tg, b, ri, x, y) in sim.goals:
            gfx.setdefault(int(tg * FPS), []).append((b, x, y))
        prng = random.Random(seed + 5)
        try:
            for i in range(n_total):
                t = i / FPS
                fr = frames[min(i, n_fr - 1)]
                Pz, cam, _ = fr
                cam_i = int(cam)
                img = world[cam_i:cam_i + H].copy()
                draw_spinners(img, course, min(t, frames[-1][2]), cam_i, theme)
                for b, x, y in gfx.get(i, []):
                    c1, c2 = ball_col[b]
                    rings.append((t, x, y, (60, 215, 255)))
                    for _ in range(46):
                        a_ = prng.uniform(0, math.tau)
                        s_ = prng.uniform(200, 900)
                        parts.append([x, y, math.cos(a_) * s_, math.sin(a_) * s_ - 300, prng.uniform(0.6, 1.2),
                                      prng.choice([c1, c2, (255, 255, 255), (60, 215, 255)])])
                # кольца гола
                for (t0, x, y, col) in rings:
                    age = t - t0
                    if 0 <= age < 0.7:
                        rr = int(60 + age * 260)
                        cv2.circle(img, (int(x), int(y - cam_i)), rr, col, max(2, int(8 * (1 - age / 0.7))), cv2.LINE_AA)
                # шарики
                for b in range(len(Pz)):
                    x, y = Pz[b]
                    sy = y - cam_i
                    if -40 < sy < H + 40:
                        c1, c2 = ball_col[b]
                        Z.draw_ball(img, x, sy, R_BALL, c1, c2, labels[b])
                # частицы
                dt = 1 / FPS
                alive = []
                for pt in parts:
                    pt[2] *= 0.97
                    pt[3] += 900 * dt
                    pt[0] += pt[2] * dt
                    pt[1] += pt[3] * dt
                    pt[4] -= dt
                    if pt[4] > 0:
                        alive.append(pt)
                        cv2.rectangle(img, (int(pt[0]) - 3, int(pt[1] - cam_i) - 5), (int(pt[0]) + 3, int(pt[1] - cam_i) + 5), pt[5], -1)
                parts = alive
                # табло
                pan = pan0.copy()
                for mi in range(nm):
                    for tf_ in flash.get(mi, []):
                        if 0 <= t - tf_ < 1.6:
                            y = row_y(mi, nm)
                            a_ = 1 - (t - tf_) / 1.6
                            ov = pan.copy()
                            cv2.rectangle(ov, (30, y - 20), (W - 30, y + 20), (40, 170, 220), -1, cv2.LINE_AA)
                            pan = cv2.addWeighted(ov, 0.45 * a_ + 0.15, pan, 1 - (0.45 * a_ + 0.15), 0)
                            for side, x in ((0, 70), (1, W - 70)):
                                c1, c2 = cols[mi][side]
                                Z.blit(pan, Z.ball_sprite(15, c1, c2, labels[mi * 2 + side]), x, y)
                if t < t_game_end + 0.6:
                    img[:PANEL_H] = pan
                # вспышка при голе
                if any(0 <= t - g < 0.08 for g in goal_ts):
                    cv2.add(img, (40, 40, 40, 0), img)
                # заставка: затемнение и кнопка «GOL» в правиле
                if t < t_rel:
                    ov = img.copy()
                    cv2.rectangle(ov, (0, PANEL_H), (W, H), (10, 6, 4), -1)
                    img = cv2.addWeighted(ov, 0.35, img, 0.65, 0)
                    cv2.rectangle(img, (430, 1150), (650, 1212), (60, 190, 60), -1, cv2.LINE_AA)
                # итоговая карточка
                if t >= t_game_end:
                    k_ = min(1.0, (t - t_game_end) / 0.5)
                    img = (img.astype(np.float32) * (1 - 0.72 * k_)).astype(np.uint8)
                    if k_ > 0.2:
                        x0, x1 = 90, W - 90
                        y0, y1 = cy0 - 140, cy0 - 140 + card_h
                        ov = img.copy()
                        cv2.rectangle(ov, (x0, y0), (x1, y1), (40, 26, 16), -1, cv2.LINE_AA)
                        img = cv2.addWeighted(ov, 0.92 * k_, img, 1 - 0.92 * k_, 0)
                        cv2.rectangle(img, (x0, y0), (x1, y1), (40, 200, 240), 3, cv2.LINE_AA)
                        for mi in range(nm):
                            yy = cy0 + 60 + mi * step
                            cv2.rectangle(img, (x0 + 22, yy - 40), (x1 - 22, yy + 92), (60, 40, 26), -1, cv2.LINE_AA)
                            for side, x in ((0, x0 + 50), (1, x1 - 50)):
                                c1, c2 = cols[mi][side]
                                Z.blit(img, Z.ball_sprite(18, c1, c2, labels[mi * 2 + side]), x, yy)
                p.stdin.write(img.tobytes())
                if i % 30 == 0:
                    prog(f"Рендер: {int(100 * i / n_total)}%", 0.15 + 0.83 * i / n_total)
            p.stdin.close()
            err = p.stderr.read()
            p.wait()
        except BrokenPipeError:
            err = p.stderr.read()
            p.wait()
        except BaseException:
            p.kill()
            p.wait()
            raise
        if p.returncode != 0:
            raise RuntimeError("ffmpeg: " + err.decode("utf-8", "replace")[-400:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"file": out_path, "duration": round(t_end, 1), "theme": theme["name"], "scores": final_scores,
            "wanted": None if honest else want, "exact": honest or diff == 0, "goals_at": [round(g, 1) for g in goal_ts]}


def info_lg(matches, subtitle):
    s = (subtitle or "").split("·")[0].strip()
    return s


def caption(matches, scores, subtitle="", lang="pt"):
    from . import tags as TG
    return TG.apply(_caption0(matches, scores, subtitle, lang), "football", lang)


def _caption0(matches, scores, subtitle="", lang="pt"):
    """Заголовок, описание и хэштеги для публикации."""
    import re
    res = ", ".join(f"{m['home']} {h}x{a} {m['away']}" for m, (h, a) in zip(matches, scores))
    sub = f" — {subtitle}" if subtitle else ""
    import unicodedata
    tags = [re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", m["home"]).encode("ascii", "ignore").decode().lower())
            for m in matches[:3]]
    if lang == "ru":
        return {"title": f"Шарик решает{sub} ⚽🎱",
                "description": f"Шарики сыграли тур за нас: {res}. Согласен с шариком? Пиши свой счёт в комменты 👇",
                "hashtags": ["футбол", "прогноз", "шарикрешает"] + tags}
    if lang == "en":
        return {"title": f"The ball decides{sub} ⚽🎱",
                "description": f"The balls played the round for us: {res}. Agree with the ball? Drop your score below 👇",
                "hashtags": ["football", "prediction", "marblerace"] + tags}
    return {"title": f"A bolinha decide{sub} ⚽🎱",
            "description": f"A bolinha jogou a rodada: {res}. Concorda com a bolinha? Crava teu placar nos comentários 👇",
            "hashtags": ["futebol", "palpite", "abolinhadecide", "corridadebolinhas", "fyp"] + tags}
