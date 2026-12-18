"""Text from legacy binary Office files and Outlook .msg, standard library only.

Word 97-2003 (.doc) through its piece table, Excel 97-2003 (.xls) BIFF8 cell records,
PowerPoint 97-2003 (.ppt) text atoms mapped to slides and notes, and Outlook .msg
properties with by-value attachments. Every parser is bounded; malformed input raises
LegacyError or ole.OleError and is reported by the caller, never executed.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

from . import clock
from .ole import OleFile

MAX_RECORDS = 2_000_000  # per file, shared by every pass over it
MAX_DOC_CHARS = 20_000_000
MAX_SHEETS = 1_000
MAX_CELLS = 1_000_000


class LegacyError(ValueError):
    """The file is damaged or uses a variant this reader does not handle."""


class Encrypted(Exception):
    """The file is password protected."""


@dataclass
class Parsed:
    segments: list[tuple[str, str]] = field(default_factory=list)
    exceptions: list[tuple[str, str]] = field(default_factory=list)
    units: int = 0
    empty_units: int = 0


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f]")


def _plain(text: str) -> str:
    return _CONTROL.sub(" ", text)


# ================================================================ Word 97-2003
def _strip_fields(text: str) -> str:
    """Keep field results, drop field instructions: 0x13 instr [0x14 result] 0x15."""
    out, stack = [], []  # stack holds True while inside instruction text
    for ch in text:
        if ch == "\x13":
            stack.append(True)
        elif ch == "\x14" and stack:
            stack[-1] = False
        elif ch == "\x15" and stack:
            stack.pop()
        elif not (stack and stack[-1]):
            out.append(ch)
    return "".join(out)


def parse_doc(ole: OleFile) -> Parsed:
    word = ole.read("WordDocument")
    if len(word) < 0x200 or struct.unpack_from("<H", word, 0)[0] != 0xA5EC:
        raise LegacyError("WordDocument stream has no Word 97 FIB")
    n_fib, = struct.unpack_from("<H", word, 2)
    flags, = struct.unpack_from("<H", word, 0x0A)
    if flags & 0x0100:
        raise Encrypted("Word document is encrypted")
    if n_fib < 0x00C1:
        raise LegacyError(f"Word 6/95 format (nFib {n_fib:#x}) is not read")
    csw, = struct.unpack_from("<H", word, 0x20)
    lw_at = 0x22 + csw * 2
    cslw, = struct.unpack_from("<H", word, lw_at)
    lw = lw_at + 2
    ccp = list(struct.unpack_from("<11i", word, lw + 12))  # ccpText .. ccpHdrTxbx (index 3..13 of FibRgLw97)
    fc_at = lw + cslw * 4 + 2
    fc_clx, lcb_clx = struct.unpack_from("<II", word, fc_at + 33 * 8)
    table = ole.read("1Table" if flags & 0x0200 else "0Table")
    if lcb_clx == 0 or fc_clx + lcb_clx > len(table):
        raise LegacyError("piece table missing or out of range")
    clx = table[fc_clx : fc_clx + lcb_clx]
    pos = 0
    while pos < len(clx) and clx[pos] == 0x01:  # Prc entries carry formatting only
        cb, = struct.unpack_from("<h", clx, pos + 1)
        pos += 3 + max(cb, 0)
    if pos >= len(clx) or clx[pos] != 0x02:
        raise LegacyError("piece table not found in Clx")
    lcb, = struct.unpack_from("<I", clx, pos + 1)
    plc = clx[pos + 5 : pos + 5 + lcb]
    n = (len(plc) - 4) // 12
    if n <= 0:
        raise LegacyError("empty piece table")
    cps = struct.unpack_from(f"<{n + 1}I", plc, 0)
    # Only the stories' own characters are ever used, so collection stops there; a piece table
    # that claims more text than the stories, or points outside the stream, cannot amplify.
    needed = sum(max(c, 0) for c in ccp[:8])
    if needed > MAX_DOC_CHARS:
        raise LegacyError(f"document claims {needed} characters, over the {MAX_DOC_CHARS} limit")
    chars: list[str] = []
    total = 0
    for i in range(n):
        if total >= needed:
            break
        start, end = cps[i], cps[i + 1]
        if end < start:
            raise LegacyError("invalid piece boundaries")
        fc, = struct.unpack_from("<I", plc, (n + 1) * 4 + i * 8 + 2)
        count = min(end - start, needed - total)
        if fc & 0x40000000:
            offset, width, encoding = (fc & 0x3FFFFFFF) // 2, 1, "cp1252"
        else:
            offset, width, encoding = fc & 0x3FFFFFFF, 2, "utf-16-le"
        if offset + count * width > len(word):
            raise LegacyError("piece points outside the WordDocument stream")
        chars.append(word[offset : offset + count * width].decode(encoding, "replace"))
        total += count
    text = "".join(chars)
    stories = ["main text", "footnotes", "headers and footers", None, "comments", "endnotes", "text boxes", "header text boxes"]
    # ccp indexes: 0 text, 1 footnotes, 2 headers, 3 reserved (macro), 4 comments, 5 endnotes, 6 textboxes, 7 header textboxes
    lengths = [ccp[0], ccp[1], ccp[2], ccp[3], ccp[4], ccp[5], ccp[6], ccp[7]]
    result = Parsed(units=1)
    cursor = 0
    for name, length in zip(stories, lengths):
        length = max(length, 0)
        story = text[cursor : cursor + length]
        cursor += length
        if name is None or not story:
            continue
        story = _strip_fields(story).replace("\x07\r\x07", "\n").replace("\x07\x07", "\n").replace("\x07", " | ")
        story = _plain(story.replace("\r", "\n").replace("\x0c", "\n"))
        if name != "main text":
            if story.strip():
                result.segments.append((name, story))
            continue
        paragraphs = [p for p in story.split("\n")]
        for first in range(0, len(paragraphs), 40):
            chunk = "\n".join(paragraphs[first : first + 40])
            if chunk.strip():
                result.segments.append((f"paragraphs {first + 1}-{min(first + 40, len(paragraphs))}", chunk))
    return result


# ================================================================ Excel 97-2003
def _records(stream: bytes, start: int, budget: list[int]):
    """BIFF records from an absolute offset. budget is shared by every pass over one file."""
    pos = start
    while pos + 4 <= len(stream):
        kind, length = struct.unpack_from("<HH", stream, pos)
        budget[0] -= 1
        if budget[0] < 0:
            raise LegacyError("record count exceeds the limit")
        yield pos, kind, stream[pos + 4 : pos + 4 + length]
        pos += 4 + length


class _Chunks:
    """Reads across SST + CONTINUE records, honouring the re-sent high-byte flag."""

    def __init__(self, chunks: list[bytes]):
        self.chunks, self.i, self.pos = chunks, 0, 0

    def _need(self, n: int) -> None:
        if self.pos + n > len(self.chunks[self.i]):
            if self.pos == len(self.chunks[self.i]) and self.i + 1 < len(self.chunks):
                self.i, self.pos = self.i + 1, 0
            if self.pos + n > len(self.chunks[self.i]):
                raise LegacyError("shared string table truncated")

    def take(self, n: int) -> bytes:
        out = b""
        while n:
            if self.pos >= len(self.chunks[self.i]):
                if self.i + 1 >= len(self.chunks):
                    raise LegacyError("shared string table truncated")
                self.i, self.pos = self.i + 1, 0
            part = self.chunks[self.i][self.pos : self.pos + n]
            self.pos += len(part)
            n -= len(part)
            out += part
        return out

    def u8(self) -> int:
        return self.take(1)[0]

    def u16(self) -> int:
        return struct.unpack("<H", self.take(2))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def chars(self, count: int, high: bool) -> str:
        parts = []
        while count:
            if self.pos >= len(self.chunks[self.i]):
                if self.i + 1 >= len(self.chunks):
                    raise LegacyError("shared string table truncated")
                self.i, self.pos = self.i + 1, 0
                high = bool(self.chunks[self.i][0] & 1)  # each CONTINUE restates the width
                self.pos = 1
            width = 2 if high else 1
            room = (len(self.chunks[self.i]) - self.pos) // width
            take = min(count, max(room, 0))
            if take == 0:
                raise LegacyError("shared string table misaligned")
            raw = self.chunks[self.i][self.pos : self.pos + take * width]
            self.pos += take * width
            parts.append(raw.decode("utf-16-le" if high else "latin-1", "replace"))
            count -= take
        return "".join(parts)


def _unicode_string(data: bytes, pos: int, cch_bytes: int = 2) -> tuple[str, int]:
    cch = data[pos] if cch_bytes == 1 else struct.unpack_from("<H", data, pos)[0]
    pos += cch_bytes
    flags = data[pos]
    pos += 1
    if flags & 0x08:
        pos += 2
    if flags & 0x04:
        pos += 4
    if flags & 0x01:
        return data[pos : pos + cch * 2].decode("utf-16-le", "replace"), pos + cch * 2
    return data[pos : pos + cch].decode("latin-1", "replace"), pos + cch


def _rk(value: int) -> float:
    if value & 0x02:
        number = float(value >> 2 if not value & 0x80000000 else (value >> 2) - (1 << 30))
    else:
        number = struct.unpack("<d", struct.pack("<Q", (value & 0xFFFFFFFC) << 32))[0]
    return number / 100 if value & 0x01 else number


def _num(value: float) -> str:
    return str(int(value)) if value == int(value) and abs(value) < 1e15 else f"{value:.15g}"


def _col(index: int) -> str:
    letters, index = "", index + 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def parse_xls(ole: OleFile) -> Parsed:
    name = "Workbook" if ole.exists("Workbook") else "Book"
    stream = ole.read(name)
    if name == "Book":
        raise LegacyError("Excel 5/95 workbook (BIFF5) is not read")
    sheets: dict[int, str] = {}
    sst_chunks: list[bytes] = []
    in_sst = False
    external = False
    budget = [MAX_RECORDS]
    for pos, kind, data in _records(stream, 0, budget):
        if kind == 0x0809 and pos == 0 and struct.unpack_from("<H", data, 0)[0] != 0x0600:
            raise LegacyError("not a BIFF8 workbook")
        if kind == 0x002F:
            raise Encrypted("workbook is encrypted")
        if kind == 0x0085 and len(data) >= 8:
            offset, = struct.unpack_from("<I", data, 0)
            if data[5] == 0x00 and 0 < offset < len(stream):  # worksheets only; offsets in range
                sheets[offset] = _unicode_string(data, 6, 1)[0]
                if len(sheets) > MAX_SHEETS:
                    raise LegacyError(f"more than {MAX_SHEETS} worksheets")
        if kind == 0x00FC:
            sst_chunks, in_sst = [data], True
            continue
        if kind == 0x003C and in_sst:
            sst_chunks.append(data)
            continue
        in_sst = False
        if kind == 0x01AE and len(data) >= 4:
            cch, = struct.unpack_from("<H", data, 2)
            if cch not in (0x0401, 0x3A01):
                external = True
    shared: list[str] = []
    if sst_chunks:
        reader = _Chunks(sst_chunks)
        reader.take(4)
        unique = reader.u32()
        for _ in range(min(unique, MAX_CELLS)):
            cch = reader.u16()
            flags = reader.u8()
            runs = reader.u16() if flags & 0x08 else 0
            ext = reader.u32() if flags & 0x04 else 0
            shared.append(reader.chars(cch, bool(flags & 0x01)))
            if runs:
                reader.take(runs * 4)
            if ext:
                reader.take(ext)
    result = Parsed()
    for offset, sheet in sorted(sheets.items()):
        cells: dict[tuple[int, int], str] = {}
        pending_string: tuple[int, int] | None = None
        started = False
        for pos, kind, data in _records(stream, offset, budget):
            if kind == 0x0809:
                if started:
                    break
                started = True
                continue
            if kind == 0x000A:
                break
            if len(cells) > MAX_CELLS:
                raise LegacyError("cell count exceeds the limit")
            try:
                if kind == 0x00FD:
                    row, col, _, isst = struct.unpack_from("<HHHI", data, 0)
                    cells[(row, col)] = shared[isst] if isst < len(shared) else ""
                elif kind == 0x0204:
                    row, col = struct.unpack_from("<HH", data, 0)
                    cells[(row, col)] = _unicode_string(data, 6)[0]
                elif kind == 0x0203:
                    row, col, _, value = struct.unpack_from("<HHHd", data, 0)
                    cells[(row, col)] = _num(value)
                elif kind == 0x027E:
                    row, col, _, rk = struct.unpack_from("<HHHI", data, 0)
                    cells[(row, col)] = _num(_rk(rk))
                elif kind == 0x00BD:
                    row, first = struct.unpack_from("<HH", data, 0)
                    for k in range((len(data) - 6) // 6):
                        rk, = struct.unpack_from("<I", data, 4 + k * 6 + 2)
                        cells[(row, first + k)] = _num(_rk(rk))
                elif kind == 0x0006:
                    row, col = struct.unpack_from("<HH", data, 0)
                    value = data[6:14]
                    if value[6:8] == b"\xff\xff":
                        if value[0] == 0x00:
                            pending_string = (row, col)
                        elif value[0] == 0x01:
                            cells[(row, col)] = "TRUE" if value[2] else "FALSE"
                    else:
                        cells[(row, col)] = _num(struct.unpack("<d", value)[0])
                elif kind == 0x0207 and pending_string is not None:
                    cells[pending_string] = _unicode_string(data, 0)[0]
                    pending_string = None
                elif kind == 0x0205:
                    row, col, _, val, is_error = struct.unpack_from("<HHHBB", data, 0)
                    if not is_error:
                        cells[(row, col)] = "TRUE" if val else "FALSE"
            except (struct.error, IndexError):
                result.exceptions.append(("corrupt_record", f"sheet {sheet}: unreadable cell record {kind:#06x}"))
        result.units += 1
        rows: dict[int, list[str]] = {}
        keys = sorted(k for k, v in cells.items() if v.strip())
        for row, col in keys:
            rows.setdefault(row, []).append(f"{_col(col)}{row + 1}={_plain(cells[(row, col)]).strip()}")
        text = "\n".join("; ".join(v) for _, v in sorted(rows.items()))
        if len(text.strip()) < 5:
            result.empty_units += 1
            continue
        first, last = keys[0], keys[-1]
        result.segments.append((f"sheet {sheet}!{_col(first[1])}{first[0] + 1}:{_col(last[1])}{last[0] + 1}", text))
    if external:
        result.exceptions.append(("external_links", "workbook links to other files"))
    return result


# ================================================================ PowerPoint 97-2003
TEXT_CHARS, TEXT_BYTES = 0x0FA0, 0x0FA8
SLWT, SLIDE_PERSIST, SLIDE, NOTES, NOTES_ATOM = 0x0FF0, 0x03F3, 0x03EE, 0x03F0, 0x03F1
PERSIST_DIR = 0x1772


def _ppt_walk(stream: bytes, start: int, end: int, depth: int, visit, budget: list[int]) -> None:
    pos = start
    while pos + 8 <= end:
        ver_inst, kind, length = struct.unpack_from("<HHI", stream, pos)
        body = pos + 8
        if body + length > end:
            raise LegacyError("PowerPoint record overruns its container")
        budget[0] -= 1
        if budget[0] < 0:
            raise LegacyError("record count exceeds the limit")
        container = (ver_inst & 0x000F) == 0x000F
        if visit(pos, kind, ver_inst >> 4, body, length, depth) is not False and container and depth < 32:
            _ppt_walk(stream, body, body + length, depth + 1, visit, budget)
        pos = body + length


def _atom_text(stream: bytes, kind: int, body: int, length: int) -> str:
    raw = stream[body : body + length]
    text = raw.decode("utf-16-le", "replace") if kind == TEXT_CHARS else raw.decode("latin-1", "replace")
    return "" if text.strip() == "*" else text  # "*" is the slide-number placeholder, not content


def parse_ppt(ole: OleFile) -> Parsed:
    stream = ole.read("PowerPoint Document")
    if ole.exists("EncryptedSummary"):
        raise Encrypted("presentation is encrypted")
    slide_text: dict[int, list[str]] = {}
    slide_ids: dict[int, int] = {}  # slideId -> slide number
    persist_to_slide: dict[int, int] = {}
    notes_text: dict[int, list[str]] = {}
    persist_offsets: dict[int, int] = {}
    budget = [MAX_RECORDS]
    state = {"slwt": None, "slide": 0}

    def first_pass(pos, kind, instance, body, length, depth):
        if kind == SLWT:
            state["slwt"] = instance
            _ppt_walk(stream, body, body + length, depth + 1, in_slwt, budget)
            state["slwt"] = None
            return False
        if kind == PERSIST_DIR:
            at, stop = body, body + length
            while at + 4 <= stop:
                head, = struct.unpack_from("<I", stream, at)
                persist_id, count = head & 0xFFFFF, head >> 20
                at += 4
                for k in range(count):
                    if at + 4 > stop:
                        break
                    persist_offsets[persist_id + k], = struct.unpack_from("<I", stream, at)
                    at += 4
        return None

    def in_slwt(pos, kind, instance, body, length, depth):
        if state["slwt"] != 0:
            return False
        if kind == SLIDE_PERSIST and length >= 16:
            state["slide"] += 1
            persist_ref, _flags, _texts, slide_id = struct.unpack_from("<IIiI", stream, body)
            slide_ids[slide_id] = state["slide"]
            persist_to_slide[persist_ref] = state["slide"]
        elif kind in (TEXT_CHARS, TEXT_BYTES) and state["slide"]:
            slide_text.setdefault(state["slide"], []).append(_atom_text(stream, kind, body, length))
        return None

    _ppt_walk(stream, 0, len(stream), 0, first_pass, budget)
    offset_to_slide = {persist_offsets[p]: n for p, n in persist_to_slide.items() if p in persist_offsets}

    def second_pass(pos, kind, instance, body, length, depth):
        if depth == 0 and kind == SLIDE and pos in offset_to_slide:
            number = offset_to_slide[pos]
            found: list[str] = []
            _ppt_walk(stream, body, body + length, 1, lambda p, k, i, b, n, d: found.append(_atom_text(stream, k, b, n)) if k in (TEXT_CHARS, TEXT_BYTES) else None, budget)
            known = set(slide_text.get(number, []))
            slide_text.setdefault(number, []).extend(t for t in found if t not in known)
            return False
        if depth == 0 and kind == NOTES:
            target: list[int] = []
            found = []

            def notes_visit(p, k, i, b, n, d):
                if k == NOTES_ATOM and n >= 4:
                    target.append(struct.unpack_from("<I", stream, b)[0])
                elif k in (TEXT_CHARS, TEXT_BYTES):
                    found.append(_atom_text(stream, k, b, n))

            _ppt_walk(stream, body, body + length, 1, notes_visit, budget)
            number = slide_ids.get(target[0]) if target else None
            if number and found:
                notes_text.setdefault(number, []).extend(found)
            return False
        return False if depth == 0 else None

    _ppt_walk(stream, 0, len(stream), 0, second_pass, budget)
    result = Parsed(units=state["slide"])
    for number in range(1, state["slide"] + 1):
        text = _plain("\n".join(slide_text.get(number, [])).replace("\r", "\n")).strip()
        notes = _plain("\n".join(notes_text.get(number, [])).replace("\r", "\n")).strip()
        if text:
            result.segments.append((f"slide {number}", text))
        if notes:
            result.segments.append((f"slide {number} notes", notes))
        if len(text) + len(notes) < 5:
            result.empty_units += 1
    return result


# ================================================================ Outlook .msg
PT_UNICODE, PT_STRING8, PT_BINARY, PT_LONG, PT_SYSTIME = 0x001F, 0x001E, 0x0102, 0x0003, 0x0040


def _prop(ole: OleFile, base: str, prop: int) -> str | None:
    for ptype in (PT_UNICODE, PT_STRING8):
        path = f"{base}__substg1.0_{prop:04X}{ptype:04X}"
        if ole.exists(path):
            raw = ole.read(path)
            text = raw.decode("utf-16-le" if ptype == PT_UNICODE else "cp1252", "replace")
            return text.rstrip("\x00")
    return None


def _fixed_props(ole: OleFile, base: str, header: int) -> dict[int, bytes]:
    path = f"{base}__properties_version1.0"
    if not ole.exists(path):
        return {}
    raw = ole.read(path)
    out = {}
    for at in range(header, len(raw) - 15, 16):
        tag, = struct.unpack_from("<I", raw, at)
        out[tag] = raw[at + 8 : at + 16]
    return out


def _decompress_rtf(data: bytes) -> str:
    """MS-OXRTFCP compressed RTF (LZFu)."""
    if len(data) < 16:
        raise LegacyError("compressed RTF header truncated")
    comp_size, raw_size, magic, _crc = struct.unpack_from("<IIII", data, 0)
    if magic == 0x414C454D:  # MELA: stored uncompressed
        return data[16 : 16 + raw_size].decode("cp1252", "replace")
    if magic != 0x75465A4C or raw_size > 50_000_000:
        raise LegacyError("unknown compressed RTF variant")
    prebuf = (b"{\\rtf1\\ansi\\mac\\deff0\\deftab720{\\fonttbl;}{\\f0\\fnil \\froman \\fswiss \\fmodern \\fscript "
              b"\\fdecor MS Sans SerifSymbolArialTimes New RomanCourier{\\colortbl\\red0\\green0\\blue0\r\n\\par "
              b"\\pard\\plain\\f0\\fs20\\b\\i\\u\\tab\\tx")
    window = bytearray(4096)
    window[: len(prebuf)] = prebuf
    write = len(prebuf)
    out = bytearray()
    pos, end = 16, min(len(data), comp_size + 4)
    while pos < end and len(out) < raw_size:
        control = data[pos]
        pos += 1
        for bit in range(8):
            if pos >= end or len(out) >= raw_size:
                break
            if control & (1 << bit):
                if pos + 1 >= end:
                    break
                ref = (data[pos] << 8) | data[pos + 1]
                pos += 2
                offset, length = ref >> 4, (ref & 0xF) + 2
                if offset == write:
                    return out.decode("cp1252", "replace")
                for k in range(length):
                    byte = window[(offset + k) % 4096]
                    out.append(byte)
                    window[write] = byte
                    write = (write + 1) % 4096
            else:
                byte = data[pos]
                pos += 1
                out.append(byte)
                window[write] = byte
                write = (write + 1) % 4096
    return out.decode("cp1252", "replace")


def rtf_to_text(rtf: str) -> str:
    """Plain text from RTF, enough for search and anchoring; formatting is discarded."""
    rtf = re.sub(r"\{\\\*[^{}]*(\{[^{}]*\}[^{}]*)*\}", "", rtf)  # ignorable destinations
    rtf = re.sub(r"\{\\(fonttbl|colortbl|stylesheet|info)[^{}]*(\{[^{}]*\}[^{}]*)*\}", "", rtf)
    rtf = re.sub(r"\\(par|line)\b ?", "\n", rtf)
    rtf = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1252", "replace"), rtf)
    rtf = re.sub(r"\\u(-?\d+)\??", lambda m: chr(int(m.group(1)) % 65536), rtf)
    rtf = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", rtf)
    return rtf.replace("\\{", "{").replace("\\}", "}").replace("\\\\", "\\").replace("{", "").replace("}", "")


@dataclass
class Message:
    headers: dict[str, str]
    body: str
    body_source: str
    attachments: list[tuple[str, bytes | None, str]]  # (filename, bytes or None, note)
    embedded: list[tuple[str, "Message"]] = field(default_factory=list)  # forwarded messages, read in place


def parse_msg(ole: OleFile, base: str = "", depth: int = 0) -> Message:
    fixed = _fixed_props(ole, base, 32 if not base else 24)
    date = None
    for prop in (0x0039, 0x0E06, 0x3007):  # submit, delivery, creation
        raw = fixed.get((prop << 16) | PT_SYSTIME)
        if raw:
            date = clock.filetime_header(struct.unpack("<Q", raw)[0])
            if date:
                break
    sender = _prop(ole, base, 0x0C1A) or ""
    sender_addr = _prop(ole, base, 0x5D01) or _prop(ole, base, 0x0C1F) or ""
    headers = {
        "From": f"{sender} <{sender_addr}>".strip() if sender_addr else sender,
        "To": _prop(ole, base, 0x0E04) or "",
        "Cc": _prop(ole, base, 0x0E03) or "",
        "Date": date or "",
        "Subject": _prop(ole, base, 0x0037) or "",
    }
    body, source = _prop(ole, base, 0x1000), "plain"
    if not body:
        html_path = f"{base}__substg1.0_10130102"
        if ole.exists(html_path):
            from .extract import html_to_text  # local import: extract imports this module

            body, source = html_to_text(ole.read(html_path).decode("utf-8", "replace")), "html"
        elif ole.exists(f"{base}__substg1.0_10090102"):
            body, source = rtf_to_text(_decompress_rtf(ole.read(f"{base}__substg1.0_10090102"))), "rtf"
    attachments: list[tuple[str, bytes | None, str]] = []
    embedded: list[tuple[str, Message]] = []
    storages = sorted(n for n in ole.listdir(base) if n.lower().startswith("__attach_version1.0_#") and ole.is_storage(base + n))
    for index, storage in enumerate(storages, start=1):
        at = f"{base}{storage}/"
        name = _prop(ole, at, 0x3707) or _prop(ole, at, 0x3704) or _prop(ole, at, 0x3001) or f"attachment-{index}.bin"
        data_path = f"{at}__substg1.0_37010102"
        if ole.exists(data_path):
            attachments.append((name, ole.read(data_path), "by_value"))
        elif ole.is_storage(f"{at}__substg1.0_3701000D"):
            if depth < 3:
                embedded.append((name, parse_msg(ole, f"{at}__substg1.0_3701000D/", depth + 1)))
            attachments.append((name, None, "embedded message: text read into the parent, no separate file"))
        else:
            attachments.append((name, None, "reference or OLE object: no bytes stored in the message"))
    return Message(headers, body or "", source, attachments, embedded)


def open_ole(data: bytes) -> OleFile:
    try:
        return OleFile(data)
    except Exception as exc:  # hostile input of any shape is a reported defect, never a crash
        raise LegacyError(f"compound file unreadable: {type(exc).__name__}: {str(exc)[:120]}") from exc
