import hashlib
import math
import struct

_NULL = 0
_BOOL = 1
_INT = 2
_FLOAT = 3
_STR = 4
_SEQ = 5
_MAP = 6


def _encode(value, out):
    if value is None:
        out.append(bytes((_NULL,)) + b"\0\0\0\0")
    elif isinstance(value, bool):
        out.append(bytes((_BOOL,)) + b"\0\0\0\1" + bytes((1 if value else 0,)))
    elif isinstance(value, int):
        out.append(bytes((_INT,)) + (8).to_bytes(4, "big") + struct.pack(">q", value))
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("NON_FINITE_FIELD")
        out.append(bytes((_FLOAT,)) + (8).to_bytes(4, "big") + struct.pack(">d", value))
    elif isinstance(value, str):
        blob = value.encode("utf-8")
        out.append(bytes((_STR,)) + len(blob).to_bytes(4, "big") + blob)
    elif isinstance(value, (list, tuple)):
        out.append(bytes((_SEQ,)) + len(value).to_bytes(4, "big"))
        for item in value:
            _encode(item, out)
    elif isinstance(value, dict):
        out.append(bytes((_MAP,)) + len(value).to_bytes(4, "big"))
        for key in sorted(value, key=canonical):
            _encode(key, out)
            _encode(value[key], out)
    else:
        raise TypeError("ADDRESSING_TYPE:" + type(value).__name__)


def canonical(*fields):
    out = []
    for field in fields:
        _encode(field, out)
    return b"".join(out)


def canonical_hash(*fields):
    return hashlib.sha256(canonical(*fields)).hexdigest()


def observation_id(source_id, start, end):
    if (
        not isinstance(source_id, str)
        or not source_id
        or type(start) is not int
        or type(end) is not int
        or not 0 <= start < end
    ):
        raise ValueError("INPUT_REJECTED: invalid source range")
    return "observation:" + canonical_hash(source_id, start, end)


def resolve_observation(source_id, start, end, *, binding=None, supplied=None):
    from .canonical_ledger import digest

    current = observation_id(source_id, start, end)
    legacy = "observation:" + digest([source_id, [start, end]])
    if supplied is not None and supplied not in (current, legacy):
        raise ValueError("OBSERVATION_ID_MISMATCH")
    if binding is not None:
        known = [key for key in (current, legacy) if binding.versions(key)]
        if len(known) > 1:
            raise ValueError("OBSERVATION_ADDRESS_CONFLICT")
        if known:
            return known[0]
    return supplied if supplied and binding is None else current


def mention_entity_id(state, mention):
    from .canonical_ledger import digest

    key = [state.source_uid, mention]
    revision = state.observation.get("source_revision", 1)
    if revision > 1:
        key.append(revision)
    return "M:" + digest(key)


def source_tag(observation_id, interpretation_version):
    if not isinstance(observation_id, str) or not observation_id.strip():
        raise ValueError("INVALID_OBSERVATION_ID")
    if type(interpretation_version) is not int or interpretation_version < 1:
        raise ValueError("INVALID_INTERPRETATION_VERSION")
    return observation_id, interpretation_version


def candidate_id(tag, kind, source_spans, producer_rule_id, payload):
    if not kind or not producer_rule_id:
        raise ValueError("INVALID_CANDIDATE_ADDRESS")
    if not isinstance(source_spans, (tuple, list)):
        raise ValueError("UNORDERED_SPANS")
    for start, end in source_spans:
        if type(start) is not int or type(end) is not int or not 0 <= start <= end:
            raise ValueError("INVALID_SOURCE_SPAN")
    return "candidate:" + canonical_hash(
        source_tag(*tag), kind, source_spans, producer_rule_id, payload
    )


def decision_id(tag, slot, candidates):
    if not slot or isinstance(candidates, (str, bytes)):
        raise ValueError("INVALID_DECISION_ADDRESS")
    ids = tuple(candidates)
    if any(not isinstance(key, str) or not key for key in ids):
        raise ValueError("INVALID_CANDIDATE_REFERENCE")
    return "decision:" + canonical_hash(source_tag(*tag), slot, sorted(set(ids)))
