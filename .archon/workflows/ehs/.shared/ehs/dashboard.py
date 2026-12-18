"""Offline interactive dashboard and document navigator: one folder, no CDN, no telemetry.

Program detail data is split into per-program script files loaded on demand, so
a 15,000-document collection opens at program level without loading everything.
Script files (not fetch) keep it working from file:// URLs.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from . import clock
from .classify import subject_label
from .model import Model
from .util import link_target, relpath_link, write_text_atomic

STATUS_ORDER = ["located", "partial_topic_coverage", "corporate_only", "possible_match", "not_located", "search_incomplete", "applicability_unresolved"]
COMPONENTS = ["procedure", "plan", "form", "record"]


def _js(name: str, payload) -> str:
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")
    return f"window.EHS = window.EHS || {{}}; window.EHS[{json.dumps(name)}] = {data};\n"


def summary(model: Model, metrics: dict, site: dict) -> dict:
    docs = list(model.docs.values())
    by_subject = defaultdict(list)
    for d in docs:
        by_subject[d["subject"] or "unclassified"].append(d)
    findings_by_subject = defaultdict(list)
    for f in model.findings:
        findings_by_subject[f["program"]].append(f)
    programs = []
    for subject in sorted(set(by_subject) | set(findings_by_subject), key=lambda s: subject_label(None if s == "unclassified" else s)):
        items = by_subject.get(subject, [])
        f_items = findings_by_subject.get(subject, [])
        readiness = {}
        for comp in COMPONENTS:
            relevant = [f for f in f_items if f["kind"] == comp]
            readiness[comp] = {"denominator": len(relevant), **{s: sum(1 for f in relevant if f["status"] == s) for s in STATUS_ORDER}}
        programs.append({
            "key": subject, "label": subject_label(None if subject == "unclassified" else subject),
            "documents": len(items), "corporate": sum(d["authority"] == "corporate" for d in items),
            "forms": sum(d["doc_type"] == "form" for d in items), "records": sum(d["doc_type"] in ("record", "correspondence") for d in items),
            "working": sum("my_documents" in d["roles"] for d in items), "findings": len(f_items),
            "status": dict(Counter(f["status"] for f in f_items)), "readiness": readiness,
        })
    ages = Counter((d["content_date"] or "unknown")[:4] if d["content_date"] else "unknown" for d in docs)
    orphans = [d["doc_id"] for d in docs if not d["family"] and not any(d["doc_id"] in (r["a_doc"], r["b_doc"]) for r in model.relations) and not d["subject"]]
    return {
        "site": {"name": site.get("name", ""), "jurisdictions": site.get("jurisdictions", [])},
        "run_id": model.run_id, "generated_at": clock.now_iso(), "programs": programs,
        "totals": {"documents": len(docs), "occurrences": len(model.occurrences), "withheld_documents": model.withheld_docs,
                   "withheld_occurrences": model.withheld_occurrences, "findings": len(model.findings), "families": len(model.families),
                   "unextracted": len(model.unextracted)},
        "status_counts": dict(Counter(f["status"] for f in model.findings)),
        "ages": dict(sorted(ages.items())), "orphans": len(orphans),
        "duplicate_clusters": sum(1 for d in docs if len(d["occurrences"]) > 1),
        "metrics": metrics.get("checks", []),
        "questions": [{"text": q["text"], "impact": q["impact"], "kind": q["kind"]} for q in model.questions[:20]],
    }


def program_detail(model: Model, subject: str, from_file: str) -> dict:
    key = None if subject == "unclassified" else subject
    docs = [d for d in model.docs.values() if d["subject"] == key]
    ids = {d["doc_id"] for d in docs}

    def doc_row(d: dict) -> dict:
        dest = d["placements"][0]["dest"] if d["placements"] else None
        return {
            "id": d["doc_id"], "title": d["title"] or d["doc_id"], "type": d["doc_type"], "authority": d["authority"],
            "lifecycle": d["lifecycle"], "confidence": d["confidence"], "date": d["content_date"] or "", "rev": d["revision"] or "",
            "signed": d["signed"], "roles": d["roles"], "family": d["family"] or "", "copies": len(d["occurrences"]),
            "href": relpath_link(from_file, dest) if dest else "", "wiki": relpath_link(from_file, f"wiki/documents/{d['doc_id']}.md"),
            "sources": [f"{o['root']}/{o['relpath']}" + (f" ! {o['member_path']}" if o["member_path"] else "") for o in d["occurrences"][:20]],
            "ai": d["ai_status"],
        }

    edges = [{"a": r["a_doc"], "b": r["b_doc"], "kind": r["kind"]} for r in model.relations if r["a_doc"] in ids or r["b_doc"] in ids]
    neighbours = {e["a"] for e in edges} | {e["b"] for e in edges}
    extra = [doc_row(model.docs[n]) for n in sorted(neighbours - ids) if n in model.docs]
    findings = []
    for f in model.findings:
        if f["program"] != key:
            continue
        best = f["candidates"][0] if f["candidates"] else None
        findings.append({
            "id": f["finding_id"], "title": f["title"], "status": f["status"], "kind": f["kind"], "basis": f["basis"],
            "applicability": f["applicability"], "destination": f["destination"], "observations": f["observations"],
            "best": {"id": best["doc_id"], "title": best["title"]} if best else None,
            "wiki": relpath_link(from_file, f"wiki/findings/{f['finding_id']}.md"), "decision": (f.get("decision") or {}).get("state", ""),
        })
    deps = [{"doc": d["doc_id"], "target": d["target"], "kind": d["kind"], "status": d["status"]} for d in model.dependencies if d["doc_id"] in ids]
    return {"key": subject, "label": subject_label(key), "docs": [doc_row(d) for d in docs], "neighbours": extra,
            "edges": edges, "findings": findings, "dependencies": deps}


def walkthrough(model: Model, from_file: str) -> dict | None:
    """Pick one real document with several source occurrences and a linked finding."""
    best = None
    for doc in model.docs.values():
        if len(doc["occurrences"]) < 2 or not doc["placements"]:
            continue
        finding = next((f for f in model.findings if any(c["doc_id"] == doc["doc_id"] for c in f["candidates"])), None)
        score = len(doc["occurrences"]) + (5 if finding else 0)
        if best is None or score > best[0]:
            best = (score, doc, finding)
    if best is None:
        return None
    _, doc, finding = best
    records = [model.docs[r["a_doc"] if r["b_doc"] == doc["doc_id"] else r["b_doc"]] for r in model.relations
               if doc["doc_id"] in (r["a_doc"], r["b_doc"]) and r["kind"] in ("attachment_of", "references", "site_implementation_candidate")]
    return {
        "doc": doc["title"] or doc["doc_id"], "doc_id": doc["doc_id"],
        "sources": [f"{o['root']}/{o['relpath']}" + (f" ! {o['member_path']}" if o["member_path"] else "") for o in doc["occurrences"][:12]],
        "source_count": len(doc["occurrences"]), "sha": doc["sha256"][:12],
        "copy": doc["placements"][0]["dest"], "program": doc["subject_label"],
        "linked": [r["title"] or r["doc_id"] for r in records[:5]],
        "finding": {"title": finding["title"], "status": finding["status"]} if finding else None,
        "href": relpath_link(from_file, doc["placements"][0]["dest"]),
    }


def build(model: Model, candidate: Path, metrics: dict, site: dict) -> dict:
    out = candidate / "dashboard"
    index = "dashboard/index.html"
    data = summary(model, metrics, site)
    data["walkthrough"] = walkthrough(model, index)
    write_text_atomic(out / "data" / "summary.js", _js("summary", data))
    keys = [p["key"] for p in data["programs"]]
    for n, key in enumerate(keys):
        write_text_atomic(out / "data" / f"program-{n}.js", _js(f"program:{key}", program_detail(model, key, index)))
    data_files = {key: f"data/program-{n}.js" for n, key in enumerate(keys)}
    write_text_atomic(out / "data" / "files.js", _js("files", data_files))
    write_text_atomic(out / "index.html", (Path(__file__).parent / "data" / "dashboard.html").read_text(encoding="utf-8"))
    nav = {d["doc_id"]: {"title": d["title"], "paths": [p["dest"] for p in d["placements"]]} for d in model.docs.values()}
    write_text_atomic(candidate / "navigator" / "documents.json", json.dumps(nav, indent=1, sort_keys=True, ensure_ascii=False))
    hrefs = {k: {"title": v["title"], "hrefs": ["../" + link_target(p) for p in v["paths"]]} for k, v in nav.items()}
    write_text_atomic(candidate / "navigator" / "documents.js", _js("navigator", hrefs))
    write_text_atomic(candidate / "navigator" / "index.html", NAVIGATOR_HTML)
    return {"programs": len(keys), "documents": len(model.docs)}


NAVIGATOR_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Document navigator</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'">
<style>body{font:15px system-ui,sans-serif;margin:2rem;max-width:60rem}input{font:inherit;padding:.4rem;width:24rem}li{margin:.3rem 0}</style>
</head><body><h1>Document navigator</h1>
<p>Map a stable document id (for example <code>doc-0123456789ab</code>) to its staged binary.</p>
<label for="q">Document id or title</label> <input id="q" autocomplete="off">
<ul id="out" aria-live="polite"></ul>
<script src="documents.js"></script>
<script>
const nav = (window.EHS||{}).navigator||{}; const out=document.getElementById('out');
function show(){const q=document.getElementById('q').value.trim().toLowerCase(); out.textContent='';
 if(!q)return; let n=0; for(const [id,v] of Object.entries(nav)){ if(n>=50)break;
  if(id.includes(q)||(v.title||'').toLowerCase().includes(q)){ n++; const li=document.createElement('li');
   li.append(id+' — '+(v.title||'')+' '); for(const h of v.hrefs){const a=document.createElement('a'); a.href=h; a.textContent='open'; li.append(a,' ');} out.append(li);} }
 if(!n){const li=document.createElement('li'); li.textContent='No match.'; out.append(li);} }
document.getElementById('q').addEventListener('input',show);
const id=new URLSearchParams(location.search).get('id'); if(id){document.getElementById('q').value=id; show();}
</script></body></html>
"""
