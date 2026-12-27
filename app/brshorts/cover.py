"""Превью ролика: рисует OpenAI, вшивается последним кадром. Нет ключа или денег — простое превью рисует сама программа."""
import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from clipper.utils import log, run

KNOWN = ("gpt-image-2.6-sunburst", "gpt-image-2.5-sunburst", "gpt-image-2")   # если список моделей не ответил
PROMPT = """{kind} for a Brazilian channel about betting and casino safety news. Photorealistic, cinematic, dramatic light, one clear subject, strong contrast, accent color {accent}.
Scene: {scene}
Huge bold sans-serif headline, perfectly readable on a phone, written EXACTLY like this in Brazilian Portuguese, with all accents: "{text}"
The WHOLE headline must fit inside the frame: every line at most 80% of the image width, empty margin of at least 10% on the left and right. Break it into more lines rather than make it wider. Keep the subject inside the central area.
Strictly no other text anywhere: no digits, no currency signs or amounts, no logos, no brand names, no watermarks. People must be generic and not resemble anyone real."""


def _api(path, key, body=None, timeout=300):
    req = urllib.request.Request("https://api.openai.com/v1/" + path, data=json.dumps(body).encode() if body else None, method="POST" if body else "GET",
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode())["error"]["message"]
        except Exception:
            msg = str(e)
        if re.search(r"billing|quota|credit|insufficient", msg, re.I):
            msg = "закончились деньги на балансе OpenAI"
        elif re.search(r"verif", msg, re.I):
            msg = "OpenAI просит подтвердить организацию: platform.openai.com → Settings → Organization → Verify"
        elif e.code == 401:
            msg = "ключ OpenAI не подошёл"
        raise RuntimeError(msg[:200]) from None
    except Exception as e:
        raise RuntimeError(f"OpenAI не ответил ({type(e).__name__})") from None


def models(key):
    """Доступные на ключе модели картинок, новые сначала."""
    try:
        ids = [m["id"] for m in _api("models", key, timeout=40)["data"]]
    except RuntimeError as e:
        if "ключ" in str(e):
            raise
        return list(KNOWN)
    got = []
    for i in ids:
        m = re.fullmatch(r"gpt-image-(\d+)(?:\.(\d+))?(?:-(sunburst|flare))?", i)
        if m and (int(m[1]), int(m[2] or 0)) >= (2, 0):
            got.append(((int(m[1]), int(m[2] or 0), m[3] == "sunburst"), i))
    return [i for _, i in sorted(got, reverse=True)][:3] or list(KNOWN)


def _seen(png, api_key, model):
    """Что написано на картинке — глазами Claude. None, если проверить не вышло."""
    try:
        import anthropic
        r = anthropic.Anthropic(api_key=api_key).messages.create(model=model, max_tokens=1500, messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(png).decode()}},
            {"type": "text", "text": "Copie todo o texto visível nesta imagem, letra por letra, em uma linha. Se não houver, responda VAZIO. Se alguma letra encosta na borda da imagem ou está cortada por ela, acrescente no fim a palavra CORTADO. Só o texto."}]}])
        return "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()
    except Exception:
        return None


def _letters(s):
    return re.sub(r"[^a-zà-ü0-9$]", "", s.lower())


def fit(src, out, size=(1080, 1920)):
    """Картинка целиком в кадре. Другие пропорции не обрезаем: края дополняет размытое продолжение той же картинки."""
    w, h = size
    run(["ffmpeg", "-v", "error", "-y", "-i", src, "-filter_complex",
         f"[0:v]split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},gblur=sigma=45,eq=brightness=-0.06[bg];"
         f"[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2", "-frames:v", "1", "-q:v", "2", out])


def _paint(key, prompt, tall, out, size, only=None, quality="high"):
    """Одна картинка от новейшей доступной модели, сразу в пропорциях ролика. Возвращает имя модели."""
    err = "не получилось"
    for m in [only] if only else models(key):
        for sz in ("1008x1792", "1024x1536") if tall else ("1792x1008", "1536x1024"):
            try:
                d = _api("images/generations", key, {"model": m, "prompt": prompt, "size": sz, "quality": "medium" if m == "gpt-image-2" else quality, "n": 1})
            except RuntimeError as e:
                err = str(e)
                if re.search(r"\bsize\b|resolution|dimension", err, re.I):
                    continue        # модель не знает этот размер — берём стандартный
                if re.search(r"model|not found|does not exist|access", err, re.I):
                    break
                raise
            with open(out + ".png", "wb") as f:
                f.write(base64.b64decode(d["data"][0]["b64_json"]))
            fit(out + ".png", out, size)
            os.remove(out + ".png")
            return m
    raise RuntimeError(err)


def draw(text, scene, accent, out, key, api_key="", model="", size=(1080, 1920)):
    """Рисует превью в out (jpg). Проверяет надпись: ошибка в слове, цифры или обрезанный край — рисует ещё раз."""
    text = re.sub(r"-\s*\n\s*", "", text).replace("\n", " ").strip()
    tall, used = size[1] > size[0], None
    prompt = PROMPT.format(kind="Vertical 9:16 YouTube Shorts cover" if tall else "Horizontal 16:9 YouTube thumbnail", accent=accent, scene=scene, text=text)
    err = "не получилось"
    for n in range(2):
        used = _paint(key, prompt, tall, out, size, used)
        if not api_key:
            return out
        with open(out, "rb") as f:
            seen = _seen(f.read(), api_key, model)
        if seen is None or (_letters(text) in _letters(seen) and not re.search(r"\d|\$|CORTADO", seen)):
            return out
        err = f"надпись вышла с ошибкой: «{seen[:60]}»"
        log(f"Превью, попытка {n + 1}: {err}")
    os.remove(out)
    raise RuntimeError(err)


def backdrop(scene, out, key):
    """Фон ролика, когда подходящего видео не нашлось: спокойная картинка по теме, без надписей."""
    _paint(key, f"""Vertical 9:16 photorealistic background photo for a Brazilian news Short. Real documentary look, natural materials, moody low light, cinematic depth, wide enough to read as a place, one clear subject in the middle.
Scene: {scene}
Strictly no text, letters, digits, logos, brand names, flags of other countries or watermarks. Not a cartoon, not 3D render, not an illustration. People only from behind or out of focus.""", True, out, (1080, 1920), quality="medium")
    return out


RULES = """O vídeo vai para o público do Brasil. Aprove SOMENTE filmagem real em que a ligação com o assunto fica clara para quem assiste sem som. Na dúvida, recuse.
Recuse sempre: desenho, 3D, brinquedo, animação; tela com texto, logotipo ou marca; cidade, bandeira, uniforme, dinheiro, placa, táxi ou letreiro reconhecível de OUTRO país (Tóquio, Seul, Nova York, Las Vegas etc.); criptomoeda, bitcoin ou gráfico de bolsa quando o assunto não é esse; clima alegre em assunto sério; pessoa olhando ou acenando para a câmera como em anúncio; imagem genérica sem relação, escura demais ou parada como uma foto.
Se o editor fez um pedido sobre a imagem, ele vale mais que o seu gosto. Prefira vídeos bem diferentes entre si: eles vão se alternar na tela. Se nenhum servir, lista vazia."""


def _ok(body, api_key, model):
    import anthropic
    r = anthropic.Anthropic(api_key=api_key).messages.create(model=model, max_tokens=3000, messages=[{"role": "user", "content": body}])
    m = re.search(r'"ok"\s*:\s*\[([\d,\s]*)\]', "".join(b.text for b in r.content if getattr(b, "type", "") == "text"))
    if not m:
        raise RuntimeError("нет ответа")
    return list(dict.fromkeys(int(i) for i in re.findall(r"\d+", m[1])))


def _pic(jpg):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(jpg).decode()}}


def vet(videos, about, api_key, model):
    """Второй, строгий просмотр: кадры из начала, середины и конца каждого видео. → id подходящих, лучшие первыми. videos: [(id, [jpg])]"""
    body = []
    for i, (_, fr) in enumerate(videos):
        body += [{"type": "text", "text": f"Vídeo {i} (começo, meio e fim):"}] + [_pic(j) for j in fr]
    body.append({"type": "text", "text": f"""Confira os vídeos de fundo antes de entrarem neste Short brasileiro:
{about}

{RULES}
Um único quadro ruim já elimina o vídeo.
Responda só com JSON: {{"ok": [números, do melhor para o pior]}}"""})
    return [videos[i][0] for i in _ok(body, api_key, model) if i < len(videos)]


def choose(cands, about, api_key, model):
    """Смотрит на кадры видео глазами Claude. → id подходящих, лучшие первыми. cands: [(id, байты jpg)]."""
    body = []
    for i, (_, jpg) in enumerate(cands):
        body += [{"type": "text", "text": f"Imagem {i}:"}, _pic(jpg)]
    body.append({"type": "text", "text": f"""São quadros de vídeos de banco de imagens. Escolha os que servem de fundo para este Short brasileiro:
{about}

{RULES}
Responda só com JSON: {{"ok": [números, do melhor para o pior]}}"""})
    return [cands[i][0] for i in _ok(body, api_key, model) if i < len(cands)]


def simple(text, bg, accent, work, out, size=(1080, 1920)):
    """Запасное превью: кадр фона и крупная надпись."""
    from . import shot
    w, h = size
    fs = int(min(w, h) * .16)
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "ab.woff2")
    url = lambda p: "file:///" + urllib.parse.quote(os.path.abspath(p).replace("\\", "/").lstrip("/"), safe="/:")
    esc = text.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>")
    page = os.path.join(work, "cover.html")
    with open(page, "w", encoding="utf-8") as f:
        f.write(f'''<!doctype html><meta charset="utf-8"><style>@font-face{{font-family:AB;src:url("{url(here)}")}}*{{margin:0}}body{{width:{w}px;height:{h}px;overflow:hidden;background:#0f1216 url("{url(bg)}") center/cover}}
i{{position:absolute;inset:0;background:rgba(8,10,14,.45)}}div{{position:absolute;left:6%;right:6%;top:18%;font:{fs}px/1.06 AB;letter-spacing:-.02em;color:#fff;text-shadow:0 8px 40px #000;border-left:{fs // 7}px solid {accent};padding-left:{fs // 3}px}}</style>
<i></i><div id="t">{esc}</div><script>document.fonts.load("50px AB").then(()=>{{const t=document.getElementById("t");let s={fs};while(s>30&&(t.scrollWidth>t.clientWidth||t.offsetHeight>{int(h * .7)})){{s*=.95;t.style.fontSize=s+"px"}}
window.__frame=()=>1;window.__ready=true}})</script>''')
    p = shot.Page(url(page), size)
    try:
        with open(out, "wb") as f:
            f.write(p.frame(0, None))
    finally:
        p.close()
    return out
