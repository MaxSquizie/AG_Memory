from dataclasses import replace

from ah.model import ActantRole

from .diagnostics import issue
from .probes import ask
from .groups import ranges,unit_members,Region


def validate_slots(decision, tokens, text, selector):
    reading = decision.reading
    source, start, end = decision.source
    probes = list(decision.probes)
    issues = []
    roles = []
    for i in range(len(tokens)):
        members=unit_members(reading,i)
        spans=ranges(tokens,members)
        if len(spans)>1:
            return replace(decision,regions=(Region("discontinuous",members,i,evidence=spans),),issues=(issue("SCOPE_NOT_COVERED",source,"discontinuous",spans,terminal=True,defer=True),))

    def choose(i, question, options, *, slot, grounds, left=None):
        token = tokens[i]
        span = (token.start if left is None else left, token.end)
        addr = source, *span
        if not selector:
            issues.append(issue("SLOT_UNDECIDED", addr, question, terminal=True, defer=True))
            return None
        probe, answer = ask(
            selector, source, span, text[start:end], question, options, slot=slot, grounds=grounds, offset=start
        )
        probes.append(probe)
        if answer in (None, "?", "0"):
            reason = {None: "PROBE_NO_ANSWER", "?": "AMBIGUOUS", "0": "NO_ALTERNATIVE"}[answer]
            issues.append(issue(reason, addr, probe, terminal=True))
            return None
        return options[int(answer) - 1]

    def confirm(i, category, expected, other):
        if issues:
            return
        word = tokens[i]
        answer = choose(
            i,
            f"Which {category} is expressed by «{word.surface}» [{word.start},{word.end})?",
            (expected, other),
            slot="completeness",
            grounds=("transitivity", "no_object"),
        )
        if answer == other:
            issues.append(
                issue("SCOPE_NOT_COVERED", (source, word.start, word.end), category, terminal=True, defer=True)
            )

    for i, form in enumerate(reading.morphology):
        if not form.correction or issues:
            continue
        token = tokens[i]
        if any(
            p.span == (token.start, token.end)
            and p.responses[-1].isdigit()
            and p.options[int(p.responses[-1]) - 1].startswith(form.correction + " → ")
            for p in probes
        ):
            continue
        choose(
            i,
            f"Which spelling fits «{token.surface}» [{token.start},{token.end})?",
            (form.correction,),
            slot="spelling",
            grounds=("pymorphy", "closed_csp"),
        )

    for arc in reading.arcs:
        if issues or arc.label not in {"obl", "advmod"} or arc.head not in reading.roots:
            continue
        indices = [
            arc.dependent,
            *(a.dependent for a in reading.arcs if a.head == arc.dependent and a.label in {"case", "nummod"}),
        ]
        indices.extend(unit_members(reading,arc.dependent))
        left = tokens[min(indices)].start
        phrase = text[left : tokens[arc.dependent].end]
        used = {r for dep, r in roles if any(a.head == arc.head and a.dependent == dep for a in reading.arcs)}
        allowed = (
            {
                ActantRole.LOCATION,
                ActantRole.TIME,
                ActantRole.DURATION,
                ActantRole.CAUSE,
                ActantRole.PURPOSE,
                ActantRole.AMOUNT,
                ActantRole.HOW_TO,
            }
            if arc.label == "advmod"
            else set(ActantRole)
        )
        options = tuple(
            r.value
            for r in ActantRole
            if r in allowed
            and r not in {ActantRole.SUBJECT, ActantRole.SURFACE_ARG, ActantRole.AUXILLIARY}
            and r.value not in used
            and not (r == ActantRole.OBJECT and any(a.head == arc.head and a.label == "obj" for a in reading.arcs))
        )
        if not options:
            issues.append(
                issue("NO_ALTERNATIVE", (source, left, tokens[arc.dependent].end), arc.label, terminal=True)
            )
            break
        role = choose(
            arc.dependent,
            f"Which role does «{phrase}» play for «{tokens[arc.head].surface}» "
            f"({arc.head_reading.lemma}) [{tokens[arc.head].start},{tokens[arc.head].end})? Reject invalid government or incompatible case with 0.",
            options,
            left=left,
            slot="role",
            grounds=(arc.rule, arc.label, f"predicate={tokens[arc.head].start}"),
        )
        if role:
            roles.append((arc.dependent, role))
    for root in reading.roots:
        form = reading.morphology[root]
        if form.transitivity == "tran" and not any(
            a.head == root and (a.label == "obj" or dict(roles).get(a.dependent) == ActantRole.OBJECT.value)
            for a in reading.arcs
        ):
            confirm(root, "argument structure", "Complete without an explicit object", "Missing required object")
    return replace(decision, probes=tuple(probes), issues=tuple(issues), roles=tuple(roles))
