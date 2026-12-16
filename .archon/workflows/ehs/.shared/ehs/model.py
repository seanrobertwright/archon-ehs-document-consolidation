"""One read model of a run, filtered by access grants, shared by every view.

The wiki, dashboard, reports, query CLI and MCP adapter all read through here
so an access restriction applied once holds in results, counts, snippets and exports.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field

from . import db
from .classify import subject_label
from .relate import assign_families


@dataclass
class Model:
    run_id: str
    grants: tuple[str, ...]
    docs: dict[str, dict] = field(default_factory=dict)  # doc_id -> doc
    by_sha: dict[str, str] = field(default_factory=dict)  # sha -> doc_id
    occurrences: list[dict] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    questions: list[dict] = field(default_factory=list)
    families: dict[str, list[str]] = field(default_factory=dict)  # fam -> doc_ids
    relations: list[dict] = field(default_factory=list)
    dependencies: list[dict] = field(default_factory=list)
    research: list[dict] = field(default_factory=list)
    withheld_docs: int = 0
    withheld_occurrences: int = 0
    unextracted: list[dict] = field(default_factory=list)

    def visible(self, boundary: str) -> bool:
        return boundary in self.grants

    def subjects(self) -> list[str]:
        keys = {d["subject"] for d in self.docs.values() if d["subject"]}
        keys |= {f["program"] for f in self.findings if f["program"]}
        return sorted(keys, key=subject_label)


def load(conn: sqlite3.Connection, run_id: str, grants: tuple[str, ...] = ("general",)) -> Model:
    model = Model(run_id=run_id, grants=tuple(grants))
    placements = defaultdict(list)
    for p in db.rows(conn, "SELECT * FROM placements WHERE run_id=?", (run_id,)):
        placements[p["sha256"]].append(p)
    occ_map = {r["occ_id"]: r for r in db.rows(conn, "SELECT * FROM occ_map WHERE run_id=?", (run_id,))}
    occs_by_sha = defaultdict(list)
    sensitivity = {r["sha256"]: r["sensitivity"] for r in db.rows(conn, "SELECT sha256, sensitivity FROM docs WHERE run_id=?", (run_id,))}
    for occ in db.rows(conn, "SELECT * FROM occurrences WHERE run_id=? ORDER BY root, relpath, member_path", (run_id,)):
        occ["roles"] = json.loads(occ["roles"])
        mapped = occ_map.get(occ["occ_id"])
        occ["dest"] = mapped["dest"] if mapped else None
        occ["reason"] = mapped["reason"] if mapped else "unmapped"
        boundary = occ["access"]
        if sensitivity.get(occ["sha256"] or "") == "sensitive_uncertain":
            boundary = "restricted-pending"
        occ["boundary"] = boundary
        if not model.visible(boundary):
            model.withheld_occurrences += 1
            continue
        model.occurrences.append(occ)
        if occ["sha256"]:
            occs_by_sha[occ["sha256"]].append(occ)
    extracts = {}
    for row in db.rows(conn, "SELECT e.sha256, e.status, e.coverage, e.detail FROM extracts e JOIN (SELECT DISTINCT sha256 FROM occurrences WHERE run_id=?) o ON o.sha256 = e.sha256", (run_id,)):
        extracts[row["sha256"]] = row
    for doc in db.rows(conn, "SELECT * FROM docs WHERE run_id=? ORDER BY doc_id", (run_id,)):
        boundary = "restricted-pending" if doc["sensitivity"] == "sensitive_uncertain" else None
        occs = occs_by_sha.get(doc["sha256"], [])
        boundaries = {boundary} if boundary else {o["access"] for o in occs}
        if not occs or not any(model.visible(b) for b in boundaries):
            model.withheld_docs += 1
            continue
        doc["evidence"] = json.loads(doc["evidence"] or "[]")
        doc["subject"] = doc["program"] or doc["function"]
        doc["subject_label"] = subject_label(doc["subject"])
        doc["occurrences"] = occs
        doc["placements"] = [p for p in placements.get(doc["sha256"], []) if model.visible(p["boundary"])]
        doc["roles"] = sorted({r.split("@")[0] for o in occs for r in o["roles"]})
        extract = extracts.get(doc["sha256"])
        doc["extraction"] = extract["status"] if extract else "none"
        doc["kind"] = occs[0]["detected_type"]
        doc["names"] = sorted({o["name"] for o in occs})
        doc["family"] = None
        model.docs[doc["doc_id"]] = doc
        model.by_sha[doc["sha256"]] = doc["doc_id"]
    for sha, row in extracts.items():
        if row["status"] in ("failed", "unsupported") and sha in model.by_sha:
            model.unextracted.append({"doc_id": model.by_sha[sha], "status": row["status"], "detail": json.loads(row["detail"] or "{}")})
    for fam, members in assign_families(conn, run_id).items():
        ids = [model.by_sha[m] for m in members if m in model.by_sha]
        if len(ids) > 1:
            model.families[fam] = ids
            for doc_id in ids:
                model.docs[doc_id]["family"] = fam
    for rel in db.rows(conn, "SELECT * FROM relations WHERE run_id=?", (run_id,)):
        if rel["a"] in model.by_sha and rel["b"] in model.by_sha:
            rel["a_doc"], rel["b_doc"] = model.by_sha[rel["a"]], model.by_sha[rel["b"]]
            model.relations.append(rel)
    for dep in db.rows(conn, "SELECT * FROM dependencies WHERE run_id=?", (run_id,)):
        if dep["sha256"] in model.by_sha:
            dep["doc_id"] = model.by_sha[dep["sha256"]]
            dep["resolved_doc"] = model.by_sha.get(dep["resolved_sha"] or "")
            model.dependencies.append(dep)
    for row in db.rows(conn, "SELECT * FROM findings WHERE run_id=? ORDER BY program, finding_id", (run_id,)):
        data = json.loads(row["data"])
        source = data.get("source") or {}
        if source.get("sha256") and source["sha256"] not in model.by_sha:
            continue  # defense in depth: a finding drawn from a withheld document is withheld too
        data["candidates"] = [c for c in data["candidates"] if c["sha256"] in model.by_sha]
        model.findings.append({"finding_id": row["finding_id"], "status": row["status"], "program": row["program"],
                               "program_label": subject_label(row["program"]), **data})
    model.questions = db.rows(conn, "SELECT * FROM questions WHERE run_id=? ORDER BY impact DESC, qid", (run_id,))
    model.research = db.rows(conn, "SELECT * FROM research WHERE run_id=? ORDER BY rid", (run_id,))
    return model
