from dataclasses import dataclass, replace
from itertools import combinations

from ah.formalizer.component_phrases import role_choices
from ah.formalizer.state import TokenEvidence
from ah.model import ActantRole
from ah.russian_grammar.predication import INSTRUMENTAL_COPULAS
from ah.russian_grammar.short_participles import _predicative_instrumentals

from .compiler import Attachment, Compiled
from .constraints import TableFactor
from .grammar import ROLES, adjunct_role
from .rule_frontier import RulePrefix, variant


@dataclass(frozen=True)
class Binding:
    head: int
    sense: str
    construction: str
    name: str
    maximum: int | None = None


def _arguments(rules, release, supports):
    outputs = {r["rule_id"]: r["output"] for r in release.entries("SyntaxRules")}
    assignments = {}
    for rid, bindings in rules.matches:
        positions = {name: index for name, index, _ in bindings}
        if any(
            not any(variant(f) == value for f in supports["morph", i])
            for _, i, value in bindings
        ):
            continue
        output = outputs[rid]
        nodes = {
            node["id"]: {positions.get(k) for k in node.get("anchors", ())}
            for node in output.get("nodes", ())
        }
        predicates = {
            node["id"]
            for node in output.get("nodes", ())
            if node.get("kind") == "PREDICATE"
        }
        for edge in output.get("edges", ()):
            if edge["kind"] != "ARGUMENT" or edge["from"] not in predicates:
                continue
            src, dst = nodes[edge["from"]], nodes[edge["to"]]
            if len(src) != 1 or len(dst) != 1:
                continue
            head, dep = next(iter(src)), next(iter(dst))
            if head is None or dep is None:
                continue
            assigned = assignments.setdefault((head, dep), [])
            assigned.append((rid, edge["role_id"], bindings))
    return assignments


def _bindings(choice, matches, release, supports):
    arc = choice.arc
    if any(f.source == "predicted" for f in (arc.head_reading, arc.dependent_reading)):
        return None
    gov, noun = variant(arc.head_reading), variant(arc.dependent_reading)
    if noun.pos not in {"NOUN", "NPRO"} or not noun.cases:
        return None
    group = None
    if choice.marker:
        if choice.marker.label != "case" or not choice.marker.dependent_reading.lemma:
            return None
        group = {"variants": (variant(choice.marker.dependent_reading),)}
    elif arc.rule == "pp":
        return None
    assignments = set()
    for rid, name, bindings in matches:
        if any(
            (i == arc.head and mv != gov) or (i == arc.dependent and mv != noun)
            for _, i, mv in bindings
        ):
            continue
        if any(
            i not in {arc.head, arc.dependent} and len(supports["morph", i]) != 1
            for _, i, _ in bindings
        ):
            return None
        assignments.add((rid, name))
    if not assignments:
        return None
    senses = {
        row["sense_id"]
        for row in release.entries("R-S")
        if (row["lemma"], row["POS"]) == (gov.lemma, gov.pos)
    }
    frames = [f for f in release.entries("R-V") if f["sense_id"] in senses]
    if not frames or any(
        f.get("aspect") and not arc.head_reading.aspect for f in frames
    ):
        return None
    frames = [
        f
        for f in frames
        if not f.get("aspect") or f["aspect"] == arc.head_reading.aspect
    ]
    if {f["sense_id"] for f in frames} != senses or {
        f.get("construction_id") for f in frames
    } != {r for r, _ in assignments}:
        return None
    token = TokenEvidence(noun.lemma or "", variants=(noun,))
    allowed = []
    for frame in frames:
        rid = frame["construction_id"]
        names = {name for rule, name in assignments if rule == rid}
        roles = [r for r in frame["roles"] if r["role_id"] in names]
        if len(roles) != len(names) or any(not r.get("allowed_cases") for r in roles):
            return None
        limits = {r["role_id"]: r.get("cardinality", {}).get("max") for r in roles}
        for name, _, _ in role_choices(token, roles, gov, "SUBJECT", group):
            if name is not None:
                allowed.append(
                    Binding(arc.head, frame["sense_id"], rid, name, limits[name])
                )
    return tuple(allowed)


def with_valency(compiled, prefix, supports):
    if not isinstance(prefix, RulePrefix) or not supports:
        return compiled
    forms = [supports["morph", i] for i in range(len(prefix.tokens))]
    if all(len(domain) == 1 for domain in forms):
        selected = tuple(next(iter(domain)) for domain in forms)
        from .analytic import Future

        if not all(
            (form.infinitive if isinstance(form, Future) else form) in domain
            for form, domain in zip(selected, prefix.domains, strict=True)
        ):
            return compiled
        rules = prefix.selected_rules(selected)
    else:
        rules = prefix.rules
    if rules.pending or not rules.matches:
        return compiled
    release = prefix.release
    arguments = _arguments(rules, release, supports)
    domains = dict(compiled.domains)
    factors = list(compiled.factors)
    keys = []
    for dep in sorted({dep for _, dep in arguments}):
        key = "role", dep
        head_key = "head", dep
        if key in domains or head_key not in supports:
            continue
        rows = []
        constrained = False
        for choice in compiled.domains[head_key]:
            if choice not in supports[head_key]:
                continue
            values = None
            if isinstance(choice, Attachment) and choice.arc.label == "obl":
                matches = arguments.get((choice.arc.head, dep), ())
                values = _bindings(choice, matches, release, supports)
            if values is None:
                rows.append((choice, None))
            else:
                constrained = True
                rows.extend((choice, value) for value in values)
        if constrained:
            keys.append(key)
            domains[key] = tuple(dict.fromkeys(value for _, value in rows))
            factors.append(TableFactor((head_key, key), rows))
    if not keys:
        return compiled
    for key in keys:
        bound = domains[key]
        targets = {(b.head, b.name) for b in bound if b and b.maximum == 1}
        for variable, choices in supports.items():
            if variable[0] != "head" or variable[1] == key[1]:
                continue
            owners = {
                c: (c.arc.head, ROLES[c.arc.label])
                for c in choices
                if isinstance(c, Attachment) and c.arc.label in ROLES
            }
            if targets.intersection(owners.values()):
                factors.append(
                    TableFactor(
                        (key, variable),
                        (
                            (b, c)
                            for b in bound
                            for c in choices
                            if not b
                            or b.maximum != 1
                            or owners.get(c) != (b.head, b.name)
                        ),
                    )
                )
    for a, b in combinations([k for k in domains if k[0] == "role"], 2):
        if a not in keys and b not in keys:
            continue
        if not {r.head for r in domains[a] if r} & {r.head for r in domains[b] if r}:
            continue
        factors.append(
            TableFactor(
                (a, b),
                (
                    (x, y)
                    for x in domains[a]
                    for y in domains[b]
                    if not x
                    or not y
                    or x.head != y.head
                    or (
                        (x.sense, x.construction) == (y.sense, y.construction)
                        and (x.name != y.name or x.maximum != 1 and y.maximum != 1)
                    )
                ),
            )
        )
    return replace(compiled, domains=domains, factors=tuple(factors))


def fixed_structure(prefix, reading):
    if (
        not isinstance(prefix, RulePrefix)
        or reading.pending
        or len(reading.morphology) != len(prefix.tokens)
    ):
        return None
    markers = {a.head: a for a in reading.arcs if a.label == "case"}
    domains = {("morph", i): (f,) for i, f in enumerate(reading.morphology)}
    for a in reading.arcs:
        if ("head", a.dependent) in domains:
            return None
        domains["head", a.dependent] = (Attachment(a, markers.get(a.dependent)),)
    structure = Compiled(domains, (), prefix.versions, ())
    joint = with_valency(structure, prefix, domains)
    return joint if joint is not structure else None


ADVERB_ROLES = frozenset(
    {
        ActantRole.LOCATION,
        ActantRole.TIME,
        ActantRole.DURATION,
        ActantRole.CAUSE,
        ActantRole.PURPOSE,
        ActantRole.AMOUNT,
        ActantRole.HOW_TO,
    }
)


def _options(reading, arc):
    if arc.rule == "state_dative":
        return ("EXPERIENCER",), True
    if arc.rule == "obl:calendar":
        return ("TIME",), True
    if arc.rule in {"comparison_standard", "comparison_degree"}:
        return ("DEGREE" if arc.rule == "comparison_degree" else "COMPARISON",), True
    local = [a for a in reading.arcs if a.head == arc.head]
    if arc.label == "advmod":
        options = tuple(r.value for r in ActantRole if r in ADVERB_ROLES)
        if arc.head_reading.lemma == "быть" and not any(
            a.label == "nsubj" for a in local
        ):
            options = ("STATE", *options)
        else:
            known = adjunct_role(arc.dependent_reading)
            if known and known.value in options:
                return (known.value,), True
        return (*options, "FREQUENCY", "DEGREE"), False
    passive = any(a.label == "nsubj:pass" for a in local)
    bare_instrumental = arc.dependent_reading.case == "ablt" and not any(
        a.head == arc.dependent and a.label == "case" for a in reading.arcs
    )
    if arc.head_reading.pos == "PRTS" and bare_instrumental:
        if arc.rule == "passive_agent":
            return ("SUBJECT",), True
        return tuple(
            r
            for r in ("SUBJECT", "TOOL", "MATERIAL", "CAUSE")
            if r != "SUBJECT" or arc.rule != "passive_oblique"
        ), False
    unavailable = {ActantRole.SUBJECT, ActantRole.SURFACE_ARG, ActantRole.AUXILLIARY}
    if passive and arc.head_reading.pos == "VERB" and bare_instrumental:
        unavailable.remove(ActantRole.SUBJECT)
    options = tuple(r.value for r in ActantRole if r not in unavailable)
    if arc.rule == "measure":
        options = (*options, "FREQUENCY", "DEGREE")
    if (
        arc.head_reading.lemma in (_predicative_instrumentals() | INSTRUMENTAL_COPULAS)
        and arc.dependent_reading.case == "ablt"
        and not any(a.head == arc.dependent and a.label == "case" for a in reading.arcs)
    ):
        options = ("STATE", *tuple(r for r in options if r != "STATE"))
    return options, False


def role_variables(prefix, reading, arguments, joint, content_heads=()):
    joint = joint or fixed_structure(prefix, reading) or Compiled({}, (), (), ())
    domains = dict(joint.domains)
    factors = list(joint.factors)
    closed = set()
    occupied = {}
    for a in reading.arcs:
        if a.label in ROLES:
            occupied[a.head, ROLES[a.label]] = (a.dependent, a.label)
    for root in content_heads:
        occupied[root, "OBJECT"] = (root, "content")
    blocked = {}
    for arc in arguments:
        dep = arc.dependent
        key = ("slot", dep)
        options, known = _options(reading, arc)
        if key in domains:
            options = tuple(r for r in domains[key] if r in options)
        domains[key] = options
        role = ("role", dep)
        for name in options:
            if (arc.head, name) in occupied and not any(
                b and b.name == name and b.maximum != 1 for b in domains.get(role, ())
            ):
                blocked[dep, name] = occupied[arc.head, name]
        if any((dep, name) in blocked for name in options):
            factors.append(
                TableFactor((key,), ((r,) for r in options if (dep, r) not in blocked))
            )
        if role in domains:
            bindings = domains[role]
            factors.append(
                TableFactor(
                    (role, key),
                    (
                        (b, r)
                        for b in bindings
                        for r in options
                        if b is None or b.name == r
                    ),
                )
            )
        if known:
            closed.add(dep)
    # A coordinated agent is one group. Two distinct obliques cannot both
    # occupy the single agent slot on the same predicate.
    for a, b in combinations(arguments, 2):
        if a.head != b.head:
            continue
        left, right = ("slot", a.dependent), ("slot", b.dependent)
        if "SUBJECT" in domains[left] and "SUBJECT" in domains[right]:
            factors.append(TableFactor(
                (left, right),
                ((x, y) for x in domains[left] for y in domains[right]
                 if (x, y) != ("SUBJECT", "SUBJECT")),
            ))
    return replace(joint, domains=domains, factors=tuple(factors)), closed, blocked
