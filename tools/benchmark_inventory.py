"""Synthetic inventory benchmark: N file paths, no model calls, timing and reconciliation.

Usage: python tools/benchmark_inventory.py <empty-work-dir-outside-git> [--count 15000] [--through extract]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / ".archon" / "workflows" / "ehs" / ".shared"))
sys.path.insert(0, str(REPO / "tests"))

import synth  # noqa: E402
from ehs import db, pipeline  # noqa: E402
from ehs.config import load  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    parser.add_argument("--count", type=int, default=15000)
    parser.add_argument("--through", choices=["inventory", "extract", "publish"], default="inventory")
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count must be positive")
    work = args.work.resolve()
    if work.exists() and any(work.iterdir()):
        parser.error(f"{work} must be empty or absent")
    legacy = work / "legacy"
    started = time.perf_counter()
    synth.bulk(legacy, args.count)
    created = sum(len(files) for _, _, files in os.walk(legacy))
    generate_s = time.perf_counter() - started
    config = work / "bench.toml"
    config.write_text(
        '[site]\nname = "Benchmark (synthetic)"\n[paths]\nstate = "out/state"\nstaging = "out/staging"\naccepted = "out/accepted"\n'
        '[[roots]]\nname = "legacy"\nrole = "legacy"\npath = "legacy"\n[run]\nmode = "full"\n', encoding="utf-8")
    pre = pipeline.preflight(str(config))
    if not pre["ok"]:
        print(json.dumps(pre, indent=2))
        return 2
    timings = {}
    for stage in pipeline.STAGES:
        t0 = time.perf_counter()
        pipeline.run_stage(str(config), pre["run_id"], stage)
        timings[stage] = round(time.perf_counter() - t0, 2)
        if stage == args.through:
            break
    cfg = load(config)
    conn = db.connect(cfg.state)
    counted = conn.execute("SELECT COUNT(*) FROM occurrences WHERE run_id=?", (pre["run_id"],)).fetchone()[0]
    distinct = conn.execute("SELECT COUNT(DISTINCT sha256) FROM occurrences WHERE run_id=?", (pre["run_id"],)).fetchone()[0]
    errors = conn.execute("SELECT COUNT(*) FROM occurrences WHERE run_id=? AND status != 'ok'", (pre["run_id"],)).fetchone()[0]
    result = {
        "paths_created": created, "occurrences_inventoried": counted, "distinct_contents": distinct, "errors": errors,
        "reconciled": created == counted and errors == 0, "generate_seconds": round(generate_s, 2), "stage_seconds": timings,
        "files_per_second_inventory": round(counted / timings["inventory"], 1) if timings.get("inventory") else None,
        "model_calls": 0, "run_id": pre["run_id"],
    }
    print(json.dumps(result, indent=2))
    return 0 if result["reconciled"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
