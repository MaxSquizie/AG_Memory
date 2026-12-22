from .probe_templates import Axis, Focus
from ah.russian_grammar.predication import INSTRUMENTAL_COPULAS
from ah.russian_grammar.short_participles import _predicative_instrumentals
from .grammar import adjunct_role, required_object
from dataclasses import replace

from ah.model import ActantRole

from .diagnostics import issue
from .probes import ask
from .probe_support import role_domain
from .groups import ranges,unit_members,Region


def validate_slots(decision, tokens, text, selector, *, prefix=None):
    exclusions = list(decision.exclusions)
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

    def choose(i, question, options, *, slot, grounds, left=None,right=None):
        token = tokens[i]
        span = (token.start if left is None else left, token.end if right is None else right)
        addr = source, *span
        if issues:
            return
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

    for i, form in enumerate(reading.morphology):
        if not form.correction or issues:
            continue
        token = tokens[i]
        if any(
            p.span == (token.start, token.end)
            and p.responses and p.responses[-1].isdigit() and int(p.responses[-1])>0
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

    regions=[]
    for root in reading.roots:
        form=reading.morphology[root]
        local=[a for a in reading.arcs if a.head==root]
        if not any(a.label in {"nsubj","nsubj:pass"} for a in local) and form.pos=="VERB" and not decision.recovery:
            if "Impe" in form.grammemes:
                regions.append(Region("implicit_subject",(root,),root,evidence=("Impersonal predication",)))
                continue
            if form.number=="sing" and form.person in {"1per","2per"}:
                regions.append(Region("implicit_subject",(root,),root,evidence=(form.person,)))
                continue
            options=["Subject omitted in context"]
            if form.number=="plur" and form.person in {"3per",None}:
                options.append("Unspecified people")
            if form.number=="sing" and (form.gender=="neut" or form.person=="3per"):
                options.append("Impersonal predication")
            if len(options)>1:
                kind=choose(root,Axis.SUBJECT,tuple(options),slot="subject",grounds=("agreement","no_subject"))
                if kind:
                    regions.append(Region("implicit_subject",(root,),root,evidence=(kind,)))
                if kind and kind!="Impersonal predication":
                    issues.append(issue("SCOPE_NOT_COVERED",decision.source,kind,terminal=True,defer=True))
        if form.pos=="PRTS":
            regions.append(Region("passive",tuple(sorted([root,*(a.dependent for a in local)])),root))
        elif form.pos=="ADJS":
            regions.append(Region("property",(root,),root))
    for arc in reading.arcs:
        if issues or arc.label not in {"obl", "advmod"} or arc.head not in reading.roots:
            continue
        if arc.rule in {"comparison_standard","comparison_degree"}:
            roles.append((arc.dependent,"DEGREE" if arc.rule=="comparison_degree" else "COMPARISON"))
            continue
        indices = [
            arc.dependent,
            *(a.dependent for a in reading.arcs if a.head == arc.dependent and a.label in {"case", "nummod"}),
        ]
        indices.extend(unit_members(reading,arc.dependent))
        left = tokens[min(indices)].start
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
            and (r.value not in used or r in {ActantRole.TIME,ActantRole.DURATION,ActantRole.LOCATION,ActantRole.CAUSE,ActantRole.PURPOSE,ActantRole.AMOUNT,ActantRole.HOW_TO})
            and not (r == ActantRole.OBJECT and any(a.head == arc.head and a.label == "obj" for a in reading.arcs))
        )
        if arc.label == "advmod" and arc.head_reading.lemma == "быть" and not any(
            a.label == "nsubj" and a.head == arc.head for a in reading.arcs
        ):
            options = ("STATE", *options)
        if arc.label == "advmod" or arc.rule == "measure":
            options = (*options, "FREQUENCY", "DEGREE")
        if arc.head_reading.pos=="PRTS" and arc.dependent_reading.case=="ablt":
            if arc.rule=="passive_agent":
                if "SUBJECT" in used:
                    issues.append(issue("NO_ALTERNATIVE",(source,left,tokens[arc.dependent].end),"agent",terminal=True))
                    break
                roles.append((arc.dependent,"SUBJECT"))
                continue
            options=tuple(r for r in ("SUBJECT","TOOL","MATERIAL","CAUSE") if r not in used
                          and (r!="SUBJECT" or arc.rule!="passive_oblique"))
        elif arc.head_reading.lemma in (_predicative_instrumentals() | INSTRUMENTAL_COPULAS) and arc.dependent_reading.case=="ablt" and not any(a.head==arc.dependent and a.label=="case" for a in reading.arcs):
            options=("STATE",*tuple(r for r in options if r!="STATE"))
        domain = role_domain(prefix if decision.complete and decision.readings == 1 else None, reading, arc, options)
        options = domain.candidates
        for name, reasons in domain.rejected:
            exclusions.append((("role",arc.dependent), name, tuple((r.reading,r.rule) for r in reasons)))
        if domain.proven:
            roles.append((arc.dependent,domain.answer))
            continue
        if len(options)==1:
            issues.append(issue("SLOT_UNDECIDED",(source,left,tokens[arc.dependent].end),"incomplete_support",terminal=True,defer=True))
            break
        if not options:
            issues.append(
                issue("NO_ALTERNATIVE", (source, left, tokens[arc.dependent].end), arc.label, terminal=True)
            )
            break
        known = adjunct_role(arc.dependent_reading)
        if known and known.value in options and arc.label == "advmod" and "STATE" not in options:
            roles.append((arc.dependent, known.value))
            continue
        role = choose(
            arc.dependent,
            Focus(Axis.ROLE,governor=f"{tokens[arc.head].surface} [{tokens[arc.head].start},{tokens[arc.head].end})"),
            options,
            left=left,right=tokens[max(indices)].end,
            slot="role",
            grounds=(arc.rule, arc.label, f"predicate={tokens[arc.head].start}"),
        )
        if role:
            roles.append((arc.dependent, role))
    for root in reading.roots:
        local = {a.dependent:a for a in reading.arcs if a.head == root}
        for dep, role in roles:
            if dep not in local:
                continue
            if role in {"FREQUENCY","DEGREE","COMPARISON"} or sum(1 for j,r in roles if r==role and j in local)>1:
                members = tuple(sorted(set(unit_members(reading,dep)) | {a.dependent for a in reading.arcs if a.head==dep and a.label=="case"}))
                regions.append(Region("qualifier",members,root,evidence=(dep,role)))
    for a in reading.arcs:
        if a.label!="nummod":continue
        parent=next((b for b in reading.arcs if b.dependent==a.head and b.head in reading.roots),None)
        if parent:
            members=unit_members(reading,a.head)
            regions.append(Region("quantity",members,parent.head,evidence=(a.head,a.dependent,a.head_reading.lemma,a.dependent_reading.lemma)))
    content_heads={z.evidence[0] for z in decision.regions if z.kind in {"CONTENT","QUOTE"}}
    content_heads.update(z.head for z in decision.regions if z.kind=="attitude")
    for root in reading.roots:
        form = reading.morphology[root]
        if root in content_heads:
            continue
        if form.pos in {"VERB","INFN"} and required_object(form) and not any(
            a.head == root and (a.label == "obj" or dict(roles).get(a.dependent) == ActantRole.OBJECT.value)
            for a in reading.arcs
        ):
            issues.append(issue("SLOT_UNDECIDED", decision.source, "required_object", root, terminal=True, defer=True))
    return replace(decision, exclusions=tuple(exclusions), probes=tuple(probes), issues=tuple(issues), roles=tuple(roles),regions=(*decision.regions,*regions))
