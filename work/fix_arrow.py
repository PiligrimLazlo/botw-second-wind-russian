#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fix_arrow.py — заменяет символ-маркер «⏎» (U+23CE) из дампа на JSON-escape ``\\n``.

Страховка на случай, если маркер переноса случайно скопирован из
``work/dNNN.txt`` в файл перевода.

    python work/fix_arrow.py translations/ru_034.json
"""

import io
import sys

MARK = u"\u23ce"


def main(argv):
    if len(argv) < 2:
        print("usage: python work/fix_arrow.py <файл.json>")
        return 2
    for path in argv[1:]:
        with io.open(path, encoding="utf-8") as f:
            text = f.read()
        n = text.count(MARK)
        if n:
            text = text.replace(MARK, "\\n")
            with io.open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        print("{}: заменено {}".format(path, n))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
