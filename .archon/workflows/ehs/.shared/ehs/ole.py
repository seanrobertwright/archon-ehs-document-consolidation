"""Read-only reader for OLE compound files (MS-CFB), the container of .doc, .xls, .ppt and .msg.

Standard library only, so inventory can expand Outlook attachments with no package access.
Documents are untrusted: every sector chain is bounded and checked for cycles, and a
malformed file raises OleError instead of looping or allocating without limit. Nothing in
the file is executed; macro storages are only reported as present.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
FREESECT, ENDOFCHAIN, FATSECT, DIFSECT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFC
NOSTREAM = 0xFFFFFFFF
MAX_STREAM_BYTES = 256 * 1024 * 1024
MAX_ENTRIES = 100_000
MAX_DEPTH = 64  # storage nesting; real files use two or three levels


class OleError(ValueError):
    """The bytes are not a well-formed compound file."""


@dataclass
class Entry:
    name: str
    kind: int  # 1 storage, 2 stream, 5 root
    start: int
    size: int
    left: int
    right: int
    child: int
    children: dict[str, int] = field(default_factory=dict)  # lower-cased name -> entry index


class OleFile:
    def __init__(self, data: bytes):
        if len(data) < 512 or not data.startswith(MAGIC):
            raise OleError("not an OLE compound file")
        self.data = data
        (minor, major, order, sector_shift, mini_shift) = struct.unpack_from("<HHHHH", data, 0x18)
        if order != 0xFFFE or major not in (3, 4) or sector_shift not in (9, 12) or mini_shift != 6:
            raise OleError("unsupported compound file header")
        self.sector_size = 1 << sector_shift
        self.mini_size = 1 << mini_shift
        (n_fat, first_dir, _txn, self.mini_cutoff, first_minifat, n_minifat, first_difat, n_difat) = struct.unpack_from(
            "<IIIIIIII", data, 0x2C
        )
        if self.mini_cutoff != 4096:
            raise OleError("unexpected mini stream cutoff")
        self.max_sector = max(0, (len(data) - self.sector_size) // self.sector_size)
        difat = list(struct.unpack_from("<109I", data, 0x4C))
        sector, seen = first_difat, set()
        for _ in range(n_difat):
            if sector in (ENDOFCHAIN, FREESECT) or sector in seen:
                break
            seen.add(sector)
            block = self._sector(sector)
            per = self.sector_size // 4 - 1
            difat.extend(struct.unpack_from(f"<{per}I", block, 0))
            sector = struct.unpack_from("<I", block, per * 4)[0]
        fat_sectors = [s for s in difat if s not in (FREESECT, ENDOFCHAIN)][:n_fat]
        if len(fat_sectors) < n_fat:
            raise OleError("FAT sector list truncated")
        per = self.sector_size // 4
        self.fat: list[int] = []
        for s in fat_sectors:
            self.fat.extend(struct.unpack_from(f"<{per}I", self._sector(s), 0))
        self.entries = self._read_directory(first_dir)
        root = self.entries[0]
        if root.kind != 5:
            raise OleError("first directory entry is not the root")
        self.ministream = self._chain_bytes(root.start, root.size) if root.size else b""
        self.minifat: list[int] = []
        if n_minifat and first_minifat not in (ENDOFCHAIN, FREESECT):
            raw = self._chain_bytes(first_minifat, None)
            self.minifat = list(struct.unpack_from(f"<{len(raw) // 4}I", raw, 0))
        self._link_all()

    # ---------- low level
    def _sector(self, number: int) -> bytes:
        if number > self.max_sector:
            raise OleError(f"sector {number} beyond end of file")
        offset = (number + 1) * self.sector_size
        return self.data[offset : offset + self.sector_size]

    def _chain(self, start: int, table: list[int], limit: int) -> list[int]:
        chain, seen, sector = [], set(), start
        while sector != ENDOFCHAIN:
            if sector >= len(table) or sector in seen or sector in (FREESECT, FATSECT, DIFSECT):
                raise OleError("broken or cyclic sector chain")
            seen.add(sector)
            chain.append(sector)
            if len(chain) > limit:
                raise OleError("sector chain exceeds the size limit")
            sector = table[sector]
        return chain

    def _chain_bytes(self, start: int, size: int | None) -> bytes:
        limit = (MAX_STREAM_BYTES // self.sector_size) + 1
        out = b"".join(self._sector(s) for s in self._chain(start, self.fat, limit))
        return out if size is None else out[:size]

    def _mini_bytes(self, start: int, size: int) -> bytes:
        limit = (self.mini_cutoff // self.mini_size) + 1
        parts = []
        for s in self._chain(start, self.minifat, limit):
            offset = s * self.mini_size
            if offset >= len(self.ministream):
                raise OleError("mini sector beyond mini stream")
            parts.append(self.ministream[offset : offset + self.mini_size])
        return b"".join(parts)[:size]

    def _read_directory(self, first: int) -> list[Entry]:
        raw = self._chain_bytes(first, None)
        entries = []
        for offset in range(0, len(raw) - 127, 128):
            if len(entries) >= MAX_ENTRIES:
                raise OleError("too many directory entries")
            name_len, kind = struct.unpack_from("<HB", raw, offset + 64)
            name = raw[offset : offset + max(0, min(name_len, 64) - 2)].decode("utf-16-le", "replace")
            left, right, child = struct.unpack_from("<III", raw, offset + 68)
            start, size = struct.unpack_from("<IQ", raw, offset + 116)
            if self.sector_size == 512:
                size &= 0xFFFFFFFF  # version 3 files leave the high half undefined
            entries.append(Entry(name, kind, start, size, left, right, child))
        if not entries:
            raise OleError("empty directory")
        return entries

    def _link_all(self) -> None:
        """Flatten each storage's red-black tree of children into a name map.

        Iterative and linear: every directory entry may belong to exactly one storage, so a
        crafted file that shares subtrees between storages, or nests storages in a cycle, is
        rejected instead of being walked repeatedly. Storage nesting is capped at MAX_DEPTH.
        """
        owned: set[int] = {0}
        pending = [(0, 0)]  # (storage index, nesting depth)
        while pending:
            index, depth = pending.pop()
            if depth > MAX_DEPTH:
                raise OleError("storages nested too deeply")
            entry = self.entries[index]
            stack = [entry.child]
            while stack:
                i = stack.pop()
                if i == NOSTREAM:
                    continue
                if i >= len(self.entries) or i in owned:
                    raise OleError("invalid or shared directory link")
                owned.add(i)
                child = self.entries[i]
                entry.children[child.name.lower()] = i
                stack.extend((child.left, child.right))
                if child.kind == 1:
                    pending.append((i, depth + 1))

    # ---------- public
    def _resolve(self, path: str) -> Entry | None:
        entry = self.entries[0]
        for part in [p for p in path.split("/") if p]:
            i = entry.children.get(part.lower())
            if i is None:
                return None
            entry = self.entries[i]
        return entry

    def exists(self, path: str) -> bool:
        return self._resolve(path) is not None

    def listdir(self, path: str = "") -> list[str]:
        entry = self._resolve(path)
        if entry is None:
            return []
        return [self.entries[i].name for i in entry.children.values()]

    def is_storage(self, path: str) -> bool:
        entry = self._resolve(path)
        return entry is not None and entry.kind in (1, 5)

    def read(self, path: str) -> bytes:
        entry = self._resolve(path)
        if entry is None or entry.kind != 2:
            raise KeyError(path)
        if entry.size > MAX_STREAM_BYTES:
            raise OleError(f"stream {path} exceeds the size limit")
        if entry.size < self.mini_cutoff:
            return self._mini_bytes(entry.start, entry.size) if entry.size else b""
        return self._chain_bytes(entry.start, entry.size)

    def has_macros(self) -> bool:
        names = {n.lower() for n in self.listdir("")}
        return bool(names & {"macros", "_vba_project_cur", "vba"}) or any(
            self.is_storage(n) and "vba" in {c.lower() for c in self.listdir(n)} for n in self.listdir("")
        )


def kind_of(ole: OleFile) -> str:
    """Identify the application from the streams present; the extension is not trusted."""
    names = {n.lower() for n in ole.listdir("")}
    if "worddocument" in names:
        return "doc"
    if "workbook" in names or "book" in names:
        return "xls"
    if "powerpoint document" in names:
        return "ppt"
    if "__properties_version1.0" in names or any(n.startswith("__substg1.0_") for n in names):
        return "msg"
    return "ole"
