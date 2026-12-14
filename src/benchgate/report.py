"""Run the checks and write the result as Markdown and JSON."""

from .checks.budgets import check_budgets
from .checks.coverage import check_coverage
from .checks.digests import check_digests
from .checks.drift import check_drift
from .checks.repeats import check_repeats
from .schema import Budget, CheckResult, Run

SHOWN = 10  # flagged items listed per check in Markdown; the JSON has all of them


def run_checks(baseline: Run, candidate: Run, budget: Budget) -> list[CheckResult]:
    return [
        check_digests(baseline, candidate),
        check_coverage(baseline, candidate, budget.min_coverage),
        check_repeats(baseline, candidate, budget.max_repeats),
        check_drift(baseline, candidate, budget.min_drift),
        check_budgets(baseline, candidate, budget),
    ]


def to_json(baseline: Run, candidate: Run, results: list[CheckResult]) -> dict:
    return {
        "verdict": "fail" if any(r.failures for r in results) else "pass",
        "baseline": baseline.manifest.model_dump(mode="json"),
        "candidate": candidate.manifest.model_dump(mode="json"),
        "checks": [r.model_dump(mode="json") for r in results],
    }


def _cell(value: object) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.0f}" if abs(value) >= 100 else f"{value:.3f}"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _table(rows: list[dict]) -> list[str]:
    head = list(rows[0])
    return [f"| {' | '.join(h.replace('_', ' ') for h in head)} |", "|" + "---|" * len(head),
            *(f"| {' | '.join(_cell(r[h]) for h in head)} |" for r in rows), ""]


def to_markdown(report: dict) -> str:
    old, new = report["baseline"], report["candidate"]
    out = [f"# BenchGate: {report['verdict'].upper()}", "",
           (f"Candidate `{new['run_id']}` ({new['started_at']}) against baseline `{old['run_id']}` "
            f"({old['started_at']})."), ""]
    failures = [(c["name"], f) for c in report["checks"] for f in c["failures"]]
    if failures:
        out += ["## Failures", "", *(f"- **{f['kind']}** ({name}): {f['message']}" for name, f in failures), ""]
    for check in report["checks"]:
        out += [f"## {check['name']}: {'FAIL' if check['failures'] else 'pass'}", ""]
        if check["rows"]:
            out += _table(check["rows"])
        if flagged := check["flagged"]:
            what = "Repeated searches" if check["name"] == "repeats" else "Questions whose result flipped"
            more = f", first {SHOWN} shown" if len(flagged) > SHOWN else ""
            out += [f"{what} ({len(flagged)}{more}):", "", *_table(flagged[:SHOWN])]
        if check["warnings"]:
            out += [*(f"- Warning: {w}" for w in check["warnings"]), ""]
    return "\n".join(out)
