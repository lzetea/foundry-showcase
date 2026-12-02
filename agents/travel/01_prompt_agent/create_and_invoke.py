"""
Step 1A — Create and invoke the Contoso Travel prompt agent.

The agent grounds on two server-side tools — the Foundry IQ knowledge base
(bookable inventory + destination guides) and web search — so it works in any
Foundry-managed caller, including the portal playground.

This script is the one place that **bumps the agent version**. All other
scripts (``scenario.py`` used by trace/evaluate/redteam) reuse whatever
version this script last created.

Run ``cleanup.py`` after the demo to delete the agent and every version.
"""

from agents.shared.config import MODEL_NAME, SEARCH_ENDPOINT, get_clients

from .agent_def import AGENT_NAME, get_or_create_agent, run_agent
from .knowledge_setup import ensure_knowledge_base


TEST_QUERIES = [
    # Inventory questions - answered by the Foundry IQ knowledge base
    # (flights.md / hotels.md / car_rentals.md are indexed).
    "What flights are available from Seattle to Paris?",
    "Find me a 5-star hotel in Tokyo with a hot spring.",
    "Plan a trip from Chicago to Rome - I need flights, hotel, and a car rental.",
    # Destination knowledge - also from the Foundry IQ knowledge base.
    "What should I know before visiting Tokyo - best season to go, the local "
    "currency, and a few etiquette tips?",
    # Live info - the server-side web search tool.
    "I'm heading to Rome next week - what's the current weather forecast there, "
    "and are there any major events or travel advisories I should know about?",
]


def main() -> None:
    project_client, openai_client = get_clients()

    if SEARCH_ENDPOINT:
        print("Ensuring Foundry IQ knowledge base ...")
        ensure_knowledge_base()
    else:
        print("AZURE_AI_SEARCH_ENDPOINT not set - skipping Foundry IQ knowledge base.")

    print("Creating Contoso Travel prompt agent ...")
    agent = get_or_create_agent(project_client, MODEL_NAME)
    print(f"  Agent: {agent.name} (version {agent.version})")

    for query in TEST_QUERIES:
        print(f"\n{'=' * 70}\nUser: {query}\n{'=' * 70}")
        conversation = openai_client.conversations.create()
        try:
            answer = run_agent(
                openai_client,
                agent_name=agent.name,
                conversation_id=conversation.id,
                query=query,
                verbose=True,
            )
            print(f"\nAssistant: {answer}")
        finally:
            openai_client.conversations.delete(conversation.id)

    print(f"\n{'=' * 70}")
    print(f"Agent: {agent.name} v{agent.version}")
    print("This version is reused by trace.py, evaluate.py, and redteam.py.")
    print(f"{'=' * 70}")


if __name__ == "__main__":
    main()
