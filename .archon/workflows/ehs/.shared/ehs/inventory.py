"""Walk every configured root, hash every occurrence and expand archives and mail.

Sources are opened read-only. Nothing here writes inside an input tree.
"""

from __future__ import annotations

import email
import email.policy
import io
import os
import re
import sqlite3
import stat as stat_mod
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import clock, db, legacy
from .config import Config, Root, boundary_for
from .ole import OleError
from .ole import kind_of as ole_kind_of
from .util import ChangedDuringRead, hash_file, log, long_path, sha256_bytes, stable_id

OFFICE_TYPES = {
    "word/": "docx",
    "xl/": "xlsx",
    "ppt/": "pptx",
}


OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
CONTAINERS = ("zip", "email", "msg")


def ole_kind(data: bytes) -> str | None:
    """The application of an OLE compound file, from its streams; None when unreadable."""
    try:
        return ole_kind_of(legacy.open_ole(data))
    except (legacy.LegacyError, OleError):
        return None


def detect_type(head: bytes, name: str, zip_names: list[str] | None = None, ole: str | None = None) -> str:
    """Type from content first; the extension only breaks ties the bytes cannot."""
    ext = PurePosixPath(name.lower()).suffix
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"PK\x03\x04") or head.startswith(b"PK\x05\x06"):
        names = zip_names or []
        for prefix, kind in OFFICE_TYPES.items():
            if any(n.startswith(prefix) for n in names):
                return kind
        return "zip"
    if head.startswith(OLE_MAGIC):
        if ole and ole != "ole":
            return ole
        # unreadable or unrecognized container: the extension names what it claims to be
        return {".doc": "doc", ".xls": "xls", ".ppt": "ppt", ".msg": "msg"}.get(ext, "ole")
    if head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff") or head[:4] in (b"II*\x00", b"MM\x00*"):
        return "image"
    if head.startswith(b"GIF8"):
        return "image"
    if head.startswith(b"7z\xbc\xaf\x27\x1c") or head.startswith(b"Rar!"):
        return "archive_other"
    sample = head[:4096]
    if b"\x00" in sample:
        return "binary"
    try:
        text = sample.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = sample.decode("cp1252")
        except UnicodeDecodeError:
            return "binary"
    lowered = text.lower()
    header_hits = sum(lowered.startswith(h) or f"\n{h}" in lowered for h in ("from:", "to:", "subject:", "date:", "mime-version:", "received:"))
    if header_hits >= 3 or (ext == ".eml" and header_hits >= 2):
        return "email"
    if ext in (".htm", ".html") or "<html" in lowered[:500]:
        return "html"
    if ext == ".csv":
        return "csv"
    return "text"


def _zip_names(path_or_bytes: str | bytes) -> list[str] | None:
    try:
        source = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes) else long_path(path_or_bytes)
        with zipfile.ZipFile(source) as archive:
            return archive.namelist()[:2000]
    except (zipfile.BadZipFile, OSError, ValueError):
        return None


@dataclass
class Budget:
    members: int
    bytes_left: int


class Inventory:
    def __init__(self, cfg: Config, conn: sqlite3.Connection, run_id: str):
        self.cfg = cfg
        self.conn = conn
        self.run_id = run_id
        self.cache_dir = cfg.state / "member-cache"
        self.counts = {"files": 0, "members": 0, "errors": 0, "hash_reused": 0, "enum_errors": 0}
        self.prior = self._prior_run()

    # ---------- prior run reuse ----------
    def _prior_run(self) -> str | None:
        row = self.conn.execute(
            "SELECT run_id FROM runs WHERE run_id != ? AND status IN ('candidate','accepted','rejected','partial') "
            "ORDER BY started_at DESC LIMIT 1",
            (self.run_id,),
        ).fetchone()
        return row["run_id"] if row else None

    def _reuse(self, occ_id: str, size: int, mtime: str) -> sqlite3.Row | None:
        if not self.prior:
            return None
        return self.conn.execute(
            "SELECT sha256, detected_type FROM occurrences WHERE run_id=? AND occ_id=? AND size=? AND mtime=? "
            "AND status='ok'",
            (self.prior, occ_id, size, mtime),
        ).fetchone()

    # ---------- walking ----------
    def run(self) -> dict:
        self.conn.execute("DELETE FROM occurrences WHERE run_id=?", (self.run_id,))
        self.conn.execute("DELETE FROM root_scans WHERE run_id=?", (self.run_id,))
        self.conn.execute("DELETE FROM enum_errors WHERE run_id=?", (self.run_id,))
        self.conn.execute("DELETE FROM exceptions WHERE run_id=? AND stage='inventory'", (self.run_id,))
        roots = sorted(self.cfg.roots, key=lambda r: len(str(r.path)))
        for root in roots:
            if root.name in self.cfg.absent_roots or not root.path.exists():
                self.conn.execute(
                    "INSERT INTO root_scans (run_id, root, role, status) VALUES (?, ?, ?, 'absent')",
                    (self.run_id, root.name, root.role),
                )
                continue
            self._walk_root(root, roots)
        self.conn.commit()
        transfer = self._reconcile_transfer()
        return {**self.counts, "transfer": transfer}

    def _roles_for(self, root: Root, roots: list[Root]) -> list[str]:
        roles = [f"{root.role}@{root.name}"]
        for other in roots:
            if other is not root and _inside(root.path, other.path):
                roles.append(f"{other.role}@{other.name}")
        return roles

    def _walk_root(self, root: Root, roots: list[Root]) -> None:
        nested = {other.path for other in roots if other is not root and _inside(other.path, root.path) and other.path != root.path}
        roles = self._roles_for(root, roots)
        files = dirs = errors = 0
        visited: set[tuple[int, int]] = set()
        pending: list[Path] = [root.path]
        limit = self.cfg.pilot_limit if self.cfg.mode == "pilot" else None
        taken = 0
        while pending:
            directory = pending.pop()
            try:
                info = os.stat(long_path(directory))
                key = (info.st_dev, info.st_ino)
                if info.st_ino and key in visited:
                    self._enum_error(root, directory, "directory cycle detected; not walked twice")
                    errors += 1
                    continue
                visited.add(key)
                entries = sorted(os.scandir(long_path(directory)), key=lambda e: e.name)
            except OSError as exc:
                self._enum_error(root, directory, f"cannot list directory: {exc.strerror or type(exc).__name__}")
                errors += 1
                continue
            dirs += 1
            subdirs: list[Path] = []
            for entry in entries:
                path = directory / entry.name
                try:
                    if entry.is_symlink() or _is_junction(entry):
                        self._enum_error(root, path, "link or junction not followed")
                        errors += 1
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if path in nested:
                            continue  # walked as its own, more specific root
                        subdirs.append(path)
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                except OSError as exc:
                    self._enum_error(root, path, f"cannot stat entry: {exc.strerror or type(exc).__name__}")
                    errors += 1
                    continue
                if limit is not None and taken >= limit:
                    continue
                taken += 1
                files += 1
                self._record_file(root, roles, path)
            pending.extend(reversed(subdirs))
        self.counts["enum_errors"] += errors
        status = "scanned" if errors == 0 else "scanned_with_errors"
        if limit is not None:
            status = "pilot_sample"
        self.conn.execute(
            "INSERT INTO root_scans (run_id, root, role, status, files, dirs, enum_errors) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (self.run_id, root.name, root.role, status, files, dirs, errors),
        )

    def _enum_error(self, root: Root, path: Path, message: str) -> None:
        rel = _rel(root, path)
        self.conn.execute(
            "INSERT INTO enum_errors (run_id, root, relpath, error) VALUES (?, ?, ?, ?)",
            (self.run_id, root.name, rel, message),
        )

    # ---------- one physical file ----------
    def _record_file(self, root: Root, roles: list[str], path: Path) -> None:
        rel = _rel(root, path)
        occ_id = stable_id("occ", root.name, rel)
        access = boundary_for(self.cfg, root, rel)
        name = path.name
        ext = PurePosixPath(name.lower()).suffix
        self.counts["files"] += 1
        try:
            info = os.stat(long_path(path))
            mtime = clock.from_epoch(info.st_mtime)
            size = info.st_size
        except OSError as exc:
            self._insert(occ_id, root, roles, rel, None, None, "file", name, ext, None, None, None, None, access, "error", f"stat failed: {exc}")
            return
        reused = self._reuse(occ_id, size, mtime)
        try:
            if reused is not None:
                sha, detected = reused["sha256"], reused["detected_type"]
                self.counts["hash_reused"] += 1
            else:
                first: list[bytes] = []
                sha, size = hash_file(path, first)
                head = first[0] if first else b""
                zip_names = _zip_names(os.fspath(path)) if head.startswith(b"PK") else None
                ole_type = None
                if head.startswith(OLE_MAGIC):
                    with open(long_path(path), "rb") as handle:
                        ole_type = ole_kind(handle.read())
                detected = detect_type(head, name, zip_names, ole_type)
        except ChangedDuringRead:
            self._insert(occ_id, root, roles, rel, None, None, "file", name, ext, size, mtime, None, None, access, "error", "changed_during_read")
            db.add_exception(self.conn, self.run_id, "inventory", occ_id, "changed_during_read", f"{root.name}/{rel}")
            return
        except OSError as exc:
            self._insert(occ_id, root, roles, rel, None, None, "file", name, ext, size, mtime, None, None, access, "error", f"read failed: {exc.strerror or exc}")
            db.add_exception(self.conn, self.run_id, "inventory", occ_id, "unreadable", f"{root.name}/{rel}: {exc.strerror or exc}")
            return
        self._insert(occ_id, root, roles, rel, None, None, "file", name, ext, size, mtime, sha, detected, access, "ok", None)
        if detected in CONTAINERS:
            try:
                with open(long_path(path), "rb") as handle:
                    data = handle.read()
            except OSError as exc:
                db.add_exception(self.conn, self.run_id, "inventory", occ_id, "unreadable", str(exc))
                return
            budget = Budget(self.cfg.max_archive_members, self.cfg.max_archive_bytes)
            self._expand(root, roles, rel, occ_id, detected, data, access, depth=1, budget=budget, prefix="")
        elif detected == "archive_other":
            db.add_exception(self.conn, self.run_id, "inventory", occ_id, "archive_format_unsupported",
                             f"{root.name}/{rel}: 7z/RAR members are not enumerated; contents unknown")

    def _insert(self, occ_id, root, roles, rel, member, parent, kind, name, ext, size, mtime, sha, detected, access, status, error):
        self.conn.execute(
            "INSERT OR REPLACE INTO occurrences (run_id, occ_id, root, roles, relpath, member_path, parent_occ, kind, name, ext, "
            "size, mtime, sha256, detected_type, access, status, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (self.run_id, occ_id, root.name, db.dumps(roles), rel, member, parent, kind, name, ext, size, mtime, sha,
             detected, access, status, error),
        )
        if status != "ok":
            self.counts["errors"] += 1

    # ---------- archives and mail ----------
    def _cache_member(self, data: bytes) -> str:
        sha = sha256_bytes(data)
        target = self.cache_dir / sha[:2] / sha
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".part")
            tmp.write_bytes(data)
            os.replace(tmp, target)
        self.conn.execute(
            "INSERT OR IGNORE INTO member_cache (sha256, path, size) VALUES (?, ?, ?)",
            (sha, str(target.relative_to(self.cfg.state)), len(data)),
        )
        return sha

    def _member(self, root, roles, rel, parent_occ, member_path, kind, name, data, access, depth, budget):
        occ_id = stable_id("occ", root.name, rel, member_path)
        ext = PurePosixPath(name.lower()).suffix
        self.counts["members"] += 1
        sha = self._cache_member(data)
        zip_names = _zip_names(data) if data[:2] == b"PK" else None
        ole_type = ole_kind(data) if data.startswith(OLE_MAGIC) else None
        detected = detect_type(data[:8192], name, zip_names, ole_type)
        self._insert(occ_id, root, roles, rel, member_path, parent_occ, kind, name, ext, len(data), None, sha, detected, access, "ok", None)
        if detected in CONTAINERS:
            if depth >= self.cfg.max_archive_depth:
                db.add_exception(self.conn, self.run_id, "inventory", occ_id, "archive_depth_limit",
                                 f"{root.name}/{rel}!{member_path}: nested container not expanded (depth {depth})")
            else:
                self._expand(root, roles, rel, occ_id, detected, data, access, depth + 1, budget, member_path + "!")

    def _expand(self, root, roles, rel, parent_occ, detected, data, access, depth, budget, prefix):
        if detected == "zip":
            self._expand_zip(root, roles, rel, parent_occ, data, access, depth, budget, prefix)
        elif detected == "msg":
            self._expand_msg(root, roles, rel, parent_occ, data, access, depth, budget, prefix)
        else:
            self._expand_email(root, roles, rel, parent_occ, data, access, depth, budget, prefix)

    def _expand_zip(self, root, roles, rel, parent_occ, data, access, depth, budget, prefix):
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "archive_corrupt", str(exc))
            return
        with archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                member_path = prefix + name
                parts = name.replace("\\", "/").split("/")
                if name.startswith(("/", "\\")) or ".." in parts or (len(name) > 1 and name[1] == ":"):
                    db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "archive_traversal_rejected",
                                     f"member path escapes the archive: {name!r}")
                    continue
                if info.flag_bits & 0x1:
                    db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "password_protected",
                                     f"encrypted member not read: {member_path}")
                    continue
                if budget.members <= 0 or info.file_size > budget.bytes_left:
                    db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "archive_expansion_limit",
                                     f"expansion budget exhausted at {member_path}; remaining members not enumerated")
                    return
                if info.compress_size and info.file_size / max(info.compress_size, 1) > 200 and info.file_size > 10_000_000:
                    db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "archive_ratio_rejected",
                                     f"suspicious compression ratio: {member_path}")
                    continue
                try:
                    blob = archive.read(info)
                except (zipfile.BadZipFile, RuntimeError, OSError, NotImplementedError) as exc:
                    db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "archive_member_unreadable",
                                     f"{member_path}: {exc}")
                    continue
                budget.members -= 1
                budget.bytes_left -= len(blob)
                self._member(root, roles, rel, parent_occ, member_path, "archive_member", PurePosixPath(name).name,
                             blob, access, depth, budget)

    def _expand_email(self, root, roles, rel, parent_occ, data, access, depth, budget, prefix):
        try:
            message = email.message_from_bytes(data, policy=email.policy.default)
        except Exception as exc:  # malformed mail is data, never a crash
            db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "email_unparseable", str(exc)[:200])
            return
        index = 0
        for part in message.iter_attachments():
            index += 1
            filename = part.get_filename() or f"attachment-{index}.bin"
            filename = PurePosixPath(filename.replace("\\", "/")).name or f"attachment-{index}.bin"
            try:
                blob = part.get_payload(decode=True)
                if blob is None and part.get_content_type() == "message/rfc822":
                    inner = part.get_payload()
                    inner_msg = inner[0] if isinstance(inner, list) else inner
                    blob = inner_msg.as_bytes()
                    if not filename.lower().endswith(".eml"):
                        filename += ".eml"
            except Exception as exc:
                db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "attachment_unreadable", f"{filename}: {exc}"[:300])
                continue
            if blob is None:
                continue
            if budget.members <= 0 or len(blob) > budget.bytes_left:
                db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "archive_expansion_limit",
                                 f"attachment budget exhausted at {filename}")
                return
            budget.members -= 1
            budget.bytes_left -= len(blob)
            member_path = f"{prefix}attachment:{index}:{filename}"
            self._member(root, roles, rel, parent_occ, member_path, "attachment", filename, blob, access, depth, budget)

    def _expand_msg(self, root, roles, rel, parent_occ, data, access, depth, budget, prefix):
        try:
            message = legacy.parse_msg(legacy.open_ole(data))
        except (legacy.LegacyError, OleError, KeyError, ValueError) as exc:  # malformed mail is data, never a crash
            db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "email_unparseable", str(exc)[:200])
            return
        for index, (filename, blob, note) in enumerate(message.attachments, start=1):
            filename = PurePosixPath(filename.replace("\\", "/")).name or f"attachment-{index}.bin"
            if blob is None:
                if not note.startswith("embedded message"):
                    db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "attachment_not_stored", f"{filename}: {note}"[:300])
                continue
            if budget.members <= 0 or len(blob) > budget.bytes_left:
                db.add_exception(self.conn, self.run_id, "inventory", parent_occ, "archive_expansion_limit",
                                 f"attachment budget exhausted at {filename}")
                return
            budget.members -= 1
            budget.bytes_left -= len(blob)
            member_path = f"{prefix}attachment:{index}:{filename}"
            self._member(root, roles, rel, parent_occ, member_path, "attachment", filename, blob, access, depth, budget)

    # ---------- transfer manifest ----------
    def _reconcile_transfer(self) -> dict:
        manifest = self.cfg.transfer_manifest
        if manifest is None:
            return {"status": "unknown", "reason": "no prior transfer manifest supplied"}
        legacy_root = next(r for r in self.cfg.roots if r.role == "legacy")
        expected: dict[str, str] = {}
        invalid = 0
        for line in manifest.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 1)
            if len(parts) != 2 or len(parts[0]) != 64:
                continue
            clean = clean_relpath(parts[1].lstrip("*"))
            if clean is None:
                invalid += 1  # never echo the raw path: it may name a restricted location
                continue
            expected[clean] = parts[0].lower()
        actual = {
            row["relpath"]: row["sha256"]
            for row in self.conn.execute(
                "SELECT relpath, sha256 FROM occurrences WHERE run_id=? AND root=? AND kind='file'",
                (self.run_id, legacy_root.name),
            )
        }
        missing = sorted(p for p in expected if p not in actual)
        mismatch = sorted(p for p in expected if p in actual and actual[p] != expected[p])
        extra = sorted(p for p in actual if p not in expected)
        if invalid:
            db.add_exception(self.conn, self.run_id, "inventory", f"path:{legacy_root.name}:", "transfer_manifest_invalid_lines",
                             f"{invalid} manifest line(s) were not clean relative paths and were ignored")
        if missing:
            # A missing path has no inventoried occurrence to check access against, and Windows path
            # aliasing (trailing dots, short names, streams) defeats string matching. Fail closed:
            # the general reports get a count; the names go to the owner's private state only.
            private = self.cfg.state / f"transfer-missing-{self.run_id}.txt"
            private.write_text("\n".join(missing) + "\n", encoding="utf-8")
            db.add_exception(self.conn, self.run_id, "inventory", f"path:{legacy_root.name}:", "transfer_missing",
                             f"{len(missing)} manifest entr(ies) absent from the snapshot; names are in the private state folder")
        occ_ids = {row["relpath"]: row["occ_id"] for row in self.conn.execute(
            "SELECT relpath, occ_id FROM occurrences WHERE run_id=? AND root=? AND kind='file'", (self.run_id, legacy_root.name))}
        for path in mismatch:
            # Tied to the real occurrence, so its access boundary decides who may see it.
            db.add_exception(self.conn, self.run_id, "inventory", occ_ids[path], "transfer_hash_mismatch", f"bytes differ from manifest: {path}")
        self.conn.commit()
        status = "complete" if not missing and not mismatch else "incomplete"
        return {"status": status, "expected": len(expected), "missing": len(missing), "mismatch": len(mismatch), "extra": len(extra)}


def clean_relpath(text: str) -> str | None:
    """The root-relative POSIX form inventory uses, or None for absolute, escaping or empty paths."""
    text = text.strip().replace("\\", "/")
    if not text or text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        return None
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return "/".join(parts)


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _rel(root: Root, path: Path) -> str:
    try:
        return path.relative_to(root.path).as_posix() or "."
    except ValueError:
        return path.as_posix()


def _is_junction(entry: os.DirEntry) -> bool:
    is_junction = getattr(entry, "is_junction", None)
    if is_junction is not None:
        try:
            return bool(is_junction())
        except OSError:
            return False
    try:
        attrs = entry.stat(follow_symlinks=False).st_file_attributes  # type: ignore[attr-defined]
        return bool(attrs & stat_mod.FILE_ATTRIBUTE_REPARSE_POINT)
    except (AttributeError, OSError):
        return False


def read_occurrence_bytes(cfg: Config, conn: sqlite3.Connection, occ: dict) -> bytes:
    """Bytes of an occurrence: the source file, or the content-addressed member cache."""
    if occ["kind"] == "file":
        root = cfg.root(occ["root"])
        with open(long_path(root.path / occ["relpath"]), "rb") as handle:
            return handle.read()
    row = conn.execute("SELECT path FROM member_cache WHERE sha256=?", (occ["sha256"],)).fetchone()
    if row is None:
        raise FileNotFoundError(f"member cache missing for {occ['occ_id']}")
    return (cfg.state / row["path"]).read_bytes()


def source_path_for(cfg: Config, conn: sqlite3.Connection, run_id: str, sha256: str) -> Path | None:
    """A readable location holding these exact bytes, preferring physical source files."""
    row = conn.execute(
        "SELECT root, relpath FROM occurrences WHERE run_id=? AND sha256=? AND kind='file' AND status='ok' "
        "ORDER BY root, relpath LIMIT 1",
        (run_id, sha256),
    ).fetchone()
    if row is not None:
        return cfg.root(row["root"]).path / row["relpath"]
    cached = conn.execute("SELECT path FROM member_cache WHERE sha256=?", (sha256,)).fetchone()
    if cached is not None:
        return cfg.state / cached["path"]
    return None


def log_summary(counts: dict) -> None:
    log(f"inventory: {counts}")
