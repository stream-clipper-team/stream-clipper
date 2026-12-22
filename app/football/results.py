"""Журнал прогнозов и проверка после матча.

Каждый выпущенный прогноз записывается в data/football/predictions.json (матч, дата прогноза, счёт, вероятности,
файл ролика). После матча агент берёт реальный счёт из ESPN и ставит статус:
  exact   — угадан точный счёт;
  outcome — угадан исход (победитель или ничья);
  miss    — не угадали;
  void    — матч перенесён/отменён.
Для сбывшихся прогнозов делается ролик-подтверждение. Общая статистика считается честно — по всем прогнозам.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import shutil
import tempfile
import threading

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

from . import zalip as ZL
from .fixtures import ESPN, _get_json, _parse_event
from .leagues import GEOS, LEAGUES

_lock = threading.Lock()


def _path(data_dir):
    return os.path.join(data_dir, "football", "predictions.json")


def load(data_dir):
    try:
        with open(_path(data_dir), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save(data_dir, items):
    p = _path(data_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def record(data_dir, m, video_file, geo="BR"):
    """Записать выпущенный прогноз. Один матч — одна запись (варианты роликов добавляются к ней)."""
    with _lock:
        items = load(data_dir)
        key = m.get("id") or f"{m['home']}|{m['away']}|{(m.get('date') or '')[:10]}"
        for it in items:
            if it["key"] == key:
                if video_file and video_file not in it["videos"]:
                    it["videos"].append(video_file)
                save(data_dir, items)
                return it
        it = {"key": key, "event_id": m.get("id"), "league": m.get("league"), "geo": geo,
              "home": m["home"], "away": m["away"], "home_abbr": m.get("home_abbr"), "away_abbr": m.get("away_abbr"),
              "home_color": m.get("home_color"), "home_color2": m.get("home_color2"),
              "away_color": m.get("away_color"), "away_color2": m.get("away_color2"),
              "home_logo": m.get("home_logo"), "away_logo": m.get("away_logo"),
              "match_date": m.get("date"), "when": m.get("when"),
              "made_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
              "pred": [int(m["score_home"]), int(m["score_away"])], "probs": m.get("probs"),
              "videos": [video_file] if video_file else [], "status": "pending" if m.get("id") else "manual",
              "real": None, "proof": None}
        items.append(it)
        save(data_dir, items)
        return it


def _outcome(h, a):
    return 0 if h > a else 1 if h == a else 2


def check(data_dir, log=print):
    """Проверяет все прогнозы, у которых матч уже должен был закончиться. Возвращает список обновлённых."""
    items = load(data_dir)
    now = dt.datetime.now(dt.timezone.utc)
    changed = []
    for it in items:
        if it["status"] != "pending" or not it.get("event_id") or not it.get("match_date"):
            continue
        try:
            start = dt.datetime.fromisoformat(it["match_date"].replace("Z", "+00:00"))
        except Exception:
            continue
        if now < start + dt.timedelta(hours=2):
            continue
        slug = LEAGUES.get(it["league"], {}).get("espn")
        if not slug:
            continue
        found = None
        for d in (start.date(), start.date() - dt.timedelta(days=1), start.date() + dt.timedelta(days=1)):
            try:
                js = _get_json(ESPN.format(slug=slug, d=d.strftime("%Y%m%d")))
            except Exception:
                continue
            for e in js.get("events", []):
                if str(e.get("id")) == str(it["event_id"]):
                    found = e
                    break
            if found:
                break
        if not found:
            if now > start + dt.timedelta(days=5):
                it["status"] = "void"
                changed.append(it)
            continue
        st = ((found.get("status") or {}).get("type") or {})
        if st.get("state") != "post":
            if st.get("name", "").upper() in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_ABANDONED"):
                it["status"] = "void"
                changed.append(it)
            continue
        m = _parse_event(found, it["league"])
        if m is None or m.get("home_score") is None:
            continue
        rh, ra = m["home_score"], m["away_score"]
        ph, pa = it["pred"]
        it["real"] = [rh, ra]
        it["checked_at"] = now.strftime("%Y-%m-%d %H:%M")
        if (rh, ra) == (ph, pa):
            it["status"] = "exact"
        elif _outcome(rh, ra) == _outcome(ph, pa):
            it["status"] = "outcome"
        else:
            it["status"] = "miss"
        log(f"Проверка: {it['home']} x {it['away']} — прогноз {ph}:{pa}, факт {rh}:{ra} → {it['status']}")
        changed.append(it)
    if changed:
        save(data_dir, items)
    return changed


def stats(items):
    done = [i for i in items if i["status"] in ("exact", "outcome", "miss")]
    hits = [i for i in done if i["status"] in ("exact", "outcome")]
    return {"total": len(done), "hits": len(hits), "exact": sum(i["status"] == "exact" for i in done),
            "pending": sum(i["status"] == "pending" for i in items),
            "rate": round(len(hits) / len(done), 3) if done else None}


# ======================================================================
#                      Ролик-подтверждение «ACERTAMOS»
# ======================================================================
PT = {
    "remember": "Lembra da nossa previsão?",
    "made": "Previsão feita em {d}",
    "pred": "NOSSA PREVISÃO",
    "real": "RESULTADO REAL",
    "exact": "ACERTAMOS EM CHEIO!",
    "outcome": "ACERTAMOS O VENCEDOR!" ,
    "outcome_draw": "ACERTAMOS O EMPATE!",
    "record": "Nosso histórico: {h} acertos em {t} previsões",
    "cta": "Segue pra ver a próxima previsão!",
    "v_intro": ["Lembra da nossa simulação de {h} contra {a}, feita no dia {d}?",
                "No dia {d}, a gente simulou {h} contra {a}. Bora conferir?",
                "Olha só a previsão que a gente fez no dia {d} para {h} contra {a}."],
    "v_pred": "A previsão era {h} {ph}, {a} {pa}.",
    "v_real": "E o resultado real? {h} {rh}, {a} {ra}!",
    "v_exact": ["Placar exato! Acertamos em cheio!", "Na mosca! Placar certinho!"],
    "v_outcome": ["Acertamos o vencedor!", "O vencedor foi o mesmo que a gente previu!"],
    "v_outcome_draw": ["Acertamos o empate!"],
    "v_record": "No total, {h} de {t} previsões certas. Segue pra não perder a próxima!",
}


EN = {
    "remember": "Remember our prediction?",
    "made": "Prediction made on {d}",
    "pred": "OUR PREDICTION",
    "real": "FINAL SCORE",
    "exact": "SPOT ON — EXACT SCORE!",
    "outcome": "WE CALLED THE WINNER!",
    "outcome_draw": "WE CALLED THE DRAW!",
    "record": "Our record: {h} correct out of {t}",
    "cta": "Follow for the next prediction!",
    "v_intro": ["Remember our simulation of {h} against {a} from {d}?",
                "On {d} we simulated {h} against {a}. Let's check it!",
                "Here's the prediction we made on {d} for {h} against {a}."],
    "v_pred": "We predicted {h} {ph}, {a} {pa}.",
    "v_real": "And the real result? {h} {rh}, {a} {ra}!",
    "v_exact": ["Exact score! Spot on!", "Bang on! The exact score!"],
    "v_outcome": ["We called the winner!", "Same winner as our prediction!"],
    "v_outcome_draw": ["We called the draw!"],
    "v_record": "That's {h} correct out of {t}. Follow so you don't miss the next one!",
}
PROOF_T = {"pt": PT, "en": EN}


def _last_frames(video, seconds=3.5, fps=30):
    """Последние секунды исходной залипалки (финальная заставка с прогнозом) — кадры BGR."""
    if not video or not os.path.isfile(video):
        return []
    from .newsvid import ascii_path
    cap = cv2.VideoCapture(ascii_path(video))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    start = max(0, n - int(seconds * fps))
    cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    out = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        out.append(cv2.resize(fr, (540, 960), interpolation=cv2.INTER_AREA))
    cap.release()
    return out


def make_proof_video(it, all_items, out_path, settings=None, data_dir=None, progress=None, seed=None):
    settings = settings or {}
    prog = progress or (lambda *_: None)
    rng = random.Random(seed)
    geo = it.get("geo") or "BR"
    lang = GEOS[geo]["lang"]
    T = PROOF_T.get(lang, PT)
    h, a = it["home"], it["away"]
    ph, pa = it["pred"]
    rh, ra = it["real"]
    st = stats(all_items)
    made = it["made_at"][:10]
    d_txt = f"{made[8:10]}/{made[5:7]}"
    kind = "exact" if it["status"] == "exact" else ("outcome_draw" if rh == ra else "outcome")
    colors = ZL.team_colors(it)
    theme = rng.choice(ZL.THEMES)

    # голос
    narr = []
    from . import voice as VC
    cfg = VC.voice_cfg(settings, data_dir, required=settings.get("foot_voice", True))
    t_cursor = 0.4
    beats = {}
    if cfg:
        prog("Озвучка…", 0.05)
        for name, text in (("intro", rng.choice(T["v_intro"]).format(h=h, a=a, d=d_txt)),
                           ("pred", T["v_pred"].format(h=h, a=a, ph=ph, pa=pa)),
                           ("real", T["v_real"].format(h=h, a=a, rh=rh, ra=ra)),
                           ("verdict", rng.choice(T["v_" + kind])),
                           ("record", T["v_record"].format(h=st["hits"], t=st["total"]))):
            clip, _ = VC.say(text, cfg, lang)
            beats[name] = t_cursor
            narr.append((t_cursor, clip))
            t_cursor += len(clip) / VC.SR + (0.5 if name in ("real",) else 0.25)
    else:
        for name, dur in (("intro", 3.0), ("pred", 2.6), ("real", 3.0), ("verdict", 2.2), ("record", 3.4)):
            beats[name] = t_cursor
            t_cursor += dur
    total = t_cursor + 1.6

    # ---- текст
    ts, es = ZL._ts, ZL._esc
    (ca, _), (cb, _) = colors
    L = ["[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n",
         "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
         "Style: Top,Montserrat Black,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,6,3,8,60,60,110,1",
         "Style: Date,Montserrat ExtraBold,40,&H00101010,&H00FFFFFF,&H0000D7FF,&H0000D7FF,0,0,0,0,100,100,1,0,3,14,0,5,10,10,10,1",
         "Style: Lab,Montserrat ExtraBold,38,&H00E0E0E0,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,3,0,1,4,2,5,10,10,10,1",
         "Style: Sc,Montserrat Black,74,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,6,3,5,10,10,10,1",
         "Style: Stamp,Montserrat Black,72,&H0050E050,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,2,-6,1,8,4,5,10,10,10,1",
         "Style: Rec,Montserrat ExtraBold,46,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,5,60,60,10,1",
         "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

    def ev(t0, t1, style, txt, layer=0):
        L.append(f"Dialogue: {layer},{ts(t0)},{ts(t1)},{style},,0,0,0,,{txt}")

    ev(0, total, "Top", f"{{\\fad(200,0)}}{es(T['remember'])}")
    ev(0.2, beats["real"], "Date", f"{{\\pos(540,300)\\fad(200,0)}}{es(T['made'].format(d=d_txt + '/' + made[:4]))}")
    yp, yr = 1230, 1460
    t_pred, t_real = beats["pred"], beats["real"]
    ev(t_pred, total, "Lab", f"{{\\pos(540,{yp - 70})\\fad(200,0)}}{T['pred']}", 2)
    ev(t_pred, total, "Sc", f"{{\\pos(540,{yp})\\fad(200,0)}}{es(h)} {ph} x {pa} {es(a)}", 2)
    ev(t_real, total, "Lab", f"{{\\pos(540,{yr - 70})\\fad(200,0)}}{T['real']}", 2)
    ev(t_real + 0.6, total, "Sc", f"{{\\pos(540,{yr})\\fad(150,0)\\t(0,200,\\fscx125\\fscy125)\\t(200,420,\\fscx100\\fscy100)}}{es(h)} {rh} x {ra} {es(a)}", 2)
    ev(beats["verdict"], total, "Stamp", f"{{\\pos(540,1000)\\fad(80,0)\\t(0,160,\\fscx140\\fscy140)\\t(160,380,\\fscx100\\fscy100)}}{T[kind]}", 4)
    ev(beats["record"], total, "Rec", f"{{\\pos(540,1640)\\fad(200,0)}}{es(T['record'].format(h=st['hits'], t=st['total']).replace(' 1 acertos', ' 1 acerto').replace(' 1 previsões', ' 1 previsão'))}", 3)
    ev(total - 1.6, total, "Rec", f"{{\\pos(540,1760)\\fad(200,0)}}{es(T['cta'])}", 3)

    tmp = tempfile.mkdtemp(prefix="proof_")
    try:
        os.makedirs(os.path.join(tmp, "fonts"), exist_ok=True)
        ZL.copy_fonts(tmp)
        with open(os.path.join(tmp, "over.ass"), "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
        # звук: музыка + «ура» на вердикте + голос
        audio = ZL.synth_audio([], total, rng, [beats["verdict"]], total + 20, True) * (0.5 if narr else 1.0)
        for t0, clip in narr:
            i = int(t0 * ZL.SR)
            j = min(len(audio), i + len(clip))
            if i < j:
                audio[i:j] += clip[: j - i]
        audio = audio / (np.max(np.abs(audio)) or 1) * 0.9
        ZL.write_wav(os.path.join(tmp, "a.wav"), audio)

        prog("Беру кадры исходного прогноза…", 0.15)
        orig = []
        for v in it.get("videos") or []:
            orig = _last_frames(v)
            if orig:
                break
        bg = ZL.make_bg(theme, rng)
        fps = 30
        p = ZL._ffmpeg_writer(out_path, tmp, fps, "a.wav", 1080, 1920, settings.get("quality", "std"))
        n = int(total * fps)
        mask = None
        try:
            for i in range(n):
                t = i / fps
                img = bg.copy()
                # «телефон» с финалом исходного ролика (до момента вердикта), потом он уменьшается
                if orig:
                    k = min(len(orig) - 1, int((t % (len(orig) / fps)) * fps)) if t < t_real else len(orig) - 1
                    fr = orig[k]
                    scale = 0.95 if t < t_pred else max(0.55, 0.95 - (t - t_pred) * 0.5)
                    w, hh = int(540 * scale), int(960 * scale)
                    small = cv2.resize(fr, (w, hh), interpolation=cv2.INTER_AREA)
                    if t > beats["verdict"]:
                        small = cv2.addWeighted(small, 0.55, np.zeros_like(small), 0.45, 0)
                    x, y = (1080 - w) // 2, 360 if t < t_pred else int(360 - (1 - scale / 0.95) * 120)
                    cv2.rectangle(img, (x - 14, y - 14), (x + w + 14, y + hh + 14), (20, 20, 20), -1, cv2.LINE_AA)
                    cv2.rectangle(img, (x - 14, y - 14), (x + w + 14, y + hh + 14), theme["line"], 4, cv2.LINE_AA)
                    img[y:y + hh, x:x + w] = small
                # плашки под счётами
                for yy, t0 in ((1230, t_pred), (1460, t_real)):
                    if t >= t0:
                        a_ = min(1.0, (t - t0) / 0.3)
                        ov = img.copy()
                        cv2.rectangle(ov, (90, yy - 120), (990, yy + 60), (15, 15, 15), -1)
                        img = cv2.addWeighted(ov, 0.6 * a_, img, 1 - 0.6 * a_, 0)
                if t >= beats["verdict"]:
                    a_ = min(1.0, (t - beats["verdict"]) / 0.25)
                    cv2.rectangle(img, (90, 1340), (990, 1520), (60, 200, 60), int(2 + 6 * a_), cv2.LINE_AA)
                p.stdin.write(img.tobytes())
                if i % 30 == 0:
                    prog(f"Рендер подтверждения: {int(100 * i / n)}%", 0.2 + 0.78 * i / n)
            p.stdin.close()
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
    cap = {"title": f"Previsão confirmada ✅ {h} x {a}",
           "description": (f"No dia {d_txt} nossa simulação deu {h} {ph} x {pa} {a}. Resultado real: {h} {rh} x {ra} {a}. "
                           f"Já são {st['hits']} acertos em {st['total']} previsões. Segue pra próxima!"),
           "hashtags": ["futebol", "previsao", "acertamos", "palpite", "simulacao", "fyp"]}
    if lang == "en":
        cap = {"title": f"Prediction confirmed ✅ {h} vs {a}",
               "description": (f"On {d_txt} our simulation said {h} {ph}-{pa} {a}. Real result: {h} {rh}-{ra} {a}. "
                               f"That's {st['hits']} correct out of {st['total']} predictions. Follow for the next one!"),
               "hashtags": ["football", "premierleague", "prediction", "calledit", "fyp"]}
    from . import tags as TG
    TG.apply(cap, "football", lang)
    return {"file": out_path, "match": f"{h} x {a}", "score": f"{rh}-{ra}", "status": it["status"],
            "duration": round(total, 1), "voice": bool(narr), "caption": cap}


# ======================================================================
#              Массовый прогноз (несколько матчей тура в одном ролике)
# ======================================================================
# data/football/mass.json — у каждого массового прогноза свои матчи и свой счёт. Реальный счёт берём
# из общего журнала (матчи туда тоже записываются, чтобы агент их проверил после игры).
# Итог: hit — угадано ≥75% исходов, close — ≥50% (близко к результату), miss — меньше.

def _mass_path(data_dir):
    return os.path.join(data_dir, "football", "mass.json")


def load_mass(data_dir):
    try:
        with open(_mass_path(data_dir), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_mass(data_dir, groups):
    p = _mass_path(data_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(groups, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def record_mass(data_dir, matches, scores, video_file, geo="BR", title="", subtitle=""):
    """Записать массовый прогноз: все его матчи идут в общий журнал (для проверки) + отдельная запись группы."""
    rows = []
    for m, (h, a) in zip(matches, scores):
        it = record(data_dir, dict(m, score_home=int(h), score_away=int(a)), None, geo)
        rows.append({"key": it["key"], "home": m["home"], "away": m["away"], "pred": [int(h), int(a)],
                     "home_color": m.get("home_color"), "away_color": m.get("away_color")})
    with _lock:
        groups = load_mass(data_dir)
        g = {"id": dt.datetime.now().strftime("%Y%m%d%H%M%S%f"), "geo": geo, "title": title, "subtitle": subtitle,
             "made_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "matches": rows, "videos": [video_file] if video_file else [],
             "status": "pending", "hits": None, "exact": None, "proof": None}
        groups.append(g)
        save_mass(data_dir, groups)
    return g


def check_mass(data_dir, log=print):
    """Пересчитывает статусы массовых прогнозов по проверенным матчам. Возвращает изменившиеся группы."""
    items = {i["key"]: i for i in load(data_dir)}
    groups = load_mass(data_dir)
    changed = []
    for g in groups:
        if g["status"] not in ("pending",):
            continue
        done, hits, exact = 0, 0, 0
        for r in g["matches"]:
            it = items.get(r["key"])
            if not it or it["status"] in ("pending", "manual"):
                continue
            if it["status"] == "void" or not it.get("real"):
                r["real"] = None
                r["result"] = "void"
                done += 1
                continue
            rh, ra = it["real"]
            ph, pa = r["pred"]
            r["real"] = [rh, ra]
            r["result"] = "exact" if (rh, ra) == (ph, pa) else ("outcome" if _outcome(rh, ra) == _outcome(ph, pa) else "miss")
            hits += r["result"] in ("exact", "outcome")
            exact += r["result"] == "exact"
            done += 1
        if done < len(g["matches"]):
            continue
        played = sum(1 for r in g["matches"] if r.get("result") != "void")
        g["hits"], g["exact"], g["played"] = hits, exact, played
        rate = hits / played if played else 0
        g["status"] = "void" if not played else ("hit" if rate >= 0.75 else "close" if rate >= 0.5 else "miss")
        g["checked_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        log(f"Массовый прогноз от {g['made_at'][:10]}: угадано {hits} из {played} → {g['status']}")
        changed.append(g)
    if changed:
        save_mass(data_dir, groups)
    return changed


MASS_T = {
    "pt": {"top": "Lembra do nosso palpite da rodada?", "made": "Palpite feito em {d}", "pred": "PALPITE", "real": "REAL",
           "hit": "ACERTAMOS {h} DE {n}!", "close": "QUASE TUDO: {h} DE {n}!",
           "cta": "Segue pra ver o palpite da próxima rodada!",
           "v_intro": "No dia {d}, a bolinha cravou os jogos da rodada. Bora conferir?",
           "v_hit": "Resultado: acertamos {h} de {n} jogos!", "v_close": "Resultado: {h} de {n} jogos certos. Quase tudo!",
           "v_cta": "Segue pra não perder o próximo palpite!",
           "title": "Palpite da rodada: acertamos {h} de {n} ✅", "desc": "No dia {d} a bolinha cravou a rodada. Resultado: {h} de {n} certos. {lines} Segue pro próximo palpite!",
           "tags": ["futebol", "palpite", "acertamos", "abolinhadecide", "fyp"]},
    "en": {"top": "Remember our gameweek prediction?", "made": "Prediction made on {d}", "pred": "PREDICTED", "real": "REAL",
           "hit": "WE GOT {h} OUT OF {n}!", "close": "SO CLOSE: {h} OUT OF {n}!",
           "cta": "Follow for next gameweek's prediction!",
           "v_intro": "On {d}, the balls predicted the whole gameweek. Let's check it!",
           "v_hit": "Result: we got {h} out of {n} matches right!", "v_close": "Result: {h} out of {n} right. So close!",
           "v_cta": "Follow so you don't miss the next prediction!",
           "title": "Gameweek prediction: {h} out of {n} right ✅", "desc": "On {d} the balls predicted the gameweek. Result: {h} out of {n} correct. {lines} Follow for the next one!",
           "tags": ["football", "premierleague", "prediction", "marblerace", "fyp"]},
    "pl": {"top": "Pamiętasz nasz typ na kolejkę?", "made": "Typ z {d}", "pred": "TYP", "real": "WYNIK",
           "hit": "TRAFILIŚMY {h} Z {n}!", "close": "PRAWIE WSZYSTKO: {h} Z {n}!",
           "cta": "Obserwuj, żeby nie przegapić kolejnego typu!",
           "v_intro": "{d} kulki wytypowały całą kolejkę. Sprawdźmy!",
           "v_hit": "Wynik: trafiliśmy {h} z {n} meczów!", "v_close": "Wynik: {h} z {n} trafionych. Prawie wszystko!",
           "v_cta": "Obserwuj, żeby nie przegapić następnego typu!",
           "title": "Typ na kolejkę: trafiliśmy {h} z {n} ✅", "desc": "{d} kulki wytypowały kolejkę. Wynik: {h} z {n} trafionych. {lines} Obserwuj!",
           "tags": ["pilkanozna", "typy", "trafione", "fyp"]},
}


def make_mass_proof_video(g, out_path, settings=None, data_dir=None, progress=None, seed=None):
    """Ролик-подтверждение массового прогноза: по строке на матч — наш счёт, реальный счёт, ✓/✗, итог «N из M»."""
    settings = settings or {}
    prog = progress or (lambda *_: None)
    rng = random.Random(seed)
    lang = GEOS.get(g.get("geo") or "BR", {}).get("lang", "pt")
    T = MASS_T.get(lang, MASS_T["pt"])
    rows = [r for r in g["matches"] if r.get("result") != "void"]
    n, hits = len(rows), int(g.get("hits") or 0)
    made = g["made_at"][:10]
    d_txt = f"{made[8:10]}/{made[5:7]}"
    kind = "hit" if g["status"] == "hit" else "close"
    theme = rng.choice(ZL.THEMES)
    from . import voice as VC
    cfg = VC.voice_cfg(settings, data_dir, required=settings.get("foot_voice", True))
    narr, beats, t = [], {}, 0.5
    texts = (("intro", T["v_intro"].format(d=d_txt)), ("rows", None), ("verdict", T["v_" + kind].format(h=hits, n=n)),
             ("cta", T["v_cta"]))
    for name, text in texts:
        beats[name] = t
        if name == "rows":
            t += 0.9 * n + 0.4
            continue
        if cfg:
            clip, _ = VC.say(text, cfg, lang)
            narr.append((t, clip))
            t += len(clip) / VC.SR + 0.3
        else:
            t += 2.6
    total = t + 1.2
    ts, es = ZL._ts, ZL._esc
    top_y, step = 520, min(190, 1000 // max(1, n))
    L = ["[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n",
         "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
         "Style: Top,Montserrat Black,58,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,6,3,8,60,60,120,1",
         "Style: Date,Montserrat ExtraBold,40,&H00101010,&H00FFFFFF,&H0000D7FF,&H0000D7FF,0,0,0,0,100,100,1,0,3,14,0,5,10,10,10,1",
         "Style: Lab,Montserrat ExtraBold,30,&H00C8C8C8,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,2,0,1,3,1,5,10,10,10,1",
         "Style: Row,Montserrat ExtraBold,44,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,4,10,10,10,1",
         "Style: Sc,Montserrat Black,52,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,5,10,10,10,1",
         "Style: Ok,Montserrat Black,60,&H0050E050,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,5,10,10,10,1",
         "Style: No,Montserrat Black,60,&H005050E8,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,5,10,10,10,1",
         "Style: Stamp,Montserrat Black,76,&H0050E050,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,2,-5,1,8,4,5,10,10,10,1",
         "Style: Rec,Montserrat ExtraBold,44,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,2,5,60,60,10,1",
         "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

    def ev(t0, t1, style, txt, layer=0):
        L.append(f"Dialogue: {layer},{ts(t0)},{ts(t1)},{style},,0,0,0,,{txt}")

    ev(0, total, "Top", f"{{\\fad(200,0)}}{es(T['top'])}")
    ev(0.2, total, "Date", f"{{\\pos(540,330)\\fad(200,0)}}{es(T['made'].format(d=d_txt + '/' + made[:4]))}")
    ev(beats["rows"], total, "Lab", f"{{\\pos(705,{top_y - 70})\\fad(200,0)}}{T['pred']}", 2)
    ev(beats["rows"], total, "Lab", f"{{\\pos(865,{top_y - 70})\\fad(200,0)}}{T['real']}", 2)
    row_t = []
    for i, r in enumerate(rows):
        y = top_y + i * step
        t0 = beats["rows"] + 0.15 + 0.9 * i
        row_t.append(t0)
        nm = f"{r['home'][:13]} x {r['away'][:13]}"
        ev(t0, total, "Row", f"{{\\pos(70,{y})\\fad(150,0)\\fs{40 if len(nm) > 22 else 44}}}{es(nm)}", 2)
        ev(t0, total, "Sc", f"{{\\pos(705,{y})\\fad(150,0)}}{r['pred'][0]}:{r['pred'][1]}", 2)
        ev(t0 + 0.35, total, "Sc", f"{{\\pos(865,{y})\\fad(120,0)\\t(0,160,\\fscx125\\fscy125)\\t(160,320,\\fscx100\\fscy100)}}{r['real'][0]}:{r['real'][1]}", 2)
        ok = r.get("result") in ("exact", "outcome")
        ev(t0 + 0.55, total, "Ok" if ok else "No", f"{{\\pos(1000,{y})\\fad(80,0)\\t(0,140,\\fscx140\\fscy140)\\t(140,300,\\fscx100\\fscy100)}}{'✓' if ok else '✗'}", 3)
    ev(beats["verdict"], total, "Stamp", f"{{\\pos(540,{min(1640, top_y + n * step + 130)})\\fad(80,0)\\t(0,160,\\fscx135\\fscy135)\\t(160,380,\\fscx100\\fscy100)}}{T[kind].format(h=hits, n=n)}", 4)
    ev(beats["cta"], total, "Rec", f"{{\\pos(540,1790)\\fad(200,0)}}{es(T['cta'])}", 3)

    tmp = tempfile.mkdtemp(prefix="mproof_")
    try:
        os.makedirs(os.path.join(tmp, "fonts"), exist_ok=True)
        ZL.copy_fonts(tmp)
        with open(os.path.join(tmp, "over.ass"), "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
        audio = ZL.synth_audio([], total, rng, [beats["verdict"]], total + 20, True) * (0.5 if narr else 1.0)
        for t0, clip in narr:
            i = int(t0 * ZL.SR)
            j = min(len(audio), i + len(clip))
            if i < j:
                audio[i:j] += clip[: j - i]
        audio = audio / (np.max(np.abs(audio)) or 1) * 0.9
        ZL.write_wav(os.path.join(tmp, "a.wav"), audio)
        bg = ZL.make_bg(theme, rng)
        fps = 30
        p = ZL._ffmpeg_writer(out_path, tmp, fps, "a.wav", 1080, 1920, settings.get("quality", "std"))
        nfr = int(total * fps)
        try:
            for k in range(nfr):
                tt = k / fps
                img = bg.copy()
                ov = img.copy()
                for i, r in enumerate(rows):
                    if tt < row_t[i]:
                        continue
                    y = top_y + i * step
                    ok = r.get("result") in ("exact", "outcome")
                    col = (60, 170, 60) if (ok and tt > row_t[i] + 0.55) else (40, 40, 40) if tt <= row_t[i] + 0.55 else (60, 60, 170)
                    cv2.rectangle(ov, (40, y - step // 2 + 12), (1040, y + step // 2 - 12), (18, 18, 18), -1)
                    cv2.rectangle(ov, (40, y - step // 2 + 12), (52, y + step // 2 - 12), col, -1)
                img = cv2.addWeighted(ov, 0.7, img, 0.3, 0)
                p.stdin.write(img.tobytes())
                if k % 30 == 0:
                    prog(f"Рендер подтверждения: {int(100 * k / nfr)}%", 0.1 + 0.88 * k / nfr)
            p.stdin.close()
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
    lines = " ".join(f"{r['home']} {r['real'][0]}x{r['real'][1]} {r['away']} {'✅' if r.get('result') in ('exact', 'outcome') else '❌'}."
                     for r in rows)
    cap = {"title": T["title"].format(h=hits, n=n), "description": T["desc"].format(d=d_txt, h=hits, n=n, lines=lines),
           "hashtags": T["tags"]}
    from . import tags as TG
    TG.apply(cap, "football", lang)
    return {"file": out_path, "match": f"{T['top']} {hits}/{n}", "score": f"{hits}/{n}", "status": g["status"],
            "duration": round(total, 1), "voice": bool(narr), "caption": cap}
