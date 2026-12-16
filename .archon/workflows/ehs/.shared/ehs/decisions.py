"""Owner decisions: persisted outside every replaceable release, with evidence fingerprints."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import clock
from .config import Config
from .util import canonical_json, sha256_text, write_text_atomic

VERDICTS = ("not_applicable", "accept_candidate", "confirm_missing", "reclassify", "note")
_ACTOR = re.compile(r"^human:[A-Za-z0-9._-]{1,64}$")
_TARGET = re.compile(r"^(gap|doc)-[0-9a-f]{12}$")


class DecisionError(Exception):
    pass


def store_path(cfg: Config) -> Path:
    return cfg.state / "decisions.jsonl"


def load_all(cfg: Config) -> list[dict]:
    path = store_path(cfg)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def match(prior: list[dict], target: str, fingerprint: str) -> dict | None:
    latest = None
    for entry in prior:
        if entry["target"] == target:
            latest = entry
    if latest is None:
        return None
    state = "reused" if latest["fingerprint"] == fingerprint else "reconsider"
    return {"state": state, "decision_id": latest["decision_id"], "verdict": latest["verdict"],
            "rationale": latest["rationale"], "by": latest["by"], "at": latest["at"]}


def _refuse_generated(cfg: Config, source: Path, text: str) -> None:
    resolved = source.resolve()
    for name, out in cfg.output_paths().items():
        try:
            resolved.relative_to(out)
        except ValueError:
            continue
        if name in ("staging", "accepted", "master"):
            raise DecisionError(f"refusing corrections from inside paths.{name}; generated reports are never an import source")
    if "ehs-generated: true" in text:
        raise DecisionError("refusing a file carrying the generated-content marker")


def import_file(cfg: Config, source: Path, current_fingerprints: dict[str, str]) -> dict:
    text = source.read_text(encoding="utf-8")
    _refuse_generated(cfg, source, text)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DecisionError(f"corrections file is not JSON: {exc}")
    entries = payload.get("decisions") if isinstance(payload, dict) else None
    if not isinstance(entries, list) or not entries:
        raise DecisionError("expected {\"decisions\": [ ... ]} with at least one entry")
    errors, accepted = [], []
    for index, entry in enumerate(entries):
        label = f"decisions[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{label}: must be an object")
            continue
        target, verdict = entry.get("target"), entry.get("verdict")
        rationale, actor = entry.get("rationale"), entry.get("by")
        if not isinstance(target, str) or not _TARGET.match(target):
            errors.append(f"{label}.target: a finding id like gap-0123456789ab is required")
        elif target not in current_fingerprints:
            errors.append(f"{label}.target: {target} is not a finding of the latest run")
        if verdict not in VERDICTS:
            errors.append(f"{label}.verdict: one of {VERDICTS}")
        if not isinstance(rationale, str) or len(rationale.strip()) < 5:
            errors.append(f"{label}.rationale: a short reason is required")
        if not isinstance(actor, str) or not _ACTOR.match(actor):
            errors.append(f"{label}.by: an owner id like human:jsmith is required")
        if not errors:
            accepted.append(entry)
    if errors:
        raise DecisionError("; ".join(errors))
    existing = load_all(cfg)
    known = {e["decision_id"] for e in existing}
    added = 0
    lines = [canonical_json(e) for e in existing]
    for entry in accepted:
        fingerprint = current_fingerprints[entry["target"]]
        body = {"target": entry["target"], "verdict": entry["verdict"], "rationale": entry["rationale"].strip(),
                "by": entry["by"], "scope": entry.get("scope", "finding"), "fingerprint": fingerprint}
        decision_id = "dec-" + sha256_text(canonical_json(body))[:12]
        if decision_id in known:
            continue
        lines.append(canonical_json({**body, "decision_id": decision_id, "at": clock.now_iso(), "source": source.name}))
        added += 1
    write_text_atomic(store_path(cfg), "\n".join(lines) + ("\n" if lines else ""))
    return {"imported": added, "total": len(lines)}
