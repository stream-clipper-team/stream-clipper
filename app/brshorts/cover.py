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
Keep the headline and the subject inside the central area, away from the edges.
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
            {"type": "text", "text": "Copie todo o texto visível nesta imagem, letra por letra, em uma linha. Se não houver, responda VAZIO. Só o texto."}]}])
        return "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()
    except Exception:
        return None


def _letters(s):
    return re.sub(r"[^a-zà-ü0-9$]", "", s.lower())


def draw(text, scene, accent, out, key, api_key="", model="", size=(1080, 1920)):
    """Рисует превью в out (jpg). Проверяет надпись: ошибка в слове или цифры — рисует ещё раз."""
    text = re.sub(r"-\s*\n\s*", "", text).replace("\n", " ").strip()
    tall = size[1] > size[0]
    prompt = PROMPT.format(kind="Vertical 9:16 YouTube Shorts cover" if tall else "Horizontal 16:9 YouTube thumbnail", accent=accent, scene=scene, text=text)
    err = "не получилось"
    for n in range(2):
        d = None
        for m in models(key) if n == 0 else [used]:
            try:
                d = _api("images/generations", key, {"model": m, "prompt": prompt, "size": "1024x1536" if tall else "1536x1024", "quality": "medium" if m == "gpt-image-2" else "high", "n": 1})
                used = m
                break
            except RuntimeError as e:
                err = str(e)
                if not re.search(r"model|not found|does not exist|access", err, re.I):
                    raise
        if not d:
            raise RuntimeError(err)
        with open(out + ".png", "wb") as f:
            f.write(base64.b64decode(d["data"][0]["b64_json"]))
        w, h = size
        run(["ffmpeg", "-v", "error", "-y", "-i", out + ".png", "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", "-frames:v", "1", "-q:v", "2", out])
        os.remove(out + ".png")
        if not api_key:
            return out
        with open(out, "rb") as f:
            seen = _seen(f.read(), api_key, model)
        if seen is None or (_letters(text) in _letters(seen) and not re.search(r"\d|\$", seen)):
            return out
        err = f"надпись вышла с ошибкой: «{seen[:60]}»"
        log(f"Превью, попытка {n + 1}: {err}")
    os.remove(out)
    raise RuntimeError(err)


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
