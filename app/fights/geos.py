"""Страны (гео) для раздела «Бои»: язык роликов, свои звёзды, букмекеры, новостные ленты, организации.

Чтобы добавить страну — новая запись здесь + лента новостей в football/leagues.py (GEOS, sport="fights")
+ тексты роликов на её языке в fights/video.py (T_BY_LANG).
"""
FIGHT_GEOS = {
    "PL": {"name": "Польша", "flag": "🇵🇱", "lang": "pl", "lang_name": "polski", "active": True,
           "country": "Poland", "news_geo": "PL", "wiki": ["KSW", "Oktagon"], "espn": ["ufc", "pfl"],
           "bookies": "STS, Fortuna, Superbet, Betclic", "tz": "Europe/Warsaw", "folder": "Польша",
           "stars": ["chalidow", "khalidov", "pudzianowski", "błachowicz", "blachowicz", "szpilka", "tybura", "oleksiejczuk",
                     "kowalkiewicz", "jędrzejczyk", "jedrzejczyk", "bartosiński", "bartosinski", "parnasse", "materla",
                     "ziółkowski", "gamrot", "kuberski", "wrzosek", "różański", "rozanski", "leśko", "lesko", "jóźwiak",
                     "pudzian", "sokołowski", "adamek", "wach", "usyk", "fury", "joshua", "masternak", "głowacki",
                     "kownacki", "jotko", "narkun", "fame", "prime", "clout"]},
    "BR": {"name": "Бразилия", "flag": "🇧🇷", "lang": "pt", "lang_name": "português do Brasil", "active": True,
           "country": "Brazil", "news_geo": "BRF", "wiki": [], "espn": ["ufc", "pfl"],
           "bookies": "Betano, Superbet, bet365, KTO", "tz": "America/Sao_Paulo", "folder": "Бразилия",
           "stars": ["pereira", "poatan", "oliveira", "do bronx", "pantoja", "borrachinha", "costa", "shevchenko",
                     "nunes", "bueno silva", "deiveson", "figueiredo", "moicano", "dos anjos", "gamrot", "almeida",
                     "tavares", "brunno", "ferreira", "zé", "jose aldo", "aldo", "gilbert burns", "durinho", "mackenzie",
                     "dern", "amanda", "lemos", "ribas", "jailton", "malhadinho", "pitbull", "popó", "acelino",
                     "bambam", "whindersson"]},
}

DEFAULT = "PL"

WEIGHT = {
    "pl": {"heavyweight": "waga ciężka", "light heavyweight": "waga półciężka", "middleweight": "waga średnia",
           "welterweight": "waga półśrednia", "lightweight": "waga lekka", "featherweight": "waga piórkowa",
           "bantamweight": "waga kogucia", "flyweight": "waga musza", "strawweight": "waga słomkowa",
           "catchweight": "umówiony limit", "_women": " kobiet"},
    "pt": {"heavyweight": "peso-pesado", "light heavyweight": "peso meio-pesado", "middleweight": "peso-médio",
           "welterweight": "peso meio-médio", "lightweight": "peso-leve", "featherweight": "peso-pena",
           "bantamweight": "peso-galo", "flyweight": "peso-mosca", "strawweight": "peso-palha",
           "catchweight": "peso combinado", "_women": " feminino"},
}

COUNTRY = {
    "pl": {"Poland": "Polska", "USA": "USA", "United States": "USA", "Brazil": "Brazylia", "Russia": "Rosja",
           "Mexico": "Meksyk", "England": "Anglia", "United Kingdom": "Wielka Brytania", "Ireland": "Irlandia",
           "France": "Francja", "Germany": "Niemcy", "Australia": "Australia", "New Zealand": "Nowa Zelandia",
           "Canada": "Kanada", "China": "Chiny", "Japan": "Japonia", "Georgia": "Gruzja", "Dagestan": "Dagestan",
           "Kazakhstan": "Kazachstan", "Ukraine": "Ukraina", "Czech Republic": "Czechy", "Czechia": "Czechy",
           "Sweden": "Szwecja", "Netherlands": "Holandia", "Spain": "Hiszpania", "Italy": "Włochy",
           "Nigeria": "Nigeria", "Cameroon": "Kamerun", "South Africa": "RPA", "Argentina": "Argentyna",
           "Chile": "Chile", "Peru": "Peru", "Venezuela": "Wenezuela", "Colombia": "Kolumbia", "Armenia": "Armenia",
           "Azerbaijan": "Azerbejdżan", "Uzbekistan": "Uzbekistan", "Kyrgyzstan": "Kirgistan", "Tajikistan": "Tadżykistan",
           "South Korea": "Korea Płd.", "Scotland": "Szkocja", "Wales": "Walia", "Belgium": "Belgia", "Austria": "Austria",
           "Switzerland": "Szwajcaria", "Lithuania": "Litwa", "Latvia": "Łotwa", "Belarus": "Białoruś", "Moldova": "Mołdawia",
           "Romania": "Rumunia", "Bulgaria": "Bułgaria", "Serbia": "Serbia", "Croatia": "Chorwacja",
           "Bosnia and Herzegovina": "Bośnia", "Turkey": "Turcja", "Iran": "Iran", "Iraq": "Irak", "Morocco": "Maroko",
           "Tunisia": "Tunezja", "Egypt": "Egipt"},
    "pt": {"Poland": "Polônia", "USA": "EUA", "United States": "EUA", "Brazil": "Brasil", "Russia": "Rússia",
           "Mexico": "México", "England": "Inglaterra", "United Kingdom": "Reino Unido", "Ireland": "Irlanda",
           "France": "França", "Germany": "Alemanha", "Australia": "Austrália", "New Zealand": "Nova Zelândia",
           "Canada": "Canadá", "China": "China", "Japan": "Japão", "Georgia": "Geórgia", "Dagestan": "Daguestão",
           "Kazakhstan": "Cazaquistão", "Ukraine": "Ucrânia", "Czech Republic": "Tchéquia", "Czechia": "Tchéquia",
           "Sweden": "Suécia", "Netherlands": "Holanda", "Spain": "Espanha", "Italy": "Itália", "Nigeria": "Nigéria",
           "Cameroon": "Camarões", "South Africa": "África do Sul", "Argentina": "Argentina", "Chile": "Chile",
           "Peru": "Peru", "Venezuela": "Venezuela", "Colombia": "Colômbia", "Armenia": "Armênia",
           "Azerbaijan": "Azerbaijão", "Uzbekistan": "Uzbequistão", "Kyrgyzstan": "Quirguistão", "Tajikistan": "Tajiquistão",
           "South Korea": "Coreia do Sul", "Scotland": "Escócia", "Wales": "País de Gales", "Belgium": "Bélgica",
           "Austria": "Áustria", "Switzerland": "Suíça", "Lithuania": "Lituânia", "Belarus": "Bielorrússia",
           "Romania": "Romênia", "Serbia": "Sérvia", "Croatia": "Croácia", "Turkey": "Turquia", "Iran": "Irã",
           "Morocco": "Marrocos", "Ecuador": "Equador", "Paraguay": "Paraguai", "Uruguay": "Uruguai"},
}

SLOT = {"pl": ["walka wieczoru", "co-main event", "karta główna", "karta wstępna"],
        "pt": ["luta principal", "co-main event", "card principal", "card preliminar"]}

METHOD = {"pl": {"ko": "KO/TKO", "sub": "poddanie", "dec": "decyzja sędziów"},
          "pt": {"ko": "nocaute", "sub": "finalização", "dec": "decisão dos juízes"}}


def get(geo):
    return FIGHT_GEOS.get(geo) or FIGHT_GEOS[DEFAULT]


def lang_of(f):
    return (f or {}).get("lang") or get((f or {}).get("geo")).get("lang", "pl")


def weight_name(w, lang="pl"):
    d = WEIGHT.get(lang, WEIGHT["pl"])
    w0 = (w or "").lower()
    for k in sorted([k for k in d if not k.startswith("_")], key=len, reverse=True):
        if k in w0:
            return d[k] + (d["_women"] if "women" in w0 else "")
    return w or ""


def country_name(c, lang="pl"):
    return COUNTRY.get(lang, {}).get(c, c)


def slot_name(pos, lang="pl"):
    s = SLOT.get(lang, SLOT["pl"])
    return s[0] if pos == 0 else s[1] if pos == 1 else s[2] if pos <= 4 else s[3]


def is_local(fighter, geo):
    g = get(geo)
    n = (fighter.get("name") or "").lower()
    return fighter.get("country") == g["country"] or any(s in n for s in g["stars"])


LOCAL_ORGS = {"PL": ["KSW"], "BR": []}


def localize(f, geo):
    """Бой (из ESPN / Википедии / новостей) → под страну: язык, названия весов и стран, «свои» бойцы, интерес."""
    from .cards import interest
    g = get(geo)
    lang = g["lang"]
    f = dict(f)
    f["geo"], f["lang"] = geo, lang
    if f.get("weight"):
        f["weight_pl"] = weight_name(f["weight"], lang)
    for s in ("a", "b"):
        x = dict(f.get(s) or {})
        if x.get("country"):
            x["country_pl"] = country_name(x["country"], lang)
        f[s] = x
    if f.get("pos") is not None:
        f["slot"] = slot_name(f["pos"], lang)
    org_local = any((f.get("org") or "").upper().startswith(o.upper()) for o in LOCAL_ORGS.get(geo, []))
    f["polish"] = org_local or is_local(f["a"], geo) or is_local(f["b"], geo)
    f["interest"] = interest(f) + (3 if org_local else 0)
    return f
