# CLI reference

Run `dt <command> --help` for every option. Global option: `--home PATH` (or `DT_HOME`)
selects the store directory (default `~/.decisiontrace`).

## Recording

| Command | What it does |
|---|---|
| `dt init` | Create the local store (safe to run again). |
| `dt install` | Start recording: claude-code (hooks + MCP server; `--no-mcp` for hooks only), or claude-desktop / cursor (MCP server). `--scope user\|project\|local` for Claude Code. Decisions are logged automatically from the next session, with no prompt to add. |
| `dt uninstall` | Stop recording (recorded decisions are kept). For Claude Code, removes the hooks and the MCP server entry. |
| `dt auto` | Show, or turn `on` / `off`, automatic decision logging (on by default): clients are asked to log decisions with rules, exceptions and approvals on their own. `DT_AUTO_RECORD=0\|1` in the environment wins. Hooks keep recording tool calls either way. |
| `dt mcp` | Run the local MCP server (stdio), print client setup with `--config claude-desktop\|cursor\|claude-code`, or serve over HTTP on this machine only with `--http` ([local HTTP](adapters/mcp.md#local-http)). |
| `dt ingest-otel` | Receive OpenTelemetry GenAI spans (OTLP/HTTP on port 4318), or `--file` OTLP JSON. |
| `dt append` | Validate, redact and append records from `.json` / `.jsonl` files (all or nothing). |
| `dt drain` | Move queued Claude Code hook events into the store now (normally automatic). |

## Recall

| Command | What it does |
|---|---|
| `dt log` | List recent decisions, newest first (`-n`, `--kind`, `--since`). |
| `dt show` | One decision with rules, exceptions, alternatives, approvals and outcome (`--json`). |
| `dt why` | Plain-English account of a decision, by id, file path or git commit. |
| `dt similar` | Rank past decisions by similarity, with the P, X, C, A, T, Δt breakdown. |
| `dt ask` | Ask a question about your decisions. Works offline; `--llm` uses Claude. |
| `dt outcomes` (`dt outcomes detect`) | Fill in outcomes from the store, git (`--git`) and business events (`--events --preset stripe\|zendesk\|jira\|github\|pagerduty`); see [outcome detection](outcomes.md). `--vwu` records accepted delivery signals as verified work units (`--vwu-window-days`). |
| `dt outcome` | Record what happened after a decision (`--accepted`, `--reverted`, `--overridden`, `--escalated`, `--failed`, `--complained`, `--note`, `--value-usd`). With `--accepted --vwu UNIT`, also a [verified work unit](vwu.md) (`--verified-by`, `--reversal-days`, `--reversal-cost`, `--quantity`, `--quality-metric`, `--quality-threshold`, `--quality-value`, `--quality-direction`). |
| `dt vwu` | List verified work units with their state: provisional, final or reverted (`--since`, `--state`, `--json`); the footer gives the share verified without a person. |

## Integrity and data

| Command | What it does |
|---|---|
| `dt verify` | Recompute the hash chain and report any tampering. |
| `dt export` | Export every record, oldest first, with its hash-chain fields (`--jsonl`, `-o`). |
| `dt validate` | Check records against the schema and the Python models (without storing them). |
| `dt reindex` | Rebuild search indexes and compute missing embeddings (if enabled). |
| `dt eval` | Score `dt why` against a hand-checked golden set, or draft one with `--sample N`. |
| `dt schema` | Print the path of the DecisionTrace JSON Schema. |
| `dt version` | Show the package and schema versions. |

## DecisionTrace Cloud (optional)

These send records only when you run them. Everything else works offline and without
signing in. See [Sync to DecisionTrace Cloud](cloud-sync.md).

| Command | What it does |
|---|---|
| `dt login` | Sign this machine in to DecisionTrace Cloud, the Liquicent team version: shows a code to approve in the browser and keeps a token in the store directory (readable by you only). `--server ADDRESS`, or `DT_CLOUD_SERVER`, or `[cloud] server` in `config.toml`; there is no built-in address. |
| `dt sync` | Send the records the server doesn't have yet, oldest first, with their hash-chain fields. Safe to run again. `--status` shows what is waiting and the team's usage without sending; `--batch-size N` (up to 1,000). Exits with 3 when the team's plan pauses uploads; the rest wait on this machine. |
| `dt logout` | Revoke this machine's sign-in on the server and delete the token. Local records stay. |
