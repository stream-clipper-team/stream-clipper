"""Шаблоны: что в них есть, какие строки читает диктор и готовые примеры (по ним ИИ понимает формат)."""

from .more import MORE

TEMPLATES = {
    "cifra": {
        "name": "Цифра", "hint": "дата или срок: календарь, закон, два исхода", "need_source": True, "footage": "brazil flag",
        "roles": ["a data, só ela (ex.: \"4 de março de 2027.\")", "o que acontece nesse dia", "qual é a regra hoje; citar no final as 2 coisas de tiles",
                  "por que isso ainda pode mudar e quem decide", "o que falta / situação atual", "dois desfechos: \"Se ..., .... Se ..., ....\"",
                  "pergunta ao espectador + pedir comentário"],
        "slots": "calendar.flips: 5 pares [dia, \"MÊS ANO\"] de hoje até a data (o último é a data). strip: faixa curta de 2 linhas que se rasga; strip_at: palavra da linha 1 "
                 "em que ela rasga; strip_breaks false se nada termina. quote.text: trecho literal e curto da fonte, com **destaques**. tiles: 2 itens (icon: site|anuncio|dinheiro|pessoa|documento; "
                 "mark: no|ok). timeline.pct: 0..1, parte do prazo já passada; building: congresso|tribunal; building_at: palavra da linha 3. status.items: 2-3 pares [quem, situação]; alert: índice "
                 "do item principal. fork: textos curtos.",
        "example": {
            "lines": ["4 de março de 2027.", "Nesse dia, a proibição das bets pode acabar.", "Hoje, as apostas no Brasil, as bets, estão proibidas: sites e publicidade.",
                      "Mas essa regra é provisória. O Congresso precisa votar.", "E até agora, nem a comissão foi instalada.",
                      "Se aprovar, vira lei. Se não votar, perde a validade.", "Você é contra ou a favor? Conte nos comentários."],
            "slots": {"calendar": {"flips": [["23", "DEZEMBRO 2026"], ["31", "DEZEMBRO 2026"], ["15", "JANEIRO 2027"], ["28", "FEVEREIRO 2027"], ["4", "MARÇO 2027"]]},
                      "strip": "BETS\nPROIBIDAS", "strip_at": "acabar", "strip_breaks": True,
                      "quote": {"source": "MP 1.394/2026, art. 1º", "text": "**Ficam proibidas, no território nacional, a exploração, a oferta**, a intermediação **e a publicidade** de loterias de aposta de quota fixa"},
                      "tiles": [{"icon": "site", "label": "Sites", "mark": "no"}, {"icon": "anuncio", "label": "Publicidade", "mark": "no"}],
                      "timeline": {"title": "Provisória", "from": "25 set 2026", "to": "4 mar 2027", "pct": .556, "building": "congresso", "building_at": "Congresso"},
                      "status": {"title": "O que falta\nvotar", "items": [["Comissão", "não instalada"], ["Câmara", "aguarda"], ["Senado", "aguarda"]], "alert": 0},
                      "fork": {"a_if": "Se aprovar", "a_then": "Vira\nlei", "b_if": "Se não votar", "b_then": "Perde a\nvalidade"}},
            "question": "Contra ou a favor?", "pin": "Atualizações sobre o tema", "cover": "Fim da\nproibição\ndas bets?"}},
    "urgente": {
        "name": "Срочно", "hint": "свежая новость: кто, сколько, что дальше", "need_source": True, "footage": "judge gavel",
        "roles": ["a notícia, começando pela palavra-chave", "quem age / quem disse", "o número principal da notícia", "um detalhe que explica o número",
                  "o que é fato e o que ainda NÃO aconteceu", "quem decide / próximo passo", "pergunta ao espectador + pedir comentário"],
        "slots": "tag: URGENTE só se a notícia tiver menos de 24 h; senão JUSTIÇA, CONGRESSO, GOVERNO, MERCADO ou EM DISCUSSÃO; boato vira RUMOR. ticker: fatos curtos + \"Fonte: ..., data\". people: 1-10 pessoas "
                 "na tela. headline: até 14 letras. number.value só número (vírgula decimal). detail: comparação left/right curtos (sign \"=\", \"→\" ou \"x\"). check.yes = o que é; check.no = o que não é. "
                 "decide.q pergunta curta, decide.a resposta.",
        "example": {
            "lines": ["Influenciadores na Justiça por causa das bets: são dez no processo.", "Quem processa é a AGU, que defende a União.", "Valor cobrado: 29,49 milhões de reais.",
                      "A conta parte de um real por seguidor.", "Atenção: isso é um pedido. Ninguém foi condenado.", "Agora, quem decide é a Justiça Federal.",
                      "Influenciador deve pagar por isso? Conte nos comentários."],
            "slots": {"tag": "JUSTIÇA", "ticker": "AGU x influenciadores  •  Ação civil pública  •  Justiça Federal do DF  •  Fonte: AGU, 9/12/2026", "people": 10, "headline": "Na Justiça",
                      "actor": {"short": "AGU", "full": "Advocacia-Geral da União"}, "number": {"label": "Valor cobrado", "value": "29,49", "unit": "milhões de reais"},
                      "detail": {"left": "1 seguidor", "sign": "=", "right": "R$1", "note": "Base do cálculo, segundo a AGU"},
                      "check": {"yes": "É um pedido", "no": "Não é uma condenação", "no_at": "Ninguém"}, "decide": {"q": "Quem decide?", "a": "Justiça Federal"}},
            "question": "Eles devem pagar?", "pin": "Atualizações sobre o caso", "cover": "Influencia-\ndores vão\npagar?"}},
    "cheklist": {
        "name": "Чек-лист", "hint": "три признака, проверка, предостережение", "need_source": False, "footage": "person using smartphone dark",
        "roles": ["gancho: o que deu errado, com reticências", "\"dá para perceber antes: são três sinais\"", "Primeiro: sinal 1", "por que um site sério não faz isso (usar a palavra não)",
                  "Segundo: sinal 2", "Terceiro: sinal 3", "o que fazer", "pergunta ao espectador + pedir comentário"],
        "slots": "intro: tela do celular; block: faixa vermelha curta; block_at: palavra da linha 0. signs: exatamente 3; kind: modal (janela com pedido: text, button), notes (3 notificações [título, texto]) "
                 "ou form (até 4 campos sem resposta). sheet: 3 itens curtos. stamp: 1 palavra; stamp_at: palavra da linha 6.",
        "example": {
            "lines": ["Ele ganhou... mas não conseguiu sacar.", "E dá para perceber antes: são três sinais.", "Primeiro: o site pede mais um depósito para liberar o saque.", "Um site sério não faz isso.",
                      "Segundo: bônus demais, e sempre com pressa.", "Terceiro: não mostra empresa, CNPJ nem endereço.", "Viu dois desses? Não deposite e guarde os prints.",
                      "Já aconteceu com você? Conte nos comentários."],
            "slots": {"sign_word": "Sinal", "intro": {"screen": "Saque", "label": "Status", "status": "Processando pedido", "button": "Sacar via Pix", "block": "Saque bloqueado", "block_at": "não"},
                      "signs": [{"kind": "modal", "screen": "Saque", "text": "Para liberar o saque, faça um novo depósito", "button": "Depositar"},
                                {"kind": "notes", "screen": "Promoções", "label": "Oferta", "text": "Termina hoje", "button": "Quero o bônus",
                                 "notes": [["Bônus liberado!", "Só para você"], ["Bônus em dobro!", "Últimos minutos"], ["Ganho garantido!", "Entre agora"]]},
                                {"kind": "form", "screen": "Quem somos", "fields": ["Empresa", "CNPJ", "Endereço", "Telefone"]}],
                      "sheet": ["Pede novo depósito", "Bônus com pressa", "Sem empresa"], "stamp": "SAIA", "stamp_at": "deposite"},
            "question": "Já aconteceu com você?", "pin": "Atualizações sobre o tema", "cover": "Site\nfalso?"}},
    "chat": {
        "name": "Переписка", "hint": "диалог с мошенником на экране", "need_source": False, "footage": "hand holding phone night",
        "who": ["n", "a", "b", "a", "n", "b", "a", "n", "n", "n"],
        "roles": ["narrador: gancho curto", "golpista: oferta", "vítima: reação", "golpista: o pedido (com highlight)", "narrador: é aqui que o golpe acontece (dizer o nome do golpe)", "vítima: dúvida",
                  "golpista: pressa", "narrador: a regra", "narrador: três ações", "narrador: pergunta + pedir comentário"],
        "slots": "highlight: trecho EXATO da linha 3. stamp: 1 palavra. rule_mark: trecho EXATO de rule. actions: 3 itens; do=false é proibição, do=true é o que fazer; at: palavra da linha 8. "
                 "Falas do chat curtas, até 9 palavras. Nada de bancos, marcas ou pessoas reais.",
        "example": {
            "lines": ["Recebeu uma mensagem assim? Cuidado.", "Oi! O seu saldo da bet foi liberado.", "Sério? Como eu recebo?", "É só pagar uma taxa pelo Pix.", "Pronto. É aqui que o golpe do Pix acontece.",
                      "Mas por que eu preciso pagar?", "É rápido, só vale hoje!", "Quem devolve o seu dinheiro não cobra taxa.", "Nunca pague, nunca mande documentos e bloqueie o contato.",
                      "Já recebeu uma dessas? Conte nos comentários."],
            "slots": {"contact": "Número desconhecido", "notification": "Seu saldo foi liberado", "highlight": "taxa pelo Pix", "stamp": "GOLPE", "rule": "Quem devolve não cobra taxa", "rule_mark": "não cobra",
                      "actions": [{"text": "Não pague", "do": False, "at": "pague"}, {"text": "Não mande documentos", "do": False, "at": "mande"}, {"text": "Bloqueie o contato", "do": True, "at": "bloqueie"}],
                      "cover_a": "Seu saldo foi liberado", "cover_b": "Sério? Como recebo?"},
            "question": "Já recebeu uma dessas?", "pin": "O que fazer se você já pagou", "cover": "Não responda"}},
    "mito": {
        "name": "Миф или правда", "hint": "разбор мифа с простым расчётом", "need_source": False, "footage": "roulette wheel",
        "roles": ["o mito em forma de pergunta, com a palavra-chave", "\"Não. Isso é mito.\"", "o que parece verdade: os dois lados", "o detalhe que muda tudo", "o total", "o número real",
                  "por que isso importa (de onde sai o lucro da casa)", "pergunta ao espectador + pedir comentário"],
        "slots": "claim curto. chips: os 2 lados, ditos na linha 0. groups: 2 lados; cells = lista de até 18 números ou [] e então text; at: palavra da linha 2. extra: o detalhe. parts: 2-3 parcelas cuja soma é total. "
                 "real: from/to numéricos (vírgula decimal), bar_from/bar_to 0..1. Toda conta tem de estar matematicamente certa. Nunca ensinar a ganhar nem prometer resultado.",
        "example": {
            "lines": ["No jogo da roleta, vermelho ou preto dá 50%?", "Não. Isso é mito.", "Olha só: são 18 vermelhos e 18 pretos. Parece igual.", "Só que existe mais um número: o zero, verde.",
                      "No total, são 37 casas.", "A sua chance real é de 48,6%.", "Parece pouco, mas é daí que sai o lucro do cassino.", "Você sabia do zero? Conte nos comentários."],
            "slots": {"claim": "50%", "chips": ["VERMELHO", "PRETO"], "stamp": "MITO",
                      "groups": [{"total": "18", "cells": [1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36], "at": "vermelhos"},
                                 {"total": "18", "cells": [2, 4, 6, 8, 10, 11, 13, 15, 17, 20, 22, 24, 26, 28, 29, 31, 33, 35], "at": "pretos"}],
                      "groups_sign": "=", "extra": {"value": "0", "at": "zero"}, "parts": ["18", "18", "1"], "total": "37",
                      "real": {"from": "50,0", "to": "48,6", "suffix": "%", "left": "Você: 18 casas", "right": "Contra: 19", "bar_from": .5, "bar_to": .4865},
                      "house": {"label": "Fica com a casa, em média", "value": "2,7%", "at": "lucro"}},
            "question": "Você sabia do zero?", "pin": "Mais mitos explicados", "cover": "Vermelho\nou preto?"}},
    "poker": {
        "name": "Что бы ты сделал?", "hint": "покерная раздача с выбором и таймером", "need_source": False, "footage": "poker player chips",
        "pause": {4: 2.0},
        "roles": ["quais são as suas cartas + \"Pagaria essa aposta?\"", "o flop, na ordem, e que você está na frente", "a carta do turn", "a carta do river e o perigo na mesa",
                  "\"O adversário aposta tudo. Você paga ou desiste?\"", "o que o adversário tinha e a mão dele", "por que essa mão ganhou", "pergunta ao espectador + pedir comentário"],
        "slots": "Os cards já estão prontos: devolva slots = {}. Use só os fatos da mão, sem mudar nenhuma carta. Fichas de jogo, nunca dinheiro. Nada de sites ou promessas de ganho.",
        "example": {
            "lines": ["Você tem dois ases. Pagaria essa aposta?", "A mesa traz rei, nove e quatro. Você está na frente.", "Vem um dois de espadas.", "E agora, um sete. São quatro espadas na mesa.",
                      "O adversário aposta tudo. Você paga ou desiste?", "Ele tinha uma dama de espadas. É flush.", "Com quatro espadas na mesa, basta mais uma para vencer os seus ases.",
                      "O que você faria? Conte nos comentários."],
            "slots": {"hero": ["Ah", "Ad"], "villain": ["Qs", "Qd"], "board": ["Ks", "9s", "4h", "2s", "7s"], "win_cards": ["Ks", "9s", "2s", "7s", "Qs"], "win_label": "Flush", "lose_cards": ["Ah", "Ad"],
                      "lose_label": "Par de ases", "villain_label": "Flush", "threat": [0, 1, 3, 4], "threat_label": "4 espadas na mesa", "lead": "Você na frente", "pots": [200, 400, 800, 1600],
                      "bet_label": "ALL-IN: 800 fichas"},
            "question": "O que você faria?", "pin": "Resposta e nova mão", "cover": "Você\npagaria?"}},
}

TEMPLATES.update(MORE)

CHANNELS = [
    {"name": "Apostas no Brasil Notícias", "colors": ["#FF7A6E", "#FFB03A", "#FF6FA5"], "voice": "", "voice2": "", "voice3": "", "templates": ["cifra", "urgente", "mapa", "linha", "antes"]},
    {"name": "Casas de Apostas: Alerta", "colors": ["#7ED957", "#FFD23F", "#4FD8C4"], "voice": "", "voice2": "", "voice3": "", "templates": ["cheklist", "chat", "falso", "msg", "boato"]},
    {"name": "Cassino Sem Segredo", "colors": ["#FF8FC7", "#B79CFF", "#6FC8FF"], "voice": "", "voice2": "", "voice3": "", "templates": ["mito", "poker", "derrete", "expect", "cem"]},
]
DIMS = ["#0a0c10", "#0b1a33", "#1d0b1f", "#08211c"]

# ---------------------------------------------------------------- автовыпуск
# ключи с объёмом vidIQ (Бразилия, 23.12.2026) — ИИ берёт главный ключ отсюда
KEYS_NEWS = "apostas no brasil (480 mil), casas de apostas (565 mil), bets brasil (135 mil), sites de apostas (291 mil), apostas esportivas (285 mil), stf (494 mil), influenciadores (157 mil), bets no brasil (106 mil)"
KEYS_STATIC = ("casas de apostas (565 mil), casa de aposta (627 mil), site de apostas (150 mil), sites de apostas (291 mil), apostas esportivas (285 mil), cassino (567 mil), "
               "roleta (385 mil), aviator (596 mil), spaceman (348 mil), gates of olympus (347 mil), tigrinho (225 mil), fortune tiger (144 mil)")


def _volumes():
    import re
    return {k.strip().lower(): int(v) for k, v in re.findall(r"([^,(]+)\((\d+) mil\)", KEYS_NEWS + ", " + KEYS_STATIC)}


VOLUME = _volumes()      # ключ → тысяч запросов в месяц

# запас постоянных тем: шаблон → (тема, ключи)
IDEAS = {
    "cheklist": [
        ("Три признака, что сайт не отдаст выигрыш", "sites de apostas, casas de apostas"), ("Как отличить поддельное приложение ставок от настоящего", "casas de apostas, site de apostas"),
        ("Три признака поддельной поддержки в мессенджере", "casas de apostas, casa de aposta"), ("Когда бонус превращается в ловушку: три условия мелким шрифтом", "casa de aposta, site de apostas"),
        ("Три признака, что пора остановиться и сделать паузу", "apostas esportivas, casas de apostas"), ("Что проверить, если сайт просит фото документов", "sites de apostas, casa de aposta"),
        ("Три признака группы с «гарантированными» сигналами", "apostas esportivas, tigrinho"), ("Что сохранить как доказательство, если деньги зависли", "casas de apostas, sites de apostas"),
        ("Три признака поддельной рекламы с известным лицом", "casas de apostas, tigrinho"), ("Как защитить аккаунт и Pix: три простых действия", "casa de aposta, casas de apostas")],
    "chat": [
        ("Мошенник просит комиссию, чтобы вернуть деньги со ставок", "casas de apostas, golpe do pix"), ("«Менеджер» предлагает удвоить депозит", "casa de aposta, casas de apostas"),
        ("Продавец «платных прогнозов» обещает гарантию", "apostas esportivas, casas de apostas"), ("Просят код из SMS, чтобы «подтвердить вывод»", "casas de apostas, site de apostas"),
        ("Предлагают сдать свой счёт в аренду за процент", "casas de apostas, sites de apostas"), ("Робот, который «знает», когда автомат даст выигрыш", "tigrinho, fortune tiger"),
        ("Фальшивая поддержка просит установить приложение", "casa de aposta, site de apostas"), ("«Вы выиграли приз», но сначала заплатите налог", "casas de apostas, tigrinho")],
    "mito": [
        ("Рулетка: красное или чёрное — это не 50 на 50, есть ноль (18+18+1=37)", "roleta, cassino"), ("Рулетка: дюжина закрывает треть поля, но шанс 12 из 37, а не 33,3%", "roleta, cassino"),
        ("Рулетка с двумя нулями: 38 ячеек вместо 37, шанс на цвет 18 из 38", "roleta, cassino"), ("После пяти красных подряд чёрное не становится вероятнее: снова 18 из 37", "roleta, cassino"),
        ("Две кости: сумма 7 выпадает чаще остальных, 6 вариантов из 36", "cassino, roleta"), ("Одно число в рулетке: платят 35 к 1, а ячеек 37", "roleta, cassino"),
        ("Чёт и нечет в рулетке: ноль не относится ни к тем, ни к другим", "roleta, cassino"), ("Карта из колоды: шанс вытянуть туза 4 из 52, а не «один из десяти»", "cassino, roleta")],
    "falso": [
        ("Две службы поддержки: какая мошенническая", "casas de apostas, casa de aposta"), ("Два чека Pix: какой поддельный", "sites de apostas, casas de apostas"),
        ("Две страницы возврата денег: где ловушка", "casas de apostas, site de apostas"), ("Два профиля в мессенджере: кто мошенник", "casa de aposta, tigrinho"), ("Два приложения: какое украдёт данные", "casas de apostas, tigrinho")],
    "msg": [
        ("SMS «у вас есть деньги на счету ставок»", "casas de apostas, site de apostas"), ("Письмо «ваш аккаунт заблокируют сегодня»", "casa de aposta, casas de apostas"), ("Сообщение «верните налог с выигрыша»", "sites de apostas, casas de apostas"),
        ("Приглашение в закрытую группу с сигналами", "apostas esportivas, tigrinho"), ("«Вакансия»: ставить чужими деньгами за процент", "casas de apostas, apostas esportivas")],
    "boato": [
        ("Есть ли час, когда игра платит больше; помогает ли скриншот", "tigrinho, casas de apostas"), ("Замочек в адресе значит, что сайт честный; двухфакторная защита помогает", "site de apostas, casas de apostas"),
        ("Код из SMS можно сказать поддержке; поддержка не просит пароль", "casa de aposta, casas de apostas"), ("Много подписчиков значит, что не обманут; отзывы можно купить", "casas de apostas, sites de apostas")],
    "derrete": [
        ("Рулетка с одним нулём: 100 фишек, 1000 и 3000 вращений (2,7%)", "roleta, cassino"), ("Рулетка с двумя нулями: 100 фишек, 500 и 1500 вращений (5,26%)", "roleta, cassino"),
        ("Aviator: 100 фишек, 1000 и 3000 раундов, доля казино 3%", "aviator, cassino"), ("Spaceman: 100 фишек, 1000 и 2000 раундов, доля казино 3,5%", "spaceman, cassino"),
        ("200 фишек по одной за вращение: что останется через 5000 (2,7%)", "cassino, roleta"), ("Ставка 2 фишки вместо одной: деньги тают вдвое быстрее (2,7%)", "roleta, cassino")],
    "expect": [
        ("Удвоение ставки: после 7 проигрышей нужно 128 фишек (64×2)", "cassino, roleta"), ("«Почти выиграл» ничего не значит: снова 18 из 37 (18÷37)", "roleta, cassino"),
        ("Aviator: удваивать ставку после проигрыша — после 6 подряд нужно 64 фишки (32×2)", "aviator, cassino"), ("Spaceman: «сейчас точно взлетит» — раунды не помнят прошлых (32×2)", "spaceman, cassino"),
        ("Закрыл две дюжины и всё равно проигрывает: 13 из 37 (13÷37)", "roleta, cassino"), ("Одно число: платят 35 к 1, а шанс 1 из 37 (1÷37)", "roleta, cassino")],
    "cem": [
        ("Одно число в рулетке: 1 из 37, около 3 из 100", "roleta, cassino"), ("Цвет в рулетке: 18 из 37, около 49 из 100", "roleta, cassino"), ("Дюжина: 12 из 37, около 32 из 100", "roleta, cassino"),
        ("Дубль на двух костях: 6 из 36, около 17 из 100", "cassino, roleta"), ("Туз из колоды: 4 из 52, около 8 из 100", "cassino, roleta")],
    "poker": [("Раздача: программа сдаёт новую руку сама", "cassino, poker")],
}
