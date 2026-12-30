"""A finished download comes with a link that opens its file without the key (COS-912, ytdlp-2)."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

# Settings are read at import time (see test_download_filename.py).
os.environ.setdefault("TRANSPORT", "stdio")
os.environ.setdefault("OUTPUT_DIRECTORY", tempfile.mkdtemp(prefix="mcp_ytdlp_test_"))

import pytest
from fastmcp import Client
from starlette.testclient import TestClient

from mcp_ytdlp import server

pytestmark = pytest.mark.anyio

BASE = "http://10.0.0.5:8718"
NAME = "Generic-a\uff1fb.mp4"  # yt-dlp writes a fullwidth question mark for "?"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def http(tmp_output_dir, monkeypatch):
    monkeypatch.setattr(server, "OUTPUT_DIR", tmp_output_dir)
    monkeypatch.setattr(server, "_api_key", "the-key")
    monkeypatch.setattr(server, "_fetch_tokens", {})
    monkeypatch.setattr(server.settings, "files_base_url", BASE + "/")
    return TestClient(server.mcp.http_app())


async def download(tmp_output_dir, monkeypatch, **args) -> dict:
    target = Path(tmp_output_dir) / args.get("output_directory", "") / NAME

    def fake_run(cmd, **kwargs):
        if "--dump-json" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='{"id": "a"}', stderr="")
        target.write_bytes(b"video")
        return subprocess.CompletedProcess(cmd, 0, stdout=f"{target}\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    async with Client(server.mcp) as client:
        result = await client.call_tool("download_video", {"url": "https://example.com/v", **args})
    return result.structured_content["result"]


async def test_fetch_url_opens_that_file_for_an_hour(http, tmp_output_dir, monkeypatch):
    url = (await download(tmp_output_dir, monkeypatch))["fetch_url"]
    assert url.startswith(f"{BASE}/files/")
    link = url.removeprefix(BASE)
    assert http.get(link).content == b"video"

    (Path(tmp_output_dir) / "other.mp4").write_bytes(b"other")
    token = link.split("?")[1]
    assert http.get(f"/files/other.mp4?{token}").status_code == 401
    assert http.get(link.split("?")[0]).status_code == 401
    assert http.get(link.split("?")[0] + "?token=guess").status_code == 401

    now = server.time.time()
    monkeypatch.setattr(server.time, "time", lambda: now + server.FETCH_URL_SECONDS + 1)
    assert http.get(link).status_code == 401


async def test_the_key_still_opens_every_file(http, tmp_output_dir):
    (Path(tmp_output_dir) / "a.mp4").write_bytes(b"a")
    assert http.get("/files/a.mp4", headers={"Authorization": "Bearer the-key"}).content == b"a"
    assert http.get("/files/a.mp4", headers={"Authorization": "Bearer nope"}).status_code == 401


async def test_a_link_survives_only_in_the_answer(http, tmp_output_dir, monkeypatch):
    """The job record on disk holds no token, and a poll after a restart gives a new link."""
    first = (await download(tmp_output_dir, monkeypatch))["fetch_url"]
    record = next((Path(tmp_output_dir) / ".jobs").glob("*.json"))
    assert "token=" not in record.read_text()
    monkeypatch.setattr(server, "_jobs", {})
    async with Client(server.mcp) as client:
        again = await client.call_tool("get_download_result", {"job_id": record.stem})
    url = again.structured_content["result"]["fetch_url"]
    assert url != first
    assert http.get(url.removeprefix(BASE)).content == b"video"


async def test_no_link_without_a_base_url_or_for_a_subfolder(http, tmp_output_dir, monkeypatch):
    # /files does not serve subfolders, so a link would only answer 404.
    assert (await download(tmp_output_dir, monkeypatch, output_directory="clips"))["fetch_url"] is None
    monkeypatch.setattr(server.settings, "files_base_url", "")
    assert (await download(tmp_output_dir, monkeypatch))["fetch_url"] is None
