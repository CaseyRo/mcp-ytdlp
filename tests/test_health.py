"""/health reports what YouTube really answered to the server's cookies (COS-912)."""

from __future__ import annotations

import os
import subprocess
import tempfile

# Settings are read at import time (see test_download_filename.py).
os.environ.setdefault("TRANSPORT", "stdio")
os.environ.setdefault("OUTPUT_DIRECTORY", tempfile.mkdtemp(prefix="mcp_ytdlp_test_"))

import pytest
from starlette.testclient import TestClient

from mcp_ytdlp import server

SIGN_IN = "ERROR: [youtube] x: Sign in to confirm you're not a bot."
ROTATED = "WARNING: [youtube] The provided YouTube account cookies are no longer valid. They have likely been rotated"


class StopLoop(BaseException):
    pass


def run_canary_once(monkeypatch, run) -> tuple[object, int]:
    """One turn of the background loop: (/health's upstream_reachable, seconds until the next check)."""
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        raise StopLoop

    monkeypatch.setattr(server, "_upstream_reachable", None)
    monkeypatch.setattr(server.subprocess, "run", run)
    monkeypatch.setattr(server.time, "sleep", sleep)
    with pytest.raises(StopLoop):
        server.run_canary_periodically()
    health = TestClient(server.mcp.http_app()).get("/health").json()
    assert health["status"] == "healthy"  # the server itself is fine
    return health["upstream_reachable"], waits[0]


def answer(returncode, stderr=""):
    return lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, returncode, stdout="", stderr=stderr)


def test_health_says_unknown_before_the_first_check(monkeypatch):
    monkeypatch.setattr(server, "_upstream_reachable", None)
    assert TestClient(server.mcp.http_app()).get("/health").json()["upstream_reachable"] is None


def test_health_follows_the_canary(monkeypatch):
    assert run_canary_once(monkeypatch, answer(0)) == (True, 86400)
    assert run_canary_once(monkeypatch, answer(1, SIGN_IN)) == (False, 3600)
    assert run_canary_once(monkeypatch, answer(0, ROTATED)) == (False, 3600)

    def hangs(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    assert run_canary_once(monkeypatch, hangs) == (False, 3600)


def test_canary_uses_a_copy_of_the_server_cookies_and_removes_it(monkeypatch, tmp_path):
    source = tmp_path / "yt-cookies.txt"
    source.write_text("secret")
    monkeypatch.setattr(server.settings, "ytdlp_cookies_file", str(source))
    seen = {}

    def run(cmd, **kwargs):
        seen["path"] = cmd[cmd.index("--cookies") + 1]
        seen["content"] = open(seen["path"]).read()
        assert "--simulate" in cmd and cmd[-1] == server.CANARY_URL
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    assert run_canary_once(monkeypatch, run)[0] is True
    assert seen["content"] == "secret" and seen["path"] != str(source)
    assert not os.path.exists(seen["path"]) and source.exists()
