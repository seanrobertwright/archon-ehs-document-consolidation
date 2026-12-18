# EHS document consolidation for Archon

An [Archon](https://archon.diy/) workflow that organizes environmental, health and safety
documents and flags possible gaps for review.

**Status:** implemented for Archon CLI v0.18.0 and tested with synthetic data only. It has not
been run on a real corpus. See [validation results and known limitations](docs/validation-results.md).

## Watch the explainer

[![All five explainer animations, played in order and looping: the map, many copies become one, the AI only judges, gaps, and the acceptance gate](hackathon-show/out/reel.gif)](hackathon-show/out/reel.mp4)

**The interactive explainer is live:** open the **Website** link in the About panel at the top
right of this repository's page. Click any part of the map to open its animation and press Space to
play each step. The [hackathon-show](hackathon-show) folder holds its source, the speaker notes and
how to present it.

## What it does

The workflow runs unattended from a validated site configuration to a reviewable candidate:

- Inventories every file occurrence.
- Extracts text.
- Classifies documents by content.
- Relates versions without merging them.
- Screens for missing documentation.
- Proposes a program and function layout, merged with the owner's Master.
- Stages hash-verified copies.

It then publishes an Obsidian-compatible OKF wiki, an offline dashboard, Markdown and CSV reports,
and a manifest digest. A separate owner action accepts or rejects the candidate. Findings concern
documentation coverage and do not establish regulatory compliance.

## Quick start

```powershell
# Synthetic demo: builds a fictional site, stages it offline and prints a review tour
python tools/demo.py C:/Temp/ehs-demo

# Your site: copy and fill the example config outside this repository, then
python tools/ehs.py --config D:/EHS/site.toml preflight
archon workflow run ehs-document-consolidation --no-worktree --input config=D:/EHS/site.toml --detach
archon workflow wait <archon-run-id> --json

# Owner action after review (pauses for approval in the attention queue)
archon workflow run ehs-release-accept --no-worktree --input config=D:/EHS/site.toml --input run_id=<run-id> --input digest=<digest> --input decision=accept --input by=human:<you> --detach
```

## Documentation

- [Operator guide](docs/operator-guide.md): configure, run, resume, review, correct, accept,
  reject and recover.
- [Review with Claude Code or Codex](docs/query-and-mcp.md): the read-only query CLI, cited
  reports, example prompts and the optional MCP adapter.
- [Validation results and known limitations](docs/validation-results.md)
- [Example site configuration](examples/site-config.example.toml), generated from the run brief.

## Design documents

- [Builder prompt](EHS-Builder-Prompt.md) details the implementation and acceptance tests.
- [Workflow specification](EHS-Workflow-Spec.md) defines the repository layout, source
  preservation, review and acceptance rules.
- [Run brief](EHS-Run-Brief.md) provides a reusable site intake template and a conversational
  review prompt.

## Tests

```powershell
python -m unittest discover -s tests
archon workflow test ehs
python tools/benchmark_inventory.py C:/Temp/ehs-bench --count 15000
node tools/check_dashboard.mjs <candidate-folder> C:/Temp/ehs-shots
```

Keep filled site profiles, documents, generated artifacts and credentials outside this public
repository. The engine refuses state, staging and snapshot folders inside a Git working tree.
