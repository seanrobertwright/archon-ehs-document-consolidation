"""Archon script node: generic public research queries for the web-only research node."""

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
plan = ai.research_next(cfg, conn, os.environ["INPUTS_RUN_ID"], limit=10)
has = bool(plan["items"])
print(json.dumps({"has_items": has, "payload": json.dumps(plan, ensure_ascii=False) if has else ""}))
