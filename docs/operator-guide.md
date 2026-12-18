# Operator guide

This guide covers how to install, configure, run, resume, review, accept and reject the
`ehs-document-consolidation` workflow. Findings concern documentation coverage only. They are
not compliance determinations, and accepting a release approves no document and no finding.

## Where things run

Archon runs natively on Windows in this installation (`archon --version` reports `win32-x64`).
Every deterministic node is a Python script that runs through `uv`. The AI and research nodes are
model nodes. No `bash:` node is used, because `bash` on the Windows `PATH` is the WSL launcher.
The AI loops' `until_bash` completion checks are a one-line comparison, and Archon runs them in Git
Bash, which it locates explicitly. WSL2 is not required.

- **Engine.** `.archon/workflows/ehs/.shared/ehs/` is a standard-library Python package. PDF text
  comes from `pypdf`, which the extract node declares as a uv dependency. The first run needs
  package-index access, or a warm uv cache, to install it. Every other format needs no third-party
  package.
- **Paths.** The config accepts Windows paths, paths relative to the config file and WSL paths.
  On Windows, `/mnt/e/...` is translated to `E:/...`. Under WSL, drive paths are translated the
  other way. Run Archon and the CLI on the same side of the boundary that the paths point at.
- **Data placement.** State, staging and accepted snapshots must sit outside every input root and
  outside any Git working tree. Preflight refuses anything else. Incoming sits beside Master,
  never inside it.

## Layout

```text
.archon/workflows/ehs/
  .shared/ehs/                 engine package (inventory, extract, classify, relate, gaps, layout,
                               wiki, dashboard, reports, release, query, mcp, ai)
  .shared/ehs_cli.py           CLI used by workflow nodes, owners, Claude Code and Codex
  consolidate/                 ehs-document-consolidation.yaml, commands/, scripts/, fixtures/
  accept/                      ehs-release-accept.yaml, scripts/, fixtures/
examples/site-config.example.toml
tools/ehs.py                   shortcut for the CLI
tools/demo.py                  synthetic demo
tools/benchmark_inventory.py   synthetic benchmark
tests/                         unittest suite and the synthetic corpus generator
```

## 1. Configure a site

Copy `examples/site-config.example.toml` to a private location outside this repository and fill
it in from your copy of `EHS-Run-Brief.md`. Start with `mode = "pilot"` on representative copies.
Check the config before any work happens:

```powershell
python tools/ehs.py --config D:/EHS/site.toml preflight
```

Preflight prints one JSON object. Its `errors` list names every problem at once: overlapping
input and output folders, output folders inside Git, missing required roots, bad values or an
unknown resume run. A successful preflight creates the engine run.

## 2. Run the workflow

Run from the repository root:

```powershell
archon workflow run ehs-document-consolidation --no-worktree --input config=D:/EHS/site.toml --detach
archon workflow runs --json                 # find the Archon run id
archon workflow wait <archon-run-id> --json # returns when the run ends
archon workflow artifacts <archon-run-id> ehs-summary.md
```

Archon registers one checkout per Git remote. If this repository is already registered at another
path, for example a second clone or a Git submodule, a launch from the second checkout is refused.
Launch from the registered checkout instead, and point `--workflow-source` at the checkout whose
workflow files you want to run:

```powershell
cd <registered checkout>   # archon project list shows its path
archon workflow run ehs-document-consolidation --no-worktree --workflow-source <other checkout> --input config=D:/EHS/site.toml --detach
```

The run never stops for questions. Unresolved items go to the review queue, and exceptions are
persisted. It ends with one of three results:

- `candidate`: every release check passed.
- `partial`: a clearly qualified candidate. Examples: an unreadable folder, a file that could not
  be read, or AI work left pending.
- `blocked`: the run is cancelled at the `blocked` node because an accountability, hash,
  traceability, source-modification or link check failed.

To stage without Archon, for example in a lab or a test, run the same stages offline. The offline
run uses no AI and no research:

```powershell
python tools/ehs.py --config D:/EHS/site.toml run
```

### Hosted AI and public research

Both are off when the config leaves them out. The example config sets `public_research = true`
because the run brief asks for generic public research; set it to `false` for a fully offline run.
To enable bounded AI review, set these in `[run]`:

```toml
hosted_ai = "approved"
ai_provider = "claude"
ai_permitted_classes = ["general"]
ai_max_items = 200
```

The AI nodes then use the provider and the `small` model tier that Archon is configured with.

Each AI loop is a `loop_group` of three nodes:

1. A script node opens a batch from the private queue.
2. A model node with no tools judges the batch text and returns schema-checked JSON. It cannot
   reach a shell, a file or the state database, so instructions planted in a document have
   nothing to act on.
3. A script node validates the answer and stores it.

The research node gets web search and fetch only. A script gives it the generic queries, and
another script records its structured answer.

- Restricted and sensitive items never enter a batch.
- Every answer is schema-checked by the CLI and stored as an unapproved suggestion.
- Items over the usage cap stay pending and are listed in the receipt.

`public_research = true` enables the `research` node. It searches only with generic queries that
the engine writes, and it records the URL, jurisdiction, section, version and retrieval date.

## 3. Resume after an interruption

- **Same Archon run:** `archon workflow resume <archon-run-id>`. Completed nodes are not rerun.
- **New launch of the same engine run:** set `mode = "resume"` and `resume_run_id = "run-..."`,
  then launch again. Completed stages report `skipped_complete`. Extraction reuses its
  content-addressed cache, so unchanged files are never re-extracted.

## 4. Review the candidate

The candidate folder is `<staging>/<run-id>/`:

- `dashboard/index.html`: offline dashboard. Open it from disk, or serve the folder on loopback
  with `python -m http.server --bind 127.0.0.1`. It has no CDN and no telemetry.
- `wiki/Start Here.md`: open the candidate folder as an Obsidian vault. The OKF v0.3 bundle is
  `wiki/`.
- `wiki/My Documents.md`: every personal working item in its original hierarchy.
- `navigator/index.html`: maps a stable document id to its staged binary.
- `reports/`:
  - `run-receipt.md`
  - `metrics.md`
  - `missing-documents.md` and `gap-register.csv`
  - `review-questions.md`
  - `exceptions.md`
  - `duplicates-revisions.md`
  - `changes-since-accepted.md`
  - `research-register.md`
  - `decisions.md`
  - `review-sample.csv`
  - `inventory.csv` and `source-to-destination.csv`
- `release/`: the proposed collection.
  - `Programs/<subject>/` contains the `Corporate`, `Site`, `Templates`, `Working`, `Historical`
    and `References` folders.
  - `Records/<subject>/<year or Undated>/`, `Governance/<function>/`, `Archives/` and
    `Unclassified/` sit beside it.
  - Restricted items are staged under `Restricted/<boundary>/` and appear in no general view.
- `manifest.json`: every file with its SHA-256. The manifest digest is in
  `<staging>/<run-id>.digest.txt`.

For conversational review with Claude Code or Codex, see [query-and-mcp.md](query-and-mcp.md).

## 5. Owner corrections

Write a corrections file outside the candidate, Master and snapshot folders:

```json
{"decisions": [{"target": "gap-0123456789ab", "verdict": "not_applicable", "rationale": "No permit-required spaces on site.", "by": "human:jsmith"}]}
```

`verdict` must be one of `not_applicable`, `accept_candidate`, `confirm_missing`, `reclassify` or
`note`. Import it explicitly:

```powershell
python tools/ehs.py --config D:/EHS/site.toml decisions import --file D:/EHS/corrections.json
```

Alternatively, set `paths.decisions` to the file so preflight imports it. Decisions are stored in
the private state with the evidence fingerprint of the finding.

- If the evidence on a later run is unchanged, the decision is reused.
- If the evidence changed, the decision is flagged `reconsider`.

Files from generated reports are refused.

## 6. Accept or reject

Acceptance is a separate owner action. Through Archon:

```powershell
archon workflow run ehs-release-accept --no-worktree --input config=D:/EHS/site.toml --input run_id=<run-id> --input digest=<digest> --input decision=accept --input by=human:<you> --detach
archon workflow wait <archon-run-id> --json      # pauses at 'confirm' in the attention queue
archon workflow approve <archon-run-id> --occurrence <occurrence-id>
```

Acceptance proceeds in this order:

1. Re-verify every file against the manifest, and refuse a changed or tampered candidate.
2. Refuse if Master changed after the candidate was built. Nothing is lost in that case; rerun to
   merge the new edits.
3. Copy an immutable snapshot to `<accepted>/<run-id>/`.
4. Swap Master, keeping the previous Master as `<Master>.before-<run-id>-<time>`.
5. Move `<accepted>/CURRENT.json`.

To reject instead, run the same command with `--input decision=reject --input reason="..."`.
Rejection records the reason and leaves Master untouched. The CLI equivalents are:

```powershell
python tools/ehs.py --config D:/EHS/site.toml accept --run-id <run-id> --digest <digest> --by human:<you>
python tools/ehs.py --config D:/EHS/site.toml reject --run-id <run-id> --reason "..." --by human:<you>
```

If a promotion is interrupted, run `python tools/ehs.py --config D:/EHS/site.toml recover`. It
restores the previous Master and removes the half-promoted snapshot. If the swap had already
completed, it finishes the pointer instead.

## 7. After acceptance

The owner works directly in Master and puts new material in Incoming. A rerun:

- compares the last accepted snapshot, the live Master and the new proposal by hash
- keeps owner edits, added files, moves and wiki "Human notes" sections
- respects deletions and never resurrects a deleted item
- reports conflicts instead of overwriting
- never consumes or deletes Incoming
- does not stage a second copy of Incoming material that is already in the collection

A resolved finding's generated notice disappears from the next candidate, and the change is listed
in `changes-since-accepted.md`.

## Tests

```powershell
python -m unittest discover -s tests      # engine tests on the synthetic corpus
archon workflow test ehs                  # dry-run fixtures for both workflows
archon validate workflows ehs-document-consolidation
python tools/benchmark_inventory.py <empty-scratch-folder> --count 15000
python tools/demo.py <empty-scratch-folder>
node tools/check_dashboard.mjs <candidate-folder> <screenshot-folder>   # headless Chrome or Edge
uv run --no-project --with olefile --with extract-msg python tools/crosscheck_legacy.py
```

`check_dashboard.mjs` opens a candidate's dashboard from `file://` in a throwaway browser profile.
It checks every view, every program filter option and the gap filter against the page's data, and
the walkthrough's buttons, clicks, arrow keys and reduced-motion mode. `crosscheck_legacy.py`
compares the engine's standard-library readers for legacy Office and Outlook files with two
independent parsers. It needs package access, but the engine does not.
`tools/make_legacy_fixtures.ps1` rebuilds the Office-made `.doc`, `.xls` and `.ppt` fixtures with
Microsoft Office.
