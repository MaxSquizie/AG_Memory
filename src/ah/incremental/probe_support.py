from dataclasses import dataclass
from enum import Enum

from .constraints import TableFactor
from .separators import solve


class Verdict(Enum):
    SUPPORTED = "supported"
    UNKNOWN = "unknown"
    CONTRADICTION = "contradiction"


@dataclass(frozen=True)
class Evidence:
    reading: str
    verdict: Verdict
    rule: str


@dataclass(frozen=True)
class Domain:
    candidates: tuple
    rejected: tuple
    proven: bool
    complete: bool

    @property
    def answer(self):
        return self.candidates[0] if self.proven else None


def project(candidates, supported, variable, *, complete, reasons=None):
    live = supported.get(variable, ())
    kept = tuple(key for key in candidates if key in live)
    rejected = tuple(
        (key, tuple((reasons or {}).get(key, ())))
        for key in candidates
        if key not in live
    )
    return Domain(kept, rejected, complete and len(kept) == 1, complete)


def reduce_domain(candidates, evidence, *, complete=False):
    candidates = tuple(candidates)
    if not complete or not candidates:
        return Domain(candidates, (), False, False)
    evidence = {k: tuple(evidence.get(k, ())) for k in candidates}
    rows = []
    for key in candidates:
        for item in evidence.get(key, ()) or (None,):
            status = (
                item.verdict
                if isinstance(item, Evidence)
                and item.reading
                and item.rule
                and isinstance(item.verdict, Verdict)
                else Verdict.UNKNOWN
            )
            if status != Verdict.CONTRADICTION:
                rows.append((key, status))
    domains = {"candidate": candidates, "status": (Verdict.SUPPORTED, Verdict.UNKNOWN)}
    result = solve(domains, (TableFactor(tuple(domains), rows),)).supports()
    return project(
        candidates,
        result,
        "candidate",
        complete=result.get("status") == {Verdict.SUPPORTED},
        reasons=evidence,
    )
