"""Archon script node: run one engine stage. Bound values arrive as INPUTS_* variables."""

import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".shared"))

from ehs import pipeline  # noqa: E402

result = pipeline.run_stage(os.environ["INPUTS_CONFIG"], os.environ["INPUTS_RUN_ID"], os.environ["INPUTS_STAGE"])
print(json.dumps(result, default=str))
