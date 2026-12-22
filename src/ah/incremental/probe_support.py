from dataclasses import dataclass
from enum import Enum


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


def reduce_domain(candidates, evidence, *, complete=False):
    kept, rejected = [], []
    certain = complete
    for key in candidates:
        rows = tuple(evidence.get(key, ()))
        if (
            complete
            and rows
            and all(
                r.verdict is Verdict.CONTRADICTION and r.rule and r.reading
                for r in rows
            )
        ):
            rejected.append((key, rows))
            continue
        kept.append(key)
        if not rows or not all(
            r.verdict in {Verdict.SUPPORTED, Verdict.CONTRADICTION}
            and r.rule
            and r.reading
            for r in rows
        ):
            certain = False
    return Domain(tuple(kept), tuple(rejected), certain and len(kept) == 1, complete)


def role_check(role, form, marker):
    from ah.formalizer.pipeline import MorphProvider

    cases = role.get("allowed_cases", ())
    preps = role.get("allowed_preps", ())
    unknown = False
    if cases:
        case = MorphProvider._CASE_MAP.get(form.case)
        if case is None:
            unknown = True
        elif (
            case not in cases
            and form.case not in cases
            and not (case == "abl" and "ins" in cases)
        ):
            return Verdict.CONTRADICTION, "allowed_cases"
    if preps:
        if marker is None:
            return Verdict.CONTRADICTION, "allowed_preps"
        if not marker.lemma:
            unknown = True
        elif marker.lemma not in preps:
            return Verdict.CONTRADICTION, "allowed_preps"
    return (Verdict.UNKNOWN if unknown else Verdict.SUPPORTED), "argument"


def role_domain(prefix, reading, arc, options):
    from .rule_frontier import RulePrefix

    fallback = Domain(tuple(options), (), False, False)
    if (
        not isinstance(prefix, RulePrefix)
        or reading.pending
        or len(reading.morphology) != len(prefix.tokens)
    ):
        return fallback
    rules = prefix.selected_rules(reading.morphology)
    if (
        rules.pending
        or not rules.matches
        or not all(
            form in domain
            for form, domain in zip(reading.morphology, prefix.domains, strict=True)
        )
    ):
        return fallback
    release = prefix.release
    heads = {
        row["sense_id"]
        for row in release.entries("R-S")
        if (row["lemma"], row["POS"]) == (arc.head_reading.lemma, arc.head_reading.pos)
    }
    outputs = {row["rule_id"]: row["output"] for row in release.entries("SyntaxRules")}
    markers = [
        a.dependent_reading
        for a in reading.arcs
        if a.head == arc.dependent and a.label == "case"
    ]
    if len(markers) > 1 or (arc.rule == "pp" and not markers):
        return fallback
    marker = markers[0] if markers else None
    assignments = []
    for rid, bindings in rules.matches:
        positions = {name: i for name, i, _ in bindings}
        output = outputs[rid]
        nodes = {
            node["id"]: {positions.get(name) for name in node.get("anchors", ())}
            for node in output.get("nodes", ())
        }
        if not any(
            positions.get(k) == arc.head
            for node in output.get("nodes", ())
            if node.get("kind") == "PREDICATE"
            for k in node.get("anchors", ())
        ):
            continue
        if arc.dependent not in positions.values():
            continue
        covered = False
        for edge in output.get("edges", ()):
            if (
                edge["kind"] == "ARGUMENT"
                and nodes.get(edge["from"]) == {arc.head}
                and nodes.get(edge["to"]) == {arc.dependent}
            ):
                covered = True
                assignments.append((rid, edge["role_id"]))
        if not covered:
            return fallback
    if not assignments:
        return fallback
    covered_ids = {rid for rid, _ in assignments}
    for frame in release.entries("R-V"):
        if frame["sense_id"] not in heads:
            continue
        aspect = frame.get("aspect")
        if aspect and not arc.head_reading.aspect:
            return fallback
        if aspect and aspect != arc.head_reading.aspect:
            continue
        if frame.get("construction_id") not in covered_ids:
            return fallback
    if heads - {
        f["sense_id"]
        for f in release.entries("R-V")
        if f.get("construction_id") in covered_ids
    }:
        return fallback
    evidence = {name: [] for name in options}
    for rid, name in assignments:
        frames = [
            f
            for f in release.entries("R-V")
            if f.get("construction_id") == rid
            and f["sense_id"] in heads
            and (not f.get("aspect") or f["aspect"] == arc.head_reading.aspect)
        ]
        if not frames or name not in options:
            return fallback
        for frame in frames:
            role = next((r for r in frame["roles"] if r["role_id"] == name), None)
            if role is None:
                return fallback
            verdict, rule = role_check(role, arc.dependent_reading, marker)
            identity = rid + "/" + frame["sense_id"]
            for candidate in options:
                evidence[candidate].append(
                    Evidence(identity, verdict, rule)
                    if candidate == name
                    else Evidence(identity, Verdict.CONTRADICTION, "argument_role")
                )
    return reduce_domain(options, evidence, complete=True)
