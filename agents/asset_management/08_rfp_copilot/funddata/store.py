"""Load the synthetic Woodgrove fixtures (fund reference data and monthly returns)."""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def data_dir() -> Path:
    """Resolve the fixture folder: ``WOODGROVE_DATA_DIR`` or the repository copy."""
    configured = os.environ.get("WOODGROVE_DATA_DIR")
    if configured:
        return Path(configured)
    for candidate in (Path(__file__).resolve().parents[4] / "data" / "woodgrove-am", Path("/app/data")):
        if (candidate / "funds.json").exists():
            return candidate
    raise FileNotFoundError("Woodgrove fixtures not found. Set WOODGROVE_DATA_DIR to the folder containing funds.json.")


@dataclass(frozen=True)
class MonthlyReturn:
    month: str
    gross: float
    net: float
    benchmark: float
    risk_free: float


class UnknownFundError(KeyError):
    """Raised for a fund identifier that is not in the fixtures."""


@lru_cache(maxsize=1)
def reference() -> dict:
    return json.loads((data_dir() / "funds.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _returns() -> dict[str, tuple[MonthlyReturn, ...]]:
    series: dict[str, list[MonthlyReturn]] = {}
    with (data_dir() / "returns_monthly.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            series.setdefault(row["fund_id"], []).append(
                MonthlyReturn(
                    month=row["month"],
                    gross=float(row["gross_return"]),
                    net=float(row["net_return"]),
                    benchmark=float(row["benchmark_return"]),
                    risk_free=float(row["risk_free"]),
                )
            )
    return {fund_id: tuple(sorted(items, key=lambda r: r.month)) for fund_id, items in series.items()}


def as_of() -> str:
    return reference()["as_of"]


def firm() -> dict:
    return reference()["firm"]


def funds() -> list[dict]:
    return reference()["funds"]


def normalize_fund_id(fund_id: str) -> str:
    key = (fund_id or "").strip().upper()
    known = {fund["fund_id"] for fund in funds()}
    if key in known:
        return key
    # Accept a fund name as a convenience for LLM callers.
    for fund in funds():
        if fund["name"].lower() == (fund_id or "").strip().lower():
            return fund["fund_id"]
    raise UnknownFundError(f"Unknown fund '{fund_id}'. Known fund ids: {', '.join(sorted(known))}.")


def fund(fund_id: str) -> dict:
    key = normalize_fund_id(fund_id)
    return next(item for item in funds() if item["fund_id"] == key)


def monthly_returns(fund_id: str) -> tuple[MonthlyReturn, ...]:
    return _returns()[normalize_fund_id(fund_id)]
