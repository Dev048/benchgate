"""Each check on small hand-made runs, where the right answer is known without running the code."""

import hashlib
from datetime import UTC, datetime

import numpy as np
import pytest
from pydantic import ValidationError

from benchgate.checks.budgets import check_budgets, p95_rise_low
from benchgate.checks.coverage import check_coverage
from benchgate.checks.digests import check_digests
from benchgate.checks.drift import check_drift
from benchgate.checks.repeats import check_repeats
from benchgate.schema import Budget, Manifest, Record, Run

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def rec(setup="a_x", question="q1", query="?", ms=100.0, cost=0.01, score=1.0, ok=True) -> Record:
    return Record(provider=setup.split("_")[0].split("+")[0], setup=setup, question=question, query=query,
                  latency_ms=ms, cost=cost, score=score, ok=ok)


def run(records, dataset="0" * 64, config="1" * 64, files=(None, None)) -> Run:
    manifest = Manifest(run_id="r", dataset_sha256=dataset, config_sha256=config, started_at=NOW, ended_at=NOW)
    return Run(manifest, records, *files)


def scored(scores, setup="a_x") -> list[Record]:
    return [rec(setup, f"q{i}", f"{setup} {i}", score=s) for i, s in enumerate(scores)]


def kinds(result) -> list[tuple[str, str]]:
    return [(f.kind, f.subject) for f in result.failures]


# digests

def test_digest_changed_between_runs():
    r = check_digests(run([rec()]), run([rec()], dataset="2" * 64, config="3" * 64))
    assert kinds(r) == [("dataset", "candidate"), ("config", "candidate")]


def test_digest_recomputed_from_files(tmp_path):
    data, config = tmp_path / "dataset.jsonl", tmp_path / "config.json"
    data.write_bytes(b"questions\n")
    config.write_bytes(b"{}")
    sha = [hashlib.sha256(f.read_bytes()).hexdigest() for f in (data, config)]
    good = run([rec()], *sha, files=(data, config))
    assert kinds(check_digests(good, good)) == []
    # Both manifests agree, but the candidate's file holds other bytes.
    edited = tmp_path / "edited.jsonl"
    edited.write_bytes(b"other\n")
    r = check_digests(good, run([rec()], *sha, files=(edited, config)))
    assert len(r.failures) == 2 and "its manifest says" in r.failures[0].message
    assert kinds(check_digests(good, run([rec()], *sha, files=(tmp_path / "gone", config)))) == [
        ("dataset", "candidate")]


# coverage

def test_missing_setup_fails_even_when_its_provider_is_still_there():
    old = run(scored([1.0] * 20, "a_x") + scored([1.0] * 20, "a_y"))
    r = check_coverage(old, run(scored([1.0] * 20, "a_x")), 0.95)
    assert kinds(r) == [("coverage", "a_y")] and "missing from the candidate" in r.failures[0].message


def test_too_few_questions_fails_and_exactly_enough_passes():
    old = run(scored([1.0] * 20))
    assert kinds(check_coverage(old, run(scored([1.0] * 18)), 0.95)) == [("coverage", "a_x")]
    assert kinds(check_coverage(old, run(scored([1.0] * 19)), 0.95)) == []  # exactly 95%
    assert kinds(check_coverage(old, run(scored([1.0] * 18)), 0.9)) == []  # the share is configurable
    assert kinds(check_coverage(old, old, 1.0)) == []


def test_dropping_only_the_scores_counts_as_missing():
    old = run(scored([1.0] * 10 + [0.0] * 10))
    hidden = run([r.model_copy(update={"score": r.score or None}) for r in old.records])
    assert kinds(check_coverage(old, hidden, 0.95)) == [("coverage", "a_x")]
    assert kinds(check_coverage(hidden, hidden, 0.95)) == []  # never scored in the baseline: nothing was lost


# repeats

def test_issue_73_pattern():
    """The issue's own example: two firecrawl modes, 10 questions, 900 ms cold, 150 ms cached."""
    arms = ["firecrawl+search_only", "firecrawl+search_and_fetch"]
    records = []
    for k, arm in enumerate(arms):
        for q in range(10):
            records.append(rec(arm, f"q{q}", f"first {q}", 150 if k else 900))
            records.append(rec(arm, f"q{q}", f"{arm} follow-up {q}", 900, score=None))
    r = check_repeats(run([rec()]), run(records), 0)
    assert kinds(r) == [("repeats", "firecrawl")]
    by_setup = {row["setup"]: row for row in r.rows}
    second = by_setup["firecrawl+search_and_fetch"]
    assert (second["repeats"], second["median_ms_with_repeats"], second["median_ms_without_repeats"]) == (10, 525, 900)
    assert by_setup["firecrawl+search_only"]["repeats"] == 0
    assert by_setup["(all)"]["median_ms_with_repeats"] == 900  # the provider total hides the shift


def test_failed_try_counts_as_received_and_other_provider_does_not():
    records = [rec("a_x", query="s", ok=False, ms=None), rec("a_y", query="s"), rec("b_x", query="s"),
               rec("a_x", query=None, ms=None), rec("a_x", query=None, ms=None)]
    r = check_repeats(run([rec()]), run(records), 0)
    assert [(f["setup"], f["query"]) for f in r.flagged] == [("a_y", "s")]
    assert kinds(r) == [("repeats", "a")]
    assert kinds(check_repeats(run([rec()]), run(records), 1)) == []


# budgets

def test_budget_against_baseline_and_file():
    old = run([rec(query=str(i), ms=100, cost=0.01) for i in range(20)])
    new = run([rec(query=str(i), ms=130, cost=0.012) for i in range(20)])
    assert kinds(check_budgets(old, new, Budget())) == [("latency", "a_x"), ("cost", "a_x")]
    loose = Budget.model_validate({"setups": {"a_x": {"p95_latency_ms": 130, "cost_usd": 0.25}}})
    assert kinds(check_budgets(old, new, loose)) == []
    assert kinds(check_budgets(old, old, Budget(latency_tolerance=0, cost_tolerance=0))) == []


def test_repeats_do_not_hide_a_latency_regression():
    old = run([rec(query=str(i), ms=100) for i in range(5)])
    new = run([rec(query=str(i), ms=200) for i in range(5)] + [rec(query="0", ms=1) for _ in range(200)])
    assert ("latency", "a_x") in kinds(check_budgets(old, new, Budget()))


def test_no_latency_left_to_measure_fails():
    assert kinds(check_budgets(run([rec()]), run([rec(ok=False)]), Budget())) == [("latency", "a_x")]


def test_latency_rise_must_be_larger_than_noise():
    rng = np.random.default_rng(1)
    times = rng.lognormal(6, 0.35, 150)
    old = run([rec(query=str(i), ms=t) for i, t in enumerate(times)])
    slower = [run([rec(query=str(i), ms=t * f) for i, t in enumerate(times)]) for f in (1.2, 2.0)]
    assert [kinds(check_budgets(old, new, Budget())) for new in slower] == [[], [("latency", "a_x")]]
    # An absolute limit is not a comparison of two noisy runs, so it is applied to the p95 as measured.
    fixed = Budget.model_validate({"setups": {"a_x": {"p95_latency_ms": float(np.percentile(times, 95))}}})
    assert kinds(check_budgets(old, slower[0], fixed)) == [("latency", "a_x")]


def test_p95_interval_matches_plain_resampling():
    rng = np.random.default_rng(2)
    a, b = list(rng.lognormal(6, 0.35, 150)), list(rng.lognormal(6.3, 0.35, 150))

    def plain(times):
        return np.sort(rng.choice(times, (10_000, 150)), axis=1)[:, 142]  # the 143rd of 150

    assert p95_rise_low(a, b, 4) == pytest.approx(np.percentile(plain(b) / plain(a), 1.25), rel=0.02)


def test_zero_latency_baseline_does_not_pass_silently():
    old, new = run([rec(ms=0)]), run([rec(ms=50)])
    assert kinds(check_budgets(old, new, Budget())) == [("latency", "a_x")]


# drift

def test_drift_needs_both_significance_and_size():
    old = run(scored([1.0] * 100))
    down = run(scored([0.0] * 20 + [1.0] * 80))
    r = check_drift(old, down, 0.05)
    assert kinds(r) == [("drift", "a")] and r.rows[0]["change"] == -0.2 and len(r.flagged) == 20
    assert r.rows[0]["ci_low"] < -0.2 < r.rows[0]["ci_high"] < 0
    assert kinds(check_drift(old, down, 0.21)) == []  # significant, but under the minimum
    assert kinds(check_drift(old, run(scored([0.0] + [1.0] * 99)), 0.0)) == []  # 1 flip: interval reaches zero
    assert check_drift(old, down, 0.05) == r  # seeded


def test_drift_interval_widens_with_the_number_of_providers():
    old = run([r for s in ("a_x", "b_x", "c_x") for r in scored([1.0] * 100, s)])
    r = check_drift(old, old, 0.05)
    assert len(r.rows) == 3 and kinds(r) == []
    down = scored([0.0] * 10 + [1.0] * 90)
    alone = check_drift(run(scored([1.0] * 100)), run(down), 0.05).rows[0]
    of_three = check_drift(old, run(down + scored([1.0] * 100, "b_x") + scored([1.0] * 100, "c_x")), 0.05).rows[0]
    assert of_three["ci_low"] < alone["ci_low"] and alone["ci_high"] < of_three["ci_high"]


def test_drift_interval_close_to_normal_theory():
    r = check_drift(run(scored([1.0] * 400)), run(scored([0.0] * 100 + [1.0] * 300)), 0.05).rows[0]
    half = 1.96 * (0.25 * 0.75 / 400) ** 0.5
    assert r["ci_low"] == pytest.approx(-0.25 - half, abs=0.005)
    assert r["ci_high"] == pytest.approx(-0.25 + half, abs=0.005)


def test_drift_compares_each_setup_with_itself():
    """Dropping a provider's weaker setup is not a score change, only a warning."""
    old = run(scored([1.0] * 50, "a_x") + scored([0.0] * 50, "a_y"))
    r = check_drift(old, run(scored([1.0] * 50, "a_x")), 0.05)
    assert kinds(r) == [] and "50 scored answers" in r.warnings[0]


def test_provider_that_cannot_be_compared_fails():
    old = run(scored([1.0] * 5) + scored([1.0] * 5, "b_x"))
    assert kinds(check_drift(old, run(scored([1.0] * 5)), 0.05)) == [("drift", "b")]


# schema

@pytest.mark.parametrize("bad", [{"provider": "b"}, {"latency_ms": -1}, {"score": 1.5}, {"cost": float("nan")},
                                 {"surprise": 1}])
def test_bad_record_is_rejected(bad):
    with pytest.raises(ValidationError):
        Record.model_validate(rec().model_dump() | bad)
