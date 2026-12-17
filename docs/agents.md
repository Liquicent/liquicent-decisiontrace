# Use DecisionTrace with your AI agents

DecisionTrace works like a flight recorder for AI agents. Each time an agent makes a
choice, it keeps a record: what it was asked, what it looked at, which rules passed or
failed, who granted an exception, what it considered and turned down, who approved, and
which model did the work. Later you ask `dt why` and get the full account in plain English.

Records stay in a local store (`~/.decisiontrace`, or wherever `DT_HOME` points). Secrets
and personal data are redacted before anything is written, and model reasoning is never
stored.

There are three ways to connect an agent. Pick the one that matches how your agent runs.

## Which way fits you

| Your agent | Way to connect | Code change | Guide |
|---|---|---|---|
| You are building it in Python with the Anthropic or OpenAI SDK | [1. Wrap the SDK client](#1-agents-you-are-building) | One line, plus optional calls for rules and approvals | [SDKs](adapters/sdk.md) |
| You are building it without those SDKs, or in your own framework | [1. Record a decision block](#without-the-anthropic-or-openai-sdk) | A `with dt.decision(...)` block | [SDKs](adapters/sdk.md#without-an-sdk) |
| It is already running and sends OpenTelemetry traces | [2. Send its traces to DecisionTrace](#2-agents-that-are-already-running) | None, only a setting | [OpenTelemetry](adapters/otel.md) |
| It runs inside Claude Code | [3. Install the add-on](#claude-code) | None | [Claude Code](adapters/claude-code.md) |
| It runs inside Claude Desktop, Cursor or another MCP client | [3. Add the MCP server](#claude-desktop-cursor-and-other-mcp-clients) | None | [MCP](adapters/mcp.md) |
| Several agents or a whole team should share one store | [A shared server](#several-agents-one-store) | Depends on the way above | [Self-hosted MCP](adapters/self-hosted-mcp.md) |

All three start the same way:

```bash
pipx install liquicent-decisiontrace   # or: uv tool install liquicent-decisiontrace
dt init                                # creates the store; safe to run again
```

Inside a project's virtual environment, `pip install liquicent-decisiontrace` works too.
[Getting started](getting-started.md) covers Python versions and the
"externally-managed-environment" message.

## 1. Agents you are building

Wrap the client you already create. Nothing else in the agent changes:

```python
import anthropic
import decisiontrace as dt

client = dt.wrap(anthropic.Anthropic(), agent="refunds", kind="refund.approve")
# also works with anthropic.AsyncAnthropic(), openai.OpenAI(), openai.AsyncOpenAI()
```

`agent` names the agent in every record, so you can tell agents apart later. `kind` is the
type of decision, used by `dt log --kind` and by `dt similar`. Both are optional.

Each tool-use loop, from the first user message until the model stops calling tools,
becomes one decision. DecisionTrace records the request, the tools that ran (and any that
failed), tools the model proposed but that never ran, the model and the token usage.
Covered calls: Anthropic `messages.create`, `messages.parse`, `messages.stream` and their
`beta` versions, including the SDK's tool runner; OpenAI Chat Completions and Responses.

### Recording rules, exceptions and approvals

Your code still enforces its own rules. From inside a tool, tell DecisionTrace what
happened, so the record shows *why* the agent was allowed to act:

```python
def issue_refund(order_id: str, amount: int) -> dict:
    if amount > 500:
        dt.policy("refund.max_auto_amount", "fail", detail=f"${amount} > $500", enforced=True)
        if not approved_by_lead(order_id):
            dt.approval("rejected", by="Meera (support lead)")
            return {"status": "denied"}
        dt.exception("refund.max_auto_amount", "carrier damage", granted_by="Meera (support lead)")
        dt.approval("approved", by="Meera (support lead)")
    dt.reject("partial_refund", by="human", reason="customer asked for the full amount")
    ...
```

| Call | Records |
|---|---|
| `dt.policy(policy_id, result, detail=None, enforced=False)` | a rule that was checked, with `pass` or `fail` |
| `dt.exception(policy_id, reason, granted_by)` | a rule that was waived, and who waived it |
| `dt.approval(step="approved", by="user", detail=None)` | an approval step, such as `requested`, `approved` or `rejected` |
| `dt.reject(name, by="model", reason=None)` | an option that was considered and turned down (`by` is `model`, `human`, `policy` or `system`) |
| `dt.context(type, ref, summary=None)` | an input the decision was based on, such as an order or a ticket |

These calls attach to the decision being recorded and do nothing outside one.

### Without the Anthropic or OpenAI SDK

Use a `with` block around the decision. It is written when the block ends, and marked
`failed` if the block raises:

```python
import decisiontrace as dt

with dt.decision(
    "refund.approve",
    intent="Refund $850 for order 7731",
    agent="refunds",
    on_behalf_of="Meera (support lead)",
) as d:
    d.context("order", "shop:7731", summary="arrived crushed")
    d.policy("refund.max_auto_amount", "fail", detail="$850 > $500", enforced=True)
    d.exception("refund.max_auto_amount", "carrier damage", granted_by="Meera (support lead)")
    d.approval("approved", by="Meera (support lead)")
    d.reject("partial_refund", by="human", reason="customer asked for the full amount")
    d.action("stripe.refunds.create", summary="Full refund $850", type="api_call")
```

Recording never raises into your agent. If something goes wrong, it is written to
`~/.decisiontrace/recorder-errors.log` and the agent carries on.

Try it without an API key: `uv run python examples/refund_agent.py` from a clone of this
repository.

## 2. Agents that are already running

If the agent, or the framework it is built on, already sends OpenTelemetry traces with the
GenAI conventions (`gen_ai.*` attributes), you don't touch its code. You point its traces at
DecisionTrace.

**Step 1.** Start the receiver on the machine that will keep the records:

```bash
pipx install 'liquicent-decisiontrace[otel]'   # [otel] adds protobuf, the default for most exporters
dt ingest-otel                                 # listens on http://127.0.0.1:4318/v1/traces
```

Use `--port` to pick another port. Keep it running as a service, the way you run other
long-lived processes. The receiver has no token, so if agents on other machines send to
it, use `--host` only on a private network.

**Step 2.** Point the agent's exporter at it, then restart the agent:

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
```

If your traces already go through an OpenTelemetry Collector to another backend, add
DecisionTrace as a second exporter instead, so both keep receiving them:

```yaml
exporters:
  otlphttp/decisiontrace:
    endpoint: http://127.0.0.1:4318   # where dt ingest-otel listens

service:
  pipelines:
    traces:
      exporters: [otlp/your-backend, otlphttp/decisiontrace]
```

**What becomes a decision.** Each agent run (an `invoke_agent` span, or else the trace's
root span) becomes one decision. Tool spans become actions, and the model, token usage,
agent name and conversation id are filled in from the span attributes.

**Adding rules and approvals (optional).** If you can add span events, name them
`decisiontrace.policy`, `decisiontrace.exception`, `decisiontrace.approval` or
`decisiontrace.rejected`, and set the attributes `decisiontrace.intent` and
`decisiontrace.decision_kind` on the agent span. The full mapping is in
[OpenTelemetry](adapters/otel.md).

DecisionTrace never reads message bodies, system instructions or tool results from spans,
and it hashes tool arguments. Sending the same spans twice does not create duplicates.

Saved spans from a collector's file exporter can be loaded with
`dt ingest-otel --file spans.json`. Example: `uv run python examples/otel_agent.py`.

## 3. Agents inside Claude Code, Claude Desktop or Cursor

### Claude Code

```bash
dt install claude-code                     # every project
dt install claude-code --scope project     # only this repository, committed
```

Restart Claude Code and work as usual. Hooks record every turn: your request, the files
read and changed, permission checks, what you approved or denied, and the git commit before
and after. Claude also logs decisions that involve a rule, limit, exception, approval or a
choice between options on its own, with no prompt to add. Subagents get their own linked
decisions.

Prefer plugins? In Claude Code run `/plugin marketplace add Liquicent/liquicent-decisiontrace`
and then `/plugin install decisiontrace@decisiontrace`. Use the plugin or
`dt install claude-code`, not both. Details: [Claude Code](adapters/claude-code.md).

### Claude Desktop, Cursor and other MCP clients

```bash
dt install claude-desktop
dt install cursor
```

Restart the app. DecisionTrace runs as an MCP server with three tools: `record`, `recall`
(past decisions like this one) and `outcome`. The model logs decisions on its own, and you
can ask things like *"How did we handle the last refund over the limit?"*

Any other MCP client can start the server with `uvx liquicent-decisiontrace`, or print its
settings with `dt mcp --config cursor`. Details: [MCP](adapters/mcp.md).

`dt auto off` stops the model from logging on its own in all of these; `dt auto on` turns it
back on. `dt uninstall claude-code` (or `claude-desktop`, `cursor`) stops recording and keeps
what was recorded.

## Several agents, one store

- **On one machine.** Point every agent at the same store with `DT_HOME`
  (for example `DT_HOME=/srv/decisiontrace`). Several processes can write to it at once.
- **Agents that send OpenTelemetry traces.** Send them all to one `dt ingest-otel`. Each
  record keeps the agent's name from `gen_ai.agent.name`.
- **A team, or Claude.ai and ChatGPT workspaces.** Run `dt mcp --http` on your own server,
  with a token, and connect Claude.ai, ChatGPT, Claude Code and your own MCP agents to it.
  Setup, Docker and security: [Self-hosted MCP](adapters/self-hosted-mcp.md).

Give each agent its own name (`agent=` in the SDK, `gen_ai.agent.name` in traces) so its
decisions are easy to find later.

## Check that it works

```bash
dt log                        # recent decisions, newest first
dt why <id>                   # the full account of one decision
dt similar <id>               # past decisions like it
dt ask "which refunds went over the limit this week?"
dt verify                     # check the store has not been tampered with
```

Nothing in `dt log`? For Claude Code run `dt drain`, and check
`~/.decisiontrace/hook-errors.log`. For the SDK, check
`~/.decisiontrace/recorder-errors.log`. Make sure the agent and `dt` use the same `DT_HOME`.

## Next

- Record what happened afterwards: [Outcome detection](outcomes.md)
- What each field means: [Concepts](concepts.md)
- What is stored and what is not: [Privacy & security](privacy.md)
