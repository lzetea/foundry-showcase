"""Exposure lookup — deterministic, from exposure.csv staged into this image."""

import csv
import json
from pathlib import Path

from agent_framework import tool

_ROWS: dict[str, dict] = {}
_csv = Path(__file__).resolve().parent / "data" / "exposure.csv"
if _csv.exists():
    with _csv.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            _ROWS[row["country_code"].strip().upper()] = row


@tool(approval_mode="never_require")
def lookup_exposure(country_code: str) -> str:
    """Look up benefit volume, float balance, float revenue and network size for a market.

    Pass the two-letter country code, for example "BR".
    """
    row = _ROWS.get((country_code or "").strip().upper())
    return json.dumps(row or {}, ensure_ascii=False)
