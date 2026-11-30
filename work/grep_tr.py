#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""grep_tr.py — поиск терминов в готовых переводах (для единообразия).

    python work/grep_tr.py Какао рупия Слейт ш ...

Результат пишется в work/term_hits.txt (UTF-8), чтобы читать без проблем
с кодировкой консоли.
"""

import glob
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TR = os.path.join(ROOT, "translations")
OUT = os.path.join(ROOT, "work", "term_hits.txt")


def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, list):
        for item in obj:
            for s in strings(item):
                yield s


TERMS_FILE = os.path.join(ROOT, "work", "terms.txt")


def main(argv):
    terms = argv[1:]
    if not terms and os.path.isfile(TERMS_FILE):
        with io.open(TERMS_FILE, encoding="utf-8") as f:
            terms = [line.strip() for line in f if line.strip()]
    found = {}
    for path in sorted(glob.glob(os.path.join(TR, "ru_*.json"))):
        try:
            with io.open(path, encoding="utf-8") as f:
                data = json.load(f)
        except ValueError:
            continue
        name = os.path.basename(path)
        for s in strings(data):
            for t in terms:
                if t.lower() in s.lower():
                    found.setdefault(t, []).append(
                        (name, s.replace("\n", "\\n")[:110]))
    lines = []
    for t in terms:
        hits = found.get(t, [])
        lines.append(u"== {} ({}):".format(t, len(hits)))
        seen = set()
        shown = 0
        for name, s in hits:
            if s in seen:
                continue
            seen.add(s)
            lines.append(u"   {} | {}".format(name, s))
            shown += 1
            if shown >= 10:
                break
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(u"\n".join(lines) + u"\n")
    print("written {}".format(OUT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
