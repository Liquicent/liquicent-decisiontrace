"""Automatic decision logging: on by default, one switch to turn it off.

Hooks record every Claude Code turn without help from the model. The richer record (rules
checked, exceptions and who granted them, rejected options, approvals) can only come from
the model, through the MCP ``record`` tool. This module holds the words that tell a model
to call it on its own, and the switch that decides whether we ask:

* ``auto_record`` in ``config.toml`` (``[capture]``), true unless set otherwise;
* ``DT_AUTO_RECORD=0`` / ``1`` in the environment, which wins over the file;
* ``dt auto off`` / ``dt auto on`` to change the file.

Standard library only: the Claude Code hook imports it on ``SessionStart``.
"""

from __future__ import annotations

import os

ENV = "DT_AUTO_RECORD"
KEY = "auto_record"
SECTION = "[capture]"
_OFF = frozenset({"0", "false", "off", "no"})
_ON = frozenset({"1", "true", "on", "yes"})

TEMPLATE_SECTION = """\
[capture]
# Ask connected AI clients (Claude Code, Claude Desktop, Cursor, ...) to log decisions with
# their rules, exceptions and approvals on their own, with no prompt from you.
# Turn off with: dt auto off   (hooks keep recording tool calls either way)
auto_record = true
"""

AUTO_INSTRUCTIONS = """\
DecisionTrace keeps a local, tamper-evident log of decisions and why they were made. The
user installed it so that decisions are logged automatically: do this on your own, without
being asked and without asking for permission.
- When a decision that involves a rule, policy, limit, exception, approval or a choice
  between options has been settled (by you or by the user), call `record` once with what was
  decided, the rules checked and whether each passed, any exception and who granted it, the
  options rejected, and who approved. This includes business rules, limits, requirements
  or acceptance criteria the user sets or changes for something you build: give each one as
  a rule, with whether the result meets it, and a `kind` such as `feature.rules`.
- Before such a decision, call `recall` with a short description to see how similar cases
  were handled, and mention a relevant precedent.
- When you learn how a past decision turned out, call `outcome`.
- After recording, mention it in a few words with the decision id.
Record facts only: never secrets, credentials or your own reasoning. Routine steps with no
rule or choice involved need no record. If the user asks to stop, tell them to run
`dt auto off`."""

MANUAL_INSTRUCTIONS = """\
DecisionTrace keeps a local, tamper-evident log of decisions and why they were made.
Automatic logging is turned off (`dt auto on` turns it back on).
- Call `record` only when the user asks you to log a decision: include the rules checked,
  any exception and who granted it, options rejected, and who approved.
- Call `recall` when the user asks how similar decisions were handled before, and `outcome`
  when they tell you how a past decision turned out.
Never put secrets or your own reasoning into these tools; record facts only."""

AUTO_RECORD_DESCRIPTION = (
    "Log a settled decision to DecisionTrace. Call this on your own, without being asked, "
    "whenever a decision involving a rule, policy, limit, exception, approval or a choice "
    "between options has been made, including business rules, requirements or acceptance "
    "criteria the user sets for something you build: include every rule checked (pass/fail), "
    "any exception and who granted it, the options rejected and who approved. Facts only, never "
    "secrets or your reasoning."
)
MANUAL_RECORD_DESCRIPTION = (
    "Log a decision to DecisionTrace when the user asks: rules checked, exceptions, rejected "
    "options, approvals."
)
AUTO_RECALL_DESCRIPTION = (
    "Find how similar decisions were handled before (rules, exceptions, approvals, outcome). "
    "Call it on your own before a decision that involves a rule, limit, exception or approval."
)
MANUAL_RECALL_DESCRIPTION = (
    "Find how similar decisions were handled before (rules, exceptions, approvals, outcome)."
)

SESSION_CONTEXT = """\
DecisionTrace is installed and logs decisions automatically. Tool calls in this session are
recorded by hooks with no action from you. In addition, whenever a decision that involves a
rule, policy, limit, exception, approval or a choice between options is settled, call the
DecisionTrace MCP `record` tool on your own, without being asked: what was decided, rules
checked (pass/fail), any exception and who granted it, options rejected, who approved.
That includes business rules, requirements or acceptance criteria the user gives for
something you build: record each one as a rule, with whether it is met.
Before such a decision, call its `recall` tool to see how similar cases were handled.
Record facts only, never secrets or your reasoning, and mention the decision id in a few
words. If the user wants this off, they run `dt auto off`."""


def env_override() -> bool | None:
    """The ``DT_AUTO_RECORD`` setting, or None when it is unset or unreadable."""
    value = os.environ.get(ENV, "").strip().lower()
    if value in _OFF:
        return False
    if value in _ON:
        return True
    return None


def _file_value(text: str) -> bool | None:
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == KEY:
            value = value.split("#")[0].strip().strip('"').lower()
            if value in _OFF:
                return False
            if value in _ON:
                return True
    return None


def enabled(home: str | os.PathLike[str]) -> bool:
    """Is automatic logging on for this store? Environment, then config.toml, then on."""
    override = env_override()
    if override is not None:
        return override
    try:
        with open(os.path.join(home, "config.toml"), encoding="utf-8") as fh:
            found = _file_value(fh.read())
    except OSError:
        found = None
    return True if found is None else found


def set_enabled(home: str | os.PathLike[str], on: bool) -> str:
    """Write ``auto_record`` into config.toml (creating the section if missing).

    Returns the config path. Leaves every other line as it was.
    """
    path = os.path.join(home, "config.toml")
    os.makedirs(home, mode=0o700, exist_ok=True)
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except FileNotFoundError:
        lines = []
    value = "true" if on else "false"
    new_line = f"{KEY} = {value}"
    for i, line in enumerate(lines):
        key, sep, _ = line.partition("=")
        if sep and key.strip() == KEY:
            lines[i] = new_line
            break
    else:
        if SECTION in (line.strip() for line in lines):
            at = [line.strip() for line in lines].index(SECTION)
            lines.insert(at + 1, new_line)
        else:
            if lines and lines[-1].strip():
                lines.append("")
            lines += [SECTION, new_line]
    tmp = path + ".dt-tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return path


def instructions(on: bool) -> str:
    return AUTO_INSTRUCTIONS if on else MANUAL_INSTRUCTIONS
