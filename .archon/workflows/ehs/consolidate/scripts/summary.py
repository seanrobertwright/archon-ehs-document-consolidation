"""Archon script node: the run's declared result, read from the engine's own receipt."""

import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".shared"))

from ehs import db  # noqa: E402
from ehs.config import load  # noqa: E402

cfg = load(os.environ["INPUTS_CONFIG"])
run_id = os.environ["INPUTS_RUN_ID"]
conn = db.connect(cfg.state)
row = conn.execute("SELECT status, candidate_digest FROM runs WHERE run_id=?", (run_id,)).fetchone()
if row is None or not row["candidate_digest"]:
    print(f"summary: run {run_id} has no candidate", file=sys.stderr)
    sys.exit(1)
candidate = cfg.staging / run_id
receipt = json.loads((candidate / "receipt.json").read_text(encoding="utf-8"))
artifacts = Path(os.environ.get("ARTIFACTS_DIR", "."))
artifacts.mkdir(parents=True, exist_ok=True)
lines = [
    f"# EHS staging run {run_id}",
    "",
    f"- Candidate status: **{row['status']}** (never promoted by this workflow)",
    f"- Candidate: {candidate}",
    f"- Manifest digest: `{row['candidate_digest']}`",
    f"- Dashboard: {candidate / 'dashboard' / 'index.html'}",
    f"- Obsidian entry point: {candidate / 'wiki' / 'Start Here.md'}",
    f"- Reports: {candidate / 'reports'}",
    f"- Qualifications: {receipt.get('qualifications') or 'none'}",
    f"- Pending work: {receipt.get('pending') or 'none'}",
    "",
    "## Release checks",
    "",
] + [f"- {c['name']}: {c['result']} ({c['numerator']}/{c['denominator']}, exceptions {c['exceptions']})" for c in receipt["metrics"]["checks"]] + [
    "",
    "## Owner action (separate)",
    "",
    "Review the candidate, then accept or reject it explicitly:",
    "",
    f"    archon workflow run ehs-release-accept --no-worktree --input config=\"{cfg.source}\" --input run_id={run_id} "
    f"--input digest={row['candidate_digest']} --input decision=accept --input by=human:<you>",
    "",
    receipt["resume"],
]
(artifacts / "ehs-summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(json.dumps({"ready": row["status"] in ("candidate", "partial"), "status": row["status"], "run_id": run_id,
                  "digest": row["candidate_digest"], "candidate": str(candidate)}))
