# Validation results and known limitations

These results were recorded on Windows 11 with Archon CLI v0.18.0, which runs natively through
bun and uv on Python 3.14 and 3.15. The first round ran on 2026-12-15; the second, on 2026-12-18,
added legacy Office and Outlook reading and the redrawn walkthrough, and closed two gaps the first
round left untested. All data was synthetic. No real document was read.

## Second round, 2026-12-18

| Check | Kind | Result |
|---|---|---|
| `archon validate workflows` and `archon workflow test ehs` | live loader; **mocked** fixtures | both workflows valid; 9 of 9 fixtures pass, including the three expected-red paths |
| `python -m unittest discover -s tests` | **live engine code**, synthetic files | 56 tests pass, 15 of them new: legacy Office and `.msg` reading, hostile and encrypted compound files, resource caps, cross-format attachment deduplication, and the shipped example config. The four resource-cap tests were also run against the earlier parser code and failed there |
| `tools/crosscheck_legacy.py` against olefile and extract-msg | **live**, independent parsers | 0 mismatches in 20 checks: every stream of the three Office-made fixtures is byte-identical, and the `.msg` subject, sender, date, body and attachments agree |
| Real Archon staging run, hosted AI off, paused and resumed | **live** Archon run | `archon workflow pause` held the run; `archon workflow resume` continued it to `completed`, outcome `succeeded`. Candidate `partial` (one unreadable folder on purpose). Every release check passed: 54 of 54 occurrences accounted for, 39 of 39 copies hash-verified and traceable, 0 of 47 sources modified, 0 broken links among 86, and the empty decisions check reported `unknown`. The `.msg` was filed under `Records/<subject>/2024/` |
| Real `ehs-release-accept` run with `decision=reject` | **live** Archon run | completed; the rejection was recorded and Master was left untouched (it was never created) |
| `tools/check_dashboard.mjs` in headless Chrome over `file://` | **live** browser | 22 of 22 checks pass: every view without script errors, 171 filter settings across 17 programs and every gap status reconciled to the page's data, and the walkthrough's Next, Previous and Show all buttons, picture clicks, arrow keys, live announcements, final frame, card layout and reduced-motion mode. The card-overlap check failed on the first draft and passed after the fix |
| 15,000-path benchmark, `tools/benchmark_inventory.py` | **live**, synthetic, no model calls | reconciled: 15,000 occurrences, 0 errors, 0 model calls. Inventory took 376 seconds, against about 84 in the first round, but this run shared the machine with the test suite, two live Archon runs and a headless browser, and the bulk corpus holds no compound files, so the new OLE code was not on its path. Re-measure on an idle machine before relying on the figure |

## First round, 2026-12-15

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
- Legacy files made by Microsoft Office: a Word 97-2003 procedure (text, table and footnote, each
  anchored), an Excel 97-2003 log (two sheets, numbers and a cached formula result) and a
  PowerPoint 97-2003 deck (slides and speaker notes). Each is read, not just staged.
- Outlook `.msg`: headers, body, a forwarded message read in place, and attachments filed as
  separate documents. The same checklist arrives by `.eml`, by `.msg`, inside a zip and as a loose
  file, and is staged once.
- The file type comes from the compound file's streams, not the extension. A damaged compound
  file, a truncated one and one with a cyclic sector chain each fail as `corrupt`, and an encrypted
  Word file fails as `password_protected`, without a crash or a hang.
- Resource caps on crafted compound files: storages nested deeper than the cap, a directory entry
  claimed by two storages, a Word piece table claiming more text than the limit, and an Excel
  workbook whose passes together exceed the shared record budget. Each fails as `corrupt`, and any
  unexpected parser error is recorded the same way instead of stopping the stage.
- The MCP adapter over stdio: tools are listed, results are scoped, path arguments are refused,
  and the adapter is disabled by default.
- Config validation: overlap in both directions, outputs inside Git, bad values reported in one
  list, WSL path translation.

## Not tested live

- The `research` node. It ran only in a dry-run fixture; no web research was performed.
- A crash of a live Archon run. The live run was paused and resumed through Archon; crash
  recovery was tested at the engine level: interrupted stages, a resume run id, and skipped
  completed stages.
- The dashboard in the Claude in Chrome extension: the extension opens only http and https pages
  and could not reach this machine's loopback address, so the second round used headless Chrome.
- Browsers other than Chrome (the check tool also accepts Edge), and Obsidian itself. The OKF
  structure and link resolution are checked by tests; the vault was not opened in Obsidian.
- WSL-hosted Archon. Path translation is unit-tested; every live run here was native Windows.

## Known limitations

- **No OCR.** Scanned PDFs and images are staged byte for byte and reported as `ocr_required` or
  `ocr_unavailable`. They do not count as read.
- **Unsupported formats.** 7z and RAR archives are staged and reported as exceptions, but their
  members are not enumerated. Word 6/95 and Excel 5/95 files, and encrypted legacy files, are staged
  and reported, not read.
- **Legacy Office reading is text only.** Word 97-2003 text is anchored by 40-paragraph ranges,
  because heading styles are not decoded. Excel 97-2003 cells give values, not formulas. PowerPoint
  text in shapes that are not placeholders is read when the slide maps through the persist
  directory, but no fixture has such a shape yet, so that path is untested. Embedded OLE objects inside these files are not opened.
- **Outlook forwarded messages are read in place.** A `.msg` attached inside another `.msg` adds its
  headers and body to the parent's text, but it is not a separate document, because the original
  file holds no standalone bytes for it. Attachments stored by reference have no bytes in the
  message, and are reported as exceptions.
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
- **The walkthrough follows the explainer-animations design rules but not its visual kit.** The
  installed skill's `references/design-rules.md` shaped it: four stops, lists arriving together,
  nothing parked on screen, a complete final frame. It keeps the dashboard's light theme instead
  of the skill's dark presentation style, because it is a review tool, not a talk.
