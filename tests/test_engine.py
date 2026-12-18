"""Deterministic tests of the EHS engine against the synthetic corpus. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SHARED = REPO / ".archon" / "workflows" / "ehs" / ".shared"
sys.path.insert(0, str(SHARED))
sys.path.insert(0, str(HERE))

import synth  # noqa: E402
from ehs import ai, db, decisions, extract, mcp, pipeline, query, release, util, wiki  # noqa: E402
from ehs.config import ConfigError, load, translate_path  # noqa: E402
from ehs.model import load as load_model  # noqa: E402

CLI = SHARED / "ehs_cli.py"


def fresh(inaccessible: bool = False) -> dict:
    base = Path(tempfile.mkdtemp(prefix="ehs-test-"))
    info = synth.build(base, inaccessible=inaccessible)
    info["cfg"] = load(info["config"])
    return info


def cleanup(info: dict) -> None:
    synth.unblock(info)
    shutil.rmtree(info["base"], ignore_errors=True)


def run(info: dict) -> str:
    result = pipeline.run_all(str(info["config"]))
    return result["run_id"]


def conn_for(info: dict):
    return db.connect(info["cfg"].state)


def digest(info: dict, run_id: str) -> str:
    return (info["cfg"].staging / f"{run_id}.digest.txt").read_text().strip()


def set_config(info: dict, old: str, new: str) -> None:
    text = info["config"].read_text(encoding="utf-8")
    assert old in text, old
    info["config"].write_text(text.replace(old, new), encoding="utf-8")
    info["cfg"] = load(info["config"])


class Corpus(unittest.TestCase):
    """One full offline run shared by the read-only checks."""

    @classmethod
    def setUpClass(cls):
        cls.info = fresh(inaccessible=True)
        cls.run_id = run(cls.info)
        cls.conn = conn_for(cls.info)
        cls.model = load_model(cls.conn, cls.run_id, ("general",))
        cls.candidate = cls.info["cfg"].staging / cls.run_id

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cleanup(cls.info)

    def doc_by_name(self, name: str) -> dict:
        for doc in self.model.docs.values():
            if any(o["name"] == name for o in doc["occurrences"]):
                return doc
        self.fail(f"no document named {name}")

    def finding(self, needle: str) -> dict:
        for f in self.model.findings:
            if needle.lower() in f["title"].lower():
                return f
        self.fail(f"no finding containing {needle}")

    # --- inventory, copies, accountability
    def test_twelve_identical_occurrences_one_copy(self):
        doc = self.doc_by_name("HazCom Program.pdf")
        self.assertEqual(len(doc["occurrences"]), 12)
        self.assertEqual(len(doc["placements"]), 1)
        self.assertTrue(any(o["root"] == "mydocs" for o in doc["occurrences"]))
        reasons = {o["reason"] for o in doc["occurrences"]}
        self.assertEqual(reasons, {"placed", "exact_duplicate_same_boundary"})
        self.assertNotIn("/Working/", doc["placements"][0]["dest"], "shared content is not a personal draft")

    def test_every_occurrence_accounted_and_verified(self):
        checks = {c["name"]: c for c in json.loads((self.candidate / "receipt.json").read_text())["metrics"]["checks"]}
        for name in ("file occurrences accounted for", "staged copies hash-verified", "staged copies traceable to sources",
                     "source modifications", "silent extraction failures", "redundant exact copies within an access boundary",
                     "broken generated internal links", "automatically approved AI findings"):
            self.assertEqual(checks[name]["result"], "pass", name)
        self.assertEqual(checks["lost owner decisions"]["result"], "unknown", "an empty check cannot pass")
        self.assertGreater(checks["file occurrences accounted for"]["denominator"], 40)

    def test_inaccessible_folder_reported_and_scan_incomplete(self):
        errors = db.rows(self.conn, "SELECT * FROM enum_errors WHERE run_id=?", (self.run_id,))
        self.assertTrue(any("no access" in e["relpath"] for e in errors))
        receipt = json.loads((self.candidate / "receipt.json").read_text())
        self.assertEqual(receipt["metrics"]["scan_completeness"]["status"], "incomplete")
        self.assertEqual(receipt["status"], "partial")
        self.assertIn("Folders that could not be listed", (self.candidate / "reports" / "exceptions.md").read_text(encoding="utf-8"))

    def test_attachment_deduplicated_across_email_archive_and_folder(self):
        form = self.doc_by_name("Forklift Pre-Shift Checklist.docx")
        kinds = sorted(o["kind"] for o in form["occurrences"])
        self.assertIn("attachment", kinds)
        self.assertIn("file", kinds)  # Safety/Forms/Inspection.docx holds the same bytes
        self.assertEqual(len(form["placements"]), 1)
        self.assertGreaterEqual(len(form["occurrences"]), 3)

    def test_saved_email_navigates_to_separately_filed_blank_form(self):
        mail = self.doc_by_name("Forklift inspections going forward.eml")
        self.assertEqual(mail["doc_type"], "correspondence")
        self.assertIn("/Records/", mail["placements"][0]["dest"])
        form = self.doc_by_name("Forklift Pre-Shift Checklist.docx")
        self.assertTrue(any(r["kind"] == "attachment_of" and r["a_doc"] == form["doc_id"] and r["b_doc"] == mail["doc_id"] for r in self.model.relations))
        self.assertIn("/Templates/", form["placements"][0]["dest"])
        page = (self.candidate / "wiki" / "documents" / f"{mail['doc_id']}.md").read_text(encoding="utf-8")
        self.assertIn(form["doc_id"], page)

    def test_outlook_msg_is_a_dated_record_with_attachments_filed_separately(self):
        mail = self.doc_by_name("Visitor orientation form.msg")
        self.assertEqual(mail["doc_type"], "correspondence")
        self.assertEqual(mail["extraction"], "complete")
        self.assertIn("/Records/", mail["placements"][0]["dest"])
        self.assertIn("/2024/", mail["placements"][0]["dest"], "the year comes from the message's submit time")
        anchors = {s["anchor"] for s in extract.segments_for(self.conn, mail["sha256"])}
        self.assertTrue(any(a.startswith("embedded message 1") for a in anchors), anchors)
        form = self.doc_by_name("Visitor Safety Orientation Sign-In VS-02.docx")
        self.assertTrue(any(r["kind"] == "attachment_of" and r["a_doc"] == form["doc_id"] and r["b_doc"] == mail["doc_id"] for r in self.model.relations))
        self.assertEqual(form["doc_type"], "form", "the attachment is classified on its own content")
        self.assertNotIn("/Records/", form["placements"][0]["dest"])

    def test_attachment_deduplicated_across_eml_msg_zip_and_folder(self):
        form = self.doc_by_name("Forklift Pre-Shift Checklist.docx")
        parents = {o["relpath"] for o in form["occurrences"] if o["kind"] == "attachment"}
        self.assertTrue(any(p.endswith(".msg") for p in parents), parents)
        self.assertTrue(any(p.endswith(".eml") for p in parents), parents)
        self.assertEqual(len(form["placements"]), 1, "one physical copy for every occurrence in one access boundary")

    def test_legacy_office_files_are_read_not_just_staged(self):
        for name, needle in (("Hot Work 2009.doc", "fire watch shall remain for 60 minutes"),
                             ("Extinguisher Log 2011.xls", "B5=6.5"),
                             ("Forklift Refresher.ppt", "tag out a failed truck")):
            doc = self.doc_by_name(name)
            self.assertEqual(doc["extraction"], "complete", name)
            self.assertIn(needle, extract.text_for(self.conn, doc["sha256"]), name)
        broken = self.doc_by_name("Old Procedure.doc")
        self.assertEqual(broken["extraction"], "failed")
        codes = [r["code"] for r in db.rows(self.conn, "SELECT code FROM exceptions WHERE run_id=? AND subject=?", (self.run_id, broken["sha256"]))]
        self.assertIn("corrupt", codes)

    def test_near_matches_revisions_and_signed_variants_kept_apart(self):
        kinds = {r["kind"] for r in self.model.relations}
        self.assertTrue({"near_match", "revision_candidate", "signed_variant", "format_pair"} <= kinds, kinds)
        hot = [d for d in self.model.docs.values() if (d["title"] or "").startswith("Hot Work Permit Procedure")]
        self.assertEqual(len(hot), 4, "docx, signed docx, pdf and the 2009 legacy .doc stay four documents")
        self.assertEqual(len({d["placements"][0]["dest"] for d in hot}), 4)
        family = [d for d in hot if d.get("family")]
        self.assertEqual(len(family), 3, "the 2009 .doc says 60 minutes, not 30: different content, not a family member")
        self.assertEqual(len({d["family"] for d in family}), 1)
        self.assertTrue(all(d["placements"][0]["naming"] == "original" for d in family), "family members keep original names")

    def test_duplicate_filenames_both_staged(self):
        names = [d for d in self.model.docs.values() if "Inspection.docx" in d["names"]]
        self.assertEqual(len(names), 2)
        self.assertEqual(len({d["placements"][0]["dest"] for d in names}), 2)

    def test_linked_workbook_kept_together_and_broken_link_flagged(self):
        calc = self.doc_by_name("Emissions Calculator.xlsx")
        rates = self.doc_by_name("Rates.xlsx")
        self.assertEqual(Path(calc["placements"][0]["dest"]).parent, Path(rates["placements"][0]["dest"]).parent)
        self.assertTrue(calc["placements"][0]["dest"].endswith("/Emissions Calculator.xlsx"))
        statuses = {d["target"]: d["status"] for d in self.model.dependencies if d["kind"] == "workbook_link"}
        self.assertEqual(statuses.get("Missing Stack Data.xlsx"), "broken")
        self.assertEqual(statuses.get("Rates.xlsx"), "resolved")

    def test_misleading_title_classified_by_content(self):
        doc = self.doc_by_name("Forklift Inspection.docx")
        self.assertEqual(doc["subject"], "lockout-tagout")
        self.assertEqual(doc["title_conflict"], 1)
        self.assertTrue(doc["placements"][0]["dest"].endswith("Forklift Inspection.docx"), "conflicting identity keeps the original name")

    def test_ocr_failure_is_an_explicit_exception(self):
        scan = self.doc_by_name("Confined Space Entry Permit scan.pdf")
        self.assertEqual(scan["extraction"], "failed")
        codes = [r["code"] for r in db.rows(self.conn, "SELECT code FROM exceptions WHERE run_id=? AND subject=?", (self.run_id, scan["sha256"]))]
        self.assertIn("ocr_required", codes)
        mixed = self.doc_by_name("Confined Space Program.pdf")
        self.assertEqual(mixed["extraction"], "partial")

    def test_quote_belongs_to_cited_page(self):
        doc = self.doc_by_name("Confined Space Program.pdf")
        quote = "confined space entry permit is completed before each entry"
        self.assertTrue(extract.quote_belongs(self.conn, doc["sha256"], "page 3", quote))
        self.assertFalse(extract.quote_belongs(self.conn, doc["sha256"], "page 1", quote))
        for f in self.model.findings:
            for cand in f["candidates"]:
                for ev in cand["evidence"]:
                    self.assertTrue(ev["verified"], f"excerpt not found at its anchor: {ev}")

    def test_malicious_instructions_are_data(self):
        doc = self.doc_by_name("Readme for auditors.txt")
        self.assertNotEqual(doc["ai_status"], "approved")
        codes = [r["code"] for r in db.rows(self.conn, "SELECT code FROM exceptions WHERE run_id=? AND subject=?", (self.run_id, doc["sha256"]))]
        self.assertIn("instruction_text_ignored", codes)

    def test_gap_statuses(self):
        self.assertEqual(self.finding("hearing conservation program procedure")["status"], "corporate_only")
        loto12 = self.finding("LOTO-12")
        self.assertEqual(loto12["status"], "not_located")
        self.assertTrue((self.candidate / loto12["notice"]).is_file())
        self.assertEqual(self.finding("Fall protection procedure")["status"], "partial_topic_coverage")
        self.assertEqual(self.finding("Confined space entry permit")["status"], "applicability_unresolved")
        self.assertEqual(self.finding("Audiometric testing records")["status"], "search_incomplete")
        self.assertEqual(self.finding("Forklift pre-shift inspection checklist")["status"], "located")
        self.assertFalse(any(f["title"].startswith("Spill prevention, control") for f in self.model.findings), "fact 'no' is not applicable")
        self.assertTrue(any("permit_required_confined_spaces" in q["text"] for q in self.model.questions))

    def test_restricted_content_never_in_general_views(self):
        for path in list((self.candidate / "wiki").rglob("*.md")) + list((self.candidate / "dashboard").rglob("*.js")) + list((self.candidate / "reports").rglob("*")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("123-45-6789", text, path)
            self.assertNotIn("Audiogram results", text, path)
            self.assertNotIn("Return to work note", text, path)
        self.assertTrue((self.candidate / "release" / "Restricted" / "restricted-medical" / "_index" / "inventory.csv").is_file())
        self.assertEqual(query.search(self.conn, self.model, "audiometric testing results"), [])
        hits = query.search(self.conn, self.model, "lockout")
        self.assertTrue(hits)

    def test_query_grants_cannot_widen_config(self):
        with self.assertRaises(query.QueryError):
            query.open_model(self.info["cfg"], self.conn, self.run_id, ("restricted-medical",))

    def test_mcp_disabled_by_default(self):
        with self.assertRaises(PermissionError):
            mcp.Adapter(self.info["cfg"])

    def test_wiki_is_okf_and_relocatable(self):
        index = (self.candidate / "wiki" / "index.md").read_text(encoding="utf-8")
        self.assertTrue(index.startswith('---\nokf_version: "0.3"\n'))
        for page in (self.candidate / "wiki").rglob("*.md"):
            text = page.read_text(encoding="utf-8")
            if page.name in ("index.md", "log.md"):
                self.assertTrue(page.parent.name == "wiki" or not text.startswith("---"), "subdirectory indexes carry no frontmatter")
                continue
            self.assertTrue(text.startswith("---\ntype: "), page)
            self.assertIn(wiki.NOTES_START, text)
        target = Path(tempfile.mkdtemp(prefix="ehs-reloc-")) / "Relocated copy ünïcode"
        try:
            shutil.copytree(self.candidate, target)
            quality = wiki.quality_check(target)
            self.assertEqual(quality["broken_links"], [])
            self.assertEqual(quality["unsupported_claims"], [])
            self.assertEqual(pipeline._check_dashboard_links(target), 0)
            self.assertTrue(any(" " in p.name for p in (target / "wiki").rglob("*.md")))
        finally:
            shutil.rmtree(target.parent, ignore_errors=True)

    def test_my_documents_view_lists_every_personal_item(self):
        page = (self.candidate / "wiki" / "My Documents.md").read_text(encoding="utf-8")
        self.assertIn("exact match elsewhere: 11", page)
        self.assertIn("Lockout Tagout Procedure Rev 4 DRAFT.docx", page)
        self.assertIn("possible\\_successor", page.replace("possible_successor", "possible\\_successor"))
        draft = self.doc_by_name("Lockout Tagout Procedure Rev 4 DRAFT.docx")
        self.assertIn("/Working/", draft["placements"][0]["dest"])

    def test_csv_reports_escape_formulas(self):
        self.assertEqual(util.csv_cell("=HYPERLINK(1)"), "'=HYPERLINK(1)")
        self.assertEqual(util.csv_cell("-2"), "'-2")
        self.assertEqual(util.csv_cell("plain"), "plain")

    def test_dashboard_is_offline(self):
        html = (self.candidate / "dashboard" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("http://", html.replace("http://www.w3.org/2000/svg", ""))
        self.assertNotIn("https://", html)
        self.assertTrue(list((self.candidate / "dashboard" / "data").glob("program-*.js")))

    def test_report_written_outside_candidate_only(self):
        out = self.info["base"] / "my-report.md"
        code = subprocess.run([sys.executable, str(CLI), "--config", str(self.info["config"]), "report", "open-gaps", "--out", str(out)],
                              capture_output=True, text=True)
        self.assertEqual(code.returncode, 0, code.stderr)
        text = out.read_text(encoding="utf-8")
        self.assertIn("[gap-", text)
        self.assertIn("corporate_only", text)
        inside = self.candidate / "x.md"
        code = subprocess.run([sys.executable, str(CLI), "--config", str(self.info["config"]), "report", "open-gaps", "--out", str(inside)],
                              capture_output=True, text=True)
        self.assertNotEqual(code.returncode, 0)
        self.assertFalse(inside.exists())


class Config(unittest.TestCase):
    def setUp(self):
        self.info = fresh()

    def tearDown(self):
        cleanup(self.info)

    def test_shipped_example_config_is_valid_and_describes_the_run_brief_site(self):
        import re

        text = (REPO / "examples" / "site-config.example.toml").read_text(encoding="utf-8")
        base = self.info["base"] / "example"
        text = text.replace("D:/EHS", base.as_posix())
        for path in re.findall(r'path = "([^"]+)"', text):
            Path(path).mkdir(parents=True, exist_ok=True)
        (base / "site.toml").write_text(text, encoding="utf-8")
        cfg = load(base / "site.toml")
        self.assertIn("Connecticut", cfg.site["name"])
        self.assertEqual(cfg.facts, {**{k: "unknown" for k in cfg.facts}, "employees_on_site": "yes"},
                         "only facts the brief states are yes; nothing inferred from the product")

    def test_overlap_rejected_both_directions(self):
        set_config_raw(self.info, 'staging = "out/staging"', 'staging = "inputs/legacy/staging"')
        with self.assertRaises(ConfigError) as ctx:
            load(self.info["config"])
        self.assertIn("overlaps", str(ctx.exception))

    def test_bad_values_fail_fast_with_one_list(self):
        set_config_raw(self.info, 'mode = "full"', 'mode = "fast"\npilot_limit = -4\nai_batch_size = "ten"')
        with self.assertRaises(ConfigError) as ctx:
            load(self.info["config"])
        self.assertGreaterEqual(len(ctx.exception.errors), 3)

    def test_state_inside_git_rejected(self):
        set_config_raw(self.info, 'state = "out/state"', f'state = "{(REPO / "tmp-state").as_posix()}"')
        with self.assertRaises(ConfigError) as ctx:
            load(self.info["config"])
        self.assertIn("Git", str(ctx.exception))

    def test_wsl_paths_translate(self):
        if os.name == "nt":
            self.assertEqual(translate_path("/mnt/e/Projects/x"), "E:/Projects/x")
        else:
            self.assertEqual(translate_path("E:\\Projects\\x"), "/mnt/e/Projects/x")

    def test_preflight_reports_errors_without_creating_a_run(self):
        set_config_raw(self.info, 'path = "inputs/legacy"', 'path = "inputs/missing-legacy"')
        result = pipeline.preflight(str(self.info["config"]))
        self.assertFalse(result["ok"])
        self.assertTrue(any("does not exist" in e for e in result["errors"]))


def set_config_raw(info: dict, old: str, new: str) -> None:
    text = info["config"].read_text(encoding="utf-8")
    assert old in text, old
    info["config"].write_text(text.replace(old, new), encoding="utf-8")


class Lifecycle(unittest.TestCase):
    """Reruns, owner decisions, Master edits, acceptance, rejection and recovery."""

    def setUp(self):
        self.info = fresh()
        self.cfg = self.info["cfg"]

    def tearDown(self):
        cleanup(self.info)

    def test_interrupted_resume_skips_finished_stages(self):
        pre = pipeline.preflight(str(self.info["config"]))
        run_id = pre["run_id"]
        for stage in ("inventory", "extract", "classify"):
            pipeline.run_stage(str(self.info["config"]), run_id, stage)
        set_config(self.info, 'mode = "full"', f'mode = "resume"\nresume_run_id = "{run_id}"')
        again = pipeline.run_all(str(self.info["config"]))
        self.assertEqual(again["run_id"], run_id)
        self.assertEqual(again["stages"]["inventory"]["status"], "skipped_complete")
        self.assertEqual(again["stages"]["extract"]["status"], "skipped_complete")
        self.assertIn(again["stages"]["publish"]["status"], ("candidate", "partial"))

    def test_unchanged_rerun_reuses_hashes_and_extraction(self):
        first = run(self.info)
        second = run(self.info)
        conn = conn_for(self.info)
        events = conn.execute("SELECT action, COUNT(*) FROM extract_events WHERE run_id=? GROUP BY action", (second,)).fetchall()
        self.assertEqual({r[0]: r[1] for r in events}.get("extracted", 0), 0)
        inv = json.loads(conn.execute("SELECT detail FROM stages WHERE run_id=? AND stage='inventory'", (second,)).fetchone()[0])
        self.assertEqual(inv["hash_reused"], inv["files"])
        checks = {c["name"]: c["result"] for c in json.loads((self.cfg.staging / second / "receipt.json").read_text())["metrics"]["checks"]}
        self.assertEqual(checks["unjustified unchanged-content reprocessing"], "pass")
        self.assertNotEqual(first, second)

    def test_personal_only_item_survives_disconnected_source(self):
        run_id = run(self.info)
        candidate = self.cfg.staging / run_id
        conn = conn_for(self.info)
        model = load_model(conn, run_id)
        draft = next(d for d in model.docs.values() if "Lockout Tagout Procedure Rev 4 DRAFT.docx" in d["names"])
        shutil.move(str(self.info["roots"]["mydocs"]), str(self.info["base"] / "unplugged"))
        staged = candidate / draft["placements"][0]["dest"]
        self.assertTrue(staged.is_file())
        self.assertEqual(util.hash_file(staged)[0], draft["sha256"])
        self.assertEqual(release.verify_candidate(candidate, digest(self.info, run_id)), [])
        page = (candidate / "wiki" / "documents" / f"{draft['doc_id']}.md").read_text(encoding="utf-8")
        self.assertIn(util.link_target(draft["placements"][0]["dest"]).split("/")[-1], page)

    def test_accept_edit_master_rerun_and_stale_acceptance(self):
        run1 = run(self.info)
        conn = conn_for(self.info)
        result = release.accept(self.cfg, conn, run1, digest(self.info, run1), "human:owner")
        self.assertTrue((self.cfg.accepted / run1 / "manifest.json").is_file())
        master = self.cfg.master
        self.assertTrue((master / "release").is_dir())
        self.assertIsNone(result["backup"])
        # owner edits a staged file, adds a file and annotates a wiki page
        edited = next((master / "release" / "Programs" / "Hot Work" / "Site").glob("*signed*.docx"))
        edited.write_bytes(edited.read_bytes() + b"owner edit")
        (master / "release" / "Programs" / "Hot Work" / "Site" / "Owner notes.txt").write_text("owner file", encoding="utf-8")
        start = master / "wiki" / "Start Here.md"
        start.write_text(start.read_text(encoding="utf-8").replace(wiki.NOTES_DEFAULT, "Owner annotation kept."), encoding="utf-8")
        removed = next((master / "release" / "Unclassified").glob("Photo of eyewash.jpg"))
        removed.unlink()
        run2 = run(self.info)
        cand2 = self.cfg.staging / run2
        self.assertEqual((cand2 / edited.relative_to(master)).read_bytes(), edited.read_bytes())
        self.assertTrue((cand2 / "release" / "Programs" / "Hot Work" / "Site" / "Owner notes.txt").is_file())
        self.assertIn("Owner annotation kept.", (cand2 / "wiki" / "Start Here.md").read_text(encoding="utf-8"))
        self.assertFalse((cand2 / "release" / "Unclassified" / "Photo of eyewash.jpg").exists(), "deleted items are not resurrected")
        changes = (cand2 / "reports" / "changes-since-accepted.md").read_text(encoding="utf-8")
        for event in ("master\\_edited", "master\\_new", "owner\\_deleted"):
            self.assertIn(event, changes)
        # stale acceptance: Master changes after the candidate was built
        (master / "release" / "late edit.txt").write_text("late", encoding="utf-8")
        conn = conn_for(self.info)
        with self.assertRaises(release.ReleaseError) as ctx:
            release.accept(self.cfg, conn, run2, digest(self.info, run2), "human:owner")
        self.assertIn("Master changed", str(ctx.exception))
        self.assertTrue((master / "release" / "late edit.txt").is_file(), "no edit lost")
        self.assertFalse((self.cfg.accepted / run2).exists())

    def test_incoming_not_double_counted_and_resolves_finding(self):
        run1 = run(self.info)
        conn = conn_for(self.info)
        release.accept(self.cfg, conn, run1, digest(self.info, run1), "human:owner")
        loto = next(f for f in load_model(conn, run1).findings if "LOTO-12" in f["title"])
        self.assertEqual(loto["status"], "not_located")
        incoming = self.info["roots"]["incoming"]
        (incoming / "LOTO-12 Periodic Inspection Form.docx").write_bytes(synth.docx([("h", "Form LOTO-12 Periodic Inspection of Energy Control"),
            "Procedure inspected: ________ Inspector: ________ Date: ________", "[ ] Employees interviewed [ ] Deviations corrected", "Signature: ________"]))
        shutil.copy(self.info["roots"]["legacy"] / "Safety" / "HazCom" / "HazCom Program.pdf", incoming / "HazCom again.pdf")
        run2 = run(self.info)
        conn = conn_for(self.info)
        model2 = load_model(conn, run2)
        resolved = next((f for f in model2.findings if f["finding_id"] == loto["finding_id"]), None)
        self.assertTrue(resolved is None or resolved["status"] in ("located", "possible_match"), resolved and resolved["status"])
        changes = (self.cfg.staging / run2 / "reports" / "changes-since-accepted.md").read_text(encoding="utf-8")
        self.assertIn(loto["finding_id"], changes)
        self.assertFalse((self.cfg.staging / run2 / loto["notice"]).exists(), "resolved notice removed")
        hazcom = [p for p in conn.execute("SELECT dest FROM placements WHERE run_id=? AND dest LIKE '%Hazard Communication Written Program%'", (run2,))]
        self.assertEqual(len(hazcom), 1, "an Incoming copy of known content gets no second placement")
        run3 = run(self.info)
        n2 = conn.execute("SELECT COUNT(*) FROM placements WHERE run_id=?", (run2,)).fetchone()[0]
        n3 = conn.execute("SELECT COUNT(*) FROM placements WHERE run_id=?", (run3,)).fetchone()[0]
        self.assertEqual(n2, n3)
        self.assertTrue((incoming / "HazCom again.pdf").is_file(), "Incoming is never consumed")

    def test_owner_decisions_persist_and_flag_changed_evidence(self):
        run1 = run(self.info)
        conn = conn_for(self.info)
        model = load_model(conn, run1)
        target = next(f for f in model.findings if f["title"] == "Chemical inventory list")
        corrections = self.info["base"] / "corrections.json"
        corrections.write_text(json.dumps({"decisions": [{"target": target["finding_id"], "verdict": "confirm_missing",
                                                          "rationale": "No chemical inventory exists yet.", "by": "human:owner"}]}), encoding="utf-8")
        fingerprints = {f["finding_id"]: f["fingerprint"] for f in model.findings}
        self.assertEqual(decisions.import_file(self.cfg, corrections, fingerprints)["imported"], 1)
        run2 = run(self.info)
        conn = conn_for(self.info)
        again = next(f for f in load_model(conn, run2).findings if f["finding_id"] == target["finding_id"])
        self.assertEqual(again["decision"]["state"], "reused")
        (self.info["roots"]["incoming"] / "Chemical Inventory 2025.xlsx").write_bytes(synth.xlsx([["Chemical inventory list"], ["Acetone", "55 gal"], ["Date: 2025-01-04", "Completed by: L. Park"]]))
        run3 = run(self.info)
        conn = conn_for(self.info)
        changed = next(f for f in load_model(conn, run3).findings if f["finding_id"] == target["finding_id"])
        self.assertEqual(changed["decision"]["state"], "reconsider")
        receipt = json.loads((self.cfg.staging / run3 / "receipt.json").read_text())
        self.assertEqual({c["name"]: c["result"] for c in receipt["metrics"]["checks"]}["lost owner decisions"], "pass")
        bad = self.cfg.staging / run3 / "reports" / "fake.json"
        bad.write_text(corrections.read_text(), encoding="utf-8")
        with self.assertRaises(decisions.DecisionError):
            decisions.import_file(self.cfg, bad, fingerprints)

    def test_reject_leaves_master_untouched(self):
        run1 = run(self.info)
        conn = conn_for(self.info)
        release.reject(self.cfg, conn, run1, "records layout needs another pass", "human:owner")
        self.assertFalse(self.cfg.master.exists())
        self.assertEqual(conn.execute("SELECT status FROM runs WHERE run_id=?", (run1,)).fetchone()[0], "rejected")
        with self.assertRaises(release.ReleaseError):
            release.accept(self.cfg, conn, run1, digest(self.info, run1), "human:owner")

    def test_tampered_candidate_refused(self):
        run1 = run(self.info)
        candidate = self.cfg.staging / run1
        target = next((candidate / "release" / "Programs").rglob("*.docx"))
        target.write_bytes(target.read_bytes() + b"tamper")
        conn = conn_for(self.info)
        with self.assertRaises(release.ReleaseError) as ctx:
            release.accept(self.cfg, conn, run1, digest(self.info, run1), "human:owner")
        self.assertIn("changed file", str(ctx.exception))
        self.assertFalse(self.cfg.master.exists())
        with self.assertRaises(release.ReleaseError):
            release.accept(self.cfg, conn, run1, "0" * 64, "human:owner")

    def test_recovery_after_promotion_failure(self):
        run1 = run(self.info)
        conn = conn_for(self.info)
        release.accept(self.cfg, conn, run1, digest(self.info, run1), "human:owner")
        before = sorted(p.relative_to(self.cfg.master).as_posix() for p in self.cfg.master.rglob("*"))
        run2 = run(self.info)
        conn = conn_for(self.info)
        os.environ["EHS_TEST_FAIL_PROMOTION"] = "after_backup"
        try:
            with self.assertRaises(release.ReleaseError):
                release.accept(self.cfg, conn, run2, digest(self.info, run2), "human:owner")
        finally:
            del os.environ["EHS_TEST_FAIL_PROMOTION"]
        self.assertFalse(self.cfg.master.exists(), "the injected failure left Master moved aside")
        with self.assertRaises(release.ReleaseError):
            release.accept(self.cfg, conn, run2, digest(self.info, run2), "human:owner")
        result = release.recover(self.cfg, conn)
        self.assertEqual(result["action"], "restored previous master")
        after = sorted(p.relative_to(self.cfg.master).as_posix() for p in self.cfg.master.rglob("*"))
        self.assertEqual(before, after)
        self.assertFalse((self.cfg.accepted / run2).exists())
        pointer = json.loads((self.cfg.accepted / "CURRENT.json").read_text())
        self.assertEqual(pointer["run_id"], run1)
        self.assertTrue(release.accept(self.cfg, conn, run2, digest(self.info, run2), "human:owner")["backup"])


class AIAndMCP(unittest.TestCase):
    def setUp(self):
        self.info = fresh()

    def tearDown(self):
        cleanup(self.info)

    def test_ai_batches_are_bounded_validated_and_never_approve(self):
        set_config(self.info, 'hosted_ai = "off"', 'hosted_ai = "approved"\nai_provider = "test-double"\nai_permitted_classes = ["general"]\nai_batch_size = 3\nai_max_items = 4')
        cfg = self.info["cfg"]
        pre = pipeline.preflight(str(self.info["config"]))
        run_id = pre["run_id"]
        for stage in ("inventory", "extract", "classify"):
            pipeline.run_stage(str(self.info["config"]), run_id, stage)
        conn = conn_for(self.info)
        batch = ai.next_batch(cfg, conn, run_id)
        self.assertLessEqual(len(batch["items"]), 3)
        for item in batch["items"]:
            self.assertNotIn("123-45-6789", json.dumps(item))
        answer = self.info["base"] / "answer.json"
        answer.write_text(json.dumps({"results": [{"item_id": batch["items"][0]["item_id"], "subject": "not-a-subject", "doc_type": "form", "confidence": 2, "reason": "x"}]}))
        with self.assertRaises(ai.AIError):
            ai.submit(cfg, conn, run_id, batch["batch_id"], answer)
        answer.write_text(json.dumps({"results": [{"item_id": i["item_id"], "subject": None, "doc_type": "reference", "confidence": 0.4, "reason": "unclear excerpt"} for i in batch["items"]]}))
        ai.submit(cfg, conn, run_id, batch["batch_id"], answer)
        second = ai.next_batch(cfg, conn, run_id)
        self.assertLessEqual(len(second["items"]), 1, "usage cap of 4 items holds")
        for stage in pipeline.STAGES[3:]:
            pipeline.run_stage(str(self.info["config"]), run_id, stage)
        approved = conn.execute("SELECT COUNT(*) FROM docs WHERE run_id=? AND ai_status='approved'", (run_id,)).fetchone()[0]
        self.assertEqual(approved, 0)
        suggested = conn.execute("SELECT COUNT(*) FROM docs WHERE run_id=? AND ai_status='suggested'", (run_id,)).fetchone()[0]
        self.assertGreaterEqual(suggested, 1)
        pending = json.loads((cfg.staging / run_id / "receipt.json").read_text())["pending"]
        self.assertTrue(any(k in pending for k in ("ai_classify_pending", "ai_classify_sent")), pending)

    def test_mcp_stdio_adapter_scoped_and_read_only(self):
        run(self.info)
        set_config(self.info, "enabled = false", "enabled = true")
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search", "arguments": {"text": "audiometric"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "gaps", "arguments": {"status": "corporate_only"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "evidence", "arguments": {"doc_id": "../../etc/passwd"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "search", "arguments": {"text": "x", "path": "C:/"}}},
        ]
        proc = subprocess.run([sys.executable, str(CLI), "--config", str(self.info["config"]), "mcp"],
                              input="\n".join(json.dumps(r) for r in requests) + "\n", capture_output=True, text=True, timeout=120)
        replies = {r["id"]: r for r in (json.loads(line) for line in proc.stdout.splitlines() if line.strip())}
        self.assertEqual(replies[1]["result"]["serverInfo"]["name"], "ehs-document-query")
        self.assertEqual({t["name"] for t in replies[2]["result"]["tools"]}, set(mcp.TOOLS))
        search_text = replies[3]["result"]["content"][0]["text"]
        self.assertNotIn("123-45-6789", search_text)
        self.assertNotIn("Audiogram", search_text)
        self.assertIn("hearing", replies[4]["result"]["content"][0]["text"].lower())
        self.assertTrue(replies[5]["result"]["isError"])
        self.assertTrue(replies[6]["result"]["isError"])
        self.assertNotIn(2, [r for r in replies if "error" in replies[r]])


class Safety(unittest.TestCase):
    def test_restricted_transfer_and_folder_errors_redacted(self):
        info = fresh()
        try:
            set_config_raw(info, "[run]", '[[restricted]]\nroot = "legacy"\nglob = "HR/**"\nboundary = "restricted-hr"\n\n[run]')
            manifest = info["base"] / "transfer.sha256"
            (info["roots"]["legacy"] / "HR").mkdir(parents=True, exist_ok=True)
            (info["roots"]["legacy"] / "HR" / "Kestrelmoor.txt").write_text("restricted hr note", encoding="utf-8")
            manifest.write_text("0" * 64 + "  HR/Brindlewood review.pdf\n" + "2" * 64 + "  ./HR/Ashcombe notes.pdf\n"
                                + "3" * 64 + "  HR\\Pellworth.pdf\n" + "4" * 64 + "  /HR/Tollard.pdf\n" + "5" * 64 + "  Safety/../HR/Quenby.pdf\n"
                                # Windows aliases of HR/ that string normalization would miss
                                + "6" * 64 + "  HR./Sablewick.pdf\n" + "7" * 64 + "  HR /Dunmere.pdf\n" + "8" * 64 + "  HRFOLD~1/Ormsby.pdf\n"
                                + "9" * 64 + "  HR/Kestrelmoor.txt\n"  # exists, wrong hash: a restricted mismatch
                                + "a" * 64 + "  Safety/HazCom/HazCom Program.pdf\n"  # exists, wrong hash: a general mismatch
                                + "1" * 64 + "  Safety/Gone.pdf\n", encoding="utf-8")
            set_config_raw(info, 'incoming = "inputs/incoming"', 'incoming = "inputs/incoming"\ntransfer_manifest = "transfer.sha256"')
            locked = info["roots"]["legacy"] / "HR" / "Grimsby locked"
            locked.mkdir(parents=True)
            info["blocked"] = locked
            if os.name == "nt":
                subprocess.run(["icacls", str(locked), "/deny", f"{os.getenv('USERNAME', '')}:(RD)"], capture_output=True, check=False)
            else:
                os.chmod(locked, 0)
            run_id = run(info)
            candidate = load(info["config"]).staging / run_id
            reports = "".join(p.read_text(encoding="utf-8") for p in (candidate / "reports").glob("*") if p.is_file())
            for marker in ("Brindlewood", "Ashcombe", "Pellworth", "Tollard", "Quenby", "Sablewick", "Dunmere", "Ormsby", "Kestrelmoor", "Gone.pdf"):
                self.assertNotIn(marker, reports)
            self.assertIn("transfer_manifest_invalid_lines", reports)
            self.assertNotIn("Grimsby", reports)
            self.assertIn("absent from the snapshot", reports, "missing entries are still counted")
            self.assertIn("Safety/HazCom/HazCom Program.pdf", reports, "a general-boundary mismatch stays visible")
            private = (load(info["config"]).state / f"transfer-missing-{run_id}.txt").read_text(encoding="utf-8")
            self.assertIn("Safety/Gone.pdf", private)
            self.assertIn("HR./Sablewick.pdf", private)
            self.assertIn("withheld_restricted", reports)
            self.assertIn("(restricted location)", reports)
        finally:
            cleanup(info)

    def test_restricted_requirement_text_never_becomes_a_finding(self):
        info = fresh()
        try:
            secret = "Each site shall maintain a confined space entry permit for vault 7 per the Quillfeather settlement."
            (info["roots"]["records"] / "Medical" / "Settlement terms.txt").write_text(secret + " See Form MED-77.\n", encoding="utf-8")
            # A sensitive note inside a requirements root is the path that reached findings before the fix.
            (info["roots"]["requirements"] / "Injury claim notes.txt").write_text(
                "Claim notes. Date of birth: 1970-01-01. The employer shall keep a confined space entry permit record for the Zarnow claim.\n",
                encoding="utf-8")
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("../Vexmoor escape.txt", "x")  # traversal exception about a restricted archive
            (info["roots"]["records"] / "Medical" / "Vexmoor archive.zip").write_bytes(buf.getvalue())
            run_id = run(info)
            candidate = info["cfg"].staging / run_id
            conn = conn_for(info)
            self.assertTrue(conn.execute("SELECT 1 FROM exceptions WHERE run_id=? AND message LIKE '%Vexmoor%'", (run_id,)).fetchone())
            for row in conn.execute("SELECT data FROM findings WHERE run_id=?", (run_id,)):
                self.assertNotIn("Quillfeather", row[0])
                self.assertNotIn("Zarnow", row[0])
                self.assertNotIn("MED-77", row[0])
            for path in candidate.rglob("*"):
                # manifest.json must list every file, the restricted tree included, to verify integrity.
                if path.is_file() and "Restricted" not in path.parts and path.name != "manifest.json" and path.suffix in (".md", ".js", ".csv", ".json", ".html"):
                    text = path.read_text(encoding="utf-8")
                    self.assertNotIn("Quillfeather", text, path)
                    self.assertNotIn("Zarnow", text, path)
                    self.assertNotIn("Vexmoor", text, path)
                    self.assertNotIn("MED-77", text, path)
        finally:
            cleanup(info)

    def test_archive_traversal_and_depth_bounded(self):
        info = fresh()
        try:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("../escape.txt", "lockout")
                z.writestr("ok.txt", "lockout tagout note inside an archive")
            (info["roots"]["legacy"] / "evil.zip").write_bytes(buf.getvalue())
            run_id = run(info)
            conn = conn_for(info)
            codes = [r["code"] for r in conn.execute("SELECT code FROM exceptions WHERE run_id=?", (run_id,))]
            self.assertIn("archive_traversal_rejected", codes)
            self.assertFalse((info["roots"]["legacy"].parent / "escape.txt").exists())
            members = conn.execute("SELECT member_path FROM occurrences WHERE run_id=? AND kind='archive_member'", (run_id,)).fetchall()
            self.assertIn("ok.txt", [m[0] for m in members])
        finally:
            cleanup(info)

    def test_xml_entities_refused(self):
        bomb = synth.docx(["x"])
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(bomb)) as src, zipfile.ZipFile(buf, "w") as dst:
            for item in src.infolist():
                data = src.read(item)
                if item.filename == "word/document.xml":
                    data = b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaa">]>' + data.split(b"?>", 1)[1]
                dst.writestr(item, data)
        result = extract.extract_bytes(buf.getvalue(), "docx")
        self.assertEqual(result.status, "failed")


class LegacyFormats(unittest.TestCase):
    """Legacy binary Office files made by Microsoft Office, and synthetic Outlook .msg files."""

    def fixture(self, name: str) -> bytes:
        return (synth.LEGACY / name).read_bytes()

    def test_word_97_text_table_and_footnote_anchored(self):
        result = extract.extract_bytes(self.fixture("hot-work-legacy.doc"), "doc")
        self.assertEqual(result.status, "complete", result.exceptions)
        anchors = dict(result.segments)
        body = anchors["paragraphs 1-6"]
        self.assertIn("A fire watch shall remain for 60 minutes", body)
        self.assertIn("Fire watch | Monitor sparks", body, "table cells keep their row")
        self.assertIn("Synthetic footnote", anchors["footnotes"])
        self.assertNotIn("footnote", body.lower())

    def test_excel_97_cells_and_cached_formula(self):
        result = extract.extract_bytes(self.fixture("extinguisher-log-legacy.xls"), "xls")
        self.assertEqual(result.status, "complete", result.exceptions)
        anchors = dict(result.segments)
        self.assertIn("A3=Shipping dock; B3=4", anchors["sheet Inspections!A1:B5"])
        self.assertIn("B5=6.5", anchors["sheet Inspections!A1:B5"], "a formula contributes its cached value")
        self.assertIn("Inspector initials", anchors["sheet Notes!A1:A1"])

    def test_powerpoint_97_slides_and_notes(self):
        result = extract.extract_bytes(self.fixture("forklift-training-legacy.ppt"), "ppt")
        self.assertEqual(result.status, "complete", result.exceptions)
        anchors = dict(result.segments)
        self.assertIn("Forklift Safety Refresher", anchors["slide 1"])
        self.assertIn("Check forks, chains", anchors["slide 2"])
        self.assertEqual(anchors["slide 2 notes"], "Speaker note: remind operators to tag out a failed truck.")

    def test_type_comes_from_streams_not_extension(self):
        from ehs import inventory

        data = self.fixture("extinguisher-log-legacy.xls")
        self.assertEqual(inventory.detect_type(data[:8192], "renamed.doc", None, inventory.ole_kind(data)), "xls")
        self.assertEqual(inventory.detect_type(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600, "x.doc", None, None), "doc")

    def test_msg_headers_body_and_forwarded_message(self):
        import cfb

        data = cfb.msg("Spill drill debrief", "The spill drill at dock 4 went well. Secondary containment was in place.",
                       (2023, 3, 14, 10, 0), "Pat Example", "EHS Team", [("notes.txt", b"drill notes")],
                       embedded_subject="FW: drill schedule")
        result = extract.extract_bytes(data, "msg")
        self.assertEqual(result.status, "complete", result.exceptions)
        anchors = dict(result.segments)
        self.assertIn("Subject: Spill drill debrief", anchors["message headers"])
        self.assertIn("Date: Tue, 14 Mar 2023 10:00:00 +0000", anchors["message headers"])
        self.assertIn("Secondary containment", anchors["message body"])
        self.assertIn("notes.txt", anchors["message attachments"])
        self.assertIn("Forwarded message body.", anchors["embedded message 1 (FW: drill schedule) / message body"])

    def test_hostile_compound_files_fail_closed(self):
        import cfb

        good = cfb.msg("s", "body text long enough to count", (2024, 1, 1), "a", "b")
        truncated = good[:700]
        cyclic = bytearray(good)
        fat_sector = int.from_bytes(good[0x4C:0x50], "little")
        at = (fat_sector + 1) * 512
        for k in range(128):  # every FAT entry points at itself: a cycle on any chain
            cyclic[at + k * 4 : at + k * 4 + 4] = k.to_bytes(4, "little")
        for data in (truncated, bytes(cyclic), b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\xff" * 2000):
            for kind in ("msg", "doc", "xls", "ppt"):
                result = extract.extract_bytes(data, kind)
                self.assertEqual(result.status, "failed", kind)
                self.assertEqual(result.exceptions[0][0], "corrupt", (kind, result.exceptions))

    def test_deeply_nested_storages_fail_closed(self):
        import cfb

        tree: dict = {"leaf": b"x"}
        for _ in range(80):  # deeper than ole.MAX_DEPTH; the old recursive walk would recurse here
            tree = {"s": tree}
        result = extract.extract_bytes(cfb.write(tree), "msg")
        self.assertEqual((result.status, result.exceptions[0][0]), ("failed", "corrupt"))
        self.assertIn("nested too deeply", result.exceptions[0][1])

    def test_directory_entry_shared_by_two_storages_rejected(self):
        import cfb

        data = bytearray(cfb.write({"A": {"x": b"1"}, "B": {"y": b"2"}}))

        def entry(name: str) -> int:  # byte offset of a directory entry, from its name field
            field = (name.encode("utf-16-le") + b"\x00\x00").ljust(64, b"\x00") + struct.pack("<H", len(name) * 2 + 2)
            return bytes(data).index(field)

        root = entry("Root Entry")
        x_index = (entry("x") - root) // 128
        struct.pack_into("<I", data, entry("B") + 76, x_index)  # B's child now points into A's subtree
        result = extract.extract_bytes(bytes(data), "msg")
        self.assertEqual((result.status, result.exceptions[0][0]), ("failed", "corrupt"))
        self.assertIn("shared directory link", result.exceptions[0][1])

    def test_word_piece_table_cannot_claim_more_text_than_allowed(self):
        from ehs import legacy

        data = bytearray(self.fixture("hot-work-legacy.doc"))
        fib = next(i for i in range(512, len(data), 512) if data[i : i + 2] == b"\xec\xa5")
        struct.pack_into("<i", data, fib + 0x4C, legacy.MAX_DOC_CHARS + 1)  # ccpText
        result = extract.extract_bytes(bytes(data), "doc")
        self.assertEqual((result.status, result.exceptions[0][0]), ("failed", "corrupt"))
        self.assertIn("over the", result.exceptions[0][1])

    def test_excel_record_budget_covers_every_pass(self):
        from ehs import legacy

        data = self.fixture("extinguisher-log-legacy.xls")
        stream = legacy.open_ole(data).read("Workbook")
        records, pos = 0, 0
        while pos + 4 <= len(stream):
            records += 1
            pos += 4 + struct.unpack_from("<H", stream, pos + 2)[0]
        original = legacy.MAX_RECORDS
        legacy.MAX_RECORDS = records + 2  # one pass fits; the sheet passes on top of it must not
        try:
            result = extract.extract_bytes(data, "xls")
        finally:
            legacy.MAX_RECORDS = original
        self.assertEqual((result.status, result.exceptions[0][0]), ("failed", "corrupt"))
        self.assertIn("record count", result.exceptions[0][1])

    def test_encrypted_word_document_reported(self):
        data = bytearray(self.fixture("hot-work-legacy.doc"))
        fib = next(i for i in range(512, len(data), 512) if data[i : i + 2] == b"\xec\xa5")
        data[fib + 0x0B] |= 0x01  # fEncrypted is bit 8 of the flags word at offset 0x0A
        result = extract.extract_bytes(bytes(data), "doc")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.exceptions[0][0], "password_protected")


if __name__ == "__main__":
    unittest.main()
