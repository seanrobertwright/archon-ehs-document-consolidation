"""Expected components, preliminary content screening and the gap register.

Findings describe documentation coverage only. They are not compliance
verdicts, and an AI never approves one.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from . import db, decisions
from .classify import DATA, subject_label, taxonomy
from .config import Config
from .extract import quote_belongs
from .layout import GENERATED_PREFIX, RELEASE_DIR, safe_component
from .util import log, sha256_text, stable_id

STATUSES = (
    "located",
    "partial_topic_coverage",
    "corporate_only",
    "possible_match",
    "not_located",
    "search_incomplete",
    "applicability_unresolved",
)
LANDING_STATUSES = ("not_located", "corporate_only")
KIND_WORDS = {
    "procedure": "procedure", "program": "procedure", "plan": "plan", "form": "form", "checklist": "form",
    "permit": "form", "log": "record", "record": "record", "records": "record", "inspection": "record",
    "training": "record", "evaluation": "record",
}
KIND_MATCH = {
    "procedure": {"procedure", "standard", "plan", "policy"},
    "plan": {"plan", "procedure"},
    "form": {"form"},
    "record": {"record", "correspondence"},
}
SHALL = re.compile(r"[^.\n]*\b(shall|must|is required to|are required to)\b[^.\n]*", re.I)
RECOMMEND = re.compile(r"(?:recommendation|recommend(?:ed|s)?)\s*[:\-]?\s*([^.\n]{10,200})", re.I)


@lru_cache(maxsize=1)
def catalog() -> list[dict]:
    return json.loads((DATA / "expected.json").read_text(encoding="utf-8"))["components"]


def program_fact(program: str) -> str | None:
    for comp in catalog():
        if comp["program"] == program:
            return comp["applies_if"]
    return None


def _subject_terms(subject: str) -> list[str]:
    tax = taxonomy()
    for group in ("programs", "functions"):
        if subject in tax[group]:
            return tax[group][subject]["terms"]
    return []


def _sentence_components(conn, run_id: str, docs: dict, role: str, basis: str) -> list[dict]:
    out = []
    for sha, doc in sorted(docs.items()):
        if doc["sensitivity"] != "normal":
            continue  # restricted or sensitive text never becomes a finding title, quote or landing notice
        roles = doc["_roles"]
        if role == "corporate" and doc["authority"] != "corporate":
            continue
        if role != "corporate" and role not in roles:
            continue
        for seg in db.rows(conn, "SELECT anchor, text FROM segments WHERE sha256=? ORDER BY ordinal", (sha,)):
            pattern = RECOMMEND if basis == "assessment recommendation" else SHALL
            for match in pattern.finditer(seg["text"]):
                sentence = (match.group(1) if basis == "assessment recommendation" else match.group(0)).strip()
                lowered = sentence.lower()
                kind = next((KIND_WORDS[w] for w in re.findall(r"[a-z]+", lowered) if w in KIND_WORDS), None)
                subject = None
                for key, spec in {**taxonomy()["programs"], **taxonomy()["functions"]}.items():
                    if any(re.search(r"\b" + re.escape(t) + r"\b", lowered) for t in spec["terms"]):
                        subject = key
                        break
                if not kind or not subject:
                    continue
                if role == "corporate" and not re.search(r"\b(site|sites|facility|facilities|location)\b", lowered):
                    continue
                terms = [t for t in _subject_terms(subject) if t in lowered][:3] or _subject_terms(subject)[:2]
                out.append({
                    "comp_id": stable_id("comp", sha, seg["anchor"], sha256_text(sentence)[:12]),
                    "program": subject,
                    "kind": kind,
                    "title": sentence[:160],
                    "terms": terms,
                    "basis": basis,
                    "authority": doc["title"],
                    "source": {"doc_id": doc["doc_id"], "sha256": sha, "anchor": seg["anchor"], "quote": sentence[:200]},
                })
    return out


def _search(conn, terms: list[str], exclude: set[str]) -> dict[str, list[dict]]:
    """Segments containing any term, grouped by content hash, with anchored excerpts."""
    hits: dict[str, list[dict]] = defaultdict(list)
    for term in terms:
        phrase = '"' + term.replace('"', " ") + '"'
        try:
            rows = conn.execute(
                "SELECT s.sha256, s.anchor, s.text FROM segments_fts JOIN segments s ON s.seg_id = segments_fts.rowid "
                "WHERE segments_fts MATCH ? LIMIT 500",
                (phrase,),
            ).fetchall()
        except sqlite3.OperationalError:
            continue
        for row in rows:
            if row["sha256"] in exclude or "ehs-generated: true" in row["text"]:
                continue
            index = row["text"].lower().find(term.lower())
            start = max(index - 60, 0) if index >= 0 else 0
            excerpt = row["text"][start : start + 200].replace("\n", " ")
            hits[row["sha256"]].append({"anchor": row["anchor"], "term": term, "excerpt": excerpt})
    return hits


def destination_for(comp: dict) -> str:
    label = safe_component(subject_label(comp["program"]), keep_ext=False)
    group = "Programs" if comp["program"] in taxonomy()["programs"] else "Governance"
    if comp["kind"] == "record":
        return f"{RELEASE_DIR}/Records/{label}/Undated"
    folder = {"form": "Templates", "procedure": "Site", "plan": "Site"}.get(comp["kind"], "Site")
    return f"{RELEASE_DIR}/{group}/{label}/{folder}"


def run(cfg: Config, conn: sqlite3.Connection, run_id: str) -> dict:
    for table in ("components", "findings", "questions", "research"):
        conn.execute(f"DELETE FROM {table} WHERE run_id=?", (run_id,))
    docs = {d["sha256"]: d for d in db.rows(conn, "SELECT * FROM docs WHERE run_id=?", (run_id,))}
    roles_by_sha: dict[str, set[str]] = defaultdict(set)
    names_by_sha: dict[str, list[str]] = defaultdict(list)
    for occ in db.rows(conn, "SELECT sha256, roles, name FROM occurrences WHERE run_id=? AND status='ok'", (run_id,)):
        for role in json.loads(occ["roles"]):
            roles_by_sha[occ["sha256"]].add(role.split("@")[0])
        names_by_sha[occ["sha256"]].append(occ["name"])
    for sha, doc in docs.items():
        doc["_roles"] = roles_by_sha[sha]
    generated = {sha for sha, names in names_by_sha.items() if any(n.startswith(GENERATED_PREFIX) for n in names)}
    restricted = {sha for sha, d in docs.items() if d["sensitivity"] != "normal"}
    unread = db.rows(
        conn,
        "SELECT o.sha256, o.name FROM occurrences o JOIN extracts e ON e.sha256 = o.sha256 "
        "WHERE o.run_id=? AND e.status IN ('failed','unsupported') AND o.detected_type != 'zip'",
        (run_id,),
    )
    unread_errors = db.rows(conn, "SELECT name FROM occurrences WHERE run_id=? AND status='error'", (run_id,))
    enum_errors = conn.execute("SELECT COUNT(*) FROM enum_errors WHERE run_id=?", (run_id,)).fetchone()[0]

    components: list[dict] = []
    for comp in catalog():
        components.append({
            "comp_id": comp["id"], "program": comp["program"], "kind": comp["kind"], "title": comp["title"],
            "terms": comp["terms"], "basis": "suggested practice", "authority": "bundled suggested-practice catalog",
            "source": None, "applies_if": comp["applies_if"],
        })
    components += _sentence_components(conn, run_id, docs, "requirements", "explicit requirement")
    components += _sentence_components(conn, run_id, docs, "corporate", "internal reference")
    components += _sentence_components(conn, run_id, docs, "assessments", "assessment recommendation")
    referencing: dict[str, list[str]] = defaultdict(list)
    for dep in db.rows(conn, "SELECT * FROM dependencies WHERE run_id=? AND kind='form_reference' AND status='unlocated' ORDER BY sha256", (run_id,)):
        if dep["sha256"] in docs and docs[dep["sha256"]]["sensitivity"] == "normal":
            referencing[dep["target"]].append(dep["sha256"])
    for target, shas in sorted(referencing.items()):
        doc = docs[shas[0]]
        subject = doc["program"] or doc["function"]
        if not subject:
            continue
        others = f" and {len(shas) - 1} related version(s)" if len(shas) > 1 else ""
        components.append({
            "comp_id": stable_id("comp", "form-ref", target), "program": subject, "kind": "form",
            "title": f"{target} referenced by {doc['title']}{others}", "terms": [target],
            "basis": "internal reference", "authority": doc["title"],
            "source": {"doc_id": doc["doc_id"], "sha256": shas[0], "anchor": None, "quote": target},
            "referenced_form": True, "referencing": shas,
        })

    counts: dict[str, int] = defaultdict(int)
    fact_questions: dict[str, list[str]] = defaultdict(list)
    prior = decisions.load_all(cfg)
    for comp in components:
        fact = comp.get("applies_if") or (program_fact(comp["program"]) if comp["basis"] == "explicit requirement" else None)
        if comp["basis"] in ("internal reference", "assessment recommendation"):
            applicability, fact_value = "stated by internal source", None
        elif fact is None:
            applicability, fact_value = "unresolved: no site fact mapped", "unknown"
        else:
            fact_value = cfg.facts.get(fact, "unknown")
            applicability = {"yes": f"applies: site fact {fact}=yes", "no": f"does not apply: site fact {fact}=no",
                             "unknown": f"unresolved: site fact {fact} unknown"}[fact_value]
        if fact_value == "no":
            counts["not_applicable"] += 1
            continue
        exclude = generated | ({comp["source"]["sha256"]} if comp["source"] else set()) | set(comp.get("referencing", []))
        hits = _search(conn, comp["terms"], exclude)
        restricted_hit = any(sha in restricted for sha in hits)
        candidates = []
        for sha, segs in hits.items():
            if sha in restricted or sha not in docs:
                continue
            doc = docs[sha]
            subject = doc["program"] or doc["function"]
            distinct_terms = {s["term"] for s in segs}
            same_subject = subject == comp["program"]
            kind_ok = doc["doc_type"] in KIND_MATCH.get(comp["kind"], {comp["kind"]})
            strength = len(distinct_terms) + (2 if same_subject else 0) + (2 if kind_ok else 0)
            evidence = []
            for seg in segs[:3]:
                quote = seg["excerpt"][:120]
                evidence.append({"anchor": seg["anchor"], "excerpt": quote, "verified": quote_belongs(conn, sha, seg["anchor"], quote)})
            candidates.append({
                "doc_id": doc["doc_id"], "sha256": sha, "title": doc["title"], "doc_type": doc["doc_type"],
                "authority": doc["authority"], "subject": subject, "same_subject": same_subject, "kind_ok": kind_ok,
                "strength": strength, "terms": sorted(distinct_terms), "evidence": evidence,
                "personal": "my_documents" in doc["_roles"] and not (doc["_roles"] - {"my_documents"}),
                "lifecycle": doc["lifecycle"],
            })
        if comp.get("referenced_form"):
            candidates = [c for c in candidates if c["doc_type"] in ("form", "record") and comp["terms"][0].lower() in (c["title"] or "").lower()]
        candidates.sort(key=lambda c: (-c["strength"], c["doc_id"]))
        site = [c for c in candidates if c["authority"] != "corporate"]
        observations: list[str] = []
        if any(c["same_subject"] and c["kind_ok"] and len(c["terms"]) >= 1 and c["strength"] >= 5 for c in site):
            status = "located"
        elif any(not c["same_subject"] and len(c["terms"]) >= 1 and c["doc_type"] in ("procedure", "plan", "standard") for c in site) and comp["kind"] in ("procedure", "plan"):
            status = "partial_topic_coverage"
            observations.append("topic addressed inside a document with another primary subject; an embedded section may satisfy it")
        elif (candidates and not site) or (not site and comp["source"] and comp["source"]["sha256"] in docs
                                            and docs[comp["source"]["sha256"]]["authority"] == "corporate"):
            status = "corporate_only"
            observations.append("only corporate direction covers this; no site implementation located")
        elif site:
            status = "possible_match"
            if comp["kind"] == "form" and any(c["doc_type"] == "record" for c in site):
                observations.append("completed records found but no blank form; a missing record is not a missing form and vice versa")
            if comp["kind"] == "record" and any(c["doc_type"] == "form" for c in site) and not any(c["doc_type"] in ("record", "correspondence") for c in site):
                observations.append("a blank form exists but no completed records were located")
        else:
            status = "not_located"
        if status in ("possible_match", "not_located") and fact_value == "unknown":
            status = "applicability_unresolved"
            fact_questions[fact or comp["program"]].append(comp["comp_id"])
        related_unread = [u for u in unread + unread_errors if any(t.lower() in (u["name"] or "").lower() for t in comp["terms"])]
        if status in ("not_located", "corporate_only") and (related_unread or restricted_hit):
            status = "search_incomplete"
            if related_unread:
                observations.append(f"{len(related_unread)} related item(s) could not be read")
            if restricted_hit:
                observations.append("matching content exists in a restricted collection; review it with access")
        if candidates and candidates[0]["personal"]:
            observations.append("strongest candidate is a personal working copy; working origin establishes neither authorship nor approval")
        coverage = {
            "terms": comp["terms"], "documents_searched": len(docs) - len(restricted) - len(generated),
            "restricted_excluded": len(restricted), "unreadable_items": len(unread) + len(unread_errors),
            "enumeration_errors": enum_errors,
        }
        finding_id = stable_id("gap", comp["comp_id"], length=12)
        destination = destination_for(comp)
        fingerprint = sha256_text(json.dumps([status, [c["sha256"] for c in candidates[:5]], fact_value], sort_keys=True))
        data = {
            **{k: comp[k] for k in ("comp_id", "program", "kind", "title", "basis", "authority", "source")},
            "applicability": applicability, "search_coverage": coverage, "candidates": candidates[:5],
            "observations": observations, "uncertainty": _uncertainty(status, fact_value), "destination": destination,
            "landing": status in LANDING_STATUSES, "fingerprint": fingerprint,
            "revision_uncertainty": "approval and revision status are not established by this screening",
            "notice": f"{destination}/{GENERATED_PREFIX}-{finding_id}.md" if status in LANDING_STATUSES else None,
        }
        decision = decisions.match(prior, finding_id, fingerprint)
        if decision:
            data["decision"] = decision
            counts["decisions_" + decision["state"]] += 1
        conn.execute("INSERT INTO components (run_id, comp_id, data) VALUES (?, ?, ?)", (run_id, comp["comp_id"], db.dumps(comp)))
        conn.execute(
            "INSERT INTO findings (run_id, finding_id, comp_id, status, program, data) VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, finding_id, comp["comp_id"], status, comp["program"], db.dumps(data)),
        )
        counts[status] += 1
        if status == "possible_match" and cfg.hosted_ai:
            conn.execute(
                "INSERT OR IGNORE INTO ai_queue (run_id, item_id, kind, status, input_digest) VALUES (?, ?, 'gap_review', 'pending', ?)",
                (run_id, f"gap:{finding_id}", fingerprint),
            )
        if status in ("not_located", "applicability_unresolved") and comp["basis"] in ("suggested practice", "explicit requirement"):
            jurisdictions = ", ".join(cfg.site.get("jurisdictions", [])) or "configured jurisdiction"
            query = f"{subject_label(comp['program'])} {comp['kind']} requirements {jurisdictions}"
            rid = stable_id("res", comp["program"], comp["kind"], length=10)
            conn.execute(
                "INSERT OR IGNORE INTO research (run_id, rid, topic, query, status, data) VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, rid, comp["program"], query, "pending" if cfg.public_research else "not_performed", None),
            )
    for fact, comp_ids in sorted(fact_questions.items()):
        conn.execute(
            "INSERT INTO questions (run_id, qid, kind, text, ref, impact) VALUES (?, ?, 'applicability', ?, ?, ?)",
            (run_id, stable_id("q", fact, length=10), f"Site fact '{fact}' is unknown. Does it apply at this site?", db.dumps(comp_ids), len(comp_ids)),
        )
    _structural_questions(conn, run_id)
    conn.commit()
    log(f"gaps: {dict(counts)}")
    return dict(counts)


def _uncertainty(status: str, fact_value: str | None) -> str:
    notes = {
        "located": "a matching document exists; its approval and currency are not assessed",
        "partial_topic_coverage": "coverage depends on whether the embedded section is adequate",
        "corporate_only": "a site implementation may exist under another name or outside the snapshot",
        "possible_match": "candidate needs owner review",
        "not_located": "absence from the scanned snapshot only; transfer completeness may be unknown",
        "search_incomplete": "unreadable or restricted items may contain the document",
        "applicability_unresolved": "applicability depends on an unknown site fact",
    }
    return notes[status] + ("" if fact_value != "unknown" else "; applicability unknown")


def _structural_questions(conn, run_id: str) -> None:
    def add(kind: str, text: str, impact: int, ref: str | None = None) -> None:
        if impact:
            conn.execute(
                "INSERT OR REPLACE INTO questions (run_id, qid, kind, text, ref, impact) VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, stable_id("q", kind, text, length=10), kind, text, ref, impact),
            )

    low = conn.execute("SELECT COUNT(*) FROM docs WHERE run_id=? AND (confidence < 0.5 OR title_conflict=1)", (run_id,)).fetchone()[0]
    add("classification", f"{low} document(s) have low-confidence or conflicting classification; review the queue.", low)
    sens = conn.execute("SELECT COUNT(*) FROM docs WHERE run_id=? AND sensitivity='sensitive_uncertain'", (run_id,)).fetchone()[0]
    add("restriction", f"{sens} item(s) may hold personal or medical information and are isolated pending review.", sens)
    conflicts = conn.execute("SELECT COUNT(*) FROM relations WHERE run_id=? AND kind IN ('revision_candidate','signed_variant')", (run_id,)).fetchone()[0]
    add("revision", f"{conflicts} revision or signature conflict(s) need an owner to choose the controlled copy.", conflicts)
    broken = conn.execute("SELECT COUNT(*) FROM dependencies WHERE run_id=? AND status IN ('broken','unlocated')", (run_id,)).fetchone()[0]
    add("dependency", f"{broken} reference(s) or workbook link(s) point at files that were not located.", broken)
