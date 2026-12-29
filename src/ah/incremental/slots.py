from dataclasses import replace

from .diagnostics import issue
from .grammar import ROLES, required_object, can_be_impersonal
from .groups import Region, ranges, unit_members
from .probe_support import project
from .probe_templates import Axis, Focus
from .probes import ask, restrict
from .valency import role_variables


def validate_slots(
    decision, tokens, text, selector, *, prefix=None, joint=None, engine=None
):
    exclusions = list(decision.exclusions)
    reading = decision.reading
    source, start, end = decision.source
    probes = list(decision.probes)
    issues = []
    roles = []
    for i in range(len(tokens)):
        members = unit_members(reading, i)
        spans = ranges(tokens, members)
        if len(spans) > 1:
            return replace(
                decision,
                regions=(Region("discontinuous", members, i, evidence=spans),),
                issues=(
                    issue(
                        "SCOPE_NOT_COVERED",
                        source,
                        "discontinuous",
                        spans,
                        terminal=True,
                        defer=True,
                    ),
                ),
            )

    if decision.recovery:
        # Validate contiguity above in expanded coordinates. Point probes
        # only at evidence in the original source window.
        tokens = tuple(
            replace(t, start=a, end=b)
            for t, (_, a, b) in zip(tokens, decision.recovery.fragments, strict=True)
        )

    def choose(i, question, options, *, slot, grounds, left=None, right=None):
        token = tokens[i]
        span = (
            token.start if left is None else left,
            token.end if right is None else right,
        )
        addr = source, *span
        if issues:
            return
        if not selector:
            issues.append(
                issue("SLOT_UNDECIDED", addr, question, terminal=True, defer=True)
            )
            return None
        probe, answer = ask(
            selector,
            source,
            span,
            text[start:end],
            question,
            options,
            slot=slot,
            grounds=grounds,
            offset=start,
        )
        probes.append(probe)
        if answer in (None, "?", "0"):
            reason = {None: "PROBE_NO_ANSWER", "?": "AMBIGUOUS", "0": "NO_ALTERNATIVE"}[
                answer
            ]
            issues.append(issue(reason, addr, probe, terminal=True))
            return None
        return options[int(answer) - 1]

    for i, form in enumerate(reading.morphology):
        if not form.correction or issues:
            continue
        token = tokens[i]
        if any(
            p.span == (token.start, token.end)
            and p.responses
            and p.responses[-1].isdigit()
            and int(p.responses[-1]) > 0
            and p.options[int(p.responses[-1]) - 1].startswith(form.correction + " → ")
            for p in probes
        ):
            continue
        choose(
            i,
            Axis.SPELLING,
            (form.correction,),
            slot="spelling",
            grounds=("pymorphy", "closed_csp"),
        )

    from .frontier import grammar_choice
    from .voice import resolve_voice

    if not issues:
        voice_tokens=tokens
        if decision.recovery:
            voice_tokens=tuple(
                replace(t,start=start,end=end) if j in decision.recovery.inherited else t
                for j,t in enumerate(tokens)
            )
        resolved = resolve_voice(
            reading, grammar_choice(selector, decision.source, voice_tokens, text, probes, issues)
        )
        if resolved is None:
            return replace(decision, probes=tuple(probes), issues=tuple(issues))
        if resolved is not reading:
            # Rebuild role constraints with the patient position occupied.
            joint = None
            reading = resolved
            decision = replace(decision, reading=reading)
    regions = []
    for root in reading.roots:
        form = reading.morphology[root]
        local = [a for a in reading.arcs if a.head == root]
        if (
            not any(a.label in {"nsubj", "nsubj:pass"} for a in local)
            and form.pos == "VERB"
            and not decision.recovery
        ):
            if "Impe" in form.grammemes:
                regions.append(
                    Region(
                        "implicit_subject",
                        (root,),
                        root,
                        evidence=("Impersonal predication",),
                    )
                )
                continue
            if form.number == "plur" and form.person in {"1per", "2per"}:
                regions.append(
                    Region(
                        "implicit_subject",
                        (root,),
                        root,
                        evidence=(form.person, form.number),
                    )
                )
                continue
            if form.number == "sing" and form.person in {"1per", "2per"}:
                regions.append(
                    Region("implicit_subject", (root,), root, evidence=(form.person,))
                )
                continue
            options = ["Subject omitted in context"]
            if form.number == "plur" and form.person in {"3per", None}:
                options.append("Unspecified people")
            if can_be_impersonal(form):
                options.append("Impersonal predication")
            if len(options) == 1 and len(reading.roots) > 1:
                issues.append(issue("SCOPE_NOT_COVERED", decision.source, options[0],
                                    terminal=True, defer=True))
            if len(options) > 1:
                kind = choose(
                    root,
                    Axis.SUBJECT,
                    tuple(options),
                    slot="subject",
                    grounds=("agreement", "no_subject"),
                )
                if kind:
                    regions.append(
                        Region("implicit_subject", (root,), root, evidence=(kind,))
                    )
                if kind and kind != "Impersonal predication":
                    issues.append(
                        issue(
                            "SCOPE_NOT_COVERED",
                            decision.source,
                            kind,
                            terminal=True,
                            defer=True,
                        )
                    )
        if form.pos == "PRTS" or any(a.label == "nsubj:pass" for a in local):
            regions.append(
                Region(
                    "passive",
                    tuple(sorted([root, *(a.dependent for a in local)])),
                    root,
                )
            )
        elif form.pos in {"ADJS", "ADJF"}:
            regions.append(Region("property", (root,), root))
    arguments = [
        a
        for a in reading.arcs
        if a.label in {"obl", "advmod"} and a.head in reading.roots
    ]
    content_heads = {
        z.evidence[0] for z in decision.regions if z.kind in {"CONTENT", "QUOTE"}
    }
    content_heads.update(z.head for z in decision.regions if z.kind == "attitude")
    missing = {
        root
        for root in reading.roots
        if root not in content_heads
        and reading.morphology[root].pos in {"VERB", "INFN"}
        and required_object(reading.morphology[root])
        and not any(
            a.head == root and ROLES.get(a.label) == "OBJECT" for a in reading.arcs
        )
    }
    if arguments and not issues:
        joint, closed, blocked = role_variables(
            prefix if decision.complete and decision.readings == 1 else None,
            reading,
            arguments,
            joint,
            content_heads,
        )
        supported = joint.solve(engine).supports()
        for arc in arguments:
            if any(dep == arc.dependent for dep, _ in roles):
                continue
            if missing and any(
                not any(
                    other.head == root
                    and "OBJECT" in supported.get(("slot", other.dependent), ())
                    and (
                        other.dependent in closed
                        or None not in supported.get(("role", other.dependent), (None,))
                    )
                    for other in arguments
                )
                for root in missing
            ):
                break
            dep = arc.dependent
            key = "slot", dep
            domain = project(
                joint.domains[key],
                supported,
                key,
                complete=dep in closed
                or None not in supported.get(("role", dep), (None,)),
            )
            options = domain.candidates
            for name, _ in domain.rejected:
                if (dep, name) in blocked:
                    owner, label = blocked[dep, name]
                    reason = f"OCCUPIED:{label}:{arc.head}:{owner}"
                else:
                    reason = (
                        "VALENCY" if ("role", dep) in joint.domains else "ROLE_CONFLICT"
                    )
                exclusions.append((("role", dep), name, reason))
            indices = [
                dep,
                *(
                    a.dependent
                    for a in reading.arcs
                    if a.head == dep and a.label in {"case", "nummod"}
                ),
                *unit_members(reading, dep),
            ]
            target=""
            if decision.recovery:
                visible=[j for j in indices if j not in decision.recovery.inherited]
                if not visible:
                    origin,a,b=decision.recovery.fragments[dep]
                    phrase=" ".join(tokens[j].surface for j in sorted(set(indices)))
                    target=f"{phrase} [{origin}:{a},{b})"
                indices=visible
            left=min((tokens[j].start for j in indices),default=start)
            right=max((tokens[j].end for j in indices),default=end)
            if not options:
                issues.append(
                    issue(
                        "NO_ALTERNATIVE",
                        (source, left, right),
                        arc.label,
                        terminal=True,
                    )
                )
                break
            if len(options) == 1:
                if not domain.proven:
                    issues.append(
                        issue(
                            "SLOT_UNDECIDED",
                            (source, left, right),
                            "incomplete_support",
                            terminal=True,
                            defer=True,
                        )
                    )
                    break
                role = options[0]
            else:
                head = tokens[arc.head]
                address = f"{head.start},{head.end})"
                if decision.recovery and arc.head in decision.recovery.inherited:
                    origin = decision.recovery.fragments[arc.head][0]
                    if origin != source or not start <= head.start < end:
                        address = f"{origin}:{address}"
                role = choose(
                    dep,
                    Focus(Axis.ROLE, target=target, governor=f"{head.surface} [{address}"),
                    options,
                    left=left,
                    right=right,
                    slot="role",
                    grounds=(arc.rule, arc.label, f"predicate={head.start}"),
                )
                if not role:
                    break
                joint = restrict(joint, key, (role,))
            if role == "OBJECT":
                missing.discard(arc.head)
            roles.append((dep, role))
            if len(roles) < len(arguments):
                supported = joint.solve(engine).supports()
    if not issues:
        for root in sorted(missing):
            issues.append(
                issue(
                    "SLOT_UNDECIDED",
                    decision.source,
                    "required_object",
                    root,
                    terminal=True,
                    defer=True,
                )
            )
    for root in reading.roots:
        local = {a.dependent: a for a in reading.arcs if a.head == root}
        for dep, role in roles:
            if dep not in local:
                continue
            if (
                role in {"FREQUENCY", "DEGREE", "COMPARISON"}
                or sum(1 for j, r in roles if r == role and j in local) > 1
            ):
                members = tuple(
                    sorted(
                        set(unit_members(reading, dep))
                        | {
                            a.dependent
                            for a in reading.arcs
                            if a.head == dep and a.label == "case"
                        }
                    )
                )
                regions.append(Region("qualifier", members, root, evidence=(dep, role)))
    for a in reading.arcs:
        if a.label != "nummod":
            continue
        governor = next((b.head for b in reading.arcs if b.label=="conj" and b.dependent==a.head), a.head)
        parent = next(
            (
                b
                for b in reading.arcs
                if b.dependent == governor and b.head in reading.roots
            ),
            None,
        )
        if parent:
            members = next((r.members for r in decision.regions if r.kind=="external_case" and r.head==a.head),unit_members(reading,a.head))
            regions.append(
                Region(
                    "quantity",
                    members,
                    parent.head,
                    evidence=(
                        a.head,
                        a.dependent,
                        a.head_reading.lemma,
                        " ".join(reading.morphology[j].lemma for j in unit_members(reading,a.dependent)),
                    ),
                )
            )
    for binding in decision.regions:
        if binding.kind != "relative_binding" or issues:
            continue
        host, pronoun = binding.evidence
        arc = next(
            a for a in reading.arcs if a.head == binding.head and a.dependent == pronoun
        )
        role = ROLES.get(arc.label) or dict(roles).get(pronoun)
        if not role:
            issues.append(
                issue("SLOT_UNDECIDED", source, "relative", terminal=True, defer=True)
            )
        else:
            regions.append(
                Region(
                    "nominal_clause",
                    (host, *binding.members),
                    binding.head,
                    binding.parent,
                    (host, role),
                )
            )
    return replace(
        decision,
        exclusions=tuple(exclusions),
        probes=tuple(probes),
        issues=tuple(issues),
        roles=tuple(roles),
        regions=(*decision.regions, *regions),
    )
