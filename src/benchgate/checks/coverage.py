"""Does the candidate hold every setup of the baseline, and nearly all of each setup's questions?"""

from ..schema import CheckResult, Failure, Run


def check_coverage(baseline: Run, candidate: Run, min_share: float) -> CheckResult:
    result = CheckResult(name="coverage")

    def answers(run: Run, setup: str) -> tuple[set[str], set[str]]:
        """The questions a setup was asked, and those it has a score for."""
        mine = [r for r in run.records if r.setup == setup]
        return {r.question for r in mine}, {r.question for r in mine if r.score is not None}

    present = {r.setup for r in candidate.records}
    for setup in sorted({r.setup for r in baseline.records}):
        asked, scored = answers(baseline, setup)
        new_asked, new_scored = answers(candidate, setup)
        # A question scored in the baseline must be scored again: losing only the score hides it from the drift check.
        missing = (asked - new_asked) | (scored - new_scored)
        share = (len(asked) - len(missing)) / len(asked)
        result.rows.append({"setup": setup, "baseline_questions": len(asked), "missing": len(missing),
                            "share_covered": share})
        if setup not in present:
            result.failures.append(Failure(kind="coverage", subject=setup, message=(
                f"{setup}: in the baseline but missing from the candidate")))
        elif share < min_share:
            result.failures.append(Failure(kind="coverage", subject=setup, message=(
                f"{setup}: {len(missing)} of {len(asked)} baseline questions are missing or unscored "
                f"({share:.1%} covered, {min_share:.0%} needed)")))
    return result
