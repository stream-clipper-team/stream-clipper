"""Рендер шаблона: страница открывается в установленном Chrome/Edge без окна, каждый кадр снимается и сразу уходит в ffmpeg."""
import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request

from clipper.utils import check_cancel, popen

FPS = 30


def find_browser():
    cands = []
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            cands.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
            cands.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    for n in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        if shutil.which(n):
            cands.append(shutil.which(n))
    return next((c for c in cands if os.path.isfile(c)), None)


class Page:
    """Одна страница браузера, управление по DevTools."""

    def __init__(self, url, size=(1080, 1920)):
        import websocket
        br = find_browser()
        if not br:
            raise RuntimeError("Для шаблонов нужен Google Chrome или Microsoft Edge — установи любой из них")
        self.prof = tempfile.mkdtemp(prefix="brs_")
        args = [br, "--headless=new", "--remote-debugging-port=0", "--remote-allow-origins=*", f"--user-data-dir={self.prof}",
                "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--mute-audio", "--hide-scrollbars",
                "--force-device-scale-factor=1", f"--window-size={size[0]},{size[1]}", "--allow-file-access-from-files", "about:blank"]
        if os.name != "nt" and os.geteuid() == 0:
            args.insert(1, "--no-sandbox")
        self.proc = popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.ws, self.n = None, 0
        try:
            pf, t0 = os.path.join(self.prof, "DevToolsActivePort"), time.time()
            while True:
                try:
                    port = open(pf).read().split()[0]
                    break
                except (OSError, IndexError):
                    if time.time() - t0 > 40 or self.proc.poll() is not None:
                        raise RuntimeError("Браузер не запустился для рендера")
                    time.sleep(.1)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            tabs = json.loads(opener.open(f"http://127.0.0.1:{port}/json", timeout=15).read())
            tab = next(t for t in tabs if t.get("type") == "page")
            self.ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=90, http_no_proxy=["127.0.0.1"])
            self.cmd("Page.enable")
            self.cmd("Emulation.setDeviceMetricsOverride", width=size[0], height=size[1], deviceScaleFactor=1, mobile=False)
            self.cmd("Page.navigate", url=url)
            t0 = time.time()
            while True:
                st = self.js("window.__err?'!'+window.__err:(window.__ready?'ok':'')")
                if st == "ok":
                    break
                if st or time.time() - t0 > 40:
                    raise RuntimeError("Шаблон не собрался: " + (st or "страница не загрузилась")[:400])
                time.sleep(.1)
        except BaseException:
            self.close()
            raise

    def cmd(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error'].get('message')}")
                return m.get("result") or {}

    def js(self, code):
        r = self.cmd("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if r.get("exceptionDetails"):
            raise RuntimeError("Ошибка в шаблоне: " + str(r["exceptionDetails"])[:400])
        return (r.get("result") or {}).get("value")

    def frame(self, t, bg):
        self.js(f"window.__frame({t:.4f},{json.dumps(bg)})")
        return base64.b64decode(self.cmd("Page.captureScreenshot", format="jpeg", quality=93, optimizeForSpeed=True)["data"])

    def close(self):
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        try:
            self.proc.kill()
            self.proc.wait(10)
        except Exception:
            pass
        shutil.rmtree(self.prof, ignore_errors=True)


def bg_name(i, count):
    """Фон короче ролика — идёт вперёд и назад, без рывка на стыке."""
    if count < 2:
        return "bg/00001.jpg"
    k = i % (2 * count - 2)
    return f"bg/{(k if k < count else 2 * count - 2 - k) + 1:05d}.jpg"


def render(page, dur, bg_count, out, progress=lambda p: None):
    total = int(round(dur * FPS))
    p = popen(["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "pipe:0",
               "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
               "-crf", "18", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", out],
              stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(total):
            check_cancel()
            p.stdin.write(page.frame(i / FPS, bg_name(i, bg_count)))
            if i % 15 == 0:
                progress(i / total)
        p.stdin.close()
        err = p.stderr.read().decode("utf-8", "ignore")
        if p.wait() != 0:
            raise RuntimeError("ffmpeg: " + err[-400:])
    except BaseException:
        try:
            p.kill()
        except Exception:
            pass
        raise
