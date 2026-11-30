#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_build.py — независимая проверка собранного Bootup_EUru.pack.

Только читает файлы: открывает ``build/SecondWind_RU/romfs/Pack/Bootup_EUru.pack``
через ``oead``, снимает Yaz0, разбирает несколько ``.msbt`` через ``pymsyt`` и
печатает контрольные строки + сводку (число файлов, доля кириллицы в
переведённых метках, наличие метки ``[SW]``).

    python work/verify_build.py
"""

import glob
import io
import json
import os
import sys

import oead
import pymsyt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK = os.path.join(ROOT, "build", "SecondWind_RU", "romfs", "Pack",
                    "Bootup_EUru.pack")
TMP = os.path.join(ROOT, "work", "verify_tmp.msbt")
REPORT = os.path.join(ROOT, "work", "verify_report.txt")
SSARC = "Message/Msg_EUru.product.ssarc"

CONTROL = (
    ("QuestMsg/QL_SWMaskDeku.msbt", "QL_SWMaskDeku_Name"),
    ("QuestMsg/QL_SecondWind.msbt", "QL_SecondWind_Desc"),
    ("QuestMsg/QL_SaveOrdon.msbt", "QL_SaveOrdon_Step1"),
    ("StaticMsg/LocationMarker.msbt", "SheikahBlacksmith"),
    ("StaticMsg/Dungeon.msbt", "Dungeon200"),
    ("EventFlowMsg/SignboardWood.msbt", "Talk_OrdonGrave005"),
    ("EventFlowMsg/SignboardSheikah.msbt", "Talk_sheikahstone_runes"),
)


def mod_files():
    """Имена .msbt мода (из translated/chunk_*.json)."""
    names = set()
    for path in glob.glob(os.path.join(ROOT, "translated", "chunk_*.json")):
        with io.open(path, encoding="utf-8") as f:
            for rec in json.load(f):
                if rec.get("file"):
                    names.add(rec["file"])
    return sorted(names)


def mod_labels():
    """Пары (msbt-файл, метка), которые есть в переводе."""
    pairs = set()
    for path in glob.glob(os.path.join(ROOT, "translated", "chunk_*.json")):
        with io.open(path, encoding="utf-8") as f:
            for rec in json.load(f):
                if rec.get("file") and rec.get("label"):
                    pairs.add((rec["file"], rec["label"]))
    return pairs


def texts_of(entry):
    return [n["text"] for n in entry.get("contents", [])
            if isinstance(n, dict) and "text" in n]


def main():
    if not os.path.isfile(PACK):
        print("нет пакета {}".format(PACK))
        return 1
    with open(PACK, "rb") as f:
        raw = f.read()
    sarc = oead.Sarc(raw)
    payload = None
    for member in sarc.get_files():
        if member.name == SSARC:
            payload = bytes(member.data)
            break
    if payload is None:
        print("нет {} в пакете".format(SSARC))
        return 1
    yaz0 = payload[:4] == b"Yaz0"
    if yaz0:
        payload = oead.yaz0.decompress(payload)
    inner = oead.Sarc(payload)
    files = {f.name: bytes(f.data) for f in inner.get_files()}
    print("пакет: {} ({})".format(PACK, len(raw)))
    print("ssarc: {} файлов, Yaz0={}".format(len(files), yaz0))

    cyr = 0
    total = 0
    for name, label in CONTROL:
        data = files.get(name)
        if data is None:
            print("  {}: НЕТ ФАЙЛА".format(name))
            continue
        with open(TMP, "wb") as f:
            f.write(data)
        entries = pymsyt.parse_msbt(TMP)["entries"]
        entry = entries.get(label)
        if entry is None:
            print("  {}:{} — НЕТ МЕТКИ".format(name, label))
            continue
        texts = [n["text"] for n in entry["contents"]
                 if isinstance(n, dict) and "text" in n]
        text = " | ".join(texts)
        ok = any(u"\u0400" <= ch <= u"\u04ff" for ch in text)
        total += 1
        cyr += 1 if ok else 0
        print("  {}:{} -> {}".format(
            name, label, text.replace("\n", "\\n")[:90]))
    print("кириллица в контрольных метках: {}/{}".format(cyr, total))

    # сквозная проверка: ни в одном переведённом .msbt нет буквы «ё»
    names = mod_files()
    labels = mod_labels()
    missing = 0
    yo = 0
    yo_vanilla = 0
    parsed = 0
    offenders = []
    for name in names:
        data = files.get(name)
        if data is None:
            missing += 1
            continue
        with open(TMP, "wb") as f:
            f.write(data)
        try:
            entries = pymsyt.parse_msbt(TMP)["entries"]
        except Exception as exc:  # noqa: BLE001 - диагностика разбора
            print("  {}: не разобран ({})".format(name, exc))
            continue
        parsed += 1
        for label, entry in entries.items():
            ours = (name, label) in labels
            for text in texts_of(entry):
                if u"ё" not in text and u"Ё" not in text:
                    continue
                n = text.count(u"ё") + text.count(u"Ё")
                if ours:
                    yo += n
                    offenders.append((name, label, text))
                else:
                    yo_vanilla += n
    print("файлов мода: {}, переведённых меток: {}, разобрано: {}, "
          "нет в пакете: {}".format(len(names), len(labels), parsed, missing))
    print("букв «ё»/«Ё» в наших метках: {} "
          "(в ванильных строках тех же файлов: {})".format(yo, yo_vanilla))
    for name, label, text in offenders:
        print("  ё -> {}:{} — {}".format(
            name, label, text.replace("\n", "\\n")[:70]))

    report = [
        u"pack: {} ({} байт)".format(PACK, len(raw)),
        u"ssarc: {} файлов, Yaz0={}".format(len(files), yaz0),
        u"контрольные метки с кириллицей: {}/{}".format(cyr, total),
        u"файлов мода: {}, переведённых меток: {}, разобрано: {}, "
        u"нет в пакете: {}".format(len(names), len(labels), parsed, missing),
        u"букв «ё»/«Ё» в наших метках: {} "
        u"(в ванильных строках тех же файлов: {})".format(yo, yo_vanilla),
        u"итог: {}".format(
            u"OK" if (cyr == total and yo == 0 and missing == 0) else u"FAIL"),
    ]
    with io.open(REPORT, "w", encoding="utf-8", newline="\n") as f:
        f.write(u"\n".join(report) + u"\n")
    print(u"отчёт: {}".format(REPORT))

    if os.path.isfile(TMP):
        os.remove(TMP)
    return 0 if cyr == total and yo == 0 and missing == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
