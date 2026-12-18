# MCP server

`dt mcp` runs a local MCP server (stdio) named `decisiontrace` with three tools:

| Tool | Use it to |
|---|---|
| `record` | Write a decision from a client without hooks: intent, rules checked (pass/fail), exceptions and who granted them, rejected options, approvals, actions, outcome |
| `recall` | Ask "have we decided something like this before?" — returns precedents with their rules, exceptions, approval path and outcome, not just text. Pass a decision id to rank by the DecisionTrace similarity function instead |
| `outcome` | Attach what happened to a past decision |

Logging is automatic by default: the server's instructions and the `record` and `recall`
tool descriptions tell the model to log decisions that involve a rule, limit, exception,
approval or a choice between options on its own, without being asked, and to recall
precedents first. You don't add a prompt or a custom instruction. The model is told to
record facts only, never secrets or its own reasoning, and everything is redacted before it
reaches the local store.

`dt auto off` (or `DT_AUTO_RECORD=0` in the server's environment) switches the server to
record only when asked; `dt auto on` switches it back. Restart the app after changing it.

## Setup

```bash
dt install claude-desktop      # writes claude_desktop_config.json (backup kept)
dt install cursor              # writes ~/.cursor/mcp.json
dt mcp --config claude-code    # prints: claude mcp add --scope user decisiontrace -- …
```

Restart the app. Decisions are now logged as they are made. You can also ask, for example: *"How did we handle the last refund over the
limit?"* — the model calls `recall` and answers with the past decision, who waived the
limit and why.

To print the JSON for any other MCP client: `dt mcp --config cursor`.

Without installing anything first, any MCP client that runs commands can start the server
with `uvx liquicent-decisiontrace` (needs [uv](https://docs.astral.sh/uv/)):

```json
{ "mcpServers": { "decisiontrace": { "command": "uvx", "args": ["liquicent-decisiontrace"] } } }
```

The server is listed in the official MCP Registry as `io.github.Liquicent/decisiontrace`
(`server.json` at the repository root), and the repository's `Dockerfile` runs the same
stdio server in a container for directories that inspect servers that way.
Remove with `dt uninstall claude-desktop` / `dt uninstall cursor`.

To upgrade: after `pipx upgrade liquicent-decisiontrace`, restart the app. With `uvx`,
write `liquicent-decisiontrace@latest` in `args` (or run `uvx --refresh liquicent-decisiontrace`
once), because `uvx` otherwise keeps using the version it cached. See [Upgrading](../upgrading.md).

## Example `recall` result

```json
{
  "precedents": [
    {
      "id": "01M53…",
      "kind": "refund.approve",
      "intent": "Refund $850 for order 7731, parcel crushed in transit",
      "rules": [{"rule": "refund.max_auto_amount", "result": "fail",
                 "detail": "Amount $850 exceeds the $500 limit"}],
      "exceptions": [{"rule": "refund.max_auto_amount", "waived_by": "Meera",
                      "role": "support lead", "reason": "VIP and carrier damage confirmed"}],
      "approval_path": [{"step": "requested", "by": "refunds agent"},
                        {"step": "approved", "by": "Meera"}],
      "outcome": "accepted",
      "score": 0.97
    }
  ]
}
```


## Local HTTP

Some MCP clients on your machine speak HTTP instead of stdio. For them, run the same tools
over HTTP on this machine only:

```bash
dt mcp --http                      # http://127.0.0.1:8765/mcp
dt mcp --http --port 9000 --tools record,outcome
```

It listens on a loopback address only (`127.0.0.1`, `::1` or `localhost`), answers requests
from this machine only, and needs no token. It refuses any other address. To share decisions
across a team, see [DecisionTrace for teams](../teams.md).
