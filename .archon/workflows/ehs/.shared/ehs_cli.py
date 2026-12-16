"""Command line for the EHS consolidation engine.

Processing commands are what the Archon workflow nodes call. Query and report
commands are read-only and safe to give to Claude Code or Codex. Owner actions
(accept, reject, decisions import) are separate and explicit.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ehs import ai, db, decisions, pipeline, query, release  # noqa: E402
from ehs.config import ConfigError, load  # noqa: E402

RUN_ID = r"^run-\d{8}T\d{6}Z-[0-9a-f]{6}$"


def _run_id(value: str) -> str:
    import re

    if not re.fullmatch(RUN_ID, value):
        raise argparse.ArgumentTypeError("run ids look like run-20260101T000000Z-abc123")
    return value


def _out(value) -> None:
    sys.stdout.write(json.dumps(value, indent=2, ensure_ascii=False, default=str) + "\n")


def _refuse_inside_outputs(cfg, path: Path) -> None:
    resolved = path.resolve()
    for name, out in cfg.output_paths().items():
        if name == "state":
            continue
        if resolved == out or out in resolved.parents:
            raise SystemExit(f"refusing to write inside paths.{name}; choose a location outside the candidate, snapshots and Master")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ehs", description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="site configuration TOML")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("preflight", help="validate the config and create or resume a run")
    p.add_argument("--run-id", type=_run_id)
    p.add_argument("--archon-run-id", default=None)
    p = sub.add_parser("stage", help="run one processing stage")
    p.add_argument("name", choices=pipeline.STAGES)
    p.add_argument("--run-id", type=_run_id, required=True)
    p = sub.add_parser("run", help="offline end-to-end staging run (no AI, no research)")
    p.add_argument("--run-id", type=_run_id)

    p = sub.add_parser("ai", help="inspect or drive the AI batch queue by hand (the workflow uses script nodes)")
    p.add_argument("action", choices=["next", "submit", "remaining", "research-next", "research-record"])
    p.add_argument("--run-id", type=_run_id, required=True)
    p.add_argument("--batch-id")
    p.add_argument("--answer", type=Path)

    p = sub.add_parser("accept", help="owner action: promote a verified candidate")
    p.add_argument("--run-id", type=_run_id, required=True)
    p.add_argument("--digest", required=True)
    p.add_argument("--by", required=True, help="human:<id>")
    p = sub.add_parser("reject", help="owner action: reject a candidate; Master is untouched")
    p.add_argument("--run-id", type=_run_id, required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--by", required=True)
    sub.add_parser("recover", help="finish or roll back an interrupted promotion")
    p = sub.add_parser("decisions", help="owner action: import validated corrections")
    p.add_argument("action", choices=["import"])
    p.add_argument("--file", type=Path, required=True)

    p = sub.add_parser("query", help="read-only queries")
    p.add_argument("what", choices=["search", "families", "evidence", "program", "requirements", "gaps", "decisions", "runs"])
    p.add_argument("text", nargs="?", default=None)
    p.add_argument("--run-id", type=_run_id)
    p.add_argument("--status")
    p.add_argument("--program")
    p.add_argument("--grant", action="append", help="narrow to these access boundaries (cannot widen the config)")
    p.add_argument("--limit", type=int, default=20)
    p = sub.add_parser("report", help="cited Markdown report written outside the candidate")
    p.add_argument("kind", choices=["program", "open-gaps", "changes"])
    p.add_argument("--program")
    p.add_argument("--run-id", type=_run_id)
    p.add_argument("--out", type=Path, required=True)
    sub.add_parser("mcp", help="serve the read-only MCP adapter on stdio (disabled unless enabled in config)")
    p = sub.add_parser("sample-agreement", help="measure agreement once the owner has labelled review-sample.csv")
    p.add_argument("--labels", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.command == "preflight":
        result = pipeline.preflight(args.config, args.run_id, args.archon_run_id)
        _out(result)
        return 0 if result["ok"] else 2
    try:
        cfg = load(args.config)
    except ConfigError as exc:
        _out({"ok": False, "errors": exc.errors})
        return 2
    try:
        if args.command == "stage":
            _out(pipeline.run_stage(args.config, args.run_id, args.name))
        elif args.command == "run":
            _out(pipeline.run_all(args.config, args.run_id))
        elif args.command == "ai":
            conn = db.connect(cfg.state)
            if args.action == "next":
                _out(ai.next_batch(cfg, conn, args.run_id))
            elif args.action == "submit":
                if not args.batch_id or not args.answer:
                    raise SystemExit("submit needs --batch-id and --answer")
                _out(ai.submit(cfg, conn, args.run_id, args.batch_id, args.answer))
            elif args.action == "remaining":
                left = ai.remaining(cfg, conn, args.run_id)
                _out({"remaining": left})
                return 0 if left == 0 else 1
            elif args.action == "research-next":
                _out(ai.research_next(cfg, conn, args.run_id))
            else:
                if not args.answer:
                    raise SystemExit("research-record needs --answer")
                _out(ai.research_record(cfg, conn, args.run_id, args.answer))
        elif args.command == "accept":
            _out(release.accept(cfg, db.connect(cfg.state), args.run_id, args.digest.strip(), args.by))
        elif args.command == "reject":
            _out(release.reject(cfg, db.connect(cfg.state), args.run_id, args.reason, args.by))
        elif args.command == "recover":
            _out(release.recover(cfg, db.connect(cfg.state)))
        elif args.command == "decisions":
            conn = db.connect(cfg.state)
            run_id = query.latest_run(conn)
            fingerprints = {r["finding_id"]: json.loads(r["data"])["fingerprint"] for r in conn.execute("SELECT finding_id, data FROM findings WHERE run_id=?", (run_id,))}
            _out(decisions.import_file(cfg, args.file, fingerprints))
        elif args.command == "query":
            conn = db.connect(cfg.state)
            conn.execute("PRAGMA query_only = ON")
            if args.what == "runs":
                _out(db.rows(conn, "SELECT run_id, status, mode, started_at, finished_at, candidate_digest FROM runs ORDER BY started_at DESC"))
                return 0
            model = query.open_model(cfg, conn, args.run_id, tuple(args.grant) if args.grant else None)
            if args.what == "search":
                _out(query.search(conn, model, args.text or "", args.limit))
            elif args.what == "families":
                _out(query.families(model))
            elif args.what == "evidence":
                _out(query.evidence(conn, model, args.text or ""))
            elif args.what == "program":
                _out(query.program_overview(model, args.program or args.text or ""))
            elif args.what == "requirements":
                _out(query.requirements(model, args.program))
            elif args.what == "gaps":
                _out(query.gaps(model, args.status, args.program))
            else:
                _out(query.decisions_view(model))
        elif args.command == "report":
            _refuse_inside_outputs(cfg, args.out)
            conn = db.connect(cfg.state)
            conn.execute("PRAGMA query_only = ON")
            model = query.open_model(cfg, conn, args.run_id)
            changes = None
            if args.kind == "changes":
                merge = conn.execute("SELECT detail FROM stages WHERE run_id=? AND stage='merge-log'", (model.run_id,)).fetchone()
                events = json.loads(merge["detail"])["events"] if merge else []
                changes = release.changes_since_accepted(cfg, cfg.staging / model.run_id, events, conn, model.run_id)
            text = query.report_markdown(conn, model, args.kind, args.program, changes)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
            _out({"written": str(args.out), "lines": text.count("\n")})
        elif args.command == "mcp":
            from ehs import mcp

            mcp.serve(cfg)
        elif args.command == "sample-agreement":
            import csv

            with args.labels.open(encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            labelled = [r for r in rows if r.get("owner_subject_correct (y/n)", "").strip().lower() in ("y", "n")]
            if not labelled:
                _out({"agreement": None, "reason": "no owner labels yet"})
                return 1
            agree = sum(1 for r in labelled if r["owner_subject_correct (y/n)"].strip().lower() == "y")
            _out({"labelled": len(labelled), "subject_agreement": round(agree / len(labelled), 3)})
    except (query.QueryError, release.ReleaseError, decisions.DecisionError, ai.AIError) as exc:
        _out({"ok": False, "error": str(exc)})
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
