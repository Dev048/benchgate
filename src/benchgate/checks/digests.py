"""Did both runs use the same dataset and config, and do the files match what each manifest says?"""

import hashlib

from ..schema import CheckResult, Failure, Run


def check_digests(baseline: Run, candidate: Run) -> CheckResult:
    result = CheckResult(name="digests")
    for kind in ("dataset", "config"):
        digests = []
        for label, run in (("baseline", baseline), ("candidate", candidate)):
            recorded = getattr(run.manifest, f"{kind}_sha256")
            file = getattr(run, f"{kind}_file")
            actual = recorded
            if file is None:
                result.warnings.append(f"{label} {kind}: this run format keeps no file, digest not recomputed")
            elif not file.is_file():
                result.failures.append(Failure(kind=kind, subject=label, message=f"{label} {file.name} is missing"))
            else:
                actual = hashlib.sha256(file.read_bytes()).hexdigest()
                if actual != recorded:
                    result.failures.append(Failure(kind=kind, subject=label, message=(
                        f"{label} {file.name} has sha256 {actual[:12]}, its manifest says {recorded[:12]}")))
            digests.append(actual)
            result.rows.append({"run": label, "file": kind, "manifest": recorded[:12], "actual": actual[:12]})
        if digests[0] != digests[1]:
            result.failures.append(Failure(kind=kind, subject="candidate", message=(
                f"{kind} changed: baseline {digests[0][:12]}, candidate {digests[1][:12]}")))
    return result
