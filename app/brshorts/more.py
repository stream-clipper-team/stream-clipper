"""Ещё девять шаблонов: по три на канал. Формат тот же, что в specs.py; check() — проверки, которых нет у общих правил."""
import re

UF = "AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()
TAG = "tag: URGENTE só se a notícia tiver menos de 24 h; senão JUSTIÇA, CONGRESSO, GOVERNO, MERCADO ou EM DISCUSSÃO; boato vira RUMOR. "

MORE = {
    "mapa": {
        "name": "Карта", "hint": "новость про конкретные штаты: где, сколько, кто", "need_source": True, "footage": "brazil city aerial",
        "roles": ["a notícia, com o número principal e o lugar", "onde aconteceu (dizer o estado)", "o número principal", "2 ou 3 fatos: o que foi achado ou feito", "quem agiu",
                  "o que já é fato e o que ainda falta", "pergunta ao espectador + pedir comentário"],
        "slots": TAG + "headline: até 16 letras. states: siglas dos estados citados (ex.: [\"PR\"]); lista vazia só se for o país inteiro. place: nome do estado ou \"Brasil\". number.value só número. pins: "
                 "quantidade de cidades ou pontos citada na fonte, no máximo 40; 0 se a fonte não disser. items: 2 ou 3 textos de até 26 letras. now/next: label curto e text de até 24 letras; next.at: palavra da linha 5.",
        "example": {
            "lines": ["Paraná: 106 caça-níqueis apreendidos em uma só operação.", "A ação passou por vinte cidades do Paraná.", "No total, foram 106 máquinas recolhidas.",
                      "Os agentes visitaram 200 pontos e responsabilizaram 60 pessoas.", "Quem agiu foi a Secretaria da Segurança, com a Lottopar.", "As máquinas já foram apreendidas. Mas ninguém foi condenado ainda.",
                      "Na sua cidade também tem? Conte nos comentários."],
            "slots": {"tag": "URGENTE", "headline": "106 máquinas", "states": ["PR"], "place": "Paraná", "number": {"value": "106", "label": "caça-níqueis"}, "pins": 20,
                      "items": ["200 pontos visitados", "60 responsabilizados"], "actor": {"role": "Quem agiu", "name": "Secretaria da Segurança + Lottopar"},
                      "now": {"label": "Já é fato", "text": "Máquinas apreendidas"}, "next": {"label": "Ainda não", "text": "Condenação", "at": "condenado"}},
            "question": "Na sua cidade também tem?", "pin": "Fonte e atualizações", "cover": "Caça-níqueis\napreendidos"}},
    "linha": {
        "name": "Лента времени", "hint": "как всё шло по датам и что дальше", "need_source": True, "footage": "brazilian congress",
        "roles": ["gancho: o que está em jogo, com a palavra-chave", "primeiro fato, começando pela data", "segundo fato, começando pela data", "terceiro fato, começando pela data",
                  "o que vem agora: data ou etapa", "pergunta ao espectador + pedir comentário"],
        "slots": TAG + "hook: 2-3 palavras enormes. headline: até 16 letras. events: exatamente 3, em ordem, com datas que estão na fonte (date até 10 letras, ex.: \"25 SET\"; text até 40 letras). "
                 "next.date: data ou etapa (ex.: \"4 MAR\" ou \"VOTAÇÃO\"); next.text até 45 letras.",
        "example": {
            "lines": ["As bets vão continuar proibidas? Entenda em três datas.", "Em 25 de setembro, saiu a medida provisória que proibiu as apostas.", "Em 9 de dezembro, a AGU levou influenciadores à Justiça.",
                      "Em 23 de dezembro, a comissão no Congresso ainda não existia.", "Agora, o prazo final é 4 de março: ou o Congresso vota, ou a regra cai.", "O que você acha que vai acontecer? Conte nos comentários."],
            "slots": {"tag": "CONGRESSO", "hook": "Bets:\ne agora?", "headline": "3 datas", "events": [{"date": "25 SET", "text": "Medida provisória proíbe as bets"}, {"date": "9 DEZ", "text": "AGU processa influenciadores"},
                      {"date": "23 DEZ", "text": "Comissão ainda não instalada"}], "next": {"label": "Prazo final", "date": "4 MAR", "text": "Ou o Congresso vota, ou a regra cai"}},
            "question": "O que vai acontecer?", "pin": "Fontes e atualizações", "cover": "Proibição\nvai cair?"}},
    "antes": {
        "name": "До и после", "hint": "что было и что изменилось, сравнение", "need_source": True, "footage": "sao paulo street people phone",
        "roles": ["gancho: algo mudou, com a palavra-chave", "como era antes", "como é agora", "a comparação que prova a mudança: os dois valores", "2 ou 3 efeitos da mudança", "o que vem agora / quem decide",
                  "pergunta ao espectador + pedir comentário"],
        "slots": TAG + "hook: 2-3 palavras enormes. headline: até 16 letras. before/after: label (ex.: ANTES, AGORA, uma data), title até 18 letras, text até 45 letras. compare: v0 e v1 curtos (número, data ou palavra), "
                 "tirados da fonte; l0 e l1 dizem o que são. items: 2 ou 3 textos de até 26 letras; ok true = permitido/continua, false = proibido/acabou. next.label e next.text até 26 letras.",
        "example": {
            "lines": ["Apostas no Brasil: a regra virou do avesso.", "Antes, as casas autorizadas podiam funcionar e anunciar.", "Agora, a exploração e a publicidade estão proibidas.",
                      "Até setembro, liberado. Desde 25 de setembro, proibido.", "Saem os sites e os anúncios. As loterias da Caixa continuam.", "Quem decide se isso fica é o Congresso.",
                      "Melhorou ou piorou? Conte nos comentários."],
            "slots": {"tag": "CONGRESSO", "hook": "O que\nmudou?", "headline": "Apostas", "before": {"label": "ANTES", "title": "Podia\nfuncionar", "text": "Casas autorizadas e propaganda"},
                      "after": {"label": "AGORA", "title": "Está\nproibido", "text": "Nem exploração, nem publicidade"}, "compare": {"l0": "Até setembro", "v0": "Liberado", "l1": "Desde 25 de setembro", "v1": "Proibido"},
                      "items": [{"text": "Sites de apostas", "ok": False}, {"text": "Anúncios", "ok": False}, {"text": "Loterias da Caixa", "ok": True}], "next": {"label": "Quem decide?", "text": "O Congresso"}},
            "question": "Melhorou ou piorou?", "pin": "Fonte e atualizações", "cover": "O que mudou\nnas apostas"}},
    "falso": {
        "name": "Настоящий или фальшивый", "hint": "два экрана рядом, ищем отличия", "need_source": False, "footage": "hand holding phone night",
        "roles": ["gancho: um destes dois é falso, com a palavra-chave", "o endereço: o que há de errado", "primeira diferença", "segunda diferença", "a resposta: qual é o falso (dizer A ou B) e o porquê",
                  "três ações", "pergunta ao espectador + pedir comentário"],
        "slots": "fake: \"A\" (esquerda) ou \"B\" (direita). url_real/url_fake: endereços ou nomes de perfil INVENTADOS (nunca marca, banco ou casa de apostas real; gov.br pode). rows: exatamente 3 {label até 14 letras, real e fake até 22 "
                 "letras, at: palavra da linha 2 ou 3}; as linhas 2 e 3 falam das duas primeiras. url_at: palavra da linha 1. stamp: 1 palavra; stamp_at: palavra da linha 4. actions: 3; do=false é proibição; at: palavra da linha 5. "
                 "Apostas online estão proibidas no Brasil: não mostre um \"site de apostas verdadeiro\"; compare suporte, página de ajuda, aplicativo, comprovante ou perfil.",
        "example": {
            "lines": ["Casas de apostas: um destes suportes é golpe. Qual?", "Olhe o endereço: um deles troca o ponto por um traço.", "O falso pede a senha do banco. O verdadeiro, não.",
                      "E o falso só atende com pressa: dez minutos.", "É o B. Endereço estranho, senha do banco e pressa: é golpe.", "Não clique, não passe senhas e digite o endereço você mesmo.",
                      "Você acertou? Conte nos comentários."],
            "slots": {"fake": "B", "url_real": "consumidor.gov.br", "url_fake": "consumidor-gov . site", "url_at": "endereço", "rows": [{"label": "Pede", "real": "Login gov.br", "fake": "Senha do banco", "at": "senha"},
                      {"label": "Prazo", "real": "Sem pressa", "fake": "Só 10 minutos", "at": "pressa"}, {"label": "Custo", "real": "Gratuito", "fake": "Taxa pelo Pix"}], "stamp": "GOLPE", "stamp_at": "B",
                      "actions": [{"text": "Não clique no link", "do": False, "at": "clique"}, {"text": "Não passe senhas", "do": False, "at": "senhas"}, {"text": "Digite você mesmo", "do": True, "at": "digite"}]},
            "question": "Você acertou?", "pin": "Como conferir um endereço", "cover": "Qual é\no falso?"}},
    "msg": {
        "name": "Разбор сообщения", "hint": "SMS или письмо, подозрительные места подчёркиваются", "need_source": False, "footage": "person reading phone message",
        "roles": ["gancho: chegou esta mensagem; onde está o golpe?", "sinal 1", "sinal 2", "sinal 3", "a regra que desmonta o golpe", "três ações", "pergunta ao espectador + pedir comentário"],
        "slots": "sender: remetente inventado. message: até 110 letras, contém os 3 trechos. signs: exatamente 3, na ordem em que aparecem: mark = trecho EXATO de message (até 24 letras), label até 22 letras, at: palavra da linha "
                 "correspondente. stamp: 1 palavra. rule.text até 40 letras. actions: 3; do=false é proibição; at: palavra da linha 5. Nada de bancos, marcas ou pessoas reais; link sempre inventado e quebrado (ex.: saque-ja . site).",
        "example": {
            "lines": ["Chegou esta mensagem sobre apostas. Achou o golpe?", "Primeiro: prometem um dinheiro que você não pediu.", "Segundo: pressa. Só hoje, para você não pensar.",
                      "Terceiro: o link estranho, que rouba os seus dados.", "Quem tem dinheiro para devolver não manda link.", "Não clique, tire um print e bloqueie o número.", "Já recebeu uma assim? Conte nos comentários."],
            "slots": {"sender": "Número desconhecido", "message": "Você tem R$ 740 para receber da bet! Saque só até hoje em saque-ja . site", "signs": [{"mark": "R$ 740 para receber", "label": "Dinheiro do nada", "at": "dinheiro"},
                      {"mark": "só até hoje", "label": "Pressa", "at": "pressa"}, {"mark": "saque-ja . site", "label": "Link estranho", "at": "link"}], "stamp": "GOLPE", "rule": {"label": "Guarde esta regra", "text": "Quem devolve não manda link"},
                      "actions": [{"text": "Não clique", "do": False, "at": "clique"}, {"text": "Tire um print", "do": True, "at": "print"}, {"text": "Bloqueie o número", "do": True, "at": "bloqueie"}]},
            "question": "Já recebeu uma assim?", "pin": "O que fazer se você clicou", "cover": "Onde está\no golpe?"}},
    "boato": {
        "name": "Факт или слух", "hint": "два утверждения и печать-вердикт", "need_source": False, "footage": "man smartphone dark room",
        "roles": ["gancho: fato ou boato?, com a palavra-chave", "afirmação 1, como as pessoas dizem", "veredito 1 (dizer Fato ou Boato) e o porquê", "afirmação 2", "veredito 2 (dizer Fato ou Boato) e o porquê",
                  "a dica final", "pergunta ao espectador + pedir comentário"],
        "slots": "hook: até 3 palavras. claims: exatamente 2 {text até 50 letras, fact true/false, why até 50 letras, short até 26 letras}; de preferência um fato e um boato. tip até 26 letras. Só afirmações que qualquer pessoa pode "
                 "conferir (matemática, segurança digital, bom senso); nada de leis, datas, casos ou empresas.",
        "example": {
            "lines": ["Casas de apostas: fato ou boato?", "Dizem que existe um horário em que o jogo paga mais.", "Boato. O sorteio é aleatório e não olha o relógio.", "E dizem que print ajuda a provar um golpe.",
                      "Fato. Guarde prints, datas e comprovantes do Pix.", "Na dúvida, desconfie de quem promete ganho certo.", "Você acreditava em qual? Conte nos comentários."],
            "slots": {"hook": "Fato ou\nboato?", "claims": [{"text": "Existe horário em que o jogo paga mais", "fact": False, "why": "O sorteio não olha o relógio", "short": "Horário que paga"},
                      {"text": "Print ajuda a provar um golpe", "fact": True, "why": "Guarde prints, datas e comprovantes", "short": "Print é prova"}], "tip": "Ganho certo não existe"},
            "question": "Você acreditava em qual?", "pin": "Mais boatos explicados", "cover": "Fato ou\nboato?"}},
    "derrete": {
        "name": "Тающие деньги", "hint": "как баланс уходит ставка за ставкой", "need_source": False, "footage": "casino chips table",
        "roles": ["gancho: quantas fichas no começo, com a palavra-chave", "como se joga: 1 ficha por rodada", "a vantagem da casa, em %", "quanto sobra, em média, depois de X rodadas", "quanto sobra no último ponto",
                  "a regra", "pergunta ao espectador + pedir comentário"],
        "slots": "start: fichas no começo (inteiro). bet: fichas por rodada. edge.value: vantagem da casa em % com vírgula. points: 2 ou 3 {n: rodadas, left: média que sobra}; a conta TEM de dar certo: left = start − bet × n × edge/100, "
                 "arredondado. Vantagens conhecidas: roleta de um zero 2,7; roleta de dois zeros 5,26; Aviator 3; Spaceman 3,5. unit até 20 letras; unit_avg até 26 (com \"em média\"); rounds: 1 palavra; headline até 16; rule até 40. Sempre dizer \"em média\". Fichas, nunca dinheiro.",
        "example": {
            "lines": ["Cem fichas na roleta. Quanto sobra no fim?", "Você aposta uma ficha por rodada, sempre na mesma cor.", "Só que a casa fica, em média, com 2,7% de tudo.", "Depois de 1000 rodadas, sobram umas 73 fichas.",
                      "Depois de 3000, sobram só 19, em média.", "Quanto mais tempo você joga, menos sobra.", "Você sabia disso? Conte nos comentários."],
            "slots": {"start": 100, "bet": 1, "unit": "fichas", "unit_avg": "fichas, em média", "rounds": "rodadas", "headline": "Quanto sobra?", "edge": {"label": "Fica com a casa, em média", "value": "2,7%"},
                      "points": [{"n": 1000, "left": 73}, {"n": 3000, "left": 19}], "rule": "Mais tempo,\nmenos fichas"},
            "question": "Você sabia disso?", "pin": "A conta completa", "cover": "Para onde\nvão as\nfichas?"}},
    "expect": {
        "name": "Ожидание и реальность", "hint": "что обещает реклама и что выходит по расчёту", "need_source": False, "footage": "slot machine casino",
        "roles": ["gancho: a promessa, com a palavra-chave", "expectativa: o que a pessoa imagina", "realidade: o que acontece", "a conta, com o resultado", "por que é assim", "a regra", "pergunta ao espectador + pedir comentário"],
        "slots": "expect/real: title até 20 letras, text até 32. calc.formula: uma conta simples só com números e + − × ÷ (ex.: \"18 ÷ 37\"); calc.result: o resultado, com vírgula (porcentagem se fizer sentido); calc.label e note curtos. "
                 "A conta tem de estar certa. why.text até 45 letras; rule até 30. Nunca ensinar a ganhar.",
        "example": {
            "lines": ["Cassino: dobrar a aposta sempre recupera tudo?", "Expectativa: perdeu, dobra, e uma hora ganha.", "Realidade: a aposta cresce rápido demais.", "Depois de sete derrotas seguidas, a próxima aposta é de 128 fichas.",
                      "E cada rodada começa do zero: a roleta não lembra de nada.", "Dobrar não muda a chance. Só aumenta a perda.", "Você já pensou nisso? Conte nos comentários."],
            "slots": {"expect": {"title": "Uma hora\neu ganho", "text": "É só dobrar a aposta"}, "real": {"title": "A aposta\nexplode", "text": "1, 2, 4, 8, 16, 32, 64..."},
                      "calc": {"label": "Aposta depois de 7 derrotas", "formula": "64 × 2", "result": "128", "note": "fichas, começando com uma só"}, "why": {"label": "Por quê?", "text": "A roleta não lembra da rodada anterior"},
                      "rule": "Dobrar não muda\na chance"},
            "question": "Você já pensou nisso?", "pin": "A conta explicada", "cover": "Dobrar\nfunciona?"}},
    "cem": {
        "name": "Сто шариков", "hint": "шанс, показанный на сотне шариков", "need_source": False, "footage": "roulette wheel",
        "roles": ["gancho: imagine cem bolinhas, com a palavra-chave", "quantas ganham", "quantas perdem", "o que as pessoas acham e o que é", "o que acontece tirando de novo e de novo", "a regra", "pergunta ao espectador + pedir comentário"],
        "slots": "odds: [a, b] = chance exata de ganhar, a em b (ex.: [18, 37]). hit.n: inteiro = 100×a/b arredondado; hit.label e miss até 34 letras. belief e fact: label até 30, value curto; fact.at: palavra da linha 3. headline até 16; "
                 "rule até 40. A conta tem de estar certa.",
        "example": {
            "lines": ["Roleta: imagine cem bolinhas, uma para cada rodada.", "Apostando em um número só, umas 3 ganham.", "As outras 97 perdem.", "Muita gente sente que é uma em dez. Na verdade, é uma em 37.",
                      "E a cada rodada, o sorteio começa do zero.", "Não existe número atrasado.", "Você imaginava tão pouco? Conte nos comentários."],
            "slots": {"headline": "100 bolinhas", "odds": [1, 37], "hit": {"n": 3, "label": "ganham, em cada cem rodadas"}, "miss": "perdem", "belief": {"label": "O que parece", "value": "1 em 10"},
                      "fact": {"label": "O que é", "value": "1 em 37", "at": "37"}, "rule": "Não existe\nnúmero\natrasado"},
            "question": "Você imaginava tão pouco?", "pin": "A conta completa", "cover": "Cem\nbolinhas"}},
}


def _num(v):
    return float(re.sub(r"[^\d,.-]", "", str(v)).replace(".", "").replace(",", "."))


def _calc(f):
    """Простая формула из чисел и четырёх действий → значение или None."""
    f = str(f).replace("×", "*").replace("x", "*").replace("÷", "/").replace("−", "-").replace(",", ".").replace(" ", "")
    if not re.fullmatch(r"\(*\d[\d.]*(?:\)*[-+*/]\(*\d[\d.]*)*\)*", f) or len(f) > 40:
        return None
    try:
        return float(eval(f, {"__builtins__": {}}))     # после проверки здесь только цифры, скобки и знаки
    except (SyntaxError, ZeroDivisionError, ValueError):
        return None


def check(tpl, s, L):
    """→ текст ошибки или None."""
    n = lambda k, a, b: None if isinstance(s.get(k), list) and a <= len(s[k]) <= b else f"{k}: нужно {a}–{b}" if a != b else f"{k}: нужно ровно {a}"
    if tpl == "mapa":
        s["states"] = [str(x).upper() for x in s.get("states") or []]
        if any(x not in UF for x in s["states"]):
            return "states: só siglas de estados"
        s["pins"] = min(40, max(0, int(s.get("pins") or 0)))
        return n("items", 2, 3)
    if tpl == "linha":
        return n("events", 3, 3)
    if tpl == "antes":
        return n("items", 2, 3)
    if tpl in ("falso", "msg"):
        if tpl == "falso":
            s["fake"] = "A" if str(s.get("fake")).strip().upper() == "A" else "B"
            if not re.search(rf"\b{s['fake']}\b", L[4]):
                return f"linha 4: diga que o falso é o {s['fake']}"
        elif any(str(x.get("mark") or "") not in s["message"] for x in s["signs"]):
            return "signs.mark: trecho exato de message"
        return n("rows" if tpl == "falso" else "signs", 3, 3) or n("actions", 3, 3)
    if tpl == "boato":
        e = n("claims", 2, 2)
        for i, c in enumerate(s["claims"] if not e else []):
            said = L[2 + i * 2].strip().lower()
            if not isinstance(c["fact"], bool) or not said.startswith("fato" if c["fact"] else "boato"):
                return f"linha {2 + i * 2}: comece com o veredito igual a claims[{i}].fact"
        return e
    if tpl == "derrete":
        e = n("points", 2, 3)
        if e:
            return e
        s["start"], s["bet"] = int(s["start"]), float(str(s["bet"]).replace(",", "."))
        k, last = _num(s["edge"]["value"]) / 100, 0
        for p in s["points"]:
            p["n"], p["left"] = int(p["n"]), int(p["left"])
            want = s["start"] - s["bet"] * p["n"] * k
            if want < 0 or abs(want - p["left"]) > 1 or p["n"] <= last:
                return f"points: depois de {p['n']} rodadas sobram {want:.0f}, não {p['left']}" if want >= 0 else "points: rodadas demais, o saldo ficaria negativo"
            last = p["n"]
    if tpl == "expect":
        v = _calc(s["calc"]["formula"])
        if v is None:
            return "calc.formula: só números e + − × ÷"
        r = _num(s["calc"]["result"]) / (100 if "%" in str(s["calc"]["result"]) else 1)
        if abs(v - r) > max(.006 * abs(v), .0006):
            return f"calc: a conta dá {v:.4g}, não {s['calc']['result']}"
    if tpl == "cem":
        a, b = map(int, s["odds"])
        s["hit"]["n"] = int(s["hit"]["n"])
        if not 0 < a < b or round(100 * a / b) != s["hit"]["n"]:
            return f"hit.n: 100×{a}/{b} = {100 * a / b:.1f}"
        if not 1 <= s["hit"]["n"] <= 99:
            return "hit.n: de 1 a 99"
    return None
