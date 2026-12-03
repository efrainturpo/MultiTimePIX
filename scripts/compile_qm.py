# -*- coding: utf-8 -*-
"""Compile Qt Linguist .ts XML files into binary .qm files without external lrelease."""

import os
import struct
import xml.etree.ElementTree as ET
from typing import Dict, List, Tuple

QM_MAGIC = b"\x3c\xb8\x64\x18\xca\xef\x9c\x95\xcd\x21\x1c\xbf\x60\xa1\xbd\xdd"
TAG_HASHES = 0x42
TAG_MESSAGES = 0x69
MSG_END = 0x01
MSG_TRANSLATION = 0x03
MSG_SOURCE_TEXT = 0x06
MSG_CONTEXT = 0x07


def qt_elf_hash(data: bytes) -> int:
    """Compute Qt's ELF hash over UTF-8 source text bytes."""
    h = 0
    for byte in data:
        h = ((h << 4) + byte) & 0xFFFFFFFF
        g = h & 0xF0000000
        if g:
            h ^= g >> 24
        h &= ~g & 0xFFFFFFFF
    return h if h != 0 else 1


def compile_ts_to_qm(ts_path: str, qm_path: str) -> int:
    """Parse a .ts XML file and write a binary .qm file.

    Returns:
        Number of compiled translation entries.
    """
    tree = ET.parse(ts_path)
    root = tree.getroot()

    entries: List[Tuple[str, str, str]] = []
    for ctx_elem in root.findall("context"):
        ctx_name = (ctx_elem.findtext("name") or "").strip()
        for msg_elem in ctx_elem.findall("message"):
            source = msg_elem.findtext("source") or ""
            trans_elem = msg_elem.find("translation")
            if trans_elem is None:
                continue
            trans_type = trans_elem.get("type", "")
            if trans_type in ("unfinished", "vanished", "obsolete"):
                continue
            translation = trans_elem.text or ""
            if source and translation:
                entries.append((ctx_name, source, translation))

    messages_buf = bytearray()
    hash_entries: List[Tuple[int, int]] = []

    for ctx_name, source, translation in entries:
        offset = len(messages_buf)
        src_bytes = source.encode("utf-8")
        ctx_bytes = ctx_name.encode("utf-8")
        trans_bytes = translation.encode("utf-16be")

        messages_buf.append(MSG_TRANSLATION)
        messages_buf.extend(struct.pack(">I", len(trans_bytes)))
        messages_buf.extend(trans_bytes)

        messages_buf.append(MSG_SOURCE_TEXT)
        messages_buf.extend(struct.pack(">I", len(src_bytes)))
        messages_buf.extend(src_bytes)

        messages_buf.append(MSG_CONTEXT)
        messages_buf.extend(struct.pack(">I", len(ctx_bytes)))
        messages_buf.extend(ctx_bytes)

        messages_buf.append(MSG_END)
        hash_entries.append((qt_elf_hash(src_bytes), offset))

    hash_entries.sort(key=lambda pair: pair[0])
    hashes_buf = bytearray()
    for h_val, offset in hash_entries:
        hashes_buf.extend(struct.pack(">II", h_val, offset))

    os.makedirs(os.path.dirname(os.path.abspath(qm_path)), exist_ok=True)
    with open(qm_path, "wb") as out_file:
        out_file.write(QM_MAGIC)
        out_file.write(struct.pack(">BI", TAG_HASHES, len(hashes_buf)))
        out_file.write(hashes_buf)
        out_file.write(struct.pack(">BI", TAG_MESSAGES, len(messages_buf)))
        out_file.write(messages_buf)

    return len(entries)


if __name__ == "__main__":
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    i18n_dir = os.path.join(repo_root, "i18n")
    for fname in os.listdir(i18n_dir):
        if fname.endswith(".ts"):
            ts_file = os.path.join(i18n_dir, fname)
            qm_file = os.path.join(i18n_dir, fname[:-3] + ".qm")
            count = compile_ts_to_qm(ts_file, qm_file)
            print(f"Compiled {count} messages -> {qm_file}")
