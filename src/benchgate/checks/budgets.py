"""Is each setup's p95 search latency and total modeled cost within its limit?"""

from math import fsum

import numpy as np

from ..schema import Budget, CheckResult, Failure, Limit, Run
from .repeats import repeat_flags


def measure(run: Run) -> dict[str, dict]:
    """Per setup: p95 latency of successful searches that were not repeats, and the cost of every try."""
    latency: dict[str, list[float]] = {}
    cost: dict[str, list[float]] = {}
    for r, repeat in zip(run.records, repeat_flags(run), strict=True):
        cost.setdefault(r.setup, []).append(r.cost)
        times = latency.setdefault(r.setup, [])
        if r.ok and not repeat and r.latency_ms is not None:
            times.append(r.latency_ms)
    return {s: {"latency": float(np.percentile(latency[s], 95)) if latency[s] else None, "cost": fsum(cost[s])}
            for s in cost}


def check_budgets(baseline: Run, candidate: Run, budget: Budget) -> CheckResult:
    result = CheckResult(name="budgets")
    old, new = measure(baseline), measure(candidate)
    for setup in sorted(old.keys() | new.keys() | budget.setups.keys()):
        if setup not in new:
            result.warnings.append(f"{setup}: not in the candidate run, so its budget was not checked")
            continue
        limit = budget.setups.get(setup, Limit())
        for kind, absolute, tolerance, unit in (
            ("latency", limit.p95_latency_ms, budget.latency_tolerance, "ms p95"),
            ("cost", limit.cost_usd, budget.cost_tolerance, "USD"),
        ):
            before, value = old.get(setup, {}).get(kind), new[setup][kind]
            if absolute is not None:
                most, source = absolute, "budget file"
            elif before is not None:
                most, source = before * (1 + tolerance), f"baseline + {tolerance:.0%}"
            else:
                if value is not None:
                    result.warnings.append(f"{setup}: no baseline and no budget for {kind}, not checked")
                continue
            result.rows.append({"setup": setup, "metric": kind, "baseline": before, "candidate": value,
                                "limit": most, "limit_source": source})
            if value is None:
                result.failures.append(Failure(kind=kind, subject=setup, message=(
                    f"{setup}: no successful first-time search to measure latency on")))
            elif value > most:
                result.failures.append(Failure(kind=kind, subject=setup, message=(
                    f"{setup}: {kind} {value:,.4g} {unit} is over the limit {most:,.4g} ({source})")))
    return result
