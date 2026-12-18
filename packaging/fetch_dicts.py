"""Скачать словари hunspell (en_US, ru_RU, uk_UA) из репозитория LibreOffice в ./dicts.

Нужны для сборок под Windows/macOS: там нет системных словарей hunspell.
Лицензии словарей кладутся рядом (README_*.txt, license.txt).
"""
import os
import sys
import urllib.request

BASE = "https://raw.githubusercontent.com/LibreOffice/dictionaries/master/"
FILES = {
    "en/en_US.aff": "en_US.aff", "en/en_US.dic": "en_US.dic",
    "en/README_en_US.txt": "README_en_US.txt", "en/license.txt": "license_en_US.txt",
    "ru_RU/ru_RU.aff": "ru_RU.aff", "ru_RU/ru_RU.dic": "ru_RU.dic",
    "ru_RU/README_ru_RU.txt": "README_ru_RU.txt",
    "uk_UA/uk_UA.aff": "uk_UA.aff", "uk_UA/uk_UA.dic": "uk_UA.dic",
    "uk_UA/README_uk_UA.txt": "README_uk_UA.txt",
}


def main(out="dicts"):
    os.makedirs(out, exist_ok=True)
    for src, dst in FILES.items():
        path = os.path.join(out, dst)
        if os.path.exists(path) and os.path.getsize(path) > 0:
            continue
        print("скачиваю", src)
        with urllib.request.urlopen(BASE + src, timeout=60) as r, open(path, "wb") as f:
            f.write(r.read())


if __name__ == "__main__":
    main(*sys.argv[1:])
