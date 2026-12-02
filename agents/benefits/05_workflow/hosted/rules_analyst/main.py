"""Rules analyst — establishes what a regulatory signal actually changes."""

from hosting import serve
from knowledge import search_knowledge

if __name__ == "__main__":
    serve("contoso-desk-rules-analyst", tools=[search_knowledge])
