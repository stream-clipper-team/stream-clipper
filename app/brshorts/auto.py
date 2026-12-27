"""Автовыпуск: новости и расписание. Работает, пока открыта программа.

Новостной канал (все его шаблоны требуют источник) берёт темы из свежих новостей сам, утверждать ничего не нужно.
Остальные каналы идут по плану на три дня, который утверждает пользователь (в программе или кнопкой в Telegram).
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

from . import keys as K
from . import make, news, sheet, tg, voice
from .specs import IDEAS, TEMPLATES, VOLUME

BR = dt.timezone(dt.timedelta(hours=-3))   # Бразилиа, без перехода на летнее время
SLOTS = {"day": "дневной", "evening": "вечерний"}
PUB = {"day": ["12:00", "12:30", "13:00"], "evening": ["18:00", "19:00", "20:00"]}   # когда публиковать, время Бразилиа
DEF = {"enabled": False, "day": "11:00", "evening": "15:00", "lead": 90, "breaking": True, "breaking_max": 2, "radar": 60, "tg_token": "", "tg_chat": "", "tg_name": "", "tg_code": "", "sheet": "", "sheet_url": ""}
WD = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
DAYS = 3        # на столько дней вперёд держим план: больше не висит
NEWS_OLD = 72   # часов: новость старше уже не актуальна
NEWS_DAY = 3    # новостных роликов в день, вместе с важными
LOCK = threading.RLock()
order = lambda p: (p[0], p[1] != "day")     # (дата, выпуск) по порядку


def quiet(s, *_):
    """Журнал фоновой проверки: не мешает ходу текущей задачи и не зависит от кнопки «Стоп»."""
    try:
        print("[автовыпуск]", s, flush=True)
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
        self.offset, self.next_radar, self.next_tg, self.note = 0, 0, 0, ""
        self.next_sheet, self.sheet_at, self.sheet_hash, self.sheet_note, self.news_note = 0, 0, "", "", ""
        self.eleven, self.eleven_at, self.eleven_key = {}, 0, ""
        base = K.default(dict(VOLUME)) if not K.VOL else K.parse(K.text())
        try:
            K.apply(K.parse(make._load(self._p("keys.json"), {}).get("text") or K.text(base)), VOLUME)
        except RuntimeError:
            K.apply(base, VOLUME)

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
        return {k: (s.get(k) or "").strip() for k in ("api_key", "eleven_key", "pixabay_key", "openai_key")}

    def credits(self):
        """Остаток озвучки ElevenLabs. Спрашиваем в фоне раз в пять минут и после каждого ролика, страницу это не задерживает."""
        k = self.keys()["eleven_key"]
        if not k:
            return {}
        if k != self.eleven_key or time.time() - self.eleven_at > 300:
            self.eleven = self.eleven if k == self.eleven_key else {}
            self.eleven_key, self.eleven_at = k, time.time()

            def ask():
                got = voice.balance(k)
                if k == self.eleven_key:
                    self.eleven = got
            threading.Thread(target=ask, daemon=True).start()
        return self.eleven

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
                n.update({k: v for k, v in o.items() if k in ("imp", "kind", "template", "ru", "key", "used", "bad", "person", "skip")})
        keep = got + [o for i, o in old.items() if o.get("used") and i not in {n["id"] for n in got} and news.age_h(o) < 24 * 30]
        fresh = [n for n in got if "imp" not in n or "person" not in n and not n.get("used")][:40]
        if fresh and self.keys()["api_key"]:
            self.news_note = ""
            try:
                news.judge(fresh, [n.get("ru") or n["title"] for n in keep if n.get("used")], self.keys()["api_key"], self.model(), ", ".join(K.NEWS), log)
            except Exception as e:
                self.news_note = f"ИИ не оценил новости: {str(e)[:160]}. Повторю при следующей проверке"
                log(self.news_note)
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

    # очередь новостей: что закрепил пользователь, идёт первым; пусто — программа выбирает сама
    def queue(self):
        return self._get("queue.json", [])

    def queue_add(self, nid):
        with LOCK:
            Q = self.queue()
            n = next((n for n in self._get("news.json", []) if n["id"] == nid), None)
            if not n or n.get("used"):
                raise RuntimeError("Этой новости уже нет в списке или ролик по ней сделан")
            if any(q["id"] == nid for q in Q):
                return
            if len(Q) >= NEWS_DAY:
                raise RuntimeError(f"В очереди уже {NEWS_DAY} новости, больше в день не выходит. Убери одну и добавь эту")
            self._put("queue.json", Q + [n])
            self._mark(nid, skip=False)

    def queue_del(self, nid, skip=True):
        """Убрать новость из ближайших. skip — и саму программу просим её не брать."""
        with LOCK:
            self._put("queue.json", [q for q in self.queue() if q["id"] != nid])
            if skip:
                self._mark(nid, skip=True)

    def queue_up(self, nid):
        with LOCK:
            Q = self.queue()
            i = next((i for i, q in enumerate(Q) if q["id"] == nid), 0)
            if i:
                Q[i - 1], Q[i] = Q[i], Q[i - 1]
                self._put("queue.json", Q)

    def news_today(self, day=None):
        ch = {c["name"] for c in self.channels() if is_news(c)}
        day = day or now().date().isoformat()
        return sum(1 for x in self._get("made.json", []) if x["date"] == day and x["channel"] in ch and x["slot"] != "вручную")

    def news_slots(self, days=2):
        """Ближайшие обычные выпуски новостного канала, которые ещё не сняты: [(день, выпуск)]."""
        ch = next((c["name"] for c in self.channels() if is_news(c)), None)
        runs, t, out = self._get("runs.json", {}), now(), []
        for d in range(days if ch else 0):
            day = (t.date() + dt.timedelta(days=d)).isoformat()
            out += [(day, s) for s in SLOTS if t < self.window(s, day)[1] and ch not in runs.get(f"{day} {s}", {}).get("done", [])]
        return out

    def lineup(self):
        """Что и когда выйдет на новостном канале: закреплённое пользователем, на остальные места — выбор программы."""
        Q, out, cnt = list(self.queue()), [], {}
        auto = [n for n in self.pick_news(self._get("news.json", []))]
        for day, s in self.news_slots(3):
            if len(out) >= max(2, len(self.queue())):
                break
            cnt.setdefault(day, self.news_today(day))
            for extra in range(NEWS_DAY if s == "evening" else 1):
                if cnt[day] >= NEWS_DAY or (extra and not Q):
                    break
                n, mine = (Q.pop(0), True) if Q else (auto.pop(0) if auto else None, False)
                cnt[day] += 1
                out.append({"day": day, "slot": s, "mine": mine, "id": n["id"] if n else "", "ru": (n.get("ru") or n["title"]) if n else "", "link": n["link"] if n else "", "imp": n.get("imp") if n else None})
        for x in out:
            d = dt.date.fromisoformat(x["day"])
            x["when"] = f"{WD[d.weekday()]} {d:%d.%m}"
        return out

    def pick_news(self, items, max_h=NEWS_OLD):
        used = [n["title"] for n in items if n.get("used")]
        inq = {q["id"] for q in self.queue()}
        ok = [n for n in items if n["id"] not in inq and not n.get("skip") and n.get("imp", 0) >= 5 and n.get("person") is False and not n.get("used") and not n.get("bad") and news.age_h(n) <= max_h and not any(news.alike(n["title"], u) for u in used)]
        return sorted(ok, key=lambda n: -(n["imp"] + min(n.get("copies", 1), 6) * .25 - news.age_h(n) / 24))

    def make_news(self, ch, n, **more):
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
        src = f"REGRA DO EDITOR: não cite nomes de pessoas investigadas, acusadas ou suspeitas e não afirme culpa de ninguém.\nFonte: {n['source']}\nPublicado: {w:%d/%m/%Y %H:%M} (há {news.age_h(n):.0f} h)\nTipo: {kind}\nTítulo: {n['title']}\n{body}"
        # из подходящих новости берём шаблон, которого на канале давно не было
        fits = [t for t in (n["template"] if isinstance(n["template"], list) else [n["template"]]) if t in ch["templates"]]
        past = [h.get("template") for h in self._get("history.json", []) if h.get("channel") == ch["name"]][:10]
        fits.sort(key=lambda t: -(past.index(t) if t in past else 99))
        req = {"channel": ch["name"], "topic": n["title"], "keys": n.get("key") or "", "source": src, "news": {"age_h": news.age_h(n), "kind": n["kind"]}, **more}
        for tpl in dict.fromkeys((fits or [""])[:1] + (["urgente"] if "urgente" in ch["templates"] else [])):
            try:
                r = make.make_short({**req, "template": tpl}, self.data, self.settings()["output_dir"], self.keys(), self.model())
                break
            except RuntimeError as e:
                if "не смог написать сценарий" not in str(e) or tpl == "urgente":
                    raise
                log(f"Шаблон «{TEMPLATES[tpl]['name'] if tpl else '—'}» этой новости не подошёл, беру «Срочно»")
        else:
            raise RuntimeError("Ни один шаблон не подошёл новости")
        self._mark(n["id"], used=now().isoformat(timespec="minutes"))
        r.update(link=n["link"], source=n["source"], ru=n["ru"], keys=n.get("key") or "")
        return r

    # ---------------------------------------------------------------- ключи
    def set_keys(self, text):
        L = K.parse(text)
        K.apply(L, VOLUME)
        self._put("keys.json", {"text": K.text(L), "at": now().isoformat(timespec="minutes")})

    def wait_keys(self, add=(), used=()):
        """Очередь ключей, у которых убрали тему: они получат новую первыми."""
        with LOCK:
            W = [k for k in self._get("wait.json", []) if k not in used]
            W += [k for k in dict.fromkeys(add) if k in K.KEYS and k not in W]
            self._put("wait.json", W)
        return W

    def assign(self, channel, items):
        """Ставит ключ и шаблон местам, у которых ключа нет. Сначала ключи из очереди."""
        ch = next((c for c in self.channels() if c["name"] == channel), None)
        tp = [t for t in (ch or {}).get("templates", []) if not TEMPLATES[t]["need_source"]]
        past = self.pairs(channel, self.plan())
        for x in items:
            if tp and not K.main(x.get("keys")):
                x["keys"], x["template"] = K.choose(tp, past, VOLUME, self.wait_keys())
                self.wait_keys(used=[x["keys"]])
            past.insert(0, (K.main(x.get("keys")), x["template"]))

    def clear(self):
        """Удаляет все неснятые темы и запас. Ключи возвращаются в очередь, темы больше не предлагаются."""
        with LOCK:
            P, R = self.plan(), self._get("reserve.json", [])
            out = [x for x in P if not x["status"]] + R
            self._put("plan.json", [x for x in P if x["status"]])
            self._put("reserve.json", [])
            self._put("dropped.json", ([x["topic"] for x in out if x["topic"]] + self._get("dropped.json", []))[:150])
            self.wait_keys(add=sorted({K.main(x.get("keys")) for x in out}, key=lambda k: -VOLUME.get(k, 0)))
            self._put("draft.json", {"t": time.time()})      # шесть часов программа сама новый план не составляет

    def key_stats(self):
        """Ключи с числом роликов: сколько вышло, когда последний, сколько стоит в плане."""
        made = [x for x in self._get("made.json", [])]
        plan = [K.main(x["keys"]) for x in self.plan() if not x["status"] and x["topic"] and x["date"] >= now().date().isoformat()]
        W, res = self._get("wait.json", []), []
        for k, g in K.GROUP.items():
            L = [x["date"] for x in made if K.main(x["keys"]) == k]
            res.append({"key": k, "vol": VOLUME.get(k, 0), "group": ", ".join(g), "n": len(L), "last": max(L, default=""), "plan": plan.count(k), "wait": k in W})
        return res

    # ---------------------------------------------------------------- план на три дня
    def plan(self):
        return self._get("plan.json", [])

    def ask_topics(self, slots, avoid):
        """Темы для мест плана, у которых уже есть ключ и шаблон: ИИ предлагает новые, без него берём из запаса. → [(тема, ключи, заголовок)]"""
        seen, out, want = set(avoid), [None] * len(slots), []
        for s in slots:
            k = K.main(s.get("keys"))
            want.append(k if K.fits(k, s["template"]) else K.main(K.clean("", s["template"], VOLUME)))
        key = self.keys()["api_key"]
        if key:
            import anthropic
            lst = "\n".join(f"{i}. шаблон {s['template']} ({TEMPLATES[s['template']]['name']}: {TEMPLATES[s['template']]['hint']}), канал «{s['channel']}», ГЛАВНЫЙ КЛЮЧ «{want[i]}»{' (' + K.HINT[want[i]] + ')' if want[i] in K.HINT else ''}" for i, s in enumerate(slots))
            ex = "\n".join(f"{t}: " + "; ".join(x[0] for x in v[:4]) for t, v in IDEAS.items() if t != "poker")
            prompt = (f"Составь темы шортсов для бразильских каналов о ставках и казино: предостережения, мануалы по безопасности, мифы с проверяемым расчётом. Аудитория в Бразилии, действует запрет bets.\n"
                      f"Места плана:\n{lst}\n\nПримеры:\n{ex}\n\nПравила: тема должна быть именно про то, что ищет человек по главному ключу своего места; одна тема на место, до 90 букв, по-русски; все разные; mito, cem, derrete, expect — только то, что проверяется простым расчётом (впиши его в скобках); falso — что с чем сравниваем (поддержка, страница, приложение, чек), но не «настоящий сайт ставок»: они под запретом; msg — какое сообщение разбираем; boato — два утверждения, правда и выдумка; poker — «Раздача»; "
                      f"не учить выигрывать, не советовать, где ставить, как обойти блокировку; без футбола, брендов контор и имён. title — заголовок ролика на бразильском португальском до 70 букв, ОБЯЗАТЕЛЬНО содержит главный ключ своего места слово в слово, лучше в начале, и звучит естественно. Это честный кликбейт: неудобный вопрос, ошибка, которую делают почти все, прямое предупреждение или удивительный расчёт; интригует, но ответ не выдаёт, а ролик на эту тему обязан на него ответить. Хорошо: «Site de apostas pediu outro Pix? Pare agora», «Cassino: a conta que ninguém te mostra», «Roleta: 5 vermelhos seguidos. E agora?». Плохо, потому что просто называет тему: «Site de apostas: sinais de golpe», «Cassino: mito ou verdade». Все заголовки построены по-разному. Без обещаний выигрыша, без «URGENTE», «chocante» и выдуманных сенсаций.\n"
                      f"Уже было, не повторять: {' | '.join(list(avoid)[-80:]) or '—'}\n\nОтветь только JSON: [{{\"i\":0,\"topic\":\"\",\"title\":\"\"}}]")
            try:
                r = anthropic.Anthropic(api_key=key).messages.create(model=self.model(), max_tokens=12000, messages=[{"role": "user", "content": prompt}])
                for x in news.objects("".join(b.text for b in r.content if getattr(b, "type", "") == "text")):
                    if not str(x.get("i", "")).isdigit() or int(x["i"]) >= len(slots):
                        continue
                    t = str(x.get("topic") or "").strip()[:140]
                    if t and (t not in seen or slots[int(x["i"])]["template"] == "poker"):
                        j, h = int(x["i"]), str(x.get("title") or "").strip()[:95]
                        out[j] = (t, K.line(want[j], slots[j]["template"]), h if K.has(h, want[j]) and not make.writer.bad_title(h) else "")      # заголовок без ключа не берём: его напишет сценарист
                        seen.add(t)
            except Exception as e:
                log(f"ИИ не составил темы ({str(e)[:100]}), беру из запаса")
        for i, s in enumerate(slots):
            if not out[i]:
                pool = IDEAS.get(s["template"]) or [("", "")]
                free = [x for x in pool if x[0] not in seen] or pool
                free = [x for x in free if want[i] in x[1]] or free
                t, k = random.choice(free)
                out[i] = (t, k, "")
                seen.add(out[i][0])
        return out

    def ahead(self):
        """Ближайшие выпуски, которые ещё не начали сниматься: на три дня вперёд, не больше."""
        out, d = [], now().date()
        while len(out) < DAYS * len(SLOTS):
            out += [(d.isoformat(), s) for s in SLOTS if self.open_slot(d.isoformat(), s)]
            d += dt.timedelta(days=1)
        return out[:DAYS * len(SLOTS)]

    def static(self):
        return [c for c in self.channels() if not is_news(c)]

    def trim(self):
        """В запас уходит всё, что дальше трёх дней, и темы, которые не успели снять (компьютер был выключен). Оттуда они вернутся в план первыми."""
        last = max(self.ahead(), key=order)
        with LOCK:
            P = self.plan()
            dirty = False
            late = [x for x in P if not x["status"] and x["topic"] and not x.get("off") and self.window(x["slot"], x["date"])[1] <= now()]
            for x in P:         # строки, составленные до правила «сначала ключ»: убираем ключи не про то
                if not x["status"] and x["topic"] and not x.get("kv"):
                    x["keys"], x["kv"] = K.clean(x.get("keys"), x["template"], VOLUME), 1
                    dirty = True
            far = late + [x for x in P if not x["status"] and order((x["date"], x["slot"])) > order(last)]
            if far:
                self._put("reserve.json", [x for x in far if x["topic"] and not x.get("off")] + self._get("reserve.json", []))
                ids = {x["id"] for x in far}
                P, dirty = [x for x in P if x["id"] not in ids], True
            if dirty:
                self._put("plan.json", P)

    def pairs(self, channel, P):
        """Прошлые пары (ключ, шаблон) канала, свежие в начале."""
        L = sorted((x for x in P if x["channel"] == channel and x["topic"]), key=lambda x: order((x["date"], x["slot"])), reverse=True)
        return [(K.main(x["keys"]), x["template"]) for x in L]

    def draft(self):
        """Дополняет план до трёх дней: сначала из запаса, остальное придумывает ИИ."""
        with LOCK:
            self.trim()
            P, res, pid, new = self.plan(), self._get("reserve.json", []), secrets.token_hex(3), []
            have = {(x["date"], x["slot"], x["channel"]) for x in P}
            for ch in self.static():
                tp = [t for t in ch["templates"] if not TEMPLATES[t]["need_source"]]
                past = self.pairs(ch["name"], P)
                for day, sl in self.ahead():
                    if (day, sl, ch["name"]) in have:
                        continue
                    x = {"id": secrets.token_hex(4), "plan": pid, "date": day, "slot": sl, "channel": ch["name"], "topic": "", "title": "", "keys": "",
                         "template": "", "ok": False, "status": ""}
                    old = next((r for r in res if r["channel"] == ch["name"] and r["template"] in tp), None)
                    if old:
                        res.remove(old)
                        x.update({k: old.get(k) or "" for k in ("topic", "title", "keys", "template")}, ok=bool(old["ok"]))
                        if (old["date"], old["slot"]) == (day, sl):
                            x["id"] = old["id"]         # та же строка таблицы
                    else:
                        x["keys"], x["template"] = K.choose(tp, past, VOLUME, self.wait_keys())
                        self.wait_keys(used=[x["keys"]])
                    past.insert(0, (K.main(x["keys"]), x["template"]))
                    new.append(x)
            self._put("reserve.json", res[:60])
        if not self.static():
            raise RuntimeError("Постоянных каналов нет: план нужен только каналам с шаблонами без новостей")
        if not new:
            raise RuntimeError(f"План уже полный, на {DAYS} дня. Чтобы добавить свою тему, убери лишнюю или впиши свою вместо неё")
        log(f"Составляю план на {DAYS} дня…", .3)
        avoid = [x["topic"] for x in P + new] + self._get("dropped.json", []) + [h.get("topic") or "" for h in self._get("history.json", [])[:80]]
        blank = [x for x in new if not x["topic"]]
        for x, (t, k, h) in zip(blank, self.ask_topics(blank, avoid)):
            x.update(topic=t, keys=k, title=h, kv=1)
        with LOCK:
            old = (now().date() - dt.timedelta(days=21)).isoformat()
            self._put("plan.json", sorted([x for x in self.plan() if x["date"] >= old] + new, key=lambda x: order((x["date"], x["slot"]))))
        self.offer(pid)
        return {"message": f"План на {DAYS} дня готов, проверь и утверди", "dir": None}

    def offer(self, pid):
        L = [x for x in self.plan() if x["plan"] == pid and not x.get("off")]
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
                    x["title"] = str(i.get("title", x.get("title") or "") or "").strip()[:95]
                    if i.get("template") in TEMPLATES and not TEMPLATES[i["template"]]["need_source"]:
                        x["template"] = i["template"]
            self._put("plan.json", P)

    def redo(self, ids=None, pid=None):
        """Другие темы для выбранных строк или для всего неутверждённого плана."""
        P = [x for x in self.plan() if not x["status"] and (x["id"] in ids if ids else x["plan"] == pid and not x["ok"])]
        for c in {x["channel"] for x in P}:       # у свободного места ключа ещё нет
            self.assign(c, [x for x in P if x["channel"] == c and not x["topic"]])
        if P:
            new = {x["id"]: t for x, t in zip(P, self.ask_topics(P, [x["topic"] for x in self.plan()] + self._get("dropped.json", [])))}
            with LOCK:
                cur = self.plan()
                for x in cur:
                    if x["id"] in new:
                        x["topic"], x["keys"], x["title"] = new[x["id"]]
                        x["template"] = next(p["template"] for p in P if p["id"] == x["id"])
                self._put("plan.json", cur)
        if pid:
            self.offer(pid)
        return {"message": "Темы заменены", "dir": None}

    def cancel(self, iid, off=True):
        """Убрать тему: следующие темы канала подтягиваются на место вперёд, последнее место остаётся свободным.
        Если выпуск уже начал сниматься, двигать нечего: ролик просто помечается отменённым (off=False возвращает его)."""
        with LOCK:
            P = self.plan()
            x = next((q for q in P if q["id"] == iid and not q["status"]), None)
            if not x:
                return
            if not off or not self.open_slot(x["date"], x["slot"]):
                x["off"] = bool(off)
            else:
                at_ = lambda q: order((q["date"], q["slot"]))
                row = sorted((q for q in P if q["channel"] == x["channel"] and not q["status"] and not q.get("off") and at_(q) >= at_(x)), key=at_)
                body, was = ("topic", "title", "keys", "template", "ok"), {k: x.get(k) for k in ("template", "ok", "topic")}
                self.wait_keys(add=[K.main(x.get("keys"))])
                if was["topic"]:
                    self._put("dropped.json", [was["topic"]] + self._get("dropped.json", [])[:99])
                for a, b in zip(row, row[1:]):
                    a.update({k: b.get(k) for k in body})
                row[-1].update(topic="", title="", keys="", template=was["template"], ok=was["ok"])
                x["off"] = False
            self._put("plan.json", P)

    def gaps(self):
        """Свободные места, которые пора заполнить самой программе: до съёмки меньше 12 часов."""
        t = now() + dt.timedelta(hours=12)
        return [x for x in self.plan() if not x["topic"] and not x["status"] and not x.get("off") and x["date"] >= now().date().isoformat() and self.window(x["slot"], x["date"])[0] <= t]

    def fill(self):
        """Новые темы на пустые места. Утверждение сохраняется: место уже было утверждено."""
        G, new = self.gaps(), {}
        with LOCK:      # сначала темы из запаса
            res = self._get("reserve.json", [])
            for x in G:
                old = next((r for r in res if r["channel"] == x["channel"] and r["topic"]), None)
                if old:
                    res.remove(old)
                    new[x["id"]] = (old["topic"], old.get("keys") or "", old.get("title") or "", old["template"])
            self._put("reserve.json", res)
        if G:
            need = [dict(x) for x in G if x["id"] not in new]
            for c in {x["channel"] for x in need}:
                self.assign(c, [x for x in need if x["channel"] == c])
            new.update({x["id"]: (*t, x["template"]) for x, t in zip(need, self.ask_topics(need, [x["topic"] for x in self.plan()] + self._get("dropped.json", [])) if need else [])})
            done = []
            with LOCK:
                P = self.plan()
                for x in P:
                    if x["id"] in new and not x["topic"]:
                        x["topic"], x["keys"], x["title"], x["template"] = new[x["id"]]
                        done.append(x)
                self._put("plan.json", P)
            if done:
                self.tell("➕ Свободные места в плане заполнены:\n" + "\n".join(f"{x['date'][8:]}.{x['date'][5:7]} {'☀️' if x['slot'] == 'day' else '🌙'} {x['channel']}: {x['topic']}" for x in done))
        return {"message": "Пустые места плана заполнены", "dir": None}

    def open_slot(self, day, slot):
        """Выпуск ещё не начал сниматься?"""
        return self.window(slot, day)[0] > now()

    def move(self, iid, day, slot):
        """Перенести ролик. Если место занято, ролики одного канала меняются местами."""
        if slot not in SLOTS or not re.fullmatch(r"\d{4}-\d\d-\d\d", day or ""):
            raise RuntimeError("Выбери день и выпуск")
        with LOCK:
            P = self.plan()
            x = next((q for q in P if q["id"] == iid), None)
            if not x or x["status"]:
                raise RuntimeError("Этот ролик уже снят, перенести его нельзя")
            if (x["date"], x["slot"]) == (day, slot):
                return
            if not self.open_slot(x["date"], x["slot"]) or not self.open_slot(day, slot):
                raise RuntimeError("Этот выпуск уже снимается или прошёл")
            y = next((q for q in P if q["date"] == day and q["slot"] == slot and q["channel"] == x["channel"]), None)
            if y and y["status"]:
                raise RuntimeError("На этом месте ролик уже снят")
            if y:
                y["date"], y["slot"] = x["date"], x["slot"]
            x["date"], x["slot"] = day, slot
            P.sort(key=lambda q: (q["date"], q["slot"] != "day"))
            self._put("plan.json", P)

    # ---------------------------------------------------------------- выпуск роликов
    @staticmethod
    def brief(r, when):
        """Строки уведомления об одном ролике: сам ролик и тексты лежат в папке."""
        out = [f"{r['channel']}: {r.get('title') or r['template']}", f"Публиковать: {when}"]
        if r.get("cover_note"):
            out.append(f"Превью простое, OpenAI не нарисовал: {r['cover_note']}")
        if r.get("dir_note"):
            out.append(f"⚠ {r['dir_note']}, ролик здесь: {r['dir']}")
        return "\n".join(out)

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
                    Q = self.queue()
                    for n in Q + (self.pick_news(items) or self.pick_news(items, 168))[:3]:
                        try:
                            r = self.make_news(ch, n)
                            self.queue_del(n["id"], False)
                            break
                        except Cancelled:
                            raise
                        except Exception as e:
                            err = str(e)
                            log(f"⚠ {err}")
                            if n in Q and "прочитать статью" in err:
                                self.queue_del(n["id"])
                                self.tell(f"⚠ Новость из очереди не открылась, беру следующую: {n.get('ru') or n['title']}")
                            if re.search(r"ElevenLabs|ключ|голос|Браузер", err, re.I):
                                break
                    if not r:
                        raise RuntimeError(err)
                else:
                    it = next((x for x in self.plan() if x["date"] == day and x["slot"] == slot and x["channel"] == ch["name"] and x["status"] != "готов"), None)
                    if force and not it:
                        kw, tpl = K.choose([t for t in ch["templates"] if not TEMPLATES[t]["need_source"]], self.pairs(ch["name"], self.plan()), VOLUME, self.wait_keys())
                        self.wait_keys(used=[kw])
                        topic, kw, head = self.ask_topics([{"template": tpl, "channel": ch["name"], "keys": kw}], [x["topic"] for x in self.plan()])[0]
                        it = {"id": "", "channel": ch["name"], "template": tpl, "topic": topic, "keys": kw, "title": head, "ok": True}
                    if it and it.get("off"):
                        log(f"{ch['name']}: ролик отменён в плане")
                        it = None
                        continue
                    if it and not it["topic"]:
                        self.fill()
                        it = next(x for x in self.plan() if x["id"] == it["id"])
                    if not it or not (it["ok"] or force):
                        wait.append(ch["name"])
                        continue
                    r = make.make_short({k: it.get(k) or "" for k in ("channel", "template", "topic", "keys", "title")}, self.data, self.settings()["output_dir"], self.keys(), self.model())
                t = at(day, PUB[slot][min(i, 2)])
                made.append((r, f"{t:%H:%M} Бразилиа, {local(t)} у вас"))
                st["done"].append(ch["name"])
                self.record(r, day, slot, it)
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
        ch = next((c for c in chs if is_news(c)), None)
        while slot == "evening" and ch and ch["name"] in st["done"] and self.queue() and self.news_today(day) < NEWS_DAY:     # третья новость из очереди
            n = self.queue()[0]
            log(f"Ещё одна новость из очереди: {n.get('ru') or n['title']}")
            try:
                r = self.make_news(ch, n)
            except Cancelled:
                raise
            except Exception as e:
                bad.append(f"{ch['name']}: {str(e)[:200]}")
                log(f"⚠ {bad[-1]}")
                if "прочитать статью" in str(e):
                    self.queue_del(n["id"])
                    continue
                break
            self.queue_del(n["id"], False)
            t = at(day, "21:00")
            made.append((r, f"{t:%H:%M} Бразилиа, {local(t)} у вас"))
            self.record(r, day, slot)
        if made:
            self.tell("\n\n".join([f"🎬 {SLOTS[slot].capitalize()} выпуск: готово роликов {len(made)}"] + [self.brief(r, w) for r, w in made] + ["Папка: " + os.path.dirname(made[0][0]["dir"])]))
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
        self.record(r, now().date().isoformat(), "важное")
        self.tell(f"🔥 ВАЖНОЕ, публикуйте сразу\n\n{self.brief(r, 'сейчас')}\nНовость: {n['ru']}\n\nПапка: {r['dir']}")
        return {"message": f"Важная новость: ролик готов — {n['ru']}", "dir": r["dir"], "files": [r["file"]]}

    # ---------------------------------------------------------------- Google Таблица
    def record(self, r, day, slot, it=None):
        """Запоминает готовый ролик для таблицы и дописывает источник в файл с текстами."""
        if r.get("link") and r.get("pub"):
            try:
                with open(r["pub"], "a", encoding="utf-8") as f:
                    f.write(f"\nИсточник новости: {r['link']}\n")
            except OSError as e:
                quiet(e)
        self.eleven_at = 0
        with LOCK:
            L = self._get("made.json", [])
            tid = next((k for k, v in TEMPLATES.items() if v["name"] == r["template"]), "")
            L.insert(0, {"id": (it or {}).get("id") or secrets.token_hex(4), "date": day, "slot": slot, "channel": r["channel"], "template": tid, "topic": r.get("ru") or (it or {}).get("topic") or r.get("topic") or "",
                         "title": r.get("title") or "", "keys": (it or {}).get("keys") or r.get("keys") or "", "link": r.get("link") or "", "status": "готов", "file": r.get("file") or "", "kit": r.get("kit") or "", "lines": r.get("lines") or []})
            self._put("made.json", L[:600])

    # ---------------------------------------------------------------- пересъёмка
    def _file(self, x):
        """Файл готового ролика. У снятых до появления пересъёмки ищем его в истории по заголовку."""
        if x.get("file"):
            return x["file"]
        b = make.safe_name(x.get("title") or "-", 70)
        return next((h["file"] for h in self._get("history.json", []) if h.get("channel") == x["channel"] and os.path.basename(h.get("file") or "").startswith(b)), "")

    def retake(self, iid, mode, note=""):
        """Переснять готовый ролик: text | template | topic | bg | cover. План не сдвигается, прежний ролик уходит в «Неудачные» после того, как готов новый."""
        note = re.sub(r"\s+", " ", note).strip()[:400]
        x = next((dict(m) for m in self._get("made.json", []) if m["id"] == iid), None)
        ch = x and next((c for c in self.channels() if c["name"] == x["channel"]), None)
        if not ch:
            raise RuntimeError("Этого ролика уже нет в списке")
        kit, old = make.load_kit(self.data, x.get("kit")), self._file(x)
        src = x.get("link") or (kit or {}).get("source") or ""
        isn, key = TEMPLATES.get(x["template"], {}).get("need_source") or bool(src), K.main(x["keys"])
        req = {"channel": x["channel"], "template": x["template"], "topic": x["topic"], "keys": x["keys"], "note": note, "replace": old, "old": kit["sc"]["lines"] if kit else None, "wish": (kit or {}).get("wish") or ""}
        if isn:
            req.update(source=(kit or {}).get("source") or src, topic=(kit or {}).get("topic") or x["topic"], news=(kit or {}).get("news"))
        go = lambda q: make.make_short(q, self.data, self.settings()["output_dir"], self.keys(), self.model())
        log(f"Переснимаю: {x['title'] or x['topic']}")
        r, new = None, {}
        if mode in ("bg", "cover"):
            r = go({**req, "again": mode, "kit": x.get("kit")})
        elif mode == "text":
            r = go(req)
        elif mode == "template":
            tried = [x["template"]] + [q["template"] for q in x.get("redo") or [] if q["mode"] == "template"]
            past = [h.get("template") for h in self._get("history.json", []) if h.get("channel") == ch["name"]][:20]
            opts = [t for t in ch["templates"] if t != x["template"] and t != "poker" and bool(TEMPLATES[t]["need_source"]) == bool(isn) and (isn or not key or K.fits(key, t))]
            opts.sort(key=lambda t: (t in tried, -(past.index(t) if t in past else 99)))
            if not opts:
                raise RuntimeError("Под этот ключ у канала нет другого шаблона. Выберите «Другая тема»")
            if x["template"] == "poker":        # у раздачи темы нет, её надо придумать
                x["topic"], new["keys"], _ = self.ask_topics([dict(x, template=opts[0])], [p["topic"] for p in self.plan()])[0]
                req.update(topic=x["topic"], keys=new["keys"])
                new["topic"] = x["topic"]
            for t in opts[:3]:
                try:
                    r = go({**req, "template": t})
                    break
                except RuntimeError as e:
                    if "не смог написать сценарий" not in str(e) or t == opts[:3][-1]:
                        raise
                    log(f"Шаблон «{TEMPLATES[t]['name']}» этой теме не подошёл, беру следующий")
        elif isn:
            items, err = self.radar(log), "Нет другой подходящей новости"
            for n in (self.queue() + (self.pick_news(items) or self.pick_news(items, 168)))[:3]:
                try:
                    r = self.make_news(ch, n, note=note, replace=old)
                    self.queue_del(n["id"], False)
                    break
                except Cancelled:
                    raise
                except Exception as e:
                    err = str(e)
                    log(f"⚠ {err}")
            if not r:
                raise RuntimeError(err)
            new = {"topic": r["ru"], "keys": r["keys"], "link": r["link"]}
        else:
            kw = key if K.fits(key, x["template"]) else K.main(K.clean("", x["template"], VOLUME))
            t, ks, _ = self.ask_topics([dict(x, keys=kw)], [p["topic"] for p in self.plan() + self._get("made.json", [])[:80]] + self._get("dropped.json", []))[0]
            r = go({**req, "topic": t, "keys": ks, "old": None})
            new = {"topic": t, "keys": ks}
            with LOCK:
                self._put("dropped.json", ([x["topic"]] + self._get("dropped.json", []))[:150])
        self.eleven_at = 0
        new.update(template=next((k for k, v in TEMPLATES.items() if v["name"] == r["template"]), x["template"]), title=r.get("title") or "")
        link = new.get("link") or x.get("link")
        if link and r.get("pub"):
            try:
                with open(r["pub"], "a", encoding="utf-8") as f:
                    f.write(f"\nИсточник новости: {link}\n")
            except OSError as e:
                quiet(e)
        with LOCK:
            M, P = self._get("made.json", []), self.plan()
            for m in M:
                if m["id"] == iid:
                    m["redo"] = (m.get("redo") or []) + [{"mode": mode, "note": note, "template": x["template"], "at": now().isoformat(timespec="minutes")}]
                    m.update(new, status="готов", file=r.get("file") or "", kit=r.get("kit") or "", lines=r.get("lines") or [])
            for p in P:
                if p["id"] == iid:
                    p.update({k: v for k, v in new.items() if k != "link"})
            self._put("made.json", M)
            self._put("plan.json", P)
        self.tell(f"🔁 Переснято\n\n{r['channel']}: {r.get('title') or r['template']}\nПапка: {r['dir']}" + ("" if r.get("away") else f"\n\nПрежний ролик программа не убрала, проверьте папку: «{x['title'] or x['topic']}»"))
        return {"message": f"Переснято: {r.get('title') or r['template']}", "dir": r["dir"], "files": [r["file"]]}

    def text(self, x):
        """Что говорит диктор в готовом ролике. У снятых раньше берём из заготовки."""
        return x.get("lines") or (make._load(os.path.join(make.kits(self.data), os.path.basename(x.get("kit") or "-"), "kit.json"), {}).get("sc") or {}).get("lines") or []

    def made_view(self):
        """Готовые ролики за три дня: их можно переснять."""
        since, out = (now().date() - dt.timedelta(days=2)).isoformat(), []
        for x in self._get("made.json", []):
            if x["date"] < since or len(out) >= 24:
                continue
            d = dt.date.fromisoformat(x["date"])
            out.append({"id": x["id"], "when": f"{WD[d.weekday()]} {d:%d.%m}", "slot": {"day": "☀️ день", "evening": "🌙 вечер"}.get(x["slot"], x["slot"]), "channel": x["channel"], "title": x.get("title") or x["topic"], "topic": x["topic"], "template": TEMPLATES.get(x["template"], {}).get("name", ""),
                        "news": bool(x.get("link")), "kit": bool(x.get("kit") and os.path.isfile(os.path.join(make.kits(self.data), x["kit"], "voice.npy"))), "redo": len(x.get("redo") or []), "file": self._file(x), "lines": self.text(x)})
        return out

    @staticmethod
    def state(x):
        if x.get("status"):
            return "готов"
        if x.get("off") or x["date"] < now().date().isoformat():
            return "пропущен"
        return "утверждён" if x["ok"] else "черновик"

    def rows(self):
        """Что должно стоять в таблице: план и готовые ролики за последний месяц."""
        since = (now().date() - dt.timedelta(days=31)).isoformat()
        made = {x["id"]: x for x in self._get("made.json", []) if x["date"] >= since}
        out = list(made.values()) + [dict(x, status=self.state(x)) for x in self.plan() if x["id"] not in made and x["date"] >= since]
        name = {"day": "1 день", "evening": "2 вечер"}
        res = []
        for x in out:
            ks = [k.strip() for k in str(x.get("keys") or "").split(",") if k.strip()]
            res.append({"id": x["id"], "date": x["date"], "slot": name.get(x["slot"], x["slot"]), "channel": x["channel"], "template": TEMPLATES.get(x["template"], {}).get("name", ""), "topic": x.get("topic") or "",
                        "title": x.get("title") or "", "keys": ", ".join(ks), "volume": ", ".join(f"{k}: {VOLUME[k.lower()]} тыс." for k in ks if k.lower() in VOLUME), "status": x["status"], "link": x.get("link") or ""})
        return res

    def sync(self):
        """Сначала забираем правки из таблицы, потом дописываем туда своё. Чужая правка — это отличие от того, что мы записали в прошлый раз."""
        c = self.cfg()
        d = sheet.call(c["sheet"], "read")
        cur, snap = {r["id"]: r for r in d["rows"]}, self._get("sheet_snap.json", {})
        ids = {v["name"]: k for k, v in TEMPLATES.items() if not v["need_source"]}
        diff = lambda i, f: i in cur and i in snap and cur[i][f] != snap[i].get(f)
        drop = []
        with LOCK:
            P = self.plan()
            for x in P:
                i = x["id"]
                if x["status"]:
                    continue
                for f in ("topic", "title", "keys"):
                    if diff(i, f) and (cur[i][f].strip() or f != "topic"):
                        x[f] = cur[i][f].strip()[:200]
                if diff(i, "template") and cur[i]["template"] in ids:
                    x["template"] = ids[cur[i]["template"]]
                if diff(i, "status") and cur[i]["status"] in ("утверждён", "черновик", "пропущен"):
                    if cur[i]["status"] == "пропущен":
                        drop.append(i)
                    else:
                        x["ok"], x["off"] = cur[i]["status"] == "утверждён", False
            self._put("plan.json", P)
            M = self._get("made.json", [])
            for x in M:
                if diff(x["id"], "status") and cur[x["id"]]["status"] in ("готов", "опубликован"):
                    x["status"] = cur[x["id"]]["status"]
            self._put("made.json", M)
            for i in reversed(drop):        # с конца: иначе сдвиг увёл бы темы из-под следующих отмен
                self.cancel(i)
        want = self.rows()
        now_ids = {r["id"] for r in want}       # строки, которых в плане больше нет, помечаем пропущенными
        want += [dict(r, status="пропущен") for i, r in snap.items() if i in cur and i not in now_ids and r["status"] in ("черновик", "утверждён")]
        new = [r for r in want if r["id"] not in cur or r["date"] != snap.get(r["id"], r).get("date") or any(r[f] != cur[r["id"]][f] for f in sheet.FIELDS if f not in ("date", "id"))]
        if new:
            sheet.call(c["sheet"], "write", rows=new)
        self._put("sheet_snap.json", {r["id"]: r for r in want})
        if d.get("url") and d["url"] != c["sheet_url"]:
            self.save_cfg(sheet_url=d["url"])
        return len(new)

    def connect_sheet(self, link):
        link = (link or "").strip()
        if not link:
            return self.save_cfg(sheet="", sheet_url="")
        d = sheet.call(link, "read")
        self._put("sheet_snap.json", {})
        self.sheet_note, self.next_sheet = "", 0
        return self.save_cfg(sheet=link, sheet_url=d.get("url") or "")

    # ---------------------------------------------------------------- фоновая работа
    def window(self, slot, day=None):
        """Когда выпуск можно делать: от старта (срок минус запас) до конца окна."""
        c, day = self.cfg(), day or now().date()
        start = at(day, c[slot]) - dt.timedelta(minutes=int(c["lead"]))
        if slot == "day":
            return start, at(day, c["evening"]) - dt.timedelta(minutes=int(c["lead"]))
        end, d = at(day, "22:30"), dt.date.fromisoformat(day) if isinstance(day, str) else day
        night = dt.datetime.combine(d + dt.timedelta(days=1), dt.time(0)).astimezone()      # в полночь у пользователя вчерашний выпуск закрывается
        if night > start + dt.timedelta(hours=2):
            end = min(end, night)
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
                    if it and it.get("off"):
                        continue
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
        self.trim()
        old = [q for q in self.queue() if news.age_h(q) > NEWS_OLD]
        for q in old:
            self.queue_del(q["id"])
        if old:
            self.tell("🗞 Убрала из очереди устаревшие новости, им больше трёх дней:\n" + "\n".join("• " + (q.get("ru") or q["title"]) for q in old))
        t = dt.datetime.now()
        week = f"{t.isocalendar()[0]}-{t.isocalendar()[1]}"
        if c["tg_chat"] and t.weekday() == 0 and t.hour >= 10 and self._get("audit.json", {}).get("week") != week:      # раз в неделю, в понедельник
            self._put("audit.json", {"week": week})
            idle = [k["key"] for k in self.key_stats() if not k["n"] and not k["plan"]][:8]
            self.tell("🔍 Пора на недельный аудит: ролики за неделю и ключи. Напишите Claude «аудит»." + (f"\n\nЕщё ни разу не использованы: {', '.join(idle)}" if idle else ""))
        if c["sheet"]:
            h = json.dumps(self.rows(), ensure_ascii=False)
            if time.time() >= self.next_sheet or (h != self.sheet_hash and time.time() - self.sheet_at > 30):
                self.sheet_at, self.next_sheet = time.time(), time.time() + 300
                try:
                    self.sync()
                    self.sheet_note, self.sheet_hash = "", json.dumps(self.rows(), ensure_ascii=False)
                except sheet.SheetError as e:
                    self.sheet_note, self.sheet_hash = str(e), h
        if not c["enabled"] or not self.keys()["api_key"] or not self.keys()["eleven_key"]:
            return
        if self.gaps() and self.start("brauto", self.fill):
            return
        d = self.due()
        if d and self.start("brauto", lambda: self.run_slot(*d)):
            return
        if time.time() >= self.next_radar:
            self.next_radar = time.time() + int(c["radar"]) * 60
            items = self.radar()
            ch = next((x for x in self.channels() if is_news(x)), None)
            if c["breaking"] and ch and ch["voice"]:
                today = [x for x in self._get("breaking.json", []) if x[0] == now().date().isoformat()]
                tried = {x[1] for x in self._get("breaking.json", [])}
                hot = [n for n in self.pick_news(items, 8) if n["imp"] >= 8 and n["kind"] != "rumor" and n["id"] not in tried]
                room = NEWS_DAY - self.news_today() - max(sum(d == now().date().isoformat() for d, _ in self.news_slots(1)), len(self.queue()))
                if hot and room > 0 and len(today) < int(c["breaking_max"]) and not self.start("brauto", lambda: self.run_breaking(hot[0])):
                    self.next_radar = time.time() + 120     # программа занята — попробуем через две минуты
        static = [x for x in self.channels() if not is_news(x)]
        P = self.plan()
        if static and time.time() - self._get("draft.json", {"t": 0})["t"] > 6 * 3600:
            have = {(x["date"], x["slot"]) for x in P}
            if not any(p in have for p in self.ahead()) and self.start("brauto", self.draft):     # план кончился — предлагаем следующие три дня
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
                self.tell("✅ Подключено. Сюда будут приходить только уведомления: ролики готовы, важная новость, план на три дня. Сами ролики ложатся в папку на компьютере.")
            if m and c["tg_chat"] and str(m["chat"]["id"]) == str(c["tg_chat"]) and re.match(r"/?(план|plan)\b", (m.get("text") or "").strip().lower()):
                t = now().date()
                L = [x for x in self.plan() if t.isoformat() <= x["date"] <= (t + dt.timedelta(days=1)).isoformat()]
                self.tell("📅 Сегодня и завтра:\n" + ("\n".join(f"{x['date'][8:]}.{x['date'][5:7]} {'☀️' if x['slot'] == 'day' else '🌙'} {x['topic'] or 'тема подбирается'} — {self.state(x)}" for x in L) or "постоянных тем нет")
                          + (f"\n\nВесь план: {c['sheet_url']}" if c["sheet_url"] else ""))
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
        if t >= self.window("evening")[1]:      # у пользователя уже следующий день
            return (t.date() + dt.timedelta(days=1)).isoformat(), "day"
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
        need = [n for f, n in (("api_key", "ключ Claude"), ("eleven_key", "ключ ElevenLabs"), ("pixabay_key", "ключ Pixabay (фон)"), ("openai_key", "ключ OpenAI (превью)")) if not k[f]]
        need += [f"голос канала «{x['name']}»" for x in self.channels() if not x["voice"]]
        runs, nxt = self._get("runs.json", {}), []
        for d in (0, 1):
            for s in SLOTS:
                day = t.date() + dt.timedelta(days=d)
                r = at(day, c[s])
                st = runs.get(f"{day} {s}", {})
                n = (r.astimezone().date() - t.astimezone().date()).days       # «сегодня» и «завтра» — по часам пользователя
                if n >= 0 and r > t - dt.timedelta(hours=6) and len(nxt) < 3:
                    nxt.append({"slot": SLOTS[s], "ready": f"{r:%H:%M}", "local": local(r), "day": "сегодня" if n == 0 else "завтра", "done": len(st.get("done", []))})
        today, made = t.date().isoformat(), {x["id"]: x for x in self._get("made.json", [])}
        P = [x for x in self.plan() if (x["date"] == today if x["status"] else self.window(x["slot"], x["date"])[1] > t)]        # снятое видно до конца дня, прошедшее уходит сразу
        for x in P:
            if x["status"] and x["id"] in made:
                x["lines"], x["file"] = self.text(made[x["id"]]), self._file(made[x["id"]])
                x["title"] = made[x["id"]].get("title") or x.get("title") or ""
            d = dt.date.fromisoformat(x["date"])
            x["when"], x["open"] = f"{WD[d.weekday()]} {d:%d.%m}", self.open_slot(x["date"], x["slot"])
        nw = [{**{q: n.get(q) for q in ("id", "ru", "title", "link", "source", "imp", "kind", "used", "copies", "person", "skip")}, "age": round(news.age_h(n))} for n in self._get("news.json", []) if news.age_h(n) < NEWS_OLD and not n.get("used")]
        nw.sort(key=lambda n: (bool(n["person"] or n["skip"]), -(n["imp"] or 0), n["age"]))
        return {"eleven": self.credits(), "cfg": {q: c[q] for q in ("enabled", "day", "evening", "lead", "breaking", "breaking_max", "radar", "tg_name")}, "tg": "ok" if c["tg_chat"] else ("wait" if c["tg_token"] else ""),
                "tg_link": f"https://t.me/{c['tg_name']}?start={c['tg_code']}" if c["tg_token"] and not c["tg_chat"] else "", "tg_note": self.note, "sheet": bool(c["sheet"]), "sheet_url": c["sheet_url"], "sheet_note": self.sheet_note, "news_note": self.news_note, "cap": DAYS * len(SLOTS) * len(self.static()), "used": sum(1 for x in P if not x["status"] and x["topic"] and not x.get("off") and self.open_slot(x["date"], x["slot"])), "need": need, "next": nxt, "plan": P,
                "news": nw[:12], "made": self.made_view(), "keys": self.key_stats(), "keys_text": K.text(), "groups": list(K.GROUPS), "lineup": self.lineup(), "queue": [q["id"] for q in self.queue()], "static_templates": [{"id": q, "name": v["name"]} for q, v in TEMPLATES.items() if not v["need_source"]]}

    def set(self, d):
        up = {}
        for k in ("day", "evening"):
            if re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", str(d.get(k) or "")):
                up[k] = d[k]
        for k in ("enabled", "breaking"):
            if k in d:
                up[k] = bool(d[k])
        for k, a, b in (("lead", 20, 240), ("breaking_max", 1, 6), ("radar", 20, 360)):
            if str(d.get(k) or "").isdigit():
                up[k] = min(b, max(a, int(d[k])))
        c = {**self.cfg(), **up}
        if at("2026-01-01", c["day"]) >= at("2026-01-01", c["evening"]):
            raise RuntimeError("Вечерний выпуск должен быть позже дневного")
        self.save_cfg(**up)
        self.next_radar = 0 if up.get("enabled") else self.next_radar
