"""Did a provider's scores move between the runs by more than question-to-question noise?"""

from collections import defaultdict
from statistics import fmean

import numpy as np

from ..schema import CheckResult, Failure, Run

RESAMPLES = 10_000
SEED = 0
PASS_AT = 0.5  # a question counts as passed from this mean score on


def question_scores(run: Run) -> dict[tuple[str, str], float]:
    """(setup, question) -> mean score over its scored records."""
    scores = defaultdict(list)
    for r in run.records:
        if r.score is not None:
            scores[r.setup, r.question].append(r.score)
    return {key: fmean(values) for key, values in scores.items()}


def bootstrap_interval(diffs: np.ndarray) -> tuple[float, float]:
    """95% percentile interval of the mean over resampled questions."""
    values, counts = np.unique(diffs, return_counts=True)
    # Drawing how often each distinct difference occurs equals drawing questions with replacement, in less memory.
    drawn = np.random.default_rng(SEED).multinomial(len(diffs), counts / len(diffs), size=RESAMPLES)
    low, high = np.percentile(drawn @ values / len(diffs), [2.5, 97.5])
    return float(low), float(high)


def check_drift(baseline: Run, candidate: Run, min_drift: float) -> CheckResult:
    result = CheckResult(name="drift")
    old, new = question_scores(baseline), question_scores(candidate)
    setups = defaultdict(set)
    for r in baseline.records:
        setups[r.provider].add(r.setup)
    for provider in sorted({r.provider for r in candidate.records} - setups.keys()):
        result.warnings.append(f"{provider}: not in the baseline run, so drift was not checked")

    for provider in sorted(setups):
        in_old = {key for key in old if key[0] in setups[provider]}
        in_new = {key for key in new if key[0] in setups[provider]}
        paired = sorted(in_old & in_new)
        if unpaired := len(in_old ^ in_new):
            result.warnings.append(f"{provider}: {unpaired} scored answers exist in only one run and were left out")
        if not paired:
            result.failures.append(Failure(kind="drift", subject=provider, message=(
                f"{provider}: no question was scored in both runs, so drift cannot be ruled out")))
            continue
        # Compare a setup with itself, then average a question's setups: the question is what gets resampled.
        by_question = defaultdict(list)
        for key in paired:
            by_question[key[1]].append(new[key] - old[key])
            if (old[key] >= PASS_AT) != (new[key] >= PASS_AT):
                result.flagged.append({"setup": key[0], "question": key[1], "baseline": old[key],
                                       "candidate": new[key]})
        diffs = np.array([fmean(d) for d in by_question.values()])
        change = round(float(diffs.mean()), 9)  # so that a change of exactly min_drift is not lost to float error
        low, high = bootstrap_interval(diffs)
        result.rows.append({"provider": provider, "questions": len(diffs), "baseline": fmean(old[k] for k in paired),
                            "candidate": fmean(new[k] for k in paired), "change": change,
                            "ci_low": low, "ci_high": high})
        if (low > 0 or high < 0) and abs(change) >= min_drift:
            result.failures.append(Failure(kind="drift", subject=provider, message=(
                f"{provider}: score moved {change:+.3f} (95% interval {low:+.3f} to {high:+.3f}, "
                f"{len(diffs)} questions)")))
    return result
