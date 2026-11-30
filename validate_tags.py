#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_tags.py

Проверяет 100% совпадение всех управляющих элементов между чанками
``to_translate/`` (оригинал) и ``translated/`` (перевод).

Что контролируется:

* одинаковый набор записей и их порядок (``file`` + ``label``);
* полное совпадение структуры ``contents``: количество и порядок узлов,
  а для узлов-контролов/тегов (``{"control": ...}``, ``{"func": ...}`` и
  любых других, у которых нет ключа ``text``) — побайтово равное
  содержимое (deep equal);
* у текстовых узлов — совпадение количества символов переноса ``\\n``;
* у текстовых узлов — совпадение последовательности встроенных тегов
  ``{...}``, если они встречаются внутри строки;
* совпадение служебных полей ``status``, ``attributes``,
  ``vanilla_contents``.

Запуск:
    python validate_tags.py                  # проверить все чанки
    python validate_tags.py chunk_001.json    # проверить один чанк
    python validate_tags.py --list           # список чанков и их статус
    python validate_tags.py --warn-same      # + предупреждения о непереведённом
"""

import argparse
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(ROOT, "to_translate")
DST_DIR = os.path.join(ROOT, "translated")

TAG_RE = re.compile(r"\{[^{}]*\}")


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def chunk_names():
    names = []
    for p in glob.glob(os.path.join(SRC_DIR, "chunk_*.json")):
        names.append(os.path.basename(p))
    return sorted(names)


def text_nodes(contents):
    return [c for c in contents if isinstance(c, dict) and "text" in c]


def node_skeleton(node):
    """Узел без текста — для сравнения контролов."""
    return json.dumps(node, ensure_ascii=False, sort_keys=True)


def diff_text(src, dst, where, errors, warnings):
    if not isinstance(dst, str):
        errors.append("{}: текст перевода не строка ({!r})".format(where, dst))
        return
    nl_src, nl_dst = src.count("\n"), dst.count("\n")
    if nl_src != nl_dst:
        errors.append(
            "{}: разное число переводов строки: было {}, стало {}".format(
                where, nl_src, nl_dst))
    tags_src = TAG_RE.findall(src)
    tags_dst = TAG_RE.findall(dst)
    if tags_src != tags_dst:
        errors.append(
            "{}: теги внутри строки не совпадают: {} != {}".format(
                where, tags_src, tags_dst))
    if not src.strip():
        # узел-разделитель: в оригинале только переводы строк, переводить нечего
        if dst.strip():
            errors.append(
                "{}: узел-разделитель должен остаться пустым ({!r})".format(
                    where, dst))
        return
    if not dst.strip():
        errors.append("{}: пустой перевод".format(where))
    elif dst == src:
        warnings.append("{}: перевод совпадает с оригиналом".format(where))


def check_record(src, dst, idx, errors, warnings):
    where = "{}#{} ({}:{})".format("запись", idx + 1, src.get("file"),
                                   src.get("label"))
    for key in ("file", "label"):
        if src.get(key) != dst.get(key):
            errors.append("{}: поле {} изменилось: {!r} -> {!r}".format(
                where, key, src.get(key), dst.get(key)))
            return
    for key in ("status", "attributes"):
        if key in src or key in dst:
            if src.get(key) != dst.get(key):
                errors.append("{}: поле {} изменилось: {!r} -> {!r}".format(
                    where, key, src.get(key), dst.get(key)))

    if "vanilla_contents" in src:
        if src["vanilla_contents"] != dst.get("vanilla_contents"):
            errors.append("{}: поле vanilla_contents изменено".format(where))

    sc = src.get("contents", [])
    dc = dst.get("contents", [])
    if len(sc) != len(dc):
        errors.append(
            "{}: разное число узлов contents: было {}, стало {}".format(
                where, len(sc), len(dc)))
        return

    for i, (s_node, d_node) in enumerate(zip(sc, dc)):
        node_where = "{}, узел {}".format(where, i + 1)
        s_is_text = isinstance(s_node, dict) and "text" in s_node
        d_is_text = isinstance(d_node, dict) and "text" in d_node
        if s_is_text != d_is_text:
            errors.append(
                "{}: тип узла изменился ({} -> {})".format(
                    node_where, "text" if s_is_text else "control",
                    "text" if d_is_text else "control"))
            continue
        if not s_is_text:
            if node_skeleton(s_node) != node_skeleton(d_node):
                errors.append(
                    "{}: управляющий тег изменён:\n      было: {}\n      стало: {}".format(
                        node_where, node_skeleton(s_node),
                        node_skeleton(d_node)))
            continue

        # текстовый узел: остальные ключи (если есть) обязаны совпадать
        s_rest = {k: v for k, v in s_node.items() if k != "text"}
        d_rest = {k: v for k, v in d_node.items() if k != "text"}
        if s_rest != d_rest:
            errors.append("{}: дополнительные поля текстового узла изменены: "
                          "{} -> {}".format(node_where, s_rest, d_rest))
        diff_text(s_node.get("text", ""), d_node.get("text", ""),
                  node_where, errors, warnings)


def validate_chunk(name, warn_same=False):
    src_path = os.path.join(SRC_DIR, name)
    dst_path = os.path.join(DST_DIR, name)
    if not os.path.isfile(dst_path):
        return ["{}: нет файла перевода {}".format(name, dst_path)], []

    try:
        src = load_json(src_path)
        dst = load_json(dst_path)
    except ValueError as exc:
        return ["{}: повреждён JSON: {}".format(name, exc)], []

    errors, warnings = [], []
    if len(src) != len(dst):
        errors.append("{}: разное число записей: было {}, стало {}".format(
            name, len(src), len(dst)))

    for i, (s_rec, d_rec) in enumerate(zip(src, dst)):
        check_record(s_rec, d_rec, i, errors, warnings)

    if not warn_same:
        warnings = []
    return errors, warnings



def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Проверка сохранности управляющих тегов при переводе")
    ap.add_argument("files", nargs="*",
                    help="имена чанков (chunk_001.json); по умолчанию — все")
    ap.add_argument("--list", action="store_true",
                    help="показать список чанков и наличие перевода")
    ap.add_argument("--warn-same", action="store_true",
                    help="предупреждать о непереведённых строках")
    ap.add_argument("--translated-only", action="store_true",
                    help="проверять только чанки, у которых есть перевод")
    args = ap.parse_args(argv)

    names = args.files or chunk_names()
    if args.translated_only:
        names = [n for n in names
                 if os.path.isfile(os.path.join(DST_DIR, n))]
    if not names:
        print("Нет файлов в {}".format(SRC_DIR))
        return 1

    if args.list:
        for name in names:
            dst = os.path.join(DST_DIR, name)
            mark = "OK " if os.path.isfile(dst) else "---"
            print("{} {}".format(mark, name))
        return 0

    failed = 0
    total_records = 0
    total_warnings = 0
    for name in names:
        errors, warnings = validate_chunk(name, warn_same=args.warn_same)
        src_records = 0
        src_path = os.path.join(SRC_DIR, name)
        if os.path.isfile(src_path):
            try:
                src_records = len(load_json(src_path))
            except ValueError:
                pass
        total_records += src_records
        total_warnings += len(warnings)

        if errors:
            failed += 1
            print("FAIL {} ({} записей, {} проблем)".format(
                name, src_records, len(errors)))
            for e in errors[:40]:
                print("   - {}".format(e))
            if len(errors) > 40:
                print("   ... ещё {} проблем".format(len(errors) - 40))
        else:
            print("OK   {} ({} записей)".format(name, src_records))
        for w in warnings[:10]:
            print("   ~ {}".format(w))
        if len(warnings) > 10:
            print("   ... ещё {} предупреждений".format(len(warnings) - 10))

    print("\nИтог: чанков {}, с ошибками {}, записей {}{}".format(
        len(names), failed, total_records,
        ", предупреждений {}".format(total_warnings) if args.warn_same else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
