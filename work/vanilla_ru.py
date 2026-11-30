#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vanilla_ru.py — как называется ванильный предмет в русской версии игры.

Мод часто упоминает ванильные предметы (Fortified Pumpkin, Fresh Milk…).
Чтобы перевод совпадал с официальной локализацией, скрипт достаёт
названия прямо из ``input/Bootup_EUru.pack`` и парную английскую строку
из ``input/Bootup_USen.pack``.

    python work/vanilla_ru.py "Fortified Pumpkin" "Fresh Milk"

Ищет подстроку (без учёта регистра) в текстовых узлах ванильных ``.msbt``
(по умолчанию — ``ActorType/Item.msbt`` и ``ActorType/CookResult.msbt``;
другие файлы задаются ключом ``--msbt``). Результат — ``work/vanilla_ru.txt``
(UTF-8) и stdout. Скрипт только читает архивы.
"""

import io
import os
import sys

import oead
import pymsyt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INPUT = os.path.join(ROOT, "input")
OUT = os.path.join(ROOT, "work", "vanilla_ru.txt")
TMP = os.path.join(ROOT, "work", "vanilla_tmp.msbt")
SSARC = "Message/Msg_%s.product.ssarc"
DEFAULT_MSBT = ("ActorType/Item.msbt", "ActorType/CookResult.msbt")


def open_pack(path, ssarc_name):
    with open(path, "rb") as f:
        raw = f.read()
    sarc = oead.Sarc(raw)
    payload = None
    for member in sarc.get_files():
        if member.name == ssarc_name:
            payload = bytes(member.data)
            break
    if payload is None:
        raise ValueError("нет {} в {}".format(ssarc_name, path))
    if payload[:4] == b"Yaz0":
        payload = oead.yaz0.decompress(payload)
    inner = oead.Sarc(payload)
    return {f.name: bytes(f.data) for f in inner.get_files()}


def parse(data):
    with open(TMP, "wb") as f:
        f.write(data)
    return pymsyt.parse_msbt(TMP)


def texts(entry):
    out = []
    for node in entry.get("contents", []):
        if isinstance(node, dict) and "text" in node:
            out.append(node["text"])
    return out


def main(argv):
    needles = [a.lower() for a in argv[1:] if not a.startswith("--")]
    msbts = list(DEFAULT_MSBT)
    if "--msbt" in argv:
        msbts = argv[argv.index("--msbt") + 1].split(",")
    if not needles:
        print("usage: python work/vanilla_ru.py <фрагмент> [...]")
        return 2

    ru_files = open_pack(os.path.join(INPUT, "Bootup_EUru.pack"),
                         SSARC % "EUru")
    en_files = open_pack(os.path.join(INPUT, "Bootup_USen.pack"),
                         SSARC % "USen")

    lines = []
    for name in msbts:
        if name not in en_files or name not in ru_files:
            lines.append("== {}: нет в паке".format(name))
            continue
        en = parse(en_files[name])["entries"]
        ru = parse(ru_files[name])["entries"]
        for label in sorted(en):
            en_texts = texts(en[label])
            if not any(n in t.lower() for n in needles for t in en_texts):
                continue
            ru_texts = texts(ru[label]) if label in ru else []
            for i, t in enumerate(en_texts):
                if not any(n in t.lower() for n in needles):
                    continue
                r = ru_texts[i] if i < len(ru_texts) else u"(нет)"
                lines.append("== {}:{}".format(name, label))
                lines.append("   EN: {}".format(t.replace("\n", "\\n")))
                lines.append("   RU: {}".format(r.replace("\n", "\\n")))
    text = "\n".join(lines) + "\n"
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("written {}".format(OUT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
