.PHONY: setup test lint check-clean check-faulty eval examples demo

setup:
	uv sync --locked

test: setup
	uv run pytest

lint: setup
	uv run ruff check .

check-clean: setup
	uv run benchgate check examples/clean_pair/baseline examples/clean_pair/candidate --budget examples/budget.json

# The faulty pair must be rejected with exit code 1; any other code is an error here.
check-faulty: setup
	uv run benchgate check examples/faulty_pair/baseline examples/faulty_pair/candidate --budget examples/budget.json; test $$? -eq 1

eval: setup
	uv run python -m eval.run_eval

examples: setup
	uv run python -m faults.generate examples

demo: test check-clean check-faulty eval
