#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render_translated.py

Собирает файлы ``translated/chunk_NNN.json`` из:

* эталона ``to_translate/chunk_NNN.json`` (там лежат оригинальные теги и
  управляющие узлы), и
* «оверлея» перевода ``translations/ru_NNN.json`` — массива строк,
  выровненного по индексу с записями чанка.

Каждая запись чанка даёт один элемент оверлея. Если в записи несколько
текстовых узлов (``{"text": ...}``), элемент оверлея — массив строк в том же
порядке. Управляющие узлы (``{"control": ...}`` и любые другие) полностью
копируются из эталона, поэтому структура гарантированно сохраняется —
скрипт физически не может изменить теги.

Дополнительно (шаг «пометка нового контента»): к названиям НОВЫХ предметов,
оружия, брони и еды (``ActorType/*`` — содержимое ``ActorMsg``) и к заголовкам
НОВЫХ квестов (``QuestMsg/*``) с меткой ``*_Name`` и ``status`` не
``changed``/``modified`` в первый текстовый узел подставляется префикс
``[SW] ``. Метка ставится один раз (повторный запуск её не дублирует) и не
затрагивает теги: префикс — обычный текст, а ``\\n`` и ``{...}`` не меняются,
поэтому :mod:`validate_tags` остаётся зелёным.

При подстановке перевода выполняется нормализация текста: буквы ``ё``/``Ё``
заменяются на ``е``/``Е`` (в игровых шрифтах нет «ё»). Нормализуются только
значения ``text`` из оверлея — управляющие узлы и теги не затрагиваются,
поэтому :mod:`validate_tags` остаётся зелёным, а запуск идемпотентен.

Запуск:
    python render_translated.py              # собрать все готовые чанки
    python render_translated.py chunk_001    # только один чанк
    python render_translated.py --list       # что уже переведено
    python render_translated.py --no-sw-prefix   # без метки [SW]
"""

import argparse
import copy
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(ROOT, "to_translate")
TR_DIR = os.path.join(ROOT, "translations")
DST_DIR = os.path.join(ROOT, "translated")

# ---------------------------------------------------------------------------
# метка нового контента мода
# ---------------------------------------------------------------------------
SW_PREFIX = "[SW] "
SW_NAME_SUFFIX = "_Name"
# ActorMsg (ActorType/*) — предметы, оружие, броня, еда; QuestMsg/* — квесты
SW_FILE_PREFIXES = ("ActorType/", "ActorMsg/", "QuestMsg/")
# статусы, при которых запись существует в ванили и метку не получает
SW_SKIP_STATUS = ("modified", "changed")


def needs_sw_prefix(rec):
    """Нужна ли записи метка ``[SW] ``: новое название предмета или квеста."""
    label = rec.get("label") or ""
    if not label.endswith(SW_NAME_SUFFIX):
        return False
    if (rec.get("status") or "") in SW_SKIP_STATUS:
        return False
    file_name = rec.get("file") or ""
    return file_name.startswith(SW_FILE_PREFIXES)


def apply_sw_prefix(rec):
    """Ставит ``[SW] `` в первый текстовый узел записи (идемпотентно)."""
    for node in rec.get("contents", []):
        if isinstance(node, dict) and "text" in node:
            text = node["text"]
            if not isinstance(text, str) or text.startswith(SW_PREFIX):
                return False
            node["text"] = SW_PREFIX + text
            return True
    return False


# ---------------------------------------------------------------------------
# нормализация текста перевода
# ---------------------------------------------------------------------------
# в игровых шрифтах нет буквы «ё», поэтому при рендере она заменяется на «е»
YO_TABLE = {ord(u"ё"): u"е", ord(u"Ё"): u"Е"}


def normalize_text(text):
    """Заменяет «ё»/«Ё» на «е»/«Е» в одном текстовом узле."""
    return text.translate(YO_TABLE)


def overlay_path(name):
    return os.path.join(TR_DIR, "ru_" + name.replace("chunk_", ""))


def chunk_stem(name):
    return os.path.splitext(name)[0]


def src_chunks():
    return sorted(os.path.basename(p)
                  for p in glob.glob(os.path.join(SRC_DIR, "chunk_*.json")))


def overlay_exists(name):
    return os.path.isfile(overlay_path(name))


def render_chunk(name, use_sw_prefix=True):
    src_path = os.path.join(SRC_DIR, name)
    ov_path = overlay_path(name)
    if not os.path.isfile(src_path):
        raise FileNotFoundError("нет эталона {}".format(src_path))
    if not os.path.isfile(ov_path):
        raise FileNotFoundError("нет перевода {}".format(ov_path))

    with open(src_path, encoding="utf-8") as f:
        src = json.load(f)
    with open(ov_path, encoding="utf-8") as f:
        overlay = json.load(f)

    if not isinstance(overlay, list):
        raise ValueError("{}: ожидался массив строк".format(ov_path))
    if len(overlay) != len(src):
        raise ValueError(
            "{}: переведено {} записей, а в чанке {}".format(
                ov_path, len(overlay), len(src)))

    out = []
    marked = 0
    for idx, (rec, value) in enumerate(zip(src, overlay)):
        texts_idx = [i for i, node in enumerate(rec.get("contents", []))
                     if isinstance(node, dict) and "text" in node]
        values = value if isinstance(value, list) else [value]
        if len(values) != len(texts_idx):
            raise ValueError(
                "{}: запись {} ({}:{}) — текстовых узлов {}, "
                "а переводов {}".format(ov_path, idx + 1, rec.get("file"),
                                        rec.get("label"), len(texts_idx),
                                        len(values)))
        new_rec = copy.deepcopy(rec)
        for pos, text in zip(texts_idx, values):
            if not isinstance(text, str):
                raise ValueError("{}: запись {} — текст не строка".format(
                    ov_path, idx + 1))
            new_rec["contents"][pos]["text"] = normalize_text(text)
        # пометка новых предметов/квестов мода
        if use_sw_prefix and needs_sw_prefix(rec):
            if apply_sw_prefix(new_rec):
                marked += 1
        out.append(new_rec)

    os.makedirs(DST_DIR, exist_ok=True)
    dst_path = os.path.join(DST_DIR, name)
    with open(dst_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return dst_path, len(out), marked


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Сборка translated/ из эталона и оверлеев перевода")
    ap.add_argument("chunks", nargs="*", help="имена чанков (chunk_001.json)")
    ap.add_argument("--list", action="store_true",
                    help="показать, какие чанки уже переведены")
    ap.add_argument("--no-sw-prefix", action="store_true",
                    help="не помечать новые предметы/квесты меткой [SW]")
    args = ap.parse_args(argv)

    names = args.chunks or src_chunks()
    if args.chunks:
        names = [n if n.endswith(".json") else n + ".json" for n in names]

    if args.list:
        done = 0
        for name in src_chunks():
            has = overlay_exists(name)
            done += 1 if has else 0
            print("{} {}".format("RU " if has else "---", name))
        print("\nпереведено {} из {}".format(done, len(src_chunks())))
        return 0

    rendered = 0
    marked_total = 0
    for name in names:
        if not overlay_exists(name):
            print("пропуск {} — нет translations/ru_{}".format(
                name, name.replace("chunk_", "")))
            continue
        path, count, marked = render_chunk(
            name, use_sw_prefix=not args.no_sw_prefix)
        print("OK {} -> {} ({} записей, меток [SW]: {})".format(
            name, path, count, marked))
        rendered += 1
        marked_total += marked
    print("\nсобрано чанков: {}, меток [SW]: {}".format(rendered, marked_total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
