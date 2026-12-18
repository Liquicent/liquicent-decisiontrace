"""MCP over HTTP on this machine only: the same tools as ``dt mcp``, for local clients that
speak HTTP instead of stdio.

The open-source DecisionTrace is a single-person tool. This server listens on the loopback
interface only, answers only requests that come from this machine and name it in the
``Host`` header, and has no tokens or shared URLs. It is not a server for a team: for that,
see the Liquicent team version (``docs/teams.md``).

``/healthz`` answers ``ok`` and returns no data.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from mcp.server.transport_security import TransportSecuritySettings

from decisiontrace.local import TEAMS_HINT, is_loopback
from decisiontrace.mcp_server import TOOLS, build_server

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

LOCAL_HOST_HEADERS = ["127.0.0.1:*", "localhost:*", "[::1]:*", "127.0.0.1", "localhost", "[::1]"]


class ServeError(ValueError):
    pass


async def _plain(send: Send, status: int, body: bytes) -> None:
    headers = [
        (b"content-type", b"text/plain; charset=utf-8"),
        (b"content-length", str(len(body)).encode()),
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def local_only(app: ASGIApp) -> ASGIApp:
    """Health check, then refuse any request whose peer is not this machine."""

    async def wrapped(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await app(scope, receive, send)  # lifespan
            return
        if scope.get("path", "") == "/healthz":
            await _plain(send, 200, b"ok")
            return
        client = scope.get("client")
        if not client or not is_loopback(client[0]):
            await _plain(send, 403, b"DecisionTrace answers requests from this machine only")
            return
        await app(scope, receive, send)

    return wrapped


def build_app(
    tools: tuple[str, ...] | list[str] = TOOLS,
    client_name: str = "mcp-http",
    host: str = "127.0.0.1",
) -> ASGIApp:
    """The local-only ASGI app. Raises ServeError for any address other than loopback."""
    if not is_loopback(host):
        raise ServeError(
            f"refusing to listen on {host}: only this machine is allowed. {TEAMS_HINT}"
        )
    server = build_server(tools=tuple(tools), client_name=client_name, local_user=True)
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=LOCAL_HOST_HEADERS
    )
    inner = server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        transport_security=security,
        host=host,
    )
    return local_only(inner)


def serve(
    host: str = "127.0.0.1",
    port: int = 8765,
    tools: tuple[str, ...] | list[str] = TOOLS,
    client_name: str = "mcp-http",
) -> None:
    import uvicorn

    app = build_app(tools, client_name, host)
    # proxy_headers off: the peer address must be the socket's own, never a forwarded header.
    uvicorn.run(app, host=host, port=port, access_log=False, log_level="info", proxy_headers=False)
