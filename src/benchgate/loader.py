"""Read a run folder from disk. Bad input raises ValueError that names the file and line."""

from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from .schema import Budget, Manifest, Record, Run

M = TypeVar("M", bound=BaseModel)


def parse(model: type[M], text: str, where: str) -> M:
    try:
        return model.model_validate_json(text)
    except ValidationError as exc:
        raise ValueError(f"{where}: {exc}") from None


def jsonl_lines(path: Path) -> list[tuple[str, str]]:
    """(file:line, text) of each non-empty line. Splits on \\n only: JSON text may hold other line separators."""
    lines = path.read_text(encoding="utf-8").split("\n")
    return [(f"{path}:{n}", line) for n, line in enumerate(lines, 1) if line.strip()]


def load_budget(path: Path | None) -> Budget:
    return parse(Budget, path.read_text(encoding="utf-8"), str(path)) if path else Budget()


def load_run(folder: Path) -> Run:
    if (folder / "run.json").is_file() and (folder / "answers.jsonl").is_file():
        from .adapters.ob_websearch import load_ob_run

        return load_ob_run(folder)
    manifest = folder / "manifest.json"
    run = Run(
        manifest=parse(Manifest, manifest.read_text(encoding="utf-8"), str(manifest)),
        records=[parse(Record, line, where) for where, line in jsonl_lines(folder / "records.jsonl")],
        dataset_file=folder / "dataset.jsonl",
        config_file=folder / "config.json",
    )
    if not run.records:
        raise ValueError(f"{folder}: records.jsonl has no records")
    return run
