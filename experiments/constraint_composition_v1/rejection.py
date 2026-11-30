from dataclasses import dataclass
from enum import Enum


class Level(Enum):
    L0 = 'L0'
    L1 = 'L1'
    L2 = 'L2'
    L3 = 'L3'
    L4 = 'L4'


class Reason(Enum):
    MORPH_FEATURE_CONFLICT = Level.L0
    SYNTACTIC_CONFLICT = Level.L1
    SEMANTIC_CONFLICT = Level.L2
    REFERENCE_CONFLICT = Level.L3
    ADMISSION_BLOCKED = Level.L4


@dataclass(frozen=True)
class Receipt:
    level: Level
    reason: Reason
    hypothesis_id: str
    evidence_id: str
    context_version: str
    action: str


def reject(level, reason_code, hypothesis_id, evidence_id, context_version):
    if not isinstance(level, Level) or not isinstance(reason_code, Reason) or reason_code.value != level:
        raise ValueError('reason not authorized for level')
    if not all(isinstance(x, str) and x.strip() for x in (hypothesis_id, evidence_id, context_version)):
        raise ValueError('unaddressed rejection')
    return Receipt(level, reason_code, hypothesis_id, evidence_id, context_version, 'DENY_ADMISSION' if level == Level.L4 else 'REJECT_HYPOTHESIS')
