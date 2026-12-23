"""Новости о ставках в Бразилии: сбор с сайтов, отсев лишнего, оценка важности редактором-ИИ."""
import datetime as dt
import email.utils
import hashlib
import html
import json
import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

UTC = dt.timezone.utc
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140 Safari/537.36"}
# (название, адрес, вес): государственные и отраслевые — выше
FEEDS = [
    ("Agência Brasil", "https://agenciabrasil.ebc.com.br/rss/ultimasnoticias/feed.xml", 3), ("Agência Brasil", "https://agenciabrasil.ebc.com.br/rss/justica/feed.xml", 3),
    ("Agência Brasil", "https://agenciabrasil.ebc.com.br/rss/economia/feed.xml", 3), ("Agência Brasil", "https://agenciabrasil.ebc.com.br/rss/politica/feed.xml", 3),
    ("Agência Gov", "https://agenciagov.ebc.com.br/rss.xml", 3), ("Câmara dos Deputados", "https://www.camara.leg.br/noticias/rss/ultimas-noticias", 3),
    ("Agência Senado", "https://www12.senado.leg.br/noticias/RSS", 3),
    ("BNLData", "https://bnldata.com.br/feed/", 2), ("iGaming Brazil", "https://igamingbrazil.com/feed/", 2), ("Yogonet Brasil", "https://www.yogonet.com/brasil/rss.xml", 2),
    ("SBC Notícias Brasil", "https://sbcnoticias.com/br/feed/", 2),
    ("Poder360", "https://www.poder360.com.br/feed/", 1), ("Conjur", "https://www.conjur.com.br/feed/", 1), ("G1", "https://g1.globo.com/rss/g1/economia/", 1),
    ("G1", "https://g1.globo.com/rss/g1/politica/", 1), ("Metrópoles", "https://www.metropoles.com/feed", 1), ("CNN Brasil", "https://www.cnnbrasil.com.br/feed/", 1),
]
# только чтобы понять, о чём пишут многие: тексты по этим ссылкам не читаем
RADAR = "https://news.google.com/rss/search?q=bets+when:2d&hl=pt-BR&gl=BR&ceid=BR:pt-419"
TOPIC = re.compile(r"\bbets?\b|\bbetting\b|quota fixa|cassinos?\b|tigrinho|jogos? de azar|jogos? on-?line|casas? de apostas?|sites? de apostas?|apostas? (?:esportivas?|on-?line|ilega\w+)|"
                   r"(?:proibi\w+|publicidade|propaganda|mercado|setor|vício|plataformas?|lei|regula\w+)[^.]{0,40}\bapostas\b", re.I)
SKIP = re.compile(r"palpite|onde assistir|escalaç|mega-?sena|loteca|lotof[áa]cil|quina\b|mega da virada|timemania|dupla sena|resultado d[aeo]|código promocional|bônus de|melhores (?:casas|sites|bets)|"
                  r"lista completa|cadastro na|odds", re.I)


def _plain(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _get(e, *names):
    for c in e:
        if c.tag.split("}")[-1] in names and (c.text or c.get("href")):
            return (c.text or c.get("href")).strip()
    return ""


def _when(s):
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    return (d if d.tzinfo else d.replace(tzinfo=UTC)).astimezone(UTC)


def _feed(src):
    name, url, weight = src
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        root = ET.fromstring(r.read())
    out = []
    for e in root.iter():
        if e.tag.split("}")[-1] not in ("item", "entry"):
            continue
        t, link, d = _plain(_get(e, "title")), _get(e, "link"), _plain(_get(e, "description", "summary"))[:500]
        w = _when(_get(e, "pubDate", "date", "published", "updated"))
        if t and link and w:
            body = [_plain(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", _get(e, "encoded"), re.S | re.I)]
            body = "\n".join(p for p in body if len(p) > 50)[:7000]     # полный текст, если сайт сам отдаёт его в ленте
            out.append({"body": body if len(body) > 700 else "", "id": hashlib.md5(link.encode()).hexdigest()[:12], "title": t, "link": link, "summary": d, "source": name, "weight": weight, "when": w.isoformat()})
    return out


STOPW = set("para com sem que uma por dos das nos nas aos mais apos sobre entre como ser sao tem foi pela pelo bets apostas brasil diz".split())


def toks(t):
    t = unicodedata.normalize("NFD", t.lower()).encode("ascii", "ignore").decode()
    return {w[:6] for w in re.findall(r"[a-z0-9]{3,}", t) if w not in STOPW}


def alike(a, b):
    a, b = toks(a), toks(b)
    return len(a & b) / max(1, min(len(a), len(b))) >= .5 and len(a & b) >= 3


def age_h(n):
    return (dt.datetime.now(UTC) - dt.datetime.fromisoformat(n["when"])).total_seconds() / 3600


def collect(log=print, days=7):
    """Свежие новости по теме. Одна история с разных сайтов — одна запись, copies = сколько сайтов о ней пишут."""
    def safe(s):
        try:
            return _feed(s)
        except Exception as e:
            log(f"Источник {s[0]} не ответил: {str(e)[:80]}")
            return []
    with ThreadPoolExecutor(8) as p:
        got = [x for r in p.map(safe, FEEDS) for x in r]
        radar = [x["title"] for x in safe(("Google News", RADAR, 0))]
    out = []
    for n in sorted(got, key=lambda n: (-n["weight"], n["when"])):
        if not 0 <= age_h(n) + 1 <= days * 24 or SKIP.search(n["title"]) or not TOPIC.search(n["title"] + ". " + n["summary"]):
            continue
        same = next((o for o in out if o["id"] == n["id"] or alike(o["title"], n["title"])), None)
        if same:
            if n["source"] not in same["sources"]:
                same["sources"].append(n["source"])
                same["alt"].append({k: n[k] for k in ("link", "source", "body")})
        else:
            out.append(dict(n, sources=[n["source"]], alt=[]))
    for o in out:
        o["copies"] = len(o["sources"]) + sum(alike(o["title"], t) for t in radar)
    return sorted(out, key=lambda n: n["when"], reverse=True)


EDITOR = """Você é editor de um canal brasileiro de notícias sobre a proibição e a regulação das apostas (bets). Hoje: {now} (Brasília).
Avalie cada notícia para um Short informativo. Critérios de imp (0–10):
10 = muda a situação no país agora (Congresso vota ou deixa caducar a MP 1.394, decisão do STF, nova lei ou MP, volta ou fim da proibição);
8–9 = ato oficial forte e novo (grande operação, bloqueio, multa ou ação judicial relevante, decisão de ministério); 5–7 = notícia útil do setor; 0–4 = fora do Brasil, esporte, loteria, empresa, opinião, publicidade.
kind: oficial (ato ou dado oficial), declaracao (alguém disse/defendeu/propôs), rumor (fonte não confirmada).
template: lista de 1 a 3 formatos que servem, o melhor primeiro: "mapa" se aconteceu em estado(s) citado(s) e há número; "linha" se o texto dá pelo menos três datas ou etapas; "antes" se uma regra ou situação mudou (como era, como ficou);
"cifra" se o centro é uma DATA ou PRAZO com dois desfechos possíveis; "urgente" serve para quase tudo.
ru: manchete em RUSSO, até 90 letras, fiel ao fato. key: a melhor palavra-chave desta lista: {keys}.
pessoa: true se a notícia acusa, investiga, denuncia, processa, prende ou liga a crime ou escândalo uma pessoa conhecida ou identificável (político, influenciador, artista, atleta, empresário, advogado, autoridade), mesmo sem o nome no título; false se trata só de empresas, sites, grupos sem nomes, órgãos ou leis. Na dúvida, true.
same: índice de outra notícia da lista que conta a mesma história, ou null.
Já publicados (não repetir a mesma história): {done}

Notícias:
{items}

Responda só com JSON: [{{"i": 0, "imp": 0, "kind": "", "template": [], "ru": "", "key": "", "pessoa": false, "same": null}}]"""


def _fits(v):
    L = [t for t in (v if isinstance(v, list) else [v]) if t in ("mapa", "linha", "antes", "cifra", "urgente")]
    return L[:3] or ["urgente"]


def objects(text):
    """Объекты из ответа ИИ. Если ответ оборвался на середине, целые объекты не пропадают."""
    out = []
    for m in re.finditer(r"\{[^{}]*\}", text or ""):
        try:
            out.append(json.loads(m.group(0), strict=False))
        except ValueError:
            continue
    return out


def judge(items, done, api_key, model, keys, log=print, step=12):
    """Дописывает к новостям оценку редактора, порциями. Неоценённая новость подождёт следующей проверки. Возвращает, сколько оценено."""
    import anthropic
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).strftime("%d/%m/%Y %H:%M")
    cl, got = anthropic.Anthropic(api_key=api_key), 0
    for k in range(0, len(items), step):
        part = items[k:k + step]
        txt = "\n".join(f"{i}. [{n['source']}, há {age_h(n):.0f} h, {n['copies']} sites] {n['title']} — {n['summary'][:260]}" for i, n in enumerate(part))
        seen = done + [n["ru"] for n in items[:k] if n.get("imp", 0) >= 5]       # чтобы повтор из прошлой порции тоже был заметен
        r = cl.messages.create(model=model, max_tokens=8000, messages=[{"role": "user", "content": EDITOR.format(
            now=now, keys=keys, done=" | ".join(seen[:40]) or "—", items=txt)}])
        L = objects("".join(b.text for b in r.content if getattr(b, "type", "") == "text"))
        if not L:
            raise RuntimeError(f"ИИ прислал пустой ответ ({getattr(r, 'stop_reason', '')})")
        for x in L:
            try:
                n = part[int(x["i"])]
                n.update(imp=max(0, min(10, int(x["imp"]))), kind=x.get("kind") if x.get("kind") in ("oficial", "declaracao", "rumor") else "declaracao",
                         template=_fits(x.get("template")), ru=str(x.get("ru") or n["title"])[:140], key=re.sub(r"\s*\(.*?\)", "", str(x.get("key") or "")))
                n["person"] = x.get("pessoa") is not False      # нет ясного ответа — считаем, что обвинение есть, и пропускаем
                got += 1
                if x.get("same") not in (None, "", x["i"]) and int(x["same"]) < int(x["i"]):
                    n["imp"] = 0
            except (KeyError, IndexError, TypeError, ValueError):
                continue
    return got
