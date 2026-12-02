from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import requests

from agents.benefits.tools import deploy, setup
from agents.benefits.common import SPECS


def _response(payload):
    response = MagicMock()
    response.json.return_value = payload
    return response


def test_connection_uses_credential_body_not_query_or_agent_definition(monkeypatch):
    post = MagicMock(return_value=_response({}))
    monkeypatch.setattr(setup.requests, "put", post)
    credential = MagicMock()
    credential.get_token.return_value = SimpleNamespace(token="fake-arm-token")
    payload = {"category": "RemoteTool", "credentials": {"keys": {"Authorization": "Bearer fake-tool-token"}}}
    setup.put_connection(credential, "/subscriptions/demo/projects/demo", "demo-tools", payload)
    args, kwargs = post.call_args
    assert "fake-tool-token" not in args[0]
    assert kwargs["headers"]["Authorization"] == "Bearer fake-arm-token"
    assert kwargs["json"]["properties"] == payload
    assert kwargs["timeout"] == 60


def test_auth_readiness_failure_prevents_connection_setup(monkeypatch):
    monkeypatch.setattr(setup.requests, "get", lambda *_, **__: _response({"service": "contoso-demo-tools"}))
    unauthorized = _response({})
    unauthorized.raise_for_status.side_effect = requests.HTTPError("401")
    monkeypatch.setattr(setup.requests, "post", lambda *_, **__: unauthorized)
    with pytest.raises(requests.HTTPError):
        setup.verify_tool_service("https://demo.example", "fake-tool-token")


def test_exact_tool_catalog_is_required(monkeypatch):
    monkeypatch.setattr(setup.requests, "get", lambda *_, **__: _response({"service": "contoso-demo-tools"}))
    response = _response({"result": {"tools": [{"name": name} for name in {n for s in SPECS.values() for n in s.tools}]}})
    monkeypatch.setattr(setup.requests, "post", lambda *_, **__: response)
    setup.verify_tool_service("https://demo.example", "fake-tool-token")
    response.json.return_value = {"result": {"tools": []}}
    with pytest.raises(RuntimeError, match="catalog mismatch"):
        setup.verify_tool_service("https://demo.example", "fake-tool-token")


def test_acr_build_waits_for_succeeded_not_just_queued(monkeypatch):
    run = MagicMock(side_effect=["Queued\n", "Running\n", "Succeeded\n"])
    monkeypatch.setattr(deploy, "_run", run)
    monkeypatch.setattr(deploy.time, "sleep", lambda _: None)
    deploy._wait_for_build("az", "registry", "subscription", "run-1")
    assert run.call_count == 3


@pytest.mark.parametrize("status", ["Failed", "Canceled", "Error", ""])
def test_acr_build_failure_is_explicit(monkeypatch, status):
    monkeypatch.setattr(deploy, "_run", lambda *_: status)
    with pytest.raises(RuntimeError, match="ended with status"):
        deploy._wait_for_build("az", "registry", "subscription", "run-1")
