"""Read an OB-Code-WebSearch run folder (runs/<id>/) as a BenchGate run.

Format taken from harness/run.py and harness/answer.py at commit 6678153:
  run.json         set_sha256, and each arm's digest under `setups`
  answers.jsonl    one row per try; an answer asked again is a later row with the same setup, question and repeat
  judged/1.jsonl   `passed` (true, false or null) for each current answer

The folder holds neither the question file nor the settings, so both digests are compared but not recomputed.
"""

import hashlib
import json
from datetime import datetime
from pathlib import Path

from ..loader import jsonl_lines
from ..schema import Manifest, Record, Run, provider_of


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for _, line in jsonl_lines(path)]


def load_ob_run(folder: Path) -> Run:
    try:
        meta = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        arms = {arm: info["digest"] for arm, info in meta["setups"].items()}
        answers = sorted(_rows(folder / "answers.jsonl"), key=lambda r: datetime.fromisoformat(r["asked_at"]))
        if not answers:
            raise ValueError("answers.jsonl has no answers")
        passed = {(j["setup"], j["question"], j["repeat"]): j["passed"] for j in _rows(folder / "judged" / "1.jsonl")}

        # The answer that counts is the last one asked under the arm's current digest, as in latency.current_rows.
        current = {(r["setup"], r["question"], r["repeat"]): i
                   for i, r in enumerate(answers) if r["digest"] == arms.get(r["setup"])}
        records = []
        for i, r in enumerate(answers):
            key = (r["setup"], r["question"], r["repeat"])
            counts = current.get(key) == i
            searches = (r.get("calls") or {}).get("search") or [{"query": None, "ms": None, "ok": r["status"] == "ok"}]
            for n, call in enumerate(searches):
                last = n == len(searches) - 1
                records.append(Record(
                    provider=provider_of(r["setup"]), setup=r["setup"], question=r["question"],
                    query=call["query"] or None, latency_ms=call["ms"], ok=counts and call["ok"],
                    cost=r["cost_usd"] if last else 0,
                    score=passed.get(key) if last and counts else None))
        manifest = Manifest(
            run_id=meta["id"], dataset_sha256=meta["set_sha256"],
            config_sha256=hashlib.sha256(json.dumps(arms, sort_keys=True).encode()).hexdigest(),
            started_at=answers[0]["asked_at"], ended_at=max(r["ended"] for r in answers))
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(f"{folder} is not a readable OB-Code-WebSearch run: {type(exc).__name__}: {exc}") from exc
    return Run(manifest, records, dataset_file=None, config_file=None)
