"""Is each setup's p95 search latency and total modeled cost within its limit?"""

from math import ceil, fsum

import numpy as np

from ..schema import Budget, CheckResult, Failure, Limit, Run
from .drift import ERROR_RATE, RESAMPLES, SEED
from .repeats import repeat_flags


def measure(run: Run) -> dict[str, dict]:
    """Per setup: latencies of successful searches that were not repeats with their p95, and the cost of every try."""
    latency: dict[str, list[float]] = {}
    cost: dict[str, list[float]] = {}
    for r, repeat in zip(run.records, repeat_flags(run), strict=True):
        cost.setdefault(r.setup, []).append(r.cost)
        times = latency.setdefault(r.setup, [])
        if r.ok and not repeat and r.latency_ms is not None:
            times.append(r.latency_ms)
    return {s: {"latency": float(np.percentile(latency[s], 95)) if latency[s] else None, "cost": fsum(cost[s]),
                "times": latency[s]} for s in cost}


def p95_rise_low(before: list[float], after: list[float], tests: int) -> float:
    """Low end of the bootstrap interval for after's p95 divided by before's p95. One-sided: only a rise can fail."""
    rng = np.random.default_rng(SEED)

    def resampled(times: list[float]) -> np.ndarray:
        # The rank-k value of a resample is the sorted sample at position Beta(k, n - k + 1), so drawing that position
        # gives the same result as resampling all n times, without the work.
        n, k = len(times), ceil(0.95 * len(times))
        return np.sort(times)[(rng.beta(k, n - k + 1, RESAMPLES) * n).astype(int)]

    slowest_before = np.maximum(resampled(before), 1e-3)  # a 0 ms baseline must not divide by zero
    return float(np.percentile(resampled(after) / slowest_before, 100 * ERROR_RATE / tests))


def check_budgets(baseline: Run, candidate: Run, budget: Budget) -> CheckResult:
    result = CheckResult(name="budgets")
    old, new = measure(baseline), measure(candidate)
    tests = sum(bool(old[s]["times"] and new[s]["times"] and budget.setups.get(s, Limit()).p95_latency_ms is None)
                for s in old.keys() & new.keys())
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
            # Two runs' p95 values differ by chance, so against a baseline the low end of the interval is judged.
            judged = value
            if kind == "latency" and absolute is None and before and value is not None:
                judged = before * p95_rise_low(old[setup]["times"], new[setup]["times"], tests)
            result.rows.append({"setup": setup, "metric": kind, "baseline": before, "candidate": value,
                                "judged_value": judged, "limit": most, "limit_source": source})
            if value is None:
                result.failures.append(Failure(kind=kind, subject=setup, message=(
                    f"{setup}: no successful first-time search to measure latency on")))
            elif judged > most:
                at_least = f" (at least {judged:,.4g} after noise)" if judged != value else ""
                result.failures.append(Failure(kind=kind, subject=setup, message=(
                    f"{setup}: {kind} {value:,.4g} {unit}{at_least} is over the limit {most:,.4g} ({source})")))
    return result
