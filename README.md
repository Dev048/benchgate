# BenchGate

A small command-line gate for benchmark runs. It compares a candidate run with a baseline run before you publish,
and fails when:

1. the **dataset or config digest** differs, or a file does not match its own manifest;
2. a **search was timed although its provider had already received the same query** in that run, so the answer may
   have come from a cache;
3. a provider's **score moved by more than noise**;
4. a setup's **p95 latency or modeled cost** is over its limit.

BenchGate builds on the idea in [issue #71](https://github.com/openbenchmarks-labs/OB-Code-WebSearch/issues/71) of
OB-Code-WebSearch, which proposes a pre-publish release gate. See [related work](#ob-code-websearch-runs).

It makes no network calls and calls no model. Every number on this page comes from **synthetic data**.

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
- dataset (digests): candidate dataset.jsonl has sha256 40c006667e30, its manifest says e076ed8d5320
- dataset (digests): dataset changed: baseline e076ed8d5320, candidate 40c006667e30
- repeats (repeats): beta: 15 of 150 searches repeat a query this provider already received (allowed: 0)
- drift (drift): beta: score moved -0.127 (95% interval -0.227 to -0.027, 150 questions)
- cost (budgets): alpha_deep: cost 2.302 USD is over the limit 1.977 (baseline + 10%)
- latency (budgets): beta_core: latency 2,182 ms p95 is over the limit 2,156 (baseline + 25%)
```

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

The budget file is optional, and so is every field in it. The values shown for the last four are the defaults:

```json
{
 "setups": {"alpha_fast": {"p95_latency_ms": 1100, "cost_usd": 0.85}},
 "latency_tolerance": 0.25,
 "cost_tolerance": 0.10,
 "min_drift": 0.05,
 "max_repeats": 0
}
```

A setup with no absolute limit is held to the baseline plus the tolerance.

### GitHub Actions

Sample only; it has not been run. Replace the repository URL and the run folders with yours.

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
          uvx --from git+https://github.com/OWNER/benchgate benchgate check
          runs/published runs/candidate --budget budget.json >> "$GITHUB_STEP_SUMMARY"
```

## How it works

```
run folder --> loader.py (or adapters/ob_websearch.py) --> Run --> checks/*.py --> report.py --> cli.py
```

- `digests.py` recomputes both sha256 values, compares them with the manifest, then compares the two runs.
- `repeats.py` flags exact repeats per provider (the setup name before the first underscore). It reports the median
  latency with and without them, for the provider and for each of its setups. The per-setup rows matter: in the
  example of [issue 73](https://github.com/openbenchmarks-labs/OB-Code-WebSearch/issues/73) the second setup reads
  525 ms instead of 900 ms, while the provider's own median stays at 900 ms with or without repeats.
- `drift.py` takes each question's score difference per provider and resamples the questions 10,000 times with a fixed
  seed. It fails when the 95% interval excludes zero and the change is at least `min_drift`, **in either direction**.
  It also lists the questions that flipped.
- `budgets.py` measures p95 over successful searches that are not repeats, so cached answers cannot hide a slowdown.
  Cost counts every try.

Anything the gate cannot compare, such as a provider missing from the candidate, fails instead of passing silently.

### OB-Code-WebSearch runs

`benchgate check` also accepts a `runs/<id>/` folder of
[OB-Code-WebSearch](https://github.com/openbenchmarks-labs/OB-Code-WebSearch) directly. **This adapter was tested only
on hand-written rows, never on a real run folder.**

Related work in that repository, both open and unmerged on 14 December 2026:

- [PR #66](https://github.com/openbenchmarks-labs/OB-Code-WebSearch/pull/66) implements a run comparison for issue #71.
- [PR #74](https://github.com/openbenchmarks-labs/OB-Code-WebSearch/pull/74) also addresses repeated queries: it leaves
  them out of that repository's latency report and replay.

## Measured results (synthetic data)

From `python -m eval.run_eval`, saved in [eval/results.json](eval/results.json): 150 questions, 3 providers and
4 setups per run, default budget. "Detected" means the right kind of failure on the setup or provider that was hit.

| Injected fault | Size | Detected | Recall |
|---|---|---|---|
| dataset | one question edited | 100/100 | 100% |
| repeats | 10% of one setup's searches | 100/100 | 100% |
| latency | one setup x1.5 | 96/100 | 96% |
| cost | one setup x1.3 | 100/100 | 100% |
| drift | 0.02 drop, one provider | 6/100 | 6% |
| drift | 0.05 drop, one provider | 23/100 | 23% |
| drift | 0.08 drop, one provider | 62/100 | 62% |
| drift | 0.10 drop, one provider | 73/100 | 73% |
| drift | 0.12 drop, one provider | 86/100 | 86% |
| drift | 0.15 drop, one provider | 92/100 | 92% |
| drift | 0.20 drop, one provider | 98/100 | 98% |
| drift | 0.30 drop, one provider | 100/100 | 100% |

- **False positives: 92 of 500 clean pairs (18.4%) failed.** Drift failed in 63 and latency in 34 (some pairs failed
  both). The gate tests three providers for drift and four setups for latency, and each test can fail by chance.
- **Smallest score drift caught in at least 80% of pairs: 0.12.** The smallest caught at all was 0.02, in 6 of 100
  pairs. That is too rare to rely on, and some of those hits may be chance.

### Fewer questions: 30 against 150

`python -m eval.run_eval --questions 30` runs the same eval on smaller runs and writes
[eval/results_30q.json](eval/results_30q.json).

| | 150 questions | 30 questions |
|---|---|---|
| Clean pairs that failed (any check) | 92/500 (18.4%) | 244/500 (48.8%) |
| Clean pairs failing drift | 63/500 | 66/500 |
| Clean pairs failing latency | 34/500 | 177/500 |
| Clean pairs failing cost | 0/500 | 40/500 |
| Recall, 0.02 drift | 6% | 6% |
| Recall, 0.05 drift | 23% | 9% |
| Recall, 0.08 drift | 62% | 17% |
| Recall, 0.10 drift | 73% | 23% |
| Recall, 0.12 drift | 86% | 25% |
| Recall, 0.15 drift | 92% | 34% |
| Recall, 0.20 drift | 98% | 59% |
| Recall, 0.30 drift | 100% | 86% |
| Smallest drift caught in at least 80% of pairs | 0.12 | 0.30 |

With 30 questions the default settings are too noisy to use as a gate: about half of the clean pairs fail, mostly on
p95 latency, and most score drops up to 0.15 are missed.

30 is the size of OB-Code-WebSearch's public question set only. Their private-set runs repeat three times and may
differ in size, so these results do not describe their published rankings.

### Runtime

The eval's 1,700 pairs at 150 questions took 64 s in a Linux container and 148 s on the Windows machine it was built
on. Both wrote the same `results.json`. A fresh clone's `make demo` took 76 s in the container, dependency install
included.

## Known limits

- **Synthetic data only.** The noise levels in [faults/generate.py](faults/generate.py) are assumptions, not fitted to
  real runs. Real recall and false-positive rates will differ.
- **Almost one clean pair in five fails** at the default settings with 150 questions, and almost half with 30.
  Treat a drift or latency failure as a reason to look or run again, not as proof.
- **Dataset and repeat recall is 100% by construction.** A sha256 comparison and an exact text match cannot miss the
  faults injected here, and the clean pairs contain no repeats. The cost fault is far
  larger than the cost noise at 150 questions; at 30, cost also fails some clean pairs.
- **Repeats match exact text.** A query that differs only in case or spacing counts as new. Repeats across runs, such
  as a query the baseline sent hours earlier, are not detected.
- **No real vendor run was used.** The OB-Code-WebSearch adapter was written from that repository's source at commit
  `6678153` and tested on hand-written rows only. A format change there can break it.
- **Those run folders hold no question file or settings**, so their digests are compared but not recomputed.
- Latency is compared by p95 only, and cost is the modeled cost in the records, not an invoice.
