"""Новостные ролики: агент собирает футбольные новости гео, выбирает самые горячие,
пишет сценарий строго по тексту статьи, озвучивает и собирает видео со скриншотом источника.

Без ключей тоже работает: без ключа Anthropic сценарий берётся из анонса статьи,
без ключа ElevenLabs ролик выходит без голоса (текст на экране + музыка).
"""
from __future__ import annotations

import datetime as dt
import email.utils
import html
import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

from .leagues import GEOS
from .fixtures import POPULARITY, _key
from . import zalip

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"}
HOT = ["contrat", "acerto", "acerta", "fechado", "oficial", "anuncia", "demit", "demissão", "lesão", "lesion", "cirurgia",
       "bomba", "polêmica", "recorde", "convoca", "seleção", "proposta", "milhões", "venda", "renova", "saída", "deixa",
       "técnico", "treinador", "título", "campeão", "final", "craque", "estreia", "volta", "retorno", "neymar", "vini",
       "endrick", "ancelotti", "copa do mundo", "libertadores", "mundial", "rodrygo", "raphinha", "estêvão"]
OTHER_SPORT = ["nbb", "basquete", "vôlei", "volei", "futsal", "tênis", "fórmula 1", "ufc", "nba", "nfl", "superliga", "handebol"]
COLD = ["ao vivo", "veja os gols", "onde assistir", "escalação", "provável", "assista", "horário", "palpite", "odds",
        "aposta", "bet", "quiz", "podcast", "vídeo:", "fotos:", "ouça", "nbb", "basquete", "vôlei", "volei", "futsal",
        "tênis", "fórmula 1", "f1", "ufc", "nba", "nfl"]


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _strip_tags(x):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x or "")).replace("\xa0", " ")).strip()


def fetch_feed(source, url):
    try:
        root = ET.fromstring(_get(url))
    except Exception:
        return []
    out = []
    for it in root.iter("item"):
        title = _strip_tags(it.findtext("title") or "")
        link = (it.findtext("link") or "").strip()
        desc = _strip_tags(it.findtext("description") or "")
        pub = it.findtext("pubDate") or ""
        try:
            when = email.utils.parsedate_to_datetime(pub).astimezone(dt.timezone.utc)
        except Exception:
            when = None
        img = None
        for el in it:
            if el.tag.endswith("content") or el.tag.endswith("thumbnail") or el.tag == "enclosure":
                img = el.attrib.get("url") or img
        if title and link:
            out.append({"title": title, "link": link, "summary": desc[:600], "when": when.isoformat() if when else None,
                        "source": source, "image": img})
    return out


def _tokens(t):
    t = _key(t)
    return {w for w in re.findall(r"[a-z0-9]+", t) if len(w) > 3}


HOT_EN = ["signs", "signing", "agree", "deal", "bid", "transfer", "official", "confirmed", "sacked", "sack", "injury",
          "injured", "surgery", "ruled out", "bombshell", "record", "fee", "£", "million", "talks", "exit", "leave", "return",
          "manager", "boss", "title", "trophy", "final", "derby", "row", "fury", "ban", "red card", "var", "england",
          "tuchel", "salah", "haaland", "saka", "palmer", "rashford", "bellingham", "kane", "amorim", "arteta", "slot",
          "maresca", "guardiola"]
COLD_EN = ["live:", "live blog", "as it happened", "how to watch", "tv channel", "kick-off time", "predicted line",
           "odds", "betting", "tips", "quiz", "podcast", "gallery", "in pictures", "women's", "wsl", "cricket", "rugby",
           "tennis", "golf", "f1", "formula 1", "boxing", "ufc", "nfl", "nba", "darts", "snooker", "horse racing"]
FIGHT_WORDS = ["ksw", "ufc", "mma", "fame", "prime mma", "clout", "oktagon", "high league", "boks", "bokser", "pięściar",
               "nokaut", "walka", "walki", "walkę", "gala", "galę", "pas mistrz", "mistrz", "freak", "pojedynek", "oktagon",
               "chalidow", "khalidov", "pudzian", "błachowicz", "szpilka", "tybura", "bartosiński", "parnasse", "usyk",
               "fury", "joshua", "adamek", "wach", "masternak", "jędrzejczyk", "kowalkiewicz", "gamrot", "oleksiejczuk"]
FIGHT_HOT = ["nokaut", "ko ", "oficjalnie", "zestawienie", "walka wieczoru", "pas", "mistrz", "rewanż", "skandal", "afera",
             "kontuzj", "odwoł", "ogłosi", "hit", "debiut", "powrót", "wraca", "ufc", "ksw", "fame", "zwycięst", "pokonał",
             "chalidow", "pudzian", "błachowicz", "szpilka", "usyk", "fury"]
FIGHT_HOT_PT = ["nocaute", "nocauteia", "finaliza", "cinturão", "campeão", "revanche", "polêmica", "oficial", "anuncia",
                "lesão", "volta", "retorno", "luta principal", "poatan", "pereira", "do bronx", "pantoja", "borrachinha", "ufc"]
FIGHT_COLD_PT = ["onde assistir", "horário", "ao vivo", "transmissão", "palpites", "odds", "galeria", "ingressos"]
FIGHT_COLD = ["transmisja", "gdzie oglądać", "o której", "stream", "kursy", "zakłady", "typy bukmacherów", "quiz", "galeria"]


def collect(geo="BR", hours=30, limit=40):
    g = GEOS[geo]
    feeds = g.get("news") or []
    fights = g.get("sport") == "fights"
    hours = 48 if fights else hours

    def _one(fd):
        lst = fetch_feed(fd[0], fd[1])
        if len(fd) > 2 and fd[2] == "fight":     # общая спортивная лента — берём только новости про бои
            lst = [x for x in lst if any(w in _key(x["title"] + " " + x["summary"]) for w in FIGHT_WORDS)]
        return lst

    with ThreadPoolExecutor(6) as ex:
        items = [x for lst in ex.map(_one, feeds) for x in lst]
    now = dt.datetime.now(dt.timezone.utc)
    fresh = []
    for it in items:
        if it["when"]:
            age = (now - dt.datetime.fromisoformat(it["when"])).total_seconds() / 3600
            if age > hours:
                continue
            it["age_h"] = round(age, 1)
        else:
            it["age_h"] = hours / 2
        fresh.append(it)
    # группируем одну и ту же новость из разных источников
    clusters = []
    for it in fresh:
        tk = _tokens(it["title"])
        for c in clusters:
            if len(tk & c["tk"]) >= max(2, int(0.45 * min(len(tk), len(c["tk"])))):
                c["items"].append(it)
                c["tk"] |= tk
                break
        else:
            clusters.append({"tk": tk, "items": [it]})
    pop = POPULARITY.get(geo, {})
    ranked = []
    for c in clusters:
        main = max(c["items"], key=lambda x: len(x["summary"]))
        text = _key(main["title"] + " " + main["summary"])
        s = 2.0 * (len({x["source"] for x in c["items"]}) - 1)
        if fights:
            hot, cold = (FIGHT_HOT_PT, FIGHT_COLD_PT) if g["lang"] == "pt" else (FIGHT_HOT, FIGHT_COLD)
            s += 3.0 + sum(1.2 for w in hot if _key(w) in text)
            s -= sum(6 for w in cold if _key(w) in text)
        elif g["lang"] == "en":
            low = (main["title"] + " " + main["summary"]).lower()
            s += sum(1.2 for w in HOT_EN if w in low)
            s -= sum(6 for w in COLD_EN if w in low)
        else:
            s += sum(1.2 for w in HOT if w in text)
            s -= sum(6 for w in COLD if re.search(r"\b" + re.escape(w) + r"\b", text))
            if any(re.search(r"\b" + re.escape(_key(w)) + r"\b", text) for w in OTHER_SPORT):
                s -= 20
        ttl = _key(main["title"])
        clubs = [k for k in pop if re.search(r"\b" + re.escape(k) + r"\b", ttl) and not (k == "internacional" and "futebol internacional" in ttl)
                 and not (k == "vitoria" and not re.search(r"(?<!^)\bVitória\b", main["title"][1:]))]
        s += sum(pop[k] for k in clubs[:3]) * 0.8
        more = [k for k in pop if k not in clubs and re.search(r"\b" + re.escape(k) + r"\b", _key(main["summary"]))]
        s += sum(pop[k] for k in more[:2]) * 0.2
        s += max(0, 3 - main["age_h"] / 6)
        ranked.append(dict(main, score=round(s, 2), sources=sorted({x["source"] for x in c["items"]}),
                           clubs=clubs[:3], also=[x["link"] for x in c["items"] if x is not main][:3]))
    ranked.sort(key=lambda x: -x["score"])
    return ranked[:limit]


def how_many(ranked, lo=1, hi=5, threshold=6.0):
    """Сколько новостных роликов делать сегодня: столько, сколько новостей выше порога «горячести»."""
    hot = sum(1 for r in ranked if r["score"] >= threshold)
    return max(lo, min(hi, hot))


# ----------------------------- статья -----------------------------
def read_article(url):
    raw = _get(url, timeout=25).decode("utf-8", "replace")

    def meta(prop):
        m = re.search(r'<meta[^>]+(?:property|name)=["\']' + re.escape(prop) + r'["\'][^>]*content=["\']([^"\']+)', raw, re.I) \
            or re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\']' + re.escape(prop), raw, re.I)
        return html.unescape(m.group(1)) if m else ""

    body = re.sub(r"<(script|style|noscript|aside|nav|footer|header)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    paras = [re.sub(r"\s+", " ", _strip_tags(p)) for p in re.findall(r"<p(?:\s[^>]*)?>(.*?)</p>", body, re.S | re.I)]
    junk = (r"cookie|assine|assinante|newsletter|publicidade|©|informação para trazer|novidades para você|cadastr|e-mail|"
            r"termos de uso|privacidade|receba |clique aqui|siga o |baixe o app|whatsapp|telegram|leia também|leia mais")
    paras = [p for p in paras if len(p) > 60 and not re.search(junk, p, re.I)]
    return {"title": meta("og:title"), "description": meta("og:description"), "image": meta("og:image"),
            "site": meta("og:site_name"), "text": "\n".join(paras)[:5000], "html": raw[:800000]}


def find_browser():
    cands = []
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            cands.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
            cands.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    for n in ("chromium", "chromium-browser", "google-chrome", "microsoft-edge"):
        p = shutil.which(n)
        if p:
            cands.append(p)
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


# всплывашки «мы ценим вашу приватность / cookies»: что убрать и чем распознать, если осталось
CMP_BLOCK = ["*consensu.org*", "*privacy-mgmt.com*", "*cookielaw.org*", "*onetrust.com*", "*cookiebot.com*", "*didomi.io*",
             "*quantcast.com/choice*", "*quantcast.mgr.consensu*", "*trustarc.com*", "*sourcepoint*", "*usercentrics*",
             "*cookiepro.com*", "*consentmanager.net*", "*iubenda.com*", "*fundingchoicesmessages.google.com*",
             "*cmp.inmobi.com*", "*cdn.privacy-mgmt*", "*consent.*"]

CLEAN_JS = r"""
(() => {
  const words = /^(accept|agree|i agree|consent|allow|ok|got it|continue|aceitar|aceito|concordo|consentir|akzeptieren|alle akzeptieren|zustimmen|accepter|j'accepte|aceptar|accetta|zgadzam|akceptuj|принять|согласен|согласиться|погодитися|прийняти|згоден|дозволити)\b[^]{0,28}$/i;
  const no = /reject|decline|refuse|pay|subscribe|manage|options|settings|more|recusar|rejeitar|ablehnen|refuser|rechazar|rifiuta|odrzu|відмов|отказ/i;
  let clicked = 0;
  for (const b of document.querySelectorAll('button, a, [role=button], input[type=button], input[type=submit]')) {
    const t = (b.innerText || b.value || '').trim();
    if (t && t.length < 34 && words.test(t) && !no.test(t)) { try { b.click(); clicked++; } catch (e) {} }
  }
  const sel = '[id*=consent i],[class*=consent i],[id*=cookie i],[class*=cookie i],[id*=cmp i],[class*=cmp-],[id*=gdpr i],' +
              '[class*=gdpr i],[id^=sp_message],[class*=sp_message],[id*=onetrust i],[class*=qc-cmp],[id*=didomi i],' +
              '[class*=privacy-banner i],[id*=privacy i][class*=modal i],iframe[src*=consent],iframe[src*=privacy],' +
              'iframe[id*=sp_message],iframe[title*=privacy i],iframe[title*=consent i],[aria-label*=privacy i],[aria-label*=consent i]';
  let removed = 0;
  for (const el of document.querySelectorAll(sel)) {
    const cs = getComputedStyle(el);
    if (el.tagName === 'IFRAME' || cs.position === 'fixed' || cs.position === 'sticky' || +cs.zIndex > 100) { el.remove(); removed++; }
  }
  // любые фиксированные окна поверх страницы с текстом про приватность/куки
  const priv = /privacy|cookie|consent|personal data|personalised ads|personalized ads|ad.free|pay to|partners|privacidade|cookies|datenschutz|confidentialit|privacidad|prywatno|конфиденциальн|персональн|згод|дан[иі]х|файли cookie/i;
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el);
    if ((cs.position === 'fixed' || cs.position === 'absolute') && +cs.zIndex >= 10) {
      const r = el.getBoundingClientRect();
      if (r.width * r.height > innerWidth * innerHeight * 0.12 && priv.test((el.innerText || '').slice(0, 2000))) { el.remove(); removed++; }
    }
  }
  for (const n of [document.documentElement, document.body]) {
    if (!n) continue;
    n.style.setProperty('overflow', 'auto', 'important');
    n.style.setProperty('position', 'static', 'important');
    n.classList.remove('sp-message-open', 'modal-open', 'no-scroll', 'didomi-popup-open');
  }
  return clicked + removed;
})()
"""

# осталось ли что-то, что закрывает страницу (тогда скриншот не берём — будет карточка-заголовок)
BLOCKED_JS = r"""
(() => {
  const priv = /we value your privacy|cookie|consent|personal data|personalised ads|personalized ads|ad.free|privacidade|datenschutz|confidentialit|privacidad|prywatno|персональн|згод/i;
  const pts = [[.5,.35],[.5,.5],[.5,.65],[.3,.5],[.7,.5]];
  let hits = 0;
  for (const [fx, fy] of pts) {
    let el = document.elementFromPoint(innerWidth * fx, innerHeight * fy);
    if (el && el.tagName === 'IFRAME') { hits++; continue; }
    while (el && el !== document.body) {
      const cs = getComputedStyle(el);
      if ((cs.position === 'fixed') && priv.test((el.innerText || '').slice(0, 3000))) { hits++; break; }
      el = el.parentElement;
    }
  }
  const head = (document.body ? document.body.innerText : '').slice(0, 1500);
  return hits >= 2 || /we value your privacy/i.test(head) && hits >= 1;
})()
"""


def _cdp_shot(br, url, out_png, w, h, log=None):
    """Скриншот через DevTools: блокируем сервисы согласий, жмём «Принять», убираем окна про cookies."""
    import base64
    import json as _json
    import time
    import urllib.request as UR
    import websocket
    prof = tempfile.mkdtemp(prefix="shot_")
    args = [br, "--headless=new", "--remote-debugging-port=0", "--remote-allow-origins=*", f"--user-data-dir={prof}",
            "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--mute-audio", "--hide-scrollbars",
            "--disable-gpu", "--force-device-scale-factor=1", f"--window-size={w},{h}", "--lang=en-US",
            "--accept-lang=en-US,en", "about:blank"]
    if os.name != "nt" and os.geteuid() == 0:
        args.insert(1, "--no-sandbox")
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    ws = None
    try:
        pf, t0 = os.path.join(prof, "DevToolsActivePort"), time.time()
        while True:
            try:
                port = open(pf).read().split()[0]
                break
            except (OSError, IndexError):
                if time.time() - t0 > 30 or proc.poll() is not None:
                    return False
                time.sleep(.1)
        opener = UR.build_opener(UR.ProxyHandler({}))
        tabs = _json.loads(opener.open(f"http://127.0.0.1:{port}/json", timeout=15).read())
        tab = next(t for t in tabs if t.get("type") == "page")
        ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=60, http_no_proxy=["127.0.0.1"])
        n = [0]

        def cmd(method, **params):
            n[0] += 1
            ws.send(_json.dumps({"id": n[0], "method": method, "params": params}))
            while True:
                m = _json.loads(ws.recv())
                if m.get("id") == n[0]:
                    return m.get("result") or {}

        def js(code):
            r = cmd("Runtime.evaluate", expression=code, returnByValue=True)
            return (r.get("result") or {}).get("value")

        cmd("Network.enable")
        cmd("Network.setBlockedURLs", urls=CMP_BLOCK)
        cmd("Network.setUserAgentOverride", userAgent=UA["User-Agent"])
        cmd("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)
        cmd("Page.enable")
        cmd("Page.navigate", url=url)
        t0 = time.time()
        while time.time() - t0 < 25:
            if js("document.readyState") == "complete":
                break
            time.sleep(.3)
        time.sleep(2.0)
        for _ in range(3):                                  # окна согласия часто появляются с задержкой
            js(CLEAN_JS)
            time.sleep(1.0)
        js("window.scrollTo(0, 0)")
        time.sleep(.4)
        if js(BLOCKED_JS):
            if log:
                log("Скриншот статьи закрыт окном про cookies/приватность — беру карточку-заголовок вместо него")
            return False
        data = cmd("Page.captureScreenshot", format="png").get("data")
        if not data:
            return False
        with open(out_png, "wb") as f:
            f.write(base64.b64decode(data))
        return os.path.getsize(out_png) > 20000
    except Exception:
        return False
    finally:
        try:
            if ws:
                ws.close()
        except Exception:
            pass
        try:
            proc.kill()
            proc.wait(10)
        except Exception:
            pass
        shutil.rmtree(prof, ignore_errors=True)


def screenshot(url, out_png, w=1080, h=1500, log=None):
    """Скриншот страницы новости без окна. True — получилось и страницу ничего не закрывает
    (окна «мы ценим вашу приватность», cookies и т.п. убираются; если не убрались — False, будет карточка-заголовок)."""
    br = find_browser()
    if br:
        try:
            return _cdp_shot(br, url, out_png, w, h, log)
        except Exception:
            return False
    return False


# ----------------------------- сценарий -----------------------------
SCRIPT_PROMPT = """Você é o roteirista de um canal viral de notícias de futebol no TikTok/Reels/Shorts ({lang_name}).
Os vídeos que mais viralizam nesse nicho abrem com uma AFIRMAÇÃO CHOCANTE ou um TEASER de história nos primeiros 2 segundos,
usam frases curtas e informais (jeito brasileiro de falar, sem ser vulgar), têm uma virada no meio ("Mas tem um detalhe...")
e terminam com uma pergunta que provoca comentários.

REGRAS DE OURO:
- Use só fatos do texto abaixo (e da busca na internet, se ela for pedida no fim). Não invente números, valores, datas, nomes ou citações.
- Cite a fonte uma vez, de forma natural ("segundo o {source}").
- Nada de clickbait falso: o gancho precisa ser verdade pelo texto.

Responda SOMENTE com JSON:
{{"tag": "uma palavra para a etiqueta vermelha: BOMBA, URGENTE, OFICIAL, POLÊMICA, EXCLUSIVO, MERCADO, CRISE ou RECORDE",
 "hook": "manchete em MAIÚSCULAS de 2 a 5 palavras para a tela de abertura (ex.: 'ENDRICK NO MILAN?')",
 "hook_line": "primeira frase falada, até 12 palavras, choque ou teaser (ex.: 'O Milan quer o Endrick, e o Real Madrid está travando tudo.')",
 "script": "narração completa de 70 a 110 palavras, começando EXATAMENTE pela hook_line, frases curtas, uma virada no meio, termina com a pergunta",
 "number": {{"value": "o número mais forte do texto, curto, ex.: '€ 60 MI', '5 ANOS', '3 GOLS' — ou vazio se não houver número no texto", "label": "o que é esse número, até 30 caracteres"}},
 "quote": "uma frase real entre aspas do texto (até 90 caracteres) ou vazio se não houver",
 "quote_by": "quem disse a frase, ou vazio",
 "facts": ["2 ou 3 fatos curtos para a tela, até 40 caracteres cada"],
 "question": "pergunta final para os comentários, até 50 caracteres",
 "title": "título do post (até 80 caracteres)",
 "description": "descrição do post (1-2 frases) terminando com a pergunta",
 "hashtags": ["10 a 12 hashtags sem #, em ordem de importância: primeiro os MAIS ESPECÍFICOS da notícia (evento/torneio, clube, jogador/lutador, organização), depois os do tema; nada de genéricos tipo fyp/viral"]}}

Fonte: {source}
Título: {title}
Resumo: {summary}
Texto:
{text}
"""

DEEP_PT = """
ANTES DE ESCREVER, faça até 2 buscas na internet para dar PROFUNDIDADE à notícia: o contexto (o que aconteceu antes),
números que dão peso (valores, gols, sequência, tempo de contrato), o que isso muda (tabela, mercado, seleção) e a reação de
torcida/imprensa. Pode usar fatos da busca se vierem de fontes confiáveis — nunca invente.
ESTRUTURA DA NARRAÇÃO: gancho com tensão (conflito, número, mistério) → por que isso importa → o detalhe que pouca gente
sabe / a virada → o que pode acontecer agora → pergunta que divide opiniões. Cada frase precisa trazer informação nova,
sem enrolação e sem repetir o título. O título do post deve gerar curiosidade sem mentir.
"""

DEEP_PL = """
ZANIM NAPISZESZ, wykonaj do 2 wyszukiwań w internecie, żeby nadać newsowi GŁĘBIĘ: tło (co było wcześniej, poprzednie walki,
konflikty, wypowiedzi), liczby, które robią wrażenie (bilans, seria, nokauty, czas od ostatniej walki, pas), co to zmienia
(kto następny, ranking, gala) i reakcje kibiców/zawodników. Fakty z wyszukiwania wolno użyć, jeśli są z wiarygodnych źródeł — nic nie wymyślaj.
STRUKTURA LEKTORA: hak z napięciem (konflikt, liczba, tajemnica) → dlaczego to ważne → szczegół, o którym mało kto wie / zwrot →
co może się teraz wydarzyć → pytanie, które dzieli komentujących. Każde zdanie wnosi nową informację, bez lania wody
i bez powtarzania tytułu. Tytuł posta ma budzić ciekawość, ale nie kłamać.
"""

SCENES_SPEC = """

VIDEO EDITING (very important — the video must feel like a top sports-news channel, a new picture every 2-3 seconds):
In the SAME JSON add the key "scenes": 6-9 scenes that split the voice-over into visual beats.
The scene texts joined with spaces must be EXACTLY the "script". Each scene:
{{"text": "exact part of the script (1-2 short sentences)",
  "visual": "photo" (news photos) | "stock" (stock video b-roll) | "headline" (screenshot of the source article) |
            "number" (huge animated number) | "quote" (real quote on screen) | "list" (2-3 short facts) | "versus" (two names face to face),
  "caption": "2-4 words IN CAPITALS in {lang_name} — the key idea of this beat, shown big on screen (empty for number/quote/list/versus)",
  "query": "for EVERY scene: 2-4 English words to find stock video/photo that LITERALLY shows this beat
            (e.g. 'boxing gloves close up', 'stadium crowd night', 'contract signing pen', 'press conference microphones',
            'hospital corridor', 'airplane takeoff', 'money counting'); generic objects and places only, never people's names, never team names",
  "value": "for number: the number with unit, e.g. '€ 60 MI', '3 KO', '10-0'", "label": "for number: what it is, max 30 chars",
  "items": ["for list: 2-3 facts max 32 chars each", "for versus: exactly 2 names"], "by": "for quote: who said it"}}
Rules: scene 1 = hook_line, visual "photo". Every scene needs a DIFFERENT query (the video shows a new stock clip/photo per scene). Use "headline" once, where the source is cited. Use "number"/"quote" only with
real data from the text or your search. Never the same visual 3 times in a row; use "stock" 1-3 times when it fits.
Around the middle one scene must re-hook ("Mas tem um detalhe..." / "Ale jest jeden szczegół..."). The last scene = the question.
Total script 75-100 words (about 28-35 seconds), short spoken sentences, every sentence adds a new fact.
"""

TAGS = ["BOMBA", "URGENTE", "OFICIAL", "POLÊMICA", "EXCLUSIVO", "MERCADO", "CRISE", "RECORDE", "NOCAUTE", "CINTURÃO"]
TAGS_EN = ["BREAKING", "OFFICIAL", "EXCLUSIVE", "TRANSFER", "BOMBSHELL", "CRISIS", "RECORD", "INJURY", "SACKED"]

SCRIPT_PROMPT_EN = """You are the scriptwriter of a viral football news channel on TikTok/Reels/Shorts for UK fans ({lang_name}).
The best videos in this niche open with a PUNCHY line or a mystery in the first 2 seconds, use short spoken sentences like a
pundit on a podcast (British football vocabulary: gaffer, fee, deal done, here we go, top four, relegation scrap…),
one concrete fact per sentence (numbers, fees, dates, names), a twist in the middle and a question that splits the comments.
NEWS (source: {source}):
TITLE: {title}
SUMMARY: {summary}
TEXT: {text}

Rules:
- Use only facts from the text above (and from web search if requested at the end). Do not invent fees, quotes or dates.
- Fees in pounds or euros as in the source ("£60m"). No swearing, no betting tips.
- hook: 2-5 words IN CAPITALS for the screen (e.g. 'SALAH OUT?', '£100M BID!', 'SACKED AT LAST').
- tag: one of BREAKING, OFFICIAL, EXCLUSIVE, TRANSFER, BOMBSHELL, CRISIS, RECORD, INJURY, SACKED.
- hook_line: the first spoken sentence, max 12 words, creates tension.
- script: 70-110 words, starts with hook_line, ends with the question.
- facts: 2-3 short facts for the screen (max 32 characters each). number: {{"value": "£60M", "label": "transfer fee"}} if there is one, else {{}}.
- quote: a real short quote from the text if there is one, quote_by: who said it. question: the final question (max 8 words).
- title: post title up to 80 characters, curiosity without lying. description: 2 sentences + question. hashtags: 10-12 without #,
  most important first: the MOST SPECIFIC to this news (competition, club, player names) first, then topic tags; no fyp/viral.
Reply ONLY with JSON: {{"tag", "hook", "hook_line", "script", "facts", "number", "quote", "quote_by", "question", "title", "description", "hashtags"}}
"""

DEEP_EN = """
BEFORE WRITING, do up to 2 web searches to give the story DEPTH: the backstory (what happened before), numbers that add weight
(fees, goals, league position, contract length, unbeaten run), what it changes (table, transfer window, England squad) and the
reaction from fans/pundits. You may use facts from the search if they come from reliable sources — never invent anything.
VOICE-OVER STRUCTURE: tense hook (conflict, number, mystery) → why it matters → the detail most people missed / the twist →
what could happen next → a question that splits the comments. Every sentence adds a new fact, no filler, do not repeat the title.
The post title must create curiosity without lying.
"""

TAGS_PL = ["PILNE", "OFICJALNIE", "HIT", "SKANDAL", "NOKAUT", "WALKA", "GALA", "SENSACJA"]

SCRIPT_PROMPT_FIGHT = """Jesteś scenarzystą wiralowego kanału o sportach walki (MMA, KSW, UFC, boks, freak fighty) na TikTok/Reels/Shorts, język: {lang_name}.
Najlepsze filmy w tej niszy zaczynają się od MOCNEGO ZDANIA lub zagadki w pierwszych 2 sekundach, mają krótkie, potoczne zdania
(jak polski komentator, bez wulgaryzmów), zwrot akcji w środku („Ale jest jeden szczegół…”) i kończą się pytaniem do komentarzy.

ZASADY:
- Używaj tylko faktów z tekstu poniżej (i z wyszukiwania, jeśli jest o nie prośba na końcu). Nie wymyślaj liczb, dat, nazwisk ani cytatów.
- Raz naturalnie podaj źródło („jak podaje {source}”).
- Żadnego fałszywego clickbaitu: hak musi być prawdziwy według tekstu.

Odpowiedz WYŁĄCZNIE JSON-em:
{{"tag": "jedno z: PILNE, OFICJALNIE, HIT, SKANDAL, NOKAUT, WALKA, GALA, SENSACJA",
 "hook": "napis na ekran, 2-5 słów, WIELKIMI LITERAMI",
 "hook_line": "pierwsze wypowiedziane zdanie, do 12 słów",
 "script": "pełny tekst lektora, 70-110 słów, zaczyna się DOKŁADNIE od hook_line, kończy pytaniem",
 "number": {{"value": "najmocniejsza liczba z tekstu, krótko (np. '3 RUNDY', '10 WYGRANYCH') albo pusto", "label": "co to za liczba, do 30 znaków"}},
 "quote": "prawdziwy cytat z tekstu (do 90 znaków) albo pusto",
 "quote_by": "kto to powiedział albo pusto",
 "facts": ["2-3 krótkie fakty na ekran, do 40 znaków"],
 "question": "pytanie do komentarzy, do 50 znaków",
 "title": "tytuł posta (do 80 znaków)",
 "description": "opis posta (1-2 zdania) kończący się pytaniem",
 "hashtags": ["10-12 hashtagów bez #, od najważniejszych: najpierw NAJBARDZIEJ KONKRETNE dla tego newsa (gala np. ksw105, organizacja ksw/ufc/famemma/oktagon, nazwiska zawodników łącznie np. szpilka, mamedkhalidov), potem tematyczne; bez fyp/viral"]}}

Źródło: {source}
Tytuł: {title}
Zajawka: {summary}
Tekst:
{text}
"""


SCRIPT_PROMPT_FIGHT_PT = SCRIPT_PROMPT.replace("notícias de futebol", "notícias de lutas (MMA, UFC, boxe)") \
    .replace("misturando amplas (futebol) e específicas (nomes de clubes/jogadores)",
             "misturando amplas (mma, ufc, lutas) e específicas (nomes dos lutadores)") \
    .replace("'ENDRICK NO MILAN?'", "'POATAN VOLTA?'") \
    .replace("'O Milan quer o Endrick, e o Real Madrid está travando tudo.'", "'O Poatan quer a revanche, e o UFC está travando tudo.'") \
    .replace("BOMBA, URGENTE, OFICIAL, POLÊMICA, EXCLUSIVO, MERCADO, CRISE ou RECORDE", "BOMBA, URGENTE, OFICIAL, POLÊMICA, EXCLUSIVO, NOCAUTE, CINTURÃO ou RECORDE")


def _guess_tag(t, lang="pt"):
    t = t.lower()
    if lang == "en":
        for k, v in (("official", "OFFICIAL"), ("confirm", "OFFICIAL"), ("sack", "SACKED"), ("injur", "INJURY"),
                     ("bid", "TRANSFER"), ("transfer", "TRANSFER"), ("sign", "TRANSFER"), ("deal", "TRANSFER"),
                     ("exclusive", "EXCLUSIVE"), ("record", "RECORD"), ("crisis", "CRISIS"), ("row", "BOMBSHELL")):
            if k in t:
                return v
        return "BREAKING"
    if lang == "pl":
        for k, v in (("oficjal", "OFICJALNIE"), ("ogłos", "OFICJALNIE"), ("nokaut", "NOKAUT"), ("znokaut", "NOKAUT"),
                     ("skandal", "SKANDAL"), ("afera", "SKANDAL"), ("gala", "GALA"), ("walk", "WALKA"), ("sensac", "SENSACJA")):
            if k in t:
                return v
        return "PILNE"
    for k, v in (("oficial", "OFICIAL"), ("anuncia", "OFICIAL"), ("contrat", "MERCADO"), ("proposta", "MERCADO"),
                 ("milhões", "MERCADO"), ("demit", "CRISE"), ("crise", "CRISE"), ("polêm", "POLÊMICA"), ("recorde", "RECORDE"),
                 ("lesão", "URGENTE"), ("cirurgia", "URGENTE")):
        if k in t:
            return v
    return "URGENTE"


def _short_hook(title):
    """Заголовок -> короткая манчета капсом для экрана-хука (без ИИ): до первой запятой/двоеточия, максимум 7 слов."""
    t = re.split(r"[:;,—–]\s|\s-\s", title)[0].strip()
    words = t.split()
    if len(words) > 7:
        t = " ".join(words[:7]) + "…"
    return t.upper()


def _find_number(text):
    m = re.search(r"((?:R\$|€|US\$|\$|£)\s?\d[\d.,]*\s?(?:mi|milhões|milhão|bi|bilhão|mil|m|bn|million|billion)?\b)", text, re.I)
    if m:
        return m.group(1).upper().replace("MILHÕES", "MI").replace("MILHÃO", "MI").strip()
    m = re.search(r"\b(\d{1,3})\s+(anos|gols|jogos|títulos|vitórias|partidas|years|goals|games|titles|wins|matches|trophies)\b", text, re.I)
    if m:
        return f"{m.group(1)} {m.group(2).upper()}"
    return ""


def _find_quote(text):
    m = re.search(r"[“\"]([^”\"]{25,110})[”\"]", text)
    return m.group(1).strip() if m else ""


_TEXT_KEYS = ("text", "voice", "voiceover", "narration", "line", "say", "speech", "tekst", "texto")


def _fix_ai_script(js):
    """Ответ ИИ бывает в чуть другом виде (особенно у дешёвой модели): текст сцены под другим ключом, нет общего
    «script», сцены внутри другого объекта. Приводим к нужному виду; если текста нет совсем — None (возьмём шаблон)."""
    if not isinstance(js, dict):
        return None
    if not isinstance(js.get("scenes"), list):
        for v in js.values():
            if isinstance(v, dict) and isinstance(v.get("scenes"), list):
                js = dict(v, **{k: x for k, x in js.items() if k != "scenes" and not isinstance(x, dict)})
                break
    scenes = []
    for s_ in js.get("scenes") or []:
        if isinstance(s_, str):
            s_ = {"text": s_}
        if not isinstance(s_, dict):
            continue
        t = next((str(s_[k]).strip() for k in _TEXT_KEYS if str(s_.get(k) or "").strip()), "")
        if t:
            scenes.append(dict(s_, text=t))
    js["scenes"] = scenes
    script = str(js.get("script") or "").strip()
    if not script and scenes:
        script = " ".join(x["text"] for x in scenes)
    if len(script.split()) < 12:
        print("Сценарий ИИ без текста — беру шаблон. Ключи ответа:", list(js)[:12])
        return None
    js["script"] = script
    if not js.get("hook_line"):
        js["hook_line"] = scenes[0]["text"] if scenes else re.split(r"(?<=[.!?])\s+", script)[0]
    return js


def write_script(item, art, geo="BR", api_key=None, model=None):
    g = GEOS[geo]
    title = art.get("title") or item["title"]
    summary = art.get("description") or item.get("summary") or ""
    text = art.get("text") or ""
    if api_key:
        fp = SCRIPT_PROMPT_FIGHT_PT if g["lang"] == "pt" else SCRIPT_PROMPT_FIGHT
        prompt = (fp if g.get("sport") == "fights" else SCRIPT_PROMPT_EN if g["lang"] == "en" else SCRIPT_PROMPT).format(
            lang_name=g.get("lang_name", g["lang"]), source=item["source"], title=title, summary=summary, text=text[:4500])
        deep = DEEP_PL if g["lang"] == "pl" else DEEP_EN if g["lang"] == "en" else DEEP_PT
        js = None
        prompt += SCENES_SPEC.format(lang_name=g.get("lang_name", g["lang"]))
        from fights import agent as _ag
        for searches in ((0,) if _ag.ECONOMY else (2, 0)):   # экономно — по статье без веб-поиска; иначе сначала с поиском
            try:
                from fights.agent import ask
                js = ask(api_key, (prompt + deep) if searches else prompt, searches=searches, model=model, max_tokens=6000)
                if js:
                    break
            except Exception as e:  # без ИИ — запасной вариант ниже
                print("Сценарий ИИ не получился:", e)
        js = _fix_ai_script(js) if js else None
        if js:
            js["facts"] = [f for f in js.get("facts", []) if f][:3]
            tags_ok = TAGS_PL if g["lang"] == "pl" else TAGS_EN if g["lang"] == "en" else TAGS
            js["tag"] = (js.get("tag") or "").upper() if (js.get("tag") or "").upper() in tags_ok else _guess_tag(title, g["lang"])
            js["hook"] = (js.get("hook") or _short_hook(title)).upper()[:40]
            js.setdefault("number", {})
            js["by"] = "ai"
            return js
    sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", (summary + " " + text).strip()) if x.strip()]
    words, script = 0, []
    for s_ in sents:
        script.append(s_)
        words += len(s_.split())
        if words > 75:
            break
    facts = []
    for s_ in sents[1:8]:
        if 25 <= len(s_) <= 160 and not s_.lower().startswith(("publicado", "atualizado", "foto", "por ", "published", "updated", "image", "by ")) \
                and not re.search(r"informação|novidades|cadastr|e-mail|clique|siga|sign up|newsletter|click|follow us", s_, re.I):
            facts.append(s_ if len(s_) <= 44 else s_[:42].rsplit(" ", 1)[0].rstrip(",;:") + "…")
    num = _find_number(title + " " + summary)  # без ИИ — только число из заголовка/анонса, чтобы не потерять смысл
    quote = _find_quote(text)
    hook_line = title if len(title.split()) <= 14 else " ".join(title.split()[:14]) + "…"
    hook_line = hook_line if hook_line.rstrip().endswith((".", "!", "?", "…")) else hook_line.rstrip() + "."
    if g["lang"] == "en":
        return {"tag": _guess_tag(title + " " + summary, "en"), "hook": _short_hook(title), "hook_line": hook_line,
                "script": hook_line + " According to " + item["source"] + ": " + " ".join(script) + " What do you make of it?",
                "facts": facts[:3], "number": {"value": num, "label": ""}, "quote": quote, "quote_by": "",
                "question": "What do you make of it?", "title": title[:90], "description": summary[:200] + " What do you think? 👇",
                "hashtags": ["football", "premierleague", "footballnews", "transfernews", "fyp"], "by": "template"}
    if g["lang"] == "pl":
        return {"tag": _guess_tag(title + " " + summary, "pl"), "hook": _short_hook(title), "hook_line": hook_line,
                "script": hook_line + " Jak podaje " + item["source"] + ": " + " ".join(script) + " Co o tym myślisz?",
                "number": {"value": "", "label": ""}, "quote": quote, "quote_by": "", "facts": facts[:3],
                "question": "Co o tym myślisz?", "title": title[:90], "description": summary[:200] + " Co o tym myślisz? 👇",
                "hashtags": ["mma", "ksw", "ufc", "sportywalki", "walka", "fyp"], "by": "template"}
    return {"tag": _guess_tag(title + " " + summary), "hook": _short_hook(title), "hook_line": hook_line,
            "script": hook_line + " Segundo o " + item["source"] + ": " + " ".join(script) + " E aí, o que você acha?",
            "number": {"value": num, "label": ""}, "quote": quote, "quote_by": "", "facts": facts[:3],
            "question": "O que você acha?", "title": title[:90], "description": summary[:200],
            "hashtags": ["mma", "ufc", "lutas", "noticias", "fyp"] if g.get("sport") == "fights" else
            ["futebol", "noticias", "futebolbrasileiro", "mercadodabola", "fyp"], "by": "template"}


# ----------------------------- видео -----------------------------
def _fit(img, w, h):
    ih, iw = img.shape[:2]
    s = max(w / iw, h / ih)
    r = cv2.resize(img, (int(iw * s + 1), int(ih * s + 1)), interpolation=cv2.INTER_AREA)
    y0, x0 = (r.shape[0] - h) // 2, (r.shape[1] - w) // 2
    return r[y0:y0 + h, x0:x0 + w]


def _round_card(img, radius=28):
    h, w = img.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    cv2.rectangle(mask, (radius, 0), (w - radius, h), 255, -1)
    cv2.rectangle(mask, (0, radius), (w, h - radius), 255, -1)
    for cx, cy in ((radius, radius), (w - radius, radius), (radius, h - radius), (w - radius, h - radius)):
        cv2.circle(mask, (cx, cy), radius, 255, -1, cv2.LINE_AA)
    return mask


def _paste(dst, src, mask, x, y):
    h, w = src.shape[:2]
    H, W = dst.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    s = src[y0 - y:y1 - y, x0 - x:x1 - x]
    m = mask[y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32)[..., None] / 255
    d = dst[y0:y1, x0:x1]
    dst[y0:y1, x0:x1] = (d * (1 - m) + s * m).astype(np.uint8)


def _caption_events(words, offset=0.0, per=3):
    out, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= per or w["word"].strip()[-1:] in ".,!?":
            out.append((cur[0]["start"] + offset, cur[-1]["end"] + offset, " ".join(x["word"].strip() for x in cur)))
            cur = []
    if cur:
        out.append((cur[0]["start"] + offset, cur[-1]["end"] + offset, " ".join(x["word"].strip() for x in cur)))
    for i in range(len(out) - 1):  # без «дыр» между кусками
        out[i] = (out[i][0], max(out[i][1], out[i + 1][0]), out[i][2])
    return out


def _karaoke(words, offset=0.0, per=3):
    """Субтитры кусками по 2–3 слова, текущее слово подсвечено жёлтым."""
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= per or w["word"].strip()[-1:] in ".,!?":
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    out = []
    for ci, ch in enumerate(chunks):
        end_chunk = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else ch[-1]["end"] + 0.3
        for j, w in enumerate(ch):
            a = w["start"]
            b = ch[j + 1]["start"] if j + 1 < len(ch) else end_chunk
            parts = []
            for k, x in enumerate(ch):
                t = zalip._esc(x["word"].strip())
                parts.append("{\\c&H00D7FF&\\fscx108\\fscy108}" + t + "{\\c&HFFFFFF&\\fscx100\\fscy100}" if k == j else t)
            out.append((a + offset, max(a + 0.05, b) + offset, " ".join(parts)))
    return out


def _est_words(text, total):
    ws = text.split()
    n = len(ws) or 1
    step = total / n
    return [{"word": " " + w, "start": i * step, "end": (i + 1) * step} for i, w in enumerate(ws)]


def _sfx_whoosh(sr, dur=0.38, seed=0):
    n = int(sr * dur)
    t = np.arange(n) / sr
    noise = np.random.default_rng(seed).standard_normal(n).astype(np.float32)
    k = 12
    noise = np.convolve(noise, np.ones(k) / k, "same")  # мягче
    env = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 2
    sweep = np.sin(2 * np.pi * (300 + 1800 * t / dur) * t) * 0.15
    return (noise * 0.9 + sweep) * env * 0.5


def _sfx_boom(sr, dur=0.9):
    t = np.arange(int(sr * dur)) / sr
    body = np.sin(2 * np.pi * (48 + 60 * np.exp(-t * 18)) * t) * np.exp(-t * 4.5)
    click = np.random.default_rng(3).standard_normal(len(t)) * np.exp(-t * 60) * 0.4
    return (body + click) * 0.8


def _ken(card, z, W=1080):
    """Карточка с медленным приближением, обрезанная до исходного размера."""
    h, w = card.shape[:2]
    zz = cv2.resize(card, (int(w * z), int(h * z)), interpolation=cv2.INTER_LINEAR)
    y0, x0 = (zz.shape[0] - h) // 2, (zz.shape[1] - w) // 2
    return zz[y0:y0 + h, x0:x0 + w]


def _shadowed(img, card, x, y, mask):
    sh = np.zeros(img.shape[:2], np.uint8)
    h, w = card.shape[:2]
    cv2.rectangle(sh, (x + 8, y + 18), (x + w + 8, y + h + 18), 255, -1)
    sh = cv2.GaussianBlur(sh[::4, ::4], (0, 0), 6)
    sh = cv2.resize(sh, (img.shape[1], img.shape[0]))
    img[:] = (img * (1 - sh[..., None] / 255.0 * 0.6)).astype(np.uint8)
    _paste(img, card, mask, x, y)


def make_news_video(item, out_path, geo="BR", settings=None, progress=None, seed=None, tmp_keep=None):
    """Один новостной ролик (см. make_news_videos)."""
    return make_news_videos(item, [out_path], geo, settings, progress, seed)[0]


# запасные формулировки, если ИИ нет (тексты копий отличаются хотя бы хуком, вопросом и заголовком)
_ALT = {
    "pl": {"hook": ["UWAGA: {h}", "{h}?!", "TO JUŻ PEWNE", "NIKT SIĘ NIE SPODZIEWAŁ", "MAMY NEWSA", "GORĄCO: {h}", "{h}!", "HIT DNIA", "SZOK: {h}"],
           "q": ["A ty co o tym sądzisz?", "Dobra decyzja?", "Kto ma rację?", "Jak to się skończy?", "Twoim zdaniem to dobrze?",
                 "Spodziewałeś się tego?", "Piszcie w komentarzach!", "Za czy przeciw?", "Co dalej?"],
           "t": ["🔥 {t}", "{t} 😳", "⚡ {t}", "{t} — co dalej?", "‼️ {t}", "{t} 👊", "Mamy to: {t}", "{t} 🤯", "Pilne: {t}"]},
    "en": {"hook": ["BREAKING: {h}", "{h}?!", "IT'S OFFICIAL", "NOBODY SAW THIS", "HUGE NEWS", "{h}!", "WOW: {h}", "BIG ONE", "LATEST: {h}"],
           "q": ["What do you make of it?", "Right call?", "Who's right here?", "How does this end?", "Good or bad move?",
                 "Did you see this coming?", "Thoughts below!", "Yes or no?", "What happens next?"],
           "t": ["🔥 {t}", "{t} 😳", "⚡ {t}", "{t} — what next?", "‼️ {t}", "{t} 👀", "Confirmed: {t}", "{t} 🤯", "Breaking: {t}"]},
    "pt": {"hook": ["URGENTE: {h}", "{h}?!", "É OFICIAL", "NINGUÉM ESPERAVA", "BOMBA", "{h}!", "OLHA ISSO: {h}", "AGORA É SÉRIO", "PLANTÃO: {h}"],
           "q": ["E aí, o que você acha?", "Foi a decisão certa?", "Quem tem razão?", "Como isso termina?", "Bom ou ruim?",
                 "Você esperava isso?", "Comenta aí!", "Concorda ou não?", "E agora?"],
           "t": ["🔥 {t}", "{t} 😳", "⚡ {t}", "{t} — e agora?", "‼️ {t}", "{t} 👀", "Confirmado: {t}", "{t} 🤯", "Urgente: {t}"]},
}


def _vary_template(sc, k, lang):
    """Версия k (1..) без ИИ: другой хук, вопрос, заголовок, подписи сцен в другом порядке."""
    import copy as _c
    a = _ALT.get(lang) or _ALT["pt"]
    v = _c.deepcopy(sc)
    h = (sc.get("hook") or "").strip()
    v["hook"] = a["hook"][(k - 1) % len(a["hook"])].format(h=h).upper()[:40]
    v["title"] = a["t"][(k - 1) % len(a["t"])].format(t=(sc.get("title") or "").strip())[:95]
    d = (sc.get("description") or "").strip()
    v["description"] = (re.sub(r"[^.!?]*\?\s*$", "", d).strip() + " " + a["q"][(k - 1) % len(a["q"])]).strip()
    caps = [s_.get("caption") or "" for s_ in v.get("scenes") or []]
    for s_, c_ in zip(v.get("scenes") or [], caps[1:] + caps[:1] if k % 2 else caps[::-1]):   # подписи сцен — в другом порядке
        if s_.get("visual") not in ("number", "quote", "list", "versus"):
            s_["caption"] = c_
    return v


def _uniq_vf(rng):
    """Уникализация картинки копии (как в «Обработке»): свой кадр (зум/сдвиг, лёгкий поворот), цвет, зерно, виньетка."""
    z = rng.uniform(0.93, 0.975)
    rot = rng.choice([0, 0, rng.uniform(-0.9, 0.9)])
    vf = f"rotate={rot:.2f}*PI/180:c=black," if rot else ""
    vf += (f"crop=trunc(iw*{z:.3f}/2)*2:trunc(ih*{z:.3f}/2)*2:(iw-iw*{z:.3f})*{rng.uniform(0.3, 0.7):.2f}:(ih-ih*{z:.3f})*{rng.uniform(0.3, 0.7):.2f},"
           f"scale=1080:1920,eq=contrast={rng.uniform(0.95, 1.08):.3f}:brightness={rng.uniform(-0.035, 0.035):.3f}:"
           f"saturation={rng.uniform(0.9, 1.15):.3f}:gamma={rng.uniform(0.95, 1.05):.3f},hue=h={rng.uniform(-8, 8):.1f},")
    if rng.random() < 0.6:
        vf += f"noise=alls={rng.randint(3, 8)}:allf=t,"
    if rng.random() < 0.5:
        vf += f"vignette=angle=PI/{rng.uniform(4.5, 6.5):.2f},"
    return vf


_ACCENTS = ["3CFF78", "FFDC00", "008CFF", "C850FF", "3C3CFF", "00D7FF", "FFB400", "64FFFF", "B4FF00", "FF64B4"]   # ASS: BBGGRR


def _uniq_params(rng, k):
    """Копия k: свой акцентный цвет, размер и высота субтитров, место хука, скорость ролика."""
    return {"accent": _ACCENTS[(k - 1) % len(_ACCENTS)], "cap_fs": rng.choice([64, 68, 70, 78, 82]),
            "cap_font": rng.choice(["Montserrat Black", "Montserrat ExtraBold"]), "cap_mv": rng.choice([240, 280, 360, 420, 470]),
            "hook_y": rng.choice([780, 840, 960, 1020]), "speed": round(rng.choice([rng.uniform(0.95, 0.98), rng.uniform(1.02, 1.06)]), 3)}


REWRITE_KEYS = ["hook", "tag", "title", "description", "captions"]   # озвучка общая — меняется только то, что на экране и в посте


def make_news_videos(item, out_paths, geo="BR", settings=None, progress=None, seed=None):
    """Новостные ролики v2 (см. football/newsvid.py): сцены, много картинок и стоков, смена кадра каждые 2–3 с,
    переходы, ключевые слова, субтитры по словам, хук в начале и вопрос в конце.
    out_paths — по пути на каждую копию: одна новость → N уникальных роликов для N каналов (свой текст, хук, заголовок,
    описание, озвучка, сток, монтаж и цвет; хэштеги одинаковые)."""
    from . import newsvid as NV, tags as TG
    settings = settings or {}
    prog = progress or (lambda *_: None)
    rng = random.Random(seed)
    tmp = tempfile.mkdtemp(prefix="news_")
    sport = "fights" if GEOS[geo].get("sport") == "fights" else "football"
    n_cp = len(out_paths)
    key = (settings.get("api_key") or "").strip() or None
    try:
        prog("Читаю статью…", 0.03)
        try:
            art = read_article(item["link"])
        except Exception:
            art = {"title": item["title"], "description": item.get("summary", ""), "image": item.get("image"), "text": "", "html": ""}
        prog("Скриншот источника…", 0.05)
        shot = os.path.join(tmp, "shot.png")
        has_shot = screenshot(item["link"], shot, log=lambda m_: prog(m_, 0.05))
        shot_img = NV.imread_u(shot) if has_shot else None
        has_shot = shot_img is not None

        prog("Собираю фото из статьи и похожих новостей…", 0.07)
        related = []
        for link in (item.get("also") or [])[:2]:
            try:
                related.append((_get(link, timeout=15).decode("utf-8", "replace")[:800000], link))
            except Exception:
                pass
        photos = NV.gather_photos(dict(item, image=art.get("image") or item.get("image")), art.get("html") or "", related,
                                  limit=8, log=lambda m: prog(m)) if settings.get("news_photo", True) else []

        prog("Агент пишет сценарий…", 0.1)
        sc = write_script(item, art, geo, key)
        sc["scenes"] = NV.clean_scenes(sc, True, sport)
        if not sc["scenes"] or not (sc.get("script") or "").strip():      # совсем пусто — шаблон по статье
            sc = write_script(item, art, geo, None)
            sc["scenes"] = NV.clean_scenes(sc, True, sport)
        lang = GEOS[geo]["lang"]
        five, yt = TG.build(sc.get("hashtags") or [], sport, lang)
        cta = TG.cta_for(lang)
        if cta and cta["voice"] not in sc["script"]:          # призыв в конце озвучки: «ссылка в профиле канала»
            sc["script"] = sc["script"].rstrip() + " " + cta["voice"]
            sc["scenes"][-1]["text"] = sc["scenes"][-1]["text"].rstrip() + " " + cta["voice"]

        from . import voice as VC
        cfg = VC.voice_cfg(settings, settings.get("_data_dir"), required=settings.get("foot_voice", True))
        results, hooks = [], [sc.get("hook")]
        for k, out_path in enumerate(out_paths):
            p0, span = k / n_cp, 1 / n_cp
            cp = lambda m, p=None, p0=p0, span=span: prog((f"Копия {k + 1}/{n_cp}: " if n_cp > 1 else "") + m,
                                                          p0 + span * (0.12 + 0.88 * (p or 0)) if n_cp > 1 else (p if p is not None else None))
            crng = random.Random(rng.randrange(1 << 30))
            if k == 0:
                s_k = sc
            else:
                s_k = None
                if key and sc.get("by") == "ai":
                    cp("ИИ переписывает текст для этого канала…", 0.02)
                    try:
                        from fights.agent import rewrite
                        src = dict(sc, captions=[s_.get("caption") or "" for s_ in sc["scenes"]])
                        rw = rewrite(key, src, REWRITE_KEYS, GEOS[geo].get("lang_name", lang), k + 1, avoid=hooks, log=lambda m: cp(m))
                        if rw and rw.get("hook"):
                            import copy as _c
                            s_k = _c.deepcopy(sc)
                            caps = rw.pop("captions", None)
                            s_k.update(rw)
                            s_k["hook"] = str(s_k.get("hook") or sc["hook"]).upper()[:40]
                            if isinstance(caps, list) and len(caps) == len(s_k["scenes"]):
                                for s_, c_ in zip(s_k["scenes"], caps):
                                    if s_.get("caption"):
                                        s_["caption"] = str(c_ or s_["caption"]).upper()[:28]
                            s_k["by"] = "ai"
                    except Exception as e:
                        cp(f"Переписать текст не вышло ({e}) — делаю свой вариант")
                if s_k is None:
                    s_k = _vary_template(sc, k, lang)
                s_k["script"], s_k["question"] = sc["script"], sc.get("question")     # голос один на все копии
                hooks.append(s_k.get("hook"))
            s_k["hashtags"] = list(five)

            stock = {}
            if (settings.get("pexels_key") or settings.get("pixabay_key")):
                cp("Подбираю видео и фото к каждой сцене (сток)…", 0.05)
                cache = os.path.join(settings.get("_data_dir") or tmp, "football", "broll_cache")
                try:
                    stock = NV.stock_for_scenes(s_k["scenes"], settings, cache, log=lambda m: cp(m), seed=crng.randint(0, 10 ** 6))
                except Exception as e:
                    cp(f"Сток не подобрался: {e}")
            if not any(v_.get("clip") for v_ in stock.values()):
                for s_ in s_k["scenes"]:
                    if s_["visual"] == "stock":
                        s_["visual"] = "photo"
            ph = list(photos)
            if k:
                crng.shuffle(ph)
            if k == 0:                 # озвучка одна на все копии — кредиты ElevenLabs тратятся один раз
                vclip, words = None, []
                if cfg:
                    cp("Озвучка…", 0.1)
                    try:
                        vclip, words = VC.say(sc["script"], cfg, lang, speed=1.08)
                    except Exception as e:
                        raise RuntimeError(f"ElevenLabs не озвучил новость: {e}")
                    vdur = words[-1]["end"] if words else len(vclip) / VC.SR
                if vclip is None:
                    vdur = max(16.0, min(36.0, len(sc["script"].split()) / 2.7))
                    words = _est_words(sc["script"], vdur)
            lead = 0.15
            karaoke = _karaoke(words, lead)
            rs = (dict(settings, _vf=_uniq_vf(crng), **({"_uq": _uniq_params(crng, k)} if k else {})) if n_cp > 1 else settings)
            ctmp = os.path.join(tmp, f"c{k}")
            os.makedirs(ctmp, exist_ok=True)
            total, n_shots = NV.render(item, s_k, out_path, lang, ctmp, ph, shot_img, stock, words, vclip, vdur, rs,
                                       karaoke, (_sfx_whoosh, _sfx_boom), crng, cp)
            num = (s_k.get("number") or {}).get("value") or ""
            desc = (s_k.get("description") or "").strip()
            if cta:
                desc = cta["desc"] + "\n\n" + desc
            results.append({"file": out_path, "title": s_k.get("title"), "description": desc,
                            "hashtags": list(five), "hashtags_yt": list(yt), "copy": k + 1, "copies": n_cp,
                            "hook": s_k.get("hook"), "tag": s_k.get("tag"), "script": s_k.get("script"), "facts": s_k.get("facts") or [],
                            "number": num, "quote": s_k.get("quote"), "question": s_k.get("question"), "source": item["source"],
                            "link": item["link"], "screenshot": bool(has_shot), "voice": vclip is not None, "script_by": s_k.get("by"),
                            "duration": round(total, 1), "scenes": len(s_k["scenes"]), "shots": n_shots, "photos": len(photos),
                            "stock_video": sum(1 for v_ in stock.values() if v_.get("clip")),
                            "stock_photo": sum(1 for v_ in stock.values() if v_.get("img") is not None)})
        return results
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
