"""The run format BenchGate reads, the budget file, and the result each check returns.

A run folder holds:
  manifest.json   one Manifest
  dataset.jsonl   the questions asked; manifest.dataset_sha256 is the sha256 of its bytes
  config.json     the harness settings; manifest.config_sha256 is the sha256 of its bytes
  records.jsonl   one Record per line, in the order the searches were sent
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
NonNegative = Annotated[float, Field(ge=0)]


def provider_of(setup: str) -> str:
    """The API a setup's searches go to: its name before the first underscore (or the `+mode` suffix)."""
    return re.split(r"[_+]", setup)[0]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Manifest(Strict):
    run_id: str
    dataset_sha256: Sha256
    config_sha256: Sha256
    started_at: AwareDatetime
    ended_at: AwareDatetime


class Record(Strict):
    """One search call. An answer that made several searches is several records: its score goes on exactly one of
    them and is null on the others. An answer that made no search is one record with a null query and latency."""

    provider: str
    setup: str
    question: str
    query: str | None
    latency_ms: NonNegative | None
    cost: NonNegative  # modeled US dollars
    score: Annotated[float, Field(ge=0, le=1)] | None  # null: not scored
    ok: bool  # false: a failed or superseded try; it was sent and can be billed, but its latency is not counted

    @model_validator(mode="after")
    def provider_matches_setup(self) -> Self:
        if self.provider != provider_of(self.setup):
            raise ValueError(f"provider {self.provider!r} does not match setup {self.setup!r}")
        return self


@dataclass
class Run:
    manifest: Manifest
    records: list[Record]
    # None: the source format keeps no such file, so the digest can be compared but not recomputed.
    dataset_file: Path | None
    config_file: Path | None


class Limit(Strict):
    p95_latency_ms: NonNegative | None = None
    cost_usd: NonNegative | None = None


class Budget(Strict):
    """The --budget file. A setup without an absolute limit is held to the baseline plus the tolerance. Latency fails
    only when the low end of the interval for its rise is over the tolerance."""

    setups: dict[str, Limit] = {}
    latency_tolerance: NonNegative = 0.10
    cost_tolerance: NonNegative = 0.10
    min_drift: NonNegative = 0.05
    max_repeats: Annotated[int, Field(ge=0)] = 0  # per provider
    min_coverage: Annotated[float, Field(ge=0, le=1)] = 0.95  # share of the baseline's questions, per setup


class Failure(Strict):
    kind: Literal["dataset", "config", "coverage", "repeats", "drift", "latency", "cost"]
    subject: str  # the provider, setup or file that failed
    message: str


class CheckResult(Strict):
    name: str
    failures: list[Failure] = []
    warnings: list[str] = []
    rows: list[dict] = []  # the numbers behind the verdict, one table row each
    flagged: list[dict] = []  # repeated searches, or questions whose result flipped
