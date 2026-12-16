"""Optional local stdio MCP adapter over the read-only query functions.

Disabled unless the site config sets [mcp] enabled = true. No network listener,
no file paths, no SQL, no writes, no acceptance.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable

from . import ENGINE_VERSION, db, query
from .config import Config

PROTOCOL = "2025-06-18"

TOOLS: dict[str, dict] = {
    "search": {"description": "Full-text search over permitted staged evidence. Returns document ids, anchors and snippets.",
               "inputSchema": {"type": "object", "properties": {"text": {"type": "string", "minLength": 2, "maxLength": 200},
                                                                "limit": {"type": "integer", "minimum": 1, "maximum": 100}},
                               "required": ["text"], "additionalProperties": False}},
    "families": {"description": "Groups of near matches, editions, signed variants and format pairs (never merged).",
                 "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    "evidence": {"description": "Source facts, occurrences, staged copies, relationships and anchored excerpts for one document id.",
                 "inputSchema": {"type": "object", "properties": {"doc_id": {"type": "string", "pattern": "^doc-[0-9a-f]{12}$"}},
                                 "required": ["doc_id"], "additionalProperties": False}},
    "program_overview": {"description": "Corporate direction, site candidates, blank forms, records and finding counts for a program.",
                         "inputSchema": {"type": "object", "properties": {"program": {"type": "string", "maxLength": 80}},
                                         "required": ["program"], "additionalProperties": False}},
    "requirements": {"description": "Expected documentation components with basis, authority and applicability.",
                     "inputSchema": {"type": "object", "properties": {"program": {"type": "string", "maxLength": 80}}, "additionalProperties": False}},
    "gaps": {"description": "Gap register entries, optionally filtered by status or program. Documentation coverage only.",
             "inputSchema": {"type": "object", "properties": {"status": {"type": "string"}, "program": {"type": "string", "maxLength": 80}},
                             "additionalProperties": False}},
    "decisions": {"description": "Owner decisions attached to findings, with reuse or reconsider state.",
                  "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
}


class Adapter:
    def __init__(self, cfg: Config):
        if not cfg.mcp_enabled:
            raise PermissionError("the MCP adapter is disabled; set [mcp] enabled = true in the site config to use it")
        self.cfg = cfg
        self.conn = db.connect(cfg.state)
        self.conn.execute("PRAGMA query_only = ON")
        self.model = query.open_model(cfg, self.conn, None)

    def call(self, name: str, args: dict[str, Any]) -> Any:
        spec = TOOLS.get(name)
        if spec is None:
            raise query.QueryError(f"unknown tool {name}")
        allowed = set(spec["inputSchema"]["properties"])
        extra = set(args) - allowed
        if extra:
            raise query.QueryError(f"unexpected arguments: {sorted(extra)}")
        for key in spec["inputSchema"].get("required", []):
            if key not in args:
                raise query.QueryError(f"missing argument: {key}")
        handlers: dict[str, Callable[[], Any]] = {
            "search": lambda: query.search(self.conn, self.model, str(args["text"]), int(args.get("limit", 20))),
            "families": lambda: query.families(self.model),
            "evidence": lambda: query.evidence(self.conn, self.model, str(args["doc_id"])),
            "program_overview": lambda: query.program_overview(self.model, str(args["program"])),
            "requirements": lambda: query.requirements(self.model, args.get("program")),
            "gaps": lambda: query.gaps(self.model, args.get("status"), args.get("program")),
            "decisions": lambda: query.decisions_view(self.model),
        }
        return handlers[name]()

    def handle(self, message: dict) -> dict | None:
        method, mid = message.get("method"), message.get("id")
        if mid is None:
            return None  # notifications need no answer
        try:
            if method == "initialize":
                result = {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                          "serverInfo": {"name": "ehs-document-query", "version": ENGINE_VERSION},
                          "instructions": "Read-only EHS staged-evidence queries. Results honor access grants. Findings are not compliance determinations."}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": [{"name": n, **spec} for n, spec in TOOLS.items()]}
            elif method == "tools/call":
                params = message.get("params") or {}
                try:
                    payload = self.call(params.get("name", ""), params.get("arguments") or {})
                    result = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=1)}], "isError": False}
                except query.QueryError as exc:
                    result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
            return {"jsonrpc": "2.0", "id": mid, "result": result}
        except Exception as exc:  # never crash the stdio loop
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(exc)[:300]}}


def serve(cfg: Config) -> None:
    adapter = Adapter(cfg)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            reply = adapter.handle(message)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
