# Review with Claude Code or Codex

The query CLI and the MCP adapter are read-only. Neither takes a file path or an SQL string from
the caller, writes state or accepts a release. Results, counts, snippets and exports honor the
access boundaries listed in `[query] grants` of the site config. A caller can narrow those grants
with `--grant` but can never widen them.

## Query CLI

```powershell
$cfg = "D:/EHS/site.toml"
python tools/ehs.py --config $cfg query runs
python tools/ehs.py --config $cfg query search "energy control periodic inspection"
python tools/ehs.py --config $cfg query program --program "Lockout Tagout"
python tools/ehs.py --config $cfg query gaps --status corporate_only
python tools/ehs.py --config $cfg query gaps --program "Hearing Conservation"
python tools/ehs.py --config $cfg query evidence doc-0123456789ab
python tools/ehs.py --config $cfg query families
python tools/ehs.py --config $cfg query requirements --program "Powered Industrial Trucks"
python tools/ehs.py --config $cfg query decisions
```

Every command prints JSON. `--run-id` selects an older run; the default is the latest finished
run.

## Cited Markdown reports

Reports are written outside the candidate, the snapshots and Master. The CLI refuses those paths.

```powershell
python tools/ehs.py --config $cfg report program --program "Lockout Tagout" --out D:/EHS/notes/loto.md
python tools/ehs.py --config $cfg report open-gaps --out D:/EHS/notes/open-gaps.md
python tools/ehs.py --config $cfg report changes --out D:/EHS/notes/changes.md
```

Each finding line cites the finding id, the source document id and anchor, and the strongest
candidate with its anchor.

## Example conversational prompts

Paste one of these into Claude Code or Codex, opened in this repository:

> Using only `python tools/ehs.py --config D:/EHS/site.toml query ...` and the permitted staged
> evidence, show me which programs have corporate direction but no located site implementation.
> Separate incomplete searches, personal working drafts and unresolved applicability. For each,
> give the source reference, the strongest local candidate, the reason for the finding and the
> proposed landing folder. Write a cited Markdown report with the `report` command outside the
> candidate. Do not modify Master, accept the release or approve any finding.

> Summarize the Lockout Tagout program: corporate direction, site procedures, blank forms,
> records and personal working copies. Quote evidence only from `query evidence` excerpts, and
> cite document ids and anchors.

> List every family where a signed and an unsigned copy, or two stated revisions, exist. Tell me
> which copy I need to choose as controlled. Do not pick one for me.

> What changed since the last accepted release? Use `report changes` and explain each owner edit,
> deletion and resolved finding.

## Optional MCP adapter

The adapter is disabled by default. It speaks MCP over stdio only and opens no network listener.

1. In the site config, set:

   ```toml
   [mcp]
   enabled = true
   ```

2. Register it with Claude Code:

   ```powershell
   claude mcp add ehs-query -- python E:/Projects/archon-ehs-document-consolidation/tools/ehs.py --config D:/EHS/site.toml mcp
   ```

   Or with Codex, in `~/.codex/config.toml`:

   ```toml
   [mcp_servers.ehs-query]
   command = "python"
   args = ["E:/Projects/archon-ehs-document-consolidation/tools/ehs.py", "--config", "D:/EHS/site.toml", "mcp"]
   ```

The adapter offers these tools: `search`, `families`, `evidence`, `program_overview`,
`requirements`, `gaps` and `decisions`. It rejects any argument that is not in a tool's schema.
It opens the state database with `PRAGMA query_only`.
