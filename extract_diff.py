#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extract_diff.py

Извлекает из мода Second Wind (Zelda: Breath of the Wild, Switch 1.9.0)
ТОЛЬКО новые и изменённые английские тексты и раскладывает их по чанкам
в ``to_translate/`` (по 60 записей в файле).

Порядок работы:

1. Открывает ванильные пакеты ``input/Bootup_USen.pack`` и
   ``input/Bootup_EUru.pack`` (SARC) и достаёт из них
   ``Message/Msg_USen.product.ssarc`` / ``Message/Msg_EUru.product.ssarc``.
   Внутренний ``.ssarc`` сжат Yaz0 — распаковываем и получаем SARC с
   тысячей ``.msbt``.
2. Открывает ``input/*.bnp``. BNP — это либо обычный zip (читаем штатным
   ``zipfile``: ``logs/texts.json`` или ``content/Message/**``), либо 7z
   (тогда используется ``py7zr`` / ``7z.exe`` — так собран текущий архив).
3. Разбирает английские тексты мода и сравнивает их с ванильным
   ``Msg_USen.product.ssarc``, распакованным через ``pymsyt``
   (MSYT-представление: ``{"attributes": ..., "contents": [...]}``).
4. Сохраняет только новые/изменённые ключи в ``to_translate/chunk_NN.json``.

Запуск:
    python extract_diff.py            # извлечь и разложить по чанкам
    python extract_diff.py --stats    # только показать статистику
    python extract_diff.py --force    # перезаписать кэш и чанки
"""

import argparse
import collections
import glob
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

import oead
import pymsyt

ROOT = os.path.dirname(os.path.abspath(__file__))
INPUT_DIR = os.path.join(ROOT, "input")
WORK_DIR = os.path.join(ROOT, "work")
CACHE_DIR = os.path.join(WORK_DIR, "cache")
TMP_DIR = os.path.join(WORK_DIR, "tmp")
TO_TRANSLATE = os.path.join(ROOT, "to_translate")

PACK_USEN = os.path.join(INPUT_DIR, "Bootup_USen.pack")
PACK_EURU = os.path.join(INPUT_DIR, "Bootup_EUru.pack")
SSARC_USEN = "Message/Msg_USen.product.ssarc"
SSARC_EURU = "Message/Msg_EUru.product.ssarc"

CHUNK_SIZE = 60                 # записей в одном чанке
MOD_LANG = "USen"               # язык, с которого переводим
TARGET_LANG = "EUru"            # язык, в который переводим

SEVEN_ZIP_CANDIDATES = [
    r"C:\Program Files\7-Zip\7z.exe",
    r"C:\Program Files (x86)\7-Zip\7z.exe",
    "7z",
    "7za",
]


# --------------------------------------------------------------------------
# мелкие утилиты
# --------------------------------------------------------------------------
def log(msg):
    print(msg)
    sys.stdout.flush()


def ensure_dirs():
    for d in (WORK_DIR, CACHE_DIR, TMP_DIR, TO_TRANSLATE):
        os.makedirs(d, exist_ok=True)


def find_7zip():
    for cand in SEVEN_ZIP_CANDIDATES:
        if os.path.isabs(cand):
            if os.path.isfile(cand):
                return cand
        else:
            found = shutil.which(cand)
            if found:
                return found
    return None


def bnp_path(explicit=None):
    if explicit:
        return explicit
    preferred = os.path.join(INPUT_DIR, "SecondWind.bnp")
    if os.path.isfile(preferred):
        return preferred
    found = sorted(glob.glob(os.path.join(INPUT_DIR, "*.bnp")))
    if not found:
        raise FileNotFoundError("в input/ не найден .bnp")
    return found[0]


# --------------------------------------------------------------------------
# SARC / pack
# --------------------------------------------------------------------------
def open_pack(path):
    """Читает .pack (SARC) и возвращает {имя: bytes}."""
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:4] != b"SARC":
        raise ValueError("{}: это не SARC".format(path))
    sarc = oead.Sarc(raw)
    return {f.name: bytes(f.data) for f in sarc.get_files()}


def open_ssarc(payload):
    """Читает .ssarc: при необходимости снимает Yaz0 и возвращает {имя: bytes}."""
    data = payload
    if data[:4] == b"Yaz0":
        data = oead.yaz0.decompress(data)
    if data[:4] != b"SARC":
        raise ValueError("внутренний ssarc не SARC (magic={!r})".format(data[:4]))
    sarc = oead.Sarc(data)
    return {f.name: bytes(f.data) for f in sarc.get_files()}


def yaz0_header(length):
    """Заголовок Yaz0 для сжатого потока."""
    return b"Yaz0" + struct.pack(">I", length) + b"\x00" * 8


# --------------------------------------------------------------------------
# BNP: zip / 7z
# --------------------------------------------------------------------------
def bnp_extract_members(path, wanted):
    """Достаёт из .bnp указанные элементы (zip или 7z).

    ``wanted`` — список точных внутренних путей (через ``/``).
    Возвращает (описание_формата, {путь: bytes}).
    """
    # 1) штатный zipfile — как у обычных BNP
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            out = {w: zf.read(w) for w in wanted if w in names}
            if out:
                return "zip", out
    except zipfile.BadZipFile:
        pass

    with open(path, "rb") as f:
        magic = f.read(6)
    if magic != b"7z\xbc\xaf\x27\x1c":
        raise ValueError("{}: не zip и не 7z (magic={!r})".format(path, magic))

    # 2) py7zr, если установлен
    try:
        import py7zr
        with py7zr.SevenZipFile(path, "r") as z:
            targets = [w for w in wanted if w in set(z.getnames())]
            if not targets:
                return "7z", {}
            z.reset()
            got = z.read(targets=targets) or {}
            out = {}
            for name, bio in got.items():
                out[name.replace("\\", "/")] = bio.read()
            return "7z", out
    except ImportError:
        pass

    # 3) внешний 7z.exe
    seven = find_7zip()
    if not seven:
        raise RuntimeError(
            "архив 7z, а py7zr/7z.exe не найдены — распакуйте .bnp вручную")

    tmp = tempfile.mkdtemp(dir=TMP_DIR)
    try:
        args = [seven, "x", "-y", "-o" + tmp, path] + list(wanted)
        res = subprocess.run(args, capture_output=True)
        out = {}
        for w in wanted:
            p = os.path.join(tmp, w.replace("/", os.sep))
            if os.path.isfile(p):
                with open(p, "rb") as fh:
                    out[w] = fh.read()
        if not out and res.returncode != 0:
            raise RuntimeError("7z не смог извлечь {}: {}".format(
                wanted, res.stderr.decode("utf-8", "replace")[:400]))
        return "7z", out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bnp_list(path):
    """Возвращает (формат, список внутренних путей .bnp)."""
    try:
        with zipfile.ZipFile(path) as zf:
            return "zip", [n.replace("\\", "/") for n in zf.namelist()]
    except zipfile.BadZipFile:
        pass

    try:
        import py7zr
        with py7zr.SevenZipFile(path, "r") as z:
            return "7z", [n.replace("\\", "/") for n in z.getnames()]
    except ImportError:
        pass

    seven = find_7zip()
    if not seven:
        raise RuntimeError("не найден 7z.exe / py7zr для чтения 7z-архива")
    res = subprocess.run([seven, "l", "-ba", "-sccUTF-8", path],
                         capture_output=True)
    text = res.stdout.decode("utf-8", "replace")
    names = []
    for line in text.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 5 or not parts[3].isdigit():
            continue
        # у части строк есть дополнительная колонка "Compressed"
        rest = parts[4].strip()
        if rest and rest.split(None, 1)[0].isdigit():
            rest = rest.split(None, 1)[1] if " " in rest else ""
        if rest:
            names.append(rest.replace("\\", "/"))
    return "7z", names


# --------------------------------------------------------------------------
# MSBT <-> MSYT
# --------------------------------------------------------------------------
def parse_msbt_bytes(data, tag="tmp"):
    """Разбирает .msbt (Switch, little-endian) через pymsyt."""
    path = os.path.join(TMP_DIR, "parse_{}.msbt".format(tag))
    with open(path, "wb") as f:
        f.write(data)
    try:
        return pymsyt.parse_msbt(path)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def load_vanilla_usen(pack_files, needed, force=False):
    """Разбирает нужные .msbt ванильного USen и кэширует результат."""
    cache = os.path.join(CACHE_DIR, "vanilla_usen.json")
    if os.path.isfile(cache) and not force:
        with open(cache, encoding="utf-8") as f:
            cached = json.load(f)
        if set(needed) <= set(cached.get("_parsed", [])):
            log("  кэш: {}".format(cache))
            return cached["entries"], cached.get("top", {})

    if SSARC_USEN not in pack_files:
        raise KeyError("в Bootup_USen.pack нет {}".format(SSARC_USEN))
    msbt_files = open_ssarc(pack_files[SSARC_USEN])
    log("  ванильный USen: {} файлов .msbt".format(len(msbt_files)))

    entries, top = {}, {}
    todo = sorted(set(needed) & set(msbt_files))
    for i, name in enumerate(todo, 1):
        parsed = parse_msbt_bytes(msbt_files[name], tag="us")
        entries[name] = parsed.get("entries", {})
        top[name] = {"group_count": parsed.get("group_count"),
                     "atr1_unknown": parsed.get("atr1_unknown")}
        if i % 10 == 0 or i == len(todo):
            log("    разобрано {}/{}".format(i, len(todo)))

    with open(cache, "w", encoding="utf-8") as f:
        json.dump({"_parsed": sorted(todo), "entries": entries, "top": top},
                  f, ensure_ascii=False)
    return entries, top


# --------------------------------------------------------------------------
# тексты мода
# --------------------------------------------------------------------------
def load_mod_texts(bnp, fmt, names):
    """Возвращает (описание_источника, {язык: {msbt: {метка: entry}}})."""
    texts_member = "logs/texts.json"
    if texts_member in names:
        _, got = bnp_extract_members(bnp, [texts_member])
        if texts_member in got:
            data = json.loads(got[texts_member].decode("utf-8-sig"))
            return "logs/texts.json ({})".format(fmt), data

    # запасной путь: реальные .msbt внутри архива
    msg_members = [n for n in names
                   if n.lower().startswith("content/message/")
                   and n.lower().endswith(".msbt")]
    if not msg_members:
        raise RuntimeError(
            "в {} нет ни logs/texts.json, ни content/Message/**".format(bnp))
    _, got = bnp_extract_members(bnp, msg_members)
    result = {}
    for member in msg_members:
        msbt_name = member.split("content/Message/", 1)[-1]
        result[msbt_name] = parse_msbt_bytes(got[member], tag="mod").get(
            "entries", {})
    return "content/Message/** ({})".format(fmt), {MOD_LANG: result}


# --------------------------------------------------------------------------
# сравнение
# --------------------------------------------------------------------------
def contents_of(entry):
    return entry.get("contents", [])


def norm_file(name):
    """Приводит имя файла к .msbt."""
    if name.lower().endswith(".msyt"):
        return name[:-5] + ".msbt"
    return name


def label_sort_key(label):
    return (0, int(label), "") if label.isdigit() else (1, 0, label)


def build_records(mod_texts, vanilla_entries):
    records = []
    stats = collections.Counter()
    files = collections.Counter()

    for mod_file in sorted(mod_texts):
        msbt = norm_file(mod_file)
        mod_labels = mod_texts[mod_file]
        van_labels = vanilla_entries.get(msbt)

        if van_labels is None:
            files["new_file"] += 1
        else:
            files["existing"] += 1

        for label in sorted(mod_labels, key=label_sort_key):
            entry = mod_labels[label]
            contents = contents_of(entry)
            if not contents:
                stats["empty"] += 1
                continue

            rec = {"file": msbt, "label": label, "contents": contents}
            if "attributes" in entry:
                rec["attributes"] = entry["attributes"]

            if van_labels is None:
                rec["status"] = "new_file"
                stats["new_file"] += 1
            elif label not in van_labels:
                rec["status"] = "new"
                stats["new"] += 1
            else:
                van_contents = contents_of(van_labels[label])
                if van_contents == contents:
                    stats["same"] += 1
                    continue
                rec["status"] = "changed"
                rec["vanilla_contents"] = van_contents
                stats["changed"] += 1
            records.append(rec)

    return records, stats, files


# --------------------------------------------------------------------------
# запись чанков
# --------------------------------------------------------------------------
def write_chunks(records, clean=True):
    """Пишет чанки по CHUNK_SIZE записей. Возвращает число чанков."""
    if clean:
        for old in glob.glob(os.path.join(TO_TRANSLATE, "chunk_*.json")):
            os.unlink(old)
    total = (len(records) + CHUNK_SIZE - 1) // CHUNK_SIZE
    for idx in range(total):
        part = records[idx * CHUNK_SIZE:(idx + 1) * CHUNK_SIZE]
        path = os.path.join(TO_TRANSLATE, "chunk_{:03d}.json".format(idx + 1))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(part, f, ensure_ascii=False, indent=1)
            f.write("\n")
    return total


def write_manifest(records, stats, files, source, total_chunks):
    manifest = {
        "source": source,
        "mod_language": MOD_LANG,
        "target_language": TARGET_LANG,
        "chunk_size": CHUNK_SIZE,
        "chunks": total_chunks,
        "records": len(records),
        "records_by_status": dict(stats),
        "files": dict(files),
    }
    path = os.path.join(TO_TRANSLATE, "_manifest.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return manifest


def existing_chunks():
    return sorted(glob.glob(os.path.join(TO_TRANSLATE, "chunk_*.json")))


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Извлечение новых/изменённых текстов мода Second Wind")
    ap.add_argument("--bnp", help="путь к .bnp (по умолчанию input/*.bnp)")
    ap.add_argument("--stats", action="store_true", help="только статистика")
    ap.add_argument("--force", action="store_true", help="пересобрать кэш")
    args = ap.parse_args(argv)

    ensure_dirs()
    bnp = bnp_path(args.bnp)
    log("BNP: {}".format(bnp))

    log("[1/4] ванильные пакеты")
    us_files = open_pack(PACK_USEN)
    eu_files = open_pack(PACK_EURU)
    log("  Bootup_USen.pack: {}".format(list(us_files)))
    log("  Bootup_EUru.pack: {}".format(list(eu_files)))

    log("[2/4] содержимое мода")
    fmt, names = bnp_list(bnp)
    log("  формат архива: {}".format(fmt))
    source, mod_all = load_mod_texts(bnp, fmt, names)
    log("  источник текстов: {}".format(source))
    if MOD_LANG not in mod_all:
        raise KeyError("в текстах мода нет языка {}".format(MOD_LANG))
    mod_texts = {norm_file(k): v for k, v in mod_all[MOD_LANG].items()}
    log("  файлов с текстом: {}, меток: {}".format(
        len(mod_texts), sum(len(v) for v in mod_texts.values())))

    log("[3/4] ванильный USen через pymsyt")
    vanilla_entries, _top = load_vanilla_usen(us_files, list(mod_texts),
                                              force=args.force)

    log("[4/4] сравнение")
    records, stats, files = build_records(mod_texts, vanilla_entries)
    log("  новые файлы: {} | новые метки: {} | изменённые: {} | "
        "без изменений: {} | пустых: {}".format(
            stats["new_file"], stats["new"], stats["changed"],
            stats["same"], stats["empty"]))

    if args.stats:
        return 0

    total_chunks = write_chunks(records)
    manifest = write_manifest(records, stats, files, source, total_chunks)
    log("  записей к переводу: {}".format(manifest["records"]))
    log("  чанков по {}: {}".format(CHUNK_SIZE, total_chunks))
    log("  каталог: {}".format(TO_TRANSLATE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
