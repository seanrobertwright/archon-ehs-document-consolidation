# EHS document consolidation for Archon

A specification and prompts for building an [Archon](https://archon.diy/) workflow that organizes environmental, health and safety documents and flags possible gaps for review.

**Status** — Design and build instructions. The runnable workflow has yet to be implemented and tested.

## Start with Claude Code or Codex

Clone this repository, open it in your coding agent and paste the following prompt.

> Read EHS-Builder-Prompt.md, EHS-Workflow-Spec.md and EHS-Run-Brief.md in full. Implement the builder prompt against my installed Archon version. Work through each milestone and test with synthetic data only. Deliver a demo, validation results, known limitations and the exact commands to run the workflow. Do not process real documents or promote a release.

## Files

- [Builder prompt](EHS-Builder-Prompt.md) details the implementation and acceptance tests.
- [Workflow specification](EHS-Workflow-Spec.md) defines the repository layout, source preservation, review and acceptance rules.
- [Run brief](EHS-Run-Brief.md) provides a reusable site intake template and a conversational review prompt after implementation.

## Intended workflow

Inventory and extract files, consolidate exact duplicates, map document families and stage verified copies. Review proposed gaps through an Obsidian-compatible Open Knowledge Format wiki, a local dashboard and Markdown reports. The owner decides whether to accept the staged release. Findings concern documentation coverage and do not establish regulatory compliance.

Keep filled site profiles, documents, generated artifacts and credentials outside this public repository.
