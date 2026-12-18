"""Text extraction with location anchors and an explicit capability matrix.

Each extractor returns segments anchored by page, sheet and cell range, slide,
section or message part. Documents are untrusted: macros, scripts and embedded
commands are never executed, only their text is read.
"""

from __future__ import annotations

import email
import email.policy
import html.parser
import io
import re
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree

from . import clock, db, legacy
from .config import Config
from .inventory import read_occurrence_bytes
from .ole import OleError
from .util import log, sha256_text

EXTRACTOR_VERSION = "1"
# A format's own version invalidates only that format's cached extracts. Legacy Office and
# Outlook .msg moved from "unsupported" to parsed in version 2.
FORMAT_VERSIONS = {"doc": "2", "xls": "2", "ppt": "2", "msg": "2", "ole": "2"}
MIN_UNIT_CHARS = 25  # a page or slide below this carries no usable text


@dataclass
class Result:
    status: str  # complete | partial | failed | unsupported
    segments: list[tuple[str, str]] = field(default_factory=list)  # (anchor, text)
    exceptions: list[tuple[str, str]] = field(default_factory=list)  # (code, message)
    units: int = 0
    empty_units: int = 0
    parser: str = ""


# ---------------------------------------------------------------- PDF
def _pdf_backend() -> str:
    try:
        import pypdf  # noqa: F401

        return "pypdf"
    except ImportError:
        pass
    try:
        import pymupdf  # noqa: F401

        return "pymupdf"
    except ImportError:
        pass
    if shutil.which("pdftotext"):
        return "pdftotext"
    return "none"


def _pdf_pages(data: bytes, backend: str) -> list[str]:
    if backend == "pypdf":
        import pypdf

        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise PermissionError("password protected")
        return [(page.extract_text() or "") for page in reader.pages]
    if backend == "pymupdf":
        import pymupdf

        with pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass:
                raise PermissionError("password protected")
            return [page.get_text() for page in document]
    if backend == "pdftotext":
        with tempfile.TemporaryDirectory() as tmp:
            source = f"{tmp}/in.pdf"
            with open(source, "wb") as handle:
                handle.write(data)
            proc = subprocess.run(
                ["pdftotext", "-layout", "-enc", "UTF-8", source, "-"],
                capture_output=True,
                timeout=120,
                check=False,
            )
            if proc.returncode != 0:
                raise ValueError(proc.stderr.decode("utf-8", "replace")[:200])
            return proc.stdout.decode("utf-8", "replace").split("\f")[:-1] or [""]
    raise LookupError("no PDF parser available")


def extract_pdf(data: bytes) -> Result:
    backend = _pdf_backend()
    result = Result(status="complete", parser=f"pdf:{backend}")
    if backend == "none":
        return Result(status="unsupported", exceptions=[("parser_unavailable", "no PDF parser (pypdf, pymupdf, pdftotext)")])
    try:
        pages = _pdf_pages(data, backend)
    except PermissionError:
        return Result(status="failed", exceptions=[("password_protected", "PDF is encrypted")], parser=result.parser)
    except Exception as exc:  # corrupt or hostile PDFs are reported, not raised
        return Result(status="failed", exceptions=[("corrupt", f"PDF parse failed: {str(exc)[:160]}")], parser=result.parser)
    result.units = len(pages)
    for number, text in enumerate(pages, start=1):
        cleaned = _clean(text)
        if len(cleaned) < MIN_UNIT_CHARS:
            result.empty_units += 1
            result.exceptions.append(("ocr_required", f"page {number} has no text layer; OCR is not available"))
            continue
        result.segments.append((f"page {number}", cleaned))
    _grade(result)
    return result


# ---------------------------------------------------------------- Office Open XML
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _xml(archive: zipfile.ZipFile, name: str) -> ElementTree.Element | None:
    try:
        raw = archive.read(name)
    except KeyError:
        return None
    # Office parts never carry a DTD; refusing any DOCTYPE or ENTITY blocks
    # external-entity and entity-expansion attacks without a third-party parser.
    upper = raw.upper()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        upper = raw.decode("utf-16", "replace").upper().encode("utf-8")
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ValueError("DTD or entity declarations refused")
    return ElementTree.fromstring(raw)


def extract_docx(data: bytes) -> Result:
    result = Result(status="complete", parser="docx:stdlib")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        root = _xml(archive, "word/document.xml")
        if root is None:
            return Result(status="failed", exceptions=[("corrupt", "word/document.xml missing")], parser=result.parser)
        if any(n.lower().endswith("vbaproject.bin") for n in archive.namelist()):
            result.exceptions.append(("macros_present", "macro project present; not executed"))
        body = root.find(f"{W}body")
        section = "start"
        buffer: list[str] = []
        table_no = 0

        def flush() -> None:
            text = _clean("\n".join(buffer))
            if text:
                result.segments.append((f"section {section}", text))
            buffer.clear()

        for block in list(body) if body is not None else []:
            if block.tag == f"{W}p":
                text = "".join(t.text or "" for t in block.iter(f"{W}t"))
                style = block.find(f"{W}pPr/{W}pStyle")
                if style is not None and style.get(f"{W}val", "").lower().startswith("heading") and text.strip():
                    flush()
                    section = text.strip()[:80]
                buffer.append(text)
            elif block.tag == f"{W}tbl":
                table_no += 1
                rows = []
                for row in block.iter(f"{W}tr"):
                    cells = ["".join(t.text or "" for t in cell.iter(f"{W}t")).strip() for cell in row.iter(f"{W}tc")]
                    rows.append(" | ".join(cells))
                text = _clean("\n".join(rows))
                if text:
                    flush()
                    result.segments.append((f"section {section} / table {table_no}", text))
        flush()
        for part in ("word/footnotes.xml", "word/comments.xml"):
            node = _xml(archive, part)
            if node is not None:
                text = _clean(" ".join(t.text or "" for t in node.iter(f"{W}t")))
                if text:
                    result.segments.append((part.split("/")[1].replace(".xml", ""), text))
    result.units = 1
    _grade(result)
    return result


def _col_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def extract_xlsx(data: bytes) -> Result:
    result = Result(status="complete", parser="xlsx:stdlib")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        shared: list[str] = []
        sst = _xml(archive, "xl/sharedStrings.xml")
        if sst is not None:
            for item in sst.iter(f"{S}si"):
                shared.append("".join(t.text or "" for t in item.iter(f"{S}t")))
        workbook = _xml(archive, "xl/workbook.xml")
        rels = _xml(archive, "xl/_rels/workbook.xml.rels")
        if workbook is None or rels is None:
            return Result(status="failed", exceptions=[("corrupt", "workbook parts missing")], parser=result.parser)
        targets = {r.get("Id"): r.get("Target", "") for r in rels.iter(f"{PKG_REL}Relationship")}
        sheets = workbook.find(f"{S}sheets")
        for sheet in list(sheets) if sheets is not None else []:
            name = sheet.get("name", "Sheet")
            target = targets.get(sheet.get(f"{R_NS}id"), "")
            path = "xl/" + target.lstrip("/").removeprefix("xl/")
            node = _xml(archive, path)
            result.units += 1
            if node is None:
                result.exceptions.append(("sheet_missing", f"sheet {name} part missing"))
                continue
            lines: list[str] = []
            first = last = None
            for row in node.iter(f"{S}row"):
                values = []
                for cell in row.iter(f"{S}c"):
                    ref = cell.get("r", "")
                    kind = cell.get("t")
                    value_node = cell.find(f"{S}v")
                    text = ""
                    if kind == "s" and value_node is not None and (value_node.text or "").isdigit():
                        index = int(value_node.text)
                        text = shared[index] if index < len(shared) else ""
                    elif kind == "inlineStr":
                        text = "".join(t.text or "" for t in cell.iter(f"{S}t"))
                    elif value_node is not None:
                        text = value_node.text or ""
                    if text.strip():
                        values.append(f"{ref}={text.strip()}")
                        first = first or ref
                        last = ref
                if values:
                    lines.append("; ".join(values))
            text = _clean("\n".join(lines))
            if len(text) < 5:
                result.empty_units += 1
                continue
            result.segments.append((f"sheet {name}!{first}:{last}", text))
        if any(n.startswith("xl/externalLinks/") for n in archive.namelist()):
            result.exceptions.append(("external_links", "workbook links to other files"))
        if any(n.lower().endswith("vbaproject.bin") for n in archive.namelist()):
            result.exceptions.append(("macros_present", "macro project present; not executed"))
    _grade(result)
    return result


def xlsx_external_links(data: bytes) -> list[str]:
    targets: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for name in archive.namelist():
                if name.startswith("xl/externalLinks/_rels/") and name.endswith(".rels"):
                    node = _xml(archive, name)
                    if node is None:
                        continue
                    for rel in node.iter(f"{PKG_REL}Relationship"):
                        if rel.get("TargetMode") == "External" or "externalLinkPath" in (rel.get("Type") or ""):
                            targets.append(rel.get("Target", ""))
    except (zipfile.BadZipFile, ValueError, ElementTree.ParseError):
        return []
    return targets


def extract_pptx(data: bytes) -> Result:
    result = Result(status="complete", parser="pptx:stdlib")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        slides = sorted(
            (n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
            key=lambda n: int(re.findall(r"\d+", n)[-1]),
        )
        for name in slides:
            number = int(re.findall(r"\d+", name)[-1])
            result.units += 1
            node = _xml(archive, name)
            text = _clean("\n".join(t.text or "" for t in node.iter(f"{A}t"))) if node is not None else ""
            notes = _xml(archive, f"ppt/notesSlides/notesSlide{number}.xml")
            note_text = _clean("\n".join(t.text or "" for t in notes.iter(f"{A}t"))) if notes is not None else ""
            if text:
                result.segments.append((f"slide {number}", text))
            if note_text:
                result.segments.append((f"slide {number} notes", note_text))
            if len(text) + len(note_text) < 5:
                result.empty_units += 1
    _grade(result)
    return result


# ---------------------------------------------------------------- mail, text, html
class _HTMLText(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(text: str) -> str:
    parser = _HTMLText()
    parser.feed(text)
    return "\n".join(parser.parts)


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def extract_email(data: bytes) -> Result:
    result = Result(status="complete", parser="email:stdlib", units=1)
    message = email.message_from_bytes(data, policy=email.policy.default)
    header = "\n".join(f"{h}: {message.get(h, '')}" for h in ("From", "To", "Cc", "Date", "Subject"))
    result.segments.append(("message headers", _clean(header)))
    body = message.get_body(preferencelist=("plain", "html"))
    if body is not None:
        content = body.get_content()
        if body.get_content_type() == "text/html":
            content = html_to_text(content)
        cleaned = _clean(content)
        if cleaned:
            result.segments.append(("message body", cleaned))
    attachments = [part.get_filename() or "unnamed" for part in message.iter_attachments()]
    if attachments:
        result.segments.append(("message attachments", "Attachments: " + "; ".join(attachments)))
    _grade(result, min_chars=10)
    return result


def extract_text(data: bytes, kind: str) -> Result:
    text = _decode(data)
    if kind == "html":
        text = html_to_text(text)
    result = Result(status="complete", parser=f"{kind}:stdlib", units=1)
    lines = text.splitlines()
    for start in range(0, max(len(lines), 1), 200):
        chunk = _clean("\n".join(lines[start : start + 200]))
        if chunk:
            result.segments.append((f"lines {start + 1}-{min(start + 200, len(lines))}", chunk))
    _grade(result, min_chars=10)
    return result


# ---------------------------------------------------------------- legacy Office and Outlook
def _from_parsed(parsed: legacy.Parsed, parser: str, min_chars: int = MIN_UNIT_CHARS) -> Result:
    result = Result(status="complete", segments=[(a, _clean(t)) for a, t in parsed.segments if _clean(t)],
                    exceptions=list(parsed.exceptions), units=parsed.units, empty_units=parsed.empty_units, parser=parser)
    _grade(result, min_chars)
    return result


def extract_legacy(data: bytes, kind: str) -> Result:
    parser = f"{kind}:stdlib-ole"
    try:
        ole = legacy.open_ole(data)
        macros = ole.has_macros()
        if kind == "doc":
            result = _from_parsed(legacy.parse_doc(ole), parser)
        elif kind == "xls":
            result = _from_parsed(legacy.parse_xls(ole), parser)
        elif kind == "ppt":
            result = _from_parsed(legacy.parse_ppt(ole), parser)
        else:
            return extract_msg(ole)
    except legacy.Encrypted as exc:
        return Result(status="failed", exceptions=[("password_protected", str(exc))], parser=parser)
    except (legacy.LegacyError, OleError, KeyError, struct.error, IndexError) as exc:
        return Result(status="failed", exceptions=[("corrupt", f"{kind}: {str(exc)[:160]}")], parser=parser)
    if macros:
        result.exceptions.append(("macros_present", "macro project present; not executed"))
    return result


def _message_segments(message: legacy.Message, prefix: str) -> list[tuple[str, str]]:
    segments = []
    header = "\n".join(f"{h}: {message.headers.get(h, '')}" for h in ("From", "To", "Cc", "Date", "Subject"))
    segments.append((f"{prefix}message headers", _clean(header)))
    body = _clean(message.body)
    if body:
        segments.append((f"{prefix}message body", body))
    names = [name for name, _, _ in message.attachments]
    if names:
        segments.append((f"{prefix}message attachments", "Attachments: " + "; ".join(names)))
    for index, (name, inner) in enumerate(message.embedded, start=1):
        segments.extend(_message_segments(inner, f"{prefix}embedded message {index} ({name[:60]}) / "))
    return segments


def extract_msg(ole) -> Result:
    message = legacy.parse_msg(ole)
    result = Result(status="complete", parser="msg:stdlib-ole", units=1, segments=_message_segments(message, ""))
    if message.body_source != "plain" and message.body:
        result.exceptions.append(("body_converted", f"message body read from its {message.body_source} form"))
    _grade(result, min_chars=10)
    return result


UNSUPPORTED = {
    "ole": ("ole_unsupported", "OLE compound file of unknown kind"),
    "image": ("ocr_unavailable", "image has no text layer and OCR is not installed"),
    "archive_other": ("archive_format_unsupported", "7z/RAR not enumerated"),
    "binary": ("binary_unsupported", "unrecognized binary content"),
    "zip": ("container", "archive members are extracted individually"),
}

CAPABILITY_MATRIX = {
    "pdf": "text layer per page via pypdf, PyMuPDF or pdftotext; scanned pages -> ocr_required",
    "docx": "paragraphs, headings as sections, tables, footnotes, comments (stdlib)",
    "xlsx": "every sheet with cell references, shared strings, external links flagged (stdlib)",
    "pptx": "slide text and speaker notes (stdlib)",
    "email": ".eml headers, plain or HTML body, attachments listed and extracted separately (stdlib)",
    "text/csv/html": "line-anchored chunks; HTML scripts and styles dropped (stdlib)",
    "doc": "Word 97-2003 text through the piece table, in 40-paragraph anchors, plus footnotes, headers, comments, endnotes and text boxes; field codes dropped (stdlib); Word 6/95 and encrypted files -> exception",
    "xls": "Excel 97-2003 (BIFF8) sheets with cell references: shared and inline strings, numbers, cached formula results; encrypted or Excel 5/95 -> exception (stdlib)",
    "ppt": "PowerPoint 97-2003 slide text and speaker notes, mapped to slide numbers (stdlib)",
    "msg": "Outlook .msg headers, plain, HTML or compressed-RTF body, forwarded messages read in place; by-value attachments extracted separately (stdlib)",
    "image": "unsupported: OCR not installed, reported as exception",
    "zip": "container: members inventoried and extracted individually, bounded depth and size",
    "7z/rar": "unsupported: reported as exception, members unknown",
}


def extract_bytes(data: bytes, kind: str) -> Result:
    try:
        if kind == "pdf":
            return extract_pdf(data)
        if kind == "docx":
            return extract_docx(data)
        if kind == "xlsx":
            return extract_xlsx(data)
        if kind == "pptx":
            return extract_pptx(data)
        if kind == "email":
            return extract_email(data)
        if kind in ("text", "csv", "html"):
            return extract_text(data, kind)
        if kind in ("doc", "xls", "ppt", "msg"):
            return extract_legacy(data, kind)
    except (zipfile.BadZipFile, ElementTree.ParseError, ValueError, KeyError) as exc:
        return Result(status="failed", exceptions=[("corrupt", f"{kind}: {str(exc)[:160]}")])
    code, message = UNSUPPORTED.get(kind, ("binary_unsupported", f"no extractor for {kind}"))
    return Result(status="unsupported", exceptions=[(code, message)])


def _clean(text: str) -> str:
    text = text.replace("\x00", "").replace("\r", "\n")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def _grade(result: Result, min_chars: int = MIN_UNIT_CHARS) -> None:
    chars = sum(len(t) for _, t in result.segments)
    if chars < min_chars:
        result.status = "failed"
        if not any(code == "ocr_required" for code, _ in result.exceptions):
            result.exceptions.append(("empty_extraction", f"only {chars} characters extracted"))
    elif result.empty_units and result.units and result.empty_units >= result.units:
        result.status = "failed"
    elif result.empty_units:
        result.status = "partial"
        result.exceptions.append(("low_coverage", f"{result.empty_units} of {result.units} units had no text"))


def extractor_key(kind: str) -> str:
    backend = _pdf_backend() if kind == "pdf" else "stdlib"
    return f"{kind}:{backend}:v{FORMAT_VERSIONS.get(kind, EXTRACTOR_VERSION)}:min{MIN_UNIT_CHARS}"


def run(cfg: Config, conn: sqlite3.Connection, run_id: str) -> dict:
    """Extract each distinct content once per extractor key; reuse the cache otherwise."""
    conn.execute("DELETE FROM extract_events WHERE run_id=?", (run_id,))
    conn.execute("DELETE FROM exceptions WHERE run_id=? AND stage='extract'", (run_id,))
    contents = conn.execute(
        "SELECT sha256, MIN(detected_type) AS kind, MIN(occ_id) AS occ_id FROM occurrences "
        "WHERE run_id=? AND status='ok' AND sha256 IS NOT NULL GROUP BY sha256 ORDER BY sha256",
        (run_id,),
    ).fetchall()
    counts = {"contents": len(contents), "extracted": 0, "cached": 0, "complete": 0, "partial": 0, "failed": 0, "unsupported": 0}
    batch = 0
    for row in contents:
        sha, kind = row["sha256"], row["kind"]
        key = extractor_key(kind)
        cached = conn.execute("SELECT status, detail FROM extracts WHERE sha256=? AND extractor_key=?", (sha, key)).fetchone()
        if cached is not None:
            counts["cached"] += 1
            conn.execute("INSERT INTO extract_events VALUES (?, ?, ?, 'cache_hit')", (run_id, sha, key))
            status = cached["status"]
            exceptions = db.loads(cached["detail"], {}).get("exceptions", [])
        else:
            occ = dict(conn.execute("SELECT * FROM occurrences WHERE run_id=? AND occ_id=?", (run_id, row["occ_id"])).fetchone())
            try:
                data = read_occurrence_bytes(cfg, conn, occ)
                result = extract_bytes(data, kind)
            except OSError as exc:
                result = Result(status="failed", exceptions=[("unreadable", str(exc)[:200])])
            status = result.status
            exceptions = result.exceptions
            conn.execute("DELETE FROM segments WHERE sha256=? AND extractor_key=?", (sha, key))
            for ordinal, (anchor, text) in enumerate(result.segments):
                cur = conn.execute(
                    "INSERT INTO segments (sha256, extractor_key, anchor, ordinal, text) VALUES (?, ?, ?, ?, ?)",
                    (sha, key, anchor, ordinal, text),
                )
                conn.execute("INSERT INTO segments_fts (rowid, text) VALUES (?, ?)", (cur.lastrowid, text))
            chars = sum(len(t) for _, t in result.segments)
            coverage = (1 - result.empty_units / result.units) if result.units else (1.0 if chars else 0.0)
            conn.execute(
                "INSERT OR REPLACE INTO extracts (sha256, extractor_key, status, coverage, chars, units, empty_units, detail, created_run) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (sha, key, status, coverage, chars, result.units, result.empty_units,
                 db.dumps({"exceptions": exceptions, "parser": result.parser, "at": clock.now_iso()}), run_id),
            )
            conn.execute("INSERT INTO extract_events VALUES (?, ?, ?, 'extracted')", (run_id, sha, key))
            counts["extracted"] += 1
            batch += 1
            if batch >= 200:  # bounded checkpoint: an interrupted run resumes from the cache
                conn.commit()
                batch = 0
        counts[status] = counts.get(status, 0) + 1
        for code, message in exceptions:
            if code != "container":
                db.add_exception(conn, run_id, "extract", sha, code, message)
    conn.commit()
    log(f"extract: {counts}")
    return counts


def segments_for(conn: sqlite3.Connection, sha: str) -> list[dict]:
    return db.rows(conn, "SELECT anchor, text, ordinal FROM segments WHERE sha256=? ORDER BY extractor_key, ordinal", (sha,))


def text_for(conn: sqlite3.Connection, sha: str) -> str:
    return "\n".join(s["text"] for s in segments_for(conn, sha))


def quote_belongs(conn: sqlite3.Connection, sha: str, anchor: str, quote: str) -> bool:
    """True only when the quoted text occurs inside the cited location."""
    needle = re.sub(r"\s+", " ", quote.strip().lower())
    for segment in segments_for(conn, sha):
        if segment["anchor"] == anchor and needle in re.sub(r"\s+", " ", segment["text"].lower()):
            return True
    return False


def digest_of_text(conn: sqlite3.Connection, sha: str) -> str:
    return sha256_text(text_for(conn, sha))
