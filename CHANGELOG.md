# Changelog

All notable changes to this project are documented here. The schema has its own version
(`schema_version`), independent of the package version.


## Unreleased

### Optional sync to DecisionTrace Cloud

- **Added:** `dt login` signs this machine in to DecisionTrace Cloud, the Liquicent team
  version, with a short code approved in the browser. The token is kept in
  `cloud-credentials.json` in the store directory, readable by you only. There is no
  built-in server address: give one with `--server`, `DT_CLOUD_SERVER` or `[cloud] server`
  in `config.toml`. `https://` is required except for a server on this machine.
- **Added:** `dt sync` sends the records the server doesn't have yet, oldest first, exactly
  as `dt export` writes them (with hash-chain fields), in batches of up to 1,000. Safe to
  run again; `--status` shows what is waiting and the team's usage without sending. When the
  team's plan pauses uploads it says so, keeps the rest on this machine and exits with 3.
- **Added:** `dt logout` revokes the machine on the server and deletes the token.
- Nothing is sent unless you run these. Everything else works offline and signed out, and
  every listener still answers this machine only. Docs: new
  [Sync to DecisionTrace Cloud](docs/cloud-sync.md) page, linked from
  [DecisionTrace for teams](docs/teams.md).

## 0.2.0 — 2026-12-18

The open-source DecisionTrace becomes a tool for one person on one machine. If you ran the
shared server, read [Upgrading](docs/upgrading.md) before you upgrade.

### One person, one machine

The open-source DecisionTrace now runs for one person on one machine. Sharing decisions
across a team moves to the Liquicent team version ([DecisionTrace for teams](docs/teams.md)).

- **Removed:** the shared MCP server. `dt mcp --http` no longer takes `--token`,
  `--new-token`, `--allowed-host` or `--access-log` (they now stop with a message), the
  secret URL `/t/<token>/mcp` is gone, and `deploy/self-hosted-mcp/` (Docker, Caddy) is
  deleted. Claude.ai and ChatGPT workspace connectors are no longer supported here.
- **Changed:** `dt mcp --http` listens on a loopback address only (`127.0.0.1`, `::1`,
  `localhost`), refuses any other `--host`, answers only requests from this machine and
  only with a local `Host` header, and records decisions under your own user like the stdio
  server.
- **Changed:** `dt ingest-otel` likewise listens on this machine only and refuses
  `--host 0.0.0.0` or any other non-loopback address. `--file` is unchanged.
- **Unchanged:** stdio MCP (`dt mcp`, `uvx liquicent-decisiontrace`), the Claude Code hooks
  and plugin, `dt install claude-desktop|cursor`, the SDK wrappers, the Docker image for MCP
  directories, the MCP Registry entry, and every recorded decision.
- Docs: new [DecisionTrace for teams](docs/teams.md) page; the self-hosted MCP guide is
  replaced by a short note; README, user guide, agents guide, MCP, OpenTelemetry and CLI
  pages updated. [Upgrading](docs/upgrading.md) has the steps.

### Docs

- New page, [Use DecisionTrace with your AI agents](docs/agents.md), with the three
  ways to connect an agent (SDK wrapper, OpenTelemetry traces, Claude Code / Claude Desktop /
  Cursor) and how several agents share one store. Linked from the README, home page and user
  guide.

## 0.1.2 — 2026-12-17

Fixes from the first outside user of automatic logging.

- Claude Code: a long request is no longer cut at 400 characters. The redacted request is
  kept line by line up to 2,000 characters (the schema's limit for an input summary), and
  `recall` returns it as `request`, so the last points of a list are not lost.
- Claude Code: when Claude logs a structured decision with DecisionTrace's `record` tool in a
  turn, that turn is filed under the decision's kind (not `conversation.answer`) and linked to
  it. The automatic-logging guidance now names business rules, requirements and acceptance
  criteria the user gives for something being built, recorded one rule each.
- README: first user quote.
- Docs: [Upgrading](docs/upgrading.md) gives the steps from 0.1.0 to 0.1.1 for each setup;
  Claude Code users must run `dt install claude-code` again after `pipx upgrade`.

## 0.1.1 — 2026-12-15

Packaging for MCP directories and the Claude Code plugin system, and automatic decision
logging by default.

### Automatic decision logging (no prompt needed)
- Before, hooks recorded Claude Code turns, but decisions with rules, exceptions and
  approvals were only logged when the user added a prompt telling the model to call
  `record`. Now every install path asks the model to do it on its own:
  - **MCP server** (`dt install claude-desktop|cursor`, `uvx liquicent-decisiontrace`, the
    plugin): its instructions and the `record` / `recall` tool descriptions say to log such
    decisions without being asked, and to recall precedents first.
  - **`dt install claude-code`** also registers the MCP server for the same scope
    (`~/.claude.json`, `.mcp.json`, or this project's entry), and adds a `SessionStart` hook
    that puts a short note in Claude's context. `--no-mcp` installs the hooks only.
    `dt uninstall claude-code` removes both.
  - **Claude Code plugin**: the session-start hook prints the same note.
- New `dt auto on|off` (and `DT_AUTO_RECORD=0|1`, which wins) turns the automatic part off
  and on; it is saved as `auto_record` under `[capture]` in `config.toml`. Off, the note is
  not printed and the tools wait to be asked. Hooks keep recording tool calls either way.
  Existing stores without the setting count as on.

### Packaging

- `uvx liquicent-decisiontrace` starts the MCP server over stdio (new `liquicent-decisiontrace`
  command), and `dt-hook` runs the Claude Code hook (used by the plugin).
- MCP Registry: `server.json` as `io.github.Liquicent/decisiontrace`, the ownership line in the
  README, and a release step that publishes to the registry after PyPI.
- Claude Code plugin in `plugins/decisiontrace/` (hooks, session-start `dt init`, MCP server),
  with this repository as its marketplace: `/plugin marketplace add Liquicent/liquicent-decisiontrace`.
- `Dockerfile` (stdio MCP server) and `glama.json`, for directories that build and inspect servers.

## 0.1.0 — 2026-11-07

First public release, on PyPI as `liquicent-decisiontrace`.

### Record
- Open JSON Schema v0.1.0 for `DT = ⟨C, P, E, X, H, T, O⟩` plus actions, state before/after,
  typed links, inferred capabilities; outcome and correction records; OTel GenAI field mapping.
- Local SQLite store: append-only (triggers), per-store SHA-256 hash chain, `dt verify`.
- Redaction before write: secrets removed; e-mail, phone, card, PAN and Aadhaar pseudonymised.
  Model reasoning never stored; bodies opt-in and erasable outside the chain.

### Adapters
- **Claude Code**: `dt install claude-code` — stdlib-only hook (~35 ms), one decision per
  prompt, subagents as linked decisions, permission outcomes, denials, approvals, model,
  tokens, git commit before/after.
- **MCP**: `dt mcp` with `record`, `recall`, `outcome`; `dt install claude-desktop|cursor`.
- **SDKs**: `dt.wrap()` for Anthropic (incl. tool runner, async, streaming) and OpenAI
  (Chat Completions, Responses); `dt.decision()` / `dt.policy()` / `dt.exception()` /
  `dt.approval()` for any code.
- **OpenTelemetry**: `dt ingest-otel` (OTLP/HTTP JSON and protobuf, or files).
- `dt mcp --http`: self-hosted MCP server for teams (Claude.ai / ChatGPT connectors, Claude Code, agents): token by header or secret URL, tool allow-list, no access log, `/healthz`; Docker + Caddy deployment in `deploy/self-hosted-mcp/`.

### Recall
- `dt why <id|file|commit>`, `dt similar` (the paper's `Sim = αP + βX + γC + δA + εT − λΔt`),
  `dt ask` (offline filters; `--llm` with Claude), `dt outcome`, `dt eval` golden sets.
- Optional embeddings (`[embeddings]`: model2vec + sqlite-vec).

### Outcomes
- `dt outcomes detect`: outcomes from the store (overrides, reversal links, failed actions, human redos), git (reverts, merges) and business events (Stripe, Zendesk, Jira, GitHub, PagerDuty, generic JSONL); opt-in `--assume-accepted-after`. Never overrides a person's outcome.
- Verified work units (VWU): an accepted outcome record may carry `vwu` (unit, quantity, executor, quality threshold, measurement window, verification method and evidence, reversal window and cost bound). `Actor` gains `org` (the accountable organisation, e.g. a vendor) and `version` (an agent's model/prompt/tool bundle). `dt outcome --accepted --vwu UNIT`, `dt vwu` (state: provisional, final or reverted; share verified without a person), `dt outcomes detect --vwu`. Schema stays 0.1.0: every field is optional and additive.
