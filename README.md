<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Liquicent/liquicent-decisiontrace/main/docs/assets/logo-on-dark.svg">
    <img src="https://raw.githubusercontent.com/Liquicent/liquicent-decisiontrace/main/docs/assets/logo-on-light.svg" alt="DecisionTrace" width="320">
  </picture>
</h1>

[![PyPI](https://img.shields.io/pypi/v/liquicent-decisiontrace)](https://pypi.org/project/liquicent-decisiontrace/)
[![Python](https://img.shields.io/pypi/pyversions/liquicent-decisiontrace)](https://pypi.org/project/liquicent-decisiontrace/)
[![Licence](https://img.shields.io/github/license/Liquicent/liquicent-decisiontrace?label=licence)](https://github.com/Liquicent/liquicent-decisiontrace/blob/main/LICENSE)
[![CI](https://github.com/Liquicent/liquicent-decisiontrace/actions/workflows/ci.yml/badge.svg)](https://github.com/Liquicent/liquicent-decisiontrace/actions/workflows/ci.yml)
[![Docs](https://img.shields.io/badge/docs-read-2BB3A3)](https://liquicent.github.io/liquicent-decisiontrace/)

<!-- mcp-name: io.github.Liquicent/decisiontrace -->

**Record *why* your AI made a decision, at the moment it's made — then ask `dt why` later.**

> "It helps knowing what decision was taken and why, especially if a similar one is needed
> much later or in another feature."
> — Ishwar S, Unsolved.network

Logs tell you *what* an agent did. DecisionTrace records *why it was allowed to*: what it
was asked, what it looked at, which rules passed or failed, who granted an exception, what
it considered and rejected, who approved — and what happened next. Everything stays on your
machine, in an append-only, tamper-evident store.

```text
$ dt why c1a90b2
Why: Fix timezone bug in invoice due-date calculation

On 15 Oct 2026 09:30 UTC, Claude Code made a code change for Praveen (model claude-sonnet-5-5, took 8 min, cost $0.37).

It was based on the request "Due dates are a day early for users in IST"; file src/billing/due_dates.py; file tests/test_due_dates.py.

Rules checked (2) — passed: Edit(src/**), Bash(uv run pytest:*).

Considered and rejected:
  - Add +1 day offset for IST users — rejected by model: Patches the symptom; breaks other timezones

No human approval was recorded.

What was done (2 actions): Use aware datetimes in user timezone; uv run pytest tests/test_due_dates.py (12 passed).
Resulting state: git.commit c1a90b2.

Outcome: reverted.
  2026-10-15: reverted — Broke month-end invoices for UTC-8 customers; reverted in c77d013
```

## Five minutes to `dt why`

```bash
pipx install liquicent-decisiontrace   # or: uv tool install liquicent-decisiontrace
dt install claude-code        # hooks + MCP server; decisions log automatically, no prompt needed
```

On Debian, Ubuntu or Homebrew Python, plain `pip install` is refused
("externally-managed-environment"); `pipx` or `uv tool` installs `dt` in its own
environment. Get pipx with `sudo apt install pipx` or `brew install pipx`, then run
`pipx ensurepath` and open a new terminal. Inside a virtual environment, `pip install`
works as usual.

Already on 0.1.0? `pipx upgrade liquicent-decisiontrace`, then run `dt install claude-code`
again to get automatic logging; [Upgrading](docs/upgrading.md) has the steps for every setup.

The [user guide](docs/user-guide.md) walks through setup, recording, recall, outcomes,
verified work units, step by step.

Use Claude Code as usual: there is no prompt to add. Hooks record every turn, and Claude logs
decisions that involve a rule, limit, exception, approval or choice between options on its
own. `dt auto off` stops the automatic part; `dt uninstall claude-code` stops everything.
Then:

```bash
dt log                        # today's decisions, grouped by what you asked
dt why <id | file | commit>   # the full account of one decision
dt similar <id>               # past decisions like it, with a similarity breakdown
dt ask "what did we revert last week?"
dt outcomes detect --git .    # fill in outcomes from reverts, merges, overrides
dt vwu                        # verified work units: delivered, accepted, reversible
dt verify                     # recompute the hash chain
```

No Claude Code? Try the showcase without an API key:

```bash
git clone https://github.com/Liquicent/liquicent-decisiontrace && cd liquicent-decisiontrace
uv sync
uv run python examples/refund_agent.py     # an agent refunds $850, over a $500 limit
uv run dt why "$(uv run dt log -n 1 | awk '{print $3}')"
```

## Works with your AI agents

Record why each agent acted, whether you're building it, already running it, or using it
inside your coding tools. Records stay on your machine. Every setup starts with the same
two commands:

```bash
pipx install liquicent-decisiontrace   # or: uv tool install liquicent-decisiontrace
dt init                                # creates the store; safe to run again
```

| Your agent | How to connect | Code change |
|---|---|---|
| You're building it with the Anthropic or OpenAI SDK | [Wrap the client](#agents-youre-building) | One line |
| It's already running and sends OpenTelemetry traces | [Send its traces to `dt ingest-otel`](#agents-that-are-already-running) | None |
| It runs in Claude Code, Claude Desktop or Cursor | [`dt install`](#agents-in-claude-code-claude-desktop-or-cursor) | None |

### Agents you're building

Wrap your Anthropic or OpenAI client and each tool-use loop is saved as one decision. Add a
line inside a tool to record the rule it checked, any exception and who approved it.

```python
import anthropic
import decisiontrace as dt

client = dt.wrap(anthropic.Anthropic(), agent="refunds", kind="refund.approve")


def issue_refund(order_id: str, amount: int) -> dict:
    if amount > 500:
        dt.policy("refund.max_auto_amount", "fail", detail=f"${amount} > $500", enforced=True)
        dt.exception("refund.max_auto_amount", "carrier damage", granted_by="Meera (support lead)")
        dt.approval("approved", by="Meera (support lead)")
    ...
```

`dt.wrap` also takes `AsyncAnthropic`, `openai.OpenAI` and `AsyncOpenAI`. Not using those
SDKs? Put the work in a `with dt.decision(...)` block instead.

### Agents that are already running

If your agent already sends OpenTelemetry GenAI traces, point them at DecisionTrace. No code
changes.

```bash
pipx install 'liquicent-decisiontrace[otel]'
dt ingest-otel                                    # listens on http://127.0.0.1:4318
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318   # in the agent's environment
```

Already sending traces through an OpenTelemetry Collector? Add DecisionTrace as a second
exporter, and your current tracing tool keeps getting the same traces.

### Agents in Claude Code, Claude Desktop or Cursor

One command adds DecisionTrace, and decisions are recorded automatically as you work.

```bash
dt install claude-code
dt install claude-desktop
dt install cursor
```

### Running many agents?

On one machine, point them at one store (`DT_HOME`) or one `dt ingest-otel` receiver. Give
each agent its own name (`agent=` in the SDK, `gen_ai.agent.name` in traces) so its decisions
are easy to find later.

**[Read the full agents guide](docs/agents.md)**, also on the
[docs site](https://liquicent.github.io/liquicent-decisiontrace/agents/), for step-by-step
setup and the Collector config.

## Where decisions come from

| You use | Do this | Guide |
|---|---|---|
| Claude Code | `dt install claude-code` | [docs/adapters/claude-code.md](docs/adapters/claude-code.md) |
| Claude Code, as a plugin | `/plugin marketplace add Liquicent/liquicent-decisiontrace`, then `/plugin install decisiontrace@decisiontrace` | [docs/adapters/claude-code.md](docs/adapters/claude-code.md#as-a-claude-code-plugin) |
| Claude Desktop, Cursor, any MCP client | `dt install claude-desktop` / `dt install cursor`, or `uvx liquicent-decisiontrace` as the server command | [docs/adapters/mcp.md](docs/adapters/mcp.md) |
| Anthropic or OpenAI SDK | `client = dt.wrap(client)` | [docs/adapters/sdk.md](docs/adapters/sdk.md) |
| OpenTelemetry GenAI spans | `dt ingest-otel`, point your exporter at it | [docs/adapters/otel.md](docs/adapters/otel.md) |
| Anything else | `with dt.decision(...) as d:` | [docs/adapters/sdk.md](docs/adapters/sdk.md#without-an-sdk) |

DecisionTrace runs for one person on one machine. For a team sharing one store, with a
sign-in for each person and a dashboard, see [DecisionTrace for teams](docs/teams.md). If your
team already uses it, `dt login` and `dt sync` send your records there
([Sync to DecisionTrace Cloud](docs/cloud-sync.md)).

## The record

Every decision is `DT = ⟨C, P, E, X, H, T, O⟩`:

| | Field | Example |
|---|---|---|
| C | context | ticket 88412, order 7731, VIP customer |
| P | policies | `refund.max_auto_amount` → fail |
| E | exceptions | limit waived by the support lead: carrier damage |
| X | alternatives | partial refund of $500, rejected |
| H | human path | approval requested → approved after 9 min |
| T | actor & time | refunds agent, model, tokens, cost |
| O | outcome | pending → accepted (added later with `dt outcome`) |

The schema is an open standard — [schema/README.md](schema/README.md) — with field names
mapped to OpenTelemetry GenAI conventions.

## Principles

- **Captured at execution time.** Rejected options and approvals can't be rebuilt later.
- **Append-only, tamper-evident.** Outcomes and corrections are new linked records; every
  record carries the previous one's hash. `dt verify` recomputes the chain.
- **On top of your tools, not in front of them.** No gateway, no proxy. Hooks, spans and SDK
  callbacks you already have.
- **Local-first.** SQLite in `~/.decisiontrace`. No account, no server, no telemetry.
- **Private by default.** Secrets and personal data are redacted before anything is
  written; prompt bodies are stored only if you opt in; model reasoning is never stored.

## What it is not

Not a gateway or policy enforcer (your code and your tools enforce; DecisionTrace records),
not an observability dashboard, not a hosted service. Team-wide recall, trust scores and
reports are [Liquicent](https://liquicent.com)'s job — *DecisionTrace records. Valence
reveals. Liquicent learns.*

## Status

0.2.0 on PyPI, alpha. Docs: <https://liquicent.github.io/liquicent-decisiontrace/>.
Built in the open: [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md),
[docs/progress-log.md](docs/progress-log.md), [CHANGELOG.md](CHANGELOG.md).

Apache-2.0. Contributions under the [DCO](CONTRIBUTING.md#developer-certificate-of-origin-dco).
