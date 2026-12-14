"""Was any search timed although its provider had already received the same query earlier in the run?

A vendor can answer a repeat from its cache, which makes the setup that ran second look faster
(OB-Code-WebSearch issue 73).
"""

from statistics import median

from ..schema import CheckResult, Failure, Run


def repeat_flags(run: Run) -> list[bool]:
    """For each record, whether its provider already received its query. Failed tries count as received."""
    # shortcut: exact text match, so a query that differs only in case or spacing is new; normalise if vendors do.
    seen: set[tuple[str, str]] = set()
    flags = []
    for r in run.records:
        flags.append(r.query is not None and (r.provider, r.query) in seen)
        if r.query is not None:
            seen.add((r.provider, r.query))
    return flags


def check_repeats(baseline: Run, candidate: Run, max_repeats: int) -> CheckResult:
    result = CheckResult(name="repeats")
    if before := sum(repeat_flags(baseline)):
        result.warnings.append(f"the baseline itself holds {before} repeated searches")
    pairs = list(zip(candidate.records, repeat_flags(candidate), strict=True))

    def row(provider: str, setup: str, group: list) -> dict:
        timed = [(r.latency_ms, rep) for r, rep in group if r.ok and r.latency_ms is not None]
        cold = [ms for ms, rep in timed if not rep]
        return {"provider": provider, "setup": setup, "searches": sum(r.query is not None for r, _ in group),
                "repeats": sum(rep for _, rep in group),
                "median_ms_with_repeats": median(ms for ms, _ in timed) if timed else None,
                "median_ms_without_repeats": median(cold) if cold else None}

    for provider in sorted({r.provider for r in candidate.records}):
        mine = [p for p in pairs if p[0].provider == provider]
        total = row(provider, "(all)", mine)
        result.rows.append(total)
        # One provider's setups can hide each other's shift in the total, so each setup gets its own row too.
        setups = sorted({r.setup for r, _ in mine})
        if len(setups) > 1:
            result.rows += [row(provider, s, [p for p in mine if p[0].setup == s]) for s in setups]
        if total["repeats"] > max_repeats:
            result.failures.append(Failure(kind="repeats", subject=provider, message=(
                f"{provider}: {total['repeats']} of {total['searches']} searches repeat a query this provider "
                f"already received (allowed: {max_repeats})")))
    result.flagged = [{"setup": r.setup, "question": r.question, "query": r.query, "latency_ms": r.latency_ms}
                      for r, rep in pairs if rep]
    return result
