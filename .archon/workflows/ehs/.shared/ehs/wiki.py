"""Obsidian-compatible Open Knowledge Format (OKF v0.3) wiki bundle.

The vault root is the candidate folder; the OKF bundle is ``wiki/``. OKF
relationships stay inside the bundle. Links to staged binaries leave the bundle
and are therefore external references under OKF section 6.
"""

from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from pathlib import Path

from . import ENGINE_VERSION, clock
from .classify import subject_label
from .layout import safe_component
from .model import Model
from .util import link_target, md_escape, relpath_link, write_text_atomic

ACTOR = f"process:ehs-document-consolidation/{ENGINE_VERSION}"
NOTES_START = "<!-- human-notes:start -->"
NOTES_END = "<!-- human-notes:end -->"
NOTES_DEFAULT = "_Add notes here. This section is kept when the wiki is rebuilt._"
WIKI = "wiki"


def _scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(str(value))
    return json.dumps("" if value is None else str(value), ensure_ascii=False)


def frontmatter(fields: dict) -> str:
    lines = ["---"]

    def emit(key: str, value, indent: str) -> None:
        if isinstance(value, dict):
            lines.append(f"{indent}{key}:")
            for k, v in value.items():
                emit(k, v, indent + "  ")
        elif isinstance(value, list):
            if not value:
                lines.append(f"{indent}{key}: []")
            elif all(not isinstance(v, (dict, list)) for v in value):
                lines.append(f"{indent}{key}: [" + ", ".join(_scalar(v) for v in value) + "]")
            else:
                lines.append(f"{indent}{key}:")
                for item in value:
                    first = True
                    for k, v in item.items():
                        prefix = f"{indent}  - " if first else f"{indent}    "
                        if isinstance(v, (dict, list)):
                            lines.append(f"{prefix}{k}: " + json.dumps(v, ensure_ascii=False))
                        else:
                            lines.append(f"{prefix}{k}: {_scalar(v)}")
                        first = False
        else:
            lines.append(f"{indent}{key}: {_scalar(value)}")

    for key, value in fields.items():
        if value is not None:
            emit(key, value, "")
    lines.append("---")
    return "\n".join(lines) + "\n"


def iso_for(subject: str | None) -> list[str]:
    from .classify import taxonomy

    tax = taxonomy()
    for group in ("programs", "functions"):
        if subject in tax[group]:
            return tax[group][subject].get("iso", [])
    return []


def doc_page(doc_id: str) -> str:
    return f"{WIKI}/documents/{doc_id}.md"


def program_page(subject: str | None) -> str:
    return f"{WIKI}/programs/{safe_component(subject_label(subject), keep_ext=False)}.md"


def finding_page(finding_id: str) -> str:
    return f"{WIKI}/findings/{finding_id}.md"


def family_page(fam: str) -> str:
    return f"{WIKI}/families/{fam}.md"


def link(from_page: str, to_page: str, text: str) -> str:
    return f"[{md_escape(text)}]({relpath_link(from_page, to_page)})"


def _existing_notes(master_wiki: Path | None, rel: str) -> str | None:
    if master_wiki is None:
        return None
    target = master_wiki.parent / rel
    if not target.is_file():
        return None
    text = target.read_text(encoding="utf-8")
    if NOTES_START in text and NOTES_END in text:
        return text.split(NOTES_START, 1)[1].split(NOTES_END, 1)[0].strip("\n")
    return None


def build(model: Model, candidate: Path, site: dict, master: Path | None, changes: list[dict]) -> dict:
    pages: dict[str, str] = {}
    master_wiki = master / WIKI if master is not None and (master / WIKI).is_dir() else None
    now = clock.now_iso()
    generated = {"by": ACTOR, "at": now}
    run = model.run_id

    def page(rel: str, fields: dict, body: str) -> None:
        notes = _existing_notes(master_wiki, rel) or NOTES_DEFAULT
        fm = frontmatter({**fields, "generated": generated, "x-ehs-run": run, "x-ehs-generated": True})
        pages[rel] = (
            fm + "\n" + body.rstrip() + "\n\n## Human notes\n\n" + NOTES_START + "\n" + notes + "\n" + NOTES_END + "\n"
        )

    findings_by_program = defaultdict(list)
    for finding in model.findings:
        findings_by_program[finding["program"]].append(finding)
    docs_by_subject = defaultdict(list)
    for doc in model.docs.values():
        docs_by_subject[doc["subject"]].append(doc)

    # ---- documents
    for doc_id, doc in sorted(model.docs.items()):
        rel = doc_page(doc_id)
        sources = [{"id": "src1", "resource": f"sha256:{doc['sha256']}", "title": doc["title"] or doc_id}]
        lines = [f"# {md_escape(doc['title'] or doc_id)}", "", "## Source facts", ""]
        lines += [
            f"- Stable id: `{doc_id}`; content SHA-256 `{doc['sha256'][:16]}…`",
            f"- Detected type: {doc['kind']}; extraction: {doc['extraction']}",
            f"- Program or function: {link(rel, program_page(doc['subject']), doc['subject_label'])}",
            f"- Document type: {doc['doc_type']}; authority: {doc['authority']}; lifecycle: {doc['lifecycle']}",
            f"- Stated revision: {doc['revision'] or 'none found'}; signature: {doc['signed']}; content date: {doc['content_date'] or 'unknown'}",
            "",
            "## Staged copies",
            "",
        ]
        for placement in doc["placements"]:
            lines.append(f"- [{md_escape(placement['dest'])}]({relpath_link(rel, placement['dest'])}) ({placement['naming']} name)")
        if not doc["placements"]:
            lines.append("- No staged copy; see the occurrence reasons below.")
        lines += ["", "## Source occurrences", ""]
        for occ in doc["occurrences"]:
            where = f"{occ['root']}/{occ['relpath']}" + (f" ! {occ['member_path']}" if occ["member_path"] else "")
            lines.append(f"- `{md_escape(where)}` ({occ['kind']}; roles {', '.join(occ['roles'])}): {occ['reason']}")
        rels = [r for r in model.relations if doc_id in (r["a_doc"], r["b_doc"])]
        if rels or doc["family"]:
            lines += ["", "## Relationships", ""]
            if doc["family"]:
                lines.append(f"- Family: {link(rel, family_page(doc['family']), doc['family'])}")
            for r in rels[:40]:
                other = r["b_doc"] if r["a_doc"] == doc_id else r["a_doc"]
                lines.append(f"- {r['kind']}: {link(rel, doc_page(other), model.docs[other]['title'] or other)} — {md_escape(r['evidence'] or '')}")
        lines += ["", "## Generated synthesis", "", "_Machine-generated from the evidence above; not a source fact and not an approval._", ""]
        lines += [f"- {md_escape(e)}" for e in doc["evidence"]] or ["- No classification evidence recorded."]
        lines.append(f"- Classification confidence {doc['confidence']} [^src1]")
        lines += ["", f"[^src1]: Extracted text of content {doc['sha256'][:16]}…"]
        page(rel, {"type": "EHS Document", "title": doc["title"] or doc_id, "description": f"{doc['doc_type']} for {doc['subject_label']}",
                   "tags": [t for t in [doc["doc_type"], doc["authority"], doc["lifecycle"]] if t], "status": "draft",
                   "sources": sources, "x-ehs-id": doc_id, "x-ehs-iso": iso_for(doc["subject"]),
                   "x-ehs-source-folders": sorted({o["root"] + "/" + o["relpath"].split("/")[0] for o in doc["occurrences"] if "/" in o["relpath"]})[:10]},
             "\n".join(lines))

    # ---- families
    for fam, members in sorted(model.families.items()):
        rel = family_page(fam)
        lines = [f"# Family {fam}", "", "Distinct bytes are kept; this groups likely related versions for review.", ""]
        for doc_id in members:
            doc = model.docs[doc_id]
            lines.append(f"- {link(rel, doc_page(doc_id), doc['title'] or doc_id)} — rev {doc['revision'] or '?'}, {doc['signed']}, {doc['lifecycle']}")
        page(rel, {"type": "Document Family", "title": f"Family {fam}", "description": f"{len(members)} related versions",
                   "sources": [{"id": "rel", "resource": "relations", "title": "relationship evidence"}]}, "\n".join(lines))

    # ---- findings
    for finding in model.findings:
        rel = finding_page(finding["finding_id"])
        lines = [f"# {md_escape(finding['title'])}", "", f"**Status:** {finding['status']} (documentation coverage only; not a compliance verdict)", ""]
        lines += [
            f"- Program: {link(rel, program_page(finding['program']), finding['program_label'])}",
            f"- Expected component: {finding['kind']}; basis: {finding['basis']}; authority: {md_escape(finding['authority'] or '')}",
            f"- Applicability: {finding['applicability']}",
            f"- Proposed destination: `{finding['destination']}`",
            f"- Uncertainty: {finding['uncertainty']}; {finding['revision_uncertainty']}",
        ]
        cov = finding["search_coverage"]
        lines += ["", "## What was searched", "",
                  f"- Terms: {', '.join(md_escape(t) for t in cov['terms'])}",
                  f"- Documents searched: {cov['documents_searched']}; restricted excluded: {cov['restricted_excluded']}; unreadable items: {cov['unreadable_items']}; enumeration errors: {cov['enumeration_errors']}"]
        if finding.get("source") and finding["source"].get("doc_id") in model.docs:
            lines += ["", "## Why it was expected", "",
                      f"- {link(rel, doc_page(finding['source']['doc_id']), 'source document')} at {md_escape(finding['source'].get('anchor') or 'reference')}: “{md_escape(finding['source']['quote'])}” [^req]"]
        lines += ["", "## Candidates", ""]
        if not finding["candidates"]:
            lines.append("- None located.")
        for cand in finding["candidates"]:
            lines.append(f"- {link(rel, doc_page(cand['doc_id']), cand['title'] or cand['doc_id'])} ({cand['doc_type']}, {cand['authority']}, strength {cand['strength']})")
            for ev in cand["evidence"][:2]:
                lines.append(f"  - {md_escape(ev['anchor'])}: “{md_escape(ev['excerpt'])}”{' (verified)' if ev['verified'] else ''} [^cand]")
        if finding["observations"]:
            lines += ["", "## Observations", ""] + [f"- {md_escape(o)}" for o in finding["observations"]]
        if finding.get("decision"):
            d = finding["decision"]
            lines += ["", "## Owner decision", "", f"- {d['verdict']} by {d['by']} ({d['at']}): {md_escape(d['rationale'])} — **{d['state']}**"]
        lines += ["", "[^req]: The source document cited above.", "[^cand]: Excerpts quoted from the cited anchors of candidate documents."]
        sources = [{"id": "cand", "resource": "screening", "title": "screening excerpts"}]
        if finding.get("source"):
            sources.insert(0, {"id": "req", "resource": f"sha256:{finding['source']['sha256']}", "title": finding["authority"] or "source"})
        page(rel, {"type": "EHS Gap Finding", "title": finding["title"], "description": f"{finding['status']} — {finding['program_label']}",
                   "tags": [finding["status"], finding["basis"]], "status": "draft", "sources": sources, "x-ehs-id": finding["finding_id"]},
             "\n".join(lines))

    # ---- programs and functions
    for subject in model.subjects() + [None]:
        rel = program_page(subject)
        docs = sorted(docs_by_subject.get(subject, []), key=lambda d: (d["doc_type"], d["title"] or ""))
        lines = [f"# {subject_label(subject)}", ""]
        sections = [
            ("Corporate direction", [d for d in docs if d["authority"] == "corporate"]),
            ("Local implementation candidates", [d for d in docs if d["authority"] != "corporate" and d["doc_type"] in ("procedure", "plan", "standard", "policy")]),
            ("Blank forms and templates", [d for d in docs if d["doc_type"] == "form"]),
            ("Completed records and correspondence", [d for d in docs if d["doc_type"] in ("record", "correspondence")]),
            ("Personal working copies", [d for d in docs if "my_documents" in d["roles"]]),
            ("Other references", [d for d in docs if d["doc_type"] in ("reference", "regulation", "permit", "assessment", "training", "minutes")]),
        ]
        for heading, items in sections:
            lines += [f"## {heading}", ""]
            lines += [f"- {link(rel, doc_page(d['doc_id']), d['title'] or d['doc_id'])}" for d in items[:200]] or ["- None located."]
            if len(items) > 200:
                lines.append(f"- … and {len(items) - 200} more (see the dashboard).")
            lines.append("")
        lines += ["## Findings", ""]
        lines += [f"- {link(rel, finding_page(f['finding_id']), f['title'])} — {f['status']}" for f in findings_by_program.get(subject, [])] or ["- None."]
        if iso_for(subject):
            lines += ["", "## ISO clause mapping (metadata)", "", "- " + ", ".join(iso_for(subject))]
        page(rel, {"type": "EHS Program", "title": subject_label(subject), "x-ehs-iso": iso_for(subject), "description": f"{len(docs)} documents, {len(findings_by_program.get(subject, []))} findings",
                   "sources": [{"id": "inv", "resource": "inventory", "title": "run inventory"}]}, "\n".join(lines))

    # ---- My Documents
    rel = f"{WIKI}/My Documents.md"
    personal = [o for o in model.occurrences if any(r.startswith("my_documents@") for r in o["roles"])]
    lines = ["# My Documents", "", "Every item from the designated personal working roots, in its original hierarchy. Working origin establishes neither authorship nor approval.", ""]
    last_dir = None
    for occ in sorted(personal, key=lambda o: (o["relpath"], o["member_path"] or "")):
        directory = os.path.dirname(occ["relpath"]) or "."
        if directory != last_dir:
            lines += ["", f"### {md_escape(occ['root'])}/{md_escape(directory)}", ""]
            last_dir = directory
        doc_id = model.by_sha.get(occ["sha256"] or "")
        elsewhere = ""
        if doc_id:
            others = [o for o in model.docs[doc_id]["occurrences"] if not any(r.startswith("my_documents@") for r in o["roles"])]
            if others:
                elsewhere = f" — exact match elsewhere: {len(others)} ({', '.join(md_escape(o['root'] + '/' + o['relpath']) for o in others[:3])})"
        name = md_escape(os.path.basename(occ["relpath"]) + (f" ! {occ['member_path']}" if occ["member_path"] else ""))
        target = f" → {link(rel, doc_page(doc_id), 'document page')}" if doc_id else f" ({occ['reason']})"
        staged = f" · [staged copy]({relpath_link(rel, occ['dest'])})" if occ["dest"] else ""
        lines.append(f"- {name}{target}{staged}{elsewhere}")
    for r in [r for r in model.relations if r["kind"] in ("possible_predecessor", "possible_successor", "related_version_order_unknown")]:
        lines.append(f"- Version link: {link(rel, doc_page(r['a_doc']), model.docs[r['a_doc']]['title'] or r['a_doc'])} {r['kind']} {link(rel, doc_page(r['b_doc']), model.docs[r['b_doc']]['title'] or r['b_doc'])} — {md_escape(r['evidence'])}")
    page(rel, {"type": "Personal Working Index", "title": "My Documents", "description": f"{len(personal)} personal working items",
               "sources": [{"id": "inv", "resource": "inventory", "title": "run inventory"}]}, "\n".join(lines))

    # ---- review queue
    rel = f"{WIKI}/Review Queue.md"
    lines = ["# Review queue", "", "## Highest-impact questions", ""]
    lines += [f"- ({q['impact']}) {md_escape(q['text'])}" for q in model.questions] or ["- None."]
    lines += ["", "## Findings needing review", ""]
    for f in model.findings:
        if f["status"] in ("possible_match", "search_incomplete", "applicability_unresolved") or (f.get("decision") or {}).get("state") == "reconsider":
            lines.append(f"- {link(rel, finding_page(f['finding_id']), f['title'])} — {f['status']}")
    lines += ["", "## Low-confidence classification", ""]
    for d in sorted(model.docs.values(), key=lambda d: d["confidence"] or 0):
        if (d["confidence"] or 0) < 0.5 or d["title_conflict"]:
            lines.append(f"- {link(rel, doc_page(d['doc_id']), d['title'] or d['doc_id'])} — confidence {d['confidence']}, AI {d['ai_status']}")
    page(rel, {"type": "Review Queue", "title": "Review queue", "description": "questions, findings and classifications awaiting an owner",
               "sources": [{"id": "run", "resource": "run", "title": "this run"}]}, "\n".join(lines))

    # ---- start page
    rel = f"{WIKI}/Start Here.md"
    counts = defaultdict(int)
    for f in model.findings:
        counts[f["status"]] += 1
    lines = [f"# {md_escape(site.get('name', 'EHS collection'))}", "",
             "Start with a program, then open its documents, forms, records and findings. Findings concern documentation coverage and do not establish regulatory compliance.", "",
             f"- Documents visible: {len(model.docs)}; withheld by access restriction: {model.withheld_docs}",
             f"- Findings: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())),
             f"- {link(rel, WIKI + '/My Documents.md', 'My Documents')} · {link(rel, WIKI + '/Review Queue.md', 'Review queue')} · [Dashboard]({relpath_link(rel, 'dashboard/index.html')}) · [Document navigator]({relpath_link(rel, 'navigator/index.html')})",
             "", "## Programs and functions", ""]
    for subject in model.subjects() + [None]:
        n = len(docs_by_subject.get(subject, []))
        lines.append(f"- {link(rel, program_page(subject), subject_label(subject))} — {n} documents, {len(findings_by_program.get(subject, []))} findings")
    if changes:
        lines += ["", "## Changes since the last accepted release", ""]
        lines += [f"- {md_escape(c['event'])}: {md_escape(c.get('path') or c.get('sha256', ''))}" for c in changes[:50]]
    page(rel, {"type": "Dashboard", "title": "Start here", "description": "entry point to the staged EHS collection",
               "sources": [{"id": "run", "resource": "run", "title": "this run"}]}, "\n".join(lines))

    # ---- indexes and log (reserved files)
    root_index = frontmatter({"okf_version": "0.3", "title": f"{site.get('name', 'EHS')} documentation wiki",
                              "description": "Staged EHS document collection: programs, documents, families, expected components and findings.",
                              "x-ehs-run": run}) + "\n# Contents\n\n"
    root_index += f"* [Start here]({link_target('Start Here.md')}) - entry point\n"
    root_index += f"* [My Documents]({link_target('My Documents.md')}) - personal working index\n"
    root_index += f"* [Review queue]({link_target('Review Queue.md')}) - open questions\n"
    for folder, title in (("programs", "Programs and functions"), ("findings", "Findings"), ("families", "Families"), ("documents", "Documents")):
        root_index += f"* [{title}]({folder}/index.md) - {title.lower()}\n"
    pages[f"{WIKI}/index.md"] = root_index
    for folder in ("programs", "findings", "families", "documents"):
        entries = sorted(p for p in pages if p.startswith(f"{WIKI}/{folder}/"))
        body = f"# {folder.title()}\n\n"
        for p in entries:
            title = re.search(r'^title: (".*")$', pages[p], re.M)
            label = json.loads(title.group(1)) if title else os.path.basename(p)
            desc = re.search(r'^description: (".*")$', pages[p], re.M)
            body += f"* [{md_escape(label)}]({link_target(os.path.basename(p))}) - {md_escape(json.loads(desc.group(1)) if desc else '')}\n"
        pages[f"{WIKI}/{folder}/index.md"] = body
    log_lines = ["# Change log", "", f"## {now[:10]}", "", f"**Update** Candidate {run} generated; {len(model.docs)} documents, {len(model.findings)} findings."]
    for c in changes[:200]:
        log_lines.append(f"- {md_escape(c['event'])}: {md_escape(c.get('path') or c.get('sha256', ''))}")
    pages[f"{WIKI}/log.md"] = "\n".join(log_lines) + "\n"

    # ---- carry owner-authored pages forward
    carried = 0
    if master_wiki is not None:
        for path in master_wiki.rglob("*.md"):
            rel = path.relative_to(master_wiki.parent).as_posix()
            if rel in pages:
                continue
            text = path.read_text(encoding="utf-8")
            if "x-ehs-generated: true" in text:
                continue  # a generated page no longer produced: dropped, e.g. a resolved finding
            pages[rel] = text
            carried += 1
    for rel, text in pages.items():
        write_text_atomic(candidate / rel, text)
    return {"pages": len(pages), "carried_owner_pages": carried}


LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")


def quality_check(candidate: Path) -> dict:
    """Broken links, orphan pages, unsupported claims and stale pages in the bundle."""
    wiki = candidate / WIKI
    pages = {p.relative_to(candidate).as_posix(): p.read_text(encoding="utf-8") for p in wiki.rglob("*.md")}
    inbound = defaultdict(int)
    broken, unsupported, stale = [], [], []
    from urllib.parse import unquote

    for rel, text in pages.items():
        base = os.path.dirname(rel)
        for target in LINK.findall(text):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
                continue
            resolved = os.path.normpath(os.path.join(base, unquote(target.split("#")[0]))).replace("\\", "/")
            if not (candidate / resolved).exists():
                broken.append({"page": rel, "target": target})
            elif resolved in pages:
                inbound[resolved] += 1
        if "type: \"EHS Gap Finding\"" in text or "type: \"EHS Document\"" in text:
            ids = set(re.findall(r'id: "([^"]+)"', text.split("---", 2)[1]))
            for label in re.findall(r"\[\^([^\]]+)\](?!:)", text):
                if label not in ids:
                    unsupported.append({"page": rel, "footnote": label})
        match = re.search(r'^stale_after: "(.*)"$', text, re.M)
        if match and clock.is_stale(match.group(1)) is not False:
            stale.append(rel)
    reserved = {"index.md", "log.md"}
    orphans = sorted(r for r in pages if os.path.basename(r) not in reserved and inbound[r] == 0 and r != f"{WIKI}/Start Here.md")
    return {"pages": len(pages), "broken_links": broken, "orphans": orphans, "unsupported_claims": unsupported, "stale": stale}
