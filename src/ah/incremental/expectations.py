from dataclasses import dataclass

from .compiler import Anchor, Attachment, member_in_group


@dataclass(frozen=True, slots=True)
class Expectation:
    token: int
    rule: str
    version: str
    closes_on: str
    direction: str = "RIGHT"
    blocks_frontier: bool = True


def object_of(choice, index):
    return isinstance(choice, Attachment) and choice.arc.head == index and choice.arc.label == "obj"


def pending(prefix, supports):
    for i, forms in enumerate(prefix.domains):
        heads = supports.get(("head", i), ())
        if heads == {Anchor.PENDING}:
            if any(f.pos == "PREP" for f in forms):
                yield Expectation(i, "preposition_government", "1", "case")
            elif any(f.pos == "PRCL" and f.lemma == "не" for f in forms):
                yield Expectation(i, "predicate_negation", "1", "neg")
            else:
                yield Expectation(i, "control", "1", "attachment")
        if forms and all(f.pos == "VERB" and f.transitivity == "tran" for f in forms):
            if not any(
                object_of(value, i)
                for j in range(len(prefix.domains))
                for value in supports.get(("head", j), ())
            ):
                yield Expectation(i, "transitivity", "2", "obj", blocks_frontier=False)


def open_expectations(prefix, engine):
    from dataclasses import fields
    from .compiler import compile_prefix
    from .separators import SolverMetrics

    metrics = engine.last_metrics = SolverMetrics()
    if not all(prefix.domains):
        return False, tuple(pending(prefix, {}))
    compiled = compile_prefix(prefix)

    def witness(candidate):
        if candidate in prefix.witnesses:
            return True
        arc = candidate.arc
        left, right = sorted((arc.head, arc.dependent))
        domains = dict(compiled.domains)
        for i in range(len(prefix.domains)):
            if i == arc.dependent:
                domains["head", i] = (candidate,)
            elif not left < i < right or arc.label != "nmod":
                domains["head", i] = (Anchor.PENDING,)
        marker = candidate.marker or (arc if arc.label in {"case", "nummod"} else None)
        from .analytic import Future

        if isinstance(arc.head_reading, Future):
            aux = arc.head_reading.auxiliary
            matching = tuple(
                c for c in compiled.domains["head", aux]
                if isinstance(c, Attachment) and c.arc.label == "aux"
                and c.arc.head == arc.head and c.arc.head_reading == arc.head_reading
            )
            if not matching:
                return False
            domains["head", aux] = matching
        if marker:
            domains["head", marker.dependent] = (Attachment(marker),)
            for i in range(marker.dependent + 1, marker.head):
                options = tuple(
                    c
                    for c in compiled.domains["head", i]
                    if isinstance(c, Attachment)
                    and c.arc.label == "amod"
                    and c.arc.head == marker.head
                    and c.arc.head_reading == marker.head_reading
                )
                if not options or i == arc.head:
                    return False
                domains["head", i] = options
        if arc.label == "nmod":
            end = marker.dependent if marker else arc.dependent
            for i in range(arc.head + 1, end):
                options = tuple(
                    c for c in domains["head", i]
                    if member_in_group(candidate, c, arc.dependent)
                )
                if not options:
                    return False
                domains["head", i] = options
        for i, form in ((arc.head, arc.head_reading), (arc.dependent, arc.dependent_reading)):
            if form not in domains["morph", i]:
                return False
            domains["morph", i] = (form,)
        involved = {
            c.arc.head
            for key, choices in domains.items() if key[0] == "head"
            for c in choices if isinstance(c, Attachment)
        }
        for i in range(len(prefix.domains)):
            if domains["head", i] == (Anchor.PENDING,):
                if i not in involved:
                    domains["morph", i] = domains["morph", i][:1]
                domains["depth", i] = (0,)
        result = engine.solve(domains, compiled.factors)
        for field in fields(metrics):
            a, b = getattr(metrics, field.name), getattr(result.metrics, field.name)
            setattr(
                metrics,
                field.name,
                max(a, b) if field.name == "induced_width" else a + b,
            )
        return result.exists

    supports = {}
    for i in range(len(prefix.domains)):
        choices = compiled.domains["head", i]
        values = {Anchor.PENDING}
        complex_choices = []
        for candidate in choices:
            if isinstance(candidate, Attachment) and (
                candidate.marker or candidate.arc.label in {"case", "nummod", "nmod"}
            ):
                complex_choices.append(candidate)
            else:
                values.add(candidate)
        if len(values) == 1:
            for candidate in complex_choices:
                if witness(candidate):
                    prefix.witnesses.add(candidate)
                    values.add(candidate)
                    break
        supports["head", i] = values
    engine.last_metrics = metrics
    return True, tuple(pending(prefix, supports))
