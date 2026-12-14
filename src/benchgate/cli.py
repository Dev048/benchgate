"""benchgate check BASELINE CANDIDATE [--budget budget.json] [--out DIR]

Exit code 0: every check passed. 1: at least one check failed. 2: the input could not be read.
"""

import argparse
import json
import sys
from pathlib import Path

from .loader import load_budget, load_run
from .report import run_checks, to_json, to_markdown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchgate", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    check = parser.add_subparsers(dest="command", required=True).add_parser(
        "check", help="compare a candidate run with a baseline run")
    check.add_argument("baseline", type=Path)
    check.add_argument("candidate", type=Path)
    check.add_argument("--budget", type=Path, help="JSON file with limits and tolerances")
    check.add_argument("--out", type=Path, help="also write report.md and report.json to this folder")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")  # queries can hold text a Windows console code page cannot
    try:
        budget = load_budget(args.budget)
        baseline, candidate = load_run(args.baseline), load_run(args.candidate)
    except (OSError, ValueError) as exc:
        print(f"benchgate: {exc}", file=sys.stderr)
        return 2
    report = to_json(baseline, candidate, run_checks(baseline, candidate, budget))
    markdown = to_markdown(report)
    print(markdown)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "report.md").write_text(markdown, encoding="utf-8")
        (args.out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    return 1 if report["verdict"] == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
