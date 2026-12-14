"""The command line on generated pairs, the committed examples, and an OB-Code-WebSearch run folder."""

import json
from pathlib import Path

import pytest

from benchgate.cli import main
from benchgate.loader import load_run
from faults.generate import FAULTS, QUESTIONS, REPEAT_SHARE, make_pair

ROOT = Path(__file__).parent.parent
KINDS = {"dataset", "repeats", "drift", "latency", "cost"}


def check(pair: Path, out: Path, *extra: str) -> tuple[int, dict]:
    code = main(["check", str(pair / "baseline"), str(pair / "candidate"), "--out", str(out), *extra])
    return code, json.loads((out / "report.json").read_text(encoding="utf-8"))


def test_examples(tmp_path, capsys):
    budget = ("--budget", str(ROOT / "examples" / "budget.json"))
    code, report = check(ROOT / "examples" / "clean_pair", tmp_path, *budget)
    assert (code, report["verdict"]) == (0, "pass")
    capsys.readouterr()
    code, report = check(ROOT / "examples" / "faulty_pair", tmp_path, *budget)
    assert (code, report["verdict"]) == (1, "fail")
    text = capsys.readouterr().out
    assert all(f"- **{kind}**" in text for kind in KINDS)


def test_examples_match_the_generator(tmp_path):
    make_pair(tmp_path / "clean_pair", seed=1)
    make_pair(tmp_path / "faulty_pair", seed=2, faults=FAULTS)
    for file in (f for f in tmp_path.rglob("*") if f.is_file()):
        assert file.read_bytes() == (ROOT / "examples" / file.relative_to(tmp_path)).read_bytes(), file


@pytest.mark.parametrize("fault", FAULTS)
def test_one_injected_fault_is_found_where_it_was_put(tmp_path, fault):
    hit = make_pair(tmp_path, seed=7, faults=(fault,), drift=0.4)
    code, report = check(tmp_path, tmp_path / "out")
    assert code == 1
    found = {(f["kind"], f["subject"]) for c in report["checks"] for f in c["failures"]}
    assert (fault, hit[fault]) in found
    if fault == "repeats":
        repeats = next(c for c in report["checks"] if c["name"] == "repeats")
        assert len(repeats["flagged"]) == round(QUESTIONS * REPEAT_SHARE)


@pytest.mark.parametrize(("keep", "code"), [
    (lambda r: r["setup"] != "alpha_fast", 1),  # a whole setup is missing, its provider is not
    (lambda r: r["question"] < "q100", 1),  # a third of the questions are missing
    (lambda r: True, 0),
])
def test_incomplete_candidate(tmp_path, keep, code):
    make_pair(tmp_path, seed=1)
    records = tmp_path / "candidate" / "records.jsonl"
    rows = [json.loads(line) for line in records.read_text().splitlines()]
    records.write_text("".join(json.dumps(r) + "\n" for r in rows if keep(r)))
    got, report = check(tmp_path, tmp_path / "out")
    assert got == code
    assert {f["kind"] for c in report["checks"] for f in c["failures"]} == ({"coverage"} if code else set())


def test_unreadable_input_exits_2_and_names_the_line(tmp_path, capsys):
    make_pair(tmp_path, seed=7)
    records = tmp_path / "candidate" / "records.jsonl"
    records.write_text(records.read_text() + "{not json\n")
    assert main(["check", str(tmp_path / "baseline"), str(tmp_path / "candidate")]) == 2
    assert f"records.jsonl:{4 * QUESTIONS + 1}" in capsys.readouterr().err
    assert main(["check", str(tmp_path / "nowhere"), str(tmp_path / "candidate")]) == 2


def ob_row(asked: str, searches: list, status="ok", arm="firecrawl+search_only", digest="new") -> dict:
    return {"setup": arm, "digest": digest, "question": "q1", "repeat": 0, "status": status, "answer": "", "error": None,
            "cost_usd": 0.02, "facts": {}, "truth": "t", "asked_at": f"2026-12-10T{asked}:00+00:00",
            "ended": f"2026-12-10T{asked}:30+00:00",
            "calls": {"search": [{"ms": ms, "ok": True, "queries": 1, "query": q} for q, ms in searches],
                      "fetch": [], "turn_ms": [2000]}}


def test_ob_websearch_adapter(tmp_path, capsys):
    """Rows hand-written to the shape harness/run.py writes; no real run folder was available."""
    (tmp_path / "judged").mkdir()
    arms = ["firecrawl+search_only", "keenable_pro", "no_search"]
    (tmp_path / "run.json").write_text(json.dumps(
        {"id": "val-1", "set_sha256": "a" * 64, "setups": {a: {"digest": "new"} for a in arms}}))
    rows = [
        ob_row("10:05", [("sap odata", 120), ("ukg people", 800)]),  # the retry is written first, asked second
        ob_row("10:00", [("sap odata", 900)], status="infra_error"),
        ob_row("10:10", [("sap odata", 400)], arm="keenable_pro"),
        {k: v for k, v in ob_row("10:20", [], arm="no_search").items() if k != "calls"},
    ]
    (tmp_path / "answers.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (tmp_path / "judged" / "1.jsonl").write_text("".join(
        json.dumps({"setup": a, "question": "q1", "repeat": 0, "passed": p}) + "\n"
        for a, p in zip(arms, (True, False, None), strict=True)))

    run = load_run(tmp_path)
    assert [(r.provider, r.query, r.latency_ms, r.ok, r.score, r.cost) for r in run.records] == [
        ("firecrawl", "sap odata", 900, False, None, 0.02),
        ("firecrawl", "sap odata", 120, True, None, 0),
        ("firecrawl", "ukg people", 800, True, 1, 0.02),
        ("keenable", "sap odata", 400, True, 0, 0.02),
        ("no", None, None, True, None, 0.02),
    ]
    assert main(["check", str(tmp_path), str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "firecrawl: 1 of 3 searches repeat" in out and "digest not recomputed" in out

    (tmp_path / "judged" / "1.jsonl").unlink()
    assert main(["check", str(tmp_path), str(tmp_path)]) == 2
