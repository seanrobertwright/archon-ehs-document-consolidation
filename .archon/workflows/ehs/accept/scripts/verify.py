"""Archon script node: validate the owner's request and re-verify the candidate. Changes nothing."""

import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".shared"))

from ehs import db, release  # noqa: E402
from ehs.config import ConfigError, load  # noqa: E402


def fail(message: str) -> None:
    print(f"verify: {message}", file=sys.stderr)
    sys.exit(2)


run_id = os.environ.get("INPUTS_RUN_ID", "").strip()
digest = os.environ.get("INPUTS_DIGEST", "").strip()
decision = os.environ.get("INPUTS_DECISION", "").strip()
actor = os.environ.get("INPUTS_BY", "").strip()
if not re.fullmatch(r"run-\d{8}T\d{6}Z-[0-9a-f]{6}", run_id):
    fail("run_id looks like run-20260101T000000Z-abc123")
if not re.fullmatch(r"[0-9a-f]{64}", digest):
    fail("digest must be the 64-character manifest digest")
if decision not in ("accept", "reject"):
    fail("decision must be accept or reject")
if not re.fullmatch(r"human:[A-Za-z0-9._-]{1,64}", actor):
    fail("by must name the owner as human:<id>")
try:
    cfg = load(os.environ["INPUTS_CONFIG"])
except ConfigError as exc:
    fail("; ".join(exc.errors))
conn = db.connect(cfg.state)
row = conn.execute("SELECT status, candidate_digest FROM runs WHERE run_id=?", (run_id,)).fetchone()
if row is None:
    fail(f"unknown run {run_id}")
if row["status"] not in ("candidate", "partial"):
    fail(f"run {run_id} is {row['status']}; only a candidate or partial candidate can be decided")
if row["candidate_digest"] != digest:
    fail("the digest does not match this candidate")
problems = release.verify_candidate(cfg.staging / run_id, digest)
if problems:
    fail("candidate failed verification: " + "; ".join(problems[:10]))
receipt = json.loads((cfg.staging / run_id / "receipt.json").read_text(encoding="utf-8"))
checks = ", ".join(f"{c['name']}={c['result']}" for c in receipt["metrics"]["checks"])
summary = (f"Promote EHS candidate {run_id} ({row['status']}) to Master at {cfg.master}? Digest {digest}. "
           f"Checks: {checks}. Qualifications: {receipt.get('qualifications') or 'none'}. "
           "Approving accepts the folder organization only; it approves no document and no finding.")
print(json.dumps({"verified": True, "decision": decision, "summary": summary}))
