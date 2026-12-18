"""MCP over HTTP: this machine only, no tokens, tool filtering, attribution."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from typer.testing import CliRunner

from decisiontrace.cli import app as cli
from decisiontrace.config import load_config
from decisiontrace.local import is_loopback
from decisiontrace.mcp_http import ServeError, build_app
from decisiontrace.model import DecisionTrace
from decisiontrace.store import Store

H = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
LOCAL = {"base_url": "http://127.0.0.1:8765", "client": ("127.0.0.1", 50000)}
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    },
}


def rpc(method: str, params: dict[str, Any] | None = None, id_: int = 2) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "method": method, **({"params": params} if params else {})}


def local(app: Any, **kw: Any) -> TestClient:
    return TestClient(app, **(LOCAL | kw))


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DT_HOME", str(tmp_path / "dt"))
    return tmp_path / "dt"


def test_health_says_nothing(home: Path) -> None:
    with local(build_app()) as c:
        r = c.get("/healthz")
    assert r.status_code == 200 and r.text == "ok"


def test_local_client_works_without_a_token(home: Path) -> None:
    with local(build_app()) as c:
        ok = c.post("/mcp", json=INIT, headers=H)
        assert (
            ok.status_code == 200 and ok.json()["result"]["serverInfo"]["name"] == "decisiontrace"
        )
        r = c.post("/mcp", json=rpc("tools/list"), headers=H)
        assert {t["name"] for t in r.json()["result"]["tools"]} == {"record", "recall", "outcome"}


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.20", "10.0.0.5", "dt.acme.com", ""])
def test_refuses_to_listen_beyond_this_machine(home: Path, host: str) -> None:
    with pytest.raises(ServeError, match="only this machine"):
        build_app(host=host)


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "::1", "[::1]", "localhost"])
def test_loopback_addresses_are_allowed(home: Path, host: str) -> None:
    assert is_loopback(host)
    build_app(host=host)


def test_requests_from_other_machines_are_refused(home: Path) -> None:
    # e.g. a reverse proxy or port forward from another host
    with local(build_app(), client=("203.0.113.9", 40000)) as c:
        r = c.post("/mcp", json=INIT, headers=H)
    assert r.status_code == 403


def test_public_host_header_is_refused(home: Path) -> None:
    # a reverse proxy that passes its public name, or a DNS-rebinding page
    with local(build_app(), base_url="https://dt.acme.com") as c:
        assert c.post("/mcp", json=INIT, headers=H).status_code != 200
    with local(build_app(), base_url="http://evil.example") as c:
        assert c.post("/mcp", json=INIT, headers=H).status_code != 200


def test_no_secret_url(home: Path) -> None:
    with local(build_app()) as c:
        assert c.post(f"/t/{'t' * 40}/mcp", json=INIT, headers=H).status_code == 404


def test_record_through_http_keeps_who_it_was_for(home: Path) -> None:
    call = rpc(
        "tools/call",
        {
            "name": "record",
            "arguments": {
                "intent": "Refund $850 for order 7731",
                "kind": "refund.approve",
                "rules": [{"rule": "refund.max_auto_amount", "result": "fail"}],
                "on_behalf_of": "Meera (support lead)",
                "agent": "local-agent",
            },
        },
    )
    with local(build_app(client_name="local http client")) as c:
        r = c.post("/mcp", json=call, headers=H)
        assert r.status_code == 200 and not r.json()["result"]["isError"]
    with Store.open(load_config(home)) as s:
        traces = [
            t
            for t in s.records(record_type="decision", newest_first=False)
            if isinstance(t, DecisionTrace)
        ]
        assert s.verify().ok
    (first,) = traces
    assert first.actor_time.on_behalf_of and first.actor_time.on_behalf_of.name == "Meera"
    assert first.actor_time.client and first.actor_time.client.name == "local http client"


def test_tools_can_be_limited(home: Path) -> None:
    with local(build_app(tools=["record", "outcome"])) as c:
        r = c.post("/mcp", json=rpc("tools/list"), headers=H)
        assert {t["name"] for t in r.json()["result"]["tools"]} == {"record", "outcome"}
        call = rpc("tools/call", {"name": "recall", "arguments": {"query": "refund"}}, id_=3)
        body = c.post("/mcp", json=call, headers=H).json()
        assert "error" in body or body["result"]["isError"]
    with pytest.raises(ValueError, match="unknown tool"):
        build_app(tools=["record", "delete_everything"])


def test_cli_refuses_open_network(home: Path) -> None:
    r = CliRunner().invoke(cli, ["mcp", "--http", "--host", "0.0.0.0"])
    assert r.exit_code == 1 and "only this machine" in r.output and "/teams/" in r.output


@pytest.mark.parametrize(
    "args",
    [
        ["mcp", "--new-token"],
        ["mcp", "--http", "--token", "t" * 40],
        ["mcp", "--http", "--allowed-host", "dt.acme.com"],
        ["mcp", "--http", "--access-log"],
    ],
)
def test_cli_shared_server_options_are_gone(home: Path, args: list[str]) -> None:
    r = CliRunner().invoke(cli, args)
    assert r.exit_code == 1 and "removed" in r.output and "/teams/" in r.output


def test_cli_help_does_not_offer_team_options(home: Path) -> None:
    r = CliRunner().invoke(cli, ["mcp", "--help"])
    assert r.exit_code == 0
    for gone in ("--token", "--new-token", "--allowed-host", "--access-log"):
        assert gone not in r.output


def test_ingest_otel_refuses_open_network(home: Path) -> None:
    r = CliRunner().invoke(cli, ["ingest-otel", "--host", "0.0.0.0"])
    assert r.exit_code == 1 and "only this machine" in r.output
