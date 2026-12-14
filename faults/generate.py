"""Seeded synthetic run pairs, clean or with injected faults. All data is made up; no vendor was called.

    python -m faults.generate OUT     # writes OUT/clean_pair and OUT/faulty_pair (the committed examples)
"""

import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

# setup: (median latency in ms, cost per search in USD, skill). alpha has two setups, so they can share a cache.
SETUPS = {
    "alpha_fast": (450, 0.005, 0.3),
    "alpha_deep": (1400, 0.012, 0.9),
    "beta_core": (900, 0.008, 0.6),
    "gamma_core": (700, 0.004, 0.0),
}
QUESTIONS = 150
DIFFICULTY_SPREAD = 2.5  # logits: most questions are nearly always right or nearly always wrong, some are coin flips
LATENCY_SPREAD = 0.35  # log scale, call to call
DAY_SHIFT = 0.05  # log scale: each setup is a little faster or slower on the day of a run
COST_SPREAD = 0.1  # log scale, answer to answer
ERROR_RATE = 0.02  # a failed search: not ok, scored 0, not billed

REPEAT_SHARE = 0.10  # share of one setup's searches replaced by a query its provider already received
CACHE_SPEEDUP = 6  # issue 73 uses 900 ms cold and 150 ms cached
LATENCY_FACTOR = 1.5
COST_FACTOR = 1.3
FAULTS = ("dataset", "repeats", "drift", "latency", "cost")


def make_run(rng: np.random.Generator, difficulty: np.ndarray) -> list[dict]:
    records = []
    for setup, (median_ms, cost, skill) in SETUPS.items():
        n = len(difficulty)
        latency = median_ms * rng.lognormal(0, DAY_SHIFT) * rng.lognormal(0, LATENCY_SPREAD, n)
        ok = rng.random(n) >= ERROR_RATE
        passed = ok & (rng.random(n) < 1 / (1 + np.exp(-(skill - difficulty))))
        costs = cost * rng.lognormal(0, COST_SPREAD, n) * ok
        records += [{"provider": setup.split("_")[0], "setup": setup, "question": f"q{i:03d}",
                     "query": f"synthetic query q{i:03d} as {setup} words it", "latency_ms": round(float(latency[i]), 1),
                     "cost": round(float(costs[i]), 6), "score": float(passed[i]), "ok": bool(ok[i])}
                    for i in range(n)]
    return records


def inject(rng: np.random.Generator, records: list[dict], fault: str, drift: float) -> str:
    """Change the candidate's records in place and return what was hit: a setup, or a provider."""
    setup = str(rng.choice(list(SETUPS)))
    mine = [r for r in records if r["setup"] == setup]
    if fault == "latency":
        for r in mine:
            r["latency_ms"] = round(r["latency_ms"] * LATENCY_FACTOR, 1)
    elif fault == "cost":
        for r in mine:
            r["cost"] = round(r["cost"] * COST_FACTOR, 6)
    elif fault == "repeats":
        # A later search reuses the query of an earlier one to the same provider, and the vendor answers from cache.
        provider = setup.split("_")[0]
        same = [r for r in records if r["provider"] == provider]
        half = len(same) // 2
        late = rng.choice(np.arange(half, len(same)), round(REPEAT_SHARE * len(mine)), replace=False)
        for i in late:
            same[i]["query"] = same[i - half]["query"]
            same[i]["latency_ms"] = round(same[i]["latency_ms"] / CACHE_SPEEDUP, 1)
        return provider
    elif fault == "drift":
        # Turn passes into fails so that the provider's expected score drops by `drift`.
        provider = setup.split("_")[0]
        same = [r for r in records if r["provider"] == provider]
        rate = np.mean([r["score"] for r in same])
        for r in same:
            if rng.random() < drift / rate:
                r["score"] = 0.0
        return provider
    return setup


def write_run(folder: Path, run_id: str, started: datetime, dataset: bytes, recorded: bytes,
              records: list[dict]) -> None:
    """`recorded` is the dataset the manifest claims: a stale manifest names other bytes than the file holds."""
    folder.mkdir(parents=True, exist_ok=True)
    config = b'{"model": "synthetic", "results_per_search": 5}\n'
    (folder / "dataset.jsonl").write_bytes(dataset)
    (folder / "config.json").write_bytes(config)
    (folder / "records.jsonl").write_bytes("".join(json.dumps(r) + "\n" for r in records).encode())
    manifest = {"run_id": run_id, "dataset_sha256": hashlib.sha256(recorded).hexdigest(),
                "config_sha256": hashlib.sha256(config).hexdigest(),
                "started_at": started.isoformat(), "ended_at": (started + timedelta(hours=6)).isoformat()}
    (folder / "manifest.json").write_bytes((json.dumps(manifest, indent=1) + "\n").encode())


def make_pair(folder: Path, seed: int, faults: tuple[str, ...] = (), drift: float = 0.15,
              questions: int = QUESTIONS) -> dict[str, str]:
    """Write folder/baseline and folder/candidate. Returns {fault: the setup, provider or run it was put in}."""
    rng = np.random.default_rng(seed)
    difficulty = rng.normal(0, DIFFICULTY_SPREAD, questions)
    dataset = [{"id": f"q{i:03d}", "question": f"Synthetic question {i}"} for i in range(questions)]
    original = changed = "".join(json.dumps(q) + "\n" for q in dataset).encode()
    baseline, candidate = make_run(rng, difficulty), make_run(rng, difficulty)
    hit = {}
    for fault in faults:
        if fault == "dataset":
            dataset[int(rng.integers(questions))]["question"] += " (edited)"
            changed = "".join(json.dumps(q) + "\n" for q in dataset).encode()
            hit[fault] = "candidate"
        else:
            hit[fault] = inject(rng, candidate, fault, drift)
    stale = changed != original and rng.random() < 0.5  # half the edits leave the old digest in the manifest
    start = datetime(2026, 1, 1, tzinfo=UTC)
    write_run(folder / "baseline", f"synthetic-{seed}-baseline", start, original, original, baseline)
    write_run(folder / "candidate", f"synthetic-{seed}-candidate", start + timedelta(days=7), changed,
              original if stale else changed, candidate)
    return hit


if __name__ == "__main__":
    out = Path(sys.argv[1])
    make_pair(out / "clean_pair", seed=1)
    # Seed 2 is the first whose five faults are all caught; seed 1's drift and latency faults are within the noise.
    print("faults in faulty_pair:", make_pair(out / "faulty_pair", seed=2, faults=FAULTS))
