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
            "site": meta("og:site_name"), "text": "\n".join(paras)[:5000]}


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


def screenshot(url, out_png, w=1080, h=1500):
    """Скриншот страницы новости через Edge/Chrome без окна. True, если получилось."""
    br = find_browser()
    if br:
        prof = tempfile.mkdtemp(prefix="shot_")
        try:
            cmd = [br, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--mute-audio", "--no-first-run",
                   "--no-default-browser-check", f"--user-data-dir={prof}", f"--window-size={w},{h}",
                   "--virtual-time-budget=9000", "--force-device-scale-factor=1", f"--screenshot={out_png}", url]
            kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
            subprocess.run(cmd, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
        except Exception:
            pass
        finally:
            shutil.rmtree(prof, ignore_errors=True)
        if os.path.isfile(out_png) and os.path.getsize(out_png) > 20000:
            return True
    try:  # запасной вариант для разработки (Linux)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": w, "height": h}, user_agent=UA["User-Agent"])
            pg.goto(url, timeout=40000, wait_until="load")
            pg.mouse.wheel(0, 1500)
            pg.wait_for_timeout(1500)
            pg.mouse.wheel(0, -1500)
            pg.wait_for_timeout(1500)
            pg.screenshot(path=out_png)
            b.close()
        return os.path.isfile(out_png)
    except Exception:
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
 "hashtags": ["6 a 8 hashtags sem #, misturando amplas (futebol) e específicas (nomes de clubes/jogadores)"]}}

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

TAGS = ["BOMBA", "URGENTE", "OFICIAL", "POLÊMICA", "EXCLUSIVO", "MERCADO", "CRISE", "RECORDE", "NOCAUTE", "CINTURÃO"]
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
 "hashtags": ["6-8 hashtagów bez #, ogólne (mma, ksw, ufc) i konkretne (nazwiska zawodników)"]}}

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
    m = re.search(r"((?:R\$|€|US\$|\$)\s?\d[\d.,]*\s?(?:mi|milhões|milhão|bi|bilhão|mil)?)", text, re.I)
    if m:
        return m.group(1).upper().replace("MILHÕES", "MI").replace("MILHÃO", "MI").strip()
    m = re.search(r"\b(\d{1,3})\s+(anos|gols|jogos|títulos|vitórias|partidas)\b", text, re.I)
    if m:
        return f"{m.group(1)} {m.group(2).upper()}"
    return ""


def _find_quote(text):
    m = re.search(r"[“\"]([^”\"]{25,110})[”\"]", text)
    return m.group(1).strip() if m else ""


def write_script(item, art, geo="BR", api_key=None, model=None):
    g = GEOS[geo]
    title = art.get("title") or item["title"]
    summary = art.get("description") or item.get("summary") or ""
    text = art.get("text") or ""
    if api_key:
        fp = SCRIPT_PROMPT_FIGHT_PT if g["lang"] == "pt" else SCRIPT_PROMPT_FIGHT
        prompt = (fp if g.get("sport") == "fights" else SCRIPT_PROMPT).format(
            lang_name=g.get("lang_name", g["lang"]), source=item["source"], title=title, summary=summary, text=text[:4500])
        deep = DEEP_PL if g["lang"] == "pl" else DEEP_PT
        js = None
        for searches in (2, 0):      # сначала с поиском контекста в интернете, если не вышло — по одной статье
            try:
                from fights.agent import ask
                js = ask(api_key, (prompt + deep) if searches else prompt, searches=searches, model=model, max_tokens=1800)
                if js:
                    break
            except Exception as e:  # без ИИ — запасной вариант ниже
                print("Сценарий ИИ не получился:", e)
        if js:
            js["facts"] = [f for f in js.get("facts", []) if f][:3]
            tags_ok = TAGS_PL if g["lang"] == "pl" else TAGS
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
        if 25 <= len(s_) <= 160 and not s_.lower().startswith(("publicado", "atualizado", "foto", "por ")) \
                and not re.search(r"informação|novidades|cadastr|e-mail|clique|siga", s_, re.I):
            facts.append(s_ if len(s_) <= 44 else s_[:42].rsplit(" ", 1)[0].rstrip(",;:") + "…")
    num = _find_number(title + " " + summary)  # без ИИ — только число из заголовка/анонса, чтобы не потерять смысл
    quote = _find_quote(text)
    hook_line = title if len(title.split()) <= 14 else " ".join(title.split()[:14]) + "…"
    hook_line = hook_line if hook_line.rstrip().endswith((".", "!", "?", "…")) else hook_line.rstrip() + "."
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
    """Новостной ролик по формуле вирусных спортивных шортсов:
    0–2.5 с — экран-хук (красная плашка + манчет капсом, удар), дальше смена картинки каждые 2–4 с:
    скриншот источника, крупная цифра, цитата, факты; субтитры с подсветкой слова; в конце вопрос в комментарии."""
    settings = settings or {}
    prog = progress or (lambda *_: None)
    rng = random.Random(seed)
    tmp = tempfile.mkdtemp(prefix="news_")
    try:
        prog("Читаю статью…", 0.05)
        try:
            art = read_article(item["link"])
        except Exception:
            art = {"title": item["title"], "description": item.get("summary", ""), "image": item.get("image"), "text": ""}
        prog("Скриншот источника…", 0.12)
        shot = os.path.join(tmp, "shot.png")
        has_shot = screenshot(item["link"], shot)
        photo = None
        img_url = art.get("image") or item.get("image")
        if img_url and settings.get("news_photo", True):
            try:
                photo = cv2.imdecode(np.frombuffer(_get(img_url), np.uint8), cv2.IMREAD_COLOR)
            except Exception:
                photo = None
        prog("Агент пишет сценарий…", 0.2)
        sc = write_script(item, art, geo, (settings.get("api_key") or "").strip() or None)
        lang = GEOS[geo]["lang"]

        from . import voice as VC
        cfg = VC.voice_cfg(settings, settings.get("_data_dir"), required=settings.get("foot_voice", True))
        vclip, words, vdur = None, [], 0.0
        if cfg:
            prog("Озвучка…", 0.3)
            try:
                vclip, words = VC.say(sc["script"], cfg, lang, speed=1.08)
            except Exception as e:
                raise RuntimeError(f"ElevenLabs не озвучил новость: {e}")
            vdur = words[-1]["end"] if words else len(vclip) / VC.SR
        if vclip is None:
            vdur = max(16.0, min(32.0, len(sc["script"].split()) / 2.7))
            words = _est_words(sc["script"], vdur)
        lead = 0.15
        end_len = 3.2
        total = lead + vdur + 1.2
        total = max(total, 12.0)

        # ---------- картинки ----------
        W, H = 1080, 1920
        shot_img = cv2.imread(shot) if has_shot else None
        base = shot_img if shot_img is not None else photo
        if base is None:
            base = np.full((1200, 1080, 3), (60, 40, 30), np.uint8)
        theme = rng.choice(zalip.THEMES)
        bgb = _fit(base, W, H)
        bgb = cv2.GaussianBlur(bgb[::4, ::4], (0, 0), 7)
        bgb = cv2.resize(bgb, (W, H))
        bgb = cv2.addWeighted((bgb.astype(np.float32) * 0.5).astype(np.uint8), 0.75, np.full_like(bgb, theme["bg1"]), 0.25, 0)
        bgb = zalip.vignette(bgb)
        bg_dark = (bgb.astype(np.float32) * 0.72).astype(np.uint8)

        cw = 960
        cards = {}
        if shot_img is not None:
            top = shot_img[: int(shot_img.shape[1] * 1.0)]
            s_ = cw / top.shape[1]
            top = cv2.resize(top, (cw, int(top.shape[0] * s_)), interpolation=cv2.INTER_AREA)[:860]
            cards["shot"] = top
            # второй ракурс: крупно верхняя часть страницы (заголовок)
            hh = max(200, int(top.shape[0] * 0.55))
            crop = top[:hh, 40:cw - 40]
            cards["shot2"] = cv2.resize(crop, (cw, int(crop.shape[0] * cw / crop.shape[1])), interpolation=cv2.INTER_CUBIC)[:760]
        if photo is not None:
            cards["photo"] = _fit(photo, cw, int(cw * 0.75))
        masks = {k: _round_card(v) for k, v in cards.items()}

        # ---------- сценарий кадров (биты) ----------
        hook_end = lead + min(3.0, max(2.0, next((w["end"] for i, w in enumerate(words) if i >= min(9, len(words) - 1)), 2.4)))
        t_end_card = total - end_len
        beats = []
        num = (sc.get("number") or {}).get("value") or ""
        q = (sc.get("quote") or "").strip()
        order = ["shot"] if "shot" in cards else (["photo"] if "photo" in cards else [])
        if num:
            order.append("number")
        if "photo" in cards and "photo" not in order:
            order.append("photo")
        if q:
            order.append("quote")
        if "shot2" in cards:
            order.append("shot2")
        if sc.get("facts"):
            order.append("facts")
        if not order:
            order = ["facts"]
        span = t_end_card - hook_end
        n_beats = max(len(order), int(span / 3.2))
        vis = [k for k in ("shot", "photo", "shot2") if k in cards] or ["facts"]
        seq = order + [vis[i % len(vis)] for i in range(max(0, n_beats - len(order)))]
        for i in range(1, len(seq)):  # не два одинаковых подряд
            if seq[i] == seq[i - 1] and len(vis) > 1:
                seq[i] = vis[(vis.index(seq[i]) + 1) % len(vis)] if seq[i] in vis else seq[i]
        # не ставим подряд одинаковые и не повторяем цифру/цитату чаще одного раза за цикл
        dur = span / len(seq)
        t = hook_end
        for k in seq:
            beats.append((t, t + dur, k))
            t += dur

        # ---------- текст (ASS) ----------
        ts, es = zalip._ts, zalip._esc
        L = ["[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n",
             "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
             "Style: Tag,Montserrat Black,54,&H00FFFFFF,&H00FFFFFF,&H001E1ED8,&H001E1ED8,0,0,0,0,100,100,3,0,3,18,0,5,10,10,10,1",
             "Style: HookBig,Montserrat Black,112,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,8,5,5,60,60,10,1",
             "Style: Pill,Montserrat ExtraBold,32,&H00FFFFFF,&H00FFFFFF,&H00141414,&H00141414,0,0,0,0,100,100,1,0,3,12,0,8,60,60,60,1",
             "Style: Num,Montserrat Black,170,&H0000D7FF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,9,6,5,40,40,10,1",
             "Style: Lab,Montserrat ExtraBold,52,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,3,5,80,80,10,1",
             "Style: Quote,Montserrat Black,72,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,5,3,5,90,90,10,1",
             "Style: QMark,Montserrat Black,260,&H0000D7FF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,10,10,10,1",
             "Style: Fact,Montserrat ExtraBold,52,&H00101010,&H00FFFFFF,&H0000D7FF,&H0000D7FF,0,0,0,0,100,100,0,0,3,20,0,5,90,90,10,1",
             "Style: Cap,Montserrat Black,72,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,8,4,2,60,60,300,1",
             "Style: Ask,Montserrat Black,92,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,8,5,5,70,70,10,1",
             "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

        def ev(a_, b_, st, txt, layer=0):
            L.append(f"Dialogue: {layer},{ts(a_)},{ts(b_)},{st},,0,0,0,,{txt}")

        pop = "\\t(0,140,\\fscx118\\fscy118)\\t(140,320,\\fscx100\\fscy100)"
        # хук
        ev(0, hook_end, "Tag", f"{{\\pos(540,640){pop}}}{es(sc['tag'])}", 3)
        hs = 118 if len(sc["hook"]) <= 18 else 100 if len(sc["hook"]) <= 30 else 84
        ev(0.05, hook_end, "HookBig", f"{{\\pos(540,930)\\fs{hs}{pop}}}{es(sc['hook'])}", 3)
        # постоянная плашка источника
        src_w = {"pl": "Źródło", "ru": "Источник", "en": "Source"}.get(lang, "Fonte")
        ev(hook_end, total, "Pill", f"{{\\pos(540,250)\\fad(150,0)}}{es(sc['tag'])} · {src_w}: {es(item['source'])}", 2)
        fi = 0
        facts = sc.get("facts") or []
        for a_, b_, k in beats:
            if k == "number":
                val = num
                m = re.search(r"\d[\d.,]*", val)
                if m and len(m.group(0)) <= 6:
                    raw = m.group(0)
                    try:
                        target = float(raw.replace(".", "").replace(",", "."))
                    except ValueError:
                        target = None
                    if target:
                        steps = 10
                        for i in range(steps):
                            v = target * (i + 1) / steps
                            shown = (f"{v:.0f}" if target >= 10 or float(target).is_integer() else f"{v:.1f}").replace(".", ",")
                            ev(a_ + i * 0.05, a_ + (i + 1) * 0.05, "Num", f"{{\\pos(540,820)}}{es(val.replace(raw, shown))}", 3)
                        ev(a_ + steps * 0.05, b_, "Num", f"{{\\pos(540,820)\\t(0,120,\\fscx112\\fscy112)\\t(120,300,\\fscx100\\fscy100)}}{es(val)}", 3)
                    else:
                        ev(a_, b_, "Num", f"{{\\pos(540,820){pop}}}{es(val)}", 3)
                else:
                    ev(a_, b_, "Num", f"{{\\pos(540,820){pop}}}{es(val)}", 3)
                lab = (sc.get("number") or {}).get("label") or ""
                if lab:
                    ev(a_ + 0.3, b_, "Lab", f"{{\\pos(540,1000)\\fad(150,0)}}{es(lab.upper())}", 3)
            elif k == "quote":
                ev(a_, b_, "QMark", f"{{\\pos(200,560)\\fad(120,0)}}“", 3)
                ev(a_ + 0.1, b_, "Quote", f"{{\\pos(540,820)\\fad(150,0)}}{es(q)}", 3)
                if sc.get("quote_by"):
                    ev(a_ + 0.4, b_, "Lab", f"{{\\pos(540,1110)\\fad(150,0)}}— {es(sc['quote_by'])}", 3)
            elif k == "facts" and facts:
                n_ = max(1, min(3, len(facts)))
                per = (b_ - a_) / n_
                for j in range(n_):
                    f_ = facts[(fi + j) % len(facts)]
                    ev(a_ + j * per, a_ + (j + 1) * per - 0.05, "Fact",
                       f"{{\\move(760,{700 + j * 150},540,{700 + j * 150},0,200)\\fad(80,0)}}{es(f_)}", 3)
                fi += n_
        for a_, b_, txt in _karaoke(words, lead):
            if b_ > t_end_card + 0.2:
                b_ = max(a_ + 0.05, b_)
            ev(a_, b_, "Cap", txt, 1)
        question = (sc.get("question") or {"pl": "Co o tym myślisz?"}.get(lang, "O que você acha?")).upper()
        ev(t_end_card, total, "Ask", f"{{\\pos(540,820){pop}}}{es(question)}", 4)
        cta = {"pt": "COMENTA AÍ E SEGUE PRA MAIS", "pl": "SKOMENTUJ I OBSERWUJ"}.get(lang, "")
        ev(t_end_card + 0.4, total, "Tag", f"{{\\pos(540,1080)\\fad(150,0)}}{es(cta)}", 4)
        zalip.copy_fonts(tmp)
        with open(os.path.join(tmp, "over.ass"), "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")

        # ---------- звук: голос + музыка + вуш на каждой смене кадра ----------
        SR = zalip.SR
        bed = zalip.synth_audio([], total, rng, [], total + 10, True) * 0.16
        mix = np.zeros(int((total + 1) * SR), np.float32)
        mix[:min(len(mix), len(bed))] += bed[:len(mix)]

        def put(t0, sig, g=1.0):
            i = int(t0 * SR)
            j = min(len(mix), i + len(sig))
            if i < j:
                mix[i:j] += sig[: j - i] * g

        put(0.0, _sfx_boom(SR), 0.9)
        for i_, (a_, b_, k) in enumerate(beats):
            put(max(0, a_ - 0.12), _sfx_whoosh(SR, seed=i_), 0.55)
            if k == "number":
                put(a_ + 0.55, _sfx_boom(SR, 0.6), 0.5)
        put(t_end_card - 0.12, _sfx_whoosh(SR, seed=99), 0.6)
        if vclip is not None:
            put(lead, vclip, 1.0)
        mix = mix[: int(total * SR)]
        mix = mix / (np.max(np.abs(mix)) or 1) * 0.92
        zalip.write_wav(os.path.join(tmp, "a.wav"), mix)

        # ---------- кадры ----------
        prog("Монтаж…", 0.4)
        fps = 30
        p = zalip._ffmpeg_writer(out_path, tmp, fps, "a.wav", W, H, settings.get("quality", "std"))
        n = int(total * fps)
        try:
            for i in range(n):
                t = i / fps
                if t < hook_end:
                    # экран-хук: размытая страница с резким «наездом» камеры
                    z = 1.18 - 0.18 * min(1.0, t / 0.35)
                    img = _ken(bg_dark, z)
                    ov = img.copy()
                    cv2.rectangle(ov, (0, 560), (W, 1180), (0, 0, 0), -1)
                    img = cv2.addWeighted(ov, 0.35, img, 0.65, 0)
                elif t >= t_end_card:
                    lt = t - t_end_card
                    img = _ken(bg_dark, 1.0 + 0.03 * lt)
                else:
                    seg = next(bt for bt in beats if bt[0] <= t < bt[1] + 1e-6) if beats else (hook_end, t_end_card, "facts")
                    a_, b_, k = seg
                    lt = (t - a_) / max(0.01, b_ - a_)
                    if k in cards:
                        img = bgb.copy()
                        card = _ken(cards[k], 1.0 + 0.07 * lt)
                        x = (W - card.shape[1]) // 2
                        y = 360 + max(0, (900 - card.shape[0]) // 2) - 40
                        _shadowed(img, card, x, y, masks[k])
                    else:
                        img = _ken(bg_dark, 1.0 + 0.04 * lt)
                    if t - a_ < 0.1:  # вспышка на смене кадра
                        a2 = 1 - (t - a_) / 0.1
                        cv2.add(img, (int(70 * a2),) * 3 + (0,), img)
                cv2.rectangle(img, (0, 0), (int(W * t / total), 10), theme["glow"], -1)
                p.stdin.write(img.tobytes())
                if i % 30 == 0:
                    prog(f"Рендер новости: {int(100 * i / n)}%", 0.4 + 0.58 * i / n)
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
        return {"file": out_path, "title": sc.get("title"), "description": sc.get("description"), "hashtags": sc.get("hashtags"),
                "hook": sc.get("hook"), "tag": sc.get("tag"), "script": sc.get("script"), "facts": facts,
                "number": num, "quote": q, "question": sc.get("question"), "source": item["source"],
                "link": item["link"], "screenshot": bool(has_shot), "voice": vclip is not None, "script_by": sc.get("by"),
                "duration": round(total, 1)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
