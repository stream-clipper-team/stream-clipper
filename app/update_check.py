"""Проверка обновлений: в фоне спрашивает GitHub, есть ли релиз новее текущей версии.

Любая ошибка (нет интернета, GitHub недоступен, лимит запросов) молча игнорируется:
программа работает как обычно, просто без плашки «Доступна новая версия».
"""
import json
import re
import threading
import urllib.request

from version import GITHUB_REPO, VERSION

LATEST_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"
TIMEOUT = 8  # секунд; проверка идёт в отдельном потоке и запуск не задерживает

# Результат проверки. Пустой словарь — обновлений нет или проверить не удалось.
update_info = {}


def parse_version(s):
    """'v1.2.3' → (1, 2, 3). Всё после первой не-цифровой части отбрасывается."""
    nums = []
    for part in str(s or "").strip().lstrip("vV").split("."):
        m = re.match(r"\d+", part)
        if not m:
            break
        nums.append(int(m.group()))
        if m.end() != len(part):
            break
    return tuple(nums)


def is_newer(remote, local=VERSION):
    a, b = parse_version(remote), parse_version(local)
    if not a:
        return False
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def _check():
    try:
        req = urllib.request.Request(LATEST_URL, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"StreamClipper/{VERSION}",
        })
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = json.loads(r.read().decode("utf-8"))
        tag = data.get("tag_name") or ""
        if data.get("draft") or data.get("prerelease") or not is_newer(tag):
            return
        url = data.get("html_url") or RELEASES_PAGE
        if not url.startswith("https://github.com/"):
            url = RELEASES_PAGE
        update_info.update({"version": tag.lstrip("vV"), "url": url})
        print(f"Доступна новая версия: {tag}")
    except Exception as e:  # без интернета и при любых сбоях — просто молчим
        print("Проверка обновлений не удалась:", repr(e))


def start():
    threading.Thread(target=_check, daemon=True, name="update-check").start()
