"""Archon script node: validate the model's structured answer, store it as unapproved suggestions."""

import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".shared"))

from ehs import ai, db  # noqa: E402
from ehs.config import load  # noqa: E402

cfg = load(os.environ["INPUTS_CONFIG"])
conn = db.connect(cfg.state)
run_id = os.environ["INPUTS_RUN_ID"]
kind = os.environ["INPUTS_KIND"]
batch_id = os.environ["INPUTS_BATCH_ID"]
raw = os.environ["INPUTS_ANSWER"]
if batch_id and raw not in ("", "none"):
    try:
        ai.submit_answer(cfg, conn, run_id, batch_id, json.loads(raw), kind)
    except (ai.AIError, json.JSONDecodeError) as exc:
        # A malformed answer fails its items, never the run; they are reported as failed AI work.
        print(f"ai-submit: answer rejected: {exc}", file=sys.stderr)
        ai.submit_answer(cfg, conn, run_id, batch_id, {"results": []}, kind)
print(json.dumps({"remaining": ai.remaining(cfg, conn, run_id, kind)}))
