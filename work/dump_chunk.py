#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dump_chunk.py — компактный дамп чанка для чтения агентом.

Печатает по одной строке на запись:

    12<TAB>EventFlowMsg/Npc_X.msbt<TAB>Label<TAB>0«текст» 1«второй текст»

* ``\\n`` внутри текста экранируется как ``\\n`` (два символа), поэтому
  запись всегда занимает одну строку;
* номер в квадратных скобках перед текстом — индекс текстового узла
  (нужен, чтобы оверлей знал, сколько строк писать в массиве);
* управляющие узлы не печатаются совсем (их рендерит render_translated.py),
  но при наличии выводится флаг ``+Nctl`` в конце строки.

Запуск:
    python work/dump_chunk.py chunk_028            # в stdout
    python work/dump_chunk.py chunk_028 -o out.txt # в файл
"""

import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "to_translate")


def esc(text):
    """Реальные переводы строки — «⏎», литеральные обратные слэши — «\\\\».

    Так дамп отличает литерал ``\\n`` в данных от настоящего переноса:
    в дампе реальный перенос это «⏎», а литерал ``\\n`` выглядит как ``\\n``.
    """
    return text.replace("\r", "").replace("\\", "\\\\").replace("\n", u"\u23ce")


def dump(name):
    if not name.endswith(".json"):
        name += ".json"
    path = os.path.join(SRC, name)
    with io.open(path, encoding="utf-8") as f:
        recs = json.load(f)
    lines = []
    for idx, rec in enumerate(recs):
        contents = rec.get("contents", [])
        texts = [(i, n["text"]) for i, n in enumerate(contents)
                 if isinstance(n, dict) and "text" in n]
        ctl = len(contents) - len(texts)
        parts = ["{}«{}»".format(pos, esc(t)) for pos, t in texts]
        line = "{:2d}\t{}\t{}\t{}".format(
            idx, rec.get("file"), rec.get("label"), " ".join(parts))
        if ctl:
            line += "\t+{}ctl".format(ctl)
        lines.append(line)
    return u"\n".join(lines) + u"\n"


def main(argv):
    if len(argv) < 2:
        print("usage: python work/dump_chunk.py chunk_028 [-o file]")
        return 2
    text = dump(argv[1])
    if "-o" in argv:
        out = argv[argv.index("-o") + 1]
        with io.open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("written {}".format(out))
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
