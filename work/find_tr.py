#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""find_tr.py — найти, как уже переведён фрагмент оригинала.

    python work/find_tr.py "Rustic Superb Soup" "Fortified Pumpkin"

Ищет подстроку (без учёта регистра) в текстовых узлах ``to_translate/*.json``
и печатает рядом соответствующий русский текст из ``translations/ru_NNN.json``
(тот же чанк, та же запись, тот же текстовый узел). Результат пишется в
``work/find_hits.txt`` (UTF-8) и в stdout.

Скрипт только читает файлы — его можно запускать сколько угодно раз.
"""

import glob
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "to_translate")
TR = os.path.join(ROOT, "translations")
OUT = os.path.join(ROOT, "work", "find_hits.txt")
LIMIT = 6


def texts(rec):
    return [n["text"] for n in rec.get("contents", [])
            if isinstance(n, dict) and "text" in n]


def overlay_values(name, idx):
    path = os.path.join(TR, "ru_" + name[6:])
    if not os.path.isfile(path):
        return None
    with io.open(path, encoding="utf-8") as f:
        data = json.load(f)
    if idx >= len(data):
        return None
    value = data[idx]
    return value if isinstance(value, list) else [value]


def main(argv):
    needles = [a.lower() for a in argv[1:]]
    if not needles:
        print("usage: python work/find_tr.py <фрагмент> [...]")
        return 2
    lines = []
    for path in sorted(glob.glob(os.path.join(SRC, "chunk_*.json"))):
        name = os.path.basename(path)
        with io.open(path, encoding="utf-8") as f:
            recs = json.load(f)
        for idx, rec in enumerate(recs):
            src_texts = texts(rec)
            hit = [t for t in src_texts
                   if any(n in t.lower() for n in needles)]
            if not hit:
                continue
            dst_texts = overlay_values(name, idx) or []
            lines.append(u"== {}#{} ({}:{})".format(
                name, idx + 1, rec.get("file"), rec.get("label")))
            for i, t in enumerate(src_texts):
                if t not in hit:
                    continue
                ru = dst_texts[i] if i < len(dst_texts) else u"(нет)"
                lines.append(u"   EN: {}".format(t.replace(u"\n", u"\\n")))
                lines.append(u"   RU: {}".format(ru.replace(u"\n", u"\\n")))
    lines.append(u"всего совпадений: {}".format(
        sum(1 for l in lines if l.startswith(u"== "))))
    text = u"\n".join(lines) + u"\n"
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("written {}".format(OUT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
