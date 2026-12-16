"""Archon script node: validate the site config and open the engine run.

Prints the strict JSON contract on success. On invalid input it prints one
error list to stderr and exits 2, so the run fails at preflight before any work.
"""

import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".shared"))

from ehs import pipeline  # noqa: E402

config = os.environ.get("INPUTS_CONFIG", "").strip()
if not config:
    print("preflight: the 'config' input is required (absolute path to the site TOML)", file=sys.stderr)
    sys.exit(2)
run_id = os.environ.get("INPUTS_RUN_ID", "").strip() or None
result = pipeline.preflight(config, run_id, os.environ.get("WORKFLOW_ID"))
if not result["ok"]:
    print("preflight failed:\n- " + "\n- ".join(result["errors"]), file=sys.stderr)
    sys.exit(2)
for warning in result["warnings"]:
    print(f"warning: {warning}", file=sys.stderr)
print(json.dumps({"ok": True, "run_id": result["run_id"], "ai_enabled": result["ai_enabled"],
                  "research_enabled": result["research_enabled"], "mode": result["mode"], "warnings": result["warnings"]}))
