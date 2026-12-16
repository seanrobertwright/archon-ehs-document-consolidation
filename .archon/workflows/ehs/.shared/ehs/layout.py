"""Propose the hybrid layout, merge with the owner's Master, and stage verified copies.

One physical placement per exact content per access boundary. Every occurrence
maps to a placement or to a specific reason it has none.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections import defaultdict
from pathlib import Path, PurePosixPath

from . import db
from .classify import subject_group, subject_label
from .config import Config
from .inventory import source_path_for
from .util import copy_verified, hash_file, log, long_path, normalize_title

RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
MAX_REL = 200
GENERATED_PREFIX = "_GENERATED-NOTICE"
RELEASE_DIR = "release"


def safe_component(name: str, *, keep_ext: bool = True) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip()
    name = name.rstrip(". ") or "unnamed"
    stem, ext = (os.path.splitext(name) if keep_ext else (name, ""))
    if stem.lower().split(".")[0] in RESERVED:
        stem = "_" + stem
    return stem + ext


def _fit(folder: str, filename: str) -> str:
    rel = f"{folder}/{filename}"
    if len(rel) <= MAX_REL:
        return rel
    stem, ext = os.path.splitext(filename)
    room = MAX_REL - len(folder) - len(ext) - 2
    return f"{folder}/{stem[: max(room, 8)]}{ext}"


def folder_for(doc: dict, roles: set[str]) -> str:
    subject = doc["program"] or doc["function"]
    label = safe_component(subject_label(subject), keep_ext=False)
    group = subject_group(subject)
    if doc["doc_type"] in ("record", "correspondence"):
        year = (doc["content_date"] or "")[:4] or "Undated"
        return f"Records/{label}/{year}"
    if group == "program":
        base = f"Programs/{label}"
    elif group == "function":
        base = f"Governance/{label}"
    else:
        return "Unclassified"
    if doc["authority"] == "corporate":
        return f"{base}/Corporate"
    if doc["doc_type"] == "form":
        return f"{base}/Templates"
    if doc["lifecycle"] in ("draft", "working") and roles == {"my_documents"}:
        return f"{base}/Working"
    if doc["lifecycle"] == "historical":
        return f"{base}/Historical"
    if doc["doc_type"] in ("regulation", "permit", "assessment", "reference"):
        return f"{base}/References"
    return f"{base}/Site"


def _descriptive(doc: dict, ext: str) -> str | None:
    title = doc["title"] or ""
    if doc["confidence"] is None or doc["confidence"] < 0.7 or doc["title_conflict"] or doc["authority"] == "corporate":
        return None
    if not (6 <= len(title) <= 70) or not re.search(r"[A-Za-z]{4}", title) or re.search(r"[.;:]\s|[.;:]$|\d{3}-\d{2}-\d{4}", title):
        return None  # sentences and anything that looks like personal data never become file names
    cleaned = re.sub(r"\s+", " ", re.sub(r"[^\w\s\-&(),.]", " ", title)).strip(" .")
    return safe_component(cleaned + ext) if cleaned else None


def _boundary_of(path: str) -> str:
    parts = path.split("/")
    if len(parts) > 2 and parts[0] == RELEASE_DIR and parts[1] == "Restricted":
        return parts[2]
    return "general"


def latest_baseline(cfg: Config) -> dict | None:
    pointer = cfg.accepted / "CURRENT.json"
    if not pointer.is_file():
        return None
    current = json.loads(pointer.read_text(encoding="utf-8"))
    manifest = cfg.accepted / current["snapshot"] / "manifest.json"
    if not manifest.is_file():
        return None
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["run_id"] = current["run_id"]
    return data


def scan_master(cfg: Config) -> dict[str, str]:
    """Relative path -> sha256 for the editable Master, excluding Incoming and generated notices."""
    out: dict[str, str] = {}
    if cfg.master is None or not cfg.master.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(cfg.master):
        here = Path(dirpath)
        if cfg.incoming is not None and (here == cfg.incoming or cfg.incoming in here.parents):
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if not (cfg.incoming is not None and here / d == cfg.incoming)]
        for filename in filenames:
            if filename.startswith(".tmp-") or filename.startswith(".copy-"):
                continue
            path = here / filename
            rel = path.relative_to(cfg.master).as_posix()
            out[rel] = hash_file(path)[0]
    return out


def plan(cfg: Config, conn: sqlite3.Connection, run_id: str) -> dict:
    """Compute placements and the occurrence map in the database. No bytes move yet."""
    conn.execute("DELETE FROM placements WHERE run_id=?", (run_id,))
    conn.execute("DELETE FROM occ_map WHERE run_id=?", (run_id,))
    conn.execute("DELETE FROM exceptions WHERE run_id=? AND stage='layout'", (run_id,))
    docs = {d["sha256"]: d for d in db.rows(conn, "SELECT * FROM docs WHERE run_id=?", (run_id,))}
    occs = db.rows(conn, "SELECT * FROM occurrences WHERE run_id=? ORDER BY root, relpath, member_path", (run_id,))
    by_sha: dict[str, list[dict]] = defaultdict(list)
    for occ in occs:
        if occ["sha256"]:
            by_sha[occ["sha256"]].append(occ)
    links = db.rows(conn, "SELECT sha256, target, resolved_sha, status FROM dependencies WHERE run_id=? AND kind='workbook_link'", (run_id,))
    linked: dict[str, list[dict]] = defaultdict(list)
    link_targets: dict[str, str] = {}
    for dep in links:
        linked[dep["sha256"]].append(dep)
        if dep["resolved_sha"]:
            link_targets[dep["resolved_sha"]] = dep["sha256"]

    family_members: set[str] = set()
    for row in conn.execute("SELECT a, b FROM relations WHERE run_id=? AND kind IN ('near_match','revision_candidate','signed_variant','format_pair','same_title','possible_predecessor','possible_successor','related_version_order_unknown')", (run_id,)):
        family_members.update((row["a"], row["b"]))

    baseline = latest_baseline(cfg)
    master = scan_master(cfg)
    base_files: dict[str, str] = {}
    if baseline:
        base_files = {f["path"]: f["sha256"] for f in baseline["files"] if f["path"].startswith(RELEASE_DIR + "/")}
    base_by_sha: dict[str, list[str]] = defaultdict(list)
    for path, sha in base_files.items():
        base_by_sha[sha].append(path)
    master_release = {p: s for p, s in master.items() if p.startswith(RELEASE_DIR + "/")}
    master_by_sha: dict[str, list[str]] = defaultdict(list)
    for path, sha in master_release.items():
        master_by_sha[sha].append(path)

    used: set[str] = set()
    merge_log: list[dict] = []
    counts = defaultdict(int)

    def claim(rel: str) -> str:
        stem, ext = os.path.splitext(rel)
        candidate, n = rel, 2
        while candidate.lower() in used:
            candidate = f"{stem} ({n}){ext}"
            n += 1
        used.add(candidate.lower())
        return candidate

    # Owner state wins: edited, added and moved files keep the owner's path and bytes.
    reserved_paths: dict[str, tuple[str, str]] = {}
    for path, sha in sorted(master_release.items()):
        if PurePosixPath(path).name.startswith(GENERATED_PREFIX):
            continue
        base_sha = base_files.get(path)
        if base_sha is None:
            origin = "master_new" if sha not in base_by_sha else "master_moved"
        elif base_sha != sha:
            origin = "master_edited"
        else:
            origin = "baseline"
        reserved_paths[path] = (sha, origin)
        used.add(path.lower())
        if origin != "baseline":
            merge_log.append({"event": origin, "path": path, "sha256": sha})
            counts[origin] += 1
    deleted_by_owner = {sha for path, sha in base_files.items() if path not in master_release and sha not in master_by_sha} if master else set()
    for sha in sorted(deleted_by_owner):
        merge_log.append({"event": "owner_deleted", "sha256": sha, "paths": base_by_sha[sha]})
        counts["owner_deleted"] += 1

    placed_paths: dict[tuple[str, str], str] = {}
    for sha, group in sorted(by_sha.items()):
        doc = docs.get(sha)
        first = group[0]
        boundaries = sorted({o["access"] for o in group})
        if doc is not None and doc["sensitivity"] == "sensitive_uncertain":
            boundaries = ["restricted-pending"]
        roles = {r.split("@")[0] for o in group for r in json.loads(o["roles"])}
        for boundary in boundaries:
            if first["detected_type"] == "zip":
                folder, filename, naming = "Archives", safe_component(first["name"]), "original"
            elif doc is None:
                folder, filename, naming = "Unclassified", safe_component(first["name"]), "original"
            else:
                folder = folder_for(doc, roles)
                if sha in link_targets or sha in linked:
                    anchor = link_targets.get(sha, sha)
                    anchor_doc = docs.get(anchor) or doc
                    folder = folder_for(anchor_doc, roles) + "/Linked - " + safe_component(normalize_title(anchor_doc["title"] or "workbook")[:40] or "workbook", keep_ext=False)
                    filename, naming = safe_component(first["name"]), "original-linked-group"
                else:
                    # Members of a version family keep original names: their identity is exactly what is in question.
                    descriptive = None if sha in family_members else _descriptive(doc, first["ext"])
                    filename, naming = (descriptive, "descriptive") if descriptive else (safe_component(first["name"]), "original")
            if boundary != "general":
                folder = f"Restricted/{boundary}/{folder}"
            rel = f"{RELEASE_DIR}/" + _fit(folder, filename)
            if naming == "descriptive" and rel.lower() in used:
                filename, naming = safe_component(first["name"]), "original"  # a collision means identity is not clear
                rel = f"{RELEASE_DIR}/" + _fit(folder, filename)
            origin = "source"
            owner_paths = [p for p in master_by_sha.get(sha, []) if p in reserved_paths and _boundary_of(p) == boundary]
            if owner_paths:
                rel, origin = owner_paths[0], "master_existing"
            elif sha in deleted_by_owner:
                for occ in group:
                    if occ["access"] == boundary or boundary == "restricted-pending":
                        conn.execute("INSERT OR REPLACE INTO occ_map VALUES (?, ?, NULL, ?)", (run_id, occ["occ_id"], "owner_deleted_in_master"))
                continue
            elif base_by_sha.get(sha) and cfg.master is None:
                rel = claim(base_by_sha[sha][0])
            else:
                if rel.lower() in {p.lower() for p in reserved_paths}:
                    reserved_sha, _ = reserved_paths.get(rel, (None, None))
                    if reserved_sha != sha:
                        merge_log.append({"event": "conflict_owner_path", "path": rel, "proposed_sha256": sha})
                        counts["conflicts"] += 1
                rel = claim(rel)
            conn.execute(
                "INSERT OR REPLACE INTO placements (run_id, sha256, boundary, dest, naming, verified, origin) VALUES (?, ?, ?, ?, ?, 0, ?)",
                (run_id, sha, boundary, rel, naming, origin),
            )
            placed_paths[(sha, boundary)] = rel
            counts["placements"] += 1
        for occ in group:
            boundary = "restricted-pending" if doc is not None and doc["sensitivity"] == "sensitive_uncertain" else occ["access"]
            dest = placed_paths.get((sha, boundary))
            if dest is None:
                continue
            exists = conn.execute("SELECT 1 FROM occ_map WHERE run_id=? AND occ_id=?", (run_id, occ["occ_id"])).fetchone()
            if exists:
                continue
            primary = occ is next(o for o in group if (("restricted-pending" if doc is not None and doc["sensitivity"] == "sensitive_uncertain" else o["access"]) == boundary))
            reason = "placed" if primary else "exact_duplicate_same_boundary"
            if occ["detected_type"] == "zip":
                reason = "container_placed_members_placed_individually" if primary else "exact_duplicate_container"
            conn.execute("INSERT OR REPLACE INTO occ_map VALUES (?, ?, ?, ?)", (run_id, occ["occ_id"], dest, reason))
    # Owner files with no source occurrence are carried forward untouched.
    for path, (sha, origin) in sorted(reserved_paths.items()):
        if conn.execute("SELECT 1 FROM placements WHERE run_id=? AND dest=?", (run_id, path)).fetchone():
            continue
        boundary = _boundary_of(path)
        conn.execute(
            "INSERT OR REPLACE INTO placements (run_id, sha256, boundary, dest, naming, verified, origin) VALUES (?, ?, ?, ?, 'owner', 0, ?)",
            (run_id, f"{sha}", boundary, path, "master_carry" if origin == "baseline" else origin),
        )
        counts["owner_carried"] += 1
    for occ in occs:
        if occ["status"] != "ok":
            conn.execute("INSERT OR REPLACE INTO occ_map VALUES (?, ?, NULL, ?)", (run_id, occ["occ_id"], f"exception: {occ['error']}"))
    conn.execute("DELETE FROM stages WHERE run_id=? AND stage='merge-log'", (run_id,))
    conn.execute(
        "INSERT INTO stages (run_id, stage, status, detail) VALUES (?, 'merge-log', 'info', ?)",
        (run_id, db.dumps({"baseline_run": baseline["run_id"] if baseline else None, "events": merge_log})),
    )
    conn.commit()
    log(f"layout: {dict(counts)}")
    return {**dict(counts), "baseline_run": baseline["run_id"] if baseline else None}


def stage(cfg: Config, conn: sqlite3.Connection, run_id: str, candidate: Path) -> dict:
    """Copy each placement into the candidate through a verified temporary file."""
    counts = defaultdict(int)
    for placement in db.rows(conn, "SELECT * FROM placements WHERE run_id=? ORDER BY dest", (run_id,)):
        target = candidate / placement["dest"]
        if os.path.exists(long_path(target)):
            actual, _ = hash_file(target)
            if actual == placement["sha256"]:
                conn.execute("UPDATE placements SET verified=1 WHERE run_id=? AND dest=?", (run_id, placement["dest"]))
                counts["already_staged"] += 1
                continue
            raise FileExistsError(f"refusing to overwrite a different file in the candidate: {placement['dest']}")
        if placement["origin"] in ("master_existing", "master_carry", "master_new", "master_edited", "master_moved"):
            source = cfg.master / placement["dest"] if cfg.master else None
        else:
            source = source_path_for(cfg, conn, run_id, placement["sha256"])
        if source is None or not os.path.exists(long_path(source)):
            db.add_exception(conn, run_id, "stage", placement["sha256"], "source_missing", f"no readable source for {placement['dest']}")
            counts["missing_source"] += 1
            continue
        try:
            copy_verified(Path(source), target, placement["sha256"])
        except (OSError, IOError) as exc:
            db.add_exception(conn, run_id, "stage", placement["sha256"], "copy_failed", f"{placement['dest']}: {exc}"[:300])
            counts["copy_failed"] += 1
            continue
        conn.execute("UPDATE placements SET verified=1 WHERE run_id=? AND dest=?", (run_id, placement["dest"]))
        counts["copied"] += 1
        if counts["copied"] % 200 == 0:
            conn.commit()
    conn.commit()
    log(f"stage: {dict(counts)}")
    return dict(counts)
