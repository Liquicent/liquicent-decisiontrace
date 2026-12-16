"""Automatic decision logging is on by default and has one obvious off switch."""

from __future__ import annotations

from pathlib import Path

import anyio
import pytest
from mcp.client.client import Client
from typer.testing import CliRunner

from decisiontrace import autolog
from decisiontrace.cli import app
from decisiontrace.config import init_home, load_config
from decisiontrace.mcp_server import build_server


@pytest.fixture(autouse=True)
def no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(autolog.ENV, raising=False)


def test_on_by_default(tmp_path: Path) -> None:
    assert autolog.enabled(tmp_path / "nothing-here")
    cfg = init_home(tmp_path / "dt")
    assert cfg.auto_record
    assert "auto_record = true" in cfg.config_path.read_text()


def test_old_config_without_the_key_is_on(tmp_path: Path) -> None:
    home = tmp_path / "dt"
    home.mkdir()
    (home / "config.toml").write_text('[store]\nbodies = false\n[redaction]\nsalt = "x"\n')
    assert load_config(home).auto_record


def test_switch_off_and_on_keeps_other_settings(tmp_path: Path) -> None:
    cfg = init_home(tmp_path / "dt")
    before = cfg.config_path.read_text()
    autolog.set_enabled(cfg.home, False)
    assert not load_config(cfg.home).auto_record
    assert load_config(cfg.home).salt == cfg.salt
    autolog.set_enabled(cfg.home, True)
    assert cfg.config_path.read_text() == before
    assert cfg.config_path.stat().st_mode & 0o777 == 0o600


def test_switch_adds_section_to_old_config(tmp_path: Path) -> None:
    home = tmp_path / "dt"
    home.mkdir()
    (home / "config.toml").write_text('[redaction]\nsalt = "x"\n')
    autolog.set_enabled(home, False)
    text = (home / "config.toml").read_text()
    assert text.endswith("[capture]\nauto_record = false\n")
    assert not autolog.enabled(home)
    assert load_config(home).salt == b"x"


@pytest.mark.parametrize(("value", "expected"), [("0", False), ("off", False), ("1", True)])
def test_environment_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str, expected: bool
) -> None:
    cfg = init_home(tmp_path / "dt")
    autolog.set_enabled(cfg.home, not expected)
    monkeypatch.setenv(autolog.ENV, value)
    assert autolog.enabled(cfg.home) is expected
    assert load_config(cfg.home).auto_record is expected


def test_cli_auto(tmp_path: Path) -> None:
    runner = CliRunner()
    home = ["--home", str(tmp_path / "dt")]
    result = runner.invoke(app, [*home, "auto"])
    assert result.exit_code == 0 and "is on" in result.output
    result = runner.invoke(app, [*home, "auto", "off"])
    assert result.exit_code == 0 and "is off" in result.output
    assert not autolog.enabled(tmp_path / "dt")
    result = runner.invoke(app, [*home, "auto", "on"])
    assert "is on" in result.output
    assert runner.invoke(app, [*home, "auto", "maybe"]).exit_code == 1


async def _describe(auto: bool | None) -> tuple[str, dict[str, str]]:
    async with Client(build_server(auto_record=auto)) as client:
        tools = (await client.list_tools()).tools
        flat = " ".join((client.instructions or "").split())
        return flat, {t.name: " ".join((t.description or "").split()) for t in tools}


def test_mcp_server_asks_for_logging_without_a_prompt() -> None:
    instructions, tools = anyio.run(_describe, True)
    assert "without being asked" in instructions
    assert "on your own, without being asked" in tools["record"]
    assert "on your own" in tools["recall"]


def test_mcp_server_waits_to_be_asked_when_off() -> None:
    instructions, tools = anyio.run(_describe, False)
    assert "turned off" in instructions and "only when the user asks" in instructions
    assert "on your own" not in tools["record"] + tools["recall"]


def test_mcp_server_follows_the_store_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = init_home(tmp_path / "dt")
    monkeypatch.setenv("DT_HOME", str(cfg.home))
    assert "without being asked" in anyio.run(_describe, None)[0]
    autolog.set_enabled(cfg.home, False)
    assert "turned off" in anyio.run(_describe, None)[0]
