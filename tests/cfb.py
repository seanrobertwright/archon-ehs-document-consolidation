"""Minimal OLE compound file (MS-CFB, version 3) writer for synthetic test fixtures.

Builds the synthetic Outlook .msg fixtures. It writes a FAT, a mini FAT and mini stream
for streams under 4096 bytes, and a directory whose child trees are balanced binary
trees, so independent readers (olefile, extract-msg) accept the output.
"""

from __future__ import annotations

import struct

SECTOR, MINI, CUTOFF = 512, 64, 4096
FREE, END, FATSECT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD


def _key(name: str) -> tuple[int, str]:
    return (len(name), name.upper())


def write(tree: dict) -> bytes:
    """tree maps names to bytes (a stream) or to a nested dict (a storage)."""
    entries: list[dict] = [{"name": "Root Entry", "type": 5, "data": b"", "children": []}]

    def add(node: dict, parent: int) -> None:
        for name, value in node.items():
            index = len(entries)
            if isinstance(value, dict):
                entries.append({"name": name, "type": 1, "data": b"", "children": []})
                add(value, index)
            else:
                entries.append({"name": name, "type": 2, "data": bytes(value), "children": []})
            entries[parent]["children"].append(index)

    add(tree, 0)
    for entry in entries:
        entry.update(left=FREE, right=FREE, child=FREE)

    def balance(indexes: list[int]) -> int:
        if not indexes:
            return FREE
        indexes = sorted(indexes, key=lambda i: _key(entries[i]["name"]))
        mid = len(indexes) // 2
        root = indexes[mid]
        entries[root]["left"] = balance(indexes[:mid])
        entries[root]["right"] = balance(indexes[mid + 1 :])
        return root

    for entry in entries:
        entry["child"] = balance(entry["children"])

    # mini stream for small streams
    mini = bytearray()
    minifat: list[int] = []
    for entry in entries:
        if entry["type"] == 2 and 0 < len(entry["data"]) < CUTOFF:
            start = len(mini) // MINI
            count = -(-len(entry["data"]) // MINI)
            mini += entry["data"] + b"\x00" * (count * MINI - len(entry["data"]))
            minifat += [start + k + 1 for k in range(count - 1)] + [END]
            entry["start"] = start
        elif entry["type"] == 2 and not entry["data"]:
            entry["start"] = END
    sectors: list[bytes] = []
    fat: list[int] = []

    def place(data: bytes) -> int:
        if not data:
            return END
        count = -(-len(data) // SECTOR)
        start = len(sectors)
        for k in range(count):
            sectors.append(data[k * SECTOR : (k + 1) * SECTOR].ljust(SECTOR, b"\x00"))
            fat.append(start + k + 1 if k < count - 1 else END)
        return start

    entries[0]["start"] = place(bytes(mini))
    entries[0]["size"] = len(mini)
    for entry in entries:
        if entry["type"] == 2 and len(entry["data"]) >= CUTOFF:
            entry["start"] = place(entry["data"])
    minifat_raw = b"".join(struct.pack("<I", v) for v in minifat)
    minifat_raw += struct.pack("<I", FREE) * ((-len(minifat)) % (SECTOR // 4))
    minifat_start = place(minifat_raw) if minifat else END
    directory = bytearray()
    for entry in entries:
        name = entry["name"].encode("utf-16-le") + b"\x00\x00"
        size = entry.get("size", len(entry["data"])) if entry["type"] != 1 else 0
        start = entry.get("start", 0) if entry["type"] != 1 else 0
        directory += (name.ljust(64, b"\x00") + struct.pack("<HBB", len(name), entry["type"], 1)
                      + struct.pack("<III", entry["left"], entry["right"], entry["child"])
                      + b"\x00" * 16 + b"\x00" * 4 + b"\x00" * 16 + struct.pack("<IQ", start, size))
    directory += (b"\x00" * 64 + struct.pack("<HBB", 0, 0, 0) + struct.pack("<III", FREE, FREE, FREE) + b"\x00" * 48) * ((-len(entries)) % 4)
    dir_start = place(bytes(directory))
    # FAT sectors describe themselves too
    n_fat = 1
    while (len(sectors) + n_fat) > n_fat * (SECTOR // 4):
        n_fat += 1
    if n_fat > 109:
        raise ValueError("fixture too large for this writer")
    fat_start = len(sectors)
    fat += [FATSECT] * n_fat
    fat += [FREE] * (n_fat * (SECTOR // 4) - len(fat))
    for k in range(n_fat):
        sectors.append(b"".join(struct.pack("<I", v) for v in fat[k * 128 : (k + 1) * 128]))
    difat = [fat_start + k for k in range(n_fat)] + [FREE] * (109 - n_fat)
    header = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6)
              + b"\x00" * 6 + struct.pack("<IIIIIIIII", 0, n_fat, dir_start, 0, CUTOFF, minifat_start,
                                           1 if minifat else 0, END, 0)
              + b"".join(struct.pack("<I", v) for v in difat))
    assert len(header) == SECTOR
    return header + b"".join(sectors)


# ------------------------------------------------------------------ Outlook .msg
def _u(text: str) -> bytes:
    return text.encode("utf-16-le")


def _props(header: bytes, items: list[tuple[int, int, bytes]]) -> bytes:
    out = bytearray(header)
    for prop, ptype, value in items:
        out += struct.pack("<II", (prop << 16) | ptype, 0x6) + value.ljust(8, b"\x00")[:8]
    return bytes(out)


def _filetime(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> int:
    from datetime import datetime, timezone

    stamp = datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp()
    return int((stamp + 11_644_473_600) * 10_000_000)


def msg(subject: str, body: str, sent: tuple[int, ...], sender: str, to: str,
        attachments: list[tuple[str, bytes]] = (), embedded_subject: str | None = None) -> bytes:
    """A Unicode Outlook message with by-value attachments and an optional embedded message."""
    ft = _filetime(*sent)
    total = len(attachments) + (1 if embedded_subject else 0)
    tree: dict = {
        "__nameid_version1.0": {"__substg1.0_00020102": b"", "__substg1.0_00030102": b"", "__substg1.0_00040102": b""},
        "__substg1.0_001A001F": _u("IPM.Note"),
        "__substg1.0_0037001F": _u(subject),
        "__substg1.0_0C1A001F": _u(sender),
        "__substg1.0_0E04001F": _u(to),
        "__substg1.0_1000001F": _u(body),
        "__properties_version1.0": _props(
            b"\x00" * 8 + struct.pack("<IIII", 0, total, 0, total) + b"\x00" * 8,
            [(0x0039, 0x0040, struct.pack("<Q", ft)), (0x0E06, 0x0040, struct.pack("<Q", ft)), (0x0E07, 0x0003, struct.pack("<I", 0x1))],
        ),
    }
    for index, (name, data) in enumerate(attachments):
        tree[f"__attach_version1.0_#{index:08X}"] = {
            "__substg1.0_3707001F": _u(name),
            "__substg1.0_3704001F": _u(name[:8]),
            "__substg1.0_3001001F": _u(name),
            "__substg1.0_37010102": data,
            "__properties_version1.0": _props(b"\x00" * 8, [(0x3705, 0x0003, struct.pack("<I", 1)), (0x0E20, 0x0003, struct.pack("<I", len(data)))]),
        }
    if embedded_subject:
        tree[f"__attach_version1.0_#{len(attachments):08X}"] = {
            "__substg1.0_3001001F": _u(embedded_subject),
            "__properties_version1.0": _props(b"\x00" * 8, [(0x3705, 0x0003, struct.pack("<I", 5))]),
            "__substg1.0_3701000D": {
                "__substg1.0_001A001F": _u("IPM.Note"),
                "__substg1.0_0037001F": _u(embedded_subject),
                "__substg1.0_1000001F": _u("Forwarded message body."),
                "__properties_version1.0": _props(b"\x00" * 24, []),
            },
        }
    return write(tree)
