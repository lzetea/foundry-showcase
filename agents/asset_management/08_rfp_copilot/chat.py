"""Chat with the Woodgrove agents from a terminal (rehearsal and Teams fallback).

    python -m agents.asset_management.08_rfp_copilot.chat                        # orchestrator, latest version
    python -m agents.asset_management.08_rfp_copilot.chat --agent woodgrove-compliance-reviewer
    python -m agents.asset_management.08_rfp_copilot.chat --once "Draft the 1/3/5/10-year performance answer for HGE"

Writes (``save_rfp_draft``) always ask for approval in the terminal; denial is respected.
"""

from __future__ import annotations

import argparse
import time

from .config import ORCHESTRATOR_NAME, get_project_client
from .runtime import confirm_in_terminal, latest_version, run_turn


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agent", default=ORCHESTRATOR_NAME)
    parser.add_argument("--version", help="Defaults to the latest version.")
    parser.add_argument("--once", metavar="PROMPT", help="Send one prompt and exit.")
    args = parser.parse_args()

    project = get_project_client()
    client = project.get_openai_client()
    version = args.version or latest_version(project, args.agent)
    print(f"Chatting with {args.agent} v{version}. All data is synthetic. /exit to quit.")
    previous = None
    prompts = [args.once] if args.once else None
    while True:
        query = prompts.pop(0) if prompts else (None if args.once else input("\nYou: ").strip())
        if query is None or query == "/exit":
            break
        if not query:
            continue
        started = time.time()
        answer, previous, calls = run_turn(
            client, args.agent, version, query, previous_response_id=previous, approve=confirm_in_terminal
        )
        tools = ", ".join(f"{c['type']}:{c['name']}" + (" (error)" if c.get("error") else "") for c in calls) or "none"
        print(f"\n{answer}\n\n[{time.time() - started:.1f}s | tools: {tools}]")
        if args.once:
            break


if __name__ == "__main__":
    main()
