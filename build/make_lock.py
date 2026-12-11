"""Пересоздаёт build/requirements-win.lock из requirements.txt.

Запускать после любого изменения requirements.txt (нужен обычный Python 3.10+ с pip):

    python build/make_lock.py

Скрипт скачивает колёса для Windows x64 / Python 3.12 во временную папку и записывает
их sha256. Сборка (build_portable.ps1) ставит библиотеки строго по этим хешам.
"""
import hashlib
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
REQ = ROOT / "requirements.txt"
LOCK = ROOT / "build" / "requirements-win.lock"


def norm(name):
    return re.sub(r"[-_.]+", "_", name).lower()


def main():
    reqs = [l.strip() for l in REQ.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    for r in reqs:
        if "==" not in r:
            sys.exit(f"В requirements.txt у каждой библиотеки должна быть точная версия (имя==версия): {r}")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.check_call([
            sys.executable, "-m", "pip", "download", "-q", "-r", str(REQ), "-d", tmp,
            "--platform", "win_amd64", "--python-version", "3.12", "--implementation", "cp",
            "--abi", "cp312", "--only-binary=:all:", "--no-deps",
        ])
        wheels = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in pathlib.Path(tmp).glob("*.whl")}
    out = [
        "# Автоматически сгенерировано из requirements.txt: точные версии и sha256 колёс для Windows x64 / Python 3.12.",
        "# Используется build/build_portable.ps1 (pip --require-hashes). Обновлять вместе с requirements.txt.",
        "",
    ]
    for r in reqs:
        name, ver = r.split("==")
        match = [w for w in wheels if norm(w.split("-")[0]) == norm(name) and w.split("-")[1] == ver]
        if len(match) != 1:
            sys.exit(f"Не нашёл колесо для {r}: {match}")
        out.append(f"{r} \\\n    --hash=sha256:{wheels[match[0]]}")
    LOCK.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    print(f"Записано {len(reqs)} библиотек в {LOCK.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
