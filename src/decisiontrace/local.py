"""The open-source DecisionTrace serves one person on one machine.

Every listener in this package (``dt mcp --http``, ``dt ingest-otel``) binds to a loopback
address and answers only this machine. Sharing decisions across a team is the Liquicent team
version's job, not this package's.
"""

from __future__ import annotations

import ipaddress

TEAMS_URL = "https://liquicent.github.io/liquicent-decisiontrace/teams/"
TEAMS_HINT = (
    "The open-source DecisionTrace runs for one person on one machine. "
    f"To share decisions across a team, see the Liquicent team version: {TEAMS_URL}"
)


def is_loopback(host: str | None) -> bool:
    """True for ``localhost`` and loopback addresses (127.0.0.0/8, ::1) only."""
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def require_loopback(host: str) -> None:
    if not is_loopback(host):
        raise ValueError(
            f"refusing to listen on {host}: only this machine is allowed. {TEAMS_HINT}"
        )
