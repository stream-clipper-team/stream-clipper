"""Раздачи для покерного шаблона: программа сама сдаёт карты и считает победителя, чтобы в ролике не было ошибок."""
import itertools
import random

RK = "23456789TJQKA"
NM = dict(zip(RK, ["dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "valete", "dama", "rei", "ás"]))
PL = dict(zip(RK, ["dois", "três", "quatros", "cincos", "seis", "setes", "oitos", "noves", "dez", "valetes", "damas", "reis", "ases"]))
ST = {"s": "espadas", "h": "copas", "d": "ouros", "c": "paus"}


def score(five):
    r = sorted((RK.index(c[0]) for c in five), reverse=True)
    cnt = sorted(((r.count(x), x) for x in set(r)), reverse=True)
    fl = len({c[1] for c in five}) == 1
    u = sorted(set(r), reverse=True)
    st = u[0] if len(u) == 5 and u[0] - u[4] == 4 else (3 if u == [12, 3, 2, 1, 0] else None)
    sh, o = [c for c, _ in cnt], [x for _, x in cnt]
    if st is not None and fl:
        return (8, st)
    if sh[0] == 4:
        return (7, *o)
    if sh[:2] == [3, 2]:
        return (6, *o)
    if fl:
        return (5, *r)
    if st is not None:
        return (4, st)
    return ({(3, 1): 3, (2, 2): 2, (2, 1): 1}.get(tuple(sh[:2]), 0), *o)


def best(cards):
    return max(itertools.combinations(cards, 5), key=score)


def label(five):
    s = score(five)
    return {8: "Straight flush", 7: "Quadra", 6: "Full house", 5: "Flush", 4: "Sequência", 3: f"Trinca de {PL[RK[s[1]]]}",
            2: "Dois pares", 1: f"Par de {PL[RK[s[1]]]}", 0: "Carta alta"}[s[0]]


def name(c):
    return f"{NM[c[0]]} de {ST[c[1]]}"


def deal(rng=None):
    """Герой впереди на флопе, на ривере решает спорная карта. В двух случаях из трёх побеждает соперник."""
    rng = rng or random.Random()
    villain_wins = rng.random() < .66
    deck = [r + s for r in RK for s in "shdc"]
    for _ in range(200000):
        c = rng.sample(deck, 9)
        h, v, b = c[:2], c[2:4], c[4:]
        if h[0][0] != h[1][0] or RK.index(h[0][0]) < 8:   # герой с карманной парой от десяток
            continue
        if score(best(h + b[:3])) <= score(best(v + b[:3])) or score(best(h + b[:4])) <= score(best(v + b[:4])):
            continue
        H, V = best(h + b), best(v + b)
        if score(H) == score(V) or (score(V) > score(H)) != villain_wins:
            continue
        W, wh = (V, v) if villain_wins else (H, h)
        if villain_wins and (score(V)[0] not in (4, 5) or sum(x in V for x in v) != 1 or score(H)[0] not in (1, 2)):
            continue
        if not villain_wins and (score(V)[0] not in (1, 2) or score(H)[0] not in (1, 3)):
            continue
        used = [x for x in b if x in W]
        win = used + [x for x in wh if x in W]
        suits = {s: sum(x[1] == s for x in b) for s in "shdc"}
        s4 = max(suits, key=suits.get)
        if villain_wins and score(V)[0] == 5:
            threat, tl = [i for i, x in enumerate(b) if x[1] == s4], f"{suits[s4]} {ST[s4] if s4 != 'c' else 'paus'} na mesa"
        elif villain_wins:
            threat, tl = [i for i, x in enumerate(b) if x in V], "Mesa perigosa"
        else:
            threat, tl = [4], "Última carta"
        return {"hero": h, "villain": v, "board": b, "winner": "adversário" if villain_wins else "você",
                "win_cards": win, "win_label": label(W), "lose_cards": h if villain_wins else v,
                "lose_label": label(H if villain_wins else V), "villain_label": label(V), "hero_label": label(H),
                "threat": threat, "threat_label": tl, "lead": "Você na frente", "pots": [200, 400, 800, 1600],
                "bet_label": "ALL-IN: 800 fichas",
                "facts": {"suas cartas": [name(x) for x in h], "flop": [name(x) for x in b[:3]], "turn": name(b[3]), "river": name(b[4]),
                          "cartas do adversário": [name(x) for x in v], "sua mão final": label(H), "mão final do adversário": label(V),
                          "quem ganha": "adversário" if villain_wins else "você"}}
    raise RuntimeError("Не удалось сдать раздачу")
