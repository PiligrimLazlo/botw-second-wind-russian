#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_mod.py

Собирает русскую версию мода Second Wind.

Порядок работы:

1. Читает переведённые чанки из ``translated/`` (и сверяет их с
   ``to_translate/`` через :mod:`validate_tags` — при расхождениях сборка
   прерывается).
2. Открывает ``input/Bootup_EUru.pack`` → ``Message/Msg_EUru.product.ssarc``
   (Yaz0 + SARC), распаковывает все ``.msbt``.
3. Вливает переводы в нужные ``.msbt`` (или создаёт новые файлы, если мод
   добавляет их с нуля) и собирает бинарники через ``pymsyt`` с
   ``platform="switch"`` (little-endian, ``big_endian=False``).
4. Пакует обновлённый ``Msg_EUru.product.ssarc`` обратно в копию
   ``Bootup_EUru.pack`` через ``oead`` (SARC с прежним выравниванием,
   ``Endianness.Little``) и сохраняет результат в
   ``build/SecondWind_RU/romfs/Pack/Bootup_EUru.pack``.

Запуск:
    python build_mod.py              # собрать мод
    python build_mod.py --dry-run    # ничего не писать, только отчёт
    python build_mod.py --force      # собрать, даже если чанков не хватает
"""

import argparse
import glob
import json
import os
import shutil
import sys

import oead
import pymsyt

import validate_tags

ROOT = os.path.dirname(os.path.abspath(__file__))
INPUT_DIR = os.path.join(ROOT, "input")
WORK_DIR = os.path.join(ROOT, "work")
BUILD_DIR = os.path.join(ROOT, "build")
OUT_ROMFS = os.path.join(BUILD_DIR, "SecondWind_RU", "romfs", "Pack")
OUT_PACK = os.path.join(OUT_ROMFS, "Bootup_EUru.pack")

PACK_EURU = os.path.join(INPUT_DIR, "Bootup_EUru.pack")
SSARC_EURU = "Message/Msg_EUru.product.ssarc"
PLATFORM = "switch"          # Switch = little-endian (big_endian=False)
ENDIAN = oead.Endianness.Little
MSBT_ALIGN = 4
YAZ0_LEVEL = 7

tmp_dir_global = os.path.join(WORK_DIR, "build_tmp")


def log(msg):
    print(msg)
    sys.stdout.flush()


# --------------------------------------------------------------------------
# чтение/запись архивов
# --------------------------------------------------------------------------
def open_pack(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:4] != b"SARC":
        raise ValueError("{}: это не SARC".format(path))
    return raw, oead.Sarc(raw)


def unpack_ssarc(payload):
    """Yaz0 + SARC -> (список файлов, признак сжатия, выравнивание Yaz0)."""
    compressed = payload[:4] == b"Yaz0"
    alignment = 0
    data = payload
    if compressed:
        header = oead.yaz0.get_header(payload)
        alignment = int(getattr(header, "data_alignment", 0) or 0)
        data = oead.yaz0.decompress(payload)
    if data[:4] != b"SARC":
        raise ValueError("ssarc не SARC (magic={!r})".format(data[:4]))
    sarc = oead.Sarc(data)
    files = {f.name: bytes(f.data) for f in sarc.get_files()}
    return files, compressed, alignment, sarc


def pack_ssarc(files, template_sarc, compress=True, alignment=0):
    writer = oead.SarcWriter.from_sarc(template_sarc)
    writer.set_endianness(ENDIAN)      # big_endian=False (Switch)
    writer.set_min_alignment(template_sarc.guess_min_alignment())
    for name in list(writer.files.keys()):
        if name not in files:
            raise KeyError("в шаблоне есть файл, которого нет в наборе: " + name)
    for name, data in files.items():
        writer.files[name] = data
    _align, out = writer.write()
    raw = bytes(out)
    if compress:
        raw = bytes(oead.yaz0.compress(raw, alignment, YAZ0_LEVEL))
    return raw


def pack_outer(pack_bytes, sarc, members):
    writer = oead.SarcWriter.from_sarc(sarc)
    writer.set_endianness(ENDIAN)
    writer.set_min_alignment(sarc.guess_min_alignment())
    for name, data in members.items():
        writer.files[name] = data
    _align, out = writer.write()
    return bytes(out)


# --------------------------------------------------------------------------
# переводы
# --------------------------------------------------------------------------
def load_translations():
    """Собирает переводы: {msbt: {метка: record}} + статистика."""
    if not os.path.isdir(validate_tags.DST_DIR):
        raise FileNotFoundError(
            "нет каталога translated/ — сначала переведите чанки")

    merged = {}
    records = 0
    for path in sorted(glob.glob(os.path.join(validate_tags.DST_DIR,
                                              "chunk_*.json"))):
        with open(path, encoding="utf-8") as f:
            chunk = json.load(f)
        for rec in chunk:
            records += 1
            merged.setdefault(rec["file"], {})[rec["label"]] = rec
    return merged, records


def check_translations():
    names = validate_tags.chunk_names()
    missing = []
    failed = []
    for name in names:
        errors, _warnings = validate_tags.validate_chunk(name)
        dst = os.path.join(validate_tags.DST_DIR, name)
        if not os.path.isfile(dst):
            missing.append(name)
        elif errors:
            failed.append((name, errors))
    return names, missing, failed


# --------------------------------------------------------------------------
# сборка .msbt
# --------------------------------------------------------------------------
def parse_stream(data, path):
    with open(path, "wb") as f:
        f.write(data)
    return pymsyt.parse_msbt(path)


def template_for(msbt_name, msbt_files, tmp_dir):
    """Берёт шаблон заголовка (group_count/atr1_unknown) из файла той же папки."""
    folder = msbt_name.split("/")[0] + "/"
    candidates = sorted(n for n in msbt_files
                        if n.startswith(folder) and n.lower().endswith(".msbt"))
    if not candidates:
        candidates = sorted(n for n in msbt_files
                            if n.lower().endswith(".msbt"))
    if not candidates:
        return {}
    parsed = parse_stream(msbt_files[candidates[0]],
                          os.path.join(tmp_dir, "tmpl.msbt"))
    skeleton = {}
    for key in ("group_count", "atr1_unknown"):
        if parsed.get(key) is not None:
            skeleton[key] = parsed[key]
    return skeleton


def apply_translations(msbt_files, translations, tmp_dir, dry_run=False):
    """Вливает переводы в файлы ssarc. Возвращает (обновлённые, созданные)."""
    updated, created = [], []
    out_msbt = os.path.join(tmp_dir, "out.msbt")

    for msbt_name in sorted(translations):
        labels = translations[msbt_name]
        if msbt_name in msbt_files:
            parsed = parse_stream(msbt_files[msbt_name],
                                  os.path.join(tmp_dir, "in.msbt"))
            updated.append(msbt_name)
        else:
            parsed = template_for(msbt_name, msbt_files, tmp_dir)
            parsed["entries"] = {}
            created.append(msbt_name)

        entries = parsed.setdefault("entries", {})
        for label in sorted(labels, key=lambda x: (0, int(x), "")
                            if x.isdigit() else (1, 0, x)):
            rec = labels[label]
            entry = entries.setdefault(label, {})
            entry.setdefault("attributes", rec.get("attributes", ""))
            if "attributes" in rec:
                entry["attributes"] = rec["attributes"]
            entry["contents"] = rec["contents"]

        if dry_run:
            continue

        pymsyt.write_msbt(parsed, out_msbt, platform=PLATFORM)
        with open(out_msbt, "rb") as f:
            msbt_files[msbt_name] = f.read()
        try:
            os.unlink(out_msbt)
        except OSError:
            pass

    return updated, created


# --------------------------------------------------------------------------
# проверка результата
# --------------------------------------------------------------------------
def verify_pack(path, baseline_files, translations):
    raw, sarc = open_pack(path)
    log("  пакет: {} ({} байт)".format(path, len(raw)))
    members = {f.name: bytes(f.data) for f in sarc.get_files()}
    if SSARC_EURU not in members:
        raise AssertionError("в собранном пакете нет " + SSARC_EURU)

    files, compressed, _align, _sarc = unpack_ssarc(members[SSARC_EURU])
    log("  ssarc: {} файлов, Yaz0={}".format(len(files), compressed))
    log("  новых файлов .msbt: {}".format(len(set(files) - set(baseline_files))))

    same = sum(1 for n, d in baseline_files.items()
               if n in files and files[n] == d)
    log("  без изменений: {} из {}".format(same, len(baseline_files)))

    checked = 0
    tmp = os.path.join(tmp_dir_global, "verify.msbt")
    for msbt_name, labels in translations.items():
        if checked >= 3:
            break
        label = sorted(labels)[0]
        parsed = parse_stream(files[msbt_name], tmp)
        entry = parsed.get("entries", {}).get(label)
        if entry is None:
            raise AssertionError("{}: метка {} пропала".format(msbt_name, label))
        want = labels[label]["contents"]
        if entry.get("contents") != want:
            raise AssertionError(
                "{}:{} — текст после сборки не совпал".format(msbt_name, label))
        checked += 1
        first_text = ""
        for node in entry.get("contents", []):
            if "text" in node:
                first_text = node["text"]
                break
        log("    {}:{} -> {!r}".format(msbt_name, label, first_text[:60]))
    try:
        os.unlink(tmp)
    except OSError:
        pass
    return True


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv=None):
    global tmp_dir_global
    ap = argparse.ArgumentParser(description="Сборка русской версии Second Wind")
    ap.add_argument("--dry-run", action="store_true",
                    help="проверить данные, но не писать пакет")
    ap.add_argument("--force", action="store_true",
                    help="собирать даже при неполном переводе")
    ap.add_argument("--out", default=OUT_PACK, help="путь к итоговому .pack")
    args = ap.parse_args(argv)

    tmp_dir = os.path.join(WORK_DIR, "build_tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp_dir_global = tmp_dir

    log("[1/5] проверка переводов")
    names, missing, failed = check_translations()
    log("  чанков: {}, без перевода: {}, с ошибками тегов: {}".format(
        len(names), len(missing), len(failed)))
    for name, errors in failed:
        log("  FAIL {}: {}".format(name, errors[0]))
    if failed:
        raise SystemExit("переводы нарушают правила тегов — запустите "
                         "validate_tags.py и исправьте ошибки")
    if missing and not args.force:
        raise SystemExit(
            "не переведены чанки: {} (всего {}). Дособерите перевод или "
            "запустите с --force".format(", ".join(missing[:5]), len(missing)))

    log("[2/5] чтение переводов")
    translations, records = load_translations()
    log("  записей: {}, файлов .msbt: {}".format(records, len(translations)))

    log("[3/5] распаковка Bootup_EUru.pack")
    pack_bytes, outer = open_pack(PACK_EURU)
    members = {f.name: bytes(f.data) for f in outer.get_files()}
    baseline, compressed, alignment, inner_sarc = unpack_ssarc(members[SSARC_EURU])
    log("  {} файлов .msbt, Yaz0={}, выравнивание={}".format(
        len(baseline), compressed, alignment))

    log("[4/5] сборка .msbt через pymsyt")
    msbt_files = dict(baseline)
    updated, created = apply_translations(msbt_files, translations, tmp_dir,
                                          dry_run=args.dry_run)
    log("  обновлено файлов: {}, создано файлов: {}".format(
        len(updated), len(created)))

    if args.dry_run:
        log("  --dry-run: пакет не записан")
        return 0

    log("[5/5] упаковка")
    new_ssarc = pack_ssarc(msbt_files, inner_sarc, compress=compressed,
                           alignment=alignment)
    new_pack = pack_outer(pack_bytes, outer, {SSARC_EURU: new_ssarc})

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "wb") as f:
        f.write(new_pack)
    log("  записано: {} ({:.1f} МБ)".format(
        args.out, len(new_pack) / (1024.0 * 1024.0)))

    log("проверка результата")
    verify_pack(args.out, baseline, translations)
    log("готово.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
