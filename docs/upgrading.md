# Upgrading

Upgrading never touches your recorded decisions: the store is append-only and every
version reads it as it is. What you need to do depends on how you set DecisionTrace up.

## To 0.1.2 (long requests kept whole)

0.1.2 keeps a long request whole instead of cutting it at 400 characters, and files a
Claude Code turn under the decision Claude logged in it.

| You set it up with | Do this |
|---|---|
| `dt install claude-code`, already re-run for 0.1.1 | `pipx upgrade liquicent-decisiontrace`, then restart Claude Code |
| `dt install claude-code`, still on 0.1.0 | Follow the 0.1.1 steps below; they get you 0.1.2 too |
| `dt install claude-desktop` or `dt install cursor` | `pipx upgrade liquicent-decisiontrace`, then restart the app |
| `uvx liquicent-decisiontrace` in an MCP config | With `@latest` in `args`, restart the app; otherwise run `uvx --refresh liquicent-decisiontrace` once |
| The Claude Code plugin | `/plugin marketplace update decisiontrace`, then update the plugin from `/plugin` (it now pins 0.1.2) |

## To 0.1.1 (automatic decision logging)

0.1.1 makes decision logging automatic: the AI app logs decisions that involve a rule,
limit, exception, approval or a choice between options on its own, with no prompt from
you. To get it from 0.1.0:

| You set it up with | Do this |
|---|---|
| `dt install claude-code` | `pipx upgrade liquicent-decisiontrace`, then run `dt install claude-code` again (same `--scope` as before), then restart Claude Code |
| `dt install claude-desktop` or `dt install cursor` | `pipx upgrade liquicent-decisiontrace`, then restart the app |
| `uvx liquicent-decisiontrace` in an MCP config | Change the server's `args` to `["liquicent-decisiontrace@latest"]`, or run `uvx --refresh liquicent-decisiontrace` once, then restart the app |
| The Claude Code plugin | Nothing, unless you installed it before 2026-12-16 06:33 UTC: then uninstall it and install it again (`/plugin uninstall decisiontrace@decisiontrace`, `/plugin marketplace update decisiontrace`, `/plugin install decisiontrace@decisiontrace`) |

If you installed with `uv tool install`, use `uv tool upgrade liquicent-decisiontrace` in
place of `pipx upgrade`. Check the result with `dt version` (it should say 0.1.1) and
`dt auto` (it should say automatic logging is on).

Why Claude Code needs the second step: `pipx upgrade` updates the hook code in place, but
0.1.0's `dt install claude-code` did not add the MCP server (the `record` tool) or the
session-start note that asks Claude to use it. Running the install again adds both. It is
safe to repeat: it replaces only DecisionTrace's own entries and keeps your other hooks,
MCP servers and settings, with a backup next to each file it changes.

Automatic logging is on after the upgrade even if your `~/.decisiontrace/config.toml` was
written by 0.1.0. To keep the old behaviour (log only when asked), run `dt auto off`.

## Any upgrade

```bash
pipx upgrade liquicent-decisiontrace    # or: uv tool upgrade liquicent-decisiontrace
dt version
```

Then check this page for a section on the version you upgraded to, and restart the AI app
so it starts the new version.
