"""Build the fictional Northwind Fabrication corpus and stage it offline, then print a review tour.

Usage: python tools/demo.py <empty-folder-outside-git>
Synthetic data only. No AI, no network, nothing promoted.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / ".archon" / "workflows" / "ehs" / ".shared"))
sys.path.insert(0, str(REPO / "tests"))

import synth  # noqa: E402
from ehs import db, pipeline, query  # noqa: E402
from ehs.config import load  # noqa: E402


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    base = Path(sys.argv[1]).resolve()
    if base.exists() and any(base.iterdir()):
        print(f"{base} must be empty or absent")
        return 2
    info = synth.build(base, inaccessible=False)
    result = pipeline.run_all(str(info["config"]))
    run_id = result["run_id"]
    cfg = load(info["config"])
    conn = db.connect(cfg.state)
    model = query.open_model(cfg, conn, run_id)
    candidate = cfg.staging / run_id
    publish = result["stages"]["publish"]
    corporate_only = query.gaps(model, status="corporate_only")
    print(f"""
Demo candidate staged: {candidate}
Status: {publish['status']}   Manifest digest: {publish['digest']}

Review tour (about ten minutes):
 1. Open {candidate / 'dashboard' / 'index.html'} in a browser. Overview shows reconciled counts and the release checks.
 2. Programs -> Lockout Tagout: filter Lifecycle = draft to find the personal Rev 4 working copy; Families shows Rev 3,
    the edited near match and the draft kept apart.
 3. Gaps -> status not_located: LOTO-12 is referenced by the procedure but no form exists. Its landing folder holds a
    generated notice: {candidate / 'release' / 'Programs' / 'Lockout Tagout' / 'Templates'}
 4. Walkthrough: the HazCom program found in 12 places becomes one verified copy.
 5. Open {candidate} as an Obsidian vault and start at wiki/Start Here.md; then wiki/My Documents.md.
 6. Read {candidate / 'reports' / 'missing-documents.md'} and reports/review-questions.md.
 7. Ask questions through the read-only CLI, for example:
      python tools/ehs.py --config "{info['config']}" query gaps --status corporate_only
      python tools/ehs.py --config "{info['config']}" query search "energy control"
      python tools/ehs.py --config "{info['config']}" report program --program "Lockout Tagout" --out "{base / 'loto-report.md'}"

Corporate direction with no located site implementation: {json.dumps([g['component'] for g in corporate_only])}
Accept or reject (owner action, synthetic demo only):
      python tools/ehs.py --config "{info['config']}" accept --run-id {run_id} --digest {publish['digest']} --by human:demo
""")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
