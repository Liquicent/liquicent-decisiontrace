"""Two gaps a user found: a long request lost its last points, and a turn in which Claude
logged a structured decision was still filed as a plain conversation."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from decisiontrace.adapters.claude_code import hook
from decisiontrace.adapters.claude_code.drain import drain
from decisiontrace.mcp_server import record_decision
from decisiontrace.model import DecisionTrace
from decisiontrace.recall.precedent import precedent_view
from decisiontrace.store import Store

POINTS = [
    "Don't accept a new floor plan on the same lead",
    "Include restrictions in the fetched rules",
    "Allow the checker to reject requests",
    "Explain that the customer has exhausted their limits",
    "Provide an upgrade option",
]
PROMPT = (
    "For the lead intake feature, apply these rules. Each one matters for the sales team, "
    "and we will be asked later why it works this way, so please keep all of them:\n\n"
    + "\n".join(
        f"- {p}. This is required because the business agreed it with the client "
        f"in the last review and it must stay consistent across features."
        for p in POINTS
    )
)


def _send(home: Path, payload: dict[str, Any]) -> None:
    base = {"session_id": "s-long", "cwd": str(home.parent), "prompt_id": "p1"}
    hook.run(json.dumps({**base, **payload}), home=str(home), drain=False)
    time.sleep(0.001)


def _turn(home: Path, tools: list[tuple[str, dict[str, Any], Any]]) -> list[DecisionTrace]:
    _send(home, {"hook_event_name": "UserPromptSubmit", "prompt": PROMPT})
    for i, (tool, tool_input, response) in enumerate(tools):
        common = {"tool_name": tool, "tool_input": tool_input, "tool_use_id": f"t{i}"}
        _send(home, {"hook_event_name": "PreToolUse", **common})
        _send(home, {"hook_event_name": "PostToolUse", "tool_response": response, **common})
    _send(home, {"hook_event_name": "Stop"})
    drain(home)
    with _open(home) as store:
        return [r for r in store.records() if isinstance(r, DecisionTrace)]


def _open(home: Path) -> Any:
    from decisiontrace.config import load_config

    return Store.open(load_config(home))


def test_long_request_keeps_every_point(config: Any) -> None:
    assert len(PROMPT) > 500, "longer than the old 400-character cut"
    (trace,) = _turn(config.home, [])
    asked = next(i for i in trace.context.inputs if i.type == "user_prompt")  # type: ignore[union-attr]
    for point in POINTS:
        assert point in (asked.summary or ""), point
    assert (asked.summary or "").count("\n- ") == len(POINTS), "one point per line"
    assert len(trace.intent) <= 500  # the one-line intent stays within the schema
    with _open(config.home) as store:
        view = precedent_view(store, trace)
    assert POINTS[-1] in view["request"], "recall returns the whole request"


def test_turn_that_logged_a_decision_is_filed_under_it(config: Any, monkeypatch: Any) -> None:
    monkeypatch.setenv("DT_HOME", str(config.home))
    logged = record_decision(
        "Lead intake rules for the floor plan feature",
        kind="feature.rules",
        rules=None,
    )
    response = [{"type": "text", "text": json.dumps(logged)}]
    traces = _turn(
        config.home,
        [
            (
                "mcp__plugin_decisiontrace_decisiontrace__record",
                {"intent": "Lead intake rules", "kind": "feature.rules"},
                response,
            )
        ],
    )
    turn = next(t for t in traces if t.id != logged["id"])
    assert turn.decision_kind == "feature.rules"
    assert "decision.record" in (turn.capabilities or [])
    links = [(link.type, link.target_id) for link in turn.links or []]
    assert ("context", logged["id"]) in links


def test_turn_without_a_logged_decision_is_still_a_conversation(config: Any) -> None:
    (trace,) = _turn(config.home, [])
    assert trace.decision_kind == "conversation.answer"


def test_other_mcp_record_tools_are_not_taken_for_ours(config: Any) -> None:
    traces = _turn(
        config.home,
        [("mcp__crm__record", {"kind": "crm.note"}, {"id": "01M9X979PRRR2AM3XKDWP1JWMY"})],
    )
    (trace,) = traces
    assert trace.decision_kind != "crm.note"
    assert not trace.links
