"""Archon script node: open the next bounded AI batch of one kind for a tool-less model node."""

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
batch = ai.next_batch(cfg, conn, run_id, kind)
has = bool(batch.get("batch_id")) and bool(batch.get("items"))
if batch.get("batch_id") and not batch.get("items"):
    ai.submit_answer(cfg, conn, run_id, batch["batch_id"], {"results": []}, kind)  # nothing eligible: close it
print(json.dumps({"has_batch": has, "batch_id": batch.get("batch_id") or "", "kind": kind,
                  "payload": json.dumps(batch, ensure_ascii=False) if has else ""}))
