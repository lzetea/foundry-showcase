"""Exposure analyst — quantifies what a regulatory change is worth in one market."""

from exposure_tool import lookup_exposure
from hosting import serve

if __name__ == "__main__":
    serve("contoso-desk-exposure-analyst", tools=[lookup_exposure])
