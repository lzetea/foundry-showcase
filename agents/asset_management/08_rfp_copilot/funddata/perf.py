"""Trailing and calendar-year performance from the synthetic monthly series."""

from __future__ import annotations

from math import prod

from . import store

PERIODS = (("1Y", 12), ("3Y", 36), ("5Y", 60), ("10Y", 120))


def cumulative(values: list[float]) -> float:
    return prod(1 + value for value in values) - 1


def annualize(total: float, months: int) -> float:
    return (1 + total) ** (12 / months) - 1


def _pct(value: float) -> float:
    return round(value * 100, 2)


def _period_row(label: str, window: tuple[store.MonthlyReturn, ...]) -> dict:
    months = len(window)

    def period_return(values: list[float]) -> float:
        total = cumulative(values)
        return annualize(total, months) if months > 12 else total

    gross = period_return([r.gross for r in window])
    net = period_return([r.net for r in window])
    bench = period_return([r.benchmark for r in window])
    return {
        "period": label,
        "months": months,
        "start_month": window[0].month,
        "end_month": window[-1].month,
        "annualized": months > 12,
        "gross_pct": _pct(gross),
        "net_pct": _pct(net),
        "benchmark_pct": _pct(bench),
        "excess_gross_pct": _pct(gross - bench),
        "excess_net_pct": _pct(net - bench),
    }


def trailing_returns(fund_id: str) -> dict:
    fund = store.fund(fund_id)
    series = store.monthly_returns(fund_id)
    rows = [_period_row(label, series[-months:]) for label, months in PERIODS if len(series) >= months]
    rows.append(_period_row("Since inception", series))
    return {
        "fund_id": fund["fund_id"],
        "fund_name": fund["name"],
        "as_of": store.as_of(),
        "benchmark": fund["benchmark"],
        "net_of_fee_basis": fund["net_of_fee_basis"],
        "inception_date": fund["inception_date"],
        "note": "Periods longer than one year are annualized. Synthetic demo data; not actual performance.",
        "periods": rows,
    }


def calendar_year_returns(fund_id: str) -> dict:
    fund = store.fund(fund_id)
    by_year: dict[str, list[store.MonthlyReturn]] = {}
    for item in store.monthly_returns(fund_id):
        by_year.setdefault(item.month[:4], []).append(item)
    years = []
    for year, items in sorted(by_year.items()):
        years.append(
            {
                "year": year,
                "months": len(items),
                "partial": len(items) < 12,
                "gross_pct": _pct(cumulative([r.gross for r in items])),
                "net_pct": _pct(cumulative([r.net for r in items])),
                "benchmark_pct": _pct(cumulative([r.benchmark for r in items])),
            }
        )
    return {
        "fund_id": fund["fund_id"],
        "fund_name": fund["name"],
        "as_of": store.as_of(),
        "benchmark": fund["benchmark"],
        "net_of_fee_basis": fund["net_of_fee_basis"],
        "note": "Partial years are cumulative, not annualized. Synthetic demo data; not actual performance.",
        "years": years,
    }
