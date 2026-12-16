"""Relationships between distinct contents. Nothing here ever merges distinct bytes.

Near matches, editions, PDF/Office pairs and signed variants are recorded as
relationships with evidence and grouped into families for review.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from pathlib import PurePosixPath

from . import db
from .config import Config
from .extract import text_for, xlsx_external_links
from .inventory import read_occurrence_bytes
from .util import log, normalize_title

NEAR = 0.70
PAIR = 0.60
FORM_REF = re.compile(r"\b(?:form|frm)\s*(?:#|no\.?|number)?\s*([A-Z]{2,6}-\d{2,4}[A-Z]?)\b", re.I)
NAMED_FORM = re.compile(r"\b(?:use|complete|attach|record on|see)\s+(?:the\s+)?([A-Z][A-Za-z\- ]{4,60}?\s(?:Form|Checklist|Log|Permit))\b")


def _shingles(text: str, size: int = 5) -> set[int]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    out: set[int] = set()
    for i in range(max(len(words) - size + 1, 0)):
        gram = " ".join(words[i : i + size])
        out.add(int.from_bytes(hashlib.blake2b(gram.encode(), digest_size=8).digest(), "big"))
        if len(out) >= 20000:
            break
    return out


def _jaccard(a: set[int], b: set[int]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _num(value: str | None) -> int | None:
    return int(value) if value and value.isdigit() else None


def run(cfg: Config, conn: sqlite3.Connection, run_id: str) -> dict:
    conn.execute("DELETE FROM relations WHERE run_id=?", (run_id,))
    conn.execute("DELETE FROM dependencies WHERE run_id=?", (run_id,))
    docs = {r["sha256"]: r for r in db.rows(conn, "SELECT * FROM docs WHERE run_id=?", (run_id,))}
    occs = db.rows(conn, "SELECT * FROM occurrences WHERE run_id=? AND status='ok'", (run_id,))
    by_sha: dict[str, list[dict]] = defaultdict(list)
    for occ in occs:
        by_sha[occ["sha256"]].append(occ)
    counts = defaultdict(int)

    def relate(a: str, b: str, kind: str, score: float | None, evidence: str) -> None:
        conn.execute(
            "INSERT INTO relations (run_id, a, b, kind, score, evidence) VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, a, b, kind, score, evidence),
        )
        counts[kind] += 1

    # --- containment: mail attachments and archive members
    occ_by_id = {o["occ_id"]: o for o in occs}
    seen_pairs: set[tuple[str, str, str]] = set()
    for occ in occs:
        parent = occ_by_id.get(occ["parent_occ"] or "")
        if parent is None:
            continue
        kind = "attachment_of" if occ["kind"] == "attachment" else "member_of"
        key = (occ["sha256"], parent["sha256"], kind)
        if key not in seen_pairs:
            seen_pairs.add(key)
            relate(occ["sha256"], parent["sha256"], kind, None, f"{occ['member_path']}")

    # --- near matches through bottom-k sketches, verified on full shingle sets
    shingles: dict[str, set[int]] = {}
    for sha in docs:
        text = text_for(conn, sha)
        if len(text) >= 150:
            shingles[sha] = _shingles(text)
    index: dict[int, list[str]] = defaultdict(list)
    for sha, grams in shingles.items():
        for value in sorted(grams)[:8]:
            index[value].append(sha)
    candidates: set[tuple[str, str]] = set()
    for members in index.values():
        if 1 < len(members) <= 200:
            ordered = sorted(members)
            for i, a in enumerate(ordered):
                for b in ordered[i + 1 :]:
                    candidates.add((a, b))
    # PDF/Office pairs and same-title editions are found by name and title too.
    by_title: dict[str, list[str]] = defaultdict(list)
    by_stem: dict[str, list[str]] = defaultdict(list)
    for sha, doc in docs.items():
        if doc["title"]:
            by_title[normalize_title(doc["title"])].append(sha)
        for occ in by_sha[sha]:
            by_stem[normalize_title(PurePosixPath(occ["name"]).stem)].append(sha)
    for group in list(by_title.values()) + list(by_stem.values()):
        ordered = sorted(set(group))
        if 1 < len(ordered) <= 50:
            for i, a in enumerate(ordered):
                for b in ordered[i + 1 :]:
                    candidates.add((a, b))
    for a, b in sorted(candidates):
        da, dbb = docs[a], docs[b]
        score = round(_jaccard(shingles.get(a, set()), shingles.get(b, set())), 3)
        types = {by_sha[a][0]["detected_type"], by_sha[b][0]["detected_type"]}
        same_title = bool(da["title"] and dbb["title"] and normalize_title(da["title"]) == normalize_title(dbb["title"]))
        if "pdf" in types and len(types) == 2 and types & {"docx", "xlsx", "pptx"} and (score >= PAIR or same_title):
            relate(a, b, "format_pair", score, f"same document in two formats ({'/'.join(sorted(types))}); not merged")
            continue
        if score < NEAR and not same_title:
            continue
        if {da["signed"], dbb["signed"]} == {"signed", "unsigned"}:
            relate(a, b, "signed_variant", score, "one copy carries a signature, the other a blank signature line")
        elif da["revision"] and dbb["revision"] and da["revision"] != dbb["revision"]:
            relate(a, b, "revision_candidate", score, f"stated revisions {da['revision']} and {dbb['revision']}; approval not inferred")
        elif score >= NEAR:
            relate(a, b, "near_match", score, f"text similarity {score}; distinct bytes kept")
        else:
            relate(a, b, "same_title", score, "same title, different content")
        personal_a = any("my_documents@" in role for o in by_sha[a] for role in json.loads(o["roles"]))
        personal_b = any("my_documents@" in role for o in by_sha[b] for role in json.loads(o["roles"]))
        if personal_a != personal_b:
            personal, other = (a, b) if personal_a else (b, a)
            rp, ro = _num(docs[personal]["revision"]), _num(docs[other]["revision"])
            if rp is not None and ro is not None and rp != ro:
                kind = "possible_predecessor" if rp < ro else "possible_successor"
                relate(personal, other, kind, score, f"working copy rev {rp} vs rev {ro}; order from stated revisions only")
            else:
                relate(personal, other, "related_version_order_unknown", score, "no stated revision on both; order not inferred from dates")

    # --- corporate direction to site implementation candidates
    site_by_subject: dict[str, list[str]] = defaultdict(list)
    for sha, doc in docs.items():
        subject = doc["program"] or doc["function"]
        if subject and doc["authority"] != "corporate" and doc["doc_type"] in ("procedure", "plan", "form", "standard", "policy"):
            site_by_subject[subject].append(sha)
    for sha, doc in sorted(docs.items()):
        subject = doc["program"] or doc["function"]
        if doc["authority"] != "corporate" or not subject:
            continue
        for other in sorted(site_by_subject.get(subject, [])):
            relate(sha, other, "site_implementation_candidate", None, f"same subject {subject}; site {docs[other]['doc_type']}")

    # --- references to forms and linked files
    haystack = {
        sha: " ".join([(doc["title"] or "").lower(), " ".join(o["name"].lower() for o in by_sha[sha]), text_for(conn, sha).lower()[:400]])
        for sha, doc in docs.items()
    }
    for sha, doc in sorted(docs.items()):
        text = text_for(conn, sha)
        refs = {m.group(1).upper() for m in FORM_REF.finditer(text)}
        refs |= {m.group(1).strip() for m in NAMED_FORM.finditer(text)}
        own_identity = " ".join([(doc["title"] or "").lower(), " ".join(o["name"].lower() for o in by_sha[sha])])
        for ref in sorted(refs):
            needle = ref.lower()
            if needle in own_identity:
                continue  # the form naming itself is not a reference to a missing form
            hit = next((o for o in sorted(docs) if o != sha and needle in haystack[o]), None)
            conn.execute(
                "INSERT INTO dependencies (run_id, sha256, target, kind, resolved_sha, status) VALUES (?, ?, ?, 'form_reference', ?, ?)",
                (run_id, sha, ref, hit, "resolved" if hit else "unlocated"),
            )
            if hit:
                relate(sha, hit, "references", None, f"references {ref}")
            counts["form_reference_" + ("resolved" if hit else "unlocated")] += 1
        if by_sha[sha][0]["detected_type"] == "xlsx":
            try:
                data = read_occurrence_bytes(cfg, conn, by_sha[sha][0])
            except OSError:
                continue
            for target in xlsx_external_links(data):
                base = PurePosixPath(target.replace("\\", "/").replace("file:///", "")).name.lower()
                match = next((o for o in occs if o["name"].lower() == base), None)
                status = "resolved" if match else "broken"
                conn.execute(
                    "INSERT INTO dependencies (run_id, sha256, target, kind, resolved_sha, status) VALUES (?, ?, ?, 'workbook_link', ?, ?)",
                    (run_id, sha, target, match["sha256"] if match else None, status),
                )
                counts["workbook_link_" + status] += 1
    conn.commit()
    families = assign_families(conn, run_id)
    counts["families"] = len(families)
    log(f"relate: {dict(counts)}")
    return dict(counts)


FAMILY_KINDS = ("near_match", "revision_candidate", "signed_variant", "format_pair", "same_title",
                "possible_predecessor", "possible_successor", "related_version_order_unknown")


def assign_families(conn: sqlite3.Connection, run_id: str) -> dict[str, list[str]]:
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    marks = ",".join("?" for _ in FAMILY_KINDS)
    for row in conn.execute(f"SELECT a, b FROM relations WHERE run_id=? AND kind IN ({marks})", (run_id, *FAMILY_KINDS)):
        ra, rb = find(row["a"]), find(row["b"])
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    groups: dict[str, list[str]] = defaultdict(list)
    for node in list(parent):
        groups[find(node)].append(node)
    return {f"fam-{root[:10]}": sorted(members) for root, members in groups.items() if len(members) > 1}
