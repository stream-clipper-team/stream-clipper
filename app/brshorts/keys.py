"""Сначала ключ, потом шаблон. Ключ → шаблоны, которые ему подходят, и соседние ключи, которые можно ставить рядом. Объёмы — VOLUME в specs.py."""
import math
import re
import unicodedata

SAFE, BET = ["cheklist", "chat", "falso", "msg", "boato"], ["casa de aposta", "casas de apostas", "sites de apostas", "site de apostas"]
KEYS = {
    "casa de aposta": (SAFE, BET), "casas de apostas": (SAFE, BET), "sites de apostas": (["cheklist", "falso", "boato", "msg"], BET), "site de apostas": (["cheklist", "falso", "boato", "msg"], BET),
    "apostas esportivas": (["cheklist", "chat", "msg", "boato"], ["casas de apostas", "sites de apostas"]),
    "tigrinho": (["boato", "msg", "chat"], ["fortune tiger", "casas de apostas"]), "fortune tiger": (["boato", "msg", "chat"], ["tigrinho", "casas de apostas"]),
    "cassino": (["mito", "cem", "derrete", "expect", "poker"], ["roleta"]), "roleta": (["mito", "cem", "derrete", "expect"], ["cassino"]),
    "aviator": (["expect", "derrete"], ["cassino"]), "spaceman": (["expect", "derrete"], ["cassino"]),
}
HINT = {
    "aviator": "o jogo do aviãozinho: rodadas independentes, dobrar aposta não recupera, ninguém prevê o voo; vantagem da casa conhecida 3%", "spaceman": "o jogo do astronauta: rodadas independentes, ninguém prevê; vantagem da casa conhecida 3,5%",
    "tigrinho": "golpes e boatos em volta do jogo do tigrinho: robô, horário que paga, grupo de sinais", "fortune tiger": "golpes e boatos em volta do Fortune Tiger: robô, horário que paga, grupo de sinais",
    "roleta": "só roleta", "cassino": "cassino em geral, roleta, cartas ou dados",
}


# группы для списка на странице: группа → (шаблоны, соседние ключи, подсказка ИИ)
GROUPS = {
    "ставки": (SAFE, BET, ""), "сайты": (["cheklist", "falso", "boato", "msg"], BET, ""), "мошенники": (["boato", "msg", "chat"], ["casas de apostas"], "golpes e boatos em volta disso, nunca como jogar"),
    "казино": (["mito", "cem", "derrete", "expect"], ["cassino"], "só o que dá para conferir com conta simples"), "рулетка": (["mito", "cem", "derrete", "expect"], ["cassino"], "só roleta"),
    "краш": (["expect"], ["cassino"], "rodadas independentes, ninguém prevê; não inventar a vantagem da casa"), "новости": ([], [], ""),
}
_OF = {"casa de aposta": "ставки", "casas de apostas": "ставки, новости", "sites de apostas": "сайты, новости", "site de apostas": "сайты", "apostas esportivas": "ставки, новости", "tigrinho": "мошенники", "fortune tiger": "мошенники",
       "cassino": "казино", "roleta": "рулетка", "aviator": "краш", "spaceman": "краш"}
BASE, BASE_HINT = dict(KEYS), dict(HINT)      # точные настройки известных ключей важнее настроек группы
GROUP, NEWS = {}, []


def parse(text):
    """Строки «ключ; тысяч запросов; группа» → [(ключ, объём, [группы])]. Ошибка говорит, в какой строке."""
    out, seen = [], set()
    for i, l in enumerate(str(text or "").splitlines(), 1):
        if not l.strip():
            continue
        p = [x.strip() for x in re.split(r"[;\t|]", l)]
        k = re.sub(r"\s+", " ", p[0]).lower()
        g = [x.strip().lower() for x in re.split(r"[,+]", p[2])] if len(p) > 2 else []
        if len(p) < 3 or not k or len(k) > 60 or "," in k or not re.fullmatch(r"\d{1,6}", p[1].replace(" ", "")):
            raise RuntimeError(f"Ключи, строка {i}: нужно «ключ; тысяч запросов; группа», а там «{l.strip()[:60]}»")
        if not g or any(x not in GROUPS for x in g):
            raise RuntimeError(f"Ключи, строка {i}: группа должна быть из списка: {', '.join(GROUPS)}")
        if k in seen:
            raise RuntimeError(f"Ключи, строка {i}: «{k}» уже есть выше")
        seen.add(k)
        out.append((k, int(p[1].replace(" ", "")), g))
    if not any(t in SAFE for _, _, g in out for q in g for t in GROUPS[q][0]) or not any("expect" in GROUPS[q][0] for _, _, g in out for q in g) or not any("новости" in g for _, _, g in out):
        raise RuntimeError("В списке должен быть хотя бы один ключ для ставок, для казино и для новостей")
    return out


def text(L=None):
    return "\n".join(f"{k}; {v}; {', '.join(g)}" for k, v, g in (L or [(k, VOL[k], g) for k, g in GROUP.items()]))


VOL = {}


def apply(L, volume):
    """Включает список ключей: шаблоны, соседи, объёмы. volume — общий словарь объёмов, меняется на месте."""
    for d in (KEYS, HINT, GROUP, VOL, volume):
        d.clear()
    NEWS[:] = [f"{k} ({v} mil)" for k, v, g in L if "новости" in g]
    for k, v, g in sorted(L, key=lambda x: -x[1]):
        VOL[k] = volume[k] = v
        GROUP[k] = g
        g = [x for x in g if GROUPS[x][0]]
        if g:
            t, near, h = GROUPS[g[0]]
            KEYS[k] = BASE.get(k) or (t, near)
            if BASE_HINT.get(k) or h:
                HINT[k] = BASE_HINT.get(k) or h
    for k in KEYS:      # соседи только из действующего списка
        KEYS[k] = (KEYS[k][0], [n for n in KEYS[k][1] if n in VOL])


def default(volume):
    return [(k, v, [x.strip() for x in _OF.get(k, "новости").split(",")]) for k, v in volume.items() if k in _OF or k in NEWS0]


NEWS0 = {"apostas no brasil", "bets brasil", "stf", "influenciadores", "bets no brasil"}


def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", unicodedata.normalize("NFD", str(s or "").lower()).encode("ascii", "ignore").decode())).strip()


def has(text, key):
    return f" {norm(key)} " in f" {norm(text)} "


def fits(key, tpl):
    return key in KEYS and tpl in KEYS[key][0]


def main(keys):
    """Главный ключ из строки «a, b, c»."""
    return str(keys or "").split(",")[0].strip().lower()


def line(key, tpl):
    """Строка ключей: главный и соседи, которые подходят и шаблону. Для покера рулетку рядом не ставим."""
    return ", ".join([key] + [k for k in KEYS.get(key, ([], []))[1] if k != key and tpl != "poker"][:4])


def choose(tpls, past, volume, wait=()):
    """Следующая пара (ключ, шаблон) для канала. past — прошлые пары канала, свежие в начале; wait — ключи, оставшиеся без ролика: они идут первыми."""
    pk, pt = [p[0] for p in past], [p[1] for p in past]
    pool = [k for k in KEYS if any(t in tpls for t in KEYS[k][0])]
    if not pool:
        return "", next((t for t in sorted(tpls, key=lambda t: -(pt.index(t) if t in pt else 99))), "")
    n = len(pool)
    gap = lambda L, v, far: L.index(v) + 1 if v in L else far
    ways = lambda k: [t for t in KEYS[k][0] if t in tpls]
    # чаще популярные ключи и те, про которые есть что показать разными шаблонами; недавний ключ ждёт
    key = max(pool, key=lambda k: math.sqrt(volume.get(k, 50)) * min(1.0, (1 + len(ways(k))) / 5) * (0 if gap(pk, k, 9) == 1 and n > 1 else min(1.0, gap(pk, k, 99) / (n + 2))))
    key = next((k for k in wait if k in pool and (n < 2 or gap(pk, k, 9) > 1)), key)
    last = pt[0] if pt else ""
    return key, max(ways(key), key=lambda t: (t != last, gap(pt, t, 30) + 1.5 * gap(past, (key, t), 40)))


def clean(keys, tpl, volume):
    """Убирает из старых строк плана ключи не про то (покер с aviator). Ключи, которых нет в нашем списке, не трогает: их вписал человек."""
    ks = [k.strip() for k in str(keys or "").split(",") if k.strip()]
    ok = [k for k in ks if k.lower() not in volume or fits(k.lower(), tpl) and not (tpl == "poker" and k.lower() != "cassino")]
    if ok:
        return ", ".join(ok)
    best = max((k for k in KEYS if fits(k, tpl)), key=lambda k: volume.get(k, 0), default="")
    return line(best, tpl) if best else str(keys or "")
