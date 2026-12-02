"""Precedent analyst — finds the closest prior episode and what it cost."""

from hosting import serve
from knowledge import search_knowledge

if __name__ == "__main__":
    serve("contoso-desk-precedent-analyst", tools=[search_knowledge])
