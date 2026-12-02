"""Tests for the scenario 08 agent instruction templates (no cloud calls)."""

import importlib

import pytest

pytest.importorskip("dotenv")
create_agents = importlib.import_module("agents.asset_management.08_rfp_copilot.create_agents")


def test_templates_render_without_leftover_placeholders():
    for variant in create_agents.VARIANTS:
        text = create_agents.orchestrator_instructions(variant)
        assert "{" not in text and "}" not in text


def test_v1_has_no_compliance_gate_and_v2_does():
    v1 = create_agents.orchestrator_instructions("v1")
    v2 = create_agents.orchestrator_instructions("v2")
    assert "Compliance Reviewer" not in v1 and "COMP-MKT-07" not in v1
    assert "Compliance Reviewer" in v2 and "COMP-MKT-07" in v2
    assert "never report a better outcome than the reviewer gave" in v2
    assert "Disclosures" in v2


def test_writes_are_the_only_tools_requiring_approval():
    config = importlib.import_module("agents.asset_management.08_rfp_copilot.config")
    assert config.WRITE_TOOLS == ("save_rfp_draft",)
    assert not set(config.READ_TOOLS) & set(config.WRITE_TOOLS)
