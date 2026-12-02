"""Deterministically generate the synthetic monthly return series.

Run once after changing the fund parameters below:

    python -m agents.asset_management.08_rfp_copilot.funddata.generate

Writes ``data/woodgrove-am/returns_monthly.csv``. The output is committed so the demo
never depends on regenerating it; the seed makes it reproducible.
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

START = (2014, 7)
END = (2026, 6)
SEED = 20260930

# Annual risk-free (3-month bill) rate by calendar year, synthetic.
RISK_FREE_ANNUAL = {
    2014: 0.0003, 2015: 0.0005, 2016: 0.0030, 2017: 0.0090, 2018: 0.0190,
    2019: 0.0210, 2020: 0.0040, 2021: 0.0005, 2022: 0.0200, 2023: 0.0500,
    2024: 0.0510, 2025: 0.0420, 2026: 0.0380,
}

# Benchmark regimes: (monthly mean, monthly stdev).
BENCHMARKS = {
    "equity_global": (0.0070, 0.036),
    "bond_agg": (0.0016, 0.010),
    "equity_growth": (0.0100, 0.044),
}

# Market-wide shocks (percent), added to each benchmark family in that month.
SHOCKS = {
    "2015-08": (-5.0, 0.2, -6.0),
    "2016-01": (-5.0, 0.6, -6.0),
    "2018-02": (-4.0, -0.8, -3.0),
    "2018-10": (-7.0, -0.5, -9.0),
    "2018-12": (-6.0, 1.5, -8.0),
    "2019-01": (6.0, 0.8, 7.0),
    "2020-02": (-7.0, 1.2, -6.0),
    "2020-03": (-13.0, -0.8, -12.0),
    "2020-04": (10.0, 1.5, 13.0),
    "2020-11": (9.0, 0.9, 9.0),
    "2022-01": (-6.0, -2.0, -8.0),
    "2022-02": (-3.0, -1.2, -4.0),
    "2022-03": (2.0, -2.8, 3.0),
    "2022-04": (-9.0, -3.5, -12.0),
    "2022-05": (-1.0, -0.5, -3.0),
    "2022-06": (-9.0, -1.8, -9.0),
    "2022-08": (-4.0, -2.8, -5.0),
    "2022-09": (-10.0, -4.2, -10.0),
    "2022-10": (5.0, -1.3, 4.0),
    "2022-11": (7.0, 3.6, 5.0),
    "2022-12": (-4.0, -0.6, -7.0),
    "2023-11": (8.0, 4.5, 9.0),
    "2024-04": (-3.0, -2.5, -4.0),
    "2025-04": (-5.0, 0.4, -6.0),
    "2025-05": (5.0, -0.7, 7.0),
}

# Since-inception annualized benchmark returns the random paths are calibrated to.
BENCHMARK_TARGETS = {"equity_global": 0.090, "bond_agg": 0.016, "equity_growth": 0.145}

# fund_id -> (benchmark family, beta, annual gross alpha, annual tracking error,
#             net expense ratio used for net-of-fee returns)
FUNDS = {
    "HGE": ("equity_global", 0.95, 0.018, 0.045, 0.0085),
    "LCP": ("bond_agg", 1.02, 0.008, 0.012, 0.0049),
    "SLG": ("equity_growth", 1.05, 0.010, 0.060, 0.0070),
}
_FAMILY_INDEX = {"equity_global": 0, "bond_agg": 1, "equity_growth": 2}


def _annualized(values: list[float]) -> float:
    total = 1.0
    for value in values:
        total *= 1 + value
    return total ** (12 / len(values)) - 1


def _calibrate(values: list[float], target: float) -> list[float]:
    """Shift a path by a constant monthly drift so its annualized return hits ``target``."""
    low, high = -0.05, 0.05
    for _ in range(80):
        mid = (low + high) / 2
        if _annualized([v + mid for v in values]) < target:
            low = mid
        else:
            high = mid
    return [v + (low + high) / 2 for v in values]


def months() -> list[str]:
    year, month = START
    out = []
    while (year, month) <= END:
        out.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return out


def generate() -> list[dict[str, str]]:
    rng = random.Random(SEED)
    periods = months()
    bench_series: dict[str, list[float]] = {}
    for family, (mu, sigma) in BENCHMARKS.items():
        series = []
        for label in periods:
            shock = SHOCKS.get(label, (0.0, 0.0, 0.0))[_FAMILY_INDEX[family]] / 100
            series.append(rng.gauss(mu, sigma * 0.7) + shock)
        bench_series[family] = _calibrate(series, BENCHMARK_TARGETS[family])

    rows: list[dict[str, str]] = []
    for fund_id, (family, beta, alpha, te, expense) in FUNDS.items():
        fund_rng = random.Random(f"{SEED}-{fund_id}")
        raw = []
        for i, label in enumerate(periods):
            rf = (1 + RISK_FREE_ANNUAL[int(label[:4])]) ** (1 / 12) - 1
            bench = bench_series[family][i]
            noise = fund_rng.gauss(0.0, te / (12 ** 0.5))
            raw.append(rf + beta * (bench - rf) + noise)
        gross_path = _calibrate(raw, BENCHMARK_TARGETS[family] + alpha)
        for i, label in enumerate(periods):
            rf = (1 + RISK_FREE_ANNUAL[int(label[:4])]) ** (1 / 12) - 1
            bench = bench_series[family][i]
            gross = gross_path[i]
            net = (1 + gross) * (1 - expense / 12) - 1
            rows.append(
                {
                    "month": label,
                    "fund_id": fund_id,
                    "gross_return": f"{gross:.6f}",
                    "net_return": f"{net:.6f}",
                    "benchmark_return": f"{bench:.6f}",
                    "risk_free": f"{rf:.6f}",
                }
            )
    return rows


def main() -> None:
    target = Path(__file__).resolve().parents[4] / "data" / "woodgrove-am" / "returns_monthly.csv"
    rows = generate()
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {target}")


if __name__ == "__main__":
    main()
