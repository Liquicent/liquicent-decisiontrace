"""`dt login`, `dt sync` and `dt logout` against a stand-in DecisionTrace Cloud server.

The stand-in speaks the same API as the team server (device sign-in, /v1/sync/status,
/v1/sync with JSON Lines, /v1/logout) and recomputes every record's hash, so these tests
fail if ``dt sync`` sends anything ``dt export`` wouldn't, or sends it out of order.
"""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from decisiontrace import cloud
from decisiontrace.cli import app
from decisiontrace.config import Config
from decisiontrace.store import Store
from decisiontrace.store.chain import GENESIS, canonical, link_hash
from decisiontrace.synthetic import synthetic_decisions

runner = CliRunner()
TOKEN = "dtd_test-token"


class FakeCloud:
    """Just enough of the team server's API, with the same chain checks."""

    def __init__(self) -> None:
        self.pending_polls = 1
        self.token_error: str | None = None
        self.decision_limit: int | None = None
        self.head = GENESIS
        self.hashes: list[str] = []
        self.batches: list[int] = []
        self.revoked = False
        self.logouts = 0
        self.fail_status: int | None = None
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        cloud_ = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _send(self, status: int, body: dict[str, Any]) -> None:
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _authed(self) -> bool:
                ok = self.headers.get("Authorization") == f"Bearer {TOKEN}"
                if not ok or cloud_.revoked:
                    self._send(401, {"detail": "Sign in again with dt login"})
                    return False
                return True

            def _body(self) -> bytes:
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def do_GET(self) -> None:
                if self.path == "/v1/sync/status" and self._authed():
                    if cloud_.fail_status:
                        self._send(cloud_.fail_status, {"detail": "boom"})
                        return
                    self._send(200, cloud_.status())

            def do_POST(self) -> None:
                if self.path == "/v1/device/code":
                    body = json.loads(self._body())
                    assert body["dt_version"]
                    self._send(
                        200,
                        {
                            "device_code": "dev-1",
                            "user_code": "ABCD-EFGH",
                            "verification_uri": f"{cloud_.url}/device",
                            "verification_uri_complete": f"{cloud_.url}/device?code=ABCD-EFGH",
                            "expires_in": 900,
                            "interval": 0,
                        },
                    )
                elif self.path == "/v1/device/token":
                    assert json.loads(self._body())["device_code"] == "dev-1"
                    if cloud_.token_error:
                        self._send(400, {"error": cloud_.token_error})
                    elif cloud_.pending_polls > 0:
                        cloud_.pending_polls -= 1
                        self._send(400, {"error": "authorization_pending"})
                    else:
                        self._send(
                            200,
                            {
                                "access_token": TOKEN,
                                "token_type": "bearer",
                                "device_id": 7,
                                "team": "Acme",
                                "chain_head": GENESIS,
                            },
                        )
                elif self.path == "/v1/sync" and self._authed():
                    assert self.headers.get("Content-Type") == "application/x-ndjson"
                    lines = self._body().decode().splitlines()
                    status, body = cloud_.upload([json.loads(x) for x in lines if x.strip()])
                    self._send(status, body)
                elif self.path == "/v1/logout" and self._authed():
                    cloud_.revoked = True
                    cloud_.logouts += 1
                    self._send(200, {"revoked": True})

        return Handler

    def status(self) -> dict[str, Any]:
        return {
            "team": "Acme",
            "device_id": 7,
            "chain_head": self.head,
            "records": len(self.hashes),
            "usage": {"agents": 1, "users": 1, "decisions": len(self.hashes)},
            "limits": {"agents": 5, "users": 10, "decisions": self.decision_limit or 5000},
            "restricted": False,
            "notice": None,
        }

    def upload(self, records: list[dict[str, Any]]) -> tuple[int, dict[str, Any]]:
        self.batches.append(len(records))
        accepted = skipped = 0
        for i, rec in enumerate(records):
            integ = rec["integrity"]
            if link_hash(integ["prev_hash"], canonical(rec)) != integ["hash"]:
                return 409, {"error": "chain_check_failed", "detail": f"record {i}: edited"}
            if integ["hash"] in self.hashes:
                skipped += 1
                continue
            if integ["prev_hash"] != self.head:
                return 409, {"error": "chain_check_failed", "detail": f"record {i}: out of order"}
            if self.decision_limit is not None and len(self.hashes) >= self.decision_limit:
                return 402, {
                    "accepted": accepted,
                    "skipped": skipped,
                    "chain_head": self.head,
                    "paused": True,
                    "reason": "decision_limit",
                    "remaining": len(records) - i,
                    "message": "Your team is past its free plan. Pay at /billing.",
                }
            self.hashes.append(integ["hash"])
            self.head = integ["hash"]
            accepted += 1
        return 200, {"accepted": accepted, "skipped": skipped, "chain_head": self.head}


@pytest.fixture
def fake() -> Iterator[FakeCloud]:
    server = FakeCloud()
    yield server
    server.close()


@pytest.fixture(autouse=True)
def _no_server_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(cloud.SERVER_ENV, raising=False)


def dt(config: Config, *args: str) -> Any:
    return runner.invoke(app, ["--home", str(config.home), *args])


def add(config: Config, n: int) -> None:
    with Store.open(config) as store:
        store.append_many(synthetic_decisions(n))


def exported(config: Config) -> list[str]:
    with Store.open(config) as store:
        out = []
        for rec in store.records(newest_first=False):
            assert rec.integrity is not None
            out.append(rec.integrity.hash)
        return out


def signed_in(config: Config, fake: FakeCloud) -> None:
    result = dt(config, "login", "--server", fake.url)
    assert result.exit_code == 0, result.output


# -- server address -------------------------------------------------------------------------


def test_server_address_needs_https_unless_local() -> None:
    assert cloud.normalise_server("https://cloud.example.com/") == "https://cloud.example.com"
    assert cloud.normalise_server("http://localhost:8000") == "http://localhost:8000"
    assert cloud.normalise_server("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    for bad in ("http://cloud.example.com", "cloud.example.com", "ftp://x.io", "", "https://"):
        with pytest.raises(cloud.CloudError):
            cloud.normalise_server(bad)
    with pytest.raises(cloud.CloudError):
        cloud.normalise_server("https://cloud.example.com/?next=x")


def test_login_needs_an_address_and_has_no_built_in_one(config: Config) -> None:
    result = dt(config, "login")
    assert result.exit_code == 1
    assert "no DecisionTrace Cloud address set" in result.output
    assert not cloud.credentials_path(config.home).exists()


def test_address_from_environment_and_config(
    config: Config, fake: FakeCloud, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert cloud.configured_server(config.home) is None
    config.config_path.write_text(
        config.config_path.read_text() + f'\n[cloud]\nserver = "{fake.url}"\n'
    )
    assert cloud.configured_server(config.home) == fake.url
    monkeypatch.setenv(cloud.SERVER_ENV, "https://env.example.com")
    assert cloud.configured_server(config.home) == "https://env.example.com"
    monkeypatch.setenv(cloud.SERVER_ENV, fake.url)
    result = dt(config, "login")
    assert result.exit_code == 0, result.output


# -- login / logout -------------------------------------------------------------------------


def test_login_shows_code_and_keeps_token_private(config: Config, fake: FakeCloud) -> None:
    result = dt(config, "login", "--server", fake.url + "/")
    assert result.exit_code == 0, result.output
    assert "ABCD-EFGH" in result.output
    assert f"{fake.url}/device?code=ABCD-EFGH" in result.output
    assert "Signed in to Acme" in result.output
    assert TOKEN not in result.output
    path = cloud.credentials_path(config.home)
    assert path.stat().st_mode & 0o777 == 0o600
    creds = cloud.load_credentials(config.home)
    assert creds is not None
    assert (creds.server, creds.token, creds.team, creds.device_id) == (fake.url, TOKEN, "Acme", 7)


def test_second_login_asks_to_log_out_first(config: Config, fake: FakeCloud) -> None:
    signed_in(config, fake)
    result = dt(config, "login", "--server", fake.url)
    assert result.exit_code == 1
    assert "dt logout first" in result.output


@pytest.mark.parametrize(
    ("error", "says"),
    [
        ("expired_token", "expired"),
        ("no_team", "isn't in a team yet"),
        ("access_denied", "declined"),
    ],
)
def test_login_errors_are_plain(config: Config, fake: FakeCloud, error: str, says: str) -> None:
    fake.token_error = error
    result = dt(config, "login", "--server", fake.url)
    assert result.exit_code == 1
    assert says in result.output
    assert not cloud.credentials_path(config.home).exists()


def test_logout_revokes_and_forgets(config: Config, fake: FakeCloud) -> None:
    signed_in(config, fake)
    result = dt(config, "logout")
    assert result.exit_code == 0
    assert "revoked on the server" in result.output
    assert fake.logouts == 1
    assert not cloud.credentials_path(config.home).exists()
    assert "Not signed in" in dt(config, "logout").output


def test_logout_offline_still_forgets_the_token(config: Config, fake: FakeCloud) -> None:
    signed_in(config, fake)
    fake.close()
    result = dt(config, "logout")
    assert result.exit_code == 0
    assert "couldn't revoke it" in result.output
    assert not cloud.credentials_path(config.home).exists()


# -- sync -----------------------------------------------------------------------------------


def test_sync_without_login_explains_it_is_optional(config: Config) -> None:
    add(config, 2)
    result = dt(config, "sync")
    assert result.exit_code == 1
    assert "Not signed in" in result.output
    assert "works fully without it" in result.output


def test_sync_sends_everything_once_in_order(config: Config, fake: FakeCloud) -> None:
    add(config, 7)
    signed_in(config, fake)
    result = dt(config, "sync", "--batch-size", "3")
    assert result.exit_code == 0, result.output
    assert "Sent 7 records to Acme" in result.output
    assert fake.batches == [3, 3, 1]
    assert fake.hashes == exported(config)

    again = dt(config, "sync")
    assert again.exit_code == 0
    assert "Up to date" in again.output
    assert fake.batches == [3, 3, 1]  # nothing sent the second time

    add(config, 4)
    more = dt(config, "sync")
    assert "Sent 4 records" in more.output
    assert fake.batches[-1] == 4
    assert fake.hashes == exported(config)


def test_sync_status_sends_nothing(config: Config, fake: FakeCloud) -> None:
    add(config, 5)
    signed_in(config, fake)
    result = dt(config, "sync", "--status")
    assert result.exit_code == 0, result.output
    assert "Team:    Acme" in result.output
    assert "Waiting to send: 5 records" in result.output
    assert "decisions: 0 of 5000 this month" in result.output
    assert fake.batches == []


def test_sync_pauses_at_the_limit_and_resumes_later(config: Config, fake: FakeCloud) -> None:
    add(config, 6)
    signed_in(config, fake)
    fake.decision_limit = 4
    result = dt(config, "sync", "--batch-size", "10")
    assert result.exit_code == 3
    assert "Sent 4 records" in result.output
    assert "Paused: Your team has used this month's decisions." in result.output
    assert "2 records wait on this machine" in result.output
    assert "Pay at /billing" in result.output
    assert len(fake.hashes) == 4

    fake.decision_limit = None  # the team paid
    resumed = dt(config, "sync")
    assert resumed.exit_code == 0, resumed.output
    assert "Sent 2 records" in resumed.output
    assert fake.hashes == exported(config)


def test_sync_from_another_store_is_refused(
    config: Config, fake: FakeCloud, tmp_path: Path
) -> None:
    add(config, 3)
    signed_in(config, fake)
    fake.head = "sha256:" + "f" * 64  # a record this store never had
    result = dt(config, "sync")
    assert result.exit_code == 1
    assert "doesn't contain the last record" in result.output
    assert fake.batches == []


def test_sync_reports_a_refused_chain(config: Config, fake: FakeCloud) -> None:
    add(config, 2)
    signed_in(config, fake)

    def refuse(records: list[dict[str, Any]]) -> tuple[int, dict[str, Any]]:
        return 409, {"error": "chain_check_failed", "detail": "record 0: edited"}

    fake.upload = refuse  # type: ignore[method-assign]
    result = dt(config, "sync")
    assert result.exit_code == 1
    assert "refused the upload" in result.output
    assert "dt verify" in result.output


def test_sync_after_revocation_asks_to_sign_in_again(config: Config, fake: FakeCloud) -> None:
    add(config, 1)
    signed_in(config, fake)
    fake.revoked = True
    result = dt(config, "sync")
    assert result.exit_code == 1
    assert "dt logout, then dt login" in result.output


def test_sync_offline_keeps_records_local(config: Config, fake: FakeCloud) -> None:
    add(config, 2)
    signed_in(config, fake)
    fake.close()
    result = dt(config, "sync")
    assert result.exit_code == 1
    assert "couldn't reach" in result.output
    assert "Nothing was sent" in result.output
    assert len(exported(config)) == 2


def test_local_commands_work_signed_in_and_offline(config: Config, fake: FakeCloud) -> None:
    add(config, 2)
    signed_in(config, fake)
    fake.close()
    for args in (["log"], ["verify"], ["export"]):
        result = dt(config, *args)
        assert result.exit_code == 0, (args, result.output)


def test_unused_port_is_really_unused() -> None:
    # Guards the offline tests above: a closed stand-in leaves nothing listening.
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(cloud.CloudError, match="couldn't reach"):
        cloud.status(cloud.Credentials(server=f"http://127.0.0.1:{port}", token="x"))


def test_token_never_lands_in_the_store(config: Config, fake: FakeCloud) -> None:
    add(config, 1)
    signed_in(config, fake)
    dt(config, "sync")
    assert TOKEN.encode() not in config.db_path.read_bytes()
    exported_text = dt(config, "export").output
    assert TOKEN not in exported_text
