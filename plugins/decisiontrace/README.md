# DecisionTrace plugin for Claude Code

DecisionTrace records *why* Claude Code was allowed to take each action: what you asked,
what it read and changed, which permission rules passed or failed, what it proposed but
did not do, what you approved or denied, and later what happened (kept, reverted). Ask
about it afterwards with `dt why`, `dt log` and `dt ask`.

## Install

```text
/plugin marketplace add Liquicent/liquicent-decisiontrace
/plugin install decisiontrace@decisiontrace
```

The plugin needs [uv](https://docs.astral.sh/uv/) on your `PATH`. Its hooks run a pinned
release of the `liquicent-decisiontrace` package from PyPI with `uvx`; the first session
downloads it once. To read your decisions from a terminal, install the same package:
`pipx install liquicent-decisiontrace`, then `dt log`.

If you already set DecisionTrace up with `dt install claude-code`, run
`dt uninstall claude-code` first, or every event is recorded twice.

## What runs, and what is stored

- **Hooks** on prompts, tool calls, permission requests and denials, subagents and session
  end. Each one appends a redacted line to a local queue and exits; it never blocks a tool,
  never prints to the model and never returns a decision.
- **A session-start hook** creates the local store (`~/.decisiontrace`) if it is missing,
  and adds a short note to Claude's context so it logs decisions with rules, exceptions and
  approvals through `record` on its own. There is no prompt for you to add. To turn that
  part off, run `dt auto off` (or set `DT_AUTO_RECORD=0`).
- **An MCP server** with three tools: `record`, `recall` (find similar past decisions) and
  `outcome`.

Everything stays on your machine in SQLite. There is no account, no server and no
telemetry. Secrets and personal data are redacted before anything is written, prompt
bodies are stored only if you opt in, and model reasoning is never stored. Records are
append-only and hash-chained; `dt verify` checks that none was altered.

Source, documentation and licence (Apache-2.0):
<https://github.com/Liquicent/liquicent-decisiontrace>
