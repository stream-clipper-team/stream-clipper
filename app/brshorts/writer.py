"""Сценарий: ИИ пишет реплики и надписи под конкретный шаблон, программа проверяет результат."""
import datetime as dt
import html
import json
import re
import urllib.request

from .poker import NM, PL, ST
from . import more
from .keys import has
from .specs import TEMPLATES

PROMPT = """Você escreve o roteiro de um YouTube Short em português do Brasil para o canal «{channel}». Hoje: {today}.
Tema: {topic}
Palavras-chave (a principal é a primeira; use-a na primeira frase se soar natural e no título): {keys}

Formato visual «{tpl}». O narrador lê exatamente {n} linhas, nesta ordem:
{roles}

Campos na tela (slots): {slots}

{facts}

Regras:
- no total {wmin}–{wmax} palavras faladas (20–25 segundos), frases curtas, linguagem falada, sem emojis e sem reticências vazias;
- os textos da tela são bem mais curtos que a fala; as palavras dos slots devem aparecer na linha correspondente sempre que possível;
- não prometa ganhos, não diga onde apostar, não ensine a burlar bloqueios ou leis, não cite marcas de casas de apostas nem acuse pessoas pelo nome;
- cover: 2–3 linhas curtas, SEM números e SEM valores; question: até 24 letras; pin: até 34 letras, só o que um comentário fixado pode mesmo trazer;
- ISCA HONESTA: o title, a linha 0 e o texto da tela da linha 0 precisam dar vontade de ficar: uma pergunta incômoda, um erro que quase todos cometem, um aviso direto («pare», «confira antes») ou uma conta surpreendente. Abra a curiosidade sem entregar a resposta, e RESPONDA de verdade até o fim do vídeo;
- linha 0: até 14 palavras, sem saudação nem apresentação do tema; na tela, a mesma ideia em poucas palavras, do tamanho dos textos do exemplo;
- a isca nunca promete ganho, não exagera, não inventa urgência («URGENTE», «chocante», «bomba») e, em notícia, só usa o que está no material: boato continua boato, declaração continua declaração;
- title: até 70 letras, com a palavra-chave de preferência no começo. Bons: «Site de apostas pediu outro Pix? Pare agora», «Cassino: a conta que ninguém te mostra», «Roleta: 5 vermelhos seguidos. E agora?». Ruins, porque só dão nome ao tema: «Site de apostas: sinais de golpe», «Cassino: mito ou verdade». {title}
- description 2–3 frases, com a linha «Conteúdo informativo. Proibido para menores de 18 anos.»; hashtags 3–5; tags separadas por vírgula; pinned: texto pronto do comentário fixado, sem links;
- cover_image: em inglês, 1–2 frases: a cena da capa do vídeo (um assunto claro, sem texto, sem números, sem marcas, sem pessoas reais);
- footage: 4 buscas em inglês (2–3 palavras) por filmagem REAL de banco de vídeos, cada uma mostra uma coisa DIFERENTE e segue a ordem da fala: coisas concretas que se veem e ligam direto ao assunto (ex.: slot machine casino, brazilian congress, man smartphone night); nada abstrato, nada de desenho;
- bg_image: em inglês, 1–2 frases: o lugar ou objeto real do fundo do vídeo, no Brasil quando fizer sentido, sem texto e sem rostos reconhecíveis; diferente da capa.
{avoid}
Exemplo do MESMO formato (copie a estrutura, não o conteúdo):
{example}

Responda só com JSON: {{"lines": [...], "slots": {{...}}, "question": "", "pin": "", "cover": "", "title": "", "description": "", "hashtags": "", "tags": "", "pinned": "", "cover_image": "", "bg_image": "", "footage": ["", "", "", ""]}}"""


JUNK = re.compile(r"navegador|cookies?\b|assine|newsletter|WhatsApp|Compartilhe|todos os direitos|política de privacidade|Leia também|clique aqui", re.I)


def fetch_article(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140 Safari/537.36"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read(3_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")
    raw = re.sub(r"<(script|style|noscript|nav|footer|aside)\b.*?</\1>", " ", raw, flags=re.S | re.I)
    cl = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()
    title = re.search(r"<h1[^>]*>(.*?)</h1>", raw, re.S | re.I) or re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
    ps = [cl(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", raw, re.S | re.I)]
    dates = re.findall(r"\b\d{1,2}/\d{1,2}/20\d\d\b", cl(raw))[:2]
    text = "\n".join([cl(title.group(1)) if title else "", " ".join(dates)] + [p for p in ps if len(p) > 50 and not JUNK.search(p)])
    if len(text) < 300:
        raise RuntimeError("Не удалось прочитать текст новости по ссылке — вставь сам текст")
    return text[:9000]


def material(src):
    src = (src or "").strip()
    if re.fullmatch(r"https?://\S+", src):
        return f"Fonte: {src}\n" + fetch_article(src)
    return src[:9000]


def _same_shape(a, ex, path="slots"):
    """В ответе должны быть все поля примера и того же вида."""
    if isinstance(ex, dict):
        if not isinstance(a, dict):
            return f"{path}: нужен объект"
        for k, v in ex.items():
            if k in ("strip_breaks", "strip_at", "building_at", "no_at", "at", "stamp_at", "block_at", "sign_word", "sign", "groups_sign", "states"):
                continue
            if k not in a:
                return f"{path}.{k}: нет поля"
            e = None if (path.startswith("slots.signs") or k == "cells") else _same_shape(a[k], v, f"{path}.{k}")
            if e:
                return e
    elif isinstance(ex, list):
        if not isinstance(a, list) or not a:
            return f"{path}: нужен список"
        for i, x in enumerate(a):
            e = _same_shape(x, ex[min(i, len(ex) - 1)], f"{path}[{i}]")
            if e:
                return e
    elif isinstance(ex, str) and not isinstance(a, (str, int, float)):
        return f"{path}: нужен текст"
    return None


def _numbers(s):
    return {re.sub(r"\D", "", x).lstrip("0") for x in re.findall(r"\d[\d.,]*", s)} - {""}


def spoken(lines):
    """Длина текста в словах так, как его произносят: «106» — это «cento e seis», а не одно слово."""
    n = 0
    for x in " ".join(lines).split():
        d = re.sub(r"\D", "", x)
        n += 1 if not d else 1 if len(d) == 1 else 2 if len(d) == 2 else 3 if len(d) == 3 else 5 if len(d) == 4 else 6
        n += ("%" in x) + ("R$" in x)
    return n


def check(tpl, d, source=""):
    """Возвращает текст ошибки или None."""
    t = TEMPLATES[tpl]
    L, s = d.get("lines"), d.get("slots")
    if not isinstance(L, list) or len(L) != len(t["roles"]) or not all(isinstance(x, str) and x.strip() for x in L):
        return f"lines: нужно ровно {len(t['roles'])} непустых строк"
    e = _same_shape(s, t["example"]["slots"])
    if e:
        return e
    for k in ("question", "pin", "cover"):
        if not str(d.get(k) or "").strip():
            return f"{k}: пусто"
    if re.search(r"\d|R\$", d["cover"]):
        return "cover: на превью не должно быть цифр и сумм"
    n = sum(len(x.split()) for x in L)
    if not 38 <= n <= 84:
        return f"текст {n} слов, нужно 50–72"
    if tpl == "cifra":
        if len(s["tiles"]) != 2 or not 2 <= len(s["status"]["items"]) <= 3 or len(s["calendar"]["flips"]) < 3:
            return "slots: tiles — 2, status.items — 2–3, calendar.flips — от 3"
        if not all(isinstance(x, list) and len(x) == 2 for x in s["status"]["items"] + s["calendar"]["flips"]):
            return "status.items и calendar.flips — пары"
        s["status"]["alert"] = min(int(s["status"]["alert"] or 0), len(s["status"]["items"]) - 1)
        s["timeline"]["pct"] = min(1, max(.02, float(s["timeline"]["pct"])))
    if tpl == "cheklist":
        if len(s["signs"]) != 3 or len(s["sheet"]) != 3:
            return "signs и sheet — ровно по 3"
        for x in s["signs"]:
            need = {"modal": "text", "notes": "notes", "form": "fields"}.get(x.get("kind"))
            if not need or not x.get(need) or not x.get("screen"):
                return "signs: kind modal|notes|form со своими полями"
            if need == "notes" and not all(isinstance(q, list) and len(q) == 2 for q in x["notes"]):
                return "signs.notes — пары [título, texto]"
    if tpl == "chat" and len(s["actions"]) != 3:
        return "actions — ровно 3"
    if tpl == "mito":
        if len(s["groups"]) != 2 or len(s["chips"]) != 2 or not 2 <= len(s["parts"]) <= 3:
            return "groups и chips — по 2, parts — 2–3"
        num = lambda v: float(str(v).replace(",", "."))
        try:
            num(s["real"]["from"]), num(s["real"]["to"]), float(s["real"]["bar_to"])
        except ValueError:
            return "real.from/to/bar_to — числа"
        try:
            if abs(sum(map(num, s["parts"])) - num(s["total"])) > .01:
                return "parts не складываются в total"
        except ValueError:
            pass
    if tpl in more.MORE:
        e = more.check(tpl, s, L)
        if e:
            return e
    if tpl == "poker":
        words = [set(re.findall(r"[a-zà-ü]+", x.lower())) for x in L]
        ranks = lambda c: {NM[c[0]], PL[c[0]]}
        for i, cards in ((0, s["hero"][:1]), (1, s["board"][:3]), (2, s["board"][3:4]), (3, s["board"][4:5])):
            for c in cards:
                if not words[i] & ranks(c):
                    return f"linha {i}: falta a carta {NM[c[0]]} de {ST[c[1]]}"
        if not any(words[5] & ranks(c) for c in s["villain"]):
            return "linha 5: diga a carta do adversário"
        said, dealt = set().union(*words), {c[1] for c in s["hero"] + s["villain"] + s["board"]}
        have = set().union(*(ranks(c) for c in s["hero"] + s["villain"] + s["board"]))
        wrong = ({x for r in "TJQKA" for x in (NM[r], PL[r])} & said) - have | {ST[q] for q in "shdc" if q not in dealt} & said
        if wrong:
            return "no texto há cartas que não estão na mão: " + ", ".join(sorted(wrong))
    if source and t["need_source"]:
        extra = _numbers(" ".join(L) + " " + (json.dumps(s["number"], ensure_ascii=False) if tpl == "urgente" else "")) - _numbers(source)
        extra = {x for x in extra if len(x) > 1 and x not in (str(dt.date.today().year),)}
        if extra:
            return "числа, которых нет в источнике: " + ", ".join(sorted(extra))
    return None


PROMISE = re.compile(r"dinheiro f[aá]cil|renda extra|garantid|lucro certo|como ganhar|ganh(?:e|ar) (?:dinheiro|sempre|mais)|infal[ií]vel|sem risco|b[oô]nus gr[aá]tis|melhor(?:es)? (?:site|casa|hor[aá]rio)|100 ?%", re.I)
HYPE = re.compile(r"\burgente\b|chocante|\bbomba\b|exclusivo|inacredit[aá]vel|n[aã]o vai acreditar", re.I)


def bad_title(title, source=""):
    """Кликбейт только честный: без обещаний выигрыша, крика и цифр, которых нет в новости. → что не так или None."""
    t = str(title or "")
    m = PROMISE.search(t) or HYPE.search(t)
    if m:
        return f"title: não use «{m.group(0)}», a isca precisa ser honesta"
    if len(t) > 80:
        return f"title: {len(t)} letras, use até 70"
    extra = {x for x in _numbers(t) - _numbers(source) if len(x) > 1 and x != str(dt.date.today().year)} if source else set()
    return "title: números que não estão no material: " + ", ".join(sorted(extra)) if extra else None


def redo_note(old, note):
    """Просьба к ИИ при пересъёмке: прошлый текст не понравился, вот почему."""
    out = "\n- esta é uma REGRAVAÇÃO: a versão anterior não agradou. Escreva outro texto, com outro gancho, outros exemplos e outra ordem de ideias."
    if old:
        out += f" Versão anterior (não repita): «{' '.join(old)[:900]}»."
    if note:
        out += f" O editor explicou o que não gostou (pode estar em russo): «{note[:400]}». Corrija isso, sem quebrar as outras regras."
    return out


def wish_note(wish):
    """Поле «Что показать в ролике»: влияет только на картинку, в тексты для публикации не попадает."""
    return (f"\n- PEDIDO DO EDITOR sobre o que mostrar na tela (pode estar em russo): «{wish}». Siga em footage, bg_image, cover_image e, quando couber no formato, nos textos curtos da tela (slots). "
            "É uma instrução interna: não copie nem mencione em title, description, hashtags, tags, pinned e não mude por causa dela os fatos da fala.") if wish else ""


def scene(sc, what, note, api_key, model):
    """Новое описание фона или обложки к тому же тексту. what: bg | cover."""
    import anthropic
    old = {k: sc.get(k) for k in (("footage", "bg_image") if what == "bg" else ("cover_image",))}
    ask = ("fundo do vídeo. footage: 4 buscas em inglês (2–3 palavras) por filmagem REAL de banco de vídeos, cada uma de uma coisa diferente, concreta e ligada direto ao assunto, nada de desenho ou brinquedo; bg_image: em inglês, 1–2 frases, lugar ou objeto real, no Brasil quando fizer sentido" if what == "bg"
           else "capa. cover_image: em inglês, 1–2 frases, um assunto claro ligado direto ao tema")
    p = (f"Um YouTube Short brasileiro foi rejeitado pelo editor por causa da imagem de {ask}. Sem texto, sem números, sem marcas, sem pessoas reais.\nTítulo: {sc.get('title') or ''}\nFala: {' '.join(sc['lines'])[:900]}\n"
         f"Versão rejeitada: {json.dumps(old, ensure_ascii=False)}\n" + (f"Comentário do editor (pode estar em russo): «{note[:400]}»\n" if note else "") + "Proponha algo claramente diferente e mais ligado ao assunto. Responda só com JSON com os mesmos campos.")
    r = anthropic.Anthropic(api_key=api_key).messages.create(model=model, max_tokens=3000, messages=[{"role": "user", "content": p}])
    m = re.search(r"\{.*\}", "".join(b.text for b in r.content if getattr(b, "type", "") == "text"), re.S)
    d = json.loads(m.group(0), strict=False) if m else {}
    ok = {k: d[k] for k in old if isinstance(d.get(k), list if k == "footage" else str) and d[k]}
    if not ok:
        raise ValueError("ИИ не предложил новую картинку")
    return ok


def write(tpl, topic, keys, channel, source, api_key, model, slots=None, avoid=(), log=print, words=(50, 68), redo="", title="", wish=""):
    t = TEMPLATES[tpl]
    if t["need_source"] and not source:
        raise RuntimeError(f"Шаблону «{t['name']}» нужна новость: вставь ссылку или текст статьи, чтобы факты были настоящими")
    if not api_key:
        raise RuntimeError("Чтобы ИИ писал текст, нужен ключ Claude (⚙ Настройки программы)")
    import anthropic
    if source:
        facts = f"FATOS: use somente o que está neste material, sem acrescentar números, datas ou nomes. Boato ou declaração não é decisão oficial.\n<<<\n{source}\n>>>"
    elif slots:
        facts = "FATOS da mão (não mude): " + json.dumps(slots["facts"], ensure_ascii=False)
    else:
        facts = "Sem fonte: use apenas conhecimento geral estável e contas que você possa conferir. Não invente estatísticas, casos, datas ou leis."
    fixed = f"O título deste vídeo JÁ está aprovado, copie-o sem mudar: «{title}». A linha 0 abre a mesma curiosidade e o roteiro responde exatamente a ele;" if title else ""
    prompt = PROMPT.format(title=fixed, channel=channel or "—", today=dt.date.today().strftime("%d/%m/%Y"), topic=topic or "escolha a partir do material", keys=keys or "—", tpl=t["name"],
                           n=len(t["roles"]), roles="\n".join(f"{i}. {r}" for i, r in enumerate(t["roles"])), slots=t["slots"], facts=facts, wmin=words[0] + 2, wmax=words[1] - 3,
                           avoid=(("- não repita ganchos e perguntas já usados: " + " | ".join(avoid[:10])) if avoid else "") + redo + wish_note(wish),
                           example=json.dumps(dict(t["example"], slots={}) if slots else t["example"], ensure_ascii=False))
    key = (keys or "").split(",")[0].strip()
    cl, msgs, err = anthropic.Anthropic(api_key=api_key), [{"role": "user", "content": prompt}], None
    for n in range(4):
        r = cl.messages.create(model=model, max_tokens=8000, messages=msgs)
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        m = re.search(r"\{.*\}", text, re.S)
        try:
            d = json.loads(m.group(0), strict=False) if m else None
            if d is not None and slots:
                d["slots"] = slots
            err = check(tpl, d, source) if isinstance(d, dict) else "нет JSON"
            if not err and n < 3:       # длину правим до озвучки, пока это ничего не стоит
                k = spoken(d["lines"])
                if not words[0] <= k <= words[1]:
                    err = f"длина: сейчас {k} слов вслух (числа считаются словами), нужно от {words[0]} до {words[1]}. " + ("Сократи" if k > words[1] else "Добавь смысла") + ", структуру не меняй"
            if title and isinstance(d, dict):
                d["title"] = title
            elif not err:
                err = bad_title(d.get("title"), source)
                if err and n == 3:      # последняя попытка: заголовком станет первая фраза, она проверена вместе с текстом
                    err, d["title"] = None, d["lines"][0].strip().rstrip(".")[:80]
            if not err and n < 3 and key and len(key.split()) < 5:      # главный ключ обязан быть в заголовке, а у постоянных тем и в первой фразе
                if not title and not has(d.get("title"), key):
                    err = f"title: precisa conter a palavra-chave exata «{key}»"
                elif not t["need_source"] and tpl not in ("chat", "poker") and not has(d["lines"][0], key):
                    err = f"linha 0: precisa conter a palavra-chave exata «{key}», de forma natural"
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            err = f"формат: {e}"
        if not err:
            return d
        log(f"Сценарий, попытка {n + 1}: {err}")
        msgs += [{"role": "assistant", "content": text or "…"}, {"role": "user", "content": f"Corrija e devolva o JSON completo de novo. Problema: {err}"}]
    raise RuntimeError("ИИ не смог написать сценарий без ошибок: " + str(err))
