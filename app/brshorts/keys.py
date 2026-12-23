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


def choose(tpls, past, volume):
    """Следующая пара (ключ, шаблон) для канала. past — прошлые пары канала, свежие в начале."""
    pk, pt = [p[0] for p in past], [p[1] for p in past]
    pool = [k for k in KEYS if any(t in tpls for t in KEYS[k][0])]
    if not pool:
        return "", next((t for t in sorted(tpls, key=lambda t: -(pt.index(t) if t in pt else 99))), "")
    n = len(pool)
    gap = lambda L, v, far: L.index(v) + 1 if v in L else far
    ways = lambda k: [t for t in KEYS[k][0] if t in tpls]
    # чаще популярные ключи и те, про которые есть что показать разными шаблонами; недавний ключ ждёт
    key = max(pool, key=lambda k: math.sqrt(volume.get(k, 50)) * min(1.0, (1 + len(ways(k))) / 5) * (0 if gap(pk, k, 9) == 1 and n > 1 else min(1.0, gap(pk, k, 99) / (n + 2))))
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
