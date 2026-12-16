"""Read-only, access-scoped query functions shared by the CLI and the MCP adapter.

No function here takes a file path, runs SQL from the caller, or writes state.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter

from .classify import subject_label, taxonomy
from .config import Config
from .model import Model, load as load_model


class QueryError(Exception):
    pass


def latest_run(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT run_id FROM runs WHERE status IN ('candidate','partial','accepted','blocked') ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise QueryError("no finished run yet")
    return row["run_id"]


def open_model(cfg: Config, conn: sqlite3.Connection, run_id: str | None, grants: tuple[str, ...] | None = None) -> Model:
    if run_id is not None and not re.fullmatch(r"run-\d{8}T\d{6}Z-[0-9a-f]{6}", run_id):
        raise QueryError("malformed run id")
    allowed = tuple(cfg.query_grants)
    if grants:
        widened = [g for g in grants if g not in allowed]
        if widened:
            raise QueryError(f"grant(s) {widened} are not permitted by the site config query.grants")
        allowed = tuple(grants)
    return load_model(conn, run_id or latest_run(conn), allowed)


def _subject_key(value: str) -> str | None:
    tax = taxonomy()
    lowered = value.strip().lower()
    for group in ("programs", "functions"):
        for key, spec in tax[group].items():
            if lowered in (key, spec["label"].lower()):
                return key
    if lowered in ("unclassified", "none"):
        return None
    raise QueryError(f"unknown program or function {value!r}")


def search(conn: sqlite3.Connection, model: Model, text: str, limit: int = 20) -> list[dict]:
    words = re.findall(r"[A-Za-z0-9]{2,}", text)[:12]
    if not words:
        raise QueryError("search needs at least one word")
    limit = max(1, min(int(limit), 100))
    query = " ".join(f'"{w}"' for w in words)
    rows = conn.execute(
        "SELECT s.sha256, s.anchor, snippet(segments_fts, 0, '[', ']', ' … ', 16) AS snip FROM segments_fts "
        "JOIN segments s ON s.seg_id = segments_fts.rowid WHERE segments_fts MATCH ? ORDER BY rank LIMIT 400",
        (query,),
    ).fetchall()
    out = []
    for row in rows:
        doc_id = model.by_sha.get(row["sha256"])
        if doc_id is None:
            continue  # not visible under these grants: no title, snippet or count leaks
        doc = model.docs[doc_id]
        out.append({"doc_id": doc_id, "title": doc["title"], "subject": doc["subject_label"], "type": doc["doc_type"],
                    "anchor": row["anchor"], "snippet": row["snip"]})
        if len(out) >= limit:
            break
    return out


def families(model: Model) -> list[dict]:
    return [{"family": fam, "members": [{"doc_id": d, "title": model.docs[d]["title"], "revision": model.docs[d]["revision"],
                                         "signed": model.docs[d]["signed"], "lifecycle": model.docs[d]["lifecycle"]} for d in members]}
            for fam, members in sorted(model.families.items())]


def evidence(conn: sqlite3.Connection, model: Model, doc_id: str) -> dict:
    if not re.fullmatch(r"doc-[0-9a-f]{12}", doc_id or ""):
        raise QueryError("doc_id looks like doc-0123456789ab")
    doc = model.docs.get(doc_id)
    if doc is None:
        raise QueryError(f"{doc_id} is not visible or does not exist")
    segments = conn.execute("SELECT anchor, substr(text, 1, 400) AS text FROM segments WHERE sha256=? ORDER BY ordinal LIMIT 20", (doc["sha256"],)).fetchall()
    return {
        "doc_id": doc_id, "title": doc["title"], "subject": doc["subject_label"], "type": doc["doc_type"], "authority": doc["authority"],
        "lifecycle": doc["lifecycle"], "revision": doc["revision"], "signed": doc["signed"], "content_date": doc["content_date"],
        "confidence": doc["confidence"], "classification_evidence": doc["evidence"], "extraction": doc["extraction"],
        "staged": [p["dest"] for p in doc["placements"]],
        "occurrences": [{"root": o["root"], "path": o["relpath"], "member": o["member_path"], "roles": o["roles"], "reason": o["reason"]} for o in doc["occurrences"]],
        "relationships": [{"kind": r["kind"], "other": r["b_doc"] if r["a_doc"] == doc_id else r["a_doc"], "evidence": r["evidence"]}
                          for r in model.relations if doc_id in (r["a_doc"], r["b_doc"])][:50],
        "excerpts": [{"anchor": s["anchor"], "text": s["text"]} for s in segments],
    }


def program_overview(model: Model, program: str) -> dict:
    key = _subject_key(program)
    docs = [d for d in model.docs.values() if d["subject"] == key]
    findings = [f for f in model.findings if f["program"] == key]
    return {
        "program": subject_label(key), "documents": len(docs),
        "corporate_direction": [{"doc_id": d["doc_id"], "title": d["title"]} for d in docs if d["authority"] == "corporate"],
        "site_implementation_candidates": [{"doc_id": d["doc_id"], "title": d["title"], "type": d["doc_type"]} for d in docs if d["authority"] != "corporate" and d["doc_type"] in ("procedure", "plan", "standard", "policy")],
        "blank_forms": [{"doc_id": d["doc_id"], "title": d["title"]} for d in docs if d["doc_type"] == "form"],
        "records": [{"doc_id": d["doc_id"], "title": d["title"], "date": d["content_date"]} for d in docs if d["doc_type"] in ("record", "correspondence")],
        "personal_working": [{"doc_id": d["doc_id"], "title": d["title"]} for d in docs if "my_documents" in d["roles"]],
        "findings": dict(Counter(f["status"] for f in findings)),
        "open_questions": [q["text"] for q in model.questions][:10],
    }


def requirements(model: Model, program: str | None = None) -> list[dict]:
    key = _subject_key(program) if program else "__all__"
    return [{"finding_id": f["finding_id"], "program": f["program_label"], "component": f["title"], "kind": f["kind"], "basis": f["basis"],
             "authority": f["authority"], "applicability": f["applicability"], "source": f.get("source")}
            for f in model.findings if key == "__all__" or f["program"] == key]


def gaps(model: Model, status: str | None = None, program: str | None = None) -> list[dict]:
    statuses = ("located", "partial_topic_coverage", "corporate_only", "possible_match", "not_located", "search_incomplete", "applicability_unresolved")
    if status is not None and status not in statuses:
        raise QueryError(f"status must be one of {statuses}")
    key = _subject_key(program) if program else "__all__"
    out = []
    for f in model.findings:
        if (status and f["status"] != status) or (key != "__all__" and f["program"] != key):
            continue
        best = f["candidates"][0] if f["candidates"] else None
        out.append({"finding_id": f["finding_id"], "program": f["program_label"], "status": f["status"], "component": f["title"], "kind": f["kind"],
                    "basis": f["basis"], "source": f.get("source"), "applicability": f["applicability"], "observations": f["observations"],
                    "best_candidate": {"doc_id": best["doc_id"], "title": best["title"], "evidence": best["evidence"][:2]} if best else None,
                    "proposed_destination": f["destination"], "decision": f.get("decision")})
    return out


def decisions_view(model: Model) -> list[dict]:
    return [{"finding_id": f["finding_id"], "component": f["title"], **f["decision"]} for f in model.findings if f.get("decision")]


def report_markdown(conn: sqlite3.Connection, model: Model, kind: str, program: str | None = None, changes: list[dict] | None = None) -> str:
    """Cited Markdown: every line names the document id and anchor it rests on."""
    lines = ["<!-- ehs-generated: true -->", f"# EHS report: {kind}", "", f"Run `{model.run_id}`. Findings concern documentation coverage and are not compliance determinations.", ""]
    if kind == "program":
        if not program:
            raise QueryError("--program is required")
        ov = program_overview(model, program)
        lines += [f"## {ov['program']}", "", f"- Documents: {ov['documents']}", f"- Findings: {ov['findings']}", "", "### Corporate direction", ""]
        lines += [f"- {d['title']} [{d['doc_id']}]" for d in ov["corporate_direction"]] or ["- None located."]
        lines += ["", "### Site implementation candidates", ""] + ([f"- {d['title']} ({d['type']}) [{d['doc_id']}]" for d in ov["site_implementation_candidates"]] or ["- None located."])
        lines += ["", "### Blank forms", ""] + ([f"- {d['title']} [{d['doc_id']}]" for d in ov["blank_forms"]] or ["- None located."])
        lines += ["", "### Records", ""] + ([f"- {d['title']} ({d['date'] or 'undated'}) [{d['doc_id']}]" for d in ov["records"]] or ["- None located."])
        rows = gaps(model, program=program)
    elif kind == "open-gaps":
        rows = [g for g in gaps(model) if g["status"] != "located"]
    elif kind == "changes":
        lines += ["## Changes since the last accepted release", ""] + [f"- {c['event']}: {c.get('path') or c.get('sha256', '')}" for c in (changes or [])]
        return "\n".join(lines) + "\n"
    else:
        raise QueryError("report kind must be program, open-gaps or changes")
    lines += ["", "## Findings", ""]
    for g in rows:
        cite = ""
        if g["source"] and g["source"].get("doc_id"):
            cite = f" Source: [{g['source']['doc_id']} @ {g['source'].get('anchor') or 'reference'}]"
        best = g["best_candidate"]
        cand = f" Strongest candidate: {best['title']} [{best['doc_id']}" + (f" @ {best['evidence'][0]['anchor']}" if best and best["evidence"] else "") + "]." if best else " No candidate located."
        lines.append(f"- **{g['status']}** — {g['component']} ({g['program']}; {g['basis']}; {g['applicability']}).{cite}{cand} Landing folder: `{g['proposed_destination']}`. [{g['finding_id']}]")
    return "\n".join(lines) + "\n"
