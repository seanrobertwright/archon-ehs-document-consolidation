"""Archon script node: perform the owner's confirmed decision through the engine's release module."""

import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".shared"))

from ehs import db, release  # noqa: E402
from ehs.config import load  # noqa: E402

cfg = load(os.environ["INPUTS_CONFIG"])
conn = db.connect(cfg.state)
run_id = os.environ["INPUTS_RUN_ID"]
decision = os.environ["INPUTS_DECISION"]
actor = os.environ["INPUTS_BY"]
try:
    if decision == "accept":
        result = release.accept(cfg, conn, run_id, os.environ["INPUTS_DIGEST"], actor)
    else:
        result = release.reject(cfg, conn, run_id, os.environ.get("INPUTS_REASON", ""), actor)
except release.ReleaseError as exc:
    print(f"act: {exc}", file=sys.stderr)
    sys.exit(3)
print(json.dumps({"done": True, "decision": decision, "detail": json.dumps(result)}))
