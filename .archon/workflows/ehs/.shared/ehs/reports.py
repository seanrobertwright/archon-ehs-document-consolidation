"""Portable Markdown and CSV reports for the candidate. CSV cells are formula-escaped."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from pathlib import Path

from .classify import subject_label
from .extract import CAPABILITY_MATRIX
from .model import Model
from .util import md_escape, relpath_link, write_csv, write_text_atomic

MARKER = "<!-- ehs-generated: true -->\n"


def _md(path: Path, title: str, lines: list[str]) -> None:
    write_text_atomic(path, MARKER + f"# {title}\n\n" + "\n".join(lines).rstrip() + "\n")


def _table(head: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for row in rows:
        out.append("| " + " | ".join(md_escape(str(c)) if c is not None else "" for c in row) + " |")
    return out


def build(model: Model, candidate: Path, receipt: dict, metrics: dict, quality: dict, changes: list[dict], decisions_report: dict) -> list[str]:
    out = candidate / "reports"
    written: list[str] = []

    def md(name: str, title: str, lines: list[str]) -> None:
        _md(out / name, title, lines)
        written.append(name)

    # receipt and metrics
    lines = [f"- Run: `{receipt['run_id']}` ({receipt['mode']})", f"- Started {receipt['started_at']}, finished {receipt['finished_at']}",
             f"- Candidate status: **{receipt['status']}**", f"- Candidate digest: `{receipt.get('candidate_digest', 'written after the manifest; see CANDIDATE-DIGEST.txt')}`",
             f"- Transfer completeness: {receipt['transfer']['status']} ({md_escape(str(receipt['transfer'].get('reason', '')))})",
             f"- Scan completeness: {metrics['scan_completeness']['status']} — {metrics['scan_completeness']}",
             "", "## Stage results", ""]
    lines += _table(["Stage", "Status", "Detail"], [[s["stage"], s["status"], s["detail"]] for s in receipt["stages"]])
    lines += ["", "## AI usage and pending work", "", f"- Hosted AI: {receipt['ai']['enabled']} (provider {receipt['ai']['provider'] or 'none'})",
              f"- Usage: {receipt['ai']['usage']}", f"- Pending: {receipt['pending'] or 'none'}", "",
              "## Resume", "", receipt["resume"]]
    md("run-receipt.md", "Run receipt", lines)
    md("metrics.md", "Release checks", ["Unknown or empty checks cannot pass. Scan completeness is reported separately from accountability.", ""]
       + _table(["Check", "Result", "Numerator", "Denominator", "Exceptions"], [[c["name"], c["result"], c["numerator"], c["denominator"], c["exceptions"]] for c in metrics["checks"]])
       + ["", f"Scan completeness: {metrics['scan_completeness']}"])

    # inventory and source-to-destination (general boundary only)
    write_csv(out / "inventory.csv", ["occurrence_id", "root", "relative_path", "member_path", "kind", "size", "sha256", "detected_type", "status", "error"],
              ([o["occ_id"], o["root"], o["relpath"], o["member_path"] or "", o["kind"], o["size"], o["sha256"] or "", o["detected_type"] or "", o["status"], o["error"] or ""] for o in model.occurrences))
    write_csv(out / "source-to-destination.csv", ["occurrence_id", "root", "relative_path", "member_path", "staged_path", "reason"],
              ([o["occ_id"], o["root"], o["relpath"], o["member_path"] or "", o["dest"] or "", o["reason"]] for o in model.occurrences))
    written += ["inventory.csv", "source-to-destination.csv"]
    md("inventory.md", "Reconciled inventory", [
        f"- Visible occurrences: {len(model.occurrences)}; withheld by access restriction: {model.withheld_occurrences}",
        f"- Distinct visible documents: {len(model.docs)}; withheld: {model.withheld_docs}",
        f"- By kind: {dict(Counter(o['kind'] for o in model.occurrences))}",
        f"- By detected type: {dict(Counter(o['detected_type'] for o in model.occurrences))}",
        f"- By mapping reason: {dict(Counter(o['reason'] for o in model.occurrences))}",
        "", "Full rows: `inventory.csv`, `source-to-destination.csv`."])

    # exceptions
    exc_rows = receipt["exceptions_detail"]
    write_csv(out / "exceptions.csv", ["stage", "subject", "code", "message"], ([e["stage"], e["subject"] or "", e["code"], e["message"]] for e in exc_rows))
    written.append("exceptions.csv")
    md("exceptions.md", "Exceptions", ["Every exception persists; none was silently dropped.", ""]
       + _table(["Code", "Count"], sorted(Counter(e["code"] for e in exc_rows).items()))
       + ["", "## Folders that could not be listed", ""] + [f"- {md_escape(e['root'])}/{md_escape(e['relpath'])}: {md_escape(e['error'])}" for e in receipt.get("enumeration_errors", [])]
       + ["", "## Unreadable documents", ""] + [f"- {u['doc_id']}: {u['status']} {u['detail'].get('exceptions', '')}" for u in model.unextracted])

    # duplicates and revisions
    lines = ["## Exact-duplicate clusters", ""]
    for doc in sorted(model.docs.values(), key=lambda d: -len(d["occurrences"])):
        if len(doc["occurrences"]) > 1:
            lines.append(f"- **{md_escape(doc['title'] or doc['doc_id'])}** — {len(doc['occurrences'])} occurrences → {md_escape(doc['placements'][0]['dest'] if doc['placements'] else 'not staged')}")
    lines += ["", "## Families and candidate revisions (never merged)", ""]
    for fam, members in sorted(model.families.items()):
        lines.append(f"- {fam}: " + "; ".join(f"{md_escape(model.docs[m]['title'] or m)} (rev {model.docs[m]['revision'] or '?'}, {model.docs[m]['signed']})" for m in members))
    lines += ["", "## Relationship evidence", ""] + _table(["Kind", "A", "B", "Evidence"], [[r["kind"], model.docs[r["a_doc"]]["title"], model.docs[r["b_doc"]]["title"], r["evidence"]] for r in model.relations if r["kind"] not in ("site_implementation_candidate",)][:500])
    md("duplicates-revisions.md", "Duplicates, families and revisions", lines)

    # gap register
    rows = []
    for f in model.findings:
        best = f["candidates"][0] if f["candidates"] else None
        rows.append([f["finding_id"], f["program_label"], f["status"], f["kind"], f["title"], f["basis"], f["authority"], f["applicability"],
                     best["title"] if best else "", "; ".join(f["observations"]), f["destination"], (f.get("decision") or {}).get("state", "")])
    head = ["finding", "program", "status", "kind", "expected component", "basis", "authority", "applicability", "best candidate", "observations", "proposed destination", "decision"]
    write_csv(out / "gap-register.csv", head, rows)
    written.append("gap-register.csv")
    lines = ["Documentation coverage only. Not a compliance determination. A missing record is not a missing blank form.", ""]
    for status in ("not_located", "corporate_only", "search_incomplete", "applicability_unresolved", "possible_match", "partial_topic_coverage", "located"):
        items = [f for f in model.findings if f["status"] == status]
        lines += [f"## {status.replace('_', ' ').capitalize()} ({len(items)})", ""]
        for f in items:
            lines.append(f"- [{md_escape(f['title'])}]({relpath_link('reports/missing-documents.md', 'wiki/findings/' + f['finding_id'] + '.md')}) — {md_escape(f['program_label'])}; {md_escape(f['basis'])}; {md_escape(f['applicability'])}; landing `{md_escape(f['destination'])}`")
        lines.append("")
    md("missing-documents.md", "Missing-document register", lines)

    md("research-register.md", "Research register", ["Generic public queries only; no internal text, identifiers or filenames are sent.", ""]
       + _table(["Id", "Topic", "Query", "Status", "Result"], [[r["rid"], subject_label(r["topic"]), r["query"], r["status"], r["data"] or ""] for r in model.research]))
    md("review-questions.md", "Review questions", _table(["Impact", "Kind", "Question"], [[q["impact"], q["kind"], q["text"]] for q in model.questions]))
    md("changes-since-accepted.md", "Changes since the last accepted release", _table(["Event", "Path or content"], [[c["event"], c.get("path") or c.get("sha256", "")] for c in changes]) or ["No changes."])
    md("decisions.md", "Owner decisions", [f"- Attached to findings: {decisions_report['attached']}", f"- Need reconsideration (evidence changed): {decisions_report['reconsider']}",
                                           f"- Decisions whose finding no longer exists (kept, listed here): {', '.join(decisions_report['orphaned']) or 'none'}"])
    md("capability-matrix.md", "Extraction capability matrix", _table(["Format", "Handling"], sorted(CAPABILITY_MATRIX.items())))
    md("wiki-quality.md", "Wiki quality check", [f"- Pages: {quality['pages']}", f"- Broken links: {len(quality['broken_links'])}", f"- Orphan pages: {len(quality['orphans'])}",
                                                 f"- Unsupported claims (footnotes without a source): {len(quality['unsupported_claims'])}", f"- Stale pages: {len(quality['stale'])}", ""]
       + [f"- broken: {md_escape(b['page'])} → {md_escape(b['target'])}" for b in quality["broken_links"][:100]]
       + [f"- orphan: {md_escape(o)}" for o in quality["orphans"][:100]])

    # stratified review sample
    strata = defaultdict(list)
    for doc in model.docs.values():
        band = "high" if (doc["confidence"] or 0) >= 0.7 else ("medium" if (doc["confidence"] or 0) >= 0.5 else "low")
        exception = doc["extraction"] if doc["extraction"] not in ("complete",) else "none"
        root = doc["occurrences"][0]["root"]
        strata[(root, doc["kind"], band, exception)].append(doc)
    rng = random.Random(model.run_id)
    sample = []
    for key in sorted(strata):
        group = sorted(strata[key], key=lambda d: d["doc_id"])
        for doc in rng.sample(group, min(2, len(group))):
            sample.append(["|".join(key), doc["doc_id"], doc["title"], doc["subject_label"], doc["doc_type"], doc["confidence"], "", "", ""])
    write_csv(out / "review-sample.csv", ["stratum (root|type|confidence|exception)", "doc_id", "title", "proposed subject", "proposed type", "confidence",
                                          "owner_subject_correct (y/n)", "owner_type_correct (y/n)", "owner_note"], sample)
    written.append("review-sample.csv")
    md("review-sample.md", "Stratified review sample", [
        f"{len(sample)} documents drawn from {len(strata)} strata (source root, type, confidence band, exception class).",
        "", "Rubric: mark subject and type correct only if a knowledgeable reviewer would file the document there without other context.",
        "Agreement is not reported until owner labels exist: fill `review-sample.csv` and run `ehs sample-agreement --labels <file>`."])
    return written


def restricted_indexes(models: dict[str, Model], candidate: Path) -> None:
    """Per-boundary indexes live inside that boundary's own tree, never in public views."""
    for boundary, model in models.items():
        rows = [o for o in model.occurrences if o["boundary"] == boundary]
        if not rows:
            continue
        write_csv(candidate / "release" / "Restricted" / boundary / "_index" / "inventory.csv",
                  ["occurrence_id", "root", "relative_path", "member_path", "staged_path", "reason"],
                  ([o["occ_id"], o["root"], o["relpath"], o["member_path"] or "", o["dest"] or "", o["reason"]] for o in rows))
