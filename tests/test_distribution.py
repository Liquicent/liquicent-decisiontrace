"""Directory and plugin packaging must agree with the package: same name, same version."""

from __future__ import annotations

import importlib.metadata
import json
import re
import tomllib
from typing import Any

from decisiontrace.adapters.claude_code.install import EVENTS, TOOL_EVENTS
from tests.conftest import ROOT

PLUGIN = ROOT / "plugins" / "decisiontrace"


def _json(path: str) -> Any:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def _version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version: str = data["project"]["version"]
    return version


def test_registry_server_json_matches_the_package() -> None:
    server = _json("server.json")
    version = _version()
    assert server["version"] == version
    (package,) = server["packages"]
    assert package == {
        "registryType": "pypi",
        "identifier": "liquicent-decisiontrace",
        "version": version,
        "runtimeHint": "uvx",
        "transport": {"type": "stdio"},
    }
    assert len(server["description"]) <= 100


def test_readme_carries_the_registry_ownership_line() -> None:
    # The registry reads `mcp-name:` from the README on PyPI to prove we own the package.
    name = _json("server.json")["name"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.search(rf"<!-- mcp-name: {re.escape(name)} -->", readme)


def test_dockerfile_label_names_the_registry_server() -> None:
    name = _json("server.json")["name"]
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert f'io.modelcontextprotocol.server.name="{name}"' in dockerfile
    assert 'ENTRYPOINT ["liquicent-decisiontrace"]' in dockerfile


def test_console_scripts_exist() -> None:
    scripts = {
        ep.name: ep.value
        for ep in importlib.metadata.entry_points(group="console_scripts")
        if ep.value.startswith("decisiontrace.")
    }
    assert scripts["liquicent-decisiontrace"] == "decisiontrace.mcp_server:main"
    assert scripts["dt-hook"] == "decisiontrace.adapters.claude_code.hook:main"
    for name in ("liquicent-decisiontrace", "dt-hook"):
        (entry,) = [
            ep for ep in importlib.metadata.entry_points(group="console_scripts") if ep.name == name
        ]
        assert callable(entry.load())


def test_marketplace_points_at_the_plugin() -> None:
    marketplace = _json(".claude-plugin/marketplace.json")
    (entry,) = marketplace["plugins"]
    assert entry["name"] == "decisiontrace"
    assert (ROOT / entry["source"] / ".claude-plugin" / "plugin.json").exists()


def test_plugin_pins_this_release() -> None:
    version = _version()
    plugin = _json("plugins/decisiontrace/.claude-plugin/plugin.json")
    assert plugin["name"] == "decisiontrace"
    assert plugin["version"] == version
    assert plugin["license"] == "Apache-2.0"
    assert (PLUGIN / "LICENSE").read_text() == (ROOT / "LICENSE").read_text()
    server = plugin["mcpServers"]["decisiontrace"]
    assert server["command"] == "uvx"
    assert f"liquicent-decisiontrace=={version}" in server["args"]


def test_plugin_hooks_match_dt_install() -> None:
    # The plugin must record the same events as `dt install claude-code`, from a pinned release.
    version = _version()
    hooks = _json("plugins/decisiontrace/hooks/hooks.json")["hooks"]
    assert set(hooks) == set(EVENTS) | {"SessionStart"}
    for event, groups in hooks.items():
        (group,) = groups
        if event == "SessionStart":
            # One handler creates the store silently (its stdout would become model context);
            # the other prints the note that turns on automatic decision logging.
            init, note = group["hooks"]
            assert "matcher" not in group
            for handler in (init, note):
                assert f"--from liquicent-decisiontrace=={version} " in handler["command"]
            assert "dt init >/dev/null 2>&1" in init["command"]
            assert note["command"].endswith(" dt-hook")
            continue
        (handler,) = group["hooks"]
        assert handler["type"] == "command"
        assert f"--from liquicent-decisiontrace=={version} " in handler["command"]
        assert handler["command"].endswith(" dt-hook")
        assert group.get("matcher") == ("*" if event in TOOL_EVENTS else None)


def test_plugin_readme_is_long_enough_for_the_directory() -> None:
    # Anthropic's plugin directory asks for at least 40 words outside code blocks.
    text = (PLUGIN / "README.md").read_text(encoding="utf-8")
    prose = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    assert len(prose.split()) >= 40


def test_plugin_icon_is_a_square_png_the_directory_accepts() -> None:
    # Anthropic's plugin directory takes a square PNG, 512 to 2048 px, under 2 MB, and sets a
    # listing's icon only once, so it has to be right before the first submission.
    import struct

    plugin = _json("plugins/decisiontrace/.claude-plugin/plugin.json")
    icon = PLUGIN / plugin["icon"]
    data = icon.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert width == height and 512 <= width <= 2048
    assert len(data) < 2 * 1024 * 1024
