"""Stage orchestration shared by the Archon workflow nodes and the offline CLI.

Each stage is idempotent and checkpointed in the state database, so a rerun of
the same run id after an interruption resumes instead of starting over.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import sqlite3
from pathlib import Path

from . import ENGINE_VERSION, classify, clock, dashboard, db, decisions, extract, gaps, inventory, layout, relate, release, reports, wiki
from .config import Config, ConfigError, load
from .model import load as load_model
from .util import canonical_json, link_target, log, sha256_text, write_json, write_text_atomic

STAGES = ["inventory", "extract", "classify", "relate", "gaps", "layout", "stage", "publish"]


def new_run_id() -> str:
    stamp = clock.now_utc().strftime("%Y%m%dT%H%M%SZ")
    return f"run-{stamp}-{secrets.token_hex(3)}"


def config_digest(cfg: Config) -> str:
    return sha256_text(cfg.source.read_text(encoding="utf-8"))


def processing_digest(cfg: Config) -> str:
    """What decides stage results: inputs, outputs, facts and limits, but not the run mode used to resume."""
    return sha256_text(canonical_json({
        "roots": [[r.name, r.role, str(r.path), r.access] for r in cfg.roots],
        "restricted": [[r.root, r.glob, r.boundary] for r in cfg.restricted],
        "facts": cfg.facts, "site": {k: v for k, v in cfg.site.items() if k != "facts"},
        "paths": [str(p) for p in cfg.output_paths().values()],
        "limits": [cfg.max_archive_depth, cfg.max_archive_members, cfg.max_archive_bytes, cfg.pilot_limit if cfg.mode == "pilot" else None],
        "ai": [cfg.hosted_ai, list(cfg.ai_permitted), cfg.public_research],
    }))


def preflight(config_path: str, run_id: str | None = None, archon_run_id: str | None = None) -> dict:
    """Validate everything that can fail early. Returns one error list, or the run to use."""
    try:
        cfg = load(config_path)
    except ConfigError as exc:
        return {"ok": False, "errors": exc.errors, "run_id": "", "ai_enabled": False, "research_enabled": False, "warnings": []}
    errors: list[str] = []
    for out in (cfg.state, cfg.staging, cfg.accepted):
        try:
            out.mkdir(parents=True, exist_ok=True)
            probe = out / f".probe-{secrets.token_hex(4)}"
            probe.write_text("x", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            errors.append(f"cannot write {out}: {exc}")
    free = shutil.disk_usage(cfg.staging if cfg.staging.exists() else cfg.staging.parent).free
    needed = sum(_tree_size(r.path) for r in cfg.roots if r.path.exists()) * 2
    if free < needed:
        errors.append(f"not enough free disk for staging: need about {needed // 2**20} MiB, have {free // 2**20} MiB")
    if errors:
        return {"ok": False, "errors": errors, "run_id": "", "ai_enabled": False, "research_enabled": False, "warnings": cfg.warnings}
    conn = db.connect(cfg.state)
    if cfg.mode == "resume":
        row = conn.execute("SELECT run_id, status FROM runs WHERE run_id=?", (cfg.resume_run_id,)).fetchone()
        if row is None:
            return {"ok": False, "errors": [f"resume_run_id {cfg.resume_run_id} is not in the state database"], "run_id": "",
                    "ai_enabled": False, "research_enabled": False, "warnings": cfg.warnings}
        if row["status"] in ("accepted", "rejected"):
            return {"ok": False, "errors": [f"run {cfg.resume_run_id} is {row['status']}; start a new run instead"], "run_id": "",
                    "ai_enabled": False, "research_enabled": False, "warnings": cfg.warnings}
        run_id = cfg.resume_run_id
    run_id = run_id or new_run_id()
    existing = conn.execute("SELECT config_digest FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO runs (run_id, started_at, mode, config_digest, status, engine_version, archon_run_id) VALUES (?, ?, ?, ?, 'running', ?, ?)",
            (run_id, clock.now_iso(), cfg.mode, config_digest(cfg), ENGINE_VERSION, archon_run_id),
        )
    else:
        conn.execute("UPDATE runs SET status='running' WHERE run_id=?", (run_id,))
    if cfg.decisions is not None:
        latest = conn.execute("SELECT run_id FROM runs WHERE status IN ('candidate','partial','accepted','rejected') ORDER BY started_at DESC LIMIT 1").fetchone()
        if latest is not None:
            fingerprints = {r["finding_id"]: json.loads(r["data"])["fingerprint"] for r in conn.execute("SELECT finding_id, data FROM findings WHERE run_id=?", (latest["run_id"],))}
            try:
                decisions.import_file(cfg, cfg.decisions, fingerprints)
            except decisions.DecisionError as exc:
                conn.close()
                return {"ok": False, "errors": [f"paths.decisions: {exc}"], "run_id": "", "ai_enabled": False, "research_enabled": False, "warnings": cfg.warnings}
    conn.commit()
    conn.close()
    return {"ok": True, "errors": [], "run_id": run_id, "ai_enabled": cfg.hosted_ai, "research_enabled": cfg.public_research,
            "warnings": cfg.warnings, "mode": cfg.mode}


def _tree_size(path: Path) -> int:
    total = 0
    for dirpath, _, filenames in os.walk(path):
        for name in filenames:
            try:
                total += os.stat(os.path.join(dirpath, name)).st_size
            except OSError:
                continue
    return total


def _stage_done(conn: sqlite3.Connection, run_id: str, stage: str, input_digest: str) -> dict | None:
    row = conn.execute("SELECT status, input_digest, detail FROM stages WHERE run_id=? AND stage=?", (run_id, stage)).fetchone()
    if row and row["status"] == "done" and row["input_digest"] == input_digest:
        return json.loads(row["detail"] or "{}")
    return None


def _mark(conn, run_id: str, stage: str, status: str, input_digest: str, detail: dict) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO stages (run_id, stage, status, started_at, finished_at, input_digest, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_id, stage, status, detail.get("_started"), clock.now_iso(), input_digest, db.dumps({k: v for k, v in detail.items() if not k.startswith("_")})),
    )
    conn.commit()


def candidate_dir(cfg: Config, run_id: str) -> Path:
    return cfg.staging / run_id


def run_stage(config_path: str, run_id: str, stage: str) -> dict:
    cfg = load(config_path)
    conn = db.connect(cfg.state)
    try:
        if conn.execute("SELECT 1 FROM runs WHERE run_id=?", (run_id,)).fetchone() is None:
            raise RuntimeError(f"run {run_id} was not created by preflight")
        upstream = conn.execute(
            "SELECT GROUP_CONCAT(stage || ':' || COALESCE(finished_at,''), ',') FROM stages WHERE run_id=? AND stage IN (%s)"
            % ",".join("?" for _ in STAGES[: STAGES.index(stage)]),
            (run_id, *STAGES[: STAGES.index(stage)]),
        ).fetchone()[0] if STAGES.index(stage) else ""
        input_digest = sha256_text(canonical_json([processing_digest(cfg), stage, upstream or "", ENGINE_VERSION]))
        done = _stage_done(conn, run_id, stage, input_digest)
        if done is not None:
            log(f"{stage}: already complete for this input; skipped")
            return {"stage": stage, "status": "skipped_complete", **done}
        started = clock.now_iso()
        if stage == "inventory":
            detail = inventory.Inventory(cfg, conn, run_id).run()
        elif stage == "extract":
            detail = extract.run(cfg, conn, run_id)
        elif stage == "classify":
            detail = classify.run(cfg, conn, run_id)
            detail["ai_suggestions_applied"] = classify.apply_ai_suggestions(conn, run_id)
        elif stage == "relate":
            applied = classify.apply_ai_suggestions(conn, run_id)  # suggestions from the AI loop, still unapproved
            detail = relate.run(cfg, conn, run_id)
            detail["ai_suggestions_applied"] = applied
        elif stage == "gaps":
            detail = gaps.run(cfg, conn, run_id)
        elif stage == "layout":
            detail = layout.plan(cfg, conn, run_id)
            master_state = layout.scan_master(cfg)
            conn.execute("INSERT OR REPLACE INTO stages (run_id, stage, status, detail) VALUES (?, 'master-snapshot', 'info', ?)",
                         (run_id, db.dumps({"digest": sha256_text(canonical_json(master_state)), "files": len(master_state)})))
        elif stage == "stage":
            candidate = candidate_dir(cfg, run_id)
            detail = layout.stage(cfg, conn, run_id, candidate)
            detail["notices"] = write_notices(conn, run_id, candidate)
        elif stage == "publish":
            detail = publish(cfg, conn, run_id)
        else:
            raise ValueError(f"unknown stage {stage}")
        _mark(conn, run_id, stage, "done", input_digest, {**detail, "_started": started})
        return {"stage": stage, "status": "done", **detail}
    except Exception as exc:
        _mark(conn, run_id, stage, "failed", "", {"error": str(exc)[:500]})
        conn.execute("UPDATE runs SET status='failed' WHERE run_id=?", (run_id,))
        conn.commit()
        raise
    finally:
        conn.close()


def write_notices(conn, run_id: str, candidate: Path) -> int:
    """Generated landing notices for evidence-backed missing items; excluded from future evidence."""
    count = 0
    for row in db.rows(conn, "SELECT finding_id, status, data FROM findings WHERE run_id=?", (run_id,)):
        data = json.loads(row["data"])
        if not data.get("notice"):
            continue
        target = candidate / data["notice"]
        if target.exists():
            continue
        depth = data["notice"].count("/")
        page = "../" * depth + "wiki/findings/" + link_target(row["finding_id"] + ".md")
        text = (
            "<!-- ehs-generated: true -->\n"
            f"# Needed: {data['title']}\n\n"
            f"This folder is the proposed home for a document the screening did not locate (finding `{row['finding_id']}`, status {row['status']}).\n\n"
            f"- Basis: {data['basis']}; authority: {data['authority']}\n- Applicability: {data['applicability']}\n"
            f"- Finding page: [{row['finding_id']}]({page})\n\n"
            "To resolve it, add the document to the Incoming folder and rerun. This notice is generated, is never treated as evidence, "
            "and disappears from the next candidate once the finding is resolved. It is not a compliance determination.\n"
        )
        write_text_atomic(target, text)
        count += 1
    return count


def publish(cfg: Config, conn, run_id: str) -> dict:
    candidate = candidate_dir(cfg, run_id)
    merge = conn.execute("SELECT detail FROM stages WHERE run_id=? AND stage='merge-log'", (run_id,)).fetchone()
    merge_events = json.loads(merge["detail"])["events"] if merge else []
    for generated in ("wiki", "dashboard", "navigator", "reports"):
        shutil.rmtree(candidate / generated, ignore_errors=True)
    for stale in ("manifest.json", "receipt.json", "CANDIDATE-DIGEST.txt"):
        (candidate / stale).unlink(missing_ok=True)
    model = load_model(conn, run_id, ("general",))
    changes = release.changes_since_accepted(cfg, candidate, merge_events, conn, run_id)
    wiki_result = wiki.build(model, candidate, cfg.site, cfg.master, changes)
    dashboard.build(model, candidate, {"checks": []}, cfg.site)  # links from the wiki to the dashboard must exist before the check
    quality = wiki.quality_check(candidate)
    restricted_models = {}
    boundaries = sorted({r["boundary"] for r in conn.execute("SELECT DISTINCT boundary FROM placements WHERE run_id=?", (run_id,))} - {"general"})
    for boundary in boundaries:
        restricted_models[boundary] = load_model(conn, run_id, (boundary,))
    reports.restricted_indexes(restricted_models, candidate)
    metrics = release.metrics(cfg, conn, run_id, quality, 0)
    dashboard.build(model, candidate, metrics, cfg.site)
    link_failures = _check_dashboard_links(candidate)
    metrics = release.metrics(cfg, conn, run_id, quality, link_failures)
    dashboard.build(model, candidate, metrics, cfg.site)
    qualifications = [f"check failed: {c['name']}" for c in metrics["checks"] if c["result"] == "fail"]
    if metrics["scan_completeness"]["status"] != "complete":
        qualifications.append("scan incomplete: " + json.dumps(metrics["scan_completeness"]))
    if model.unextracted:
        qualifications.append(f"{len(model.unextracted)} document(s) could not be read")
    blocking = [c for c in metrics["checks"] if c["result"] == "fail" and c["name"] in (
        "file occurrences accounted for", "staged copies hash-verified", "staged copies traceable to sources",
        "source modifications", "broken generated internal links")]
    status = "blocked" if blocking else ("partial" if qualifications else "candidate")
    started = conn.execute("SELECT started_at FROM runs WHERE run_id=?", (run_id,)).fetchone()["started_at"]
    stages = db.rows(conn, "SELECT stage, status, detail FROM stages WHERE run_id=? AND stage IN (%s) ORDER BY finished_at" % ",".join("?" for _ in STAGES), (run_id, *STAGES))
    usage = db.rows(conn, "SELECT provider, SUM(batches) AS batches, SUM(items) AS items FROM usage WHERE run_id=? GROUP BY provider", (run_id,))
    inv = next((json.loads(s["detail"]) for s in stages if s["stage"] == "inventory"), {})
    receipt = {
        "run_id": run_id, "mode": cfg.mode, "started_at": started, "finished_at": clock.now_iso(), "status": status,
        "engine_version": ENGINE_VERSION, "config_digest": config_digest(cfg), "transfer": inv.get("transfer", {"status": "unknown"}),
        "stages": [{"stage": s["stage"], "status": s["status"], "detail": s["detail"][:300]} for s in stages],
        "ai": {"enabled": cfg.hosted_ai, "provider": cfg.ai_provider, "usage": usage, "max_items": cfg.ai_max_items},
        "pending": release.pending_work(conn, run_id), "exceptions": release.exception_summary(conn, run_id),
        **_visible_exceptions(cfg, conn, run_id, model),
        "metrics": metrics, "qualifications": qualifications,
        "resume": (f"Interrupted? Rerun the same Archon run with `archon workflow resume <archon-run-id>`, or set run.mode = \"resume\" and "
                   f"run.resume_run_id = \"{run_id}\" in the site config and launch again. Completed stages are skipped; extraction reuses its cache."),
    }
    decisions_report = {
        "attached": sum(1 for f in model.findings if f.get("decision")),
        "reconsider": sum(1 for f in model.findings if (f.get("decision") or {}).get("state") == "reconsider"),
        "orphaned": metrics["orphaned_decisions"],
    }
    reports.build(model, candidate, receipt, metrics, quality, changes, decisions_report)
    receipt_public = {k: v for k, v in receipt.items() if k != "exceptions_detail"}
    write_json(candidate / "receipt.json", receipt_public)
    write_text_atomic(candidate / "README.md", _candidate_readme(cfg, run_id, status))
    digest = release.write_manifest(candidate)
    write_text_atomic(cfg.staging / f"{run_id}.digest.txt", digest + "\n")
    conn.execute("UPDATE runs SET status=?, finished_at=?, candidate_digest=? WHERE run_id=?", (status, clock.now_iso(), digest, run_id))
    conn.commit()
    return {"status": status, "digest": digest, "pages": wiki_result["pages"], "checks": {c["name"]: c["result"] for c in metrics["checks"]},
            "candidate": str(candidate), "findings": len(model.findings), "questions": len(model.questions)}


def _visible_exceptions(cfg: Config, conn, run_id: str, model) -> dict:
    """Exception rows for the general reports. Rows about withheld content keep only a count."""
    from .config import boundary_for

    visible_subjects = {o["occ_id"] for o in model.occurrences} | set(model.by_sha)
    hidden_subjects = {r["occ_id"] for r in conn.execute("SELECT occ_id FROM occurrences WHERE run_id=?", (run_id,))}
    hidden_subjects |= {r["sha256"] for r in conn.execute("SELECT DISTINCT sha256 FROM occurrences WHERE run_id=? AND sha256 IS NOT NULL", (run_id,))}
    hidden_subjects -= visible_subjects
    shown, withheld = [], 0
    def path_boundary(subject: str) -> str:
        from .inventory import clean_relpath

        _, root_name, rel = subject.split(":", 2)
        if rel == "":
            return "general"  # a summary row about the root itself, carrying no path
        clean = clean_relpath(rel)
        if clean is None or clean != rel:
            return "unknown"  # fail closed: an unparsed path is never shown
        try:
            return boundary_for(cfg, cfg.root(root_name), clean)
        except KeyError:
            return "unknown"

    for row in db.rows(conn, "SELECT stage, subject, code, message FROM exceptions WHERE run_id=? ORDER BY stage, code", (run_id,)):
        subject = row["subject"]
        if subject is None:
            # Unknown scope: keep the code, never a message that might name a restricted path.
            shown.append({**row, "message": "(detail withheld: exception has no subject to check access against)"})
        elif subject.startswith("path:"):
            if path_boundary(subject) in model.grants:
                shown.append(row)
            else:
                withheld += 1
        elif subject in hidden_subjects:
            withheld += 1
        else:
            shown.append(row)
    if withheld:
        shown.append({"stage": "all", "subject": None, "code": "withheld_restricted", "message": f"{withheld} exception(s) about access-restricted content withheld"})
    enum_shown = []
    for row in db.rows(conn, "SELECT root, relpath, error FROM enum_errors WHERE run_id=?", (run_id,)):
        try:
            boundary = boundary_for(cfg, cfg.root(row["root"]), row["relpath"])
        except KeyError:
            boundary = "general"
        if boundary in model.grants:
            enum_shown.append(row)
        else:
            enum_shown.append({"root": row["root"], "relpath": "(restricted location)", "error": row["error"].split(":", 1)[0]})
    return {"enumeration_errors": enum_shown, "exceptions_detail": shown}


def _check_dashboard_links(candidate: Path) -> int:
    """Every staged-copy and wiki link written into dashboard data must resolve."""
    import re
    from urllib.parse import unquote

    failures = 0
    for script in (candidate / "dashboard" / "data").glob("program-*.js"):
        text = script.read_text(encoding="utf-8")
        payload = json.loads(text.split(" = ", 2)[-1].rstrip().rstrip(";"))
        for row in payload["docs"] + payload["neighbours"]:
            for href in (row["href"], row["wiki"]):
                if href and not (candidate / "dashboard" / unquote(href)).resolve().exists():
                    failures += 1
        for f in payload["findings"]:
            if not (candidate / "dashboard" / unquote(f["wiki"])).resolve().exists():
                failures += 1
    return failures


def _candidate_readme(cfg: Config, run_id: str, status: str) -> str:
    return (
        f"# Staged EHS candidate {run_id}\n\nStatus: **{status}**. This is a proposal. Nothing here is approved, and findings concern "
        "documentation coverage only.\n\n- Obsidian: open this folder as a vault and start at `wiki/Start Here.md`.\n"
        "- Dashboard: open `dashboard/index.html` in a browser (works offline from disk).\n- Reports: `reports/`.\n"
        "- Staged documents: `release/` (Programs, Governance, Records, Archives, Unclassified; restricted items under Restricted/).\n"
        "- Accept or reject with the separate owner action described in the run receipt; the candidate digest is in "
        f"`../{run_id}.digest.txt`.\n"
    )


def run_all(config_path: str, run_id: str | None = None, until: str | None = None) -> dict:
    """Offline end-to-end run (used by tests, the demo and the benchmark)."""
    pre = preflight(config_path, run_id)
    if not pre["ok"]:
        raise ConfigError(pre["errors"])
    results = {"run_id": pre["run_id"], "stages": {}}
    for stage in STAGES:
        results["stages"][stage] = run_stage(config_path, pre["run_id"], stage)
        if stage == until:
            break
    return results
