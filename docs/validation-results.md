# Validation results and known limitations

These results were recorded on 2026-12-15 on Windows 11 with Archon CLI v0.18.0, which runs
natively through bun and uv on Python 3.14 and 3.15. All data was synthetic. No real document
was read.

## What ran, and how real it was

| Check | Kind | Result |
|---|---|---|
| `archon validate workflows` for both workflows | live loader | valid, no warnings |
| `archon workflow test ehs`: dry-run fixtures for success, partial completion, AI and research enabled, AI usage cap already reached, blocked candidate, preflight contract failure, accept, reject and declined confirmation | **mocked**: node outputs are stubs; tests control flow only | all pass, including the expected-red paths: blocked becomes cancelled, a broken preflight contract fails, a declined confirmation becomes cancelled |
| `python -m unittest discover -s tests`: engine tests on the synthetic corpus | **live engine code**, synthetic files | all pass |
| Real Archon staging run, hosted AI off | **live** Archon run | completed in about 17 seconds; AI and research nodes skipped; candidate `partial` because one folder was unreadable on purpose and three files could not be read; every release check passed, and the empty decisions check was correctly reported as `unknown` |
| Real Archon staging run, hosted AI approved with a cap of 6 items and a batch size of 2 | **live** Archon run with a hosted model | in both loop groups, a script opened each batch, the model judged it with no tools and returned structured output, a script validated and stored it, and `until_bash` ended the loop; the cap held (4 classify items and 2 gap reviews sent, 2 gap reviews reported as pending); the two sensitive items were never sent; suggestions were stored as unapproved |
| Real `ehs-release-accept` run | **live** Archon run with the attention gate | paused at `confirm`; after approval it created the snapshot, Master and `CURRENT.json` |
| Dashboard in Chrome, served on 127.0.0.1 | **live** browser | every filter (type, authority, lifecycle, source role, a combination and search), program drill-down, the relationship graph, the gaps status filter, the walkthrough buttons, arrow keys, "show all" and the reduced-motion rule all worked; every form control is labelled |
| Dashboard opened from `file://` | **live** headless Chrome | data scripts load under the page's CSP |
| 15,000-path inventory benchmark through publish | **live**, synthetic, no model calls | reconciled: 15,000 paths created, 15,000 occurrences inventoried, 0 errors. Seconds: inventory about 84, extract 3, classify 4, relate 1, gaps under 1, layout 1, staging copies about 126, publish about 247 |

## Synthetic scenarios covered by the engine tests

- 12 identical occurrences, including a personal copy, staged as one placement.
- Attachment deduplication across a saved email, an email inside a zip archive and a loose copy.
- Navigation from a saved email (filed under Records) to its separately filed blank form (filed
  under Templates).
- Near match, two stated revisions, a signed and an unsigned variant, and a PDF/Office pair: all
  kept as distinct copies, with original names.
- Duplicate file names with different content.
- A linked workbook kept beside its target, plus a broken external link that is flagged.
- A scanned PDF (OCR required) and a PDF with one scanned page (partial extraction).
- An unreadable folder: Windows denies the listing, and the scan is reported incomplete.
- A misleading title, classified by content and given its original name.
- A requirement found on page 3, never on page 1: each quoted excerpt is verified against the
  anchor it cites.
- Corporate-only guidance reported as `corporate_only`.
- A referenced form that is missing (`LOTO-12`): `not_located`, with a landing notice.
- One procedure covering several topics: `partial_topic_coverage`.
- An unknown site fact: `applicability_unresolved`, with a question.
- Malicious instructions in a document: treated as data and logged as an exception.
- Restricted medical records and an auto-detected sensitive note: never in the wiki, dashboard,
  reports, search or MCP results. A "shall" sentence inside a sensitive requirements document
  never becomes a finding, and exceptions about restricted content appear only as a count.
- An archive path-traversal member rejected; XML entity declarations refused.
- Interrupted resume, unchanged rerun (no re-hashing or re-extraction), and a personal-only item
  that survives a disconnected source.
- Acceptance; owner edit, addition, deletion and wiki annotation preserved on rerun; stale
  acceptance refused.
- Incoming not double-counted; a finding resolved by new intake and its notice removed.
- Owner decision reused, then flagged `reconsider` when the evidence changed; corrections from a
  generated report refused.
- Rejection leaves Master untouched; a tampered candidate is refused.
- Recovery after an injected promotion failure.
- The MCP adapter over stdio: tools are listed, results are scoped, path arguments are refused,
  and the adapter is disabled by default.
- Config validation: overlap in both directions, outputs inside Git, bad values reported in one
  list, WSL path translation.

## Not tested live

- The `research` node. It ran only in a dry-run fixture; no web research was performed.
- `archon workflow resume` on a real interrupted Archon run. Resume was tested at the engine level
  instead: interrupted stages, a resume run id, and skipped completed stages.
- A reject decision through the live Archon accept workflow. It was tested through the engine and
  a dry-run fixture.
- Browsers other than Chrome, and Obsidian itself. The OKF structure and link resolution are
  checked by tests; the vault was not opened in Obsidian.
- WSL-hosted Archon. Path translation is unit-tested; every live run here was native Windows.

## Known limitations

- **No OCR.** Scanned PDFs and images are staged byte for byte and reported as `ocr_required` or
  `ocr_unavailable`. They do not count as read.
- **Unsupported formats.** Legacy binary Office files (`.doc`, `.xls`, `.ppt`), Outlook `.msg` and
  7z/RAR archives are staged and reported as exceptions, but not parsed or enumerated.
- **PDF text needs `pypdf`.** The extract node installs it through uv. A machine with no package
  access and a cold uv cache reports PDFs as unsupported rather than failing silently.
- **Starting-point data.** Classification uses the bundled keyword taxonomy, plus optional AI
  suggestions that are never approved. The taxonomy and the suggested-practice catalog in
  `.shared/ehs/data/` are starting points to tune for a real site.
- **Requirement extraction.** Requirement text is found by sentence patterns ("shall", "must",
  "recommendation"). It is preliminary screening, not a clause audit.
- **ISO and departments.** ISO clauses are attached as metadata from the taxonomy. Departments are
  approximated by the top-level source folder; there is no department register.
- **Review sample.** `ehs sample-agreement` measures subject agreement only, and only after the
  owner labels `review-sample.csv`.
- **Promotion swaps the whole Master folder.** On Windows the rename fails if a program holds a
  file in Master open. Acceptance then stops, and `ehs recover` restores the previous Master.
- **Publishing is the slowest stage at scale.** It writes one wiki page per document, writes the
  manifest and hashes every file in the candidate.
- **Missing transfer-manifest entries are counted, not named, in reports.** A file absent from
  the snapshot cannot be checked against the access rules, so its name goes only to
  `<state>/transfer-missing-<run-id>.txt` in the private state folder.
- **The manifest lists every file.** `manifest.json` names every file in the candidate,
  including the restricted tree, because acceptance verifies them all. Protect the candidate folder
  with file-system permissions, as you would the restricted files themselves.
- **The animated walkthrough uses the dashboard's own design rules.** The optional
  `explainer-animations` skill is not installed on this machine.
