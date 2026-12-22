"""Хэштеги для подписей роликов.

С 2025 года TikTok и Instagram пропускают максимум 5 хэштегов на пост (лишние обрезаются или режут охват),
а YouTube игнорирует ВСЕ хэштеги, если их больше 15. Поэтому у каждой подписи два набора:
  hashtags     — 5 штук: 2 точных под новость/бой (организация, бойцы, клуб, игрок, турнир) + 3 «своих» для гео,
                 которые уже показали себя (например #sportywalki #walka #fyp для Польши);
  hashtags_yt  — до 15 для YouTube Shorts: все точные под тему + свои + пара широких.
"""
import re
import unicodedata

# «свои» теги гео — всегда в пятёрке; первые два «запасных точных» — если ИИ не дал своих
CORE = {
    ("fights", "pl"): {"core": ["sportywalki", "walka", "fyp"], "spare": ["ksw", "ufc"], "broad": ["mma", "polskiemma", "shorts"]},
    ("fights", "pt"): {"core": ["lutas", "mmabrasil", "fyp"], "spare": ["ufc", "mma"], "broad": ["mma", "ufcbrasil", "shorts"]},
    ("football", "pt"): {"core": ["futebol", "futebolbrasileiro", "fyp"], "spare": ["brasileirao", "noticiasdofutebol"],
                         "broad": ["noticiasdofutebol", "brasileirao", "shorts"]},
    ("football", "en"): {"core": ["football", "premierleague", "fyp"], "spare": ["footballnews", "pl"],
                         "broad": ["footballnews", "transfernews", "shorts"]},
    ("football", "ru"): {"core": ["футбол", "прогноз", "fyp"], "spare": ["футбольныеновости", "спорт"], "broad": ["shorts"]},
}
_JUNK = {"fyp", "foryou", "foryoupage", "fy", "viral", "trending", "shorts", "short", "reels", "tiktok", "xyzbca", "news",
         "noticias", "wiadomosci", "newsy"}


def norm(h):
    h = str(h or "").strip().lstrip("#").lower()
    h = re.sub(r"[\s\-_.]+", "", h)
    h = re.sub(r"[^\w]", "", h)
    return h[:40]


def ascii_(h):
    return unicodedata.normalize("NFKD", h).encode("ascii", "ignore").decode()


def build(tags, sport="football", lang="pt"):
    """tags — сырые хэштеги (от ИИ или шаблона, по порядку важности). → (пятёрка, набор для YouTube)."""
    cfg = CORE.get((sport, lang)) or CORE.get((sport, "pt")) or CORE[("football", "pt")]
    core = cfg["core"]
    seen, spec = set(core), []
    for t in tags or []:
        n = norm(t)
        if len(n) < 2 or n in seen or n in _JUNK:
            continue
        seen.add(n)
        spec.append(n)
    five = (spec + [s for s in cfg["spare"] if s not in spec])[:2] + core
    five = list(dict.fromkeys(five))[:5]
    yt = list(dict.fromkeys(spec[:10] + five + cfg["broad"]))[:15]
    return five, yt


def apply(cap, sport="football", lang="pt"):
    """Дописывает в подпись (dict с hashtags) пятёрку и набор для YouTube. Возвращает тот же dict."""
    if isinstance(cap, dict):
        five, yt = build(cap.get("hashtags") or [], sport, lang)
        cap["hashtags"], cap["hashtags_yt"] = five, yt
    return cap


TAGS_RULE = {
    "pt": "10 a 12 hashtags sem #, em ordem de importância: primeiro os MAIS ESPECÍFICOS da notícia (evento/torneio, clube, "
          "jogador/lutador, organização), depois os do tema; nada de genéricos tipo fyp/viral",
    "pl": "10-12 hashtagów bez #, od najważniejszych: najpierw NAJBARDZIEJ KONKRETNE dla tego newsa (gala np. ksw105, organizacja, "
          "nazwiska zawodników łącznie np. szpilka, typ walki), potem tematyczne; bez ogólnych typu fyp/viral",
    "en": "10-12 hashtags without #, most important first: the MOST SPECIFIC to this news first (event/competition, club, player or "
          "fighter, organisation), then topic tags; no generic ones like fyp/viral",
}
