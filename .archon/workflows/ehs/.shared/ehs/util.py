"""Small shared helpers: hashing, stable ids, safe file writes, escaping."""

from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any, Iterable

CHUNK = 1024 * 1024
IS_WINDOWS = os.name == "nt"


class ChangedDuringRead(Exception):
    """The file's size or modification time moved while it was being hashed."""


def long_path(path: str | os.PathLike[str]) -> str:
    """Windows extended-length form so deep source trees stay readable."""
    text = os.fspath(path)
    if IS_WINDOWS and len(text) > 240 and not text.startswith("\\\\?\\"):
        absolute = os.path.abspath(text)
        if absolute.startswith("\\\\"):
            return "\\\\?\\UNC\\" + absolute[2:]
        return "\\\\?\\" + absolute
    return text


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def hash_file(path: str | os.PathLike[str], head: list[bytes] | None = None) -> tuple[str, int]:
    """Stream-hash a file and detect a change between the start and end of the read.

    When ``head`` is a list, the first 8 KiB read is appended to it so callers need not reopen the file.
    """
    target = long_path(path)
    before = os.stat(target)
    digest = hashlib.sha256()
    size = 0
    with open(target, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            if head is not None and size == 0:
                head.append(block[:8192])
            digest.update(block)
            size += len(block)
    after = os.stat(target)
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or size != after.st_size:
        raise ChangedDuringRead(os.fspath(path))
    return digest.hexdigest(), size


def stable_id(prefix: str, *parts: str, length: int = 16) -> str:
    joined = "\x00".join(parts)
    return f"{prefix}-{sha256_text(joined)[:length]}"


def content_id(sha256: str) -> str:
    return f"c-{sha256[:16]}"


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=long_path(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, long_path(path))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_json(path: Path, value: Any) -> None:
    write_text_atomic(path, json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def copy_verified(source: Path, destination: Path, expected_sha: str) -> None:
    """Copy through a uniquely named temporary file, verify, then rename. Never overwrites."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if os.path.exists(long_path(destination)):
        raise FileExistsError(os.fspath(destination))
    fd, tmp = tempfile.mkstemp(prefix=".copy-", dir=long_path(destination.parent))
    os.close(fd)
    try:
        shutil.copyfile(long_path(source), tmp)
        actual, _ = hash_file(tmp)
        if actual != expected_sha:
            raise IOError(f"hash mismatch after copy: {destination}")
        os.rename(tmp, long_path(destination))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_bytes_verified(data: bytes, destination: Path, expected_sha: str) -> None:
    if sha256_bytes(data) != expected_sha:
        raise IOError("cached member bytes do not match their recorded hash")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if os.path.exists(long_path(destination)):
        raise FileExistsError(os.fspath(destination))
    fd, tmp = tempfile.mkstemp(prefix=".copy-", dir=long_path(destination.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        actual, _ = hash_file(tmp)
        if actual != expected_sha:
            raise IOError(f"hash mismatch after write: {destination}")
        os.rename(tmp, long_path(destination))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def md_escape(text: str) -> str:
    """Escape text for inline Markdown so file names cannot inject links or HTML."""
    text = text.replace("\\", "\\\\")
    for char in "`*_[]<>|#":
        text = text.replace(char, "\\" + char)
    return text.replace("\n", " ").replace("\r", " ")


def html_escape(text: Any) -> str:
    return html.escape("" if text is None else str(text), quote=True)


def link_target(relative: str) -> str:
    """Percent-encode a relative path for a Markdown or HTML link."""
    return "/".join(urllib.parse.quote(part, safe="") for part in relative.replace("\\", "/").split("/"))


def relpath_link(from_file: str, to_file: str) -> str:
    """Relative link from one release-relative file to another, percent-encoded."""
    start = os.path.dirname(from_file.replace("\\", "/")) or "."
    rel = os.path.relpath(to_file.replace("\\", "/"), start).replace("\\", "/")
    return link_target(rel)


_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    if text.startswith(_FORMULA_START):
        return "'" + text
    return text


def write_csv(path: Path, header: list[str], rows: Iterable[Iterable[Any]]) -> None:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([csv_cell(cell) for cell in row])
    write_text_atomic(path, buffer.getvalue())


def normalize_title(text: str) -> str:
    text = text.lower()
    text = re.sub(r"\.(pdf|docx?|xlsx?|pptx?|txt|md|eml|msg)$", "", text)
    text = re.sub(r"\b(rev(ision)?|ver(sion)?)\s*[\.\-]?\s*[0-9a-z]{1,3}\b|\bv\s*\d{1,3}\b", " ", text)
    text = re.sub(r"\b(final|draft|signed|unsigned|copy|old|new)\b", " ", text)
    text = re.sub(r"\(\d+\)", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def log(message: str) -> None:
    """Diagnostics go to stderr so stdout stays a strict JSON contract."""
    print(message, file=sys.stderr, flush=True)
