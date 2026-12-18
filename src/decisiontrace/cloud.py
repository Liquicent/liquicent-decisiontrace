"""Optional: send this store's records to DecisionTrace Cloud, the Liquicent team version.

Nothing here runs unless you ask for it. ``dt login`` signs this machine in with a short code
that someone approves in the browser, and ``dt sync`` uploads the records the server doesn't
have yet, oldest first, exactly as ``dt export`` writes them. Every record keeps its hash
chain fields, so the server can check that nothing was edited or left out.

There is no built-in server address. Give one with ``dt login --server``, the
``DT_CLOUD_SERVER`` environment variable, or ``[cloud] server`` in ``config.toml``.
DecisionTrace works the same offline and without signing in.
"""

from __future__ import annotations

import json
import os
import platform
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from decisiontrace import __version__
from decisiontrace.local import TEAMS_URL, is_loopback
from decisiontrace.model import to_json_dict
from decisiontrace.store.chain import GENESIS
from decisiontrace.store.sqlite import AnyRecord, Store

CREDENTIALS_NAME = "cloud-credentials.json"
SERVER_ENV = "DT_CLOUD_SERVER"
BATCH = 1_000  # the server takes at most 1,000 records a request
TIMEOUT = 60.0

Printer = Callable[[str], None]


class CloudError(Exception):
    """Something the person can act on; the message says what."""


class NotSignedIn(CloudError):
    pass


@dataclass(frozen=True)
class Credentials:
    server: str
    token: str
    team: str = ""
    device_id: int | None = None
    signed_in_at: str = ""


@dataclass
class SyncResult:
    sent: int = 0
    accepted: int = 0
    skipped: int = 0
    waiting: int = 0
    paused: bool = False
    reason: str | None = None
    message: str | None = None
    notice: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    limits: dict[str, Any] = field(default_factory=dict)


# -- server address -------------------------------------------------------------------------


def normalise_server(address: str) -> str:
    """Check and tidy a server address. HTTPS is required, except for this machine."""
    address = (address or "").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(address)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise CloudError(
            f"{address or '(empty)'} isn't a server address. Use the full address, "
            "like https://cloud.example.com"
        )
    if parsed.scheme == "http" and not is_loopback(parsed.hostname):
        raise CloudError(
            f"refusing {address}: the sign-in token would travel unencrypted. "
            "Use an https:// address (plain http is allowed only for this machine)."
        )
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise CloudError(f"{address} should be a plain address with no ?, # or user name")
    return address


def configured_server(home: Path) -> str | None:
    """The server address from ``DT_CLOUD_SERVER`` or ``[cloud] server`` in config.toml."""
    env = os.environ.get(SERVER_ENV, "").strip()
    if env:
        return env
    from decisiontrace.config import CONFIG_NAME

    path = home / CONFIG_NAME
    if path.exists():
        import tomllib

        data = tomllib.loads(path.read_text(encoding="utf-8"))
        server = str((data.get("cloud") or {}).get("server", "")).strip()
        if server:
            return server
    return None


# -- credentials ----------------------------------------------------------------------------


def credentials_path(home: Path) -> Path:
    return home / CREDENTIALS_NAME


def load_credentials(home: Path) -> Credentials | None:
    path = credentials_path(home)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Credentials(
            server=str(data["server"]),
            token=str(data["token"]),
            team=str(data.get("team", "")),
            device_id=data.get("device_id"),
            signed_in_at=str(data.get("signed_in_at", "")),
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise CloudError(f"{path} is damaged ({exc}). Run: dt logout, then dt login") from exc


def save_credentials(home: Path, creds: Credentials) -> Path:
    """Write the token readable by you only (0600), replacing any old file in one step."""
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = credentials_path(home)
    data = {
        "server": creds.server,
        "token": creds.token,
        "team": creds.team,
        "device_id": creds.device_id,
        "signed_in_at": creds.signed_in_at,
    }
    fd, tmp = tempfile.mkstemp(prefix=".cloud-", dir=home)
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def forget_credentials(home: Path) -> bool:
    path = credentials_path(home)
    if path.exists():
        path.unlink()
        return True
    return False


def require_credentials(home: Path) -> Credentials:
    creds = load_credentials(home)
    if creds is None:
        raise NotSignedIn(
            "Not signed in to DecisionTrace Cloud. Sign in with: dt login --server <address>. "
            "(Optional: DecisionTrace works fully without it.)"
        )
    return creds


# -- HTTP -----------------------------------------------------------------------------------


@dataclass
class Response:
    status: int
    body: dict[str, Any]


def _opener(server: str) -> urllib.request.OpenerDirector:
    host = urllib.parse.urlsplit(server).hostname
    if is_loopback(host):
        # A server on this machine never goes through a proxy.
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _request(
    server: str,
    path: str,
    *,
    method: str = "GET",
    json_body: dict[str, Any] | None = None,
    data: bytes | None = None,
    content_type: str | None = None,
    token: str | None = None,
) -> Response:
    headers = {"Accept": "application/json", "User-Agent": f"decisiontrace/{__version__}"}
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        content_type = "application/json"
    if content_type:
        headers["Content-Type"] = content_type
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(server + path, data=data, headers=headers, method=method)
    try:
        with _opener(server).open(req, timeout=TIMEOUT) as resp:
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise CloudError(
            f"couldn't reach {server} ({reason}). Nothing was sent; your records stay on this "
            "machine. Try again when you're online."
        ) from exc
    try:
        body = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeDecodeError):
        body = {"detail": raw[:200].decode("utf-8", "replace")}
    if not isinstance(body, dict):
        body = {"detail": body}
    if status == 401:
        raise NotSignedIn(
            "The server no longer accepts this machine's sign-in (it may have been revoked). "
            "Run: dt logout, then dt login"
        )
    return Response(status, body)


def _detail(resp: Response) -> str:
    return str(resp.body.get("detail") or resp.body.get("error") or resp.body or resp.status)


# -- login / logout -------------------------------------------------------------------------


def login(
    home: Path,
    server: str,
    *,
    printer: Printer = print,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Credentials:
    """Device sign-in: show a code, wait until someone approves it, save the token."""
    server = normalise_server(server)
    existing = load_credentials(home)
    if existing is not None:
        raise CloudError(
            f"Already signed in to {existing.team or existing.server}. "
            "Run dt logout first to sign in again."
        )
    start = _request(
        server,
        "/v1/device/code",
        method="POST",
        json_body={"device_name": platform.node(), "dt_version": __version__},
    )
    if start.status != 200 or "device_code" not in start.body:
        raise CloudError(f"{server} didn't start a sign-in: {_detail(start)}")
    code = start.body
    link = code.get("verification_uri_complete") or code.get("verification_uri")
    printer(f"Open {link} and approve the code {code['user_code']}")
    printer("Waiting for approval (Ctrl+C to stop)...")
    interval = float(code.get("interval", 5))
    deadline = clock() + float(code.get("expires_in", 900))
    while True:
        resp = _request(
            server,
            "/v1/device/token",
            method="POST",
            json_body={"device_code": code["device_code"]},
        )
        if resp.status == 200 and resp.body.get("access_token"):
            creds = Credentials(
                server=server,
                token=str(resp.body["access_token"]),
                team=str(resp.body.get("team", "")),
                device_id=resp.body.get("device_id"),
                signed_in_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
            save_credentials(home, creds)
            return creds
        error = resp.body.get("error")
        if error == "slow_down":
            interval += 5
        elif error != "authorization_pending":
            raise CloudError(_login_error(str(error or _detail(resp))))
        if clock() > deadline:
            raise CloudError("The code expired before it was approved. Run dt login again.")
        sleep(interval)


def _login_error(error: str) -> str:
    if error == "expired_token":
        return "The code expired or was already used. Run dt login again."
    if error == "no_team":
        return (
            "Approved, but your account isn't in a team yet. Join or create a team in the "
            "browser, then run dt login again."
        )
    if error == "access_denied":
        return "The sign-in was declined in the browser."
    return f"Sign-in didn't finish: {error}"


def logout(home: Path) -> tuple[bool, str]:
    """Revoke this machine on the server (if reachable) and delete the local token.

    Returns (was_signed_in, message)."""
    creds = load_credentials(home)
    if creds is None:
        return False, "Not signed in."
    revoked = False
    note = ""
    try:
        resp = _request(creds.server, "/v1/logout", method="POST", json_body={}, token=creds.token)
        revoked = resp.status == 200
        if not revoked:
            note = f" The server answered {resp.status}: {_detail(resp)}."
    except NotSignedIn:
        revoked = True  # already revoked on the server
    except CloudError as exc:
        note = f" {exc}"
    forget_credentials(home)
    where = creds.team or creds.server
    if revoked:
        return True, f"Signed out of {where}. This machine's sign-in is revoked on the server."
    return True, (
        f"Removed the sign-in from this machine, but couldn't revoke it on {where}.{note} "
        "A team owner or admin can revoke the device in the dashboard's settings."
    )


# -- sync -----------------------------------------------------------------------------------


def status(creds: Credentials) -> dict[str, Any]:
    resp = _request(creds.server, "/v1/sync/status", token=creds.token)
    if resp.status != 200:
        raise CloudError(f"{creds.server} didn't return its status: {_detail(resp)}")
    return resp.body


def start_position(store: Store, chain_head: str) -> int:
    """Where this store's records continue from the server's last record for this machine."""
    seq = store.seq_of_hash(chain_head or GENESIS)
    if seq is None:
        raise CloudError(
            "This store doesn't contain the last record the server has for this machine. "
            "Run dt sync from the store that first synced (check DT_HOME or --home), or "
            "run dt logout and dt login to sync this store as a new device."
        )
    return seq


def _batches(records: Iterable[AnyRecord], size: int) -> Iterable[list[str]]:
    batch: list[str] = []
    for rec in records:
        batch.append(json.dumps(to_json_dict(rec), ensure_ascii=False))
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def sync(
    store: Store,
    creds: Credentials,
    *,
    batch_size: int = BATCH,
    printer: Printer = print,
) -> SyncResult:
    """Send every record the server doesn't have yet, oldest first, in batches.

    Safe to run again at any time: it starts from the server's last record for this machine,
    and the server skips anything it already has."""
    head = status(creds)
    seq = start_position(store, str(head.get("chain_head") or GENESIS))
    result = SyncResult(waiting=store.count_after(seq))
    result.usage = head.get("usage") or {}
    result.limits = head.get("limits") or {}
    result.notice = head.get("notice")
    if result.waiting == 0:
        return result
    for batch in _batches(store.records_after(seq), batch_size):
        body = ("\n".join(batch) + "\n").encode("utf-8")
        resp = _request(
            creds.server,
            "/v1/sync",
            method="POST",
            data=body,
            content_type="application/x-ndjson",
            token=creds.token,
        )
        data = resp.body
        if resp.status in (200, 402):
            accepted = int(data.get("accepted", 0))
            skipped = int(data.get("skipped", 0))
            result.accepted += accepted
            result.skipped += skipped
            result.sent += accepted + skipped
            result.waiting -= accepted + skipped
            result.usage = data.get("usage") or result.usage
            result.limits = data.get("limits") or result.limits
            result.notice = data.get("notice") or result.notice
        if resp.status == 402:
            result.paused = True
            result.reason = data.get("reason")
            result.message = data.get("message")
            return result
        if resp.status == 409:
            raise CloudError(
                "The server refused the upload because the records don't follow on from its "
                f"copy: {data.get('detail', '')} Run dt verify to check this store."
            )
        if resp.status == 413:
            raise CloudError("The server says the batch is too large. Try --batch-size 200.")
        if resp.status != 200:
            raise CloudError(f"Upload failed ({resp.status}): {_detail(resp)}")
        if len(batch) > 100:
            printer(f"  sent {result.sent} of {result.sent + result.waiting}")
    return result


def describe_limits(usage: dict[str, Any], limits: dict[str, Any]) -> list[str]:
    """Plain lines like 'agents: 3 of 5' for whatever the server reports."""
    lines = []
    for key in ("agents", "decisions", "users"):
        if key in usage or key in limits:
            used, cap = usage.get(key, "?"), limits.get(key, "?")
            lines.append(f"{key}: {used} of {cap} this month")
    return lines


PAUSE_HELP = {
    "decision_limit": "Your team has used this month's decisions.",
    "agent_limit": "Your team has reached its number of agents.",
}

__all__ = [
    "SERVER_ENV",
    "TEAMS_URL",
    "CloudError",
    "Credentials",
    "NotSignedIn",
    "SyncResult",
    "configured_server",
    "describe_limits",
    "load_credentials",
    "login",
    "logout",
    "require_credentials",
    "status",
    "sync",
]
