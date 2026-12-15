# Site intake and execution prompt

After the workflow is built, paste the following into the agent that operates Archon. Replace bracketed values locally. For a direct Archon launch, use the validated configuration and command produced by the builder. This brief is not Archon YAML.

Run the installed ehs-document-consolidation workflow in staging mode only. Translate this intake into its validated site config and check paths in the execution environment. If required inputs are invalid, return one preflight error list. Otherwise proceed unattended through every permitted stage. Omit unused optional roots. Record unresolved questions for later review and continue independent work. Never promote the result or wait for an interview.

## Site

[Jurisdiction, industry, workforce, shifts, operations, contractors, certifications and goals]. Treat quality documents as EHS references where relevant. Keep the online medical management system out of scope. Do not infer processes, substances, permits, thresholds or employer jurisdiction from the product description.

## Local paths

- Legacy snapshot — [required local path copied from portable drive]
- My Documents — [personal working directory or relative subfolder]
- Corporate standards and templates — [path]
- Site assessments and previous findings — [path]
- Supplied regulations, ISO texts and permits — [paths]
- Records and additional intake — [paths]
- Transfer inventory or checksums, if available — [path]
- Persistent private state — [required local path outside all inputs]
- Staging releases — [required local path outside inputs and state]
- Editable Master — [local path, read-only during staging, may be absent on first run]
- Incoming — [dedicated new material folder]
- Accepted snapshots — [separate local path]
- Prior owner corrections — [optional validated decision file]

If a named folder sits inside another root, assign the most specific role without duplicating the occurrence. Retain the originating root and all applicable roles. Report unreadable or absent configured roots. Never present a partial scan as complete.

## Run controls

- Mode — [pilot on representative copies / full initial run / resume run ID / incremental]
- Hosted use of internal material — [off by default / approved provider and permitted data classes]
- Public research — enabled for generic public queries only. Do not transmit internal text, identifiers or filenames. Check relevant official sources for the configured jurisdictions. Track retrieval failures and unresolved applicability.
- AI usage limits — [provider, usage cap and concurrency]. If unset, continue offline work and mark AI work pending. No paid fallback or local model installation.
- Restricted collections — [paths and access rules]. Isolate uncertain sensitive content.

Use hybrid organization, one verified copy per exact content group within access boundaries, cautious descriptive renaming, a dedicated My Documents view, OKF wiki, preliminary topic screening and missing-document landing folders. Preserve every original and prior release. No rewriting, formal compliance determinations or promotion.

Preserve My Documents at source and file verified copies by program. Reproduce the personal hierarchy as a browsable index. Use sibling Programs and Records trees. Store records by subject and year. Treat emails as records, flag relevant content and classify attachments separately. Limit public research to potentially missing subjects and documentation. Compare the editable master against the previous accepted snapshot and preserve manual changes and decisions.

Return the local interactive dashboard with animated walkthrough, Obsidian entry point, My Documents view, Markdown reports, reconciled release metrics, exception and missing-document registers, highest-impact questions, usage, pending work, resume instructions and candidate digest. Include Claude Code review examples and optional read-only MCP setup instructions. End the run with a reviewable candidate and no approval wait.

## Separate conversational review prompt

Using only the read-only query tools and permitted staged evidence, show me which programs have corporate direction but no located site implementation. Separate incomplete searches, personal working drafts and unresolved applicability. For each include the source reference, strongest local candidate, reason for the finding and proposed landing folder. Generate a cited Markdown report outside the candidate. Do not modify the master, accept the release or approve any finding.

