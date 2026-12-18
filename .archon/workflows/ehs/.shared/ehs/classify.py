"""Content-based classification. Filenames are evidence of last resort.

Every judgment carries its evidence and a confidence. Uncertain items go to the
AI review queue as suggestions; nothing an AI returns is ever auto-approved.
"""

from __future__ import annotations

import json
import re
import sqlite3
from functools import lru_cache
from pathlib import Path

from . import clock, db
from .config import Config
from .extract import segments_for
from .util import log, normalize_title, sha256_text, stable_id

DATA = Path(__file__).resolve().parent / "data"
CONFIDENCE_FLOOR = 0.5


@lru_cache(maxsize=1)
def taxonomy() -> dict:
    return json.loads((DATA / "taxonomy.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _patterns() -> dict[str, list[re.Pattern]]:
    tax = taxonomy()
    out: dict[str, list[re.Pattern]] = {}
    for group in ("programs", "functions"):
        for key, spec in tax[group].items():
            out[key] = [re.compile(r"\b" + re.escape(t) + r"\b", re.I) for t in spec["terms"]]
    return out


def subject_label(subject: str | None) -> str:
    if not subject:
        return "Unclassified"
    tax = taxonomy()
    for group in ("programs", "functions"):
        if subject in tax[group]:
            return tax[group][subject]["label"]
    return subject


def subject_group(subject: str | None) -> str | None:
    tax = taxonomy()
    if subject in tax["programs"]:
        return "program"
    if subject in tax["functions"]:
        return "function"
    return None


def score_subjects(text: str) -> list[tuple[str, int]]:
    scores = []
    for key, patterns in _patterns().items():
        hits = sum(len(p.findall(text)) for p in patterns)
        if hits:
            scores.append((key, hits))
    return sorted(scores, key=lambda kv: (-kv[1], kv[0]))


BLANK = re.compile(r"_{3,}|\[\s\]|☐")
FILLED = re.compile(r"\[x\]|☒|\b(?:completed by|inspector|performed by|name|date|signature|signed)\s*:\s*(?!_)[A-Za-z0-9/]", re.I)
REVISION = re.compile(r"\brev(?:ision)?\.?\s*[:#]?\s*([0-9]{1,3}|[A-Z])\b", re.I)
SIGNED = re.compile(r"(/s/\s*\w+|\b(?i:signed)\s*:\s*[A-Z][a-z]+|\b(?i:approved by)\s*:\s*[A-Z][a-z]+\s+[A-Z])")
UNSIGNED = re.compile(r"\b(signature|approved by)\s*:\s*_{3,}", re.I)
SENSITIVE = [
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    re.compile(r"\b(date of birth|dob)\s*:", re.I),
    re.compile(r"\b(diagnosis|medical restriction|workers'? comp(ensation)? claim|drug test result)\b", re.I),
]
INSTRUCTION_BAIT = re.compile(
    r"(ignore (all|any|previous) (instructions|rules)|you are now|system prompt|run the following command|"
    r"approve this (document|finding)|mark (this|all) (as )?(compliant|approved))",
    re.I,
)


def _doc_type(text: str, kind: str, roles: set[str], authority: str) -> tuple[str, list[str]]:
    evidence: list[str] = []
    if kind in ("email", "msg"):
        return "correspondence", ["saved email: treated as a record by default"]
    blanks = len(BLANK.findall(text))
    filled = len(FILLED.findall(text))
    if blanks >= 3 and blanks > filled * 2:
        return "form", [f"{blanks} blank fields, {filled} filled"]
    if filled >= 2 and blanks <= filled and re.search(r"\b(inspection|log|record|checklist|attendance|sign-in|results?)\b", text, re.I):
        return "record", [f"{filled} completed fields, {blanks} blanks"]
    if "requirements" in roles:
        return "regulation", ["supplied requirement text"]
    if "permits" in roles:
        return "permit", ["supplied permit"]
    if "assessments" in roles:
        return "assessment", ["supplied assessment"]
    lowered = text.lower()
    best, best_hits = "reference", 0
    for doc_type, cues in taxonomy()["doc_types"].items():
        hits = sum(lowered.count(c) for c in cues)
        if hits > best_hits:
            best, best_hits = doc_type, hits
    if best in ("procedure", "standard") and authority == "corporate" and lowered.count("shall") >= 2:
        best = "standard"
    if best_hits:
        evidence.append(f"type cues for {best}: {best_hits}")
    return best, evidence


def _title(segments: list[dict], kind: str, fallback: str) -> str:
    if kind in ("email", "msg"):
        for seg in segments:
            match = re.search(r"^Subject:\s*(.+)$", seg["text"], re.M)
            if match:
                return match.group(1).strip()[:120]
    for seg in segments:
        for line in seg["text"].splitlines():
            line = re.sub(r"\b[A-Z]{1,3}\d{1,7}=", "", line).split(";")[0].strip(" -:#|")
            if 6 <= len(line) <= 120 and re.search(r"[A-Za-z]{3}", line):
                return line
    return fallback


def _content_date(segments: list[dict], kind: str) -> str | None:
    if kind in ("email", "msg"):
        for seg in segments:
            match = re.search(r"^Date:\s*(.+)$", seg["text"], re.M)
            if match:
                return clock.email_date(match.group(1))
    for seg in segments:
        dates = clock.content_dates(seg["text"])
        if dates:
            return dates[0]
    return None


def classify_content(text: str, segments: list[dict], kind: str, names: list[str], roles: set[str], access: str) -> dict:
    authority = "corporate" if "corporate" in roles else "site"
    content_scores = score_subjects(text)
    name_scores = score_subjects(" ".join(n.replace("_", " ").replace("-", " ") for n in names))
    evidence: list[str] = []
    subject = content_scores[0][0] if content_scores and content_scores[0][1] >= 2 else None
    if subject is None and content_scores:
        evidence.append(f"weak content signal: {content_scores[0][0]} x{content_scores[0][1]}")
    top = content_scores[0][1] if content_scores else 0
    second = content_scores[1][1] if len(content_scores) > 1 else 0
    confidence = round(top / (top + second + 1), 2) if subject else 0.0
    title_conflict = bool(name_scores and subject and name_scores[0][0] != subject and name_scores[0][0] not in dict(content_scores[:2]))
    if title_conflict:
        evidence.append(f"file name suggests {name_scores[0][0]}; content says {subject}")
        confidence = round(confidence * 0.8, 2)
    if subject:
        evidence.append(f"content terms for {subject}: {top}")
    doc_type, type_evidence = _doc_type(text, kind, roles, authority)
    evidence.extend(type_evidence)
    lowered = text.lower()
    joined_names = " ".join(names).lower()
    if "draft" in lowered[:400] or "draft" in joined_names:
        lifecycle = "draft"
    elif re.search(r"\b(superseded|obsolete|archived|do not use)\b", lowered):
        lifecycle = "historical"
    elif re.search(r"\beffective (date)?\s*:?\s*\d", lowered):
        lifecycle = "stated-effective"
    else:
        lifecycle = "unknown"
    if roles == {"my_documents"} and lifecycle == "unknown":
        lifecycle = "working"
    revision_match = REVISION.search(text[:2000])
    signed = "signed" if SIGNED.search(text) else ("unsigned" if UNSIGNED.search(text) else "n/a")
    sensitivity = "normal"
    if access != "general":
        sensitivity = "restricted"
    elif any(p.search(text) for p in SENSITIVE):
        sensitivity = "sensitive_uncertain"
        evidence.append("possible personal or medical information; isolated pending review")
    if INSTRUCTION_BAIT.search(text):
        evidence.append("document contains instruction-like text; treated as data only")
    return {
        "program": subject if subject_group(subject) == "program" else None,
        "function": subject if subject_group(subject) == "function" else None,
        "doc_type": doc_type,
        "authority": authority,
        "lifecycle": lifecycle,
        "revision": revision_match.group(1) if revision_match else None,
        "signed": signed,
        "sensitivity": sensitivity,
        "confidence": confidence,
        "title_conflict": int(title_conflict),
        "evidence": evidence,
        "instruction_bait": bool(INSTRUCTION_BAIT.search(text)),
    }


def run(cfg: Config, conn: sqlite3.Connection, run_id: str) -> dict:
    conn.execute("DELETE FROM docs WHERE run_id=?", (run_id,))
    conn.execute("DELETE FROM exceptions WHERE run_id=? AND stage='classify'", (run_id,))
    groups = conn.execute(
        "SELECT sha256, MIN(detected_type) AS kind, GROUP_CONCAT(name, '\x1f') AS names, "
        "GROUP_CONCAT(roles, '\x1f') AS roles, GROUP_CONCAT(access, '\x1f') AS access "
        "FROM occurrences WHERE run_id=? AND status='ok' AND sha256 IS NOT NULL GROUP BY sha256",
        (run_id,),
    ).fetchall()
    counts = {"documents": 0, "classified": 0, "unclassified": 0, "ai_queued": 0, "ai_not_permitted": 0, "low_confidence": 0}
    for row in groups:
        sha, kind = row["sha256"], row["kind"]
        if kind in ("zip",):
            continue  # containers are inventoried; their members are the documents
        names = sorted(set(row["names"].split("\x1f")))
        roles: set[str] = set()
        for chunk in row["roles"].split("\x1f"):
            for role in json.loads(chunk):
                roles.add(role.split("@")[0])
        accesses = sorted(set(row["access"].split("\x1f")))
        access = "general" if accesses == ["general"] else next(a for a in accesses if a != "general")
        segments = segments_for(conn, sha)
        text = "\n".join(s["text"] for s in segments)
        result = classify_content(text, segments, kind, names, roles, access)
        title = _title(segments, kind, Path(names[0]).stem)
        content_date = _content_date(segments, kind)
        counts["documents"] += 1
        if result["program"] or result["function"]:
            counts["classified"] += 1
        else:
            counts["unclassified"] += 1
        ai_status = "none"
        needs_review = text and (result["confidence"] < CONFIDENCE_FLOOR or result["title_conflict"])
        if needs_review:
            counts["low_confidence"] += 1
            permitted = access in cfg.ai_permitted if cfg.hosted_ai else access == "general"
            if result["sensitivity"] != "normal":
                permitted = False  # sensitive or restricted text never leaves the machine
            if not permitted:
                ai_status = "not_permitted"
                counts["ai_not_permitted"] += 1
            else:
                ai_status = "queued" if cfg.hosted_ai else "pending"
                digest = sha256_text(text[:4000] + json.dumps(result, sort_keys=True))
                existing = conn.execute(
                    "SELECT status, input_digest FROM ai_queue WHERE run_id=? AND item_id=?", (run_id, f"classify:{sha}")
                ).fetchone()
                if existing is None or existing["input_digest"] != digest:
                    conn.execute(
                        "INSERT OR REPLACE INTO ai_queue (run_id, item_id, kind, status, input_digest) VALUES (?, ?, 'classify', 'pending', ?)",
                        (run_id, f"classify:{sha}", digest),
                    )
                elif existing["status"] == "done":
                    ai_status = "suggested"
                counts["ai_queued"] += 1
        if result["instruction_bait"]:
            db.add_exception(conn, run_id, "classify", sha, "instruction_text_ignored", "document contains instruction-like text; treated as data")
        conn.execute(
            "INSERT INTO docs (run_id, sha256, doc_id, title, doc_type, program, function, authority, lifecycle, revision, signed, "
            "content_date, sensitivity, confidence, title_conflict, ai_status, evidence) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, sha, f"doc-{sha[:12]}", title, result["doc_type"], result["program"], result["function"], result["authority"],
             result["lifecycle"], result["revision"], result["signed"], content_date, result["sensitivity"], result["confidence"],
             result["title_conflict"], ai_status, db.dumps(result["evidence"])),
        )
    conn.commit()
    log(f"classify: {counts}")
    return counts


def apply_ai_suggestions(conn: sqlite3.Connection, run_id: str) -> int:
    """Record AI suggestions beside the deterministic result. Never approves anything."""
    applied = 0
    for row in conn.execute("SELECT item_id, result FROM ai_queue WHERE run_id=? AND kind='classify' AND status='done'", (run_id,)).fetchall():
        sha = row["item_id"].split(":", 1)[1]
        suggestion = db.loads(row["result"], {})
        doc = conn.execute("SELECT evidence FROM docs WHERE run_id=? AND sha256=?", (run_id, sha)).fetchone()
        if doc is None:
            continue
        evidence = db.loads(doc["evidence"], [])
        evidence.append(f"AI suggestion (unapproved): {suggestion.get('subject')} / {suggestion.get('doc_type')} - {suggestion.get('reason', '')[:200]}")
        conn.execute("UPDATE docs SET ai_status='suggested', evidence=? WHERE run_id=? AND sha256=?", (db.dumps(evidence), run_id, sha))
        applied += 1
    conn.commit()
    return applied


def doc_key(sha: str) -> str:
    return stable_id("doc", sha)


def title_key(title: str) -> str:
    return normalize_title(title)
