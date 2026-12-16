# Claude Code adapter

Records one DecisionTrace per prompt you give Claude Code: what you asked, what it read, what
it changed, which permission checks ran, what was proposed but not done, what you approved
or denied, the model, tokens, and the git commit before and after.

## Install

```bash
pipx install liquicent-decisiontrace   # see Getting started if pip refuses
dt install claude-code            # all projects (~/.claude/settings.json)
dt install claude-code --scope project   # this repo, committed (.claude/settings.json)
dt install claude-code --scope local     # this repo, just you (.claude/settings.local.json)
```

Restart Claude Code, then work as usual: there is no prompt to add. The install also adds
the DecisionTrace MCP server for the same scope (`~/.claude.json` for `user`, the project's
`.mcp.json` for `project`, this project's entry in `~/.claude.json` for `local`, as
`claude mcp add` would), and a `SessionStart` hook tells Claude to log decisions that
involve a rule, limit, exception, approval or a choice between options with its `record`
tool, on its own. `--no-mcp` installs the hooks only. Then:

```bash
dt log
dt show <id>
```

Remove with `dt uninstall claude-code` (your recorded decisions are kept); it takes out the
hooks and the MCP server entry. Existing hooks, servers and settings are preserved; a backup
is written next to each file changed.

## Upgrading from 0.1.0

Run `pipx upgrade liquicent-decisiontrace`, then `dt install claude-code` again (same
`--scope`), then restart Claude Code. The upgrade alone does not add the MCP server or the
session-start note. See [Upgrading](../upgrading.md).

## Automatic logging, and turning it off

Automatic logging is on by default. Two things make it work with nothing for you to do:

1. **Hooks** record every turn (prompt, tools, permissions, approvals, git state). This
   needs no help from the model and is always on while the hooks are installed.
2. **A note at session start.** On `SessionStart` (start, resume, `/clear`, compaction) the
   hook prints a short note that Claude Code adds to Claude's context: when a decision with a
   rule, exception, approval or a choice between options is settled, call `record` without
   being asked, and `recall` before such a decision. The MCP server's own instructions and
   tool descriptions say the same. This replaces the custom prompt people used to add.

To turn the second part off, run `dt auto off` (or set `DT_AUTO_RECORD=0` where Claude
Code runs). The note is no longer printed, and the MCP tools wait to be asked. `dt auto on`
turns it back on. To stop everything, `dt uninstall claude-code`.

## As a Claude Code plugin

The same hooks also ship as a Claude Code plugin, for people who install from `/plugin`:

```text
/plugin marketplace add Liquicent/liquicent-decisiontrace
/plugin install decisiontrace@decisiontrace
```

The plugin needs [uv](https://docs.astral.sh/uv/). Its hooks run a pinned release with
`uvx --from liquicent-decisiontrace==<version> dt-hook`, a session-start hook runs `dt init`
if the store is missing and prints the automatic-logging note, and it adds the MCP server
(`record`, `recall`, `outcome`). Nothing else to set up; `dt auto off` works the same way. `uvx`
adds a few tens of milliseconds to each event compared with `dt install claude-code`. Use
one or the other: with both, every event is recorded twice. The plugin lives in
`plugins/decisiontrace/`, and `.claude-plugin/marketplace.json` makes this repository its
marketplace.

## How it works

1. On `SessionStart` the same hook prints the automatic-logging note (unless `dt auto off`)
   and records nothing.
1. A hook (`python -I -S …/hook.py`) runs on `UserPromptSubmit`, `PreToolUse`,
   `PostToolUse`, `PostToolUseFailure`, `PermissionRequest`, `PermissionDenied`,
   `SubagentStart`, `SubagentStop`, `Stop`, `StopFailure` and `SessionEnd`.
2. It redacts the event and appends one line to `~/.decisiontrace/queue/<session>.jsonl`.
   It uses only the standard library: median ~35 ms, always exits 0, prints nothing,
   never makes a decision.
3. When a turn ends, a background drain groups the events by `prompt_id`, builds the
   decision, reads model/tokens/version from the transcript, and appends it to the store.
   `dt log` and `dt show` also drain first.

## What maps where

| Claude Code | DecisionTrace |
|---|---|
| your prompt | `intent` (one-line redacted summary, up to 500 characters) + `context.inputs[user_prompt]` (hash, and the redacted request line by line up to 2,000 characters; `recall` returns it as `request`) |
| Claude calls DecisionTrace's `record` tool in that turn | the turn's `decision_kind` is the recorded decision's kind (e.g. `feature.rules`), with a `context` link to the structured decision |
| Read / Grep / Glob, WebFetch | `context.inputs` (files, URLs) |
| git HEAD at prompt / at stop | `context.state_before` / `state_after` |
| tool calls that ran | `actions` (`file_write`, `memory_write` for CLAUDE.md and `.claude/`, `tool_call`) |
| permission outcome per tool | `policies` (`permission:<Tool>`, engine `claude_code_permissions`) |
| denied, auto-denied, interrupted, blocked calls | `alternatives` with `rejected_by` human / policy / system |
| permission prompt + your answer | `human_path` (`requested`, `approved` / `rejected`, latency) |
| subagent work | its own decision, linked from the parent by a `delegation` link |
| model, tokens, Claude Code version | `actor_time.model`, `.cost`, `.client` |

`decision_kind` and `capabilities` are inferred from the tools used (e.g. `code.edit`,
`code.commit`, `harness.update`) — you never declare them.

## Never recorded

Claude's reasoning, its replies, file contents, command output. Full prompt bodies are
stored only if you set `bodies = true` in `~/.decisiontrace/config.toml`; otherwise a hash
and a redacted summary of up to 2,000 characters.

## Troubleshooting

- Nothing in `dt log`: run `dt drain`; check `~/.decisiontrace/hook-errors.log`.
- Using a custom store location: Claude Code must see the same `DT_HOME`.
- Events that fail to build are kept in `~/.decisiontrace/queue/failed/`, never dropped.
