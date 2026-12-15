"""Add or remove DecisionTrace in Claude Code, leaving everything else alone.

An install writes two things, both removed again by ``uninstall``:

* hooks in ``settings.json`` (user, project or local scope) that record every turn, plus a
  ``SessionStart`` hook that asks Claude to log rule, exception and approval decisions on its
  own (``dt auto off`` silences it);
* the ``decisiontrace`` MCP server for the same scope, so the ``record``, ``recall`` and
  ``outcome`` tools that note refers to exist: ``~/.claude.json`` for user scope, the
  project's ``.mcp.json`` for project scope, and this project's entry in ``~/.claude.json``
  for local scope (where ``claude mcp add`` puts them).
"""

from __future__ import annotations

import json
import shlex
import shutil
import sys
from pathlib import Path
from typing import Any

import decisiontrace

MARKER = "decisiontrace/adapters/claude_code/hook.py"
TOOL_EVENTS = [
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "PermissionRequest",
    "PermissionDenied",
]
OTHER_EVENTS = [
    "UserPromptSubmit",
    "SubagentStart",
    "SubagentStop",
    "Stop",
    "StopFailure",
    "SessionEnd",
]
EVENTS = TOOL_EVENTS + OTHER_EVENTS
# Not recorded: only prints the note that turns on automatic logging (see hook.session_start).
CONTEXT_EVENTS = ["SessionStart"]
ALL_EVENTS = EVENTS + CONTEXT_EVENTS
TIMEOUT_SECONDS = 10
SERVER_NAME = "decisiontrace"


def settings_path(scope: str, project_dir: Path | None = None) -> Path:
    project = project_dir or Path.cwd()
    if scope == "user":
        return Path.home() / ".claude" / "settings.json"
    if scope == "project":
        return project / ".claude" / "settings.json"
    if scope == "local":
        return project / ".claude" / "settings.local.json"
    raise ValueError(f"unknown scope {scope!r} (user, project or local)")


def hook_command() -> str:
    """Absolute python + hook script, run isolated (-I) without site (-S) for speed."""
    package_dir = Path(decisiontrace.__file__).resolve().parent
    hook = package_dir / "adapters" / "claude_code" / "hook.py"
    return " ".join(
        shlex.quote(p) for p in (sys.executable, "-I", "-S", str(hook), str(package_dir.parent))
    )


def _is_ours(handler: Any) -> bool:
    return isinstance(handler, dict) and MARKER in str(handler.get("command", ""))


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8").strip()
    data = json.loads(text) if text else {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".dt-backup"))
    tmp = path.with_name(path.name + ".dt-tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    if path.exists():  # keep the file's permissions (~/.claude.json is usually 0600)
        shutil.copymode(path, tmp)
    tmp.replace(path)


def remove_hooks(data: dict[str, Any]) -> int:
    """Strip our handlers from a settings dict in place; return how many were removed."""
    removed = 0
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return 0
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept_groups = []
        for group in groups:
            handlers = group.get("hooks", []) if isinstance(group, dict) else []
            kept = [h for h in handlers if not _is_ours(h)]
            removed += len(handlers) - len(kept)
            if kept:
                kept_groups.append({**group, "hooks": kept})
            elif not handlers:
                kept_groups.append(group)
        if kept_groups:
            hooks[event] = kept_groups
        else:
            del hooks[event]
    if not hooks:
        del data["hooks"]
    return removed


def mcp_config_path(scope: str, project_dir: Path | None = None) -> Path:
    """Where Claude Code keeps MCP servers for a scope."""
    if scope == "project":
        return (project_dir or Path.cwd()) / ".mcp.json"
    if scope in ("user", "local"):
        return Path.home() / ".claude.json"
    raise ValueError(f"unknown scope {scope!r} (user, project or local)")


def _servers(data: dict[str, Any], scope: str, project_dir: Path | None, create: bool) -> Any:
    """The ``mcpServers`` mapping for a scope inside a loaded config (None if absent)."""
    holder: Any = data
    if scope == "local":
        key = str((project_dir or Path.cwd()).resolve())
        projects = data.setdefault("projects", {}) if create else data.get("projects")
        if not isinstance(projects, dict):
            return None
        holder = projects.setdefault(key, {}) if create else projects.get(key)
        if not isinstance(holder, dict):
            return None
    servers = holder.setdefault("mcpServers", {}) if create else holder.get("mcpServers")
    return servers if isinstance(servers, dict) else None


def add_mcp_server(
    scope: str = "user", project_dir: Path | None = None, home: Path | None = None
) -> Path:
    """Register the local DecisionTrace MCP server with Claude Code for this scope."""
    from decisiontrace.adapters.mcp.clients import server_entry

    path = mcp_config_path(scope, project_dir)
    data = _load(path)
    servers = _servers(data, scope, project_dir, create=True)
    if servers is None:
        raise ValueError(f"{path} has an unexpected layout; not changed")
    servers[SERVER_NAME] = {"type": "stdio", **server_entry(home)}
    _write(path, data)
    return path


def remove_mcp_server(scope: str = "user", project_dir: Path | None = None) -> bool:
    """Remove our MCP server entry for this scope; True if one was there."""
    path = mcp_config_path(scope, project_dir)
    try:
        data = _load(path)
    except (ValueError, json.JSONDecodeError):
        return False
    servers = _servers(data, scope, project_dir, create=False)
    if not servers or SERVER_NAME not in servers:
        return False
    del servers[SERVER_NAME]
    _write(path, data)
    return True


def has_mcp_server(scope: str = "user", project_dir: Path | None = None) -> bool:
    try:
        data = _load(mcp_config_path(scope, project_dir))
    except (ValueError, json.JSONDecodeError):
        return False
    servers = _servers(data, scope, project_dir, create=False)
    return bool(servers) and SERVER_NAME in servers


def install(
    scope: str = "user",
    project_dir: Path | None = None,
    mcp: bool = True,
    home: Path | None = None,
) -> Path:
    """Install the hooks (and, unless ``mcp=False``, the MCP server) for a scope."""
    path = settings_path(scope, project_dir)
    data = _load(path)
    remove_hooks(data)  # idempotent: replace any previous install
    hooks = data.setdefault("hooks", {})
    command = hook_command()
    handler = {"type": "command", "command": command, "timeout": TIMEOUT_SECONDS}
    for event in ALL_EVENTS:
        group: dict[str, Any] = {"hooks": [dict(handler)]}
        if event in TOOL_EVENTS:
            group = {"matcher": "*", **group}
        hooks.setdefault(event, []).append(group)
    _write(path, data)
    if mcp:
        add_mcp_server(scope, project_dir, home)
    return path


def uninstall(scope: str = "user", project_dir: Path | None = None) -> tuple[Path, int]:
    """Remove our hooks and our MCP server entry for a scope. Returns hooks removed."""
    path = settings_path(scope, project_dir)
    data = _load(path)
    removed = remove_hooks(data)
    if removed:
        _write(path, data)
    remove_mcp_server(scope, project_dir)
    return path, removed


def installed_scopes(project_dir: Path | None = None) -> list[str]:
    found = []
    for scope in ("user", "project", "local"):
        try:
            data = _load(settings_path(scope, project_dir))
        except (ValueError, json.JSONDecodeError):
            continue
        for groups in (data.get("hooks") or {}).values():
            if any(_is_ours(h) for g in groups if isinstance(g, dict) for h in g.get("hooks", [])):
                found.append(scope)
                break
    return found
