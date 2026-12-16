"""Archon script node: validate and record the research node's structured answer."""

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
raw = os.environ["INPUTS_ANSWER"]
if raw in ("", "none"):
    print(json.dumps({"recorded": 0}))
else:
    try:
        print(json.dumps(ai.research_record_answer(cfg, conn, os.environ["INPUTS_RUN_ID"], json.loads(raw))))
    except (ai.AIError, json.JSONDecodeError) as exc:
        print(f"research-record: answer rejected: {exc}; research stays pending", file=sys.stderr)
        print(json.dumps({"recorded": 0}))
