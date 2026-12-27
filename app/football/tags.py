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
    """Дописывает в подпись (dict с hashtags) пятёрку и набор для YouTube, а если для языка включён призыв —
    первой строкой описания призыв перейти в профиль канала и обязательные предупреждения. Возвращает тот же dict."""
    if isinstance(cap, dict):
        five, yt = build(cap.get("hashtags") or [], sport, lang)
        cap["hashtags"], cap["hashtags_yt"] = five, yt
        c = cta_for(lang)
        if c and c["desc"] not in (cap.get("description") or ""):
            cap["description"] = c["desc"] + "\n\n" + (cap.get("description") or "").strip()
            cap["cta"] = True
    return cap


# ---------- Призыв перейти по ссылке (CTA) ----------
# Ссылки в описании и комментариях Shorts YouTube делает НЕкликабельными — кликабельна только ссылка в профиле канала,
# поэтому призыв ведёт «в профиль канала». Реклама ставок разрешена не везде:
#   Польша — только легальные букмекеры с лицензией Минфина, с предупреждением о риске, 18+, названием и номером лицензии;
#   Англия — с пометкой 18+ и ссылкой на помощь (BeGambleAware), без обращения к несовершеннолетним;
#   Бразилия — с 25.09.2026 (MP 1.394/2026) реклама и посредничество в ставках запрещены, призыв не делаем.
CTA = {}            # из настроек: {"PL": {"on": True, "partner": "...", "license": "...", "offer": "..."}, "EN": {...}}
CTA_GEOS = {"pl": "PL", "en": "EN"}
_CTA_T = {
    "pl": {"screen": "LINK W PROFILU KANAŁU", "voice": "Chcesz obstawić? Link do legalnego bukmachera masz w profilu kanału. Tylko dla pełnoletnich.",
           "line": "👉 Link w profilu kanału", "legal": "Reklama. {partner} – legalny bukmacher, zezwolenie Ministra Finansów nr {license}. "
           "Tylko 18+. Hazard może uzależniać – graj odpowiedzialnie.", "small": "18+ • HAZARD UZALEŻNIA • {partner_u}"},
    "en": {"screen": "LINK IN CHANNEL PROFILE", "voice": "Fancy a bet on this? The link is in the channel profile. Eighteen plus only.",
           "line": "👉 Link in the channel profile", "legal": "Ad. {partner}. 18+ only. Please gamble responsibly – BeGambleAware.org",
           "small": "18+ • BEGAMBLEAWARE.ORG • {partner_u}"},
}


# Призыв к активности — везде, где нет призыва к партнёру (в том числе Бразилия): зайти в комментарии и написать свой прогноз.
# Комментарии и вовлечённость поднимают ролик в рекомендациях; ставок и букмекеров тут нет.
_ENGAGE = {
    "pt": {"screen": "VEJA OS COMENTÁRIOS", "sub": "E DEIXE SEU PALPITE", "voice": "Corre pros comentários e deixa o seu palpite!",
           "desc": "💬 Veja os comentários e deixe seu palpite! Quem acertar, a gente fixa lá em cima."},
    "pl": {"screen": "ZAJRZYJ DO KOMENTARZY", "sub": "I NAPISZ SWÓJ TYP", "voice": "Zajrzyj do komentarzy i napisz swój typ!",
           "desc": "💬 Zajrzyj do komentarzy i napisz swój typ! Najlepsze typy przypinamy na górze."},
    "en": {"screen": "CHECK THE COMMENTS", "sub": "AND DROP YOUR PREDICTION", "voice": "Check the comments and drop your prediction!",
           "desc": "💬 Check the comments and drop your prediction! The best ones get pinned."},
    "ru": {"screen": "ЗАГЛЯНИ В КОММЕНТАРИИ", "sub": "И НАПИШИ СВОЙ ПРОГНОЗ", "voice": "Загляни в комментарии и напиши свой прогноз!",
           "desc": "💬 Загляни в комментарии и напиши свой прогноз! Лучшие закрепим."},
}


def cta_for(lang):
    """Призыв для языка ролика: к партнёру (если включён и заполнен для легального гео), иначе — зайти в комментарии."""
    return _partner_cta(lang) or (dict(_ENGAGE[lang], small="", kind="engage") if lang in _ENGAGE else None)


def _partner_cta(lang):
    g = CTA_GEOS.get(lang)
    cfg = (CTA or {}).get(g) if g else None
    if not cfg or cfg.get("on") is False:          # по умолчанию включено — нужен только партнёр (и лицензия для Польши)
        return None
    partner = str(cfg.get("partner") or "").strip()[:40]
    lic = str(cfg.get("license") or "").strip()[:40]
    if not partner or (lang == "pl" and not lic):
        return None
    t = _CTA_T[lang]
    offer = str(cfg.get("offer") or "").strip()[:60]
    fm = {"partner": partner, "license": lic, "partner_u": partner.upper()}
    return {"screen": t["screen"], "sub": offer.upper() if offer else "", "voice": t["voice"],
            "small": t["small"].format(**fm),
            "desc": t["line"] + (f" – {offer}" if offer else "") + ".\n" + t["legal"].format(**fm)}


TAGS_RULE = {
    "pt": "10 a 12 hashtags sem #, em ordem de importância: primeiro os MAIS ESPECÍFICOS da notícia (evento/torneio, clube, "
          "jogador/lutador, organização), depois os do tema; nada de genéricos tipo fyp/viral",
    "pl": "10-12 hashtagów bez #, od najważniejszych: najpierw NAJBARDZIEJ KONKRETNE dla tego newsa (gala np. ksw105, organizacja, "
          "nazwiska zawodników łącznie np. szpilka, typ walki), potem tematyczne; bez ogólnych typu fyp/viral",
    "en": "10-12 hashtags without #, most important first: the MOST SPECIFIC to this news first (event/competition, club, player or "
          "fighter, organisation), then topic tags; no generic ones like fyp/viral",
}
