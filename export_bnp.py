#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""export_bnp.py

Собирает релизный ``.bnp`` — только русский перевод мода Second Wind,
без единого файла игры и без ванильных текстов Nintendo.

Что попадает в архив (и ровно это, больше ничего):

1. ``info.json`` — карточка мода для BCML/BnP: ``name`` («Second Wind Russian
   Translation»), ``version``, ``platform``;
2. ``logs/texts.json`` — словарь текстов ровно в формате bnp:
   ``{"EUru": {"Путь/Файл.msyt": {"метка": {"contents": [...], "attributes": ...}}}}``.

Источник — готовые чанки ``translated/chunk_*.json`` (52 файла, 3103 записи):
в них уже стоит метка нового контента ``[SW] `` и выполнена замена
``ё`` -> ``е``. Файлы мода адресуются в bnp расширением ``.msyt``
(в чанках — ``.msbt``), поэтому имя файла при экспорте нормализуется.
В ``logs/texts.json`` остаётся только регион ``EUru`` и только переведённые
метки: другие языки, ванильные строки Nintendo, ``romfs``, модели, ``.aamp``
и прочие ресурсы игры в архив не попадают.

Запуск:
    python export_bnp.py                  # release/SecondWind_Russian_v1.0.0_Switch.bnp
    python export_bnp.py --check-mod      # + сверка имён с input/*.bnp
    python export_bnp.py --version 1.0.1  # другой номер версии и имя файла
    python export_bnp.py --out release/test.bnp
"""

import argparse
import glob
import json
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
TRANSLATED_DIR = os.path.join(ROOT, "translated")
TO_TRANSLATE_DIR = os.path.join(ROOT, "to_translate")
WORK_DIR = os.path.join(ROOT, "work")
STAGE_DIR = os.path.join(WORK_DIR, "bnp_stage")
RELEASE_DIR = os.path.join(ROOT, "release")

INFO_MEMBER = "info.json"
TEXTS_MEMBER = "logs/texts.json"
BNP_MEMBERS = (INFO_MEMBER, TEXTS_MEMBER)   # порядок файлов в архиве

REGION = "EUru"                            # единственный регион в архиве
MOD_LANG = "USen"                          # язык-эталон текстов мода

DEFAULT_NAME = "Second Wind Russian Translation"
DEFAULT_VERSION = "1.0.0"
DEFAULT_PLATFORM = "switch"

# в игровых шрифтах нет «ё»: в релиз она попасть не должна
YO_TABLE = {ord(u"ё"): u"е", ord(u"Ё"): u"Е"}

# фиксированная дата членов zip — архив побайтово воспроизводим
ZIP_DATE = (1980, 1, 1, 0, 0, 0)
ZIP_LEVEL = 9


def log(msg):
    print(msg)
    sys.stdout.flush()


# --------------------------------------------------------------------------
# чтение переведённых чанков
# --------------------------------------------------------------------------
def msyt_name(name):
    """Имя файла мода в адресации bnp: ``.msbt`` -> ``.msyt``."""
    lower = name.lower()
    if lower.endswith(".msbt"):
        return name[:-5] + ".msyt"
    return name


def label_sort_key(label):
    return (0, int(label), "") if label.isdigit() else (1, 0, label)


def chunk_paths(src_dir):
    return sorted(glob.glob(os.path.join(src_dir, "chunk_*.json")))


def load_chunks(src_dir):
    """Собирает переводы в ``{файл.msyt: {метка: {"contents": [...]}}}``.

    Возвращает ``(merged, stats)``; ``stats`` — счётчики для отчёта.
    """
    paths = chunk_paths(src_dir)
    if not paths:
        raise FileNotFoundError(
            "в {} нет чанков chunk_*.json — запустите render_translated.py"
            .format(src_dir))

    merged = {}
    stats = {"chunks": 0, "records": 0, "with_attributes": 0,
             "texts": 0, "controls": 0}
    for path in paths:
        with open(path, encoding="utf-8") as f:
            chunk = json.load(f)
        if not isinstance(chunk, list):
            raise ValueError("{}: ожидался массив записей".format(path))
        stats["chunks"] += 1

        for rec in chunk:
            stats["records"] += 1
            msbt_file = rec.get("file")
            label = rec.get("label")
            contents = rec.get("contents")
            if not msbt_file or not label:
                raise ValueError("{}: запись без file/label: {!r}".format(
                    path, rec))
            if not isinstance(contents, list) or not contents:
                raise ValueError("{}: {}:{} — пустой contents".format(
                    path, msbt_file, label))

            entry = {"contents": contents}
            if "attributes" in rec:
                entry["attributes"] = rec["attributes"]
                stats["with_attributes"] += 1

            for node in contents:
                if not isinstance(node, dict):
                    raise ValueError("{}: {}:{} — узел contents не словарь"
                                     .format(path, msbt_file, label))
                if "text" in node:
                    stats["texts"] += 1
                else:
                    stats["controls"] += 1

            labels = merged.setdefault(msyt_name(msbt_file), {})
            if label in labels:
                raise ValueError("метка встречается дважды: {}:{}".format(
                    msyt_name(msbt_file), label))
            labels[label] = entry

    return merged, stats


def find_yo(merged):
    """Ищет не заменённые на «е» буквы «ё»/«Ё» в текстовых узлах."""
    hits = []
    for msyt_file, labels in merged.items():
        for label, entry in labels.items():
            for node in entry["contents"]:
                text = node.get("text")
                if isinstance(text, str) and text.translate(YO_TABLE) != text:
                    hits.append("{}:{}".format(msyt_file, label))
                    break
    return hits


# --------------------------------------------------------------------------
# сборка info.json / logs/texts.json
# --------------------------------------------------------------------------
def build_info(name, version, platform):
    """Карточка мода для bnp (ровно три поля)."""
    return {"name": name, "version": version, "platform": platform}


def build_texts(merged):
    """Словарь текстов bnp: только регион EUru, файлы и метки отсортированы."""
    region = {}
    for msyt_file in sorted(merged):
        labels = merged[msyt_file]
        region[msyt_file] = {label: labels[label]
                             for label in sorted(labels, key=label_sort_key)}
    return {REGION: region}


def dump_json(obj):
    """Сериализация в utf-8 без BOM: стабильно и воспроизводимо."""
    return (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def write_stage(info, texts):
    """Кладёт info.json и logs/texts.json в work/bnp_stage для проверки."""
    os.makedirs(os.path.join(STAGE_DIR, "logs"), exist_ok=True)
    info_path = os.path.join(STAGE_DIR, INFO_MEMBER)
    texts_path = os.path.join(STAGE_DIR, "logs", "texts.json")
    with open(info_path, "wb") as f:
        f.write(dump_json(info))
    with open(texts_path, "wb") as f:
        f.write(dump_json(texts))
    return info_path, texts_path


# --------------------------------------------------------------------------
# упаковка / чтение .bnp
# --------------------------------------------------------------------------
def make_bnp(path, members):
    """Пишет zip-архив bnp: члены в фиксированном порядке и с фиксированной датой."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp_path = path + ".part"
    with zipfile.ZipFile(tmp_path, "w") as zf:
        for name in BNP_MEMBERS:
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0o644 << 16
            zf.writestr(info, members[name],
                        compress_type=zipfile.ZIP_DEFLATED,
                        compresslevel=ZIP_LEVEL)
    os.replace(tmp_path, path)
    return path


def read_bnp(path):
    """Читает bnp и возвращает ``{имя: bytes}``."""
    with zipfile.ZipFile(path) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


# --------------------------------------------------------------------------
# проверки
# --------------------------------------------------------------------------
def check_tags(translated_dir):
    """Сверяет теги готовых чанков с эталоном ``to_translate/``."""
    if not os.path.isdir(TO_TRANSLATE_DIR):
        log("  to_translate/ нет — проверка тегов пропущена")
        return 0
    sys.path.insert(0, ROOT)
    import validate_tags

    failed = []
    checked = 0
    for name in validate_tags.chunk_names():
        if not os.path.isfile(os.path.join(translated_dir, name)):
            continue
        errors, _warnings = validate_tags.validate_chunk(name)
        checked += 1
        if errors:
            failed.append((name, errors))
    if failed:
        for name, errors in failed:
            log("  FAIL {}: {}".format(name, errors[0]))
        raise SystemExit("нарушены правила тегов — запустите validate_tags.py")
    log("  чанков с корректными тегами: {}".format(checked))
    return checked


def check_mod_files(merged):
    """Сверяет архив с текстами самого мода из ``input/*.bnp``.

    Проверяет, что каждый файл и каждая метка существуют в моде, а
    ``attributes`` и структура ``contents`` совпадают с оригиналом — то есть
    мы не выдумали ни одного файла и не потеряли управляющие узлы.
    """
    sys.path.insert(0, ROOT)
    import extract_diff as ed

    ed.ensure_dirs()
    bnp = ed.bnp_path()
    fmt, names = ed.bnp_list(bnp)
    if TEXTS_MEMBER not in names:
        raise RuntimeError("в {} нет {}".format(bnp, TEXTS_MEMBER))
    _fmt, got = ed.bnp_extract_members(bnp, [TEXTS_MEMBER])
    data = json.loads(got[TEXTS_MEMBER].decode("utf-8-sig"))
    lang = MOD_LANG if MOD_LANG in data else sorted(data)[0]
    mod = data[lang]

    unknown_files = sorted(set(merged) - set(mod))
    unknown_labels, attr_mismatch, shape_mismatch = [], [], []
    for msyt_file, labels in sorted(merged.items()):
        if msyt_file not in mod:
            continue
        for label, entry in sorted(labels.items()):
            src = mod[msyt_file].get(label)
            if src is None:
                unknown_labels.append("{}:{}".format(msyt_file, label))
                continue
            if src.get("attributes") != entry.get("attributes"):
                attr_mismatch.append("{}:{}".format(msyt_file, label))
            kinds_src = ["text" if "text" in n else "control"
                         for n in src.get("contents", [])]
            kinds_dst = ["text" if "text" in n else "control"
                         for n in entry["contents"]]
            if kinds_src != kinds_dst:
                shape_mismatch.append("{}:{}".format(msyt_file, label))

    mod_labels = sum(len(v) for v in mod.values())
    left = mod_labels - sum(len(v) for v in merged.values())
    log("  источник: {} ({}, язык {})".format(bnp, fmt, lang))
    log("  файлов мода: {}, меток мода: {}".format(len(mod), mod_labels))
    log("  не входит в архив (остаётся английским): {}".format(left))
    log("  файлов вне мода: {}, меток вне мода: {}, "
        "расхождений attributes: {}, структуры contents: {}".format(
            len(unknown_files), len(unknown_labels),
            len(attr_mismatch), len(shape_mismatch)))
    problems = unknown_files + unknown_labels + attr_mismatch + shape_mismatch
    if problems:
        for item in problems[:20]:
            log("    ! {}".format(item))
        raise SystemExit("архив не совпадает с текстами мода")
    return True


def verify_bnp(path, info, texts, stage_sizes):
    """Перечитывает готовый архив и проверяет его содержимое."""
    with zipfile.ZipFile(path) as zf:
        bad = zf.testzip()
        if bad is not None:
            raise AssertionError("повреждён член архива: {}".format(bad))
        members = [i.filename for i in zf.infolist()]
    if members != list(BNP_MEMBERS):
        raise AssertionError("состав архива не тот: {}".format(members))

    got = read_bnp(path)
    if json.loads(got[INFO_MEMBER].decode("utf-8")) != info:
        raise AssertionError("info.json не совпал")
    if json.loads(got[TEXTS_MEMBER].decode("utf-8")) != texts:
        raise AssertionError("logs/texts.json не совпал")

    if list(texts) != [REGION]:
        raise AssertionError("в архиве не только {}: {}".format(
            REGION, list(texts)))
    files = texts[REGION]
    labels = sum(len(v) for v in files.values())

    yo = find_yo(files)
    if yo:
        raise AssertionError("в релизе остались «ё»: {}".format(yo[:5]))

    log("  члены архива: {}".format(members))
    log("  info.json: {} ({} байт)".format(
        info["name"], stage_sizes[INFO_MEMBER]))
    log("  logs/texts.json: {} файлов, {} меток ({:.1f} КБ)".format(
        len(files), labels, stage_sizes[TEXTS_MEMBER] / 1024.0))
    log("  регион: {}, букв «ё»: 0".format(REGION))
    return True


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Сборка релизного .bnp с русским переводом Second Wind")
    ap.add_argument("--translated", default=TRANSLATED_DIR,
                    help="каталог с готовыми чанками (по умолчанию translated/)")
    ap.add_argument("--out",
                    help="путь к итоговому .bnp (по умолчанию release/"
                         "SecondWind_Russian_v<version>_Switch.bnp)")
    ap.add_argument("--name", default=DEFAULT_NAME,
                    help="поле name в info.json")
    ap.add_argument("--version", default=DEFAULT_VERSION,
                    help="поле version в info.json")
    ap.add_argument("--platform", default=DEFAULT_PLATFORM,
                    help="поле platform в info.json (switch)")
    ap.add_argument("--check-mod", action="store_true",
                    help="сверить файлы и метки с текстами мода в input/*.bnp")
    ap.add_argument("--skip-tag-check", action="store_true",
                    help="не сверять теги чанков с to_translate/")
    args = ap.parse_args(argv)

    out_path = args.out or os.path.join(
        RELEASE_DIR, "SecondWind_Russian_v{}_Switch.bnp".format(args.version))

    log("[1/5] проверка тегов в {}".format(args.translated))
    if args.skip_tag_check:
        log("  пропущено (--skip-tag-check)")
    else:
        check_tags(args.translated)

    log("[2/5] чтение переведённых чанков")
    merged, stats = load_chunks(args.translated)
    log("  чанков: {}, записей: {}".format(stats["chunks"], stats["records"]))
    log("  файлов .msyt: {}, меток: {}".format(
        len(merged), sum(len(v) for v in merged.values())))
    log("  текстовых узлов: {}, управляющих: {}, с attributes: {}".format(
        stats["texts"], stats["controls"], stats["with_attributes"]))

    yo = find_yo(merged)
    if yo:
        raise SystemExit(
            "в переводе остались «ё» ({}), примеры: {} — пересоберите "
            "translated/ через render_translated.py".format(len(yo), yo[:5]))
    log("  буквы «ё»/«Ё»: нет")

    for msyt_file in sorted(merged):
        if not msyt_file.lower().endswith(".msyt"):
            raise SystemExit("неожиданное имя файла в bnp: " + msyt_file)

    log("[3/5] формирование info.json и logs/texts.json")
    info = build_info(args.name, args.version, args.platform)
    texts = build_texts(merged)
    info_path, texts_path = write_stage(info, texts)
    stage_sizes = {INFO_MEMBER: os.path.getsize(info_path),
                   TEXTS_MEMBER: os.path.getsize(texts_path)}
    log("  info.json: {} ({} байт)".format(info_path,
                                           stage_sizes[INFO_MEMBER]))
    log("  logs/texts.json: {} ({:.1f} КБ)".format(
        texts_path, stage_sizes[TEXTS_MEMBER] / 1024.0))

    if args.check_mod:
        log("[3/5] сверка с текстами мода в input/*.bnp")
        check_mod_files(merged)

    log("[4/5] упаковка bnp")
    make_bnp(out_path, {INFO_MEMBER: dump_json(info),
                        TEXTS_MEMBER: dump_json(texts)})
    log("  записано: {} ({:.1f} КБ)".format(
        out_path, os.path.getsize(out_path) / 1024.0))

    log("[5/5] проверка архива")
    verify_bnp(out_path, info, texts, stage_sizes)
    log("готово.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
