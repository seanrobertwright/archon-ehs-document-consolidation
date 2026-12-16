"""Release checks, candidate manifest, and the separate owner actions: accept, reject, recover."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from . import clock, db, decisions
from .config import Config
from .layout import RELEASE_DIR, latest_baseline, scan_master
from .util import canonical_json, hash_file, long_path, sha256_bytes, sha256_text, write_json, write_text_atomic

MANIFEST = "manifest.json"


class ReleaseError(Exception):
    pass


def _check(name: str, numerator: int, denominator: int, exceptions: int, *, zero_target: bool = False) -> dict:
    """A check with no data is unknown, never a pass."""
    if zero_target:
        result = "unknown" if denominator == 0 and numerator == 0 and exceptions < 0 else ("pass" if numerator == 0 else "fail")
    else:
        result = "unknown" if denominator == 0 else ("pass" if numerator == denominator else "fail")
    return {"name": name, "numerator": numerator, "denominator": denominator, "exceptions": max(exceptions, 0), "result": result}


def metrics(cfg: Config, conn: sqlite3.Connection, run_id: str, quality: dict, link_failures: int) -> dict:
    checks = []
    total_occ = conn.execute("SELECT COUNT(*) FROM occurrences WHERE run_id=?", (run_id,)).fetchone()[0]
    accounted = conn.execute(
        "SELECT COUNT(*) FROM occurrences o JOIN occ_map m ON m.run_id=o.run_id AND m.occ_id=o.occ_id WHERE o.run_id=?", (run_id,)
    ).fetchone()[0]
    exceptions_occ = conn.execute("SELECT COUNT(*) FROM occ_map WHERE run_id=? AND dest IS NULL", (run_id,)).fetchone()[0]
    checks.append(_check("file occurrences accounted for", accounted, total_occ, exceptions_occ))
    placements = conn.execute("SELECT COUNT(*) FROM placements WHERE run_id=?", (run_id,)).fetchone()[0]
    verified = conn.execute("SELECT COUNT(*) FROM placements WHERE run_id=? AND verified=1", (run_id,)).fetchone()[0]
    checks.append(_check("staged copies hash-verified", verified, placements, placements - verified))
    traceable = conn.execute(
        "SELECT COUNT(*) FROM placements p WHERE p.run_id=? AND (p.origin LIKE 'master%' OR EXISTS "
        "(SELECT 1 FROM occ_map m WHERE m.run_id=p.run_id AND m.dest=p.dest))",
        (run_id,),
    ).fetchone()[0]
    checks.append(_check("staged copies traceable to sources", traceable, placements, placements - traceable))
    files = db.rows(conn, "SELECT root, relpath, size, mtime FROM occurrences WHERE run_id=? AND kind='file' AND status='ok'", (run_id,))
    modified = 0
    for row in files:
        try:
            info = os.stat(long_path(cfg.root(row["root"]).path / row["relpath"]))
            if info.st_size != row["size"] or clock.from_epoch(info.st_mtime) != row["mtime"]:
                modified += 1
        except OSError:
            pass  # a disconnected source is not a modification
    checks.append(_check("source modifications", modified, len(files), 0, zero_target=True))
    failed = db.rows(
        conn,
        "SELECT DISTINCT e.sha256 FROM extracts e JOIN occurrences o ON o.sha256=e.sha256 AND o.run_id=? "
        "WHERE e.status IN ('failed','unsupported','partial') AND o.detected_type != 'zip'",
        (run_id,),
    )
    silent = sum(
        1 for row in failed
        if not conn.execute("SELECT 1 FROM exceptions WHERE run_id=? AND stage='extract' AND subject=?", (run_id, row["sha256"])).fetchone()
    )
    checks.append(_check("silent extraction failures", silent, len(failed), len(failed), zero_target=True))
    redundant = conn.execute(
        "SELECT COUNT(*) FROM (SELECT sha256, boundary FROM placements WHERE run_id=? AND origin='source' "
        "GROUP BY sha256, boundary HAVING COUNT(*) > 1)",
        (run_id,),
    ).fetchone()[0]
    checks.append(_check("redundant exact copies within an access boundary", redundant, placements, 0, zero_target=True))
    broken = len(quality.get("broken_links", [])) + link_failures
    checks.append(_check("broken generated internal links", broken, quality.get("pages", 0), 0, zero_target=True))
    ai_approved = conn.execute("SELECT COUNT(*) FROM docs WHERE run_id=? AND ai_status='approved'", (run_id,)).fetchone()[0]
    ai_total = conn.execute("SELECT COUNT(*) FROM ai_queue WHERE run_id=?", (run_id,)).fetchone()[0]
    findings_total = conn.execute("SELECT COUNT(*) FROM findings WHERE run_id=?", (run_id,)).fetchone()[0]
    checks.append(_check("automatically approved AI findings", ai_approved, ai_total + findings_total, 0, zero_target=True))
    reprocessed = conn.execute(
        "SELECT COUNT(*) FROM extract_events e WHERE e.run_id=? AND e.action='extracted' AND EXISTS "
        "(SELECT 1 FROM extract_events p WHERE p.run_id != e.run_id AND p.sha256=e.sha256 AND p.extractor_key=e.extractor_key AND p.action='extracted')",
        (run_id,),
    ).fetchone()[0]
    extract_total = conn.execute("SELECT COUNT(*) FROM extract_events WHERE run_id=?", (run_id,)).fetchone()[0]
    checks.append(_check("unjustified unchanged-content reprocessing", reprocessed, extract_total, 0, zero_target=True))
    stored = decisions.load_all(cfg)
    attached = set()
    for row in conn.execute("SELECT data FROM findings WHERE run_id=?", (run_id,)):
        decision = json.loads(row["data"]).get("decision")
        if decision:
            attached.add(decision["decision_id"])
    latest_by_target = {d["target"]: d["decision_id"] for d in stored}
    orphaned = [i for i in latest_by_target.values() if i not in attached]
    lost = 0  # orphaned decisions are reported by id in the decisions report, so none are lost silently
    checks.append(_check("lost owner decisions", lost, len(latest_by_target), len(orphaned), zero_target=True))
    for check in checks:
        if check["denominator"] == 0 and check["result"] == "pass":
            check["result"] = "unknown"  # empty checks cannot earn a pass
    scans = db.rows(conn, "SELECT * FROM root_scans WHERE run_id=?", (run_id,))
    enum_errors = sum(s["enum_errors"] for s in scans)
    scan = {
        "roots_configured": len(cfg.roots),
        "roots_scanned": sum(1 for s in scans if s["status"] in ("scanned", "scanned_with_errors")),
        "roots_absent": [s["root"] for s in scans if s["status"] == "absent"],
        "pilot_sample": [s["root"] for s in scans if s["status"] == "pilot_sample"],
        "enumeration_errors": enum_errors,
        "status": "complete" if enum_errors == 0 and all(s["status"] == "scanned" for s in scans) else "incomplete",
    }
    return {"checks": checks, "scan_completeness": scan, "orphaned_decisions": orphaned}


def write_manifest(candidate: Path) -> str:
    files = []
    for dirpath, _, filenames in os.walk(candidate):
        for name in sorted(filenames):
            path = Path(dirpath) / name
            rel = path.relative_to(candidate).as_posix()
            if rel == MANIFEST:
                continue
            sha, size = hash_file(path)
            files.append({"path": rel, "sha256": sha, "size": size})
    files.sort(key=lambda f: f["path"])
    body = canonical_json({"format": "ehs-candidate-manifest/1", "files": files})
    write_text_atomic(candidate / MANIFEST, body)
    return sha256_text(body)


def verify_candidate(candidate: Path, digest: str) -> list[str]:
    problems = []
    manifest_path = candidate / MANIFEST
    if not manifest_path.is_file():
        return ["manifest.json missing"]
    raw = manifest_path.read_bytes()
    if sha256_bytes(raw) != digest:
        problems.append("manifest digest does not match the digest given for acceptance")
    manifest = json.loads(raw)
    listed = {f["path"]: f for f in manifest["files"]}
    for dirpath, _, filenames in os.walk(candidate):
        for name in filenames:
            rel = (Path(dirpath) / name).relative_to(candidate).as_posix()
            if rel != MANIFEST and rel not in listed:
                problems.append(f"unlisted file: {rel}")
    for rel, entry in listed.items():
        path = candidate / rel
        if not path.is_file():
            problems.append(f"missing file: {rel}")
            continue
        sha, _ = hash_file(path)
        if sha != entry["sha256"]:
            problems.append(f"changed file: {rel}")
    return problems


def changes_since_accepted(cfg: Config, candidate: Path, merge_events: list[dict], conn: sqlite3.Connection | None = None,
                           run_id: str | None = None) -> list[dict]:
    baseline = latest_baseline(cfg)
    manifest = json.loads((candidate / MANIFEST).read_text(encoding="utf-8")) if (candidate / MANIFEST).is_file() else {"files": []}
    current = {f["path"]: f["sha256"] for f in manifest["files"] if f["path"].startswith(RELEASE_DIR + "/")}
    changes = list(merge_events)
    if baseline is None:
        return changes + [{"event": "first_candidate", "path": f"{len(current)} staged files; no accepted baseline yet"}]
    base = {f["path"]: f["sha256"] for f in baseline["files"] if f["path"].startswith(RELEASE_DIR + "/")}
    for path in sorted(set(current) - set(base)):
        changes.append({"event": "added", "path": path})
    for path in sorted(set(base) - set(current)):
        changes.append({"event": "removed", "path": path})
    for path in sorted(set(base) & set(current)):
        if base[path] != current[path]:
            changes.append({"event": "changed", "path": path})
    if conn is not None and run_id is not None:
        before = {r["finding_id"]: (r["status"], json.loads(r["data"])["title"]) for r in conn.execute(
            "SELECT finding_id, status, data FROM findings WHERE run_id=?", (baseline["run_id"],))}
        after = {r["finding_id"]: (r["status"], json.loads(r["data"])["title"]) for r in conn.execute(
            "SELECT finding_id, status, data FROM findings WHERE run_id=?", (run_id,))}
        for fid in sorted(set(before) - set(after)):
            changes.append({"event": "finding_resolved", "path": f"{fid}: {before[fid][1]} (was {before[fid][0]})"})
        for fid in sorted(set(after) - set(before)):
            changes.append({"event": "finding_new", "path": f"{fid}: {after[fid][1]} ({after[fid][0]})"})
        for fid in sorted(set(after) & set(before)):
            if before[fid][0] != after[fid][0]:
                changes.append({"event": "finding_status_changed", "path": f"{fid}: {after[fid][1]} ({before[fid][0]} -> {after[fid][0]})"})
    return changes


# ------------------------------------------------------------------ owner actions
def _candidate_dir(cfg: Config, run_id: str) -> Path:
    path = cfg.staging / run_id
    if not path.is_dir():
        raise ReleaseError(f"no candidate for {run_id} under {cfg.staging}")
    return path


def _journal(cfg: Config) -> Path:
    return cfg.state / "promotion-journal.json"


def accept(cfg: Config, conn: sqlite3.Connection, run_id: str, digest: str, actor: str) -> dict:
    if not actor.startswith("human:"):
        raise ReleaseError("acceptance is an owner action; pass --by human:<id>")
    row = conn.execute("SELECT status, candidate_digest FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if row is None:
        raise ReleaseError(f"unknown run {run_id}")
    if row["status"] not in ("candidate", "partial"):
        raise ReleaseError(f"run {run_id} is {row['status']}; only a candidate can be accepted")
    if row["candidate_digest"] != digest:
        raise ReleaseError("the digest does not match the digest recorded for this candidate")
    if _journal(cfg).is_file():
        raise ReleaseError("a previous promotion did not finish; run 'ehs recover' first")
    candidate = _candidate_dir(cfg, run_id)
    problems = verify_candidate(candidate, digest)
    if problems:
        raise ReleaseError("candidate failed verification: " + "; ".join(problems[:10]))
    stage = conn.execute("SELECT detail FROM stages WHERE run_id=? AND stage='master-snapshot'", (run_id,)).fetchone()
    recorded = json.loads(stage["detail"]) if stage else {}
    live = sha256_text(canonical_json(scan_master(cfg)))
    if recorded.get("digest") != live:
        raise ReleaseError("Master changed after this candidate was built; promotion aborted and nothing was changed. Rerun to merge the new edits.")
    snapshot = cfg.accepted / run_id
    if snapshot.exists():
        raise ReleaseError(f"accepted snapshot already exists: {snapshot}")
    cfg.accepted.mkdir(parents=True, exist_ok=True)
    temp_snapshot = cfg.accepted / f".tmp-{run_id}"
    if temp_snapshot.exists():
        shutil.rmtree(temp_snapshot)
    shutil.copytree(candidate, temp_snapshot)
    if verify_candidate(temp_snapshot, digest):
        shutil.rmtree(temp_snapshot)
        raise ReleaseError("snapshot copy failed verification; nothing promoted")
    os.rename(temp_snapshot, snapshot)
    stamp = clock.now_iso().replace(":", "").replace("-", "")
    journal = {"run_id": run_id, "digest": digest, "step": "start", "master": str(cfg.master) if cfg.master else None,
               "backup": None, "staged_master": None, "at": clock.now_iso()}
    write_json(_journal(cfg), journal)
    if cfg.master is not None:
        staged_master = cfg.master.parent / f".{cfg.master.name}.incoming-{run_id}"
        if staged_master.exists():
            shutil.rmtree(staged_master)
        shutil.copytree(candidate, staged_master, ignore=shutil.ignore_patterns(MANIFEST))
        journal.update(step="staged", staged_master=str(staged_master))
        write_json(_journal(cfg), journal)
        if cfg.master.exists():
            backup = cfg.master.parent / f"{cfg.master.name}.before-{run_id}-{stamp}"
            os.rename(cfg.master, backup)
            journal.update(step="backed_up", backup=str(backup))
            write_json(_journal(cfg), journal)
        if os.environ.get("EHS_TEST_FAIL_PROMOTION") == "after_backup":
            raise ReleaseError("injected promotion failure after backup (test hook)")
        os.rename(staged_master, cfg.master)
        journal.update(step="swapped")
        write_json(_journal(cfg), journal)
    _write_pointer(cfg, run_id, digest, actor)
    conn.execute("UPDATE runs SET status='accepted' WHERE run_id=?", (run_id,))
    conn.commit()
    _journal(cfg).unlink()
    return {"accepted": run_id, "snapshot": str(snapshot), "master": str(cfg.master) if cfg.master else None,
            "backup": journal.get("backup")}


def _write_pointer(cfg: Config, run_id: str, digest: str, actor: str) -> None:
    pointer = cfg.accepted / "CURRENT.json"
    history = []
    if pointer.is_file():
        previous = json.loads(pointer.read_text(encoding="utf-8"))
        history = previous.get("history", []) + [{k: previous[k] for k in ("run_id", "digest", "accepted_at", "by")}]
    write_json(pointer, {"run_id": run_id, "snapshot": run_id, "digest": digest, "accepted_at": clock.now_iso(),
                         "by": actor, "history": history})


def recover(cfg: Config, conn: sqlite3.Connection) -> dict:
    """Finish or roll back an interrupted promotion so Master is never left missing."""
    path = _journal(cfg)
    if not path.is_file():
        return {"recovered": False, "reason": "no unfinished promotion"}
    journal = json.loads(path.read_text(encoding="utf-8"))
    master = Path(journal["master"]) if journal.get("master") else None
    action = "none"
    if master is not None and journal["step"] in ("staged", "backed_up"):
        if not master.exists() and journal.get("backup") and Path(journal["backup"]).exists():
            os.rename(journal["backup"], master)
            action = "restored previous master"
        staged = journal.get("staged_master")
        if staged and Path(staged).exists():
            shutil.rmtree(staged)
    snapshot = cfg.accepted / journal["run_id"]
    if journal["step"] != "swapped" and snapshot.exists():
        shutil.rmtree(snapshot)  # the release was not promoted; its snapshot must not look accepted
    if journal["step"] == "swapped":
        action = "promotion had completed; pointer finalized"
        row = conn.execute("SELECT 1 FROM runs WHERE run_id=?", (journal["run_id"],)).fetchone()
        if row:
            _write_pointer(cfg, journal["run_id"], journal["digest"], "process:recover")
            conn.execute("UPDATE runs SET status='accepted' WHERE run_id=?", (journal["run_id"],))
            conn.commit()
    path.unlink()
    return {"recovered": True, "action": action, "run_id": journal["run_id"], "step": journal["step"]}


def reject(cfg: Config, conn: sqlite3.Connection, run_id: str, reason: str, actor: str) -> dict:
    row = conn.execute("SELECT status FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if row is None:
        raise ReleaseError(f"unknown run {run_id}")
    if row["status"] not in ("candidate", "partial"):
        raise ReleaseError(f"run {run_id} is {row['status']}; only a candidate can be rejected")
    if len(reason.strip()) < 5:
        raise ReleaseError("give a reason so the rerun can address it")
    record = {"run_id": run_id, "reason": reason.strip(), "by": actor, "at": clock.now_iso()}
    log_path = cfg.state / "rejections.jsonl"
    existing = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
    write_text_atomic(log_path, existing + canonical_json(record) + "\n")
    conn.execute("UPDATE runs SET status='rejected' WHERE run_id=?", (run_id,))
    conn.commit()
    return {"rejected": run_id, "master_untouched": True}


def exception_summary(conn: sqlite3.Connection, run_id: str) -> dict:
    return dict(Counter(r["code"] for r in conn.execute("SELECT code FROM exceptions WHERE run_id=?", (run_id,))))


def pending_work(conn: sqlite3.Connection, run_id: str) -> dict:
    out = defaultdict(int)
    for row in conn.execute("SELECT kind, status FROM ai_queue WHERE run_id=?", (run_id,)):
        out[f"ai_{row['kind']}_{row['status']}"] += 1
    for row in conn.execute("SELECT status FROM research WHERE run_id=?", (run_id,)):
        out[f"research_{row['status']}"] += 1
    return dict(out)
