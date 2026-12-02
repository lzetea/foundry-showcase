"""Exercise the actual CLI entrypoint over HTTP, without Azure or model calls."""

import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def test_mock_service_starts_and_answers_over_http(tmp_path):
    with socket.socket() as socket_probe:
        socket_probe.bind(("127.0.0.1", 0))
        port = socket_probe.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    token = secrets.token_urlsafe(32)
    environment = {
        **os.environ,
        "CONTOSO_MOCK_API_KEY": token,
        "CONTOSO_MOCK_BASE_URL": base_url,
        "CONTOSO_MOCK_DB": str(tmp_path / "process.sqlite3"),
        "APPLICATIONINSIGHTS_CONNECTION_STRING": "",
        "TELEMETRY_CONNECTION_STRING": "",
    }
    log = tmp_path / "server.log"
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "agents.benefits.tools.server", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT,
            env=environment,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            with httpx.Client(base_url=base_url, timeout=2, trust_env=False) as client:
                deadline = time.monotonic() + 30
                last_connection_error = None
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise AssertionError(f"Server exited: {log.read_text(encoding='utf-8')}")
                    try:
                        health = client.get("/healthz")
                    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                        last_connection_error = exc
                        time.sleep(0.1)
                        continue
                    health.raise_for_status()
                    assert health.json()["synthetic"] is True
                    break
                else:
                    raise AssertionError(
                        f"Server did not become ready ({last_connection_error}): "
                        f"{log.read_text(encoding='utf-8')}"
                    )
                payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
                assert client.post("/mcp", json=payload).status_code == 401
                catalog = client.post(
                    "/mcp",
                    json=payload,
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"},
                )
                catalog.raise_for_status()
                names = {tool["name"] for tool in catalog.json()["result"]["tools"]}
                assert "create_support_ticket" in names
                assert "build_service_review" in names
                assert "distribute_service_review" in names
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
    assert token not in log.read_text(encoding="utf-8")
