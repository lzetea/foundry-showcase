"""Pre-flight checks before a live demo. Read-only except one harmless agent turn.

    python -m agents.asset_management.08_rfp_copilot.preflight          # all checks
    python -m agents.asset_management.08_rfp_copilot.preflight --quick  # skip the orchestrator turn

Never redeploys anything: redeploying the fund API replaces its replica and resets the drafts.
"""

from __future__ import annotations

import argparse
import time

import requests

from .config import ORCHESTRATOR_NAME, env, get_project_client, require


def check(label: str, fn) -> bool:
    started = time.time()
    try:
        detail = fn()
        print(f"  OK   {label} ({time.time() - started:.1f}s) {detail or ''}")
        return True
    except Exception as exc:  # report every failure, keep going
        print(f"  FAIL {label}: {str(exc)[:300]}")
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()

    from .deploy import apim_subscription_key, mcp_list_tools
    from .knowledge_setup import KNOWLEDGE, Search, retrieve
    from azure.identity import DefaultAzureCredential

    results = []
    fund = require("WOODGROVE_FUND_API_URL")
    results.append(check("fund API health", lambda: requests.get(f"{fund}/healthz", timeout=20).raise_for_status()))
    results.append(check(
        "backend rejects calls that bypass the gateway",
        lambda: None if requests.get(f"{fund}/funds", timeout=20).status_code == 401 else (_ for _ in ()).throw(RuntimeError("expected 401")),
    ))
    results.append(check("APIM MCP server lists 10 tools", lambda: _tools(mcp_list_tools(require("WOODGROVE_MCP_SERVER_URL"), apim_subscription_key()))))
    proxy = env("WOODGROVE_ANALYTICS_A2A_URL") or require("WOODGROVE_ANALYTICS_URL")
    results.append(check("A2A agent card via Control Plane proxy", lambda: requests.get(f"{proxy.rstrip('/')}/.well-known/agent-card.json", timeout=30).json()["url"]))
    search = Search(DefaultAzureCredential(process_timeout=60))
    for key in KNOWLEDGE:
        results.append(check(f"Foundry IQ retrieval ({KNOWLEDGE[key].base})", lambda key=key: _hits(retrieve(search, KNOWLEDGE[key], "net and gross performance disclosure ESG"))))
    project = get_project_client()
    results.append(check("agents present", lambda: ", ".join(f"{a.name}" for a in project.agents.list())))
    if not args.quick:
        from .runtime import latest_version, run_turn

        client = project.get_openai_client()
        version = latest_version(project, ORCHESTRATOR_NAME)
        results.append(check(
            f"orchestrator v{version} warm-up turn (analytics over A2A)",
            lambda: run_turn(client, ORCHESTRATOR_NAME, version, "Internal check: what is the 3-year tracking error of HGE, net of fees? One line.")[0][:120],
        ))
    print(f"\n{sum(results)}/{len(results)} checks passed.")
    if not all(results):
        raise SystemExit(1)


def _tools(tools: list[str]) -> str:
    if len(tools) != 10:
        raise RuntimeError(f"expected 10 tools, got {tools}")
    return "save_rfp_draft present" if "save_rfp_draft" in tools else "save_rfp_draft MISSING"


def _hits(result: dict) -> str:
    text = str(result.get("response", ""))
    if len(text) < 50:
        raise RuntimeError("no content retrieved")
    return f"{len(result.get('references', []))} references"


if __name__ == "__main__":
    main()
