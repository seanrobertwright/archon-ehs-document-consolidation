"""Site configuration: parse at the boundary, fail early with one error list."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROLES = (
    "legacy",
    "my_documents",
    "corporate",
    "assessments",
    "requirements",
    "permits",
    "records",
    "new_intake",
)
MODES = ("pilot", "full", "resume", "incremental")
FACT_VALUES = ("yes", "no", "unknown")
_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
_RUN_ID = re.compile(r"^run-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}$")
_BOUNDARY = re.compile(r"^[a-z][a-z0-9-]{0,39}$")


class ConfigError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class Root:
    name: str
    role: str
    path: Path
    access: str
    required: bool


@dataclass(frozen=True)
class RestrictRule:
    root: str
    glob: str
    boundary: str


@dataclass
class Config:
    source: Path
    site: dict[str, Any]
    facts: dict[str, str]
    roots: list[Root]
    state: Path
    staging: Path
    master: Path | None
    incoming: Path | None
    accepted: Path
    decisions: Path | None
    transfer_manifest: Path | None
    mode: str
    resume_run_id: str | None
    pilot_limit: int
    hosted_ai: bool
    ai_permitted: tuple[str, ...]
    ai_provider: str | None
    ai_max_items: int
    ai_batch_size: int
    public_research: bool
    max_archive_depth: int
    max_archive_members: int
    max_archive_bytes: int
    restricted: list[RestrictRule]
    query_grants: tuple[str, ...]
    mcp_enabled: bool
    warnings: list[str] = field(default_factory=list)
    absent_roots: list[str] = field(default_factory=list)

    def root(self, name: str) -> Root:
        for root in self.roots:
            if root.name == name:
                return root
        raise KeyError(name)

    def output_paths(self) -> dict[str, Path]:
        outputs = {"state": self.state, "staging": self.staging, "accepted": self.accepted}
        if self.master is not None:
            outputs["master"] = self.master
        return outputs


def translate_path(text: str) -> str:
    """Accept both Windows and WSL spellings of the same location.

    Archon on this machine runs natively on Windows; a config written inside WSL
    (``/mnt/e/...``) is translated to ``E:/...`` and the reverse on Linux.
    """
    if os.name == "nt":
        match = re.match(r"^/mnt/([a-zA-Z])(/.*)?$", text)
        if match:
            return f"{match.group(1).upper()}:{match.group(2) or '/'}"
    else:
        match = re.match(r"^([a-zA-Z]):[\\/](.*)$", text)
        if match:
            rest = match.group(2).replace("\\", "/")
            return f"/mnt/{match.group(1).lower()}/{rest}"
    return text


def _resolve(base: Path, value: Any, label: str, errors: list[str]) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{label}: must be a non-empty path string")
        return None
    candidate = Path(translate_path(value.strip()))
    if not candidate.is_absolute():
        candidate = base / candidate
    try:
        return candidate.resolve(strict=False)
    except OSError as exc:
        errors.append(f"{label}: cannot resolve {value!r}: {exc}")
        return None


def _int(section: dict[str, Any], key: str, default: int, low: int, high: int, errors: list[str]) -> int:
    value = section.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        errors.append(f"run.{key}: must be an integer, got {value!r}")
        return default
    if not low <= value <= high:
        errors.append(f"run.{key}: {value} is outside {low}..{high}")
        return default
    return value


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _git_root(path: Path) -> Path | None:
    for candidate in [path, *path.parents]:
        if (candidate / ".git").exists():
            return candidate
    return None


def load(path: str | os.PathLike[str], *, check_filesystem: bool = True) -> Config:
    config_path = Path(translate_path(os.fspath(path))).resolve()
    errors: list[str] = []
    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError([f"config file not found: {config_path}"])
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError([f"config is not valid TOML: {exc}"])
    base = config_path.parent

    site = raw.get("site", {})
    if not isinstance(site, dict) or not str(site.get("name", "")).strip():
        errors.append("site.name: required")
        site = site if isinstance(site, dict) else {}
    facts_raw = site.get("facts", {})
    facts: dict[str, str] = {}
    if not isinstance(facts_raw, dict):
        errors.append("site.facts: must be a table of yes/no/unknown values")
    else:
        for key, value in facts_raw.items():
            if not _NAME.match(key):
                errors.append(f"site.facts.{key}: fact names are lower_snake_case")
            elif value not in FACT_VALUES:
                errors.append(f"site.facts.{key}: must be one of {FACT_VALUES}, got {value!r}")
            else:
                facts[key] = value

    paths = raw.get("paths", {})
    if not isinstance(paths, dict):
        errors.append("paths: must be a table")
        paths = {}
    state = _resolve(base, paths.get("state"), "paths.state", errors)
    staging = _resolve(base, paths.get("staging"), "paths.staging", errors)
    accepted = _resolve(base, paths.get("accepted"), "paths.accepted", errors)
    master = _resolve(base, paths["master"], "paths.master", errors) if paths.get("master") else None
    incoming = _resolve(base, paths["incoming"], "paths.incoming", errors) if paths.get("incoming") else None
    decisions = _resolve(base, paths["decisions"], "paths.decisions", errors) if paths.get("decisions") else None
    transfer = (
        _resolve(base, paths["transfer_manifest"], "paths.transfer_manifest", errors)
        if paths.get("transfer_manifest")
        else None
    )

    roots: list[Root] = []
    seen_names: set[str] = set()
    raw_roots = raw.get("roots", [])
    if not isinstance(raw_roots, list) or not raw_roots:
        errors.append("roots: at least one [[roots]] entry is required")
        raw_roots = []
    for index, entry in enumerate(raw_roots):
        label = f"roots[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{label}: must be a table")
            continue
        name = entry.get("name")
        role = entry.get("role")
        access = entry.get("access", "general")
        if not isinstance(name, str) or not _NAME.match(name):
            errors.append(f"{label}.name: lower-case identifier required, got {name!r}")
            continue
        if name in seen_names:
            errors.append(f"{label}.name: duplicate root name {name!r}")
        seen_names.add(name)
        if role not in ROLES:
            errors.append(f"{label}.role: must be one of {ROLES}, got {role!r}")
            continue
        if not isinstance(access, str) or not _BOUNDARY.match(access):
            errors.append(f"{label}.access: boundary names are lower-case identifiers, got {access!r}")
            continue
        root_path = _resolve(base, entry.get("path"), f"{label}.path", errors)
        if root_path is None:
            continue
        required = entry.get("required", role == "legacy")
        if not isinstance(required, bool):
            errors.append(f"{label}.required: must be true or false")
            required = True
        roots.append(Root(name=name, role=role, path=root_path, access=access, required=required))
    if incoming is not None and not any(r.path == incoming for r in roots):
        roots.append(Root(name="incoming", role="new_intake", path=incoming, access="general", required=False))
    if roots and not any(r.role == "legacy" for r in roots):
        errors.append("roots: one root with role 'legacy' (the local snapshot) is required")

    run = raw.get("run", {})
    if not isinstance(run, dict):
        errors.append("run: must be a table")
        run = {}
    mode = run.get("mode", "full")
    if mode not in MODES:
        errors.append(f"run.mode: must be one of {MODES}, got {mode!r}")
    resume_run_id = run.get("resume_run_id") or None
    if mode == "resume":
        if not isinstance(resume_run_id, str) or not _RUN_ID.match(resume_run_id):
            errors.append("run.resume_run_id: resume mode needs a run id like run-20260101T000000Z-abc123")
    hosted = run.get("hosted_ai", "off")
    if hosted not in ("off", "approved"):
        errors.append(f"run.hosted_ai: must be 'off' or 'approved', got {hosted!r}")
    permitted = run.get("ai_permitted_classes", [])
    if not isinstance(permitted, list) or not all(isinstance(p, str) and _BOUNDARY.match(p) for p in permitted):
        errors.append("run.ai_permitted_classes: list of access boundary names")
        permitted = []
    provider = run.get("ai_provider") or None
    if hosted == "approved" and (not permitted or not provider):
        errors.append("run.hosted_ai = 'approved' needs ai_provider and at least one ai_permitted_classes entry")
    public_research = run.get("public_research", False)
    if not isinstance(public_research, bool):
        errors.append("run.public_research: must be true or false")
        public_research = False

    restricted: list[RestrictRule] = []
    for index, entry in enumerate(raw.get("restricted", []) or []):
        label = f"restricted[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{label}: must be a table")
            continue
        root_name, glob, boundary = entry.get("root"), entry.get("glob"), entry.get("boundary")
        if root_name not in seen_names:
            errors.append(f"{label}.root: unknown root {root_name!r}")
            continue
        if not isinstance(glob, str) or not glob or ".." in glob.split("/"):
            errors.append(f"{label}.glob: a relative glob such as 'Medical/**' is required")
            continue
        if not isinstance(boundary, str) or not _BOUNDARY.match(boundary) or boundary == "general":
            errors.append(f"{label}.boundary: a restricted boundary name other than 'general' is required")
            continue
        restricted.append(RestrictRule(root=root_name, glob=glob, boundary=boundary))

    query = raw.get("query", {}) if isinstance(raw.get("query", {}), dict) else {}
    grants = query.get("grants", ["general"])
    if not isinstance(grants, list) or not all(isinstance(g, str) and _BOUNDARY.match(g) for g in grants):
        errors.append("query.grants: list of access boundary names")
        grants = ["general"]
    mcp = raw.get("mcp", {}) if isinstance(raw.get("mcp", {}), dict) else {}
    mcp_enabled = mcp.get("enabled", False)
    if not isinstance(mcp_enabled, bool):
        errors.append("mcp.enabled: must be true or false")
        mcp_enabled = False

    cfg_numbers = dict(
        pilot_limit=_int(run, "pilot_limit", 200, 1, 100000, errors),
        ai_max_items=_int(run, "ai_max_items", 500, 0, 1000000, errors),
        ai_batch_size=_int(run, "ai_batch_size", 20, 1, 200, errors),
        max_archive_depth=_int(run, "max_archive_depth", 3, 0, 10, errors),
        max_archive_members=_int(run, "max_archive_members", 5000, 1, 1000000, errors),
        max_archive_bytes=_int(run, "max_archive_mb", 512, 1, 65536, errors) * 1024 * 1024,
    )

    if errors:
        raise ConfigError(errors)

    cfg = Config(
        source=config_path,
        site=site,
        facts=facts,
        roots=roots,
        state=state,  # type: ignore[arg-type]
        staging=staging,  # type: ignore[arg-type]
        master=master,
        incoming=incoming,
        accepted=accepted,  # type: ignore[arg-type]
        decisions=decisions,
        transfer_manifest=transfer,
        mode=mode,
        resume_run_id=resume_run_id,
        hosted_ai=hosted == "approved",
        ai_permitted=tuple(permitted),
        ai_provider=provider,
        public_research=public_research,
        restricted=restricted,
        query_grants=tuple(grants),
        mcp_enabled=mcp_enabled,
        **cfg_numbers,
    )
    validate_layout(cfg, check_filesystem=check_filesystem)
    return cfg


def validate_layout(cfg: Config, *, check_filesystem: bool) -> None:
    errors: list[str] = []
    outputs = cfg.output_paths()
    names = list(outputs)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            pa, pb = outputs[a], outputs[b]
            if _inside(pa, pb) or _inside(pb, pa):
                errors.append(f"paths.{a} and paths.{b} overlap ({pa} / {pb}); keep them separate")
    for root in cfg.roots:
        for out_name, out_path in outputs.items():
            # Incoming must sit beside Master, never inside it, so promotion can swap
            # Master whole without touching new material.
            if _inside(root.path, out_path) or _inside(out_path, root.path):
                errors.append(
                    f"root {root.name!r} ({root.path}) overlaps paths.{out_name} ({out_path}); "
                    "inputs and outputs must not contain each other"
                )
    for out_name in ("state", "staging", "accepted"):
        git_root = _git_root(outputs[out_name])
        if git_root is not None:
            errors.append(f"paths.{out_name} is inside the Git working tree {git_root}; keep data outside Git")
    if check_filesystem:
        for root in cfg.roots:
            if not root.path.exists():
                if root.required:
                    errors.append(f"root {root.name!r}: required path does not exist: {root.path}")
                else:
                    cfg.absent_roots.append(root.name)
                    cfg.warnings.append(f"root {root.name!r} is configured but absent: {root.path}")
            elif not root.path.is_dir():
                errors.append(f"root {root.name!r}: not a directory: {root.path}")
            elif not os.access(root.path, os.R_OK):
                errors.append(f"root {root.name!r}: not readable: {root.path}")
        for out_name in ("state", "staging", "accepted"):
            target = outputs[out_name]
            probe = target if target.exists() else target.parent
            if probe.exists() and not os.access(probe, os.W_OK):
                errors.append(f"paths.{out_name}: not writable: {target}")
        if cfg.decisions is not None and not cfg.decisions.is_file():
            errors.append(f"paths.decisions: file not found: {cfg.decisions}")
        if cfg.transfer_manifest is not None and not cfg.transfer_manifest.is_file():
            errors.append(f"paths.transfer_manifest: file not found: {cfg.transfer_manifest}")
    if errors:
        raise ConfigError(errors)


def boundary_for(cfg: Config, root: Root, relative: str) -> str:
    from fnmatch import fnmatchcase

    rel = relative.replace("\\", "/")
    for rule in cfg.restricted:
        if rule.root == root.name and (fnmatchcase(rel, rule.glob) or fnmatchcase(rel.lower(), rule.glob.lower())):
            return rule.boundary
    return root.access
