# BenchGate

A small command-line gate for benchmark runs. It compares a candidate run with a baseline run before you publish,
and fails when:

1. the **dataset or config digest** differs, or a file does not match its own manifest;
2. a **search was timed although its provider had already received the same query** in that run, so the answer may
   have come from a cache;
3. a provider's **score moved by more than noise**;
4. a setup's **p95 latency or modeled cost** is over its limit;
5. a **setup is missing**, or fewer than 95% of its baseline questions are covered.

BenchGate builds on the idea in [issue #71](https://github.com/openbenchmarks-labs/OB-Code-WebSearch/issues/71) of
OB-Code-WebSearch, which proposes a pre-publish release gate. See [related work](#ob-code-websearch-runs).

It makes no network calls and calls no model. Every detection number on this page comes from **synthetic data**.

## Setup

Needs [uv](https://docs.astral.sh/uv/) (Python 3.11+ is installed by uv if missing).

```sh
uv sync
```

## Demo

```sh
make demo
```

This runs the tests, checks a clean pair (exit code 0), checks a pair with five injected faults (exit code 1), and
runs the detection eval. Without `make`:

```sh
uv run pytest
uv run benchgate check examples/clean_pair/baseline examples/clean_pair/candidate --budget examples/budget.json
uv run benchgate check examples/faulty_pair/baseline examples/faulty_pair/candidate --budget examples/budget.json
uv run python -m eval.run_eval
```

The faulty pair's failures, as printed:

```
- **dataset** (digests): candidate dataset.jsonl has sha256 0a018c6ba512, its manifest says e076ed8d5320
- **dataset** (digests): dataset changed: baseline e076ed8d5320, candidate 0a018c6ba512
- **repeats** (repeats): alpha: 15 of 300 searches repeat a query this provider already received (allowed: 0)
- **drift** (drift): beta: score moved -0.140 (98.3% interval -0.247 to -0.033, 150 questions)
- **latency** (budgets): alpha_fast: latency 1,260 ms p95 is over the limit 1,100 (budget file)
- **cost** (budgets): beta_core: cost 1.553 USD is over the limit 1.27 (baseline + 10%)
```

This pair was picked because all five faults are caught in it. Smaller faults are often missed; see the results below.

## Use

```sh
benchgate check BASELINE CANDIDATE [--budget budget.json] [--out DIR]
```

The Markdown report goes to stdout. `--out` also writes `report.md` and `report.json`.
Exit codes: `0` all checks passed, `1` a check failed, `2` the input could not be read.

A run folder holds `manifest.json`, `dataset.jsonl`, `config.json` and `records.jsonl`. The fields are defined in
[schema.py](src/benchgate/schema.py), and `examples/` has complete runs. Two rules matter most:

- `records.jsonl` has one line per search, **in the order the searches were sent**, failed tries included.
- An answer that made several searches puts its score on exactly one of those lines and `null` on the others.

The budget file is optional, and so is every field in it. The values shown for the last five are the defaults:

```json
{
 "setups": {"alpha_fast": {"p95_latency_ms": 1100, "cost_usd": 0.85}},
 "latency_tolerance": 0.10,
 "cost_tolerance": 0.10,
 "min_drift": 0.05,
 "max_repeats": 0,
 "min_coverage": 0.95
}
```

A setup with no absolute limit is held to the baseline plus the tolerance. An absolute latency limit is compared with the
p95 as measured, without a noise allowance.

### GitHub Actions

Sample only; it has not been run. Replace the run folders with yours.

```yaml
name: benchgate
on: pull_request
permissions:
  contents: read
jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - uses: astral-sh/setup-uv@1db35dd8eee11c5894872e0b383ae6c406cf738d # v10.4.0
      - run: >-
          uvx --from git+https://github.com/Dev048/benchgate benchgate check
          runs/published runs/candidate --budget budget.json >> "$GITHUB_STEP_SUMMARY"
```

## How it works

```
run folder --> loader.py (or adapters/ob_websearch.py) --> Run --> checks/*.py --> report.py --> cli.py
```

- `digests.py` recomputes both sha256 values, compares them with the manifest, then compares the two runs.
- `coverage.py` fails when a baseline setup is missing from the candidate, or when fewer than `min_coverage` of a setup's
  baseline questions are there. A question that had a score and lost it counts as missing.
- `repeats.py` flags exact repeats per provider (the setup name before the first underscore). It reports the median
  latency with and without them, for the provider and for each of its setups. The per-setup rows matter: in the
  example of [issue 73](https://github.com/openbenchmarks-labs/OB-Code-WebSearch/issues/73) the second setup reads
  525 ms instead of 900 ms, while the provider's own median stays at 900 ms with or without repeats.
- `drift.py` takes each question's score difference per provider and resamples the questions 10,000 times with a fixed
  seed. It fails when the interval excludes zero and the change is at least `min_drift`, **in either direction**. The
  5% error rate is split across the providers (Bonferroni), so with three providers each gets a 98.3% interval.
  It also lists the questions that flipped.
- `budgets.py` measures p95 over successful searches that are not repeats, so cached answers cannot hide a slowdown.
  Against a baseline, latency fails only when the low end of a bootstrap interval for the p95 rise is above
  `latency_tolerance`, with the same 5% split across setups. Cost counts every try and is compared directly.

What happens when the two runs do not line up:

| Candidate | Result |
|---|---|
| a baseline setup or provider is missing | fails |
| under 95% of a setup's baseline questions are there | fails |
| up to 5% of a setup's questions are missing | passes, with a warning |
| a setup or provider the baseline does not have | passes, with a warning; only its repeats and budget-file limits are checked |

### OB-Code-WebSearch runs

`benchgate check` also accepts a `runs/<id>/` folder of
[OB-Code-WebSearch](https://github.com/openbenchmarks-labs/OB-Code-WebSearch) directly. **This adapter was tested only
on hand-written rows, never on a real run folder.**

Related work in that repository, both open and unmerged on 14 December 2026:

- [PR #66](https://github.com/openbenchmarks-labs/OB-Code-WebSearch/pull/66) implements a run comparison for issue #71.
- [PR #74](https://github.com/openbenchmarks-labs/OB-Code-WebSearch/pull/74) also addresses repeated queries: it leaves
  them out of that repository's latency report and replay.

## Measured results (synthetic data)

From `python -m eval.run_eval`: 150 questions, 3 providers and 4 setups per run, default budget. Fault rows show
the pairs detected: the right kind of failure on the setup or provider that was hit.

**v1** is the first release (commit `4d9a6b7`). **v2** is the current code. Files:
[results_v1.json](eval/results_v1.json), [results.json](eval/results.json).

| | Size | v1 (before) | v2 (now) |
|---|---|---|---|
| **Clean pairs wrongly failed** | any check | **92/500 (18.4%)** | **33/500 (6.6%)** |
| – on drift | | 63/500 | 26/500 |
| – on latency | | 34/500 | 7/500 |
| – on cost | | 0/500 | 0/500 |
| dataset | one question edited | 100/100 | 100/100 |
| repeats | 10% of one setup's searches | 100/100 | 100/100 |
| latency | one setup x1.5 | 96/100 | 83/100 |
| cost | one setup x1.3 | 100/100 | 100/100 |
| drift | 0.02 drop, one provider | 6/100 | 5/100 |
| drift | 0.05 drop, one provider | 23/100 | 16/100 |
| drift | 0.08 drop, one provider | 62/100 | 36/100 |
| drift | 0.10 drop, one provider | 73/100 | 59/100 |
| drift | 0.12 drop, one provider | 86/100 | 74/100 |
| drift | 0.15 drop, one provider | 92/100 | 88/100 |
| drift | 0.20 drop, one provider | 98/100 | 95/100 |
| drift | 0.30 drop, one provider | 100/100 | 100/100 |
| **Smallest drift caught in at least 80% of pairs** | | **0.12** | **0.15** |
| Seeds, clean pairs | | 0-499 | 1000000-1000499 |
| Seeds, fault cases (100 each) | | from 10000, 20000, ... 120000 | from 1010000, 1020000, ... 1120000 |

### Why v1 failed so many clean pairs, and what changed

Each single test was rarely wrong, but v1 ran seven noisy ones per pair. On the v1 seeds:

| v1 check | Tests per pair | Wrong per test | Wrong per pair |
|---|---|---|---|
| drift | 3 (one per provider) | 63/1500 (4.2%) | 63/500 (12.6%) |
| latency | 4 (one per setup) | 35/2000 (1.75%) | 34/500 (6.8%) |
| either | 7 | | 92/500 (18.4%) |

v2 splits the 5% error rate across providers for drift, and judges latency by the low end of an interval instead of the raw
p95. These settings were chosen on the v1 seeds only, where v2 fails 27 of 500 clean pairs (`python -m eval.run_eval --dev`).
The v2 column comes from new seeds that were not used for any choice.

**The fix costs recall.** To compare both versions on the same data, v1's code was also run on the v2 seeds:

| On the v2 seeds | v1 | v2 |
|---|---|---|
| Clean pairs wrongly failed | 108/500 (21.6%) | 33/500 (6.6%) |
| latency x1.5 | 98/100 | 83/100 |
| drift 0.05 | 27/100 | 16/100 |
| drift 0.08 | 48/100 | 36/100 |
| drift 0.10 | 73/100 | 59/100 |
| drift 0.12 | 84/100 | 74/100 |
| drift 0.15 | 93/100 | 88/100 |
| drift 0.20 | 97/100 | 95/100 |

Dataset, repeat and cost detection stayed at 100/100.

### Fewer questions: 30 instead of 150

`python -m eval.run_eval --questions 30`, saved in [results_30q_v1.json](eval/results_30q_v1.json) and
[results_30q.json](eval/results_30q.json).

| | Size | v1 (before) | v2 (now) |
|---|---|---|---|
| **Clean pairs wrongly failed** | any check | **244/500 (48.8%)** | **86/500 (17.2%)** |
| – on drift | | 66/500 | 39/500 |
| – on latency | | 177/500 | 15/500 |
| – on cost | | 40/500 | 38/500 |
| dataset | one question edited | 100/100 | 100/100 |
| repeats | 10% of one setup's searches | 100/100 | 100/100 |
| latency | one setup x1.5 | 84/100 | 40/100 |
| cost | one setup x1.3 | 100/100 | 100/100 |
| drift | 0.02 drop, one provider | 6/100 | 4/100 |
| drift | 0.05 drop, one provider | 9/100 | 2/100 |
| drift | 0.08 drop, one provider | 17/100 | 9/100 |
| drift | 0.10 drop, one provider | 23/100 | 13/100 |
| drift | 0.12 drop, one provider | 25/100 | 12/100 |
| drift | 0.15 drop, one provider | 34/100 | 31/100 |
| drift | 0.20 drop, one provider | 59/100 | 38/100 |
| drift | 0.30 drop, one provider | 86/100 | 70/100 |
| **Smallest drift caught in at least 80% of pairs** | | **0.30** | **none of those tested** |
| Seeds, clean pairs | | 0-499 | 1000000-1000499 |
| Seeds, fault cases (100 each) | | from 10000, 20000, ... 120000 | from 1010000, 1020000, ... 1120000 |

With 30 questions the gate is still not reliable: 86/500 (17.2%) of clean pairs fail, and no drift size tested is caught in
80% of pairs. Latency x1.5 is caught in only 40 of 100 pairs.

30 is the size of OB-Code-WebSearch's public question set only. Their private-set runs repeat three times and may
differ in size, so these results do not describe their published rankings.

### Speed

One `benchgate check` on the example pairs (600 + 600 records), 30 runs each, whole process:

| Pair | p50 | p95 |
|---|---|---|
| clean | 1,062 ms | 1,663 ms |
| faulty | 1,034 ms | 1,664 ms |

Intel Core i3-1115G4, 7.7 GB RAM, Windows 11, Python 3.11. The laptop was busy: CPU load was 15% to 85% around the runs,
with under 1 GB of RAM free. The 150-question eval (1,700 pairs) took 131 s on it.

## Known limits

- **Synthetic data only, not run on real Openbenchmarks runs.** The noise levels in
  [faults/generate.py](faults/generate.py) are assumptions, not fitted to real runs. Real recall and false-positive rates will differ.
- **About one clean pair in 15 still fails** with 150 questions (33 of 500), and about one in six with 30 (86 of 500).
  Treat a drift or latency failure as a reason to look or run again, not as proof.
- **Smaller faults are missed.** At 150 questions, 17 of 100 latency faults of x1.5 and 41 of 100 score drops of 0.10
  passed unnoticed.
- **Dataset and repeat recall is 100% by construction.** A sha256 comparison and an exact text match cannot miss the
  faults injected here, and the clean pairs contain no repeats. The cost fault is far
  larger than the cost noise at 150 questions; at 30, cost also fails some clean pairs.
- **Repeats match exact text.** A query that differs only in case or spacing counts as new. Repeats across runs, such
  as a query the baseline sent hours earlier, are not detected.
- **No real vendor run was used.** The OB-Code-WebSearch adapter was written from that repository's source at commit
  `6678153` and tested on hand-written rows only. A format change there can break it.
- **Those run folders hold no question file or settings**, so their digests are compared but not recomputed.
- **Coverage does not count repeats of a question.** If a question ran three times before and once now, it counts as covered.
- **Cold-cache setup not tested** on its own. `uv sync` took 7.4 s with every package already in uv's cache.
- **The GitHub Actions sample has never been run.**
- **Speed was measured on a busy laptop.** An idle machine may be faster.
- Latency is compared by p95 only, and cost is the modeled cost in the records, not an invoice.
