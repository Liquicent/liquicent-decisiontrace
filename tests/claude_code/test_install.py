from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from decisiontrace.adapters.claude_code.install import (
    ALL_EVENTS,
    EVENTS,
    has_mcp_server,
    install,
    installed_scopes,
    mcp_config_path,
    settings_path,
    uninstall,
)
from decisiontrace.cli import app


@pytest.fixture(autouse=True)
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    return tmp_path / "home"


EXISTING = {
    "model": "opus",
    "permissions": {"allow": ["Bash(npm test:*)"]},
    "hooks": {
        "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "my-linter"}]}],
        "Stop": [{"hooks": [{"type": "command", "command": "notify-me"}]}],
    },
}


def _write_existing(scope: str) -> Path:
    path = settings_path(scope)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(EXISTING))
    return path


def test_install_preserves_existing_settings() -> None:
    path = _write_existing("user")
    install("user")
    data = json.loads(path.read_text())
    assert data["model"] == "opus"
    assert data["permissions"] == EXISTING["permissions"]
    assert set(EVENTS) <= set(data["hooks"])
    assert data["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "my-linter"
    ours = data["hooks"]["PreToolUse"][1]
    assert ours["matcher"] == "*"
    assert "-I -S" in ours["hooks"][0]["command"]
    assert "matcher" not in data["hooks"]["UserPromptSubmit"][0]
    assert path.with_name("settings.json.dt-backup").exists()


def test_install_is_idempotent() -> None:
    install("user")
    install("user")
    data = json.loads(settings_path("user").read_text())
    assert all(len(groups) == 1 for groups in data["hooks"].values())


def test_uninstall_removes_only_ours() -> None:
    path = _write_existing("project")
    install("project")
    _, removed = uninstall("project")
    assert removed == len(ALL_EVENTS)
    assert json.loads(path.read_text()) == EXISTING


def test_uninstall_on_clean_settings_is_harmless() -> None:
    path, removed = uninstall("local")
    assert removed == 0
    assert not path.exists()


def test_installed_scopes() -> None:
    install("local")
    assert installed_scopes() == ["local"]


def test_cli_install_and_uninstall(tmp_path: Path) -> None:
    runner = CliRunner()
    home = tmp_path / "dt"
    result = runner.invoke(
        app, ["--home", str(home), "install", "claude-code", "--scope", "project"]
    )
    assert result.exit_code == 0, result.output
    assert (home / "traces.db").exists(), "install initialises the store"
    assert installed_scopes() == ["project"]
    result = runner.invoke(
        app, ["--home", str(home), "uninstall", "claude-code", "--scope", "project"]
    )
    assert "Removed 12" in result.output
    assert "Removed the DecisionTrace MCP server" in result.output
    assert runner.invoke(app, ["install", "vim"]).exit_code == 1


# --- automatic logging: SessionStart note + MCP server, so no prompt is needed --------------

CLAUDE_JSON: dict[str, Any] = {
    "numStartups": 3,
    "mcpServers": {"github": {"type": "stdio", "command": "gh-mcp"}},
    "projects": {"/elsewhere": {"allowedTools": []}},
}


def test_install_adds_session_start_note_hook() -> None:
    install("user")
    data = json.loads(settings_path("user").read_text())
    (group,) = data["hooks"]["SessionStart"]
    assert "matcher" not in group  # every start, resume, clear and compaction
    assert "-I -S" in group["hooks"][0]["command"]


def test_user_install_registers_mcp_server_keeping_the_rest(fake_home: Path) -> None:
    path = mcp_config_path("user")
    assert path == fake_home / ".claude.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(CLAUDE_JSON))
    path.chmod(0o600)
    install("user")
    data = json.loads(path.read_text())
    server = data["mcpServers"]["decisiontrace"]
    assert server["type"] == "stdio"
    assert server["args"] == ["-m", "decisiontrace", "mcp"]
    assert data["mcpServers"]["github"] == CLAUDE_JSON["mcpServers"]["github"]
    assert data["numStartups"] == 3 and data["projects"] == CLAUDE_JSON["projects"]
    assert path.stat().st_mode & 0o777 == 0o600, "keeps ~/.claude.json private"
    install("user")  # idempotent
    assert list(json.loads(path.read_text())["mcpServers"]) == ["github", "decisiontrace"]
    uninstall("user")
    assert json.loads(path.read_text()) == CLAUDE_JSON


def test_project_install_writes_mcp_json(tmp_path: Path) -> None:
    install("project")
    data = json.loads((tmp_path / ".mcp.json").read_text())
    assert data["mcpServers"]["decisiontrace"]["command"]
    assert has_mcp_server("project")
    uninstall("project")
    assert not has_mcp_server("project")


def test_local_install_registers_for_this_project_only(tmp_path: Path, fake_home: Path) -> None:
    install("local")
    data = json.loads((fake_home / ".claude.json").read_text())
    assert "mcpServers" not in data
    project = data["projects"][str(tmp_path.resolve())]
    assert "decisiontrace" in project["mcpServers"]
    uninstall("local")
    assert not has_mcp_server("local")


def test_custom_home_reaches_the_mcp_server(tmp_path: Path, fake_home: Path) -> None:
    install("user", home=tmp_path / "custom")
    server = json.loads((fake_home / ".claude.json").read_text())["mcpServers"]["decisiontrace"]
    assert server["env"] == {"DT_HOME": str(tmp_path / "custom")}


def test_no_mcp_installs_hooks_only(fake_home: Path) -> None:
    install("user", mcp=False)
    assert installed_scopes() == ["user"]
    assert not (fake_home / ".claude.json").exists()


def test_cli_install_says_logging_is_automatic(tmp_path: Path, fake_home: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["--home", str(tmp_path / "dt"), "install", "claude-code"])
    assert result.exit_code == 0, result.output
    assert "Automatic decision logging is on" in result.output
    assert "MCP server added" in result.output
    assert has_mcp_server("user")
    result = runner.invoke(
        app, ["--home", str(tmp_path / "dt"), "install", "claude-code", "--no-mcp"]
    )
    assert result.exit_code == 0, result.output
    assert "MCP server added" not in result.output
