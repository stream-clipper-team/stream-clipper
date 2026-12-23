"""Автопилот: новости и расписание. Работает, пока открыта программа.

Новостной канал (все его шаблоны требуют источник) берёт темы из свежих новостей сам, утверждать ничего не нужно.
Остальные каналы идут по плану на неделю, который утверждает пользователь (в программе или кнопкой в Telegram).
Важная новость превращается в ролик сразу, вне расписания.
"""
import datetime as dt
import json
import os
import random
import re
import secrets
import threading
import time
import traceback

from clipper.utils import Cancelled, log

from . import make, news, tg
from .specs import IDEAS, KEYS_NEWS, KEYS_STATIC, TEMPLATES

BR = dt.timezone(dt.timedelta(hours=-3))   # Бразилиа, без перехода на летнее время
SLOTS = {"day": "дневной", "evening": "вечерний"}
PUB = {"day": ["12:00", "12:30", "13:00"], "evening": ["18:00", "19:00", "20:00"]}   # когда публиковать, время Бразилиа
DEF = {"enabled": False, "day": "11:00", "evening": "15:00", "lead": 90, "breaking": True, "breaking_max": 2, "tg_token": "", "tg_chat": "", "tg_name": "", "tg_code": ""}
WD = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
LOCK = threading.RLock()


def quiet(s, *_):
    """Журнал фоновой проверки: не мешает ходу текущей задачи и не зависит от кнопки «Стоп»."""
    try:
        print("[автопилот]", s, flush=True)
    except Exception:
        pass


def now():
    return dt.datetime.now(BR)


def at(day, hm):
    h, m = map(int, hm.split(":"))
    return dt.datetime.combine(dt.date.fromisoformat(day) if isinstance(day, str) else day, dt.time(h, m), BR)


def local(t):
    return t.astimezone().strftime("%H:%M")


def is_news(ch):
    return all(TEMPLATES[t]["need_source"] for t in ch["templates"])


class Auto:
    def __init__(self, data_dir, settings, model, start):
        """settings() → настройки программы; model() → модель ИИ; start(kind, fn) → True, если задача запущена."""
        self.data, self.settings, self.model, self.start = data_dir, settings, model, start
        self.dir = os.path.join(data_dir, "brshorts")
        self.offset, self.next_radar, self.next_tg, self.note, self.active = 0, 0, 0, "", None

    # ---------------------------------------------------------------- хранение
    def _p(self, n):
        return os.path.join(self.dir, n)

    def cfg(self):
        return {**DEF, **make._load(self._p("auto.json"), {})}

    def save_cfg(self, **kw):
        with LOCK:
            c = self.cfg()
            c.update(kw)
            make._save(self._p("auto.json"), c)
            return c

    def _get(self, n, d):
        return make._load(self._p(n), d)

    def _put(self, n, d):
        make._save(self._p(n), d)

    def keys(self):
        s = self.settings()
        return {k: (s.get(k) or "").strip() for k in ("api_key", "eleven_key", "pexels_key")}

    def channels(self):
        return make.get_config(self.data)["channels"]

    def tell(self, s, buttons=None):
        try:
            return tg.text(self.cfg(), s, buttons)
        except tg.TgError as e:
            quiet(e)
            return False

    # ---------------------------------------------------------------- новости
    def radar(self, log=quiet):
        """Собирает новости и просит редактора оценить новые. Возвращает список, свежие сверху."""
        old = {n["id"]: n for n in self._get("news.json", [])}
        got = news.collect(log)
        for n in got:
            if n["id"] in old:
                o = old[n["id"]]
                o["copies"], o["sources"] = max(o.get("copies", 1), n["copies"]), n["sources"]
                n.update({k: v for k, v in o.items() if k in ("imp", "kind", "template", "ru", "key", "used", "bad")})
        keep = got + [o for i, o in old.items() if o.get("used") and i not in {n["id"] for n in got} and news.age_h(o) < 24 * 30]
        fresh = [n for n in got if "imp" not in n][:40]
        if fresh and self.keys()["api_key"]:
            try:
                news.judge(fresh, [n.get("ru") or n["title"] for n in keep if n.get("used")], self.keys()["api_key"], self.model(), KEYS_NEWS, log)
            except Exception as e:
                log(f"Оценка новостей не удалась: {str(e)[:120]}")
        with LOCK:
            cur = {n["id"]: n for n in self._get("news.json", [])}      # пока ждали ИИ, новость могли использовать
            for n in keep:
                if cur.get(n["id"], {}).get("used"):
                    n["used"] = cur[n["id"]]["used"]
            self._put("news.json", keep[:400])
        return keep

    def _mark(self, nid, **kw):
        with LOCK:
            L = self._get("news.json", [])
            for n in L:
                if n["id"] == nid:
                    n.update(kw)
            self._put("news.json", L)

    def pick_news(self, items, max_h=72):
        used = [n["title"] for n in items if n.get("used")]
        ok = [n for n in items if n.get("imp", 0) >= 5 and not n.get("used") and not n.get("bad") and news.age_h(n) <= max_h and not any(news.alike(n["title"], u) for u in used)]
        return sorted(ok, key=lambda n: -(n["imp"] + min(n.get("copies", 1), 6) * .25 - news.age_h(n) / 24))

    def make_news(self, ch, n):
        n = dict(n)
        body, err = "", ""
        for v in [n] + list(n.get("alt") or []):      # тот же сюжет может быть открыт на другом сайте
            try:
                body = v.get("body") or make.writer.fetch_article(v["link"])
            except Exception as e:
                err = str(e)[:100]
                continue
            n.update(link=v["link"], source=v["source"])
            break
        if not body:
            self._mark(n["id"], bad=err)
            raise RuntimeError(f"Не удалось прочитать статью «{n['title'][:60]}»")
        w = dt.datetime.fromisoformat(n["when"]).astimezone(BR)
        kind = {"oficial": "ato ou dado oficial", "declaracao": "declaração ou proposta, NÃO é decisão", "rumor": "RUMOR, sem confirmação oficial"}[n["kind"]]
        src = f"Fonte: {n['source']}\nPublicado: {w:%d/%m/%Y %H:%M} (há {news.age_h(n):.0f} h)\nTipo: {kind}\nTítulo: {n['title']}\n{body}"
        tpl = n["template"] if n["template"] in ch["templates"] else ""
        r = make.make_short({"channel": ch["name"], "template": tpl, "topic": n["title"], "keys": n.get("key") or "", "source": src, "news": {"age_h": news.age_h(n), "kind": n["kind"]}},
                            self.data, self.settings()["output_dir"], self.keys(), self.model())
        self._mark(n["id"], used=now().isoformat(timespec="minutes"))
        r.update(link=n["link"], source=n["source"], ru=n["ru"])
        return r

    # ---------------------------------------------------------------- план на неделю
    def plan(self):
        return self._get("plan.json", [])

    def ask_topics(self, slots, avoid):
        """Темы для пустых мест плана: ИИ предлагает новые, без него берём из запаса."""
        seen, out = set(avoid), [None] * len(slots)
        key = self.keys()["api_key"]
        if key:
            import anthropic
            lst = "\n".join(f"{i}. шаблон {s['template']} ({TEMPLATES[s['template']]['name']}: {TEMPLATES[s['template']]['hint']}), канал «{s['channel']}»" for i, s in enumerate(slots))
            ex = "\n".join(f"{t}: " + "; ".join(x[0] for x in v[:4]) for t, v in IDEAS.items() if t != "poker")
            prompt = (f"Составь темы шортсов для бразильских каналов о ставках и казино: предостережения, мануалы по безопасности, мифы с проверяемым расчётом. Аудитория в Бразилии, действует запрет bets.\n"
                      f"Места плана:\n{lst}\n\nПримеры:\n{ex}\n\nПравила: одна тема на место, до 90 букв, по-русски; все разные; mito — только то, что проверяется простым расчётом (впиши его в скобках); poker — «Раздача»; "
                      f"не учить выигрывать, не советовать, где ставить, как обойти блокировку; без футбола, брендов контор и имён. Ключи (2 штуки, точное написание, без объёмов) — только отсюда: {KEYS_STATIC}.\n"
                      f"Уже было, не повторять: {' | '.join(list(avoid)[-80:]) or '—'}\n\nОтветь только JSON: [{{\"i\":0,\"topic\":\"\",\"keys\":\"\"}}]")
            try:
                r = anthropic.Anthropic(api_key=key).messages.create(model=self.model(), max_tokens=6000, messages=[{"role": "user", "content": prompt}])
                m = re.search(r"\[.*\]", "".join(b.text for b in r.content if getattr(b, "type", "") == "text"), re.S)
                for x in json.loads(m.group(0), strict=False):
                    t = str(x.get("topic") or "").strip()[:140]
                    if t and (t not in seen or slots[int(x["i"])]["template"] == "poker"):
                        out[int(x["i"])] = (t, re.sub(r"\s*\(.*?\)", "", str(x.get("keys") or "")))
                        seen.add(t)
            except Exception as e:
                log(f"ИИ не составил темы ({str(e)[:100]}), беру из запаса")
        for i, s in enumerate(slots):
            if not out[i]:
                pool = IDEAS.get(s["template"]) or [("", "")]
                free = [x for x in pool if x[0] not in seen] or pool
                out[i] = random.choice(free)
                seen.add(out[i][0])
        return out

    def draft(self, days=7):
        """Черновик на 7 дней после последнего запланированного дня."""
        with LOCK:
            P, today = self.plan(), now().date()
            last = max([dt.date.fromisoformat(x["date"]) for x in P] + [today - dt.timedelta(days=1 if now() < at(today, self.cfg()["day"]) - dt.timedelta(hours=2) else 0)])
            first, pid, new = max(last + dt.timedelta(days=1), today), secrets.token_hex(3), []
            for ch in self.channels():
                if is_news(ch):
                    continue
                tp = [t for t in ch["templates"] if not TEMPLATES[t]["need_source"]]
                for d in range(days):
                    for k, sl in enumerate(SLOTS):
                        new.append({"id": secrets.token_hex(4), "plan": pid, "date": (first + dt.timedelta(days=d)).isoformat(), "slot": sl, "channel": ch["name"],
                                    "template": tp[(d * 2 + k + (d // max(1, len(tp) // 2) if len(tp) % 2 == 0 else 0)) % len(tp)], "ok": False, "status": ""})
        if not new:
            raise RuntimeError("Постоянных каналов нет: план нужен только каналам с шаблонами без новостей")
        log("Составляю план на неделю…", .3)
        avoid = [x["topic"] for x in P] + [h.get("topic") or "" for h in self._get("history.json", [])[:80]]
        for x, (t, k) in zip(new, self.ask_topics(new, avoid)):
            x.update(topic=t, keys=k)
        new.sort(key=lambda x: (x["date"], x["slot"] != "day"))
        with LOCK:
            old = (now().date() - dt.timedelta(days=21)).isoformat()
            self._put("plan.json", [x for x in self.plan() if x["date"] >= old] + new)
        self.offer(pid)
        return {"message": f"План на {days} дней готов, проверь и утверди", "dir": None}

    def offer(self, pid):
        L = [x for x in self.plan() if x["plan"] == pid]
        txt, day = ["📅 План постоянных тем. Проверьте и утвердите:"], ""
        for x in L:
            if x["date"] != day:
                day = x["date"]
                d = dt.date.fromisoformat(day)
                txt.append(f"\n{WD[d.weekday()]} {d:%d.%m}")
            txt.append(f"{'☀️' if x['slot'] == 'day' else '🌙'} {x['topic']} [{TEMPLATES[x['template']]['name']}]")
        parts, cur = [], ""
        for l in txt:
            if len(cur) + len(l) > 3500:
                parts, cur = parts + [cur], ""
            cur += l + "\n"
        for i, p in enumerate(parts + [cur]):
            self.tell(p, [[{"text": "✅ Утвердить", "callback_data": f"ok:{pid}"}, {"text": "🔄 Другие темы", "callback_data": f"new:{pid}"}]] if i == len(parts) else None)

    def approve(self, pid=None):
        with LOCK:
            P = self.plan()
            n = 0
            for x in P:
                if not x["ok"] and (pid is None or x["plan"] == pid):
                    x["ok"], n = True, n + 1
            self._put("plan.json", P)
        return n

    def edit(self, items):
        by = {str(i.get("id")): i for i in items if isinstance(i, dict)}
        with LOCK:
            P = self.plan()
            for x in P:
                i = by.get(x["id"])
                if i and not x["status"]:
                    x["topic"], x["keys"] = str(i.get("topic") or x["topic"]).strip()[:200], str(i.get("keys") or "").strip()[:200]
                    if i.get("template") in TEMPLATES and not TEMPLATES[i["template"]]["need_source"]:
                        x["template"] = i["template"]
            self._put("plan.json", P)

    def redo(self, ids=None, pid=None):
        """Другие темы для выбранных строк или для всего неутверждённого плана."""
        P = [x for x in self.plan() if not x["status"] and (x["id"] in ids if ids else x["plan"] == pid and not x["ok"])]
        if P:
            new = {x["id"]: t for x, t in zip(P, self.ask_topics(P, [x["topic"] for x in self.plan()]))}
            with LOCK:
                cur = self.plan()
                for x in cur:
                    if x["id"] in new:
                        x["topic"], x["keys"] = new[x["id"]]
                self._put("plan.json", cur)
        if pid:
            self.offer(pid)
        return {"message": "Темы заменены", "dir": None}

    # ---------------------------------------------------------------- выпуск роликов
    def send(self, r, when, head=""):
        """Ролик и тексты для публикации в Telegram."""
        cap = (f"{head}\n" if head else "") + f"{r['channel']} · {r['template']}\n" + (f"Публиковать: {when}\n" if when else "") + (f"Новость: {r['ru']}\n" if r.get("ru") else "")
        c = self.cfg()
        try:
            if tg.video(c, r["file"], cap.strip()):
                with open(r["pub"], encoding="utf-8") as f:
                    tg.text(c, f.read().strip() + (f"\n\nИсточник: {r['link']}" if r.get("link") else ""))
        except (tg.TgError, OSError) as e:
            log(str(e))

    def run_slot(self, day, slot, force=False):
        """Один выпуск: по ролику на канал. Что не вышло, повторим позже (до трёх раз)."""
        rid = f"{day} {slot}"
        with LOCK:
            runs = self._get("runs.json", {})
            st = runs.setdefault(rid, {"done": [], "tries": 0})
            st.update(tries=st["tries"] + 1, last=time.time())
            self._put("runs.json", dict(sorted(runs.items())[-60:]))
        chs, made, bad, wait = self.channels(), [], [], []
        items = self.radar(log) if any(is_news(c) and c["name"] not in st["done"] for c in chs) else []
        for i, ch in enumerate(chs):
            if ch["name"] in st["done"]:
                continue
            log(f"{SLOTS[slot].capitalize()} выпуск: {ch['name']}")
            it = None
            try:
                if is_news(ch):
                    r, err = None, "Нет подходящей свежей новости"
                    for n in (self.pick_news(items) or self.pick_news(items, 168))[:3]:
                        try:
                            r = self.make_news(ch, n)
                            break
                        except Cancelled:
                            raise
                        except Exception as e:
                            err = str(e)
                            log(f"⚠ {err}")
                            if re.search(r"ElevenLabs|ключ|голос", err, re.I):
                                break
                    if not r:
                        raise RuntimeError(err)
                else:
                    it = next((x for x in self.plan() if x["date"] == day and x["slot"] == slot and x["channel"] == ch["name"] and x["status"] != "готов"), None)
                    if force and not it:
                        tpl = random.choice([t for t in ch["templates"] if not TEMPLATES[t]["need_source"]])
                        topic, kw = self.ask_topics([{"template": tpl, "channel": ch["name"]}], [x["topic"] for x in self.plan()])[0]
                        it = {"id": "", "channel": ch["name"], "template": tpl, "topic": topic, "keys": kw, "ok": True}
                    if not it or not (it["ok"] or force):
                        wait.append(ch["name"])
                        continue
                    r = make.make_short({k: it[k] for k in ("channel", "template", "topic", "keys")}, self.data, self.settings()["output_dir"], self.keys(), self.model())
                t = at(day, PUB[slot][min(i, 2)])
                made.append((r, f"{t:%H:%M} Бразилиа, {local(t)} у вас"))
                st["done"].append(ch["name"])
            except Cancelled:
                st["tries"] = 9
                self._save_run(rid, st)
                raise
            except Exception as e:
                traceback.print_exc()
                bad.append(f"{ch['name']}: {str(e)[:200]}")
                log(f"⚠ {bad[-1]}")
            if it:
                self._status(it["id"], "готов" if ch["name"] in st["done"] else "")
            self._save_run(rid, st)
        if made:
            self.tell(f"🎬 {SLOTS[slot].capitalize()} выпуск: готово роликов {len(made)}")
            for r, w in made:
                self.send(r, w)
        if wait and not st.get("warned"):
            st["warned"] = True
            self._save_run(rid, st)
            self.tell("⏸ План на сегодня не утверждён, ролики не сделаны: " + ", ".join(wait) + ". Утвердите план кнопкой в сообщении с планом или в программе.")
        if bad and st["tries"] >= 3:
            self.tell("⚠ Не получилось после трёх попыток:\n" + "\n".join(bad))
        return {"message": f"{SLOTS[slot].capitalize()} выпуск: готово {len(made)}" + (f", не получилось {len(bad)}" if bad else "") + (f", ждут утверждения плана: {len(wait)}" if wait else ""),
                "dir": os.path.dirname(os.path.dirname(made[0][0]["file"])) if made else None, "files": [r["file"] for r, _ in made]}

    def _save_run(self, rid, st):
        with LOCK:
            r = self._get("runs.json", {})
            r[rid] = st
            self._put("runs.json", r)

    def _status(self, iid, s):
        with LOCK:
            P = self.plan()
            for x in P:
                if x["id"] == iid:
                    x["status"] = s
            self._put("plan.json", P)

    def run_breaking(self, n):
        ch = next(c for c in self.channels() if is_news(c))
        log(f"Важная новость: {n['ru']}")
        with LOCK:
            b = self._get("breaking.json", [])
            self._put("breaking.json", [[now().date().isoformat(), n["id"]]] + b[:60])
        r = self.make_news(ch, n)
        self.send(r, "сейчас", "🔥 ВАЖНОЕ, публикуйте сразу")
        return {"message": f"Важная новость: ролик готов — {n['ru']}", "dir": r["dir"], "files": [r["file"]]}

    # ---------------------------------------------------------------- фоновая работа
    def window(self, slot, day=None):
        """Когда выпуск можно делать: от старта (срок минус запас) до конца окна."""
        c, day = self.cfg(), day or now().date()
        start = at(day, c[slot]) - dt.timedelta(minutes=int(c["lead"]))
        end = at(day, c["evening"]) - dt.timedelta(minutes=int(c["lead"])) if slot == "day" else at(day, "22:30")
        return start, end

    def due(self):
        t, day = now(), now().date().isoformat()
        runs = self._get("runs.json", {})
        for slot in SLOTS:
            a, b = self.window(slot)
            if a <= t < b:
                st = runs.get(f"{day} {slot}", {})
                left = []
                for c in self.channels():
                    if c["name"] in st.get("done", []):
                        continue
                    it = next((x for x in self.plan() if x["date"] == day and x["slot"] == slot and x["channel"] == c["name"]), None)
                    if is_news(c) or (it and it["ok"]) or not st.get("warned"):
                        left.append(c)
                if left and st.get("tries", 0) < 3 + (1 if st.get("warned") else 0) and time.time() - st.get("last", 0) > 900:
                    return day, slot
        return None

    def tick(self):
        c = self.cfg()
        if c["tg_token"] and time.time() >= self.next_tg:
            self.next_tg = time.time() + 15
            self.poll()
        if not c["enabled"] or not self.keys()["api_key"] or not self.keys()["eleven_key"]:
            return
        d = self.due()
        if d and self.start("brauto", lambda: self.run_slot(*d)):
            return
        if time.time() >= self.next_radar:
            self.next_radar = time.time() + 20 * 60
            items = self.radar()
            ch = next((x for x in self.channels() if is_news(x)), None)
            if c["breaking"] and ch and ch["voice"]:
                today = [x for x in self._get("breaking.json", []) if x[0] == now().date().isoformat()]
                tried = {x[1] for x in self._get("breaking.json", [])}
                hot = [n for n in self.pick_news(items, 8) if n["imp"] >= 8 and n["kind"] != "rumor" and n["id"] not in tried]
                if hot and len(today) < int(c["breaking_max"]) and not self.start("brauto", lambda: self.run_breaking(hot[0])):
                    self.next_radar = time.time() + 120     # программа занята — попробуем через две минуты
        static = [x for x in self.channels() if not is_news(x)]
        P = self.plan()
        if static and time.time() - self._get("draft.json", {"t": 0})["t"] > 6 * 3600:
            last = max([x["date"] for x in P] or ["2000-01-01"])
            if last <= (now().date() + dt.timedelta(days=1)).isoformat() and self.start("brauto", self.draft):
                self._put("draft.json", {"t": time.time()})

    def poll(self):
        """Привязка чата по коду и кнопки плана. Слушаем только свой чат."""
        c = self.cfg()
        try:
            up = tg.call(c["tg_token"], "getUpdates", timeout=20, offset=self.offset, limit=50, allowed_updates=["message", "callback_query"])
            self.note = ""
        except tg.TgError as e:
            self.note = str(e)
            self.next_tg = time.time() + 60
            return
        for u in up:
            self.offset = u["update_id"] + 1
            m, q = u.get("message") or {}, u.get("callback_query")
            if m and not c["tg_chat"] and c["tg_code"] and (m.get("text") or "").strip() == f"/start {c['tg_code']}":
                c = self.save_cfg(tg_chat=str(m["chat"]["id"]), tg_code="")
                self.tell("✅ Подключено. Сюда будут приходить готовые ролики, важные новости и план на неделю.")
            if q and str((q.get("message") or {}).get("chat", {}).get("id")) == str(c["tg_chat"]):
                act, _, pid = (q.get("data") or "").partition(":")
                ans = "Готово"
                if act == "ok":
                    n = self.approve(pid)
                    ans = f"План утверждён, тем: {n}" if n else "Уже утверждён"
                    if n:
                        self.tell("✅ " + ans)
                elif act == "new":
                    ans = "Подбираю другие темы…" if self.start("brauto", lambda p=pid: self.redo(pid=p)) else "Программа занята, нажмите чуть позже"
                try:
                    tg.call(c["tg_token"], "answerCallbackQuery", callback_query_id=q["id"], text=ans)
                except tg.TgError:
                    pass

    def current(self):
        """Выпуск для кнопки «Сделать сейчас»."""
        t = now()
        return t.date().isoformat(), "day" if t < self.window("evening")[0] else "evening"

    def loop(self):
        time.sleep(20)
        while True:
            try:
                self.tick()
            except Exception:
                traceback.print_exc()
            time.sleep(10)

    # ---------------------------------------------------------------- для страницы
    def connect(self, token):
        token = (token or "").strip()
        if not token:
            return self.save_cfg(tg_token="", tg_chat="", tg_name="", tg_code="")
        if not re.fullmatch(r"\d{5,15}:[\w-]{30,60}", token):
            raise RuntimeError("Это не похоже на токен бота. Он выглядит так: 123456789:AA…")
        me = tg.call(token, "getMe", timeout=20)
        self.offset = 0
        return self.save_cfg(tg_token=token, tg_chat="", tg_name=me["username"], tg_code=secrets.token_hex(4))

    def view(self):
        c, t = self.cfg(), now()
        k = self.keys()
        need = [n for f, n in (("api_key", "ключ Claude"), ("eleven_key", "ключ ElevenLabs"), ("pexels_key", "ключ Pexels (фон)")) if not k[f]]
        need += [f"голос канала «{x['name']}»" for x in self.channels() if not x["voice"]]
        runs, nxt = self._get("runs.json", {}), []
        for d in (0, 1):
            for s in SLOTS:
                day = t.date() + dt.timedelta(days=d)
                r = at(day, c[s])
                st = runs.get(f"{day} {s}", {})
                if r > t - dt.timedelta(hours=6) and len(nxt) < 3:
                    nxt.append({"slot": SLOTS[s], "ready": f"{r:%H:%M}", "local": local(r), "day": "сегодня" if d == 0 else "завтра", "done": len(st.get("done", []))})
        P = [x for x in self.plan() if x["date"] >= t.date().isoformat()]
        for x in P:
            d = dt.date.fromisoformat(x["date"])
            x["when"] = f"{WD[d.weekday()]} {d:%d.%m}"
        nw = [{**{q: n.get(q) for q in ("ru", "title", "link", "source", "imp", "kind", "used", "copies")}, "age": round(news.age_h(n))} for n in self._get("news.json", []) if news.age_h(n) < 72]
        nw.sort(key=lambda n: (-(n["imp"] or 0), n["age"]))
        return {"cfg": {q: c[q] for q in ("enabled", "day", "evening", "lead", "breaking", "breaking_max", "tg_name")}, "tg": "ok" if c["tg_chat"] else ("wait" if c["tg_token"] else ""),
                "tg_link": f"https://t.me/{c['tg_name']}?start={c['tg_code']}" if c["tg_token"] and not c["tg_chat"] else "", "tg_note": self.note, "need": need, "next": nxt, "plan": P,
                "news": nw[:12], "static_templates": [{"id": q, "name": v["name"]} for q, v in TEMPLATES.items() if not v["need_source"]]}

    def set(self, d):
        up = {}
        for k in ("day", "evening"):
            if re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", str(d.get(k) or "")):
                up[k] = d[k]
        for k in ("enabled", "breaking"):
            if k in d:
                up[k] = bool(d[k])
        for k, a, b in (("lead", 20, 240), ("breaking_max", 1, 6)):
            if str(d.get(k) or "").isdigit():
                up[k] = min(b, max(a, int(d[k])))
        c = {**self.cfg(), **up}
        if at("2026-01-01", c["day"]) >= at("2026-01-01", c["evening"]):
            raise RuntimeError("Вечерний выпуск должен быть позже дневного")
        self.save_cfg(**up)
        self.next_radar = 0 if up.get("enabled") else self.next_radar
