"""Risk statistics used by the external portfolio-analytics agent."""

from __future__ import annotations

from math import sqrt
from statistics import covariance, mean, stdev, variance

from . import store
from .perf import annualize, cumulative

BASES = ("net", "gross")
METHODOLOGY = (
    "Monthly returns over the trailing window. Annualized return is geometric. "
    "Volatility and tracking error are sample standard deviations of monthly "
    "returns (fund, and fund minus benchmark) multiplied by sqrt(12). Sharpe ratio = "
    "(annualized return - annualized risk-free) / volatility. Information ratio = "
    "(annualized fund return - annualized benchmark return) / tracking error. "
    "Beta = covariance(fund, benchmark) / variance(benchmark). Capture ratios compare "
    "average fund and benchmark returns in months when the benchmark rose or fell. "
    "Maximum drawdown is the largest peak-to-trough fall of the cumulative return index."
)


def _max_drawdown(values: list[float]) -> float:
    level, peak, worst = 1.0, 1.0, 0.0
    for value in values:
        level *= 1 + value
        peak = max(peak, level)
        worst = min(worst, level / peak - 1)
    return worst


def _capture(fund: list[float], bench: list[float], up: bool) -> float | None:
    pairs = [(f, b) for f, b in zip(fund, bench) if (b > 0 if up else b < 0)]
    if not pairs:
        return None
    return mean(f for f, _ in pairs) / mean(b for _, b in pairs) * 100


def risk_metrics(fund_id: str, years: int = 3, basis: str = "net") -> dict:
    if basis not in BASES:
        raise ValueError(f"basis must be one of {', '.join(BASES)}")
    if years < 1:
        raise ValueError("years must be at least 1")
    fund = store.fund(fund_id)
    series = store.monthly_returns(fund_id)
    months = years * 12
    if len(series) < months:
        raise ValueError(f"Only {len(series) // 12} full years of history are available for {fund['fund_id']}.")
    window = series[-months:]
    returns = [getattr(r, basis) for r in window]
    bench = [r.benchmark for r in window]
    active = [f - b for f, b in zip(returns, bench)]

    ann_return = annualize(cumulative(returns), months)
    ann_bench = annualize(cumulative(bench), months)
    ann_rf = annualize(cumulative([r.risk_free for r in window]), months)
    volatility = stdev(returns) * sqrt(12)
    tracking_error = stdev(active) * sqrt(12)
    up_capture = _capture(returns, bench, up=True)
    down_capture = _capture(returns, bench, up=False)

    def pct(value: float) -> float:
        return round(value * 100, 2)

    return {
        "fund_id": fund["fund_id"],
        "fund_name": fund["name"],
        "benchmark": fund["benchmark"],
        "as_of": store.as_of(),
        "window": {"years": years, "start_month": window[0].month, "end_month": window[-1].month},
        "basis": basis,
        "annualized_return_pct": pct(ann_return),
        "benchmark_annualized_return_pct": pct(ann_bench),
        "annualized_volatility_pct": pct(volatility),
        "benchmark_volatility_pct": pct(stdev(bench) * sqrt(12)),
        "sharpe_ratio": round((ann_return - ann_rf) / volatility, 2),
        "tracking_error_pct": pct(tracking_error),
        "information_ratio": round((ann_return - ann_bench) / tracking_error, 2),
        "beta": round(covariance(returns, bench) / variance(bench), 2),
        "max_drawdown_pct": pct(_max_drawdown(returns)),
        "upside_capture_pct": round(up_capture, 1) if up_capture is not None else None,
        "downside_capture_pct": round(down_capture, 1) if down_capture is not None else None,
        "methodology": METHODOLOGY,
        "note": "Synthetic demo data; not actual performance or risk.",
    }
